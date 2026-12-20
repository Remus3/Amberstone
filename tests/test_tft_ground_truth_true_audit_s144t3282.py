"""s144 true-audit of tft/rounds/ground_truth.py (the TFT-08 bridge), round two.

S144-T-3282  the grading step of sync read the store without strict: a failed
read graded a match under an empty extractor version, or not at
all, and the next sync called that match "unchanged" and never
graded it.
S144-T-3283  a history record that could not be read for one run took a match
back from gt_status 'full' to 'partial'.
S144-T-3284  final_boards, lobby_rows and the read-back counts answered a
failed read like an empty store, and the CLI exited 0 on it.
S144-T-3285  a flush that timed out, and an RM-616 folder that could not be
listed, left no trace in the run.
"""
from __future__ import annotations

import contextlib
import json
import logging
import sqlite3
from pathlib import Path

import pytest

from tft import tft_placement as tp
from tft.rounds import accuracy as gacc
from tft.rounds import ground_truth as gt
from tft.rounds.store import RoundStore, StoreReadError

FIX = Path(__file__).resolve().parent / "fixtures"
LOCAL_PUUID = "11111111-1111-1111-1111-111111111111"   # the history fixture's placeholder
GID = 1000000001                                       # the synthetic game both fixtures hold
SALT = b"tft08-synthetic-salt-0123456789ab"
MID = "live-capture"


@pytest.fixture
def store(tmp_path):
    s = RoundStore.open(tmp_path / "tft" / "tft_rounds.db")
    yield s
    s.close()


@pytest.fixture
def folder(tmp_path):
    d = tmp_path / "tft_matches"
    d.mkdir()
    return d


def _fixture(name):
    return json.loads((FIX / name).read_text(encoding="utf-8"))


def _put(folder, *sources):
    if "eog" in sources:
        assert tp.persist(tp.parse_eog(_fixture("tft_eog_stats_set18.json"), now=1_700_002_200.0),
                          store_dir=folder)
    if "history" in sources:
        (rec,) = tp.parse_history(_fixture("tft_match_history_set18.json"), LOCAL_PUUID,
                                  now=1_700_003_000.0)
        assert tp.persist(rec, store_dir=folder)


def _capture(store, version="v7"):
    """The match row the live capture opened, read by extractor ``version``."""
    assert store.begin_match({"match_id": MID, "game_id": GID, "extractor_version": version}) == MID
    assert store.flush()


def _sync(store, folder):
    return gt.sync(store, store_dir=folder, salt=SALT)


def _accuracy(store):
    return store.get_match(MID, strict=True)["accuracy"]


@contextlib.contextmanager
def _failing(store, name, when=lambda n: True):
    """Make the numbered calls of one store read fail inside the reader."""
    real, conn, calls = getattr(store, name), store._reader_conn, [0]

    @contextlib.contextmanager
    def broken():
        raise sqlite3.OperationalError("disk I/O error")
        yield  # pragma: no cover - makes this a generator

    def flaky(*a, **kw):
        calls[0] += 1
        if when(calls[0]):
            store._reader_conn = broken
        try:
            return real(*a, **kw)
        finally:
            store._reader_conn = conn

    setattr(store, name, flaky)
    try:
        yield
    finally:
        setattr(store, name, real)


# ------------------------------------------------------------ S144-T-3282

def test_a_match_is_graded_under_its_own_version_when_the_list_fails_later(store, folder):
    _capture(store)
    _put(folder, "eog")
    with _failing(store, "list_matches", lambda n: n > 1):
        out = _sync(store, folder)
    rows = _accuracy(store)
    assert out["accuracy_rows"] == len(rows) > 0
    assert {r["extractor_version"] for r in rows} == {"v7"}


def test_a_failed_grading_read_is_reported_and_the_next_sync_grades(store, folder):
    _capture(store)
    _put(folder, "eog")
    with _failing(store, "get_match", lambda n: n > 1):      # 1 = the bridge's own read
        out = _sync(store, folder)
    assert (out["updated"], out["accuracy_rows"], out.get("error")) == (1, 0, gt.READ_FAILED)
    assert _accuracy(store) == []
    out = _sync(store, folder)
    assert out["unchanged"] == 1
    assert "error" not in out
    assert out["accuracy_rows"] == len(_accuracy(store)) > 0


def test_a_stale_grade_is_replaced_by_the_next_sync(store, folder):
    _capture(store)
    _put(folder, "eog", "history")
    _sync(store, folder)
    good = {r["field"]: (r["n"], r["correct"], r["coverage"]) for r in _accuracy(store)}
    assert store.put_accuracy(MID, [{"field": "final_board_units", "n": 3, "correct": 3,
                                     "coverage": 1.0, "extractor_version": "v7"}])
    assert store.flush()
    assert _sync(store, folder)["accuracy_rows"] == len(good)
    assert {r["field"]: (r["n"], r["correct"], r["coverage"]) for r in _accuracy(store)} == good


def test_a_graded_match_is_not_written_again(store, folder):
    _capture(store)
    _put(folder, "eog", "history")
    _sync(store, folder)
    rows, written = _accuracy(store), store.stats()["enqueued"]
    out = _sync(store, folder)
    assert (out["unchanged"], out["accuracy_rows"]) == (1, 0)
    assert store.stats()["enqueued"] == written
    assert _accuracy(store) == rows


def test_a_new_extractor_version_gets_its_own_grade(store, folder):
    _capture(store)
    _put(folder, "eog")
    first = _sync(store, folder)["accuracy_rows"]
    _capture(store, version="v8")
    out = _sync(store, folder)
    assert (out["unchanged"], out["accuracy_rows"]) == (1, first)
    assert {r["extractor_version"] for r in _accuracy(store)} == {"v7", "v8"}


def test_write_final_accuracy_writes_again_unless_asked_not_to(store, folder):
    _capture(store)
    _put(folder, "eog")
    _sync(store, folder)
    assert gacc.write_final_accuracy(store, MID, only_if_changed=True) == []
    assert gacc.write_final_accuracy(store, MID, computed_at=5.0)
    assert store.flush()
    assert {r["computed_at"] for r in _accuracy(store)} == {5.0}


def test_write_final_accuracy_raises_on_a_failed_read(store, folder):
    _capture(store)
    with _failing(store, "get_match"), pytest.raises(StoreReadError):
        gacc.write_final_accuracy(store, MID)


# ------------------------------------------------------------ S144-T-3283

def _status(store):
    m = store.get_match(MID, strict=True)["match"]
    return m["gt_status"], m["gt_sources"]


def test_an_unreadable_history_record_never_takes_back_full(store, folder):
    _capture(store)
    _put(folder, "eog", "history")
    assert _sync(store, folder)["updated"] == 1
    assert _status(store) == ("full", ["lcu_eog", "lcu_mh"])
    (folder / f"{GID}.history.json").write_bytes(b"{")
    assert _sync(store, folder)["unchanged"] == 1
    assert _status(store) == ("full", ["lcu_eog", "lcu_mh"])


def test_an_eog_record_joining_a_full_match_keeps_it_full(store, folder):
    _capture(store)
    _put(folder, "history")
    _sync(store, folder)
    assert _status(store) == ("full", ["lcu_mh"])
    _put(folder, "eog")
    (folder / f"{GID}.history.json").write_bytes(b"{")
    assert _sync(store, folder)["updated"] == 1
    assert _status(store) == ("full", ["lcu_eog", "lcu_mh"])


# ------------------------------------------------------------ S144-T-3284

@pytest.mark.parametrize("read", [gt.final_boards, gt.lobby_rows, gt.store_counts])
@pytest.mark.parametrize("name", ["list_matches", "get_match"])
def test_the_read_api_raises_instead_of_reading_empty(store, folder, read, name):
    _capture(store)
    _put(folder, "eog", "history")
    _sync(store, folder)
    assert read(store)
    with _failing(store, name), pytest.raises(StoreReadError):
        read(store)


def test_the_cli_fails_when_the_read_back_fails(tmp_path, folder, monkeypatch, capsys):
    _put(folder, "eog")

    def broken(store):
        raise StoreReadError("OperationalError")

    args = ["--store-dir", str(folder), "--db", str(tmp_path / "r.db"),
            "--salt", str(tmp_path / ".salt"), "--json"]
    monkeypatch.setattr(gt, "store_counts", broken)
    assert gt.main(args) == 1
    out = json.loads(capsys.readouterr().out)
    assert (out["sync"]["added"], out["sync"]["error"], out["store"]) == (1, gt.READ_FAILED, {})
    monkeypatch.undo()
    assert gt.main(args) == 0


# ------------------------------------------------------------ S144-T-3285

@pytest.mark.parametrize("failing_call", [1, 2])
def test_a_flush_that_times_out_is_reported(store, folder, monkeypatch, failing_call):
    _capture(store)
    _put(folder, "eog")
    real, calls = store.flush, [0]

    def flush(*a, **kw):
        calls[0] += 1
        return real(*a, **kw) and calls[0] != failing_call

    monkeypatch.setattr(store, "flush", flush)
    assert _sync(store, folder)["error"] == gt.WRITES_PENDING


def test_an_unlistable_folder_is_logged_and_a_missing_one_is_not(tmp_path, caplog):
    caplog.set_level(logging.WARNING, logger=gt.__name__)
    assert gt.game_ids(tmp_path / "absent") == []
    assert caplog.records == []
    plain_file = tmp_path / "file"
    plain_file.write_bytes(b"")
    assert gt.game_ids(plain_file) == []
    assert len(caplog.records) == 1
    assert str(tmp_path) not in caplog.text
