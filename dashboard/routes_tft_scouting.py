# arch: TFT opponent scouting digest route (GET /api/tft/scouting) | section=dashboard | frozen=no
"""GET /api/tft/scouting - the TFT opponent scouting digest, served as is.

The digest is data/tft_scouting.json, written by tft/tft_scouting.py.

RM-2163 (docs/AMBERSTONE_PUBLIC_APP.md section 2a RULING D): this module is the
ONLY place the route is registered, so a DISTRIBUTION bundle
(tools/build_portable.py --distribution) drops it together with
tft/tft_scouting.py, and dashboard/routes_tft.py skips it on ImportError. The
operator's own box is unchanged: routes_tft.py splices `routes()` into its GET
table when this imports.

Reply: {"ok", "available", "age_s", "game_id", "scouting"}. `game_id` is the
digest's own game id (a non-blank string, else None) lifted beside
`available`, so a consumer can refuse a digest written for another game
(S144-T-2735, the route half of S144-R-106 (d)): the file outlives the game
it was written for. The digest is read bounded (DIGEST_MAX_BYTES, S144-T-2734)
and a stamp more than FUTURE_STAMP_TOLERANCE_S ahead of the clock has no known
age (S144-T-2736) rather than reading as fresh.
"""
from __future__ import annotations

import json
import logging
import math
import time
from collections.abc import Callable
from pathlib import Path

from dashboard._matchers import equals
from tft import tft_scouting

log = logging.getLogger("rc.web_dashboard")

# The writer's digest measured 11.8 KB (indent=1, 2026-10-25); a file past this
# cap is not a digest the writer produced and is never loaded whole.
DIGEST_MAX_BYTES = 1 << 20
# A stamp this far ahead of the clock means the wall clock stepped back since
# the write; its age is unknown, not zero.
FUTURE_STAMP_TOLERANCE_S = 5.0


def _unavailable() -> dict:
    return {"ok": True, "available": False, "age_s": None,
            "game_id": None, "scouting": None}


def _num(v: object) -> float | None:
    """Return `v` as a finite non-bool number, else None."""
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    f = float(v)
    return f if math.isfinite(f) else None


def _game_id(v: object) -> str | None:
    """Return the digest's game id when it is a non-blank string, else None."""
    return v if isinstance(v, str) and v.strip() else None


def _read_bounded(path: Path) -> bytes | None:
    """At most DIGEST_MAX_BYTES of `path`, or None past the cap (OSError propagates)."""
    with path.open("rb") as fh:
        raw = fh.read(DIGEST_MAX_BYTES + 1)
    return None if len(raw) > DIGEST_MAX_BYTES else raw


def build_scouting(now: float | None = None) -> dict:
    """Return the scouting slice's published digest, as is, with its game id and age."""
    now = time.time() if now is None else now
    path = Path(tft_scouting.ARTIFACT_PATH)
    try:
        raw = _read_bounded(path)
    except FileNotFoundError:
        return _unavailable()
    except OSError as exc:
        log.warning("api/tft/scouting: digest unreadable: %s", exc)
        return _unavailable()
    if raw is None:
        log.warning("api/tft/scouting: digest over %d bytes, not read", DIGEST_MAX_BYTES)
        return _unavailable()
    try:
        doc = json.loads(raw.decode("utf-8"))
    except ValueError as exc:
        log.warning("api/tft/scouting: digest unreadable: %s", exc)
        return _unavailable()
    if not isinstance(doc, dict) or doc.get("schema") != tft_scouting.SCHEMA:
        return _unavailable()
    updated = _num(doc.get("updated_at"))
    age = None
    if updated is not None and updated - now <= FUTURE_STAMP_TOLERANCE_S:
        age = round(max(0.0, now - updated), 3)
    return {"ok": True, "available": True, "age_s": age,
            "game_id": _game_id(doc.get("game_id")), "scouting": doc}


def routes(guard: Callable, send_json: Callable) -> list:
    """Return the GET route entries, built with routes_tft's guard and sender."""
    def serve(h: object) -> None:
        """Send the digest."""
        send_json(h, 200, build_scouting())

    return [(equals("/api/tft/scouting"), guard("api/tft/scouting", serve))]
