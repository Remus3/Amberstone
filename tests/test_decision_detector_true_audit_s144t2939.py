"""core/decision_detector.py second true-audit pass (S144-T-2938 half, 2939..2943).

Measured before the fix, on synthetic snapshots:

1. After a Dragon Soul or an Elder take, the contest prompt still announced an
   elemental "Dragon in 50s", and an Elder take was timed as a drake take.
2. NaN, infinity or an int past float range in the clock, an event time, HP or
   missing_for_s raised out of up to five detectors; a missing currentHealth
   prompted "0% HP - back or stay?"; events stamped after the clock counted as
   "in the last 20s".
3. vision_state.json was used at any age, so a file left by a past game named
   that game's enemies as missing in this one.
4. An answered prompt came back after the 30 s min-gap, while its detector was
   still firing, and used a second slot of the per-game cap.
5. A choice json cannot serialize was dropped from pending and never logged; a
   null expires_at_game_time raised out of reconcile on every tick; an
   unreadable clock cleared the per-game cap like a new match.
"""
from __future__ import annotations

import json
import time

import pytest

import core.decision_detector as dd
from core.decision_detector import DECISION_REGISTRY, Decision, DecisionLoop, DecisionStore

NAN = float("nan")
INF = float("inf")
HUGE = 10 ** 400

FOG = {"enemies": {
    "FoeA": {"missing_for_s": 30, "last_seen_zone": "mid"},
    "FoeB": {"missing_for_s": 30, "last_seen_zone": "top"},
}}
PLAYERS = [
    {"summonerName": "Me", "championName": "Ahri", "team": "ORDER"},
    {"summonerName": "Pal", "championName": "Jinx", "team": "ORDER"},
    {"summonerName": "FoeA", "championName": "Zed", "team": "CHAOS",
     "summonerSpells": {"summonerSpellOne": {"displayName": "Smite"}}},
    {"summonerName": "FoeB", "championName": "Lux", "team": "CHAOS"},
]


def _snap(game_time, events=(), hp=(900.0, 1000.0)) -> dict:
    return {
        "gameData": {"gameTime": game_time, "gameMode": "CLASSIC"},
        "activePlayer": {"summonerName": "Me", "championStats": {
            "currentHealth": hp[0], "maxHealth": hp[1]}},
        "allPlayers": PLAYERS,
        "events": {"Events": [dict(e, EventID=i) for i, e in enumerate(events)]},
    }


def _drake(t, killer="Me", kind="Fire") -> dict:
    return {"EventName": "DragonKill", "EventTime": t, "KillerName": killer,
            "DragonType": kind}


def _baron(t) -> dict:
    return {"EventName": "BaronKill", "EventTime": t, "KillerName": "Me"}


def _kill(t, killer="Me", victim="FoeA") -> dict:
    return {"EventName": "ChampionKill", "EventTime": t, "KillerName": killer,
            "VictimName": victim}


def _contest(snap):
    return dd.detect_objective_contest_with_missing(snap, FOG)


# -- 1. no elemental drake after a soul ----------------------------------------

# Baron taken at 1700 keeps the Baron window shut at 1750 (next 2060).
_FOUR = (320, 640, 960, 1500)


class TestNoDrakeAfterSoul:

    @pytest.mark.parametrize("killer", ["Me", "Pal", "FoeA", "Zed"])
    def test_soul_ends_the_drake_contest(self, killer):
        snap = _snap(1750.0, [_drake(t, killer) for t in _FOUR] + [_baron(1700)])
        assert _contest(snap) is None
        # The window belongs to no objective now, so a roam may be offered.
        assert dd.detect_lane_roam_window(snap, FOG) is not None
        assert dd.detect_jungler_gank_likely(snap, FOG) is not None

    def test_soul_ends_the_postfight_drake(self):
        snap = _snap(1790.0, [_drake(t) for t in _FOUR] + [_baron(1700)]
                     + [_kill(t) for t in (1780, 1782, 1784)])
        assert dd.detect_postfight_objective(snap, FOG) is None

    @pytest.mark.parametrize("kind", ["Elder", " elder "])
    def test_elder_take_is_not_a_drake_take(self, kind):
        assert _contest(_snap(1750.0, [_drake(1500, "Minion", kind), _baron(1700)])) is None

    @pytest.mark.parametrize("killers", [
        ("Me", "Me", "FoeA", "FoeA"), ("Me", "Me", "Me", "FoeA"),
        ("Me", "Me", "Me", "Nobody"),
    ])
    def test_four_drakes_without_one_owner_keep_the_drake(self, killers):
        snap = _snap(1750.0, list(map(_drake, _FOUR, killers))
                     + [_baron(1700)])
        d = _contest(snap)
        assert d is not None
        assert d.id == "objective_contest:Dragon:1800"

    def test_baron_contest_survives_a_soul(self):
        d = _contest(_snap(2030.0, [_drake(t) for t in _FOUR] + [_baron(1700)]))
        assert d is not None
        assert d.context["objective"] == "Baron"


# -- 2. junk numbers -----------------------------------------------------------

@pytest.mark.parametrize("junk", [NAN, INF, -INF, HUGE, True, "12", None])
class TestJunkNumbers:

    def test_no_detector_raises(self, junk):
        fog = {"enemies": {n: {"missing_for_s": junk, "last_seen_zone": ["x"]}
                           for n in ("FoeA", "FoeB")}}
        snaps = [
            _snap(junk),
            _snap(1750.0, [_drake(junk), _baron(junk), _kill(junk), _kill(junk, "FoeA", "Me")]),
            _snap(1000.0, hp=(junk, 1000.0)), _snap(1000.0, hp=(100.0, junk)),
            _snap(1780.0, [_drake(1500), _baron(1700)]),
        ]
        for snap in snaps:
            for fn in DECISION_REGISTRY:
                for vision in (FOG, fog):
                    d = fn(snap, vision)
                    if d is not None:
                        json.dumps(d.to_dict(), allow_nan=False)

    def test_junk_kill_time_does_not_mask_the_real_one(self, junk):
        d = _contest(_snap(1750.0, [_drake(junk), _drake(1500), _baron(1700)]))
        assert d is not None
        assert d.id == "objective_contest:Dragon:1800"

    def test_junk_missing_for_shows_no_seconds(self, junk):
        fog = {"enemies": {n: {"missing_for_s": junk} for n in ("FoeA", "FoeB")}}
        d = dd.detect_objective_contest_with_missing(_snap(260.0), fog)
        assert d is not None
        assert d.context["missing_enemies"] == ["FoeA (?)", "FoeB (?)"]

    def test_junk_hp_is_not_zero_hp(self, junk):
        assert dd.detect_low_hp_backable(_snap(1000.0, hp=(junk, 1000.0)), {}) is None


def test_negative_missing_for_shows_no_seconds():
    fog = {"enemies": {n: {"missing_for_s": -5} for n in ("FoeA", "FoeB")}}
    d = dd.detect_objective_contest_with_missing(_snap(260.0), fog)
    assert d.context["missing_enemies"] == ["FoeA (?)", "FoeB (?)"]


def test_low_hp_positive_control_and_zero():
    assert dd.detect_low_hp_backable(_snap(1000.0, hp=(100.0, 1000.0)), {}) is not None
    assert dd.detect_low_hp_backable(_snap(1000.0, hp=(0.0, 1000.0)), {}) is None


class TestEventsAfterTheClock:

    def test_deaths(self):
        at = lambda t0: _snap(1000.0, [_kill(t, "FoeA", "Me") for t in (t0, t0 + 10)])  # noqa: E731
        assert dd.detect_throwing_lead(at(960), {}) is not None
        assert dd.detect_throwing_lead(at(5000), {}) is None
        low = at(5000)
        low["activePlayer"]["championStats"]["currentHealth"] = 100.0
        assert dd.detect_low_hp_backable(low, {}).context["alive_for_s"] == 1000.0

    def test_kills(self):
        at = lambda t0: _snap(1000.0, [_drake(700)] + [_kill(t0 + i) for i in range(3)])  # noqa: E731
        assert dd.detect_postfight_objective(at(990), {}) is not None
        assert dd.detect_postfight_objective(at(5000), {}) is None

    def test_a_take_after_the_clock_leaves_the_spawn_unknown(self):
        kw = {"name": "Dragon", "first_at": 300.0, "respawn": 300.0,
              "kill_event": "DragonKill"}
        assert dd._next_objective_spawn([_drake(900)], 290.0, **kw) is None
        # A take up to 2 s ahead is ordinary rounding, as in the served callouts.
        assert dd._next_objective_spawn([_drake(900)], 899.0, **kw) == 1200.0


# -- 3. vision_state.json freshness --------------------------------------------

class TestVisionStateAge:

    @pytest.fixture
    def read(self, tmp_path, monkeypatch):
        path = tmp_path / "vision_state.json"
        monkeypatch.setattr(dd, "_VISION_STATE", path)

        def _read(doc):
            path.write_text(json.dumps(doc), encoding="utf-8")
            return DecisionLoop(store=object())._read_vision_state()
        return _read

    def test_fresh_file_is_used(self, read):
        doc = {"t_now": time.time() - 1.0, **FOG}
        assert read(doc) == doc

    @pytest.mark.parametrize("age", [60.0, -3600.0])
    def test_stale_or_future_file_is_no_vision(self, read, age):
        assert read({"t_now": time.time() - age, **FOG}) == {}

    @pytest.mark.parametrize("doc", [FOG, {"t_now": None, **FOG}, [], "x", None])
    def test_unstamped_or_wrong_shaped_file_is_no_vision(self, read, doc):
        assert read(doc) == {}


# -- 4 + 5. store and loop -----------------------------------------------------

def _decision(did="objective_contest:Dragon:1800", created=100.0) -> Decision:
    return Decision(id=did, type="t", title="t", subtitle="s", options=["a", "b"],
                    created_at_unix=created, created_at_game_time=0.0,
                    expires_at_game_time=9000.0)


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setattr(dd, "_LOCK_PATH", tmp_path / "decisions.lock")
    return DecisionStore(pending_path=tmp_path / "pending.json",
                         log_path=tmp_path / "log.jsonl")


class TestAnsweredDecisionStaysAnswered:

    @pytest.fixture
    def clock(self, monkeypatch):
        mono = [1000.0]
        monkeypatch.setattr(dd.time, "monotonic", lambda: mono[0])
        return mono

    def _tick(self, loop, store, created):
        kept = loop._apply_rate_cap([_decision(created=created)])
        store.reconcile(kept, 1750.0)
        return [d["id"] for d in store.list_pending()]

    def test_answer_holds_for_the_rest_of_the_window(self, store, clock):
        loop = DecisionLoop(store=store)
        assert self._tick(loop, store, 100.0)
        # The dashboard answers through its own DecisionStore.
        assert DecisionStore(store._pending_path, store._log_path).record_choice(
            "objective_contest:Dragon:1800", "a")
        for created in (131.0, 170.0):
            clock[0] += 35.0
            assert self._tick(loop, store, created) == []
            # Known answered now; the log is not read again.
            store._log_path.unlink(missing_ok=True)
        assert loop._game_decisions == 1

    def test_unanswered_decision_may_return(self, store, clock):
        loop = DecisionLoop(store=store)
        assert self._tick(loop, store, 100.0)
        store.reconcile([], 1750.0)      # the condition lifted, nobody answered
        clock[0] += 35.0
        assert self._tick(loop, store, 135.0)

    def test_an_answer_from_an_earlier_game_does_not_count(self, store, clock):
        store.reconcile([_decision(created=5.0)], 1750.0)
        assert store.record_choice("objective_contest:Dragon:1800", "a")
        loop = DecisionLoop(store=store)
        assert self._tick(loop, store, 100.0)
        store.reconcile([], 1750.0)
        clock[0] += 35.0
        assert self._tick(loop, store, 135.0)

    def test_answered_since_skips_junk_log_lines(self, store):
        did = "objective_contest:Dragon:1800"
        assert store.answered_since(did, 0.0) is False       # no log yet
        store._log_path.write_bytes(
            b'\xff\xfe "' + did.encode() + b'"\n[]\n{"id": "' + did.encode()
            + b'"}\n{"id": "' + did.encode() + b'", "created_at_unix": 7}\n')
        assert store.answered_since(did, 7.0) is True
        assert store.answered_since(did, 8.0) is False
        assert store.answered_since("objective_contest:Dragon:18", 0.0) is False


class TestStoreJunk:

    @pytest.mark.parametrize("bad", [NAN, object()])
    def test_unserializable_choice_stays_pending(self, store, bad):
        store.reconcile([_decision()], 0.0)
        assert store.record_choice(_decision().id, "a", extra={"x": bad}) is None
        assert [d["id"] for d in store.list_pending()] == [_decision().id]
        assert not store._log_path.exists()

    @pytest.mark.parametrize("bad", [None, "soon", []])
    def test_junk_expiry_is_repaired(self, store, bad):
        store._write_pending([{"id": _decision().id, "expires_at_game_time": bad}])
        store.reconcile([_decision()], 50.0)
        assert store.list_pending()[0]["expires_at_game_time"] == 9000.0


class TestLoopClock:

    def _run(self, store, monkeypatch, times):
        loop = DecisionLoop(store=store, poll_interval_s=0.0)
        monkeypatch.setattr(dd, "DECISION_REGISTRY", [])
        monkeypatch.setattr(dd, "_VISION_STATE", store._pending_path.parent / "none.json")
        loop._write_heartbeat = lambda: None
        feed = iter(times)

        def _fetch():
            t = next(feed, None)
            if t is None:
                loop._stop.set()
                return None, 0.0
            return _snap(t), 0.0
        loop._fetch_snapshot = _fetch
        loop._game_decisions = 3
        loop._answers_from["x"] = 1.0
        loop._answered.add("x")
        loop._loop()
        return loop

    @pytest.mark.parametrize("junk", [NAN, "12:34", HUGE])
    def test_unreadable_clock_is_not_a_new_match(self, store, monkeypatch, junk):
        loop = self._run(store, monkeypatch, [900.0, junk, 901.0])
        assert (loop._game_decisions, loop._answered) == (3, {"x"})
        assert loop.heartbeat()["counter"] == 3
        assert loop.heartbeat()["game_time"] == 901.0

    @pytest.mark.parametrize("times", [[900.0, 10.0], [900.0, NAN, 10.0]])
    def test_new_match_clears_the_per_game_state(self, store, monkeypatch, times):
        loop = self._run(store, monkeypatch, times)
        assert (loop._game_decisions, loop._answered, loop._answers_from) == (0, set(), {})
