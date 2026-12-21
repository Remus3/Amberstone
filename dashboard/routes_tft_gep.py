# arch: Overwolf GEP event intake route (POST /api/tft/gep) | section=dashboard | frozen=no
"""POST /api/tft/gep - the events the rc-gep companion forwards (S144-R-121)."""
# 202 for every event RC understood, kept or not: ``rc-gep/src/forward.js`` spools
# anything that is not a 2xx and offers it again, so refusing an event RC will
# never want would keep it in the spool for good. 503 when the log could not be
# written, so that one IS offered again.
#
# Not a control endpoint: the listener is loopback only, the event can only fill
# four checked display values and a capped log, and the companion has no way to
# read the packaged app's secret.
from __future__ import annotations

import json
import logging
from http.server import BaseHTTPRequestHandler

from dashboard._errors import send_json_bytes
from dashboard._matchers import equals
from tft.sources import gep

log = logging.getLogger("rc.web_dashboard")


def _reply(h: BaseHTTPRequestHandler, code: int, doc: dict) -> None:
    send_json_bytes(h, code, json.dumps(doc).encode("utf-8"))


def _serve_gep(h: BaseHTTPRequestHandler, body: object) -> None:
    if not isinstance(body, dict):
        _reply(h, 400, {"ok": False, "error": "bad_request_body"})
        return
    try:
        kept = gep.receive(body)
    except OSError as exc:
        log.warning("api/tft/gep: event log: %s", exc)
        _reply(h, 503, {"ok": False, "error": "journal_unavailable"})
        return
    _reply(h, 202, {"ok": True, "kept": kept})


POST_ROUTES = [(equals("/api/tft/gep"), _serve_gep)]
