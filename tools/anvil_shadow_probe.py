#!/usr/bin/env python
# arch: G5-01 anvil-shadow probe - one verdict line, never a traceback | section=tools | frozen=no
"""anvil_shadow_probe.py - the GATE 5 DRAIN CARD's G5-01 anvil probe (RM-873).

The card in docs/LIVE_GAME_GATED_SYNC.md gave this probe as a ``python -c``
one-liner that ``open()``-ed ``data/anvil_shadow.jsonl`` unguarded. Since
RM-867 archive-split the 30 leaked fixture rows, an absent file is the NORMAL
pre-game state (core.anvil_shadow recreates it on the first real anvil row),
so the one-liner printed FileNotFoundError where a verdict belongs.

This prints ONE line:
  - file absent       -> ``FAIL: data/anvil_shadow.jsonl absent (no real anvil row yet)``, exit 1
  - unreadable path   -> ``FAIL: <path> unreadable (<exception type>)``, exit 1
  - no row            -> ``FAIL: <path> has no rows`` (only blank lines), or
                         ``FAIL: <path> has no readable rows (<k> bad lines; first at line <n>)``, exit 1
  - rows present      -> the card's summary of the LAST readable row, exit 0:
                         ``<n rows> <ts> <champion> <round> <offered> <native take>``
                         plus `` (skipped <k> bad line(s); first at line <n>)``
                         when any line was not a row

Rows are read the way core.anvil_shadow writes them (s144 true-audit cycle
518): split on LF only (CRLF accepted), each line decoded as UTF-8 and parsed
as one JSON object on its own. A line that is not (a torn tail of an append in
flight, a crash fragment the writer closed with a newline before its next row,
a non-UTF-8 byte, a line nested past the parser's depth) is a BAD line: it is
skipped and counted, never a traceback, and never a FAIL while a readable row
follows or precedes it. The writer's own reader, core.anvil_shadow._read_rows,
skips such lines the same way.

The line is 7-bit printable ASCII whatever the row holds: a control character
(the writer keeps an OCR two-line wrap in a name) or a non-ASCII character is
written as a backslash escape, so the verdict stays ONE line and a redirected
cp1252 stdout cannot raise UnicodeEncodeError. ASCII-printable text prints
unchanged, so the card's summary format is unchanged for it.

READ-ONLY: it never writes, and it is not the verdict. The card's predicate
still decides PASS (a row whose ``ts`` is after this game's start, mode arena,
the live champion, ``offered`` naming the cards on screen); file existence or
byte growth alone is not evidence.

USAGE (main checkout root)
    python tools/anvil_shadow_probe.py
    python tools/anvil_shadow_probe.py --path <other jsonl>
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

_REPO = Path(__file__).resolve().parent.parent
# Same file core.anvil_shadow.SHADOW_PATH appends to (pinned by
# tests/test_anvil_shadow_probe_rm873.py); not imported, so the probe runs
# without the repo root on sys.path.
SHADOW_PATH: Path = _REPO / "data" / "anvil_shadow.jsonl"
_DEFAULT_LABEL = "data/anvil_shadow.jsonl"


def _ascii_line(text: str) -> str:
    """text as one line of printable ASCII: every other character becomes a
    backslash escape (\\n, \\xNN, \\uNNNN, \\UNNNNNNNN). Printable ASCII is
    returned unchanged."""
    out = []
    for ch in text:
        if " " <= ch <= "~":
            out.append(ch)
        elif ch == "\n":
            out.append("\\n")
        elif ch == "\r":
            out.append("\\r")
        elif ch == "\t":
            out.append("\\t")
        else:
            code = ord(ch)
            if code < 0x100:
                out.append(f"\\x{code:02x}")
            elif code < 0x10000:
                out.append(f"\\u{code:04x}")
            else:
                out.append(f"\\U{code:08x}")
    return "".join(out)


def _parse_row(raw: bytes) -> dict | None:
    """One jsonl line as a dict, or None when it is not a UTF-8 JSON object."""
    try:
        row = json.loads(raw.decode("utf-8"))
    except (ValueError, RecursionError):  # JSONDecodeError, UnicodeDecodeError
        return None
    return row if isinstance(row, dict) else None


def _field(value: object) -> str:
    """str(value); a value nested so deep that its repr recurses past the
    limit reads as a marker instead of raising (the parser accepts a nesting
    depth that a deeper call stack may not be able to repr)."""
    try:
        return str(value)
    except RecursionError:
        return "<nested too deep>"


def _bad_note(count: int, first: int) -> str:
    noun = "line" if count == 1 else "lines"
    return f"{count} bad {noun}; first at line {first}"


def _verdict(path: Path, name: str) -> tuple[int, str]:
    try:
        data = path.read_bytes()
    except FileNotFoundError:
        return 1, f"FAIL: {name} absent (no real anvil row yet)"
    except OSError as exc:  # a directory, a denied or locked file, a non-dir parent
        return 1, f"FAIL: {name} unreadable ({type(exc).__name__})"
    rows: list[dict] = []
    bad = 0
    first_bad = 0
    for lineno, raw in enumerate(data.split(b"\n"), start=1):
        if not raw.strip():
            continue
        row = _parse_row(raw)
        if row is None:
            bad += 1
            first_bad = first_bad or lineno
            continue
        rows.append(row)
    if not rows:
        if bad:
            return 1, f"FAIL: {name} has no readable rows ({_bad_note(bad, first_bad)})"
        return 1, f"FAIL: {name} has no rows"
    last = rows[-1]
    native = last.get("native")
    take = native.get("take") if isinstance(native, dict) else None
    fields = (len(rows), last.get("ts"), last.get("champion"), last.get("round"),
              last.get("offered"), take)
    line = " ".join(_field(f) for f in fields)
    if bad:
        line += f" (skipped {_bad_note(bad, first_bad)})"
    return 0, line


def probe(path: Path, label: str | None = None) -> tuple[int, str]:
    """Return (exit code, the one line to print) for the shadow file at path.

    Never raises on file content or on an unreadable path; the line is always
    one line of printable ASCII."""
    name = label if label is not None else str(path)
    code, line = _verdict(path, name)
    return code, _ascii_line(line)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="G5-01 anvil-shadow probe (read-only).")
    ap.add_argument("--path", type=Path, default=None,
                    help="shadow jsonl to read (default: data/anvil_shadow.jsonl)")
    args = ap.parse_args(argv)
    if args.path is None:
        code, line = probe(SHADOW_PATH, label=_DEFAULT_LABEL)
    else:
        code, line = probe(args.path)
    print(line)
    return code


if __name__ == "__main__":
    sys.exit(main())
