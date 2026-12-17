"""Answers for the Phase 3 proxy paths in a profile that runs no Phase 3.

s185 C56. ``SUPERVISOR_PROXY_PATHS`` (``dashboard/_handler.py``) are GETs only
the Phase 3 supervisor (``agents/_supervisor_http.py`` on ``:8890``) serves,
and ``Handler._proxy_to_supervisor`` forwards them there. The packaged profile
runs no Phase 3 (``ops/launcher/services.json``: ``phase3_supervisor`` is
dev-only), so in the installed app nothing listens on ``:8890`` and every
dashboard poller of those paths got a 502 ``supervisor_unreachable`` on every
tick - the activity ticker, champion pill, streaks, env footer and advisory
badge were dead (measured by C53 on the cb7fe9e5a4 install).

A profile without Phase 3 says so with ``RC_PHASE3_SERVICE=off`` (services.json
profile env; the dashboard is main.py under the supervisor and inherits it).
Then nothing is forwarded and :func:`local_answer` replies in-process:

- ``/api/trending`` is a stateless read, so it calls the SAME helper the
  ``:8890`` handler calls (``coaches.adaptation_hint.kda_trends``) with the
  same query parsing and clamps - real data, not a stub.
- ``/api/locked-champion`` answers ``{"champion": null, "source": null}``:
  its ``:8890`` helper (``agents/agent5_ui/champion_fallback.py``) lives in
  the Phase 3 tree, which no packaged bundle carries (``tools/build_portable.py``
  ``R_PHASE3``; importing it here fails the bundle's import-closure check).
  The champion pill's primary source, the live client, is unaffected.
- ``/api/activity``, ``/api/advisories`` and ``/api/env`` read the Phase 3
  supervisor's in-memory scheduler / warm session / latency buffer. Without
  Phase 3 none of those exist, so the answer is the shape ``:8890`` gives with
  an empty scheduler, plus ``"phase3": false``.
- ``/api/minimap-crop`` stays the 204 the handler already sends when nothing
  answers (the handler keeps that branch).
- Every other proxy path is 503 ``phase3_not_in_profile``: a fixed, honest
  refusal instead of a doomed connect.

The dev profile does not set the variable, so a dead ``:8890`` there is still
the 502 a real outage should be. A helper failure is a fixed 500 JSON line,
never the exception text (the RM-838 reply-scrub rule); so is a helper answer
that is not a strict JSON object (a NaN, an unencodable value, a non-dict),
because the handler serialises the answer outside this module's guard.
A path that is not a str or does not parse is the 503 (S144-T-2692).
"""
from __future__ import annotations

import json
import logging
import os
from collections.abc import Mapping
from typing import Any
from urllib.parse import parse_qs, urlsplit

log = logging.getLogger(__name__)

PHASE3_SERVICE_ENV = "RC_PHASE3_SERVICE"

NOT_IN_PROFILE = {"error": "phase3_not_in_profile"}
INTERNAL_ERROR = {"error": "internal_error"}


def phase3_absent(environ: Mapping[str, str] | None = None) -> bool:
    """Report whether this profile runs no Phase 3 supervisor (``RC_PHASE3_SERVICE=off``)."""
    env = os.environ if environ is None else environ
    return (env.get(PHASE3_SERVICE_ENV) or "").strip().lower() == "off"


def _int_arg(qs: Mapping[str, list[str]], key: str, default: int,
             lo: int, hi: int) -> int:
    """Clamp as ``:8890`` does: ``max(lo, min(hi, int(v)))``, ``default`` on junk."""
    try:
        return max(lo, min(hi, int((qs.get(key) or [str(default)])[0])))
    except ValueError:
        return default


def _activity(_qs: Mapping[str, list[str]]) -> dict[str, Any]:
    return {"events": [], "snapshot": {"total": 0, "by_status": {}, "ts": None},
            "phase3": False}


def _advisories(_qs: Mapping[str, list[str]]) -> dict[str, Any]:
    return {"advisories": [], "phase3": False}


def _env(_qs: Mapping[str, list[str]]) -> dict[str, Any]:
    # Same whitelist as agents/_supervisor_http.py _handle_env - never the
    # full environment.
    out: dict[str, Any] = {k: os.environ.get(k, "") for k in ("RC_COACH_ADAPTATION",)}
    out["warm_agent7"] = {"warm": False}
    out["input_latency"] = {"n": 0, "avg_ms": None, "min_ms": None,
                            "max_ms": None, "p95_ms": None}
    out["auto_analyze"] = {"state": "idle", "fires_in_sec": None,
                           "running_sec": None, "last_run_ago_sec": None}
    out["phase3"] = False
    return out


def _trending(qs: Mapping[str, list[str]]) -> dict[str, Any]:
    from coaches.adaptation_hint import SUPPORTED_MODES, kda_trends
    mode = (qs.get("mode") or [""])[0].strip() or None
    n = _int_arg(qs, "n", 3, 1, 10)
    if mode:
        return kda_trends(mode, n=n)
    return {"by_mode": {m: kda_trends(m, n=n) for m in SUPPORTED_MODES}}


def _locked_champion(_qs: Mapping[str, list[str]]) -> dict[str, Any]:
    # Never import agents/ here: a packaged bundle does not ship it (see the
    # module doc), and the bundle builder refuses a closure that needs it.
    return {"champion": None, "source": None, "phase3": False}


_ROUTES = {
    "/api/activity": _activity,
    "/api/advisories": _advisories,
    "/api/env": _env,
    "/api/trending": _trending,
    "/api/locked-champion": _locked_champion,
}


def local_answer(path: str) -> tuple[int, dict[str, Any]]:
    """``(status, json_object)`` for a proxy-path GET when Phase 3 is absent."""
    # S144-T-2692: the answer is a status for EVERY input. A non-str path
    # names no route; urlsplit raises ValueError on a bracketed netloc
    # ("//[x/...", "Invalid IPv6 URL"), which escaped this function before.
    if not isinstance(path, str):
        return 503, dict(NOT_IN_PROFILE)
    try:
        parts = urlsplit(path)
    except ValueError:
        return 503, dict(NOT_IN_PROFILE)
    route = _ROUTES.get(parts.path)
    if route is None:
        return 503, dict(NOT_IN_PROFILE)
    try:
        obj = route(parse_qs(parts.query))
        # The handler runs json.dumps on this OUTSIDE the guard, and a
        # browser JSON.parse refuses NaN / Infinity, so a 200 must already
        # be a strict JSON object (S144-T-2692).
        json.dumps(obj, allow_nan=False)
    except Exception:
        # A helper failure is a fixed 500, never its text; the traceback is logged.
        log.warning("phase3-local %s failed", parts.path, exc_info=True)
        return 500, dict(INTERNAL_ERROR)
    if not isinstance(obj, dict):
        log.warning("phase3-local %s answered a %s, not an object",
                    parts.path, type(obj).__name__)
        return 500, dict(INTERNAL_ERROR)
    return 200, obj
