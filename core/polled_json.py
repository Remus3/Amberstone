"""
core/polled_json.py - single source of truth for "polled JSON file" semantics.

AUDIT 2026-04-28 (proposal 1.3): coaching_data.json, all
data/<mode>_coaching_data.json files, and ops/runtime/health.json are
written by RC and polled (mtime + read) by overlays, web_dashboard, and
the supervisor. Every site re-implements the same tmp+replace + read +
isinstance(dict) dance, with subtle variations. This module centralises:

  - atomic_write_json(path, payload): write-then-rename
  - read_json_dict(path, default): always returns a dict; corrupt/non-dict
    files yield the default
  - remove_if_holds(path, expected): remove a lock / claim file only while
    it still holds the bytes the caller read (S144-Q-139; the shared break
    of the ops/loop and supervisor singleton locks)

RM-264 (2026-10-04): the PolledJsonFile wrapper class this module used to
advertise was REMOVED - it had zero production instantiations in five weeks,
its per-instance lock never delivered the per-path serialization it promised,
and the read-modify-write callers (core/cost_tracker.py) already serialize
through their own lock. A read-modify-write is read_json_dict -> mutate ->
atomic_write_json under the caller's own lock.

Migration target: any new polled-JSON site should use these helpers; legacy
sites are migrated opportunistically as they are touched.

Durability contract (RM-263, 2026-10-04): every writer flushes and fsyncs the
scratch file BEFORE the rename publishes it, so a hard kill (`taskkill /F` is
the prescribed restart path) or a power loss leaves either the old content or
the complete new content - never a correctly-named file holding zero or
partial bytes. Measured cost on Legion: ~1.2 ms median / ~3 ms p95 per 2 KB
write, against a coach tick measured in seconds. LIMIT, stated so nobody
over-trusts it: the parent DIRECTORY is not fsynced (Windows cannot open a
directory handle for fsync), so after a power loss the rename itself may be
lost and the reader sees the OLD content - stale, but never torn.
"""
from __future__ import annotations

import contextlib
import copy
import json
import logging
import os
import re
import secrets
import time
from pathlib import Path
from typing import Any, Optional

_log = logging.getLogger("rc.polled_json")

# os.replace can transiently raise PermissionError (WinError 5) on Windows
# when a concurrent reader holds the destination open (share-lock during the
# read; window is usually <100 ms). These files are polled by design, so the
# contention is routine. Brief retry-with-backoff clears it - same pattern
# already applied to ops/rc_supervisor.atomic_write_json (2026-05-02);
# see reference_os_replace_winerror5.
_REPLACE_RETRY_DELAYS_S = (0.025, 0.05, 0.2)


def _replace_with_retry(src: Path, dst: Path) -> None:
    """os.replace with bounded backoff (~275 ms worst case, then re-raise)."""
    for i in range(len(_REPLACE_RETRY_DELAYS_S) + 1):
        try:
            os.replace(src, dst)
            return
        except PermissionError:
            if i >= len(_REPLACE_RETRY_DELAYS_S):
                raise
            time.sleep(_REPLACE_RETRY_DELAYS_S[i])


def _scratch_path(path: Path) -> Path:
    """A PER-WRITER scratch name, as a sibling of the destination.

    LANE 8 CYCLE 24 (W5): this used to be `path.with_suffix(path.suffix +
    ".tmp")` - derived from the destination ALONE, so every writer of a given
    file opened the SAME scratch file. Two concurrent writers then interleave:
    B truncates and renames the scratch file while A is still filling it, and
    A's remaining bytes land in the published destination. Measured on win32
    with two threads writing one file, 240 writes: 5 reads came back torn and
    unparseable - precisely the failure this module's docstring promises cannot
    happen. Note the DETECTION is probabilistic even though the defect is not:
    the same experiment run again may see zero torn reads, which is why the
    guards in tests/test_polled_json_lane8_cycle24.py are the STRUCTURAL ones
    (distinct scratch names) and the contention tests there are labelled smoke
    tests rather than guards.

    Reachability is not hypothetical: data/force_scan.json has FOUR
    independent writers - core/hotkeys.py _trigger_force_scan,
    dashboard/_writers.py force_vision_scan, coaches/arena_coach.py
    Coach._on_state_received, and tools/lcu_agent.py _write_force_scan_marker,
    which runs in its OWN PROCESS (the RC-LCUAgent ONLOGON task when this was
    measured; a child of the rc-shell service host since the 2026-10-31
    launcher cutover) and is the motivating case for the pid below.
    coaching_data.json has at least THREE: app/__init__.py
    OverlayApp._init_data_file and OverlayApp._write_data,
    dashboard/_writers.py set_pregame, and coach_integration/_coach.py
    CoachIntegration._write_fields, which hand-rolled
    `data_file.with_suffix(".tmp")` until RM-258/RM-261 routed it through here
    (repo-wide guard: tests/test_atomic_write_guard_rm258_rm261.py). The
    symbols are pinned by tests/test_writer_inventory_cites_s144p49.py.

    The pid is part of the name because the writers can be separate processes
    (the hotkey listener and the LCU agent each run as their own process -
    ONLOGON tasks when this was written, service-host children since the
    cutover), which is exactly the case no in-process lock can serialize. It
    stays a SIBLING of the destination because os.replace is only atomic
    within one filesystem.

    coaches/sr_user_builds.py `_save` carried this same fix first (its W6
    per-writer scratch name, lane 8 cycle 22), applied to a single consumer
    while the contract module kept the defect -
    feedback_resolver_fix_is_not_a_consumer_fix. RM-258 has since moved
    `_save` onto atomic_write_json here.
    """
    return path.with_name(f"{path.name}.{os.getpid()}.{secrets.token_hex(4)}.tmp")


# The suffix `_scratch_path` appends: `.<pid>.<secrets.token_hex(4)>.tmp`.
_SCRATCH_SUFFIX_RE = r"\.\d+\.[0-9a-f]{8}\.tmp"


def sweep_stale_scratch(
    dest: Path, max_age_s: float, *, now: Optional[float] = None
) -> int:
    """S144-Q-126: remove the scratch a HARD KILL orphaned for `dest`; return
    how many files went.

    `_write_then_replace` unlinks its scratch on any Python-visible failure,
    but `taskkill /F` between the scratch write and the rename runs no Python,
    so the scratch stays for ever. A writer that owns `dest` calls this once
    at start. Only regular files named `dest.name` plus exactly the
    `_scratch_path` suffix are candidates (another destination's scratch is
    that writer's to sweep), and only those STRICTLY older than `max_age_s`,
    so a concurrent writer's in-flight scratch is never pulled from under its
    rename. Scratch is regenerable by construction, so it is unlinked, not
    recycled. Never raises: a sweep must not stop the writer that calls it.
    """
    removed = 0
    try:
        dest = Path(dest)
        cutoff = (time.time() if now is None else now) - max_age_s
        pat = re.compile(re.escape(dest.name) + _SCRATCH_SUFFIX_RE)
        try:
            entries = list(dest.parent.iterdir())
        except OSError:
            return 0
        for entry in entries:
            if not pat.fullmatch(entry.name):
                continue
            try:
                if not entry.is_file() or entry.stat().st_mtime >= cutoff:
                    continue
                entry.unlink()
            except OSError:
                continue
            removed += 1
    except Exception:  # noqa: BLE001 - a sweep never fails its caller
        _log.debug("sweep_stale_scratch(%s) failed", dest, exc_info=True)
    return removed


def _write_then_replace(path: Path, data: bytes) -> None:
    """Shared body for every public writer: scratch file -> rename, and NEVER
    leave the scratch file behind.

    LANE 8 CYCLE 24 (W4): the pre-fix writers re-raised an exhausted retry and
    orphaned the scratch file. That was survivable while the name was fixed
    (the next write reused it); with a per-writer name it would be unbounded
    litter, so the two fixes ship together.
    """
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = _scratch_path(path)
    try:
        tmp.write_bytes(data)
        # fsync flushes the FILE's cached data (FlushFileBuffers on Windows,
        # the inode on POSIX), not just this handle's, so a second handle
        # opened after write_bytes closed its own is sufficient.
        with open(tmp, "rb+") as fh:
            os.fsync(fh.fileno())
        _replace_with_retry(tmp, path)
    except BaseException:
        try:
            tmp.unlink()
        except OSError:
            pass
        raise


def atomic_write_json(path: Path, payload: Any, *, indent: int = 2) -> None:
    r"""Atomic JSON write via tmp + rename. Safe for files polled by other
    processes - readers see either the old content or the new, never a
    partial write. Creates parent directories on demand.

    Encodes to bytes here rather than handing the str to Path.write_text: on
    Windows write_text rewrites LF as CRLF, so an indented payload put more
    bytes on disk than the caller serialized
    (reference_windows_write_text_crlf_byte_count).

    A str holding a lone surrogate - what json.loads yields for an escaped
    "\ud800" - has no UTF-8 encoding, so the raw-UTF-8 dump cannot be encoded.
    That payload alone is re-serialized with ensure_ascii=True: valid JSON,
    pure ASCII, and it reads back to the same str. Every payload that encodes
    writes exactly the bytes it always did (lane 8 s144 cycle 223, B).
    """
    try:
        data = json.dumps(payload, indent=indent, ensure_ascii=False).encode("utf-8")
    except UnicodeEncodeError:
        data = json.dumps(payload, indent=indent, ensure_ascii=True).encode("ascii")
    _write_then_replace(Path(path), data)


def atomic_write_bytes(path: Path, data: bytes) -> None:
    """Atomic byte write via tmp + rename, with the same PermissionError retry.

    Use this whenever the BYTE COUNT matters - a size cap, a digest, or a
    reader that compares lengths. Callers hold the encoding decision; UTF-8 is
    the repo default.
    """
    _write_then_replace(Path(path), data)


def atomic_write_text(path: Path, content: str) -> None:
    """Atomic text write via tmp + rename. AUDIT 2026-04-28 (proposal 4.3):
    use this for restart_trigger.txt writers so the supervisor never sees
    a half-written trigger. PowerShell callers should mirror the pattern:
    `Set-Content $tmp; Move-Item -Force $tmp restart_trigger.txt`.

    Writes UTF-8 bytes verbatim - see atomic_write_json on why this is not
    Path.write_text."""
    _write_then_replace(Path(path), content.encode("utf-8"))


def read_json_dict(path: Path, default: Optional[dict] = None) -> dict:
    """Read JSON expected to be a dict. Returns a fresh DEEP copy of `default`
    (or {}) when the file is missing, unreadable, or stores something
    other than a dict.

    LANE 8 CYCLE 24 (W2): the copy is deep because a shallow dict(default)
    shares any nested mutable with the caller's own default object AND with
    every later call, so appending to a returned `{"log": []}` poisons every
    subsequent read. SEVERITY, stated honestly: this was demonstrated with a
    probe, NOT observed in production - every current caller passes `{}` or a
    freshly-built dict, so the exposure is latent. It is fixed because this
    module is the contract every new polled-JSON site is pointed at.

    One consequence worth knowing: deepcopy raises TypeError on a default
    holding an uncopyable value (a lock, a socket), where the old shallow copy
    silently succeeded. That is deliberate - this is a JSON module, such a
    default is a programming error, and surfacing it beats copying a live
    handle into what callers treat as inert data.
    """
    fallback = copy.deepcopy(dict(default)) if default else {}
    try:
        # S144-T-2742 (lane 8 s144 cycle 682): utf-8-sig drops ONE leading
        # byte-order mark, which Windows PowerShell 5.1 and older Notepad
        # write and json.loads(bytes) itself accepts; plain utf-8 kept
        # U+FEFF and a good file read as the default. Every other byte
        # decodes exactly as utf-8. The oss/win32_atomic_io twin matches.
        raw = Path(path).read_bytes().decode("utf-8-sig")
    except OSError:
        # FileNotFoundError is an OSError; so is a directory or a locked file.
        return fallback
    except UnicodeDecodeError as exc:
        # LANE 8 CYCLE 24 (W1): this used to escape. read_text raises
        # UnicodeDecodeError (a ValueError, NOT an OSError) on a non-UTF-8
        # file, so a corrupt polled file crashed the caller instead of
        # yielding the default this docstring promises. Three downstream sites
        # had already widened their own handlers to absorb it rather than
        # fixing it here - the raise-surface comment in core/cost_tracker.py
        # CostTracker.note_match_boundary and the LEFT BROAD comments on the
        # two gates in coaches/_base_coach.py (BaseCoach._vision_loop's
        # gate_disabled("vision"), BaseCoach._maybe_coach's allow_call())
        # all named it in prose.
        _log.warning("polled_json: %s decode failed (not utf-8): %s", path, exc)
        return fallback
    try:
        data = json.loads(raw)
    except (ValueError, RecursionError) as exc:
        # Lane 8 s144 cycle 223 (A): JSONDecodeError is only one of the ways
        # the stdlib decoder rejects a file. Nesting past the interpreter
        # stack raises RecursionError, and an integer literal longer than
        # sys.get_int_max_str_digits() raises a plain ValueError (the parent
        # of JSONDecodeError, not it). Both used to escape to the caller.
        _log.warning("polled_json: %s decode failed: %s", path, exc)
        return fallback
    if not isinstance(data, dict):
        _log.warning("polled_json: %s is not a dict (got %s)", path, type(data).__name__)
        return fallback
    return data


def remove_if_holds(path: Path, expected: bytes, *, keep_suffix: bool = True) -> bool:
    """Remove ``path`` only if it still holds ``expected`` (S144-Q-139).

    True when it is gone (removed here, or already gone); False when it holds
    anything else or cannot be moved (left in place, or put back). The one
    copy of the compare-and-remove break that RM-691 (ops/loop/inbox_tick.py),
    S144-Q-131 (ops/loop/drain_waves_2_3.py), S144-Q-132
    (agents/_supervisor_common.py) and S144-Q-138 (ops/loop/loop_controller.py,
    through inbox_tick) use to break a stale lock or drop their own claim.

    The file is first renamed to a unique side name, so the bytes compared are
    the bytes removed; a mismatch is put back with a no-overwrite hard link.
    Side name: ``<stem>.break-<pid>-<hex><suffix>`` (``keep_suffix``, so a
    ``.lock`` side file stays under the test guard's ``*.lock`` IGNORE), else
    ``<name>.break-<pid>-<hex>`` (the supervisor's, which its ``lockfile.*.tmp``
    orphan reaper never matches). On Windows a file its creator still holds
    open cannot be renamed, so the move fails and nothing is taken.

    Residual (accepted; needs three breakers inside one rename window after a
    crash left a stale lock): while B holds A's fresh lock aside, C can create
    the lock; B's put-back then loses to C and A's lock is gone, so A and C
    both run. Two breakers can no longer do it.
    """
    tag = f"break-{os.getpid()}-{os.urandom(4).hex()}"
    if keep_suffix:
        side = path.with_name(f"{path.stem}.{tag}{path.suffix}")
    else:
        side = path.with_name(f"{path.name}.{tag}")
    try:
        os.rename(path, side)
    except FileNotFoundError:
        return True
    except OSError:
        return False
    try:
        held = side.read_bytes()
    except OSError:
        held = None
    if held == expected:
        with contextlib.suppress(OSError):
            side.unlink()
        return True
    try:
        os.link(side, path)
    except FileExistsError:
        pass  # a lock created since the rename is newer still; it stays
    except OSError:
        # No hard links here: a plain rename back (the side file is never
        # deleted on this path, so the moved lock is not lost).
        with contextlib.suppress(OSError):
            side.rename(path)
        return False
    with contextlib.suppress(OSError):
        side.unlink()
    return False
