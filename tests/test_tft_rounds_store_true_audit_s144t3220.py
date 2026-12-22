"""s144 true-audit of tft/rounds/store.py's read side (lane 8).

S144-T-3220  list_matches / get_match answered a FAILED read exactly like an
empty store, so the EoG ingest numbered a stored match from
round 1 again after a restart, and the ground-truth bridge
opened a second match row for a game the store already held.
S144-T-3280  a match document was read with one implicit transaction per
SELECT, so a write landing between two of them gave a document
that never existed (a player from before, a round from after).
"""
from __future__ import annotations

import contextlib
import copy
import json
import os
import shutil
import sqlite3
from pathlib import Path

import pytest

from tft.rounds import ground_truth as gt
from tft.rounds.store import Env, RoundStore, StoreReadError, player_key
from tft.sources import eog_file as ef
from itertools import starmap

REPO = Path(__file__).resolve().parents[1]
FIX = REPO / "tests" / "fixtures" / "tft_sources"
SALT = b"tft02-synthetic-salt-0123456789ab"
KEY = player_key("synthetic-player", SALT)


@pytest.fixture
def store(tmp_path):
    s = RoundStore.open(tmp_path / "tft" / "tft_rounds.db")
    yield s
    s.close()


@contextlib.contextmanager
def _reads_fail(store, times=None):
    """Make the store's reader connection fail, always or for ``times`` reads."""
    real, left = store._reader_conn, [times]

    @contextlib.contextmanager
    def broken():
        if left[0] == 0:
            with real() as conn:
                yield conn
            return
        if left[0] is not None:
            left[0] -= 1
        raise sqlite3.OperationalError("unable to open database file")
        yield  # pragma: no cover - makes this a generator

    store._reader_conn = broken
    try:
        yield
    finally:
        store._reader_conn = real


# ---------------------------------------------------------------- strict reads


def test_a_strict_read_raises_where_a_plain_one_reads_empty(store):
    assert store.begin_match({"match_id": "m-1", "game_id": 5}) == "m-1"
    assert store.flush()
    with _reads_fail(store):
        assert store.list_matches() == []
        assert store.get_match("m-1") is None
        with pytest.raises(StoreReadError):
            store.list_matches(strict=True)
        with pytest.raises(StoreReadError):
            store.get_match("m-1", strict=True)
    assert [m["match_id"] for m in store.list_matches(strict=True)] == ["m-1"]
    assert store.get_match("m-1", strict=True)["match"]["game_id"] == 5


def test_a_strict_read_that_finds_nothing_is_still_empty(store):
    assert store.list_matches(strict=True) == []
    assert store.get_match("absent", strict=True) is None


def test_a_strict_read_of_an_unusable_store_raises(tmp_path):
    s = RoundStore.open(tmp_path / "missing.db", readonly=True)
    assert not s.ok
    assert s.list_matches() == []
    with pytest.raises(StoreReadError):
        s.list_matches(strict=True)
    with pytest.raises(StoreReadError):
        s.get_match("m-1", strict=True)


# ------------------------------------------------------------ the EoG ingest


def _rewrites():
    tl = json.loads((FIX / "timeline.json").read_text(encoding="ascii"))
    return [(json.loads((FIX / r["file"]).read_text(encoding="ascii")),
             float(tl["t0_epoch"]) + float(r["t"])) for r in tl["rewrites"]]


class Rig:
    """One file, one clock and one ingest over a real store."""

    def __init__(self, path, store):
        self.path, self.store, self.now = path, store, 0.0
        self.restart()

    def restart(self):
        self.ing = ef.EogIngest(self.store, salt=SALT,
                                source=ef.EogFileSource(salt=SALT, clock=lambda: self.now))

    def play(self, doc, mtime):
        tmp = self.path.with_suffix(".tmp")
        tmp.write_bytes(json.dumps(doc).encode("ascii"))
        tmp.replace(self.path)
        os.utime(self.path, (mtime, mtime))
        self.now = mtime + 1.0
        return self.ing.poll()

    def rounds(self, mid):
        assert self.store.flush()
        return [r["round_seq"] for r in self.store.get_match(mid)["rounds"]]


@pytest.fixture
def rig(tmp_path, monkeypatch, store):
    path = tmp_path / "TFTEoGStats.json"
    monkeypatch.setattr(ef.p0, "eog_stats_path", lambda: path)
    monkeypatch.setattr(ef, "_WARNED", set())
    return Rig(path, store)


@pytest.mark.parametrize("without_game_id", [False, True])
def test_one_failed_lookup_after_a_restart_never_renumbers_the_match(rig, without_game_id):
    # four combat starts: rewrites 03 and 04 are eliminations and open no round
    first, second, _, _, third, _ = _rewrites()
    fourth = (copy.deepcopy(third[0]), third[1] + 73.0)
    fourth[0]["statsBlock"]["gameLengthSeconds"] += 73
    rw = [first, second, third, fourth]
    if without_game_id:
        for doc, _ in rw:
            doc["gameId"] = 0
    plays = list(starmap(rig.play, rw[:3]))
    mid = plays[0].match_id
    assert rig.rounds(mid) == [1, 2, 3]
    rig.restart()
    with _reads_fail(rig.store, times=1):
        assert rig.play(*rw[3]) is None
        got = rig.ing.poll()
    assert (got.match_id, got.round_seq) == (mid, 4)
    assert rig.rounds(mid) == [1, 2, 3, 4]
    assert len(rig.store.list_matches()) == 1
    events = [e for r in rig.store.get_match(mid)["rounds"] for e in r["events"]]
    assert [e["payload"]["rewrite_index"] for e in events] == [1, 2, 3, 4]


# ------------------------------------------------- the ground-truth bridge

GT_LIVE = REPO / "tests" / "fixtures" / "tft_ground_truth" / "rm616_eog_set18_live.json"


@pytest.fixture
def rm616(tmp_path):
    gid = int(json.loads(GT_LIVE.read_text(encoding="ascii"))["game_id"])
    d = tmp_path / "tft_matches"
    d.mkdir()
    shutil.copyfile(GT_LIVE, d / f"{gid}.eog.json")
    return d, gid


def _live_capture(store, gid):
    """The match row the live capture opened, under its own match_id."""
    assert store.begin_match({"match_id": "live-capture", "game_id": gid}) == "live-capture"
    assert store.upsert_player("live-capture", KEY, slot=1, is_local=True,
                               final_standing=Env(1, 1.0, "eog_file"))
    assert store.flush()


def test_sync_opens_no_second_match_when_the_match_list_cannot_be_read(store, rm616):
    folder, gid = rm616
    _live_capture(store, gid)
    with _reads_fail(store):
        out = gt.sync(store, store_dir=folder, salt=SALT)
    assert out["error"]
    assert out["added"] == 0
    assert store.flush()
    assert [m["match_id"] for m in store.list_matches()] == ["live-capture"]
    assert gt.sync(store, store_dir=folder, salt=SALT)["updated"] == 1


def test_sync_adds_no_second_players_when_the_match_cannot_be_read(store, rm616):
    folder, gid = rm616
    _live_capture(store, gid)
    real = store.get_match

    def flaky(*a, **kw):
        with _reads_fail(store):
            return real(*a, **kw)

    store.get_match = flaky
    out = gt.sync(store, store_dir=folder, salt=SALT)
    store.get_match = real
    assert (out["skipped"], out["updated"]) == (1, 0)
    assert out["error"]
    assert store.flush()
    doc = store.get_match("live-capture")
    assert [p["player_key"] for p in doc["players"]] == [KEY]
    assert doc["match"]["gt_sources"] == []


def test_sync_still_joins_the_newest_row_of_a_game_stored_twice(store, rm616):
    folder, gid = rm616
    for mid, at in (("older", 1000.0), ("newer", 2000.0)):
        assert store.begin_match({"match_id": mid, "game_id": gid, "started_at": at}) == mid
    assert store.flush()
    assert gt.sync(store, store_dir=folder, salt=SALT)["updated"] == 1
    assert store.get_match("older")["gt_board"] == []
    assert store.get_match("newer")["gt_board"]


def test_ingest_game_skips_when_the_lookup_fails(store, rm616):
    folder, gid = rm616
    _live_capture(store, gid)
    with _reads_fail(store):
        assert gt.ingest_game(store, gid, store_dir=folder, salt=SALT) == "skipped"
    assert store.flush()
    assert len(store.list_matches()) == 1


# ------------------------------------------------------ one snapshot per read


def test_a_write_during_a_match_read_is_not_half_visible(store, monkeypatch):
    assert store.begin_match({"match_id": "m-1"})
    assert store.upsert_round("m-1", 1, label="1-1")
    assert store.flush()
    real = store._bundles

    def late(conn, match_id, round_seq=None):
        assert store.upsert_player("m-1", KEY, slot=1)
        assert store.put_player_round("m-1", 2, KEY, hp=90, conf=1.0, src="eog_file")
        assert store.flush()
        return real(conn, match_id, round_seq)

    monkeypatch.setattr(store, "_bundles", late)
    doc = store.get_match("m-1")
    assert (doc["players"], [r["round_seq"] for r in doc["rounds"]]) == ([], [1])
    monkeypatch.undo()
    doc = store.get_match("m-1")
    assert (len(doc["players"]), [r["round_seq"] for r in doc["rounds"]]) == (1, [1, 2])
