"""Where the per-round store, its salt and its exports live (WA9)."""
# `<state root>/data/tft` (core/runtime_paths.py): the checkout in dev, the
# per-user folder in the packaged app. Every reader and writer that names no
# path of its own asks this module, on each use, so they cannot disagree.
#
# A packaged build from before this module kept the store in its install
# folder, which an app update replaces. Such a store is brought over the first
# time anyone asks where the store is. SQLite never opens the old file: it is
# copied, checked, and then only renamed, so nothing is lost if the copy fails.
# Until the copy works no new store may start in its place. A checkout is never
# touched: only an installed bundle has something to bring over.
from __future__ import annotations

import contextlib
import logging
import shutil
import sqlite3
import tempfile
import threading
import time
from pathlib import Path

from core.polled_json import atomic_write_bytes
from core.runtime_paths import data_dir, install_root, is_installed_bundle

log = logging.getLogger(__name__)

DB_NAME = "tft_rounds.db"
SALT_NAME = ".salt"
EXPORTS_NAME = "exports"
MOVED = ".moved"  # added to the old file's name once it has been copied
RETRY_S = 30.0  # between two attempts at a copy that failed


def copy_db(src: Path, dst: Path) -> None:
    """Copy a store byte for byte: the db file, then its -wal when present."""
    # The source is never opened by SQLite: even a mode=ro open of a WAL db
    # makes -shm / -wal files beside it and leaves them. The -shm index is not
    # copied; SQLite rebuilds it from the copied -wal, so rows that were not
    # checkpointed reach the copy. A writer in the middle of a transaction can
    # make the copy stale; it can never change the source.
    shutil.copyfile(src, dst)
    wal = src.with_name(src.name + "-wal")
    if wal.is_file():
        shutil.copyfile(wal, dst.with_name(dst.name + "-wal"))


def _bring(old: Path, here: Path) -> None:
    here.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="moving-", dir=here,
                                     ignore_cleanup_errors=True) as tmp:
        db = Path(tmp) / DB_NAME
        copy_db(old / DB_NAME, db)
        with contextlib.closing(sqlite3.connect(db)) as conn:
            conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            (verdict,) = conn.execute("PRAGMA quick_check").fetchone()
        if verdict != "ok":
            raise sqlite3.DatabaseError(verdict)
        # the store's match ids and player keys are made with its salt
        if (old / SALT_NAME).is_file():
            atomic_write_bytes(here / SALT_NAME, (old / SALT_NAME).read_bytes())
        if (old / EXPORTS_NAME).is_dir():
            shutil.copytree(old / EXPORTS_NAME, here / EXPORTS_NAME, dirs_exist_ok=True)
        db.rename(here / DB_NAME)  # last: its presence means the move is done


def _retire(path: Path) -> None:
    path.rename(path.with_name(path.name + MOVED))


class _OldStore:
    # a store left in the install folder, until it has been brought over
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._retry_at = 0.0  # monotonic time of the next attempt
        self._unreadable: set[Path] = set()

    def folder(self, here: Path) -> Path | None:
        """Return the folder whose store still has to come to `here`, or None."""
        install = install_root()
        old = install / "data" / "tft"
        if old == here or (here / DB_NAME).exists() or old in self._unreadable:
            return None
        return old if is_installed_bundle(install) and (old / DB_NAME).is_file() else None

    def settle(self, here: Path) -> None:
        """Bring the old store to `here` if there is one; never raises."""
        with self._lock:
            old = self.folder(here)
            if old is None or time.monotonic() < self._retry_at:
                return
            try:
                _bring(old, here)
            except (OSError, sqlite3.OperationalError):
                self._retry_at = time.monotonic() + RETRY_S
                log.exception("tft rounds: the store in the install folder was not copied; it "
                              "stays there and is tried again in %.0f s", RETRY_S)
                return
            except sqlite3.DatabaseError:
                self._unreadable.add(old)
                log.exception("tft rounds: the store in the install folder cannot be read; it "
                              "stays there and a new one starts")
                return
            log.info("tft rounds: the store in the install folder was copied to the state root")
            for suffix in ("", "-wal", "-shm"):
                with contextlib.suppress(OSError):  # it may be read-only, or have no such file
                    _retire(old / (DB_NAME + suffix))


_OLD = _OldStore()


def _here() -> Path:
    here = data_dir() / "tft"
    _OLD.settle(here)
    return here


def default_db_path() -> Path:
    """Return the store's file."""
    return _here() / DB_NAME


def default_salt_path() -> Path:
    """Return the install salt's file."""
    here = _here()
    old = _OLD.folder(here)
    # while the old store waits, keys must match the ones it holds
    waiting = old is not None and (old / SALT_NAME).is_file()
    return (old if waiting else here) / SALT_NAME


def default_exports_dir() -> Path:
    """Return the folder scrubbed fixtures and analysis exports go to."""
    return _here() / EXPORTS_NAME


def must_wait(db: Path) -> bool:
    """Tell whether an older store has to be brought to `db` before one is made there."""
    return db == data_dir() / "tft" / DB_NAME and _OLD.folder(db.parent) is not None
