"""RM-2241: every TFT round is recorded once, whatever happens to RC meanwhile.

`tft/sources/recorder.py` runs the two file sources on one background thread.
Most tests drive its passes directly over a whole synthetic game
(tests/_tft_round_replay.py); the last ones run the real thread and worker.
"""
from __future__ import annotations

import contextlib
import copy
import queue
import sqlite3
import threading
import time

import pytest

from core import tft_worker
from dashboard import routes_tft
from ops.fleet_kit import fleet_test_guard
from tests._tft_round_replay import LOCAL_ID, LOCAL_ROW, T0, make_game, make_short_round, put
from tft.rounds import schema as rs
from tft.rounds import store as st
from tft.sources import recorder as rr


class Rig:
    """The client's two files, a clock, and a recorder that can be restarted."""

    def __init__(self, tmp_path, monkeypatch):
        self.db = tmp_path / "data" / "tft" / "tft_rounds.db"
        self.eog = tmp_path / "client" / "TFTEoGStats.json"
        self.eog.parent.mkdir()
        self.log = self.eog.with_name("TFT.log")
        self.client = {"verdict": True, "game_id": "", "summoner_id": LOCAL_ID}
        monkeypatch.setenv("RC_STATE_ROOT", str(tmp_path))
        monkeypatch.setattr(rr.p0, "eog_stats_path", lambda: self.eog)
        monkeypatch.setattr(rr.p0, "client_log_state", lambda: dict(self.client))
        monkeypatch.setattr(rr, "_TURN", rr._Turn())
        self.now = T0
        self.rec = None

    def start(self):
        self.rec = rr.RoundRecorder(clock=lambda: self.now)

    def stop(self):
        self.rec._last_pass()
        self.rec._finish()
        self.rec = None

    def show(self, game, step, log=None):
        """The files as they are just after one rewrite, then one pass."""
        self.now = game.zero + step.length + 4.0  # the log is written out by now
        self.log.write_bytes(game.log_bytes(step.length) if log is None else log)
        put(self.eog, step.doc, game.zero + step.length)
        self.rec._pass()

    def play(self, game, steps=None):
        for step in game.steps if steps is None else steps:
            self.show(game, step)

    def end(self, game):
        """The log goes on after the last rewrite; then the recorder stops."""
        self.now = game.zero + game.steps[-1].length + 20.0
        self.log.write_bytes(game.log_bytes())
        self.stop()

    def matches(self):
        store = st.RoundStore.open(self.db, readonly=True)
        return [store.get_match(m["match_id"], strict=True)
                for m in reversed(store.list_matches(strict=True))]


@pytest.fixture
def rig(tmp_path, monkeypatch):
    r = Rig(tmp_path, monkeypatch)
    r.start()
    yield r
    if r.rec is not None:
        r.stop()


def _content(doc):
    """What a match holds, without row ids and in an order of its own."""
    def clean(rows):
        return sorted(repr(sorted((k, v) for k, v in r.items() if k != "id")) for r in rows)

    keep = ("round_seq", "hp_start", "hp_end", "combat_ts", "capture")
    return (doc["match"], clean(doc["players"]), clean(doc["events"]), doc["capture"],
            [({k: r[k] for k in keep}, clean(r["players"]), clean(r["units"]),
              clean(r["events"]), clean(r["obs"])) for r in doc["rounds"]])


def _starts(doc):
    """How many combat-start rewrites each round holds."""
    return [sum(e["kind"] == "eog_rewrite" and "at" not in e["payload"] for e in r["events"])
            for r in doc["rounds"]]


# ---------------------------------------------------------------- a whole game


def test_a_whole_game_fills_every_round_once(rig):
    game = make_game()
    rig.play(game)
    rig.end(game)
    (doc,) = rig.matches()
    assert [r["round_seq"] for r in doc["rounds"]] == list(range(1, game.rounds + 1))
    assert _starts(doc) == [1] * game.rounds
    assert [r["hp_start"] for r in doc["rounds"]] == game.local_hp
    assert [len(r["players"]) for r in doc["rounds"]] == [0] + [8] * (game.rounds - 1)
    assert doc["capture"] == {"rounds": game.rounds, "complete": game.rounds, "partial": 0,
                              "missed_start": False}
    assert doc["match"]["ended_at"] == game.zero + game.steps[-1].length
    local = next(p for p in doc["players"] if p["is_local"])
    assert doc["match"]["placement"] == local["final_standing"]
    assert sorted(p["final_standing"] for p in doc["players"]) == list(range(1, 9))


def test_every_log_line_lands_in_the_round_it_belongs_to(rig):
    game = make_game()
    rig.play(game)
    rig.end(game)
    (doc,) = rig.matches()
    for r in doc["rounds"][1:]:
        phases = [e["payload"]["phase"] for e in r["events"] if e["kind"] == "phase"]
        assert phases.count("PlanningDeparture") == phases.count("CombatDeparture") == 1
    stored = [e for r in doc["rounds"] for e in r["events"] if e["kind"] == "phase"]
    assert len(stored) == len(game.log)


def test_nobody_is_named_in_the_store(rig):
    game = make_game()
    rig.play(game)
    rig.end(game)
    raw = b"".join(p.read_bytes() for p in rig.db.parent.glob("tft_rounds.db*"))
    assert b"DA_18_Shen" in raw
    for row in game.steps[0].doc["statsBlock"]["players"]:
        assert row["riotIdGameName"].encode() not in raw
        assert str(row["playerId"]).encode() not in raw


# ---------------------------------------------------------------- restarts and gaps


def test_a_restart_after_every_rewrite_changes_nothing(rig):
    game = make_game()
    for step in game.steps:
        rig.show(game, step)
        rig.stop()
        rig.start()
        rig.show(game, step)  # the new process sees the same file again
    rig.end(game)
    (cut,) = rig.matches()
    rig.db.unlink()
    rig.start()
    rig.play(game)
    rig.end(game)
    (whole,) = rig.matches()
    assert _content(cut) == _content(whole)


def test_rounds_missed_while_rc_was_down_are_not_hidden(rig):
    game = make_game()
    starts = [s for s in game.steps if not s.elimination]
    rig.play(game, starts[:5])
    rig.stop()
    rig.start()
    rig.play(game, starts[8:12])
    rig.stop()
    (doc,) = rig.matches()
    assert [r["round_seq"] for r in doc["rounds"]] == list(range(1, 10))
    assert [r["capture"] for r in doc["rounds"]] == (
        ["complete"] * 4 + ["partial"] + ["complete"] * 3 + ["open"])
    assert doc["match"]["ended_at"] is None


def test_one_missed_round_shows_in_the_log(rig):
    game = make_game()
    starts = [s for s in game.steps if not s.elimination]
    at = next(i for i in range(2, 9) if starts[i + 1].length - starts[i - 1].length < 140)
    rig.play(game, starts[:at] + starts[at + 1:9])
    rig.stop()
    (doc,) = rig.matches()
    partial = [r["round_seq"] for r in doc["rounds"] if r["capture"] == "partial"]
    assert partial == [at]


def test_a_recording_that_began_late_says_so(rig):
    game = make_game()
    rig.play(game, game.steps[8:])
    rig.end(game)
    (doc,) = rig.matches()
    assert doc["capture"]["missed_start"] is True
    assert _starts(doc) == [1] * len(doc["rounds"])


def test_a_rotated_or_cut_log_adds_no_event_twice(rig):
    game = make_game()
    for i, step in enumerate(game.steps):
        full = game.log_bytes(step.length)
        cut = {10: b"", 11: full[: len(full) // 2 - 7]}  # truncated, then torn mid-line
        rig.show(game, step, cut.get(i))
    rig.end(game)
    (doc,) = rig.matches()
    keys = [(e["ts"], e["payload"]["phase"]) for r in doc["rounds"] for e in r["events"]
            if e["kind"] == "phase"]
    assert len(keys) == len(set(keys)) == len(game.log)


# ---------------------------------------------------------------- a missed elimination


def _seqs(doc):
    return [(r["round_seq"], r["capture"]) for r in doc["rounds"]]


def _out_in(doc):
    return [p["eliminated_round_seq"] for p in doc["players"] if p["eliminated_round_seq"]]


@pytest.mark.parametrize("gap", [38, 41, 45, 60])
def test_a_missed_elimination_never_swallows_the_next_round(rig, gap):
    game = make_short_round(gap)
    rig.play(game)
    rig.stop()
    (doc,) = rig.matches()
    assert _seqs(doc) == [(1, "complete"), (2, "complete"), (3, "complete"), (4, "open")]
    assert _starts(doc) == [1] * 4
    assert _out_in(doc) == [2]  # the combat before the start that first shows it


@pytest.mark.parametrize("phase", ["PlanningDeparture", "CombatDeparture"])
def test_either_log_line_alone_tells_the_next_combat(rig, phase):
    game = make_short_round(41)
    game.log = [(at, p) for at, p in game.log if p == phase]
    rig.play(game)
    rig.stop()
    assert _starts(rig.matches()[0]) == [1] * 4


@pytest.mark.parametrize("late", [37, 40, 50])
def test_a_late_elimination_still_ends_its_round(rig, late):
    game = make_short_round(late + 20, out_after=late)
    rig.play(game)
    rig.stop()
    (doc,) = rig.matches()
    assert _seqs(doc) == [(1, "complete"), (2, "complete"), (3, "complete"), (4, "open")]
    assert _out_in(doc) == [2]


def test_a_rewrite_waits_for_the_log_that_explains_it(rig):
    game = make_short_round(41)
    rig.play(game, game.steps[:2])
    step = game.steps[2]
    rig.now = game.zero + step.length + 0.5
    put(rig.eog, step.doc, game.zero + step.length)
    rig.log.write_bytes(game.log_bytes(step.length - 30))  # not written out yet
    rig.rec._pass()
    assert rig.rec._ingest.stats["rounds"] == 2
    rig.log.write_bytes(game.log_bytes(step.length))
    rig.rec._pass()
    assert rig.rec._ingest.stats["rounds"] == 3
    rig.play(game, game.steps[3:])
    rig.stop()
    assert _starts(rig.matches()[0]) == [1] * 4


def test_without_a_log_a_doubtful_rewrite_marks_its_round_partial(rig):
    game = make_short_round(45)
    game.log = []
    for step in game.steps:
        rig.show(game, step)
        rig.log.unlink()
    rig.stop()
    (doc,) = rig.matches()
    # nothing says which it was: no round is invented, and the one it was filed
    # under does not claim to be whole
    assert _seqs(doc) == [(1, "complete"), (2, "partial"), (3, "open")]
    assert _starts(doc) == [1] * 3


def test_a_round_first_seen_at_its_elimination_is_partial(rig):
    game = make_short_round(66, out_after=30)
    rig.play(game, [s for s in game.steps if s.elimination or s.round_seq != 3])
    rig.stop()
    (doc,) = rig.matches()
    assert [c for _, c in _seqs(doc)] == ["partial", "partial", "complete", "open"]


# ---------------------------------------------------------------- which games


def test_two_games_back_to_back_and_the_first_one_abandoned(rig):
    one, two = make_game(), make_game(5_000_000_778, T0 + 1000.0)
    rig.play(one, one.steps[:9])
    rig.play(two)
    rig.end(two)
    first, second = rig.matches()
    assert first["match"]["ended_at"] == one.zero + one.steps[8].length
    assert first["match"]["placement"] is None
    assert [r["capture"] for r in first["rounds"]] == ["complete"] * 8 + ["partial"]
    assert _starts(second) == [1] * two.rounds
    assert second["capture"]["complete"] == two.rounds


def test_a_game_abandoned_in_an_earlier_run_is_closed_by_the_next_game(rig):
    one, two = make_game(), make_game(5_000_000_778, T0 + 9000.0)
    rig.play(one, one.steps[:6])
    rig.stop()
    assert rig.matches()[0]["match"]["ended_at"] is None  # RC may have been restarted
    rig.start()
    rig.play(two, two.steps[:3])
    assert rig.rec._store.flush()
    first, second = rig.matches()
    assert first["match"]["ended_at"] == one.zero + one.steps[5].length
    assert second["match"]["ended_at"] is None


def test_the_local_player_out_ends_the_match_at_stop(rig):
    game = make_game()
    last = next(i for i, s in enumerate(game.steps)
                if s.doc["statsBlock"]["players"][LOCAL_ROW]["health"] <= 0 and i)
    last = max(last, 1)
    rig.play(game, game.steps[:last + 1])
    rig.stop()
    (doc,) = rig.matches()
    assert doc["match"]["placement"] == game.steps[last].doc[
        "statsBlock"]["players"][LOCAL_ROW]["ffaStanding"]
    assert doc["rounds"][-1]["capture"] == "complete"
    assert (doc["rounds"][-1]["hp_end"], doc["rounds"][-1]["hp_end_src"]) == (0, "eog_file")


def test_a_spectated_game_is_not_recorded(rig):
    rig.play(make_game(ids=[800_000 + i for i in range(8)]))
    assert rig.rec._ingest.stats["not_local"] > 0
    assert rig.matches() == []


def test_a_game_already_finished_when_rc_started_is_not_recorded(rig):
    game = make_game()
    rig.play(game, game.steps[-1:])
    assert rig.rec._ingest.stats["finished_unseen"] == 1
    assert rig.matches() == []


def test_the_file_another_game_left_behind_is_not_recorded(rig):
    game = make_game()
    rig.client["game_id"] = "5000000999"  # what the client says is being played
    rig.now = T0 + 5000.0
    rig.stop()
    rig.start()  # this recorder began long after the file was written
    step = game.steps[4]
    put(rig.eog, step.doc, rig.now - 60.0)
    rig.rec._pass()
    assert rig.rec._ingest.stats["not_accepted"] == 1
    rig.stop()
    rig.client["game_id"] = str(step.doc["gameId"])  # a restart in that very game
    rig.start()
    rig.rec._pass()
    assert rig.rec._ingest.stats["rounds"] == 1


def test_a_replayed_file_of_a_recorded_game_adds_nothing(rig):
    game = make_game()
    rig.play(game)
    rig.end(game)
    before = _content(rig.matches()[0])
    rig.start()
    again = copy.deepcopy(game)
    for step in again.steps[1:]:
        step.doc["statsBlock"]["gameLengthSeconds"] += 3  # the same game, another clock
    rig.play(again)
    rig.stop()
    (doc,) = rig.matches()
    assert _content(doc)[4] == before[4]


# ---------------------------------------------------------------- the store fails


def _sql(db, *statements):
    conn = sqlite3.connect(db, timeout=30, isolation_level=None)
    try:
        for s in statements:
            conn.execute(s)
    finally:
        conn.close()


def test_a_locked_database_loses_no_round(rig, monkeypatch):
    monkeypatch.setattr(st, "BUSY_TIMEOUT_MS", 50)
    monkeypatch.setattr(rr, "FLUSH_S", 0.3)
    game = make_game()
    rig.play(game, game.steps[:4])
    lock = sqlite3.connect(rig.db, isolation_level=None)
    lock.execute("BEGIN IMMEDIATE")
    rig.play(game, game.steps[4:9])
    lock.execute("ROLLBACK")
    lock.close()
    rig.play(game, game.steps[9:])
    assert rig.rec.stats["rewritten"] > 0
    rig.end(game)
    (doc,) = rig.matches()
    assert _starts(doc) == [1] * game.rounds
    assert [r["hp_start"] for r in doc["rounds"]] == game.local_hp
    assert doc["capture"]["complete"] == game.rounds
    phases = [e for r in doc["rounds"] for e in r["events"] if e["kind"] == "phase"]
    assert len(phases) == len(game.log)


@pytest.mark.parametrize("table", ["event", "player_round", "round", "match"])
def test_rows_the_database_refuses_are_written_later(rig, table):
    # what a full disk looks like to the writer: some statements fail for a while
    game = make_game()
    split = 0 if table == "match" else 5
    rig.play(game, game.steps[:1])
    if table == "match":
        rig.stop()
        _sql(rig.db, "DELETE FROM match", "DELETE FROM round", "DELETE FROM event",
             "DELETE FROM player", "DELETE FROM obs")
        rig.start()
    else:
        rig.play(game, game.steps[1:split])
    _sql(rig.db, f"CREATE TRIGGER full BEFORE INSERT ON {table} "
                 "BEGIN SELECT RAISE(ABORT, 'database or disk is full'); END")
    rig.play(game, game.steps[split:split + 3])
    _sql(rig.db, "DROP TRIGGER full")
    rig.play(game, game.steps[split + 3:])
    rig.end(game)
    (doc,) = rig.matches()
    assert _starts(doc) == [1] * game.rounds
    assert [r["hp_start"] for r in doc["rounds"]] == game.local_hp


def test_a_store_written_by_newer_code_is_left_alone(rig):
    st.RoundStore.open(rig.db).close()
    _sql(rig.db, f"UPDATE schema_meta SET value = '{rs.SCHEMA_VERSION + 1}' "
                 "WHERE key = 'schema_version'")
    before = rig.db.read_bytes()
    game = make_game()
    rig.play(game, game.steps[:5])
    assert rig.rec.stats["open_failed"] == 1  # and not tried again on every pass
    assert rig.rec.stats["errors"] == 0
    assert len(rig.rec._early) == 5  # kept for a later attempt
    rig.stop()
    assert rig.db.read_bytes() == before


def test_rewrites_seen_before_the_store_opens_are_written_once_it_does(rig, monkeypatch):
    real, calls = st.RoundStore.open.__func__, []

    def locked_twice(cls, *args, **kw):
        calls.append(1)
        store = real(cls, *args, **kw)
        if len(calls) < 3:
            store._error = "OperationalError: database is locked"
        return store

    monkeypatch.setattr(rr.RoundStore, "open", classmethod(locked_twice))
    monkeypatch.setattr(rr, "REOPEN_S", 0.0)
    game = make_game()
    rig.play(game)
    assert len(calls) == 3
    rig.end(game)
    (doc,) = rig.matches()
    assert _starts(doc) == [1] * game.rounds


def test_a_store_with_matches_keeps_them(rig):
    old = st.RoundStore.open(rig.db)
    old.begin_match({"match_id": "tft-older", "game_id": 7, "started_at": T0 - 9000.0})
    old.upsert_round("tft-older", 1, hp_start=st.Env(88, 1.0, "manual_label"))
    old.end_match("tft-older", st.Env(4, 1.0, "lcu"), ended_at=T0 - 8000.0)
    old.close()
    before = _content(rig.matches()[0])
    game = make_game()
    rig.play(game)
    rig.end(game)
    older, new = rig.matches()
    assert _content(older) == before
    assert older["rounds"][0]["capture"] is None  # not recorded from the file
    assert new["capture"]["complete"] == game.rounds


# ---------------------------------------------------------------- served while it runs


def test_the_live_route_serves_the_open_game(rig, monkeypatch):
    monkeypatch.setattr(routes_tft, "ROUNDS_DB_PATH", rig.db)
    game = make_game()
    rig.play(game, game.steps[:6])
    assert rig.rec._store.flush()
    live = routes_tft.build_live(now=rig.now)
    assert (live["status"], live["round"]["round_seq"]) == ("live", 6)
    assert [s["hp_start"] for s in live["series"]] == game.local_hp[:6]


# ---------------------------------------------------------------- the thread and the worker


@contextlib.contextmanager
def _worker(rig, monkeypatch):
    """A TftWorker over a reader that counts its reads, polling fast."""
    monkeypatch.setattr(tft_worker, "POLL_INTERVAL_S", 0.01)
    monkeypatch.setattr(rr, "POLL_S", 0.01)

    class Reader:
        reads = 0

        def read(self):
            type(self).reads += 1
            return {"stage": 2, "round": 1}

        def shutdown(self):
            pass

    w = tft_worker.TftWorker(queue.Queue(maxsize=2), data_dir=rig.db.parents[1])
    w._reader = Reader()
    monkeypatch.setattr(w, "_maybe_note_lcu_set", lambda: None)
    rig.now = time.time()
    w.start()
    try:
        yield w, Reader
    finally:
        w.shutdown()


def _until(check, seconds=10.0):
    deadline = time.monotonic() + fleet_test_guard.budget(seconds)
    while not check():
        assert time.monotonic() < deadline, "timed out"
        time.sleep(0.01)


def _recorders():
    return [t for t in threading.enumerate() if t.name == rr.THREAD_NAME]


def _stored_rounds(rig):
    try:
        return len(rig.matches()[0]["rounds"])
    except (st.StoreReadError, IndexError):  # the file is still being made
        return 0


def _writers():
    return [t for t in threading.enumerate() if t.name == st.WRITER_THREAD_NAME]


def test_the_worker_records_a_game_and_stops_the_recorder(rig, monkeypatch):
    before, writers = set(_recorders()), set(_writers())
    game = make_game(zero=time.time() - 300.0)
    with _worker(rig, monkeypatch) as (w, _reader):
        for step in game.steps[:3]:
            put(rig.eog, step.doc, game.zero + step.length)
            want = step.round_seq
            _until(lambda want=want: _stored_rounds(rig) == want)
        thread = w._recorder._thread
        assert thread.daemon
        w.shutdown()
        thread.join(fleet_test_guard.budget(5.0))
        assert not thread.is_alive()
    assert set(_recorders()) <= before
    assert set(_writers()) <= writers


def test_a_stuck_recorder_never_holds_up_the_worker(rig, monkeypatch):
    stuck, release = threading.Event(), threading.Event()

    def block(self):
        stuck.set()
        release.wait(30.0)

    monkeypatch.setattr(rr.EogFileSource, "poll", block)
    monkeypatch.setattr(tft_worker.TftWorker, "_recorder_join_timeout_s", 0.2)
    put(rig.eog, make_game().steps[0].doc, time.time())
    try:
        with _worker(rig, monkeypatch) as (w, reader):
            assert stuck.wait(fleet_test_guard.budget(10.0))
            seen = reader.reads
            _until(lambda: reader.reads > seen + 20)
            t = time.perf_counter()
            w.shutdown()
            assert time.perf_counter() - t < fleet_test_guard.budget(2.0)
    finally:
        release.set()


def _hang(rec, monkeypatch):
    """Make the recorder's next file read block; returns (hung, release)."""
    hung, release = threading.Event(), threading.Event()

    def block():
        hung.set()
        release.wait(60.0)

    monkeypatch.setattr(rec._source, "poll", block)
    return hung, release


def _stuck_lines(caplog):
    return [r for r in caplog.records if "stuck" in r.getMessage()]


def test_a_hung_read_is_reported_once_and_the_next_recorder_takes_over(rig, monkeypatch, caplog):
    monkeypatch.setattr(rr, "STUCK_S", 0.3)
    game = make_game()
    rig.stop()
    first = rr.RoundRecorder(poll_s=0.01, clock=lambda: rig.now)
    second = rr.RoundRecorder(poll_s=0.01, clock=lambda: rig.now)

    def show(step):
        rig.now = game.zero + step.length + 4.0
        rig.log.write_bytes(game.log_bytes(step.length))
        put(rig.eog, step.doc, game.zero + step.length)

    def caught_up(step):
        _until(lambda: _stored_rounds(rig) >= step.round_seq)

    release = threading.Event()
    try:
        first.start()
        for step in game.steps[:4]:
            show(step)
            caught_up(step)
        hung, release = _hang(first, monkeypatch)
        assert hung.wait(fleet_test_guard.budget(10.0))
        first.stop()
        second.start()
        for step in game.steps[4:9]:
            show(step)
            caught_up(step)
        assert [r.levelname for r in _stuck_lines(caplog)] == ["WARNING"]
        release.set()  # the old read returns at last: it must not write
        assert first.join(fleet_test_guard.budget(10.0))
        assert not first._store._thread.is_alive()
        for step in game.steps[9:]:
            show(step)
            caught_up(step)
    finally:
        release.set()
        first.stop()
        second.stop()
        assert second.join(fleet_test_guard.budget(20.0))
    (doc,) = rig.matches()
    assert _starts(doc) == [1] * game.rounds
    assert [r["hp_start"] for r in doc["rounds"]] == game.local_hp


def test_a_stuck_recorder_whose_store_is_busy_is_not_replaced(rig, monkeypatch):
    game = make_game()
    rig.play(game, game.steps[:3])
    first, second = rig.rec, rr.RoundRecorder(clock=lambda: rig.now)
    assert rr._TURN.take(first)
    monkeypatch.setattr(first, "check", lambda: True)
    monkeypatch.setattr(rr, "CLOSE_S", 0.1)
    first._store._run_gate.clear()  # its writer is held up, with a row to write
    first._store.upsert_round(first._ingest.match_id, 3, combat_ts=T0)
    assert rr._TURN.take(second) is False
    first._store._run_gate.set()
    _until(lambda: rr._TURN.take(second))
    assert not first._store._thread.is_alive()
    assert not first._pass_allowed()


def test_a_working_recorder_is_never_replaced(rig):
    second = rr.RoundRecorder()
    assert rr._TURN.take(rig.rec)
    assert not rr._TURN.take(second)
    rr._TURN.release(rig.rec)
    assert rr._TURN.take(second)
    rr._TURN.release(rig.rec)  # not its turn any more: no effect
    assert not rr._TURN.take(rig.rec)


def test_the_worker_reports_a_hung_read_during_the_game(rig, monkeypatch, caplog):
    monkeypatch.setattr(rr, "STUCK_S", 0.2)
    put(rig.eog, make_game().steps[0].doc, time.time())
    with _worker(rig, monkeypatch) as (w, reader):
        _until(lambda: w._recorder._source is not None)
        _hung, release = _hang(w._recorder, monkeypatch)
        try:
            _until(lambda: _stuck_lines(caplog))
            seen = reader.reads
            _until(lambda: reader.reads > seen + 20)
            assert [r.levelname for r in _stuck_lines(caplog)] == ["WARNING"]
        finally:
            release.set()


def test_a_failing_pass_does_not_end_the_recorder(rig, monkeypatch, caplog):
    def broken(self):
        self.stats["passes"] += 1
        raise ValueError("bad file")

    rig.stop()  # only the worker's own recorder runs here
    monkeypatch.setattr(rr.RoundRecorder, "_pass", broken)
    with _worker(rig, monkeypatch) as (w, reader):
        rec = w._recorder
        _until(lambda: rec.stats["errors"] > 3 and reader.reads > 3)
        assert rec._thread.is_alive()
        assert sum("a recording pass failed" in r.getMessage() for r in caplog.records) == 1
    rec._thread.join(fleet_test_guard.budget(10.0))
    assert not rec._thread.is_alive()
    assert rr._TURN.take(rr.RoundRecorder())  # the next recorder gets its turn


def test_a_recorder_that_cannot_start_is_not_the_workers_problem(rig, monkeypatch):
    def broken(*_a, **_kw):
        raise OSError("no")

    monkeypatch.setattr(rr, "RoundRecorder", broken)
    with _worker(rig, monkeypatch) as (_w, reader):
        _until(lambda: reader.reads > 3)


def test_a_restarted_worker_gets_a_new_recorder_that_waits_its_turn(rig, monkeypatch):
    with _worker(rig, monkeypatch) as (w, _reader):
        _until(lambda: w._recorder is not None)
        first = w._recorder
        w.restart()
        _until(lambda: w._recorder is not None and w._recorder is not first)
        _until(lambda: not first._thread.is_alive())
        _until(lambda: w._recorder.stats["passes"] > 2)


def test_without_a_tft_client_nothing_is_created(rig):
    for _ in range(3):
        rig.rec._pass()
    assert not rig.db.parents[1].exists()
