"""Lane 8 (true-audit) s144 cycle 658: dashboard/routes_coach.py, second pass.

First passes: 79f9d5e9d4 (s144 cycle 4) and 88b0ec8919 (cycle 107). Each test
names the weakness it pins. No socket, no Anthropic call, no live file.

F1. POST /api/champ-select-coach: the shadow is documented "never blocks the
    coach reply", but the route built the shadow's pick view (`_pick_view`)
    OUTSIDE that guard. Any failure there - an import of a renamed coach_pick
    helper, a bug in a name rule - turned a Haiku answer that was already
    paid for into a 500, on every request. The view is now built inside the
    shadow's own guard: the reply answers 200 and the failure is the shadow's
    usual WARNING once, then DEBUG.
F2. POST /api/coach/toggle answered `disabled_modes` from the RAW persisted
    list that set_coach_disabled returns. A hand-edited coach_settings.json
    holding NaN / Infinity (Python's json reader accepts both) made the strict
    response raise, so the route answered 500 AFTER the toggle was stored;
    the list also echoed entries that are no gate (5, "ARAM") and could
    disagree with the tracker that gates spend. It now reports the disabled
    GATE names from gates_state(), the truth GET /api/coach/state reports.
"""
from __future__ import annotations

import json
import logging

import pytest

import core.cost_tracker as ct
from core.polled_json import read_json_dict
from dashboard import routes_coach as rc
# The cycle-107 route harness (fake SDK, open spend gate, shadow under
# tmp_path). Tests take it as the `env` parameter, hence F811 below.
from tests.test_routes_coach_champ_select_post_s144t107 import (  # noqa: F401
    env,
)


def _strict(body: bytes):
    def _reject(tok):
        raise AssertionError(f"non-strict JSON token {tok!r} on the wire")
    return json.loads(body.decode("utf-8"), parse_constant=_reject)


# -- F1: the pick view is built inside the shadow's never-blocks guard ---------

def test_f1_pick_view_failure_still_answers_the_paid_reply(
        env,  # noqa: F811
        monkeypatch, caplog):
    def _boom(payload):
        raise RuntimeError("pick view bug")

    monkeypatch.setattr(rc, "_pick_view", _boom)
    caplog.set_level(logging.DEBUG, logger="rc.web_dashboard")
    for champ in ("Ahri", "Lux"):
        code, out = env.post({"my_champion": champ, "queue_id": 420})
        assert code == 200, out
        assert out["ok"] is True
    assert len(env.client.prompts) == 2
    assert env.seen == []
    assert env.rows() == []
    recs = [r for r in caplog.records if "shadow" in r.getMessage()]
    assert [r.levelno for r in recs] == [logging.WARNING, logging.DEBUG]
    assert not [r for r in caplog.records
                if "api/champ-select-coach" in r.getMessage()]


def test_f1_view_failure_rearms_after_a_shadow_success(
        env,  # noqa: F811
        monkeypatch, caplog):
    real = rc._pick_view

    def _boom(payload):
        raise RuntimeError("pick view bug")

    caplog.set_level(logging.DEBUG, logger="rc.web_dashboard")
    monkeypatch.setattr(rc, "_pick_view", _boom)
    env.post({"my_champion": "Ahri"})
    monkeypatch.setattr(rc, "_pick_view", real)
    env.post({"my_champion": "Lux"})
    monkeypatch.setattr(rc, "_pick_view", _boom)
    env.post({"my_champion": "Zed"})
    warnings = [r for r in caplog.records if r.levelno == logging.WARNING
                and "shadow" in r.getMessage()]
    assert len(warnings) == 2


def test_f1_refused_body_still_skips_the_shadow(env):  # noqa: F811
    code, out = env.post({"my_champion": ""})
    assert code == 200
    assert env.seen == []
    assert env.rows() == []


# -- F2: the toggle reports the gate truth, never the raw persisted list -------

@pytest.fixture
def toggle(tmp_path, monkeypatch):
    cfg_path = tmp_path / "coach_settings.json"
    monkeypatch.setattr(ct, "_COACH_CFG", cfg_path)
    tracker = ct.CostTracker(
        config_provider=lambda: read_json_dict(cfg_path, default={}),
        spend_dir=tmp_path / "spend")
    monkeypatch.setattr(ct, "get_tracker", lambda: tracker)

    class _H:
        path = "/api/coach/toggle"

        def __init__(self) -> None:
            self.sent: list[tuple[int, bytes, str]] = []

        def _send(self, code, body, ctype):
            self.sent.append((code, body, ctype))

    def post(body):
        h = _H()
        rc._serve_coach_toggle_post(h, body)
        assert len(h.sent) == 1, h.sent
        return h.sent[0][0], h.sent[0][1]

    return cfg_path, tracker, post


@pytest.mark.parametrize("junk", ["NaN", "Infinity", "-Infinity"])
def test_f2_non_finite_entry_answers_200_after_the_write(toggle, junk):
    cfg_path, tracker, post = toggle
    cfg_path.write_text('{"disabled_coaches": [' + junk + ', "aram"]}',
                        encoding="utf-8")
    code, body = post({"mode": "vision", "disabled": True})
    assert code == 200, body
    out = _strict(body)
    assert out["ok"] is True
    assert out["disabled_modes"] == [g for g in ct.GATES
                                     if g in ("aram", "vision")]
    assert tracker.gate_disabled("vision") is True


def test_f2_response_names_gates_only(toggle):
    cfg_path, tracker, post = toggle
    cfg_path.write_text('{"disabled_coaches": [5, null, "ARAM", "nope"]}',
                        encoding="utf-8")
    code, body = post({"mode": "champ_select", "disabled": True})
    assert code == 200, body
    out = _strict(body)
    assert out["disabled_modes"] == [g for g in ct.GATES
                                     if g in ("aram", "champ_select")]
    for gate in ct.GATES:
        assert (gate in out["disabled_modes"]) is tracker.gate_disabled(gate)


def test_f2_enable_reports_the_gate_enabled(toggle):
    cfg_path, tracker, post = toggle
    cfg_path.write_text('{"disabled_coaches": ["aram", "tft"]}',
                        encoding="utf-8")
    code, body = post({"mode": "aram", "disabled": False})
    assert code == 200, body
    assert _strict(body)["disabled_modes"] == ["tft"]
    assert tracker.gate_disabled("aram") is False


def test_f2_bad_requests_still_400_before_any_write(toggle):
    cfg_path, _tracker, post = toggle
    for body in ({"mode": "nope", "disabled": True},
                 {"mode": "aram", "disabled": "maybe"}):
        code, _ = post(body)
        assert code == 400
    assert not cfg_path.exists()
