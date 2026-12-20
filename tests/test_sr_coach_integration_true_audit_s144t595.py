# arch: SR coach (CoachIntegration) true-audit regression tests | section=coach_integration | frozen=no
"""s144 true-audit cycle 595 - coach_integration/_coach.py CoachIntegration.

The SR coach is the live Haiku caller for every Summoner's Rift game. Each
test below pins one weakness the audit measured (S144-T-2414..2421):

* S144-T-2414 - ``_convert`` divided a raw ``hp_pct`` / ``mana_pct`` and
  passed raw cs / gold / level / timers on: a None hp_pct raised TypeError,
  so every tick wrote "(coach paused - internal error)", and a NaN hp_pct
  made the state signature raise (signature "" = the unchanged-state skip
  never fired again).
* S144-T-2415 - ``_should_coach`` raised out of ``submit_state`` on a None
  hp_pct / gold or a None objective timer in the LAST state (None is the
  documented "no data" value of ``obj_timers_dict``), and a non-dict timer
  map raised AttributeError - each tick of the same state raised again.
* S144-T-2416 - a reply whose first content block is not text (or an empty
  content list) raised before ``record_call``: the tokens were spent but
  never counted against the daily budget cap.
* S144-T-2417 - ``reset_state`` kept the previous game's DS picks, state
  signature and raw game state, so a cache hit on the next game's first tick
  wrote the previous champion's DS picks into the fresh artifact.
* S144-T-2418 - a non-JSON artifact or a non-list ``log`` made every write
  fail three times, forever (the coach went dark for the session).
* S144-T-2419 - SR passed the display string ``hp`` ("300/1000 (30%)") as
  ``caster_hp``; the shared guard reads a str as no signal, so R5 self-HP
  never reached the DS dispatch on SR (the numeric value is ``hp_abs``).
* S144-T-2420 - config/coach_settings.json values were unvalidated: a str
  debounce raised TypeError in every ``_should_coach``.
* S144-T-2421 - a submit while a call was in flight recorded the state as
  submitted, then the run was skipped by the busy lock: the trigger (an HP
  drop, a kill) was consumed and never coached.
"""
from __future__ import annotations

import json
import logging
import math
import threading
import types

import pytest

import coach_integration._coach as cmod
from coach_integration._coach import CoachIntegration
from coach_integration._sr_prompt import WaveTracker


class _Cache:
    def __init__(self, hit=None):
        self.hit = hit
        self.sets = []

    def get(self, state):
        return self.hit

    def set(self, state, raw):
        self.sets.append(raw)

    def flag_bad(self, state):
        pass


class _Tracker:
    def __init__(self):
        self.calls = []

    def coach_disabled(self, mode):
        return False

    def allow_call(self):
        return True

    def record_call(self, **kw):
        self.calls.append(kw)


class _Client:
    def __init__(self, response):
        self.response = response
        self.messages = types.SimpleNamespace(create=self._create)

    def _create(self, **kw):
        return self.response


def _usage(tin=1000, tout=0):
    return types.SimpleNamespace(input_tokens=tin, output_tokens=tout,
                                 cache_read_input_tokens=0,
                                 cache_creation_input_tokens=0)


def _make(tmp_path, monkeypatch, client=None, cache=None):
    """A CoachIntegration with every live side effect stubbed."""
    c = CoachIntegration.__new__(CoachIntegration)
    c.data_file = tmp_path / "sr_coaching_data.json"
    c.debug = False
    c._debounce_s = 3.0
    c._timeout_s = 20
    c._model = "test-model"
    c._patch = "current"
    c._client = client
    c._cache = cache if cache is not None else _Cache()
    c._wave = WaveTracker()
    c._lock = threading.Lock()
    c._last_coach_time = float("-inf")
    c._last_state = {}
    c._last_submitted_state = {}
    c._pending = False
    tracker = _Tracker()
    monkeypatch.setattr("core.cost_tracker.get_tracker", lambda: tracker)
    monkeypatch.setattr("core.coach_trace.append", lambda **kw: None)
    monkeypatch.setattr("core.coaching_timestamps.write_coaching_ts",
                        lambda *a, **k: True)
    monkeypatch.setattr(cmod.live_metrics, "stream", lambda *a, **k: 0)
    monkeypatch.setattr(cmod, "_load_sr_rune_rec", lambda champ: "")
    monkeypatch.setattr(cmod, "_load_sr_build_note", lambda champ: "")
    monkeypatch.setattr(cmod, "_load_lane_matchup_note", lambda champ: "")
    monkeypatch.setattr(cmod, "_build_user_prompt", lambda gs, wave: "USER")
    return c, tracker


def _stub_ds(monkeypatch):
    """Record the dispatch kwargs; resolve / enemy stats are inert."""
    seen = []

    def _dispatch(**kw):
        seen.append(kw)

    monkeypatch.setattr("core.daemon_slayer_resolver.resolve_inventory",
                        lambda items, mode=None: [])
    monkeypatch.setattr("coach_integration.enemy_stats.compute_enemy_stats",
                        lambda **kw: {})
    monkeypatch.setattr("coach_integration.archetype_dispatch.dispatch_for_coach",
                        _dispatch)
    return seen


def _artifact(c):
    return json.loads(c.data_file.read_text(encoding="utf-8"))


# --------------------------------------------------------------------------
# S144-T-2414 - _convert on junk numbers
# --------------------------------------------------------------------------

def test_convert_valid_input_is_unchanged():
    c = CoachIntegration.__new__(CoachIntegration)
    c._wave = WaveTracker()
    c._patch = "current"
    out = c._convert({"hp_pct": 45, "mana_pct": 80, "game_seconds": 600,
                      "cs": 70, "gold": 1300, "level": 9,
                      "enemy_comp": ["Jinx", "Thresh"],
                      "obj_timers_dict": {"dragon": 30}})
    assert out["my_hp_pct"] == 0.45
    assert out["my_mana_pct"] == 0.8
    assert out["game_time_s"] == 600
    assert out["my_cs"] == 70
    assert out["my_gold"] == 1300
    assert out["my_level"] == 9
    assert out["lane_matchup"] == {"enemy_adc": "Jinx", "enemy_sup": "Thresh"}
    assert out["objective_timers"] == {"dragon": 30}


@pytest.mark.parametrize("junk", [None, "50", float("nan"), float("inf"),
                                  True, [1], 10 ** 400])
def test_convert_junk_numbers_never_raise_and_stay_finite(junk):
    c = CoachIntegration.__new__(CoachIntegration)
    c._wave = WaveTracker()
    c._patch = "current"
    out = c._convert({"hp_pct": junk, "mana_pct": junk, "game_seconds": junk,
                      "cs": junk, "gold": junk, "level": junk,
                      "enemy_comp": junk, "obj_timers_dict": junk})
    for key in ("my_hp_pct", "my_mana_pct", "game_time_s", "my_cs",
                "my_gold", "my_level"):
        val = out[key]
        assert isinstance(val, (int, float)) and not isinstance(val, bool), key
        assert math.isfinite(val), key
    assert out["my_hp_pct"] == 1.0
    assert out["my_level"] == 1
    assert isinstance(out["enemy_comp"], list)
    assert isinstance(out["objective_timers"], dict)
    # A finite state always signs: "" would disable the unchanged-state skip.
    assert c._state_signature(out) != ""


def test_convert_str_enemy_comp_is_not_split_into_letters():
    c = CoachIntegration.__new__(CoachIntegration)
    c._wave = WaveTracker()
    c._patch = "current"
    out = c._convert({"enemy_comp": "Jinx"})
    assert out["lane_matchup"]["enemy_adc"] != "J"


# --------------------------------------------------------------------------
# S144-T-2415 - _should_coach on junk
# --------------------------------------------------------------------------

def _gate():
    c = CoachIntegration.__new__(CoachIntegration)
    c._debounce_s = 3.0
    c._last_coach_time = float("-inf")
    return c


def test_should_coach_none_hp_and_gold_never_raise():
    c = _gate()
    c._last_submitted_state = {"hp_pct": None, "gold": None, "dead_count": None}
    assert c._should_coach({"hp_pct": 40, "gold": "x", "dead_count": None}) in (True, False)


def test_should_coach_none_last_timer_is_no_data_and_triggers():
    c = _gate()
    c._last_submitted_state = {"hp_pct": 50, "gold": 0,
                               "obj_timers_dict": {"dragon": None}}
    assert c._should_coach({"hp_pct": 50, "gold": 0,
                            "obj_timers_dict": {"dragon": 30}}) is True


def test_should_coach_non_dict_timers_never_raise():
    c = _gate()
    c._last_submitted_state = {"hp_pct": 50, "gold": 0, "obj_timers_dict": None}
    assert c._should_coach({"hp_pct": 50, "gold": 0,
                            "obj_timers_dict": ["dragon"]}) is False


def test_should_coach_valid_triggers_unchanged():
    c = _gate()
    c._last_submitted_state = {"hp_pct": 80, "gold": 0,
                               "obj_timers_dict": {"dragon": 200}}
    assert c._should_coach({"hp_pct": 69, "gold": 0,
                            "obj_timers_dict": {"dragon": 200}}) is True
    assert c._should_coach({"hp_pct": 75, "gold": 0,
                            "obj_timers_dict": {"dragon": 200}}) is False
    assert c._should_coach({"hp_pct": 80, "gold": 300,
                            "obj_timers_dict": {"dragon": 200}}) is True
    assert c._should_coach({"hp_pct": 80, "gold": 0,
                            "obj_timers_dict": {"dragon": 60}}) is True


def test_submit_state_junk_last_state_still_submits(tmp_path, monkeypatch):
    c, _ = _make(tmp_path, monkeypatch, client=object())
    started = []
    monkeypatch.setattr(c, "_run_safe", lambda gs: started.append(gs))
    monkeypatch.setattr(cmod.threading, "Thread",
                        lambda target, args, daemon, name:
                        types.SimpleNamespace(start=lambda: target(*args)))
    c._last_submitted_state = {"hp_pct": None, "obj_timers_dict": {"dragon": None}}
    c.submit_state({"hp_pct": 40, "obj_timers_dict": {"dragon": 30}})
    assert len(started) == 1


# --------------------------------------------------------------------------
# S144-T-2416 - a reply without a leading text block still records its cost
# --------------------------------------------------------------------------

def test_empty_reply_records_cost_and_writes_friendly_status(tmp_path, monkeypatch):
    resp = types.SimpleNamespace(content=[], usage=_usage(1000, 0),
                                 stop_reason="refusal")
    cache = _Cache()
    c, tracker = _make(tmp_path, monkeypatch, client=_Client(resp), cache=cache)
    _stub_ds(monkeypatch)
    c._run({"champion": "Jinx", "hp_pct": 50})
    assert len(tracker.calls) == 1
    assert tracker.calls[0]["input_tokens"] == 1000
    assert cache.sets == []
    imm = _artifact(c)["immediate"]
    assert imm.startswith("(coach paused")
    assert "refusal" not in imm


def test_non_text_first_block_reads_the_text_block(tmp_path, monkeypatch):
    resp = types.SimpleNamespace(
        content=[types.SimpleNamespace(type="thinking", thinking="hmm"),
                 types.SimpleNamespace(type="text", text="Action: PUSH WAVE")],
        usage=_usage(900, 40))
    cache = _Cache()
    c, tracker = _make(tmp_path, monkeypatch, client=_Client(resp), cache=cache)
    _stub_ds(monkeypatch)
    c._run({"champion": "Jinx", "hp_pct": 50})
    assert len(tracker.calls) == 1
    assert _artifact(c)["action"] == "PUSH WAVE"
    assert cache.sets == ["Action: PUSH WAVE"]


def test_plain_text_reply_unchanged(tmp_path, monkeypatch):
    resp = types.SimpleNamespace(
        content=[types.SimpleNamespace(type="text", text="Action: FREEZE")],
        usage=_usage(900, 40))
    c, tracker = _make(tmp_path, monkeypatch, client=_Client(resp))
    _stub_ds(monkeypatch)
    c._run({"champion": "Jinx", "hp_pct": 50})
    assert _artifact(c)["action"] == "FREEZE"
    assert tracker.calls[0]["output_tokens"] == 40


# --------------------------------------------------------------------------
# S144-T-2417 - reset_state forgets the previous game
# --------------------------------------------------------------------------

def test_reset_state_drops_previous_game_ds_picks(tmp_path, monkeypatch):
    c, _ = _make(tmp_path, monkeypatch)
    c._last_ds_rows = [{"id": "3031", "name": "Infinity Edge"}]
    c._last_sig = "abc"
    c._last_gs = {"cs": 250}
    c.reset_state()
    assert getattr(c, "_last_ds_rows", None) is None
    assert getattr(c, "_last_sig", None) is None
    assert getattr(c, "_last_gs", None) == {}
    c._write_fields("Action: PUSH")
    art = _artifact(c)
    assert "daemon_slayer_picks" not in art
    assert "cs" not in art


# --------------------------------------------------------------------------
# S144-T-2418 - a poisoned artifact does not black the coach out
# --------------------------------------------------------------------------

def test_non_json_artifact_is_reset_and_written(tmp_path, monkeypatch, caplog):
    c, _ = _make(tmp_path, monkeypatch)
    c.data_file.write_bytes(b"{not json")
    with caplog.at_level(logging.WARNING, logger="coach"):
        c._write_fields("Action: PUSH")
    assert _artifact(c)["action"] == "PUSH"
    assert any("unreadable" in r.getMessage() for r in caplog.records)


def test_non_utf8_artifact_is_reset_and_written(tmp_path, monkeypatch):
    c, _ = _make(tmp_path, monkeypatch)
    c.data_file.write_bytes(b"\xff\xfe\x00junk")
    c._write_fields("Action: PUSH")
    assert _artifact(c)["action"] == "PUSH"


@pytest.mark.parametrize("bad_log", [{"a": 1}, 7, None])
def test_non_list_log_is_replaced_not_fatal(tmp_path, monkeypatch, bad_log):
    c, _ = _make(tmp_path, monkeypatch)
    c.data_file.write_text(json.dumps({"log": bad_log, "pregame": "keep"}),
                           encoding="utf-8")
    c._write_fields("Immediate: back off")
    art = _artifact(c)
    assert isinstance(art["log"], list) and len(art["log"]) == 1
    assert art["log"][0].endswith("back off")
    assert art["pregame"] == "keep"


def test_str_log_still_wrapped(tmp_path, monkeypatch):
    c, _ = _make(tmp_path, monkeypatch)
    c.data_file.write_text(json.dumps({"log": "old"}), encoding="utf-8")
    c._write_fields("Immediate: go")
    assert _artifact(c)["log"][0] == "old"


# --------------------------------------------------------------------------
# S144-T-2419 - R5 self-HP reaches the SR dispatch
# --------------------------------------------------------------------------

def test_sr_dispatch_gets_numeric_caster_hp(tmp_path, monkeypatch):
    resp = types.SimpleNamespace(
        content=[types.SimpleNamespace(type="text", text="Action: FREEZE")],
        usage=_usage())
    c, _ = _make(tmp_path, monkeypatch, client=_Client(resp))
    seen = _stub_ds(monkeypatch)
    c._run({"champion": "Jinx", "hp": "300/1000 (30%)", "hp_abs": 300,
            "hp_max": 1000, "hp_pct": 30, "level": 9})
    assert len(seen) == 1
    assert seen[0]["caster_hp"] == 300
    assert seen[0]["caster_hp_max"] == 1000


def test_sr_dispatch_numeric_hp_still_used_without_hp_abs(tmp_path, monkeypatch):
    resp = types.SimpleNamespace(
        content=[types.SimpleNamespace(type="text", text="Action: FREEZE")],
        usage=_usage())
    c, _ = _make(tmp_path, monkeypatch, client=_Client(resp))
    seen = _stub_ds(monkeypatch)
    c._run({"champion": "Jinx", "hp": 450, "hp_max": 1000})
    assert seen[0]["caster_hp"] == 450


# --------------------------------------------------------------------------
# S144-T-2420 - coach_settings.json validation
# --------------------------------------------------------------------------

def test_settings_junk_values_keep_defaults(tmp_path):
    p = tmp_path / "coach_settings.json"
    p.write_text(json.dumps({"debounce_seconds": "3", "timeout_seconds": None,
                             "model": 5}), encoding="utf-8")
    assert cmod._load_settings(p) == {}
    for bad in ({"debounce_seconds": -1}, {"debounce_seconds": float("inf")},
                {"debounce_seconds": True}, {"timeout_seconds": 0},
                {"timeout_seconds": 10 ** 6}, {"model": "  "}):
        p.write_text(json.dumps(bad), encoding="utf-8")
        assert cmod._load_settings(p) == {}, bad


def test_settings_valid_values_apply(tmp_path):
    p = tmp_path / "coach_settings.json"
    p.write_text(json.dumps({"debounce_seconds": 5, "timeout_seconds": 30,
                             "model": "claude-haiku-x"}), encoding="utf-8")
    assert cmod._load_settings(p) == {"debounce_s": 5, "timeout_s": 30,
                                      "model": "claude-haiku-x"}


@pytest.mark.parametrize("raw", [b"[1, 2]", b"{oops", b"\xff\xfe"])
def test_settings_unreadable_file_is_defaults(tmp_path, raw):
    p = tmp_path / "coach_settings.json"
    p.write_bytes(raw)
    assert cmod._load_settings(p) == {}


def test_settings_missing_file_is_defaults(tmp_path):
    assert cmod._load_settings(tmp_path / "absent.json") == {}


# --------------------------------------------------------------------------
# S144-T-2421 - a submit during an in-flight call is not consumed
# --------------------------------------------------------------------------

def test_submit_while_call_in_flight_does_not_consume_trigger(tmp_path, monkeypatch):
    c, _ = _make(tmp_path, monkeypatch, client=object())
    spawned = []
    monkeypatch.setattr(cmod.threading, "Thread",
                        lambda **kw: spawned.append(kw) or types.SimpleNamespace(start=lambda: None))
    c._lock.acquire()
    try:
        c.submit_state({"hp_pct": 20})
    finally:
        c._lock.release()
    assert c._last_submitted_state == {}
    assert c._last_coach_time == float("-inf")
    assert spawned == []
    c.submit_state({"hp_pct": 20})
    assert c._last_submitted_state == {"hp_pct": 20}
    assert len(spawned) == 1


# --------------------------------------------------------------------------
# S144-Q-542 - an equal signature never keeps a status or a lost write up
# --------------------------------------------------------------------------

_SAME = {"champion": "Jinx", "hp_pct": 50}
_OTHER = {"champion": "Jinx", "hp_pct": 20}


def _coach_replies(tmp_path, monkeypatch, *replies):
    """Return a coach whose model calls give ``replies``; the cache misses."""
    left = list(replies)

    def _create(**_kw):
        reply = left.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return types.SimpleNamespace(
            content=[types.SimpleNamespace(type="text", text=reply)],
            usage=_usage(900, 40))

    client = types.SimpleNamespace(messages=types.SimpleNamespace(create=_create))
    c, _ = _make(tmp_path, monkeypatch, client=client)
    _stub_ds(monkeypatch)
    return c, left


def test_a_state_seen_before_a_failed_call_is_coached_again(tmp_path, monkeypatch):
    c, left = _coach_replies(tmp_path, monkeypatch, "Immediate: freeze",
                             RuntimeError("upstream"), "Immediate: freeze")
    c._run_safe(dict(_SAME))
    c._run_safe(dict(_OTHER))
    assert _artifact(c)["immediate"] == "(coach paused)"
    c._run_safe(dict(_SAME))
    assert left == []
    assert _artifact(c)["immediate"] == "freeze"


def test_a_state_whose_advice_was_not_written_is_coached_again(tmp_path, monkeypatch):
    c, left = _coach_replies(tmp_path, monkeypatch, "Immediate: freeze",
                             "Immediate: freeze")
    real, held = cmod.atomic_write_text, [True]

    def _write(path, text):
        if held:
            raise PermissionError("held by a reader")
        real(path, text)

    monkeypatch.setattr(cmod, "atomic_write_text", _write)
    c._run_safe(dict(_SAME))
    assert not c.data_file.exists()
    held.clear()
    c._run_safe(dict(_SAME))
    assert left == []
    assert _artifact(c)["immediate"] == "freeze"


def test_an_unchanged_state_still_costs_one_call(tmp_path, monkeypatch):
    c, left = _coach_replies(tmp_path, monkeypatch, "Immediate: freeze", "unused")
    c._run_safe(dict(_SAME))
    c._run_safe(dict(_SAME))
    assert left == ["unused"]
