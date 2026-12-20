"""True-audit cycle 809: what tft/tft_live_analysis.py leaves in its data file.

data/tft_live_data.json is read as current state, so each test drives a real
publish path and reads the file back:

  S144-T-3257  a scan still running at game end (or across a new game) never
               puts the finished game back on the board
  S144-T-3258  a write that failed is tried again, not remembered as done
  S144-T-3259  a reply with no known field is an outage, not blank advice
  S144-T-3260  the augment screen clears, and shows the round it belongs to
  S144-T-3261  a failed augment call says so, and no pick is invented
  S144-T-3262  a data file that is not a JSON object does not lose paid advice
"""
from __future__ import annotations

import json
import threading
import types

import pytest

import core.cost_tracker
import core.moon_proxy
from tft import tft_live_analysis as tla

_GOOD = "Comp: Vanguard Jinx\nBuild: Jinx\nBuy: hold gold\nLoss: N/A\n"
_AUG = "Take: Big Friend\nWhy: front line\nGameplan: play tanks\n"
_VS = {"board_units": ["Jinx", "Vi"], "bench_units": [], "shop_units": [],
       "traits_active": ["Vanguard 2"], "level": 7, "hp": 80}
_VS_AUG = {"board_units": ["Jinx"], "level": 5, "hp": 61, "is_augment_select": True,
           "augment_choices": ["Big Friend", "Second Wind", "Cyber Uplink"]}
_CS = {"stage": 3, "round": 2, "stage_round": "3-2", "level": 7}


class _Vision:
    """Returns a board; `during` runs while the read is in flight."""

    def __init__(self, state, during=None):
        self.state, self.during = state, during

    def read(self):
        if self.during:
            self.during()
        return dict(self.state)


@pytest.fixture
def live(tmp_path, monkeypatch):
    monkeypatch.setattr(core.cost_tracker, "get_tracker",
                        lambda: types.SimpleNamespace(gate_disabled=lambda _m: False))
    obj = tla.TftLiveAnalysis.__new__(tla.TftLiveAnalysis)
    obj.calls = []
    obj.reply = _GOOD
    obj.during_call = None

    def _coach(prompt, model=""):
        obj.calls.append(prompt)
        if obj.during_call:
            obj.during_call()
        if isinstance(obj.reply, Exception):
            raise obj.reply
        return obj.reply

    def _create(**_kw):
        raise RuntimeError("credit balance is too low")

    monkeypatch.setattr(core.moon_proxy, "moon_proxy",
                        types.SimpleNamespace(get_coaching=_coach))
    obj._client = types.SimpleNamespace(messages=types.SimpleNamespace(create=_create))
    obj._model = "claude-haiku-4-5-20251001"
    obj._data_file = tmp_path / "tft_live_data.json"
    obj._vision = _Vision(_VS)
    obj._lock = threading.Lock()
    obj._running = False
    obj._thread = None
    obj._last_round = (0, 0)
    obj._last_vision = obj._round_start_time = 0.0
    obj._last_write = {}
    obj._coach_state = dict(_CS)
    obj._debug = obj._force_flag = obj._scanned_planning = False
    obj._known_augments = []
    return obj


def _doc(obj):
    return json.loads(obj._data_file.read_text(encoding="utf-8"))


def _state(stage, rnd, clock):
    return {"stage": stage, "round": rnd, "stage_round": f"{stage}-{rnd}",
            "game_time_s": clock, "variant": "standard", "level": 3}


# -- S144-T-3257: a finished game stays finished ------------------------------

@pytest.mark.parametrize("reply", [_GOOD, RuntimeError("529")])
def test_analysis_in_flight_at_shutdown_publishes_nothing(live, reply):
    live._data_file.write_text('{"comp": "", "mode": "tft_live"}', encoding="utf-8")
    live.reply, live.during_call = reply, live.shutdown
    live._run_cycle()
    assert len(live.calls) == 1
    assert _doc(live) == {"comp": "", "mode": "tft_live"}


@pytest.mark.parametrize("reply", [_AUG, RuntimeError("529")])
def test_augment_call_in_flight_at_shutdown_publishes_nothing(live, reply):
    live._vision = _Vision(_VS_AUG)
    live._data_file.write_text('{"comp": "", "mode": "tft_live"}', encoding="utf-8")
    live.reply, live.during_call = reply, live.shutdown
    live._run_cycle()
    assert len(live.calls) == 1
    assert _doc(live) == {"comp": "", "mode": "tft_live"}


def test_no_paid_call_after_shutdown_during_the_vision_read(live):
    live._vision = _Vision(_VS, during=live.shutdown)
    live._run_cycle()
    assert live.calls == []
    assert not live._data_file.exists()


def test_shutdown_blanks_what_this_game_published(live):
    """on_game_end blanks the file first and stops the worker second, so a
    publish between the two is cleared by shutdown()."""
    live._vision = _Vision({**_VS, "augments": ["Big Friend"]})
    live._run_cycle()
    assert _doc(live)["comp"] == "Vanguard Jinx"
    live.shutdown()
    doc = _doc(live)
    assert (doc["mode"], doc["comp"], doc["stage_round"]) == ("tft_live", "", "")
    assert doc["board_units"] == doc["augments"] == []
    assert doc["hp"] == doc["level"] == 0
    assert doc["augment_select"] is False


def test_shutdown_drops_stage_two_augments_too(live):
    """_write() carries augments over from stage 2 or earlier; a blank must not."""
    live._coach_state = {"stage": 2, "round": 1, "stage_round": "2-1", "level": 4}
    live._vision = _Vision({**_VS, "augments": ["Big Friend"]})
    live._run_cycle()
    live.shutdown()
    assert _doc(live)["augments"] == []


def test_shutdown_during_the_first_write_still_blanks(live, monkeypatch):
    """The first publish is inside its write when shutdown() starts."""
    real, closing = tla._write, []

    def _slow(path, data):
        t = threading.Thread(target=live.shutdown)
        t.start()
        closing.append(t)
        t.join(0.3)          # shutdown must be waiting for the lock, not done
        return real(path, data)

    monkeypatch.setattr(tla, "_write", _slow)
    live._run_cycle()
    closing[0].join(5)
    assert _doc(live)["comp"] == ""


def test_shutdown_survives_a_locked_data_file(live, monkeypatch):
    live._run_cycle()

    def _locked(*_a, **_k):
        raise PermissionError(13, "in use")

    monkeypatch.setattr(tla, "atomic_write_json", _locked)
    live.shutdown()
    assert live._outdated()
    assert not tla._DATA_FILE_LOCK.locked()


def test_shutdown_leaves_a_file_this_instance_never_wrote(live):
    live._data_file.write_text('{"comp": "kept"}', encoding="utf-8")
    live.shutdown()
    assert _doc(live) == {"comp": "kept"}


def test_shutdown_returns_when_the_data_file_lock_is_held(live, monkeypatch):
    monkeypatch.setattr(tla, "FORCE_SCAN_LOCK_TIMEOUT_S", 0.05)
    live._run_cycle()
    with tla._DATA_FILE_LOCK:
        live.shutdown()
    assert live._running is False
    live._write(dict(_VS), {"comp": "late"}, _CS)
    assert _doc(live)["comp"] == "Vanguard Jinx"


def _new_game(live):
    for clock in (900.0, 901.5, 903.0):
        live.notify_coach_state(_state(4, 2, clock))
    for clock in (30.0, 31.5, 33.0, 34.5):
        live.notify_coach_state(_state(1, 2, clock))


def test_new_game_does_not_inherit_the_last_games_board(live):
    live._vision = _Vision({**_VS, "augments": ["Big Friend"]})
    live._run_cycle()
    assert _doc(live)["augments"] == ["Big Friend"]
    _new_game(live)
    assert live._known_augments == []
    live._vision, live.reply = _Vision(_VS), RuntimeError("529")
    live._run_cycle()
    doc = _doc(live)
    assert doc["degraded"] is True
    assert (doc["comp"], doc["augments"]) == ("", [])
    live.reply = _GOOD
    live._run_cycle()
    assert _doc(live)["augments"] == []


def test_scan_from_the_last_game_does_not_publish_into_the_new_one(live):
    live._run_cycle()
    live.reply = "Comp: Old Game\n"
    live.during_call = lambda: _new_game(live)
    live._run_cycle()
    assert _doc(live)["comp"] == ""
    live.during_call, live.reply = None, "Comp: New Game\n"
    live._run_cycle()
    assert _doc(live)["comp"] == "New Game"


# -- S144-T-3258: a failed write is not remembered as published ---------------

def test_identical_advice_is_written_again_after_a_failed_write(live, monkeypatch):
    real = tla.atomic_write_json

    def _locked(*_a, **_k):
        raise PermissionError(13, "in use")

    monkeypatch.setattr(tla, "atomic_write_json", _locked)
    live._run_cycle()
    assert not live._data_file.exists()
    monkeypatch.setattr(tla, "atomic_write_json", real)
    live._run_cycle()
    assert _doc(live)["comp"] == "Vanguard Jinx"


def test_identical_payload_is_still_written_once(live, monkeypatch):
    """Control: the duplicate-write gate still holds."""
    live._run_cycle()
    monkeypatch.setattr(tla, "atomic_write_json",
                        lambda *_a, **_k: pytest.fail("wrote a duplicate"))
    live._run_cycle()


# -- S144-T-3259: an unusable reply is an outage ------------------------------

@pytest.mark.parametrize("reply", ["I cannot see the board clearly.", "Comp:\nBuy:\n"])
def test_reply_without_advice_keeps_the_last_advice_and_says_degraded(live, reply):
    live._run_cycle()
    live.reply = reply
    live._run_cycle()
    doc = _doc(live)
    assert doc["comp"] == "Vanguard Jinx"
    assert doc["degraded"] is True
    assert doc["degraded_message"] == tla._DEGRADED_TEXT


# -- S144-T-3260: the augment screen comes and goes ---------------------------

def test_augment_screen_clears_when_the_next_advice_repeats(live):
    live._run_cycle()
    live._vision, live.reply = _Vision(_VS_AUG), _AUG
    live._run_cycle()
    doc = _doc(live)
    assert (doc["augment_select"], doc["aug_take"]) == (True, "Big Friend")
    live._vision, live.reply = _Vision(_VS), _GOOD
    live._run_cycle()
    assert _doc(live)["augment_select"] is False


def test_augment_screen_clears_when_the_next_analysis_fails(live):
    live._vision, live.reply = _Vision(_VS_AUG), _AUG
    live._run_cycle()
    live._vision, live.reply = _Vision(_VS), RuntimeError("529")
    live._run_cycle()
    assert _doc(live)["augment_select"] is False


def test_augment_advice_carries_its_own_round_and_ends_an_outage(live):
    live.reply = RuntimeError("529")
    live._run_cycle()
    assert _doc(live)["degraded"] is True
    live._coach_state = {"stage": 4, "round": 2, "stage_round": "4-2", "level": 8}
    live._vision, live.reply = _Vision({**_VS_AUG, "level": None, "hp": "999"}), _AUG
    live._run_cycle()
    doc = _doc(live)
    assert (doc["stage_round"], doc["level"], doc["hp"]) == ("4-2", 8, 0)
    assert (doc["degraded"], doc["degraded_message"]) == (False, "")


# -- S144-T-3261: a failed augment call ---------------------------------------

@pytest.mark.parametrize("reply", [RuntimeError("529"), "   ", "Both are fine."])
def test_failed_augment_call_is_shown_and_invents_no_pick(live, reply):
    live._data_file.write_text(json.dumps({
        "mode": "tft_live", "comp": "Vanguard Jinx", "augment_select": True,
        "aug_take": "Old Pick", "aug_why": "old"}), encoding="utf-8")
    live.force_scan()
    assert _doc(live)["aug_plan"] == "Rescanning augment choices..."
    live._vision, live.reply = _Vision(_VS_AUG), reply
    live._run_cycle()
    doc = _doc(live)
    assert (doc["aug_take"], doc["aug_why"], doc["aug_plan"]) == ("", "", "")
    assert doc["augment_choices"] == _VS_AUG["augment_choices"]
    assert (doc["degraded"], doc["degraded_message"]) == (True, tla._DEGRADED_TEXT)
    assert doc["comp"] == "Vanguard Jinx"
    assert "credit balance" not in json.dumps(doc)


# -- S144-T-3262: the file on disk is not an object ---------------------------

@pytest.mark.parametrize("raw", ["[]", "null", '"x"', "{bad"])
def test_augment_advice_survives_a_damaged_data_file(live, raw):
    live._data_file.write_text(raw, encoding="utf-8")
    live._vision, live.reply = _Vision(_VS_AUG), _AUG
    live._run_cycle()
    doc = _doc(live)
    assert (doc["mode"], doc["aug_take"]) == ("tft_live", "Big Friend")
