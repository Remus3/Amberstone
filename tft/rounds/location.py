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
#
# The old build may still be running (RM-2269). A copy counts only when the old
# files did not change under it, and rows written there after the move are
# brought over when someone next asks (late_rows.py).
from __future__ import annotations

import contextlib
import filecmp
import logging
import shutil
import sqlite3
import tempfile
import threading
import time
from pathlib import Path
from typing import TYPE_CHECKING

from core.polled_json import atomic_write_bytes
from core.runtime_paths import data_dir, install_root, is_installed_bundle
from tft.rounds import late_rows

if TYPE_CHECKING:
    from collections.abc import Generator

log = logging.getLogger(__name__)

DB_NAME = "tft_rounds.db"
SALT_NAME = ".salt"
EXPORTS_NAME = "exports"
MOVED = ".moved"  # added to the old file's name once it has been copied
RETRY_S = 30.0  # between two attempts at a copy that failed
COPY_TRIES = 3  # at once, while the old store is being written
BUSY_TIMEOUT_S = 5.0  # as the store's own writer waits for a lock
# errors SQLite calls operational although the file itself is what is wrong
_BAD_FILE = frozenset((sqlite3.SQLITE_ERROR, sqlite3.SQLITE_READONLY))


def _wal(db: Path) -> Path:
    return db.with_name(db.name + "-wal")


def copy_db(src: Path, dst: Path) -> None:
    """Copy a store byte for byte: the db file, then its -wal when present."""
    # The source is never opened by SQLite: even a mode=ro open of a WAL db
    # makes -shm / -wal files beside it and leaves them. The -shm index is not
    # copied; SQLite rebuilds it from the copied -wal, so rows that were not
    # checkpointed reach the copy. A writer in the middle of a transaction can
    # make the copy stale; it can never change the source.
    shutil.copyfile(src, dst)
    if _wal(src).is_file():
        shutil.copyfile(_wal(src), _wal(dst))


def _same(src: Path, dst: Path) -> bool:
    # db, then -wal, as they were copied: equal again means that neither changed
    # between the end of the copy and now, so both are of one moment
    return filecmp.cmp(src, dst, shallow=False) and (
        filecmp.cmp(_wal(src), _wal(dst), shallow=False) if _wal(dst).exists()
        else not _wal(src).exists())


def _size_and_time(path: Path) -> list:
    try:
        st = path.stat()
    except FileNotFoundError:
        return [0, 0]
    return [st.st_size, st.st_mtime_ns]


def _stamp(db: Path) -> list:
    """Return the sizes and times of a store's files; they change with every write."""
    return _size_and_time(db) + _size_and_time(_wal(db))


@contextlib.contextmanager
def _checked_copy(old: Path, here: Path) -> Generator[Path, None, None]:
    # a whole, readable copy of the old store, in a folder of its own in `here`
    here.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="moving-", dir=here,
                                     ignore_cleanup_errors=True) as tmp:
        for n in range(COPY_TRIES):
            db = Path(tmp) / str(n) / DB_NAME
            db.parent.mkdir()
            copy_db(old / DB_NAME, db)
            if _same(old / DB_NAME, db):
                break
        else:
            msg = "the store changed while it was copied"
            raise BlockingIOError(msg)
        with contextlib.closing(sqlite3.connect(db)) as conn:
            (verdict,) = conn.execute("PRAGMA quick_check").fetchone()
            if verdict != "ok":
                raise sqlite3.DatabaseError(verdict)
            conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        yield db


def _install(db: Path, target: Path) -> None:
    db.rename(target)


def _bring(old: Path, here: Path) -> list:
    stamp = _stamp(old / DB_NAME)  # first: a later write must not look like a known one
    with _checked_copy(old, here) as db:
        with contextlib.closing(sqlite3.connect(db)) as conn:
            late_rows.note_move(conn, stamp)
        # the store's match ids and player keys are made with its salt
        if (old / SALT_NAME).is_file():
            atomic_write_bytes(here / SALT_NAME, (old / SALT_NAME).read_bytes())
        if (old / EXPORTS_NAME).is_dir():
            shutil.copytree(old / EXPORTS_NAME, here / EXPORTS_NAME, dirs_exist_ok=True)
        _install(db, here / DB_NAME)  # last: its presence means the move is done
    return stamp


def _retire(path: Path) -> None:
    target, n = path.with_name(path.name + MOVED), 1
    while target.exists():  # an old build that ran again made another one
        n += 1
        target = path.with_name(f"{path.name}{MOVED}{n}")
    path.rename(target)


def _retire_all(old: Path, stamp: list) -> None:
    if _stamp(old / DB_NAME) != stamp:
        return  # written to since: the next look brings that over first
    with contextlib.suppress(OSError):  # in use, or a read-only folder: all of it stays
        for path in (old / DB_NAME, _wal(old / DB_NAME), old / (DB_NAME + "-shm")):
            if path.exists():
                _retire(path)


def _is_damage(exc: sqlite3.Error) -> bool:
    if not isinstance(exc, sqlite3.OperationalError):
        return True
    return getattr(exc, "sqlite_errorcode", sqlite3.SQLITE_BUSY) & 0xFF in _BAD_FILE


def _salt(folder: Path) -> bytes | None:
    try:
        return (folder / SALT_NAME).read_bytes()
    except FileNotFoundError:
        return None


class _OldStore:
    # a store left in the install folder, until it has been brought over
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._retry_at = 0.0  # monotonic time of the next attempt
        self._unreadable: set[Path] = set()
        self._seen: list | None = None  # stamp of the old files when last looked at

    def folder(self, here: Path) -> Path | None:
        """Return the folder whose store still has to come to `here`, or None."""
        old = self._left(here)
        return None if old is None or (here / DB_NAME).exists() else old

    def _left(self, here: Path) -> Path | None:
        install = install_root()
        old = install / "data" / "tft"
        if old == here or old in self._unreadable:
            return None
        return old if is_installed_bundle(install) and (old / DB_NAME).is_file() else None

    def settle(self, here: Path) -> None:
        """Bring the old store, or what it gained since, to `here`; never raises."""
        with self._lock:
            old = self._left(here)
            if old is None or time.monotonic() < self._retry_at:
                return
            moved = (here / DB_NAME).exists()
            try:
                if moved:
                    self._catch_up(old, here)
                    return
                stamp = _bring(old, here)
            except (OSError, sqlite3.Error) as exc:
                if isinstance(exc, sqlite3.Error) and _is_damage(exc):
                    self._unreadable.add(old)
                    log.exception("tft rounds: the store in the install folder cannot be read; it "
                                  "stays there and %s", "what it gained since the move is not here"
                                  if moved else "a new one starts")
                else:
                    self._retry_at = time.monotonic() + RETRY_S
                    log.exception("tft rounds: the store in the install folder was not copied; it "
                                  "stays there and is tried again in %.0f s", RETRY_S)
                return
            log.info("tft rounds: the store in the install folder was copied to the state root")
            self._done(old, stamp)

    def _done(self, old: Path, stamp: list) -> None:
        self._seen = stamp
        _retire_all(old, stamp)

    def _catch_up(self, old: Path, here: Path) -> None:
        stamp = _stamp(old / DB_NAME)
        if stamp == self._seen:
            return
        with contextlib.closing(sqlite3.connect(here / DB_NAME)) as conn:
            note = late_rows.read_note(conn)
        if note is None or _salt(old) != _salt(here):
            self._seen = stamp
            log.warning("tft rounds: a store in the install folder is left there: %s",
                        "the one here did not come from it" if note is None
                        else "it was made with another salt, so its players cannot be matched")
            return
        if stamp != note.stamp:
            with _checked_copy(old, here) as late:
                with (contextlib.closing(sqlite3.connect(late)) as theirs,
                      contextlib.closing(sqlite3.connect(here / DB_NAME, timeout=BUSY_TIMEOUT_S,
                                                         isolation_level=None)) as ours):
                    merged = late_rows.merge(ours, theirs, note, stamp)
                if merged.clashes:
                    aside = here / f"tft_rounds.late-{int(float(merged.origin or 0))}.db"
                    atomic_write_bytes(aside, late.read_bytes())
            log.info("tft rounds: %d match(es) an older build went on with were brought over",
                     merged.brought)
            if merged.clashes:
                self._seen = stamp
                log.warning("tft rounds: %d match(es) differ in the install folder and here; the "
                            "ones here are kept and the others are in %s", merged.clashes, aside.name)
                return
        self._done(old, stamp)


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
