# arch: size rotation for logs outside core/log_setup | section=core | frozen=no
"""
core/log_rotation.py - size caps for the logs core/log_setup does not own.

RM-718 (a). `core/log_setup.py` (frozen) rotates RC's own dated daily log, and
`core/log_retention.py` trims the top-level `logs/*.log*` to 100 MiB. Two
writers outside RC's process bypassed both and never rotated: measured
2026-10-24, `logs/replay_roster.log` was 59.5 MB (tools/replay_roster_pull.py
appended its `--log-file` forever, ~40 KB per hourly run) and
`logs/lcu_agent.log` 27.3 MB (tools/lcu_agent.py used a plain FileHandler).
Together they held 87 of the dir's 94.3 MiB.

Two shapes, one rotation scheme (`name`, `name.1` .. `name.N`; the oldest
generation is dropped, so the bound is (1 + backup_count) * max_bytes):

  - `rotate_if_oversize(path)` for a ONE-SHOT writer that opens its log once
    per run (a scheduled task): rotate at open time, then append.
  - `rotating_file_handler(path)` for a LONG-LIVED writer: a stdlib
    RotatingFileHandler whose refused rollover degrades to appending.

Windows refuses to rename a file another process holds open. Both shapes
therefore treat a refused rename as "keep appending to the oversize file":
the bound slips until the next attempt, but no record is lost and nothing
raises into the writer. A refused rotation normally changes NOTHING on disk:
the base file is staged aside first (the step a holder refuses - measured
2026-10-25 as PermissionError WinError 32, a sharing violation), and a later
refusal rolls the applied renames back. The roll-back is best effort: a rename
refused during it leaves that file where the failed step put it - one backup
slot higher, or a scratch name that recover_orphans() puts back in the chain
or preserves under a recovered name. Every roll-back rename is no-clobber
(`_move_no_clobber`, RM-864 a), so a refused step never lets a later one
overwrite its file: the refusal itself loses nothing, but a file it leaves one
slot higher is dropped one rotation earlier than it would have been.

CRASH SAFETY. Scratch names are per writer (`<name>.rotating.<pid>.<token>`,
`<name>.dropping.<pid>.<token>`), so a rotation never renames onto a file a
dead writer left behind - the shared names they replaced did exactly that
(verifier probe D, 2026-10-24: a crash between renames, then one rotation,
left only the newest generation). Every rotation and every handler open first
runs recover_orphans(), which puts an orphan back in the chain or under a
unique `recovered-*` name; it never overwrites and never deletes.

WHY NO WinError 5 RETRY AND NO fsync (core/polled_json's doctrine for atomic
writes). A refused rename here means another process holds the log open for
its own lifetime, not a reader's millisecond poll, so an in-call retry only
stalls the logging call that triggered the rollover. The retry lives one level
up instead: the handler re-attempts after `_RETRY_AFTER_S`, the one-shot
writer on its next run. Nothing is written here - rotation only renames
existing files - so there is no payload to fsync.

NEVER LOG FROM HERE. tools/lcu_agent.py puts the handler on the ROOT logger
(basicConfig), so a record emitted by this module during a rollover re-enters
the same handler mid-rollover. Verifier repro 2026-10-24: a refusal warning
logged before the retry deadline was set recursed - 121 refusal lines, 3
RecursionErrors, dropped records. A refusal is written straight into the log
file instead, once per streak, and counted on the handler.
"""
from __future__ import annotations

import glob
import logging
import numbers
import os
import secrets
import time
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Optional, Union

DEFAULT_MAX_BYTES = 5 * 1024 * 1024
DEFAULT_BACKUP_COUNT = 2

# After a refused rollover, how long the handler appends before trying again.
# Without a pause every record would close, fail to rename and reopen the file.
_RETRY_AFTER_S = 60.0

PathLike = Union[str, os.PathLike]


def _require_int(name: str, value: object) -> None:
    """S144-T-2070 / -2071. A cap or a backup count is a whole int, never a
    bool, a float or a string. A NaN cap compared False both ways (a one-shot
    writer rotated on every run, a handler never rolled over); inf never rolled
    over; a float backup count reached range() only after try_rotate had staged
    the live log aside, so the TypeError stranded it under a scratch name."""
    if isinstance(value, bool) or not isinstance(value, numbers.Integral):
        raise TypeError(
            f"{name} must be an int, got {type(value).__name__} {value!r}")


def _validate_backups(backup_count: int) -> None:
    _require_int("backup_count", backup_count)
    if backup_count < 1:
        raise ValueError(
            f"backup_count must be >= 1, got {backup_count!r} - zero backups "
            "turns a rotation into an unrecoverable truncation"
        )


def _validate(max_bytes: int, backup_count: int) -> None:
    _require_int("max_bytes", max_bytes)
    if max_bytes <= 0:
        raise ValueError(
            f"max_bytes must be >= 1, got {max_bytes!r} - a non-positive cap "
            "rotates on every write"
        )
    _validate_backups(backup_count)


def _backup(path: Path, i: int) -> Path:
    return path.with_name(f"{path.name}.{i}")


def refusal_note(path: PathLike, err: BaseException) -> str:
    """The one line a writer appends to its own log when a rotation is refused.

    ASCII only (S144-T-2073): a log name or an error text outside ASCII is
    backslash-escaped, so the note fits any handler encoding and never costs
    the record that triggered the rollover."""
    stamp = time.strftime("%Y-%m-%d %H:%M:%S")
    note = (f"{stamp} WARNING log rotation refused for {Path(path).name} "
            f"({type(err).__name__}: {err}) - appending to the oversize file\n")
    return note.encode("ascii", "backslashreplace").decode("ascii")


def _token() -> str:
    return secrets.token_hex(4)


def _scratch(path: Path, kind: str) -> Path:
    """Per-writer scratch name: `<name>.<kind>.<pid>.<token>`. Two writers - or
    two rotations of one writer - can never share one, so a scratch file left
    by a crash is never the target of a later rotation's rename."""
    return path.with_name(f"{path.name}.{kind}.{os.getpid()}.{_token()}")


_RECOVERED_LABEL = {"rotating": "recovered-staged", "dropping": "recovered-dropped"}


def _recovered_name(path: Path, kind: str) -> Path:
    """Unique preserved name for an orphaned scratch file. Outside the
    numbered `.1` .. `.N` set, so no rotation ever renames onto it; it still
    matches `logs/*.log*`, so core/log_retention ages it out like any log."""
    return path.with_name(
        f"{path.name}.{_RECOVERED_LABEL[kind]}.{os.getpid()}.{_token()}")


# RM-864 (a). Windows os.rename refuses an existing destination, so a rename
# there is already no-replace. POSIX os.rename silently replaces one, so the
# exists() check alone leaves a window in which a file created at `dst` is
# overwritten: off Windows the move is os.link (which refuses an existing
# `dst` everywhere) plus an unlink of `src`.
_NO_REPLACE_BY_LINK = os.name != "nt"


def _move_no_clobber(src: Path, dst: Path) -> bool:
    """Rename `src` to `dst` only if `dst` does not exist. Never overwrites.

    False means `src` was not moved: `dst` exists, a primitive refused, or
    (off Windows) the filesystem has no hard links. `src` keeps its bytes and
    its name - for the recovery callers a unique scratch name no rotation
    reuses, for the try_rotate roll-back the slot the failed step put it in."""
    if dst.exists():
        return False
    if not _NO_REPLACE_BY_LINK:
        try:
            os.rename(src, dst)  # refuses an existing dst on Windows
        except OSError:
            return False
        return True
    try:
        os.link(src, dst)  # refuses an existing dst on every platform
    except OSError:
        return False
    try:
        os.unlink(src)
    except OSError:
        # Both names would survive, and the next recovery would preserve the
        # same orphan again. Undo the link; `src` is where it was.
        try:
            os.unlink(dst)
        except OSError:
            pass
        return False
    return True


def _orphans(path: Path) -> list[tuple[str, Path]]:
    """Scratch files a crashed rotation left behind: (kind, path), newest
    first. Matches the per-writer names and the legacy bare `.rotating` /
    `.dropping`. One non-recursive, pattern-scoped listing of the log's dir."""
    found = []
    for kind in ("rotating", "dropping"):
        pattern = glob.escape(path.name) + f".{kind}*"
        try:
            for p in path.parent.glob(pattern):
                if p.is_file():
                    found.append((kind, p))
        except OSError:
            continue

    def _key(item):
        try:
            return (item[1].stat().st_mtime, item[1].name)
        except OSError:
            return (0.0, item[1].name)

    return sorted(found, key=_key, reverse=True)


def recover_orphans(path: PathLike, backup_count: int = DEFAULT_BACKUP_COUNT) -> int:
    """Recover scratch files left by a rotation that died mid-way. Never
    overwrites and never deletes; returns how many were recovered.

    A staged base (`.rotating`) is the newest backup generation: it goes back
    into the chain as `.1` when that slot is free (the crash came after the
    shift), which completes the interrupted rotation. Otherwise - and for a
    `.dropping` file, which was about to be dropped - it moves to a unique
    `recovered-*` name. If even that is impossible the orphan stays under its
    own unique name, which no later rotation reuses.

    Caveat: a concurrent writer's IN-FLIGHT scratch looks the same. Moving it
    costs that writer its rotation (it fails and rolls back) but never data.
    """
    path = Path(path)
    recovered = 0
    for kind, orphan in _orphans(path):
        if kind == "rotating" and backup_count >= 1 \
                and _move_no_clobber(orphan, _backup(path, 1)):
            recovered += 1
            continue
        if _move_no_clobber(orphan, _recovered_name(path, kind)):
            recovered += 1
    return recovered


def try_rotate(path: PathLike, backup_count: int = DEFAULT_BACKUP_COUNT) -> Optional[OSError]:
    """Shift `path` -> `path.1` -> ... -> `path.<backup_count>`, all or
    nothing as far as the roll-back allows.

    Returns None on success (the previous `path.<backup_count>` is dropped),
    or the OSError that stopped it - in which case every file is back where it
    was, unless a roll-back rename is refused too (best effort, see the module
    docstring). A missing `path` returns FileNotFoundError. Never logs.

    Order: 0) recover any scratch a crashed rotation left behind; 1) stage the
    base file aside under a per-writer name - the rename a holder refuses,
    tried before anything else is touched; 2) move the oldest backup to a
    per-writer drop name instead of overwriting it; 3) shift the rest up;
    4) staged -> `.1`. A refusal after step 1 tries to undo every applied
    rename in reverse, each no-clobber. When step 0 recovered anything, the
    drop in step 2 is preserved under a recovered name instead of deleted:
    right after a crash the chain holds more generations than the bound, and
    none of them is lost to it.
    """
    _validate_backups(backup_count)
    path = Path(path)
    recovered = recover_orphans(path, backup_count)
    if not path.is_file():
        return FileNotFoundError(2, "no such log file", str(path))
    staged = _scratch(path, "rotating")
    try:
        os.replace(path, staged)
    except OSError as exc:
        return exc
    applied: list[tuple[Path, Path]] = [(path, staged)]
    oldest = _backup(path, backup_count)
    dropped = _scratch(path, "dropping")
    try:
        if oldest.is_file():
            os.replace(oldest, dropped)
            applied.append((oldest, dropped))
        for i in range(backup_count - 1, 0, -1):
            src = _backup(path, i)
            if src.is_file():
                dst = _backup(path, i + 1)
                os.replace(src, dst)
                applied.append((src, dst))
        os.replace(staged, _backup(path, 1))
    except OSError as exc:
        for src, dst in reversed(applied):
            # No-clobber, not replace: never overwrite a file that appeared at
            # the original name in the meantime, or one a refused earlier step
            # left in place (a plain rename replaces both off Windows, RM-864).
            _move_no_clobber(dst, src)
        return exc
    if dropped.exists():
        if recovered:
            _move_no_clobber(dropped, _recovered_name(path, "dropping"))
        else:
            try:
                dropped.unlink()  # the bounded drop of the oldest generation
            except OSError:
                pass  # matches logs/*.log*, so core/log_retention sweeps it later
    return None


def rotate(path: PathLike, backup_count: int = DEFAULT_BACKUP_COUNT) -> bool:
    """True when `path` was rotated; False when it is missing or the rotation
    was refused (nothing changed, roll-back permitting - see try_rotate)."""
    return try_rotate(path, backup_count) is None


def rotate_if_oversize(
    path: PathLike,
    max_bytes: int = DEFAULT_MAX_BYTES,
    backup_count: int = DEFAULT_BACKUP_COUNT,
) -> bool:
    """Rotate `path` when it is at or over `max_bytes`. Returns True if it
    rotated. A missing or unreadable file is left alone."""
    _validate(max_bytes, backup_count)
    path = Path(path)
    try:
        size = path.stat().st_size
    except OSError:
        return False
    if size < max_bytes:
        return False
    return rotate(path, backup_count)


class LFFileHandler(logging.FileHandler):
    """FileHandler that writes LF rows on every OS.

    The stdlib ``FileHandler._open`` passes no ``newline=``, so on Windows the
    text layer turns each record's trailing LF into CRLF (RM-481). Rows land
    LF here, matching the repo's binary-append and ``newline="\\n"`` writers,
    so a byte-exact reader sees one convention.
    """

    def _open(self):
        return self._builtin_open(
            self.baseFilename, self.mode,
            encoding=self.encoding, errors=self.errors, newline="\n")


class LFRotatingFileHandler(RotatingFileHandler):
    """RotatingFileHandler that writes LF rows on every OS (see LFFileHandler)."""

    def _open(self):
        return self._builtin_open(
            self.baseFilename, self.mode,
            encoding=self.encoding, errors=self.errors, newline="\n")


class SafeRotatingFileHandler(LFRotatingFileHandler):
    """LF-writing RotatingFileHandler whose failed rollover degrades to appending.

    The stdlib doRollover closes the stream, then renames. When the rename
    raises (Windows: another process holds the file), the exception surfaces in
    emit(), the record is dropped through handleError(), and the stream is left
    None - so every following record retries the rename and is dropped too.

    Here a refused rollover reopens the same file, writes the record, and
    waits `_RETRY_AFTER_S` before trying again. The retry deadline is set
    BEFORE anything else happens and a re-entrancy guard blocks a nested
    rollover, so nothing reached from inside doRollover can recurse into it.
    `refused_rollovers` counts the current streak of refusals (a success
    resets it); the first refusal of a streak is noted in the file itself,
    best effort - a note that cannot be written never costs the record.

    The stdlib signature, with this module's defaults and validation
    (S144-T-2072): constructed directly, as tools/lcu_agent.py does, the
    stdlib defaults (maxBytes=0, backupCount=0) never rotate, and a zero
    backupCount raised ValueError out of every rollover, dropping a record per
    retry window while the file grew. Both are refused before the file opens.
    """

    def __init__(self, filename: PathLike, mode: str = "a",
                 maxBytes: int = DEFAULT_MAX_BYTES,
                 backupCount: int = DEFAULT_BACKUP_COUNT,
                 encoding: Optional[str] = None, delay: bool = False,
                 errors: Optional[str] = None) -> None:
        _validate(maxBytes, backupCount)
        super().__init__(filename, mode, maxBytes, backupCount, encoding,
                         delay, errors)
        # Handler open: recover what a writer that died mid-rotation left.
        recover_orphans(Path(self.baseFilename), self.backupCount)
        self._retry_at = 0.0
        self._in_rollover = False
        self.refused_rollovers = 0
        self.last_refusal: Optional[str] = None

    def shouldRollover(self, record: logging.LogRecord) -> bool:
        if self._in_rollover or time.monotonic() < self._retry_at:
            return False
        return bool(super().shouldRollover(record))

    def doRollover(self) -> None:
        if self._in_rollover:
            return
        self._in_rollover = True
        # Deadline first: whatever runs below, a nested emit cannot retry.
        self._retry_at = time.monotonic() + _RETRY_AFTER_S
        try:
            if self.stream:
                self.stream.close()
                self.stream = None  # type: ignore[assignment]
            err = try_rotate(Path(self.baseFilename), self.backupCount)
            if not self.delay:
                self.stream = self._open()
            if err is None:
                self._retry_at = 0.0
                self.refused_rollovers = 0
                return
            self.refused_rollovers += 1
            self.last_refusal = f"{type(err).__name__}: {err}"
            if self.refused_rollovers == 1:
                if self.stream is None:
                    self.stream = self._open()
                # Straight into the file, never through logging. Best effort:
                # a failed note must not drop the record being emitted.
                try:
                    self.stream.write(refusal_note(self.baseFilename, err))
                    self.stream.flush()
                except (OSError, ValueError):
                    pass
        finally:
            self._in_rollover = False


def rotating_file_handler(
    path: PathLike,
    max_bytes: int = DEFAULT_MAX_BYTES,
    backup_count: int = DEFAULT_BACKUP_COUNT,
    encoding: str = "utf-8",
) -> SafeRotatingFileHandler:
    """A size-bounded file handler: at most (1 + backup_count) files of about
    `max_bytes` each."""
    _validate(max_bytes, backup_count)
    return SafeRotatingFileHandler(
        str(path), maxBytes=max_bytes, backupCount=backup_count, encoding=encoding,
    )
