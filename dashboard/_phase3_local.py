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
Then nothing is forwarded and :func:`local_answer` replies in-process. This
module never imports the Phase 3 tree under ``agents/``: no packaged bundle
carries it (``tools/build_portable.py`` ``R_PHASE3``), and the bundle's
import-closure check refuses a build that needs it.

- ``/api/trending`` is a stateless read, so it calls the SAME helper the
  ``:8890`` handler calls (``coaches.adaptation_hint.kda_trends``) with the
  same query parsing and clamps - real data, not a stub.
- ``/api/locked-champion`` (RM-2176) calls the ``:8890`` helper too
  (``core/champion_fallback.py``): the LCU pick, else the last game. Its third
  source, the Phase 3 queue log, does not exist in such a profile.
- ``/api/activity``, ``/api/advisories`` and ``/api/env`` read the Phase 3
  supervisor's in-memory scheduler / warm session / latency buffer. Without
  Phase 3 none of those exist, so the answer is the shape ``:8890`` gives with
  an empty scheduler, plus ``"phase3": false``.
- ``/api/adaptation``, ``/api/insight-card``, ``/api/session``,
  ``/api/session-games``, ``/api/time-of-day``, ``/api/day-of-week``,
  ``/api/duration`` and ``/api/digest`` (RM-2177) are stateless reads of the
  same ``coaches.adaptation_hint`` module, with the ``:8890`` parsing, clamps
  and 400 texts. One exception, ``top`` on ``/api/adaptation``: non-numeric is
  the default 10 (a 500 there) and it is clamped to 0..500 (unclamped there).
- ``/api/queue`` and ``/api/task/<id>`` (RM-2177) read the scheduler this
  profile does not have: an empty snapshot, and 404 ``task not found``.
- ``/api/minimap-crop`` stays the 204 the handler already sends when nothing
  answers (the handler keeps that branch).
- Any other path under a proxy prefix is 503 ``phase3_not_in_profile``: a
  fixed, honest refusal instead of a doomed connect.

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
from collections.abc import Callable, Mapping
from typing import TYPE_CHECKING, Any
from urllib.parse import parse_qs, urlsplit

from core import champion_fallback

if TYPE_CHECKING:
    from types import ModuleType

log = logging.getLogger(__name__)

PHASE3_SERVICE_ENV = "RC_PHASE3_SERVICE"

NOT_IN_PROFILE = {"error": "phase3_not_in_profile"}
INTERNAL_ERROR = {"error": "internal_error"}
# The two 400 texts :8890 sends (agents/_supervisor_http.py, not importable
# here); tests/test_phase3_absent_local_answers_rm2177.py compares the replies.
_SINCE_INVALID = "since must be today, a positive Nh or Nd count, or an ISO timestamp"
_CHAMPION_REQUIRED = "champion required"
_MAX_TASK_ID_LEN = 64


class _RefusedError(Exception):
    # A route's own non-200 answer: a status and a fixed error text.

    def __init__(self, status: int, error: str) -> None:
        super().__init__(error)
        self.status = status
        self.error = error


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


def _hints() -> ModuleType:
    # Imported on first use, as :8890 does: the dashboard starts without it.
    from coaches import adaptation_hint
    return adaptation_hint


def _text(qs: Mapping[str, list[str]], key: str) -> str:
    return (qs.get(key) or [""])[0].strip()


def _enemies(qs: Mapping[str, list[str]]) -> list[str] | None:
    raw = _text(qs, "enemies")
    return [e.strip() for e in raw.split(",") if e.strip()] if raw else None


def _since(qs: Mapping[str, list[str]], default: str) -> str | None:
    # The since bound as an ISO text; None (all history) when neither the
    # query nor the route names one.
    spec = _text(qs, "since") or default
    if not spec:
        return None
    try:
        return _hints().parse_since(spec)
    except ValueError:
        raise _RefusedError(400, _SINCE_INVALID) from None


def _trending(qs: Mapping[str, list[str]]) -> dict[str, Any]:
    ah = _hints()
    mode = _text(qs, "mode") or None
    n = _int_arg(qs, "n", 3, 1, 10)
    if mode:
        return ah.kda_trends(mode, n=n)
    return {"by_mode": {m: ah.kda_trends(m, n=n) for m in ah.SUPPORTED_MODES}}


def _adaptation(qs: Mapping[str, list[str]]) -> dict[str, Any]:
    ah = _hints()
    mode = (qs.get("mode") or ["aram"])[0]
    champion = _text(qs, "champion")
    if champion:
        data = ah.for_champion(champion, mode)
        data["hint"] = ah.format_hint_line(champion, mode, enemies=_enemies(qs))
        return data
    top_n = _int_arg(qs, "top", 10, 0, 500)
    return {"mode": mode, "top": ah.top_champions(mode, n=top_n, min_games=1)}


def _insight_card(qs: Mapping[str, list[str]]) -> dict[str, Any]:
    mode = (qs.get("mode") or ["aram"])[0]
    champion = _text(qs, "champion")
    if not champion:
        raise _RefusedError(400, _CHAMPION_REQUIRED)
    enemies = _enemies(qs)
    card = _hints().insight_card(champion, mode, enemies=enemies)
    return {"champion": champion, "mode": mode, "enemies": enemies,
            "card": card, "chars": len(card)}


def _session(qs: Mapping[str, list[str]]) -> dict[str, Any]:
    return _hints().session_summary(_since(qs, "today"))


def _session_games(qs: Mapping[str, list[str]]) -> dict[str, Any]:
    since = _since(qs, "today")
    # 0 stands for "no usable limit"; a given one is clamped to 1..500.
    limit = _int_arg(qs, "limit", 0, 1, 500) if _text(qs, "limit") else 0
    games = _hints().session_games(since, limit=limit or None)
    return {"since": _text(qs, "since") or "today", "games": games}


def _time_of_day(qs: Mapping[str, list[str]]) -> dict[str, Any]:
    return _hints().time_of_day_analysis(
        mode=_text(qs, "mode") or None, since_iso=_since(qs, ""),
        min_games=_int_arg(qs, "min", 3, 1, 50))


def _day_of_week(qs: Mapping[str, list[str]]) -> dict[str, Any]:
    return _hints().day_of_week_analysis(
        mode=_text(qs, "mode") or None, since_iso=_since(qs, ""),
        min_games=_int_arg(qs, "min", 3, 1, 50))


def _duration(qs: Mapping[str, list[str]]) -> dict[str, Any]:
    return _hints().duration_analysis(
        mode=_text(qs, "mode") or None, champion=_text(qs, "champion") or None,
        since_iso=_since(qs, ""), min_games=_int_arg(qs, "min", 3, 1, 50))


def _digest(qs: Mapping[str, list[str]]) -> dict[str, Any]:
    return _hints().coaching_digest(
        mode=_text(qs, "mode") or None, since_iso=_since(qs, ""),
        top_n=_int_arg(qs, "top", 5, 1, 30))


def _queue(_qs: Mapping[str, list[str]]) -> dict[str, Any]:
    return {"total": 0, "by_status": {}, "ts": None, "phase3": False}


def _task(path: str) -> dict[str, Any]:
    # /api/task/<id>: no scheduler, so no task. :8890's id checks run first.
    task_id = path.removeprefix("/api/task").removeprefix("/").split("/", 1)[0].strip()
    if not task_id:
        raise _RefusedError(400, "task id required")
    if len(task_id) > _MAX_TASK_ID_LEN or not all(
            c.isalnum() or c in "-_" for c in task_id):
        raise _RefusedError(400, "invalid task id")
    raise _RefusedError(404, "task not found")


def _locked_champion(qs: Mapping[str, list[str]]) -> dict[str, Any]:
    fresh = (qs.get("fresh") or ["0"])[0] in {"1", "true"}
    return champion_fallback.current_champion(force_fresh=fresh)


_ROUTES = {
    "/api/activity": _activity,
    "/api/advisories": _advisories,
    "/api/env": _env,
    "/api/trending": _trending,
    "/api/locked-champion": _locked_champion,
    "/api/adaptation": _adaptation,
    "/api/insight-card": _insight_card,
    "/api/session": _session,
    "/api/session-games": _session_games,
    "/api/time-of-day": _time_of_day,
    "/api/day-of-week": _day_of_week,
    "/api/duration": _duration,
    "/api/digest": _digest,
    "/api/queue": _queue,
}


def _route_for(path: str) -> Callable[[Mapping[str, list[str]]], dict[str, Any]] | None:
    if path == "/api/task" or path.startswith("/api/task/"):
        return lambda _qs: _task(path)
    return _ROUTES.get(path)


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
    route = _route_for(parts.path)
    if route is None:
        return 503, dict(NOT_IN_PROFILE)
    try:
        obj = route(parse_qs(parts.query))
        # The handler runs json.dumps on this OUTSIDE the guard, and a
        # browser JSON.parse refuses NaN / Infinity, so a 200 must already
        # be a strict JSON object (S144-T-2692).
        json.dumps(obj, allow_nan=False)
    except _RefusedError as refused:
        return refused.status, {"error": refused.error}
    except Exception:
        # A helper failure is a fixed 500, never its text; the traceback is logged.
        log.warning("phase3-local %s failed", parts.path, exc_info=True)
        return 500, dict(INTERNAL_ERROR)
    if not isinstance(obj, dict):
        log.warning("phase3-local %s answered a %s, not an object",
                    parts.path, type(obj).__name__)
        return 500, dict(INTERNAL_ERROR)
    return 200, obj
