"""The per-round TFT store lives under the state root, in one place for every user of it.

In the packaged app `RC_STATE_ROOT` names the per-user folder; the recorder,
the :8888 routes and the ground-truth backfill all have to land there and
never in the install folder. A store an earlier build left in the install
folder is copied over once, with its salt.
"""
from __future__ import annotations

import queue
import shutil
import sqlite3
import time
from contextlib import closing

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
