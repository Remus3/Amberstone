"""Atomic JSON writers + dashboard write actions.

Tier 2 helper-shake (2026-05-01): extracted from web_dashboard.py.

CLAUDE.md hard rule: "Atomic writes only - tmp.write_text + tmp.replace.
Overlays poll mid-write." Every write this module makes - root
`coaching_data.json`, `data/force_scan.json`, and `data/screen_read.json`
for `dashboard._screen_read` - goes through `atomic_write_json()` so an
overlay reading mid-write either sees the previous full file or the new full
file - never a torn one. (This used to say "all writers under data/"; most
of those go through `core.polled_json` directly, not through this module.)

`atomic_write_json()` contract (s144 true-audit cycle 531):
  * the bytes are STRICT JSON: a NaN / Infinity / -Infinity float is written
    as null, never as a bare token no strict reader accepts (S144-T-2074);
  * `rel` must name a file INSIDE the app dir: an absolute, rooted or
    drive-qualified rel, any ".." part, or an empty rel is a ValueError and a
    non-path rel a TypeError, raised before anything touches disk
    (S144-T-2075);
  * unserialisable data (a set, a circular reference) still raises before
    anything touches disk.

`set_pregame()` additionally holds the shared `core.coaching_data_lock`
because root `coaching_data.json` is also written by the SR coach
(`coach_integration._write_fields`) - without the lock, a concurrent
R-M-W can clobber the pregame field (NOTE-003 fix). It takes a str only
(S144-T-2076): the length cap lives at the trust boundary, the /api/input
route in dashboard/routes_state.py.

Lane 8 cycle 28 correction: this used to also name "the supervisor's
aftergame collector" as a writer. That was false. `core/aftergame_summary.py`
has ZERO production importers - it is reachable only through its own
`if __name__ == "__main__"` block - it never takes the lock, and it targets
`data/coaching_data.json`, not the root file this module writes. The last
uncovered writer, `app/__init__.py` `_write_data()`, now takes the lock too
(RM-277, closed 2026-10-03 under a frozen-file grant).

`force_vision_scan()` writes a sentinel that BaseCoach._vision_loop
polls - same effect as the Ctrl+Tab hotkey.
"""
from __future__ import annotations

import json
import logging
import math
import os
import time
from pathlib import Path, PurePath

from dashboard._context import APP_DIR, read_json_checked

_log = logging.getLogger("rc.web_dashboard")


def _finite_or_none(value, active: set[int] | None = None):
    """`value` as a fresh tree with every non-finite float replaced by None,
    recursively through dicts, lists and tuples (the only containers JSON can
    hold). Mirrors dashboard/_diagnostics.py `_finite_or_none`, which is not
    imported because that module pulls in dashboard.builders.

    Only reached after a strict dump already failed, so a circular reference
    must surface as the same ValueError json.dumps raises for it, not as an
    unbounded recursion - `active` holds the ids of the containers on the
    current path.
    """
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if not isinstance(value, (dict, list, tuple)):
        return value
    active = set() if active is None else active
    key = id(value)
    if key in active:
        raise ValueError("Circular reference detected")
    active.add(key)
    try:
        if isinstance(value, dict):
            return {k: _finite_or_none(v, active) for k, v in value.items()}
        return [_finite_or_none(v, active) for v in value]
    finally:
        active.discard(key)


def _encode(data) -> bytes:
    """`json.dumps(data, indent=2)` as UTF-8, but strict (S144-T-2074).

    For finite data the bytes are exactly what the writer always produced
    (ensure_ascii stays at its default - see atomic_write_json). A non-finite
    float makes the strict dump raise ValueError; the data is then sanitized
    once (non-finite -> None, on a copy - the caller's object is never
    mutated) and dumped again, still strict. Any other ValueError - a
    circular reference, a non-finite float used as a dict KEY - raises again
    from the second attempt, before anything touches disk.
    """
    try:
        text = json.dumps(data, indent=2, allow_nan=False)
    except ValueError:
        text = json.dumps(_finite_or_none(data), indent=2, allow_nan=False)
    return text.encode("utf-8")


def _target(rel) -> Path:
    """APP_DIR / `rel`, refused unless it names a file inside APP_DIR.

    S144-T-2075. The check is LEXICAL, on purpose: every caller passes a
    constant, so the threat is a bad rel, not a hostile tree, and resolving
    would refuse a legitimate write through a junction or symlink placed under
    the app dir (dashboard/routes_static.py resolves because its input is an
    untrusted request path - a different threat). Refused: a non-str,
    non-PathLike or bytes-PathLike rel (TypeError); an absolute, rooted
    ("/x", "\\x") or drive-qualified ("C:x") rel, any ".." part, and a rel
    with no parts at all ("", ".") (ValueError).
    """
    # No explicit type check: PurePath itself raises TypeError for None, an
    # int, bytes (including a bytes PathLike) and a list - a mutation probe
    # measured an explicit isinstance check here as an equivalent survivor.
    raw = os.fspath(rel) if isinstance(rel, os.PathLike) else rel
    pure = PurePath(raw)
    if pure.anchor or pure.drive:
        raise ValueError(f"rel must be relative to the app dir: {raw!r}")
    parts = pure.parts
    if not parts or ".." in parts:
        raise ValueError(f"rel must name a file inside the app dir: {raw!r}")
    return APP_DIR.joinpath(*parts)


def atomic_write_json(rel: str, data: dict) -> None:
    # Lane 8 cycle 19: this was a bare `tmp.replace(p)`. On Windows os.replace
    # transiently raises PermissionError (WinError 5) while a reader holds the
    # destination open - and these files are POLLED BY DESIGN, so that
    # contention is routine, not exceptional. MEASURED on this machine: a plain
    # open(target, "r") by a reader was enough to raise it, leaving an orphan
    # .tmp behind. The operator-visible symptom is the dashboard Refresh button
    # returning 500 {"error":"command_failed"} and doing nothing.
    #
    # `core.polled_json` is the in-tree answer (bounded ~275 ms backoff, then
    # re-raise). Reused rather than re-rolled so the two backoff tables cannot
    # drift. SERIALIZATION stays here and is deliberately NOT delegated to
    # polled_json.atomic_write_json: that passes ensure_ascii=False, which
    # would change the bytes written for any non-ASCII coaching text.
    #
    # Lane 8 cycle 24: the tmp+rename itself now IS delegated, via
    # atomic_write_bytes. The hand-rolled version derived its scratch name from
    # the destination alone, so two writers of one file opened the same scratch
    # file - and coaching_data.json does have a second writer in
    # ``_write_data`` in app/__init__.py. Cycle 28 correction: that writer is
    # in the SAME
    # process, not "another process" as this comment used to claim (RC runs as
    # one `pythonw.exe main.py` with the dashboard in-process). The fix is
    # unaffected - two threads racing one scratch name tear the file exactly as
    # two processes would - but the process claim itself was wrong and was
    # being cited as evidence that the cross-process file lock carries load.
    # Bytes, not write_text, because write_text rewrites
    # LF as CRLF on Windows (reference_windows_write_text_crlf_byte_count).
    #
    # s144 true-audit cycle 531: the path and the bytes are both validated
    # BEFORE the import and the write - see _target and _encode.
    target = _target(rel)
    body = _encode(data)
    from core.polled_json import atomic_write_bytes
    atomic_write_bytes(target, body)


def set_pregame(text: str) -> None:
    """Write user-supplied text into root coaching_data.json.pregame field.
    Coach reads this on next poll cycle. Atomic write to avoid mid-read.
    Holds the shared coaching_data_lock so a coach R-M-W in another thread
    can't clobber this update (NOTE-003 fix). A non-str `text` is a
    TypeError raised before the lock is taken (S144-T-2076): the field is
    typed str by core.coaching_payload, and only the /api/input route used
    to check it."""
    if not isinstance(text, str):
        raise TypeError(f"pregame text must be a str, not {type(text).__name__}")
    from core.coaching_data_lock import coaching_data_lock
    with coaching_data_lock():
        # RM-278: never write back a file we failed to read - {} (or
        # {"pregame": ...}) over a good file destroys every coaching field,
        # and holding the lock only guarantees the clobber lands cleanly.
        data, ok = read_json_checked("coaching_data.json")
        if not ok:
            _log.warning("set_pregame: coaching_data.json unreadable - "
                         "skipping the write rather than clobbering it")
            return
        data["pregame"] = text
        atomic_write_json("coaching_data.json", data)


def force_vision_scan() -> None:
    """Trigger BaseCoach._vision_loop forced scan (matches Ctrl+Tab hotkey)."""
    atomic_write_json("data/force_scan.json", {"force": time.time()})
