"""S144-U-842: a vision server that is up without its API key caps the
/api/health/all rollup at yellow, never a confident green.

Measured at lane/uiux e5ae0aad8a, dashboard/routes_state.py
_serve_health_all: the verdict read `vis_ok` from the vision block's "alive"
only. The vision server answers /health with "api_key_ok" too
(vision_server/_http.py _route_get), and RC's vision proxy uses it for screen
reads only when it is alive AND api_key_ok (core/moon_proxy.py
MoonProxy._ping). So a keyless vision server skipped every screen read while
the footer dot said green, "Health: all checks passed" (the tooltip line
"Vision API key: not loaded" is S144-U-841).

Ruling (adjudicator, cycle 788): yellow. Not red, because the vision process
is up and its frame and live-client relays still serve; red is labelled
"RC or vision failed". Not green, because screen reads are skipped. Only an
explicit false caps: a vision block that does not carry the key is unchanged.
Red still wins.
"""
from __future__ import annotations

import json
from unittest import mock

import pytest

from dashboard import routes_state as rs
from tests._module_view import bind_urlopen


class _H:
    def __init__(self):
        self.code = None
        self.body = None

    def _send(self, code, body, ctype):
        self.code = code
        self.body = body


class _R:
    def __init__(self, body: bytes):
        self._b = body

    def read(self):
        return self._b

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class _Tracker:
    def banner_state(self):
        return "ok"

    def daily_spend(self):
        return {"total_usd": 0.0}


def _serve(vision: dict | None, *, rc_alive: bool = True) -> dict:
    """Serve /api/health/all with every probe healthy; vision answers
    `vision` (None = the vision probe raises)."""
    def _urlopen(url, timeout=None):
        if "8889" in url:
            if vision is None:
                raise OSError("connection refused")
            return _R(json.dumps(vision).encode("utf-8"))
        return _R(b'{"status": "ok", "engine_version": "x", '
                  b'"items": 1, "champions": 1}')

    def _rj(rel):
        return {"alive": rc_alive} if rel.endswith("health.json") else {"pid": 1}

    h = _H()
    with mock.patch.object(rs, "read_json", side_effect=_rj), \
            pytest.MonkeyPatch.context() as mp, \
            mock.patch("core.cost_tracker.get_tracker", return_value=_Tracker()), \
            mock.patch("ops.rc_dev_runtime.fatal_stats",
                       return_value={"count": 0, "last_at": None, "recent": []}), \
            mock.patch.object(rs, "_agent6_audit_outcomes_ex",
                              return_value=([], True)):
        bind_urlopen(mp, rs, _urlopen)
        rs._serve_health_all(h)
    assert h.code == 200, h.code
    return json.loads(h.body.decode("utf-8"))


def test_positive_control_vision_with_its_key_is_green():
    body = _serve({"alive": True, "api_key_ok": True, "uptime_s": 600})
    assert body["status"] == "green", body
    assert body["why"] == []


def test_vision_up_without_its_key_caps_the_rollup_at_yellow():
    body = _serve({"alive": True, "api_key_ok": False, "uptime_s": 600})
    assert body["vision"]["api_key_ok"] is False
    assert body["status"] == "yellow", body["status"]
    # Measured, not unmeasured: the Y-13 "why" list stays empty.
    assert body["why"] == []


def test_a_vision_block_without_the_key_field_is_unchanged():
    body = _serve({"alive": True, "uptime_s": 600})
    assert body["status"] == "green", body["status"]


@pytest.mark.parametrize("val", [None, 0, "", "false"])
def test_only_an_explicit_false_caps(val):
    body = _serve({"alive": True, "api_key_ok": val})
    assert body["status"] == "green", (val, body["status"])


def test_vision_down_is_still_red_with_or_without_the_key():
    assert _serve({"alive": False, "api_key_ok": False})["status"] == "red"
    assert _serve(None)["status"] == "red"


def test_rc_down_still_wins_over_a_keyless_vision():
    body = _serve({"alive": True, "api_key_ok": False}, rc_alive=False)
    assert body["status"] == "red"
