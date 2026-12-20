# arch: append to a JSONL log, ending a half-written last line first | section=core | frozen=no
"""Append rows to a JSONL log, ending a half-written last line first."""

# A write the disk cuts short leaves half a row and no newline. Appended straight
# after it, the next row becomes part of the same broken line and both are lost
# (S144-P-1372..1378). append_lines() ends that line first, so the half stays
# alone on its own line, where every reader skips it. The lock, the parent
# directory and the error handling stay with the caller.
from __future__ import annotations

import contextlib
from pathlib import Path
from typing import TextIO


# `text` is whole lines, each ending in a newline. Written as bytes, so the log
# stays LF on Windows. A half surrogate, which UTF-8 cannot carry, becomes "?".
def append_lines(path: Path, text: str) -> None:
    """Append ``text`` to the log at ``path``. Raises OSError."""
    data = text.encode("utf-8", errors="replace")
    with path.open("a+b") as fh:
        if fh.seek(0, 2):
            fh.seek(-1, 2)
            if fh.read(1) != b"\n":
                data = b"\n" + data
        fh.write(data)


# For a tool that sends its whole output to a --log-file. Ending the half line is
# best effort: a pipe or a terminal has no last line, and is still a valid sink.
# The caller owns the stream. Each whole line is written out at once.
def open_log_sink(path: Path) -> TextIO:
    """Open the text log at ``path`` to append whole lines. Raises OSError."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with contextlib.suppress(OSError):
        append_lines(path, "")
    return path.open("a", encoding="utf-8", newline="\n", buffering=1)
