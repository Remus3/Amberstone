"""S144-U-843: /api/health/all serves the recent-fault flag that turns its dot
yellow, and the age of that fault.

Measured at lane/uiux cf25a967d3, dashboard/routes_state.py
_serve_health_all: a DevRuntime fault (ops/rc_dev_runtime.py write_fatal,
read in-process through fatal_stats) within _RC_FATAL_RECENT_S (300 s) turns
the rollup yellow through the local `rc_fatal_recent`, but the rollup never
carried that flag. The dot client (web/js/lib/health_dot_text.js) got a
yellow "Health: needs a look" with every line reading healthy and no line
naming why. The client cannot rebuild the flag honestly: the 300 s window
lives on the server, and its clock is the server's.

Now the rollup carries "rc_fatal_recent" (the bool the verdict reads) and
"rc_fatal_age_s" (seconds since the last fault, one decimal, None when no
fault is recorded or its stamp does not parse). The verdict is unchanged.
Values are synthetic (RM-906).
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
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


def _serve(fatal, *, fatal_raises: bool = False) -> dict:
    """Serve /api/health/all with every probe healthy; the in-process fatal
    record answers `fatal` (or raises when fatal_raises)."""
    def _urlopen(url, timeout=None):
        if "8889" in url:
            return _R(b'{"alive": true, "api_key_ok": true}')
        return _R(b'{"status": "ok", "engine_version": "x", '
                  b'"items": 1, "champions": 1}')

    def _rj(rel):
        return {"alive": True} if rel.endswith("health.json") else {"pid": 1}

    def _fs():
        if fatal_raises:
            raise RuntimeError("fatal record unreadable")
        return fatal

    h = _H()
    with mock.patch.object(rs, "read_json", side_effect=_rj), \
            pytest.MonkeyPatch.context() as mp, \
            mock.patch("core.cost_tracker.get_tracker", return_value=_Tracker()), \
            mock.patch("ops.rc_dev_runtime.fatal_stats", side_effect=_fs), \
            mock.patch.object(rs, "_agent6_audit_outcomes_ex",
                              return_value=([], True)):
        bind_urlopen(mp, rs, _urlopen)
        rs._serve_health_all(h)
    assert h.code == 200, h.code
    return json.loads(h.body.decode("utf-8"))


def _ago(seconds: float) -> str:
    return (datetime.now(timezone.utc) - timedelta(seconds=seconds)).isoformat()


def _fatal(last_at):
    return {"count": 1 if last_at else 0, "last_at": last_at,
            "recent": ([{"at": last_at, "kind": "heartbeat_error",
                         "summary": "boom"}] if last_at else [])}


def test_positive_control_no_fault_is_green_and_says_so():
    body = _serve(_fatal(None))
    assert body["status"] == "green", body["status"]
    assert body["rc_fatal_recent"] is False
    assert body["rc_fatal_age_s"] is None


def test_a_fault_two_minutes_ago_is_served_recent_with_its_age():
    body = _serve(_fatal(_ago(120)))
    assert body["status"] == "yellow", body["status"]
    assert body["rc_fatal_recent"] is True
    assert 115 <= body["rc_fatal_age_s"] <= 180, body["rc_fatal_age_s"]
    # Measured, not unmeasured: the Y-13 "why" list stays empty.
    assert body["why"] == []


def test_a_fault_ten_minutes_ago_is_served_old_and_green():
    body = _serve(_fatal(_ago(600)))
    assert body["status"] == "green", body["status"]
    assert body["rc_fatal_recent"] is False
    assert body["rc_fatal_age_s"] >= 595, body["rc_fatal_age_s"]


def test_the_served_flag_is_the_one_the_verdict_read():
    # Either side of the 300 s window: the served flag and the yellow agree.
    for age in (30, 290, 310, 3600):
        body = _serve(_fatal(_ago(age)))
        assert body["rc_fatal_recent"] is (body["status"] == "yellow"), (
            age, body["status"], body["rc_fatal_recent"])


def test_an_unreadable_fault_record_serves_no_flag_value():
    body = _serve(None, fatal_raises=True)
    assert body["rc_fatal_recent"] is False
    assert body["rc_fatal_age_s"] is None
    assert "rc_fatal" in body["why"]
    assert body["status"] == "yellow"


def test_an_unparseable_fault_stamp_serves_no_age():
    body = _serve(_fatal("not-a-time"))
    assert body["rc_fatal_age_s"] is None
    assert body["rc_fatal_recent"] is False
