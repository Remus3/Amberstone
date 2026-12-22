"""s144 true-audit of tft/sources/eog_file.py (lane 8, second pass).

  S144-T-3217  the start-of-game placeholder (health -1 / ffaStanding -1 for
               every player, measured live, QA N10) read as 0 HP and dead, and
               all 8 players were marked eliminated in round 1 for good.
  S144-T-3218  a rewrite the store refused was lost: the source had already
               consumed it, so it was never offered again and every later
               round of the match was numbered one too low.
  S144-T-3219  a stored match whose rounds could not be read was resumed as
               empty, so round 1 was written again over the stored one.

Fixtures are the synthetic rewrites in tests/fixtures/tft_sources/.
"""
from __future__ import annotations

import copy
import json
import os
from pathlib import Path

import pytest

from tft.rounds.store import RoundStore
from tft.sources import eog_file as ef

FIX = Path(__file__).resolve().parent / "fixtures" / "tft_sources"
SALT = b"tft02-synthetic-salt-0123456789ab"
OTHER_GAME = 5000000999


def _rewrites():
    tl = json.loads((FIX / "timeline.json").read_text(encoding="ascii"))
    return [(json.loads((FIX / r["file"]).read_text(encoding="ascii")),
             float(tl["t0_epoch"]) + float(r["t"])) for r in tl["rewrites"]]


def _starts():
    """Four combat starts: rewrites 01, 02, 05 and one a round later (03, 04
    and 06 are eliminations inside a combat, so they open no round)."""
    rw = _rewrites()
    later = copy.deepcopy(rw[4][0])
    later["statsBlock"]["gameLengthSeconds"] += 73
    return [rw[0], rw[1], rw[4], (later, rw[4][1] + 73.0)]


def _placeholder():
    doc, _ = copy.deepcopy(_rewrites()[0])
    doc["statsBlock"]["gameLengthSeconds"] = 0
    for p in doc["statsBlock"]["players"]:
        p.update(health=-1, ffaStanding=-1, boardPieces=[])
    return doc, _rewrites()[0][1] - 45.0


class Clock:
    now = 0.0

    def __call__(self):
        return self.now


class Rig:
    """One file, one clock and one ingest over a real store."""

    def __init__(self, path, store):
        self.path, self.store, self.clock = path, store, Clock()
        self.restart()

    def restart(self):
        self.ing = ef.EogIngest(self.store, salt=SALT,
                                source=ef.EogFileSource(salt=SALT, clock=self.clock))

    def play(self, *docs):
        out = []
        for doc, mtime in docs:
            tmp = self.path.with_suffix(".tmp")
            tmp.write_bytes(json.dumps(doc).encode("ascii"))
            tmp.replace(self.path)
            os.utime(self.path, (mtime, mtime))
            self.clock.now = mtime + 1.0
            out.append(self.ing.poll())
        return out

    def match(self, match_id):
        assert self.store.flush()
        return self.store.get_match(match_id)


@pytest.fixture
def rig(tmp_path, monkeypatch):
    path = tmp_path / "TFTEoGStats.json"
    monkeypatch.setattr(ef.p0, "eog_stats_path", lambda: path)
    monkeypatch.setattr(ef, "_WARNED", set())
    store = RoundStore.open(tmp_path / "tft" / "tft_rounds.db")
    yield Rig(path, store)
    store.close()


def _refuse(monkeypatch, store, name, answer):
    """Make one store method answer ``answer`` until the returned undo runs."""
    real = getattr(store, name)
    monkeypatch.setattr(store, name, lambda *_a, **_kw: answer)
    return lambda: monkeypatch.setattr(store, name, real)


# ---------------------------------------------------------------- S144-T-3217


def test_the_placeholder_is_unknown_not_dead():
    doc, mtime = _placeholder()
    snap = ef.parse_eog(doc, salt=SALT, mtime=mtime)
    assert {(p.hp_raw, p.hp, p.alive, p.standing) for p in snap.players} == {
        (-1, None, None, None)}


def test_the_placeholder_never_eliminates_the_lobby(rig):
    res = rig.play(_placeholder(), *_rewrites()[:3])
    doc = rig.match(res[0].match_id)
    out = [p["eliminated_round_seq"] for p in doc["players"]]
    # rewrite 03 eliminates exactly one player, in the combat of the third round
    assert sorted(out, key=str) == [3] + [None] * 7
    assert doc["rounds"][0]["players"] == []
    rnd = [o for o in doc["rounds"][0]["obs"] if o["field"] == ef.OBS_ROUND]
    assert rnd[0]["value"]["players_alive"] is None


def test_one_unscored_negative_row_leaves_the_others_known():
    doc, mtime = copy.deepcopy(_rewrites()[2])  # row 7 is -4 / standing 8
    doc["statsBlock"]["players"][3].update(health=-1, ffaStanding=-1)
    snap = ef.parse_eog(doc, salt=SALT, mtime=mtime)
    assert (snap.players[3].hp, snap.players[3].alive) == (None, None)
    assert (snap.players[7].hp, snap.players[7].alive) == (0, False)
    assert (snap.players[0].hp, snap.players[0].alive) == (98, True)


def test_a_full_lobby_still_counts_the_living(rig):
    res = rig.play(*_rewrites()[:3])
    rounds = rig.match(res[0].match_id)["rounds"]
    alive = [o["value"]["players_alive"] for r in rounds for o in r["obs"]
             if o["field"] == ef.OBS_ROUND]
    assert alive == [8, 8, 7]


# ---------------------------------------------------------------- S144-T-3218


@pytest.mark.parametrize(("method", "answer"),
                         [("begin_match", None), ("put_event", False)])
def test_a_refused_rewrite_is_written_once_the_store_takes_it(
        rig, monkeypatch, method, answer):
    rw = _starts()
    undo = _refuse(monkeypatch, rig.store, method, answer)
    assert rig.play(*rw[:2]) == [None, None]
    undo()
    got = rig.ing.poll()  # the file has not changed since
    assert got.round_seq == 2
    assert rig.play(rw[2])[0].round_seq == 3
    rounds = rig.match(got.match_id)["rounds"]
    assert [r["round_seq"] for r in rounds] == [1, 2, 3]
    for r, (doc, _) in zip(rounds, rw):
        ev = [e for e in r["events"] if e["kind"] == "eog_rewrite"]
        assert [e["payload"]["game_length_s"] for e in ev] == [
            doc["statsBlock"]["gameLengthSeconds"]]
        assert len(r["obs"]) == 9  # one per player and one for the round
        assert len(r["players"]) == 8
    assert rig.ing.poll() is None  # nothing is offered twice


def test_a_newer_game_is_not_held_up_by_a_refused_older_one(rig, monkeypatch):
    rw = _rewrites()
    real = rig.store.begin_match
    old = rw[0][0]["gameId"]
    monkeypatch.setattr(rig.store, "begin_match",
                        lambda m: None if m["game_id"] == old else real(m))
    doc, mtime = copy.deepcopy(rw[1])
    doc["gameId"] = OTHER_GAME
    first, second = rig.play(rw[0], (doc, mtime))
    assert first is None
    assert second.round_seq == 1
    assert second.snapshot.game_id == OTHER_GAME
    assert rig.ing.poll() is None


def test_the_waiting_list_is_bounded(rig, monkeypatch):
    _refuse(monkeypatch, rig.store, "begin_match", None)
    doc, mtime = copy.deepcopy(_rewrites()[0])
    for i in range(ef.MAX_WAITING + 5):
        doc["statsBlock"]["gameLengthSeconds"] = 100 + i
        rig.play((doc, mtime + i))
    assert len(rig.ing.waiting) == ef.MAX_WAITING
    assert rig.ing.waiting[-1].game_length_s == 100 + ef.MAX_WAITING + 4


def test_a_rewrite_that_raises_does_not_block_the_next(rig, monkeypatch):
    rw = _rewrites()

    def boom(*_a, **_kw):
        raise RuntimeError

    real = rig.ing._match_for
    monkeypatch.setattr(rig.ing, "_match_for", boom)
    assert rig.play(rw[0]) == [None]
    assert rig.ing.stats["errors"] == 1
    monkeypatch.setattr(rig.ing, "_match_for", real)
    assert rig.play(rw[1])[0].snapshot.game_length_s == 92


def test_a_dropped_elimination_is_marked_on_the_next_rewrite(rig, monkeypatch):
    rw = _rewrites()
    rig.play(*rw[:2])
    undo = _refuse(monkeypatch, rig.store, "upsert_player", False)
    rig.play(rw[2])  # eliminates one player; its player row is dropped
    undo()
    res = rig.play(rw[4])  # the next combat start; a second one fell before it
    out = [p["eliminated_round_seq"] for p in rig.match(res[0].match_id)["players"]]
    assert sorted(out, key=str) == [2, 2] + [None] * 6


# ---------------------------------------------------------------- S144-T-3219


def test_an_unreadable_stored_match_is_not_restarted_at_round_one(rig, monkeypatch):
    rw = _starts()
    mid = rig.play(*rw[:3])[0].match_id
    before = rig.match(mid)["rounds"]
    rig.restart()
    undo = _refuse(monkeypatch, rig.store, "get_match", None)
    assert rig.play(rw[3]) == [None]
    undo()
    assert rig.match(mid)["rounds"] == before
    got = rig.ing.poll()
    assert (got.match_id, got.round_seq) == (mid, 4)
    assert [r["round_seq"] for r in rig.match(mid)["rounds"]] == [1, 2, 3, 4]
