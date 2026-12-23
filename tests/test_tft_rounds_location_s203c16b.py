"""The per-round TFT store lives under the state root, in one place for every user of it.

In the packaged app `RC_STATE_ROOT` names the per-user folder; the recorder,
the :8888 routes and the ground-truth backfill all have to land there and
never in the install folder. A store an earlier build left in the install
folder is copied over once, with its salt.
"""
from __future__ import annotations

import os
import queue
import shutil
import sqlite3
import subprocess
import sys
import time
from contextlib import closing
from pathlib import Path

import pytest

from app import _game_lifecycle
from core import runtime_paths as rp
from core import tft_worker
from dashboard import routes_tft
from tests._tft_round_replay import make_game, put
from tests.test_tft_round_recorder_rm2241 import Rig, _until
from tft.rounds import ground_truth as gt
from tft.rounds import location
from tft.rounds import store as st
from tft.sources import recorder as rr

OLD_SALT = b"o" * 32


@pytest.fixture
def app(tmp_path, monkeypatch):
    """A packaged app: an install folder, a state root, and the routes on their defaults."""
    install, state = tmp_path / "install", tmp_path / "state"
    install.mkdir()
    (install / rp.INSTALLED_MARKER).write_text("{}", encoding="ascii")
    monkeypatch.setattr(rp, "_INSTALL_ROOT", install)
    monkeypatch.setenv(rp.STATE_ROOT_ENV, str(state))
    monkeypatch.setattr(location, "_OLD", location._OldStore())
    monkeypatch.setattr(routes_tft, "ROUNDS_DB_PATH", None)
    monkeypatch.setattr(routes_tft, "EXPORTS_DIR", None)
    return install / "data" / "tft", state / "data" / "tft"


def _make_store(folder, match_id="old-match"):
    store = st.RoundStore.open(folder / "tft_rounds.db")
    assert store.begin_match({"match_id": match_id, "started_at": 1000.0})
    assert store.flush()
    return store


def _old_store(folder):
    _make_store(folder).close()
    (folder / ".salt").write_bytes(OLD_SALT)


def _ids(path):
    return [m["match_id"] for m in st.RoundStore.open(path, readonly=True).list_matches(strict=True)]


def _files(folder):
    return {p.relative_to(folder).as_posix(): p.read_bytes()
            for p in folder.rglob("*") if p.is_file()}


# ------------------------------------------------------------ one place


def test_dev_keeps_the_store_in_the_checkout(monkeypatch):
    monkeypatch.delenv(rp.STATE_ROOT_ENV)
    here = rp.install_root() / "data" / "tft"
    assert st.default_db_path() == here / "tft_rounds.db"
    assert st.default_salt_path() == here / ".salt"
    assert st.default_exports_dir() == here / "exports"


def test_every_default_moves_with_the_state_root(app):
    _old, new = app
    assert st.default_db_path() == routes_tft._rounds_db_path() == new / "tft_rounds.db"
    assert st.default_exports_dir() == routes_tft._exports_dir() == new / "exports"
    st.load_salt()
    assert (new / ".salt").is_file()
    gt.backfill(store_dir=new / "none")
    assert (new / "tft_rounds.db").is_file()


def test_the_worker_records_under_the_state_root_whatever_folder_it_is_given(
        app, tmp_path, monkeypatch):
    # the frozen lifecycle passes SCRIPT_DIR / "data", the install folder
    old, new = app
    rig = Rig(tmp_path, monkeypatch)
    monkeypatch.setenv(rp.STATE_ROOT_ENV, str(new.parents[1]))
    monkeypatch.setattr(rr, "POLL_S", 0.01)
    game = make_game(zero=time.time() - 300.0)
    put(rig.eog, game.steps[0].doc, game.zero + game.steps[0].length)
    monkeypatch.setattr(_game_lifecycle, "SCRIPT_DIR", old.parents[1])
    w = tft_worker.TftWorker(queue.Queue(), data_dir=_game_lifecycle.SCRIPT_DIR / "data")
    w._start_recorder()
    recorder = w._recorder
    try:
        _until(lambda: recorder.stats["passes"] and recorder._ingest is not None)
    finally:
        w.shutdown()
        assert recorder.join(10.0)
    assert len(_ids(routes_tft._rounds_db_path())) == 1
    assert (new / "tft_rounds.db").is_file()
    assert (new / ".salt").is_file()
    assert not old.exists()


# ------------------------------------------------------------ a store left in the install folder


def test_an_old_store_is_copied_with_its_salt_and_exports(app):
    old, new = app
    _old_store(old)
    (old / "exports").mkdir()
    (old / "exports" / "a.json").write_text("{}", encoding="ascii")
    before = _files(old)
    here = routes_tft._rounds_db_path()
    assert sorted(p.name for p in new.iterdir()) == [".salt", "exports", "tft_rounds.db"]
    assert _ids(here) == ["old-match"]
    assert st.load_salt() == OLD_SALT
    assert (new / "exports" / "a.json").is_file()
    # nothing is deleted: the old file is only renamed, so it is never adopted twice
    assert (old / "tft_rounds.db.moved").read_bytes() == before["tft_rounds.db"]
    assert not (old / "tft_rounds.db").exists()


def test_rows_still_in_the_old_write_ahead_log_come_along(app):
    old, new = app
    live = _make_store(old)
    try:
        # a crash image: the row is in the -wal file only
        shutil.copytree(old, old.with_name("crashed"))
    finally:
        live.close()
    shutil.rmtree(old)
    old.with_name("crashed").rename(old)
    assert (old / "tft_rounds.db-wal").stat().st_size
    here = st.default_db_path()
    assert not list(new.glob("*-wal"))
    assert _ids(here) == ["old-match"]


def test_an_install_folder_that_cannot_be_changed_is_still_adopted_once(app, monkeypatch):
    old, new = app
    _old_store(old)
    before = _files(old)

    def refuse(_path):
        raise PermissionError(13, "read-only")

    monkeypatch.setattr(location, "_retire", refuse)
    assert _ids(st.default_db_path()) == ["old-match"]
    _make_store(new, "new-match").close()
    assert sorted(_ids(st.default_db_path())) == ["new-match", "old-match"]
    assert _files(old) == before


def test_a_store_already_in_the_new_place_wins(app):
    old, new = app
    _make_store(new, "new-match").close()
    _old_store(old)
    before = _files(old)
    assert _ids(st.default_db_path()) == ["new-match"]
    assert _files(old) == before


def test_a_failed_copy_loses_nothing_starts_no_second_store_and_is_tried_again(app, monkeypatch):
    old, new = app
    _old_store(old)
    before = _files(old)
    copyfile = shutil.copyfile

    def full(*_args, **_kw):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(location.shutil, "copyfile", full)
    store = st.RoundStore.open()
    assert not store.ok
    assert "install folder" in store.error
    store.close()
    assert not (new / "tft_rounds.db").exists()
    assert _files(old) == before
    # keys made meanwhile are the ones the old store uses
    assert st.load_salt() == OLD_SALT
    monkeypatch.setattr(location.shutil, "copyfile", copyfile)
    assert not st.default_db_path().exists()  # not tried on every call
    location._OLD._retry_at = 0.0
    assert _ids(st.default_db_path()) == ["old-match"]
    assert st.load_salt() == OLD_SALT


def test_an_unreadable_old_store_is_kept_and_a_new_one_starts(app, caplog):
    old, new = app
    old.mkdir(parents=True)
    (old / "tft_rounds.db").write_bytes(b"not a database, but longer than a header" * 100)
    before = _files(old)
    _make_store(st.default_db_path().parent, "new-match").close()
    assert _ids(new / "tft_rounds.db") == ["new-match"]
    assert _files(old) == before
    assert "cannot be read" in caplog.text


def test_a_checkout_with_a_state_root_set_is_never_touched(app):
    # a test run or a dev box: no installed-bundle marker, so no copy, no rename
    old, new = app
    _old_store(old)
    (old.parents[1] / rp.INSTALLED_MARKER).unlink()
    before = _files(old)
    assert not st.default_db_path().exists()
    assert not new.exists()
    assert _files(old) == before


def test_the_copy_is_a_whole_database(app):
    old, _new = app
    _old_store(old)
    with closing(sqlite3.connect(st.default_db_path())) as conn:
        assert conn.execute("PRAGMA quick_check").fetchone() == ("ok",)
        assert conn.execute("PRAGMA journal_mode").fetchone() == ("wal",)
    assert time.monotonic() >= location._OLD._retry_at


# ------------------------------------------------------------ an old build that still writes (RM-2269)


def _restart():
    location._OLD = location._OldStore()


def _hold_open(monkeypatch):
    """Refuse the rename, as Windows does while the old build has the file open."""
    def refuse(_path):
        raise PermissionError(32, "in use")

    monkeypatch.setattr(location, "_retire", refuse)


def _add_round(store, seq, match_id="old-match", **fields):
    assert store.upsert_round(match_id, seq, label=f"r{seq}", **fields)
    assert store.put_event(match_id, "phase", {"seq": seq}, ts=2000.0 + seq, round_seq=seq, src="tft_log")
    assert store.flush()


def _match(path, match_id="old-match"):
    return st.RoundStore.open(path, readonly=True).get_match(match_id, strict=True)


def _labels(path, match_id="old-match"):
    return [r["label"] for r in _match(path, match_id)["rounds"]]


def _writes_while_copied(monkeypatch, store, times):
    """Let the old build write and fold its log between the two halves of the db's copy."""
    copyfile, left = shutil.copyfile, [times]

    def torn(src, dst, **kw):
        if Path(src).name != "tft_rounds.db" or not left[0]:
            return copyfile(src, dst, **kw)
        left[0] -= 1
        raw = Path(src).read_bytes()
        with Path(dst).open("wb") as fh:
            fh.write(raw[:len(raw) // 2])
            for seq in range(1, 120):
                assert store.upsert_round("old-match", seq, label=f"r{seq}-{left[0]}")
                assert store.put_event("old-match", "phase", {"pad": "x " * 200}, ts=1.0, src="tft_log")
            assert store.flush()
            with closing(sqlite3.connect(src)) as conn:
                conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            fh.write(Path(src).read_bytes()[len(raw) // 2:])
        return dst

    monkeypatch.setattr(location.shutil, "copyfile", torn)


def test_a_copy_torn_by_a_live_writer_is_taken_again_at_once(app, monkeypatch):
    old, _new = app
    live = _make_store(old)
    try:
        _writes_while_copied(monkeypatch, live, times=1)
        here = st.default_db_path()
        assert _labels(here) == [f"r{seq}-0" for seq in range(1, 120)]
    finally:
        live.close()


def test_a_copy_that_stays_torn_is_tried_again_later_and_never_final(app, monkeypatch, caplog):
    old, new = app
    live = _make_store(old)
    try:
        with monkeypatch.context() as m:
            _writes_while_copied(m, live, times=99)
            assert not st.default_db_path().exists()
            assert "cannot be read" not in caplog.text
            store = st.RoundStore.open()  # no new store may start in its place
            assert not store.ok
            store.close()
            assert not (new / "tft_rounds.db").exists()
    finally:
        live.close()
    _restart()
    assert _ids(st.default_db_path()) == ["old-match"]


@pytest.mark.parametrize(("offset", "value"), [(18, 9), (47, 9), (100, 0)])
def test_a_store_that_is_damaged_at_rest_lets_a_new_one_start(app, offset, value):
    # (18) and (47) make SQLite answer OperationalError, not "malformed"
    old, new = app
    _old_store(old)
    raw = bytearray((old / "tft_rounds.db").read_bytes())
    raw[offset] = value
    (old / "tft_rounds.db").write_bytes(raw)
    before = _files(old)
    _make_store(st.default_db_path().parent, "new-match").close()
    assert _ids(new / "tft_rounds.db") == ["new-match"]
    assert _files(old) == before


@pytest.mark.parametrize("restart", [False, True])
def test_rows_written_to_the_old_place_after_the_move_are_brought_over(app, monkeypatch, restart):
    old, new = app
    live = _make_store(old)
    (old / ".salt").write_bytes(OLD_SALT)
    try:
        _add_round(live, 1)
        with monkeypatch.context() as m:
            _hold_open(m)
            assert _labels(st.default_db_path()) == ["r1"]
            _make_store(new, "new-match").close()
            _add_round(live, 2)
            assert live.begin_match({"match_id": "late-match", "started_at": 3000.0})
            _add_round(live, 1, "late-match")
            assert live.end_match("old-match", ended_at=2500.0)
            assert live.flush()
            if restart:
                _restart()
            here = st.default_db_path()
        assert sorted(_ids(here)) == ["late-match", "new-match", "old-match"]
        assert _labels(here) == ["r1", "r2"]
        assert _match(here)["match"]["ended_at"] == 2500.0
        assert [[e["payload"]["seq"] for e in r["events"]] for r in _match(here)["rounds"]] == [[1], [2]]
        assert _labels(here, "late-match") == ["r1"]
    finally:
        live.close()
    # the old build is gone: its file is put aside, and nothing is brought twice
    before = _match(here)
    st.default_db_path()
    assert not (old / "tft_rounds.db").exists()
    assert _match(here) == before


def test_an_old_build_started_again_after_the_move_loses_nothing(app):
    # its file was renamed, so it makes a new one: the same game goes on there
    # without its first rounds, which must not replace the ones already moved
    old, new = app
    live = _make_store(old)
    _add_round(live, 1)
    live.close()
    (old / ".salt").write_bytes(OLD_SALT)
    here = st.default_db_path()
    assert not (old / "tft_rounds.db").exists()
    again = _make_store(old)
    _add_round(again, 2)
    assert again.begin_match({"match_id": "late-match", "started_at": 3000.0})
    again.close()
    assert st.default_db_path() == here
    assert sorted(_ids(here)) == ["late-match", "old-match"]
    assert _labels(here) == ["r1"]
    (aside,) = new.glob("tft_rounds.late-*.db")
    assert _labels(aside) == ["r2"]


def test_a_match_both_builds_changed_is_kept_reported_and_put_aside(app, monkeypatch, caplog):
    old, new = app
    live = _make_store(old)
    try:
        with monkeypatch.context() as m:
            _hold_open(m)
            here = st.default_db_path()
            mine = st.RoundStore.open(here)
            _add_round(mine, 1)
            mine.close()
            _add_round(live, 2)
            assert st.default_db_path() == here
        assert _labels(here) == ["r1"]
        (aside,) = new.glob("tft_rounds.late-*.db")
        assert _labels(aside) == ["r2"]
        assert "1 match(es)" in caplog.text
    finally:
        live.close()


def test_late_rows_under_another_salt_are_reported_not_mixed_in(app, monkeypatch, caplog):
    old, _new = app
    _old_store(old)
    with monkeypatch.context() as m:
        _hold_open(m)
        here = st.default_db_path()
    _make_store(old, "late-match").close()
    (old / ".salt").write_bytes(b"x" * 32)
    before = _files(old)
    st.default_db_path()
    assert _ids(here) == ["old-match"]
    assert _files(old) == before
    assert "another salt" in caplog.text


class _KilledError(BaseException):
    pass


@pytest.mark.parametrize("where", ["copy", "salt", "rename", "retire"])
def test_a_move_killed_at_any_step_is_finished_by_the_next_start(app, monkeypatch, where):
    old, _new = app
    _old_store(old)

    def die(*_args, **_kw):
        raise _KilledError

    with monkeypatch.context() as m:
        target = {"copy": (location.shutil, "copyfile"), "salt": (location, "atomic_write_bytes"),
                  "rename": (location, "_install"), "retire": (location, "_retire")}[where]
        m.setattr(*target, die)
        with pytest.raises(_KilledError):
            st.default_db_path()
    _restart()
    here = st.default_db_path()
    assert _ids(here) == ["old-match"]
    assert st.load_salt() == OLD_SALT
    assert (old / "tft_rounds.db.moved").is_file()
    assert not (old / "tft_rounds.db").exists()


def test_a_merge_killed_before_it_commits_changes_nothing_and_is_done_again(app, monkeypatch):
    old, _new = app
    _old_store(old)
    with monkeypatch.context() as m:
        _hold_open(m)
        here = st.default_db_path()
    _make_store(old, "late-match").close()

    def die(*_args, **_kw):
        raise _KilledError

    with monkeypatch.context() as m:
        m.setattr("tft.rounds.late_rows.write_note", die)
        with pytest.raises(_KilledError):
            st.default_db_path()
    assert _ids(here) == ["old-match"]
    _restart()
    assert sorted(_ids(st.default_db_path())) == ["late-match", "old-match"]


def test_no_round_is_lost_while_another_process_keeps_writing(app):
    # the real thing: a second process writes to the old place during the move
    old, _new = app
    _old_store(old)
    code = ("import sys, time\n"
            "from tft.rounds import store as st\n"
            "s = st.RoundStore.open(sys.argv[1])\n"
            "for seq in range(1, 151):\n"
            "    s.upsert_round('old-match', seq, label=f'r{seq}')\n"
            "    s.flush()\n"
            "    if seq == 5: print('go', flush=True)\n"
            "    time.sleep(0.005)\n"
            "sys.exit(not s.close())\n")
    env = {k: v for k, v in os.environ.items() if k != rp.STATE_ROOT_ENV}
    with subprocess.Popen([sys.executable, "-c", code, str(old / "tft_rounds.db")], text=True,
                          cwd=Path(__file__).parents[1], env=env, stdout=subprocess.PIPE) as proc:
        assert proc.stdout.readline().strip() == "go"
        while proc.poll() is None:
            location._OLD._retry_at = 0.0
            st.default_db_path()
        assert proc.returncode == 0
    location._OLD._retry_at = 0.0
    assert _labels(st.default_db_path()) == [f"r{seq}" for seq in range(1, 151)]
    assert not (old / "tft_rounds.db").exists()
