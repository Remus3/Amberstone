# arch: TFT opponent scouting digest route (GET /api/tft/scouting) | section=dashboard | frozen=no
"""GET /api/tft/scouting - the TFT opponent scouting digest, served as is.

The digest is data/tft_scouting.json, written by tft/tft_scouting.py.

RM-2163 (docs/AMBERSTONE_PUBLIC_APP.md section 2a RULING D): this module is the
ONLY place the route is registered, so a DISTRIBUTION bundle
(tools/build_portable.py --distribution) drops it together with
tft/tft_scouting.py, and dashboard/routes_tft.py skips it on ImportError. The
operator's own box is unchanged: routes_tft.py splices `routes()` into its GET
table when this imports.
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


def _num(v: object) -> float | None:
    """Return `v` as a finite non-bool number, else None."""
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    f = float(v)
    return f if math.isfinite(f) else None


def build_scouting(now: float | None = None) -> dict:
    """Return the scouting slice's published digest, as is."""
    now = time.time() if now is None else now
    path = Path(tft_scouting.ARTIFACT_PATH)
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {"ok": True, "available": False, "age_s": None, "scouting": None}
    except (OSError, ValueError) as exc:
        log.warning("api/tft/scouting: digest unreadable: %s", exc)
        return {"ok": True, "available": False, "age_s": None, "scouting": None}
    if not isinstance(doc, dict) or doc.get("schema") != tft_scouting.SCHEMA:
        return {"ok": True, "available": False, "age_s": None, "scouting": None}
    updated = _num(doc.get("updated_at"))
    age = round(max(0.0, now - updated), 3) if updated is not None else None
    return {"ok": True, "available": True, "age_s": age, "scouting": doc}


def routes(guard: Callable, send_json: Callable) -> list:
    """Return the GET route entries, built with routes_tft's guard and sender."""
    def serve(h: object) -> None:
        """Send the digest."""
        send_json(h, 200, build_scouting())

    return [(equals("/api/tft/scouting"), guard("api/tft/scouting", serve))]
