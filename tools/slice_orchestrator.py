#!/usr/bin/env python3
r"""Crash-resilient slice manifest for parallel orchestrator runs.

The orchestrator-merge pattern (headless-upgrade) dispatches up to 100 worktree
slices per run. A single API socket drop, thinking-block 400, or cascade-cancel
can wipe an unattended run's progress because nothing durably records which
slices already verified + committed. This module persists that state to a JSON
manifest so a relaunch resumes from the last committed slice instead of redoing
everything.

Status lifecycle per slice:
    pending -> in_progress -> verified -> committed
                           \-> failed (retry candidate)

The orchestrator marks a slice `verified` only after the read-only `verifier`
subagent confirms ground truth (see .claude/agents/verifier.md), then `committed`
after the merge + push land. On restart, `resume` lists every non-committed
slice so work already shipped is skipped and only the incomplete slices re-run.

CLI (every command takes --manifest to override the default path; tests inject a
tmp path):
    init    --run-id ID [--head SHA] [--force]
    add     --id S --title T [--files a,b,c]
    set     --id S --status STATUS [--commit SHA] [--note TEXT]
    status  [--id S]
    next                 # first work-needing slice id, or empty
    resume               # all non-committed slice ids, newest dispatch order
    summary              # counts per status as JSON

Exit 0 on success; exit 2 on user error (dup id, unknown slice, bad status,
bad slice id, manifest exists without --force) and on a manifest that cannot be
used: present but unreadable / not JSON / wrong shape, its lock held past
LOCK_TIMEOUT_S, or a failed write. Those print one stderr line and nothing on
stdout, so `resume` / `next` never read a broken checkpoint as "nothing left to
redo" (S144-T-2313). Only an ABSENT manifest reads as empty.

`add`, `set` and `init` read-modify-write the manifest under an OS lock on the
sibling `<manifest>.lock` (msvcrt on Windows, flock elsewhere; the OS drops it
when the holder dies, so there is no stale lock to break), so two concurrent
checkpoints never lose one update (S144-T-2315). The read commands take no lock:
every write is an atomic replace, so a reader sees the old or the new file.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Generator

if os.name == "nt":
    import msvcrt

    def _lock_fd(fd: int) -> None:
        msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)

    def _unlock_fd(fd: int) -> None:
        msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)

else:
    import fcntl

    def _lock_fd(fd: int) -> None:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)

    def _unlock_fd(fd: int) -> None:
        fcntl.flock(fd, fcntl.LOCK_UN)

DEFAULT_MANIFEST = Path("ops/runtime/slice_manifest.json")
# Repo root, so a `python tools/slice_orchestrator.py` run (tools/headless_run.ps1)
# can import core/.
_ROOT = str(Path(__file__).resolve().parent.parent)

STATUSES = ("pending", "in_progress", "verified", "failed", "committed")
# Order in which `next` prefers work-needing slices: not-started, then a failed
# retry, then an interrupted-in-flight slice.
_NEXT_PRIORITY = ("pending", "failed", "in_progress")
# A restart must re-surface everything that is not durably shipped: `resume`
# lists every slice whose status is not this one, an unknown or missing status
# included (S144-T-2314).
_SHIPPED = "committed"

# How long add / set / init wait for another writer's lock before exit 2.
LOCK_TIMEOUT_S = 10.0
_LOCK_POLL_S = 0.05


class ManifestError(Exception):
    """The manifest file exists but cannot be used (unreadable / bad shape)."""


class ManifestBusyError(Exception):
    """The manifest lock could not be taken."""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _id_problem(slice_id: object) -> str | None:
    # Why a slice id cannot round-trip through `resume`, or None if it can.
    # `resume` prints one id per line and tools/headless_run.ps1 joins them with
    # spaces, so an id must be non-empty printable ASCII with no whitespace.
    if not isinstance(slice_id, str):
        return "not a string"
    if not slice_id:
        return "empty"
    if not (slice_id.isascii() and slice_id.isprintable()):
        return "not printable ASCII"
    if any(ch.isspace() for ch in slice_id):
        return "contains whitespace"
    return None


def _shape_problem(data: object) -> str | None:
    if not isinstance(data, dict):
        return f"top level is {type(data).__name__}, not an object"
    slices = data.get("slices")
    if not isinstance(slices, list):
        return "'slices' is missing or not a list"
    for n, entry in enumerate(slices):
        if not isinstance(entry, dict):
            return f"slice {n} is {type(entry).__name__}, not an object"
        problem = _id_problem(entry.get("id"))
        if problem is not None:
            return f"slice {n} id is {problem}"
    return None


def _read_manifest_bytes(path: Path) -> bytes | None:
    # None ONLY when the file is absent; any other read failure is unusable.
    try:
        return path.read_bytes()
    except FileNotFoundError:
        return None
    except OSError as exc:
        msg = f"cannot read ({type(exc).__name__})"
        raise ManifestError(msg) from exc


def _parse_manifest(raw: bytes) -> dict:
    try:
        data = json.loads(raw.decode("utf-8-sig"))
    except (UnicodeDecodeError, ValueError, RecursionError) as exc:
        msg = f"not UTF-8 JSON ({type(exc).__name__})"
        raise ManifestError(msg) from exc
    problem = _shape_problem(data)
    if problem is not None:
        raise ManifestError(problem)
    return data


def load_manifest(path: Path) -> dict:
    """Return the manifest dict: {} ONLY when absent, ManifestError when unusable."""
    # A present file that cannot be read, is not UTF-8 JSON, or is not an object
    # whose 'slices' is a list of objects with usable ids raises ManifestError:
    # an empty answer there would tell `resume` there is nothing to redo.
    raw = _read_manifest_bytes(path)
    if raw is None:
        return {}
    return _parse_manifest(raw)


def save_manifest(path: Path, data: dict) -> None:
    """RM-258: through core.polled_json (per-writer scratch, fsync, bounded
    WinError 5 retry; it creates the parent). Bytes, not write_text, so the
    manifest is LF on Windows too (RM-481)."""
    if _ROOT not in sys.path:
        sys.path.insert(0, _ROOT)
    from core.polled_json import atomic_write_bytes

    body = json.dumps(data, indent=2, ensure_ascii=True) + "\n"
    atomic_write_bytes(path, body.encode("ascii"))


def _lock_path(path: Path) -> Path:
    return path.with_name(path.name + ".lock")


def _try_lock_once(lock_path: Path) -> bool:
    # Take and release the lock without waiting; False if someone holds it.
    fd = os.open(lock_path, os.O_RDWR | os.O_CREAT, 0o644)
    try:
        try:
            _lock_fd(fd)
        except OSError:
            return False
        os.lseek(fd, 0, os.SEEK_SET)
        _unlock_fd(fd)
        return True
    finally:
        os.close(fd)


@contextlib.contextmanager
def _manifest_lock(path: Path) -> Generator[None, None, None]:
    # Hold the OS lock on `<manifest>.lock`, creating it and its directory;
    # polls, then ManifestBusyError after LOCK_TIMEOUT_S. The lock file is
    # left in place on purpose: deleting it would let a waiter lock an
    # unlinked file while a newcomer locks a fresh one.
    lock = _lock_path(path)
    try:
        lock.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(lock, os.O_RDWR | os.O_CREAT, 0o644)
    except OSError as exc:
        msg = f"lock unavailable: {lock} ({type(exc).__name__})"
        raise ManifestBusyError(msg) from exc
    try:
        deadline = time.monotonic() + LOCK_TIMEOUT_S
        while True:
            try:
                os.lseek(fd, 0, os.SEEK_SET)
                _lock_fd(fd)
                break
            except OSError as exc:
                if time.monotonic() >= deadline:
                    msg = f"busy: {lock} held past {LOCK_TIMEOUT_S:g}s"
                    raise ManifestBusyError(msg) from exc
                time.sleep(_LOCK_POLL_S)
        try:
            yield
        finally:
            os.lseek(fd, 0, os.SEEK_SET)
            _unlock_fd(fd)
    finally:
        os.close(fd)


def _find(data: dict, slice_id: str) -> dict | None:
    for s in data.get("slices", []):
        if s.get("id") == slice_id:
            return s
    return None


def cmd_init(args: argparse.Namespace) -> int:
    path = Path(args.manifest)
    with _manifest_lock(path):
        if path.exists() and not args.force:
            sys.stderr.write(f"manifest already exists: {path} (use --force to overwrite)\n")
            return 2
        data = {
            "run_id": args.run_id,
            "created_at": _now(),
            "head_sha": args.head or "",
            "slices": [],
        }
        save_manifest(path, data)
    print(json.dumps({"run_id": args.run_id, "manifest": str(path)}))
    return 0


def cmd_add(args: argparse.Namespace) -> int:
    path = Path(args.manifest)
    problem = _id_problem(args.id)
    if problem is not None:
        sys.stderr.write(
            f"bad slice id {args.id!r}: {problem}; use non-empty printable ASCII "
            "with no whitespace\n",
        )
        return 2
    if not path.exists():
        sys.stderr.write(f"no manifest at {path} - run init first\n")
        return 2
    with _manifest_lock(path):
        data = load_manifest(path)
        if not data:
            sys.stderr.write(f"no manifest at {path} - run init first\n")
            return 2
        if _find(data, args.id) is not None:
            sys.stderr.write(f"slice id already exists: {args.id}\n")
            return 2
        files = [f.strip() for f in (args.files or "").split(",") if f.strip()]
        data["slices"].append(
            {
                "id": args.id,
                "title": args.title,
                "files": files,
                "status": "pending",
                "commit": None,
                "note": "",
                "updated_at": _now(),
            }
        )
        save_manifest(path, data)
    print(json.dumps({"added": args.id, "status": "pending"}))
    return 0


def cmd_set(args: argparse.Namespace) -> int:
    path = Path(args.manifest)
    if args.status is not None and args.status not in STATUSES:
        sys.stderr.write(
            f"bad status {args.status!r}; allowed: {', '.join(STATUSES)}\n"
        )
        return 2
    if not path.exists():
        sys.stderr.write(f"no manifest at {path} - run init first\n")
        return 2
    with _manifest_lock(path):
        data = load_manifest(path)
        sl = _find(data, args.id)
        if sl is None:
            sys.stderr.write(f"unknown slice id: {args.id}\n")
            return 2
        if args.status is not None:
            sl["status"] = args.status
        if args.commit is not None:
            sl["commit"] = args.commit
        if args.note is not None:
            sl["note"] = args.note
        sl["updated_at"] = _now()
        save_manifest(path, data)
    print(json.dumps({"id": args.id, "status": sl["status"], "commit": sl["commit"]}))
    return 0


def cmd_status(args: argparse.Namespace) -> int:
    path = Path(args.manifest)
    data = load_manifest(path)
    if args.id:
        sl = _find(data, args.id)
        if sl is None:
            sys.stderr.write(f"unknown slice id: {args.id}\n")
            return 2
        print(json.dumps(sl, indent=2))
    else:
        print(json.dumps(data, indent=2))
    return 0


def cmd_next(args: argparse.Namespace) -> int:
    data = load_manifest(Path(args.manifest))
    slices = data.get("slices", [])
    for status in _NEXT_PRIORITY:
        for s in slices:
            if s.get("status") == status:
                print(s["id"])
                return 0
    print()  # nothing left to work
    return 0


def cmd_resume(args: argparse.Namespace) -> int:
    data = load_manifest(Path(args.manifest))
    ids = [s["id"] for s in data.get("slices", []) if s.get("status") != _SHIPPED]
    print("\n".join(ids))
    return 0


def cmd_summary(args: argparse.Namespace) -> int:
    data = load_manifest(Path(args.manifest))
    counts = dict.fromkeys(STATUSES, 0)
    counts["unknown"] = 0  # a status outside STATUSES; `resume` lists these
    for s in data.get("slices", []):
        st = s.get("status")
        if st in STATUSES:
            counts[st] += 1
        else:
            counts["unknown"] += 1
    counts["total"] = len(data.get("slices", []))
    print(json.dumps(counts))
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Slice manifest for resumable orchestrator runs.")
    p.add_argument("--manifest", default=str(DEFAULT_MANIFEST))
    sub = p.add_subparsers(dest="cmd", required=True)

    pi = sub.add_parser("init")
    pi.add_argument("--run-id", required=True)
    pi.add_argument("--head", default="")
    pi.add_argument("--force", action="store_true")
    pi.set_defaults(func=cmd_init)

    pa = sub.add_parser("add")
    pa.add_argument("--id", required=True)
    pa.add_argument("--title", required=True)
    pa.add_argument("--files", default="")
    pa.set_defaults(func=cmd_add)

    ps = sub.add_parser("set")
    ps.add_argument("--id", required=True)
    ps.add_argument("--status")
    ps.add_argument("--commit")
    ps.add_argument("--note")
    ps.set_defaults(func=cmd_set)

    pst = sub.add_parser("status")
    pst.add_argument("--id")
    pst.set_defaults(func=cmd_status)

    pn = sub.add_parser("next")
    pn.set_defaults(func=cmd_next)

    pr = sub.add_parser("resume")
    pr.set_defaults(func=cmd_resume)

    psu = sub.add_parser("summary")
    psu.set_defaults(func=cmd_summary)
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return args.func(args)
    except ManifestError as exc:
        sys.stderr.write(f"slice manifest unreadable: {args.manifest}: {exc}\n")
    except ManifestBusyError as exc:
        sys.stderr.write(f"slice manifest {exc}\n")
    except OSError as exc:
        sys.stderr.write(
            f"slice manifest write failed: {args.manifest} ({type(exc).__name__})\n",
        )
    return 2


if __name__ == "__main__":
    sys.exit(main())
