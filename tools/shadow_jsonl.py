#!/usr/bin/env python3
# arch: shared fail-soft JSONL reader for the shadow reports | section=tools | frozen=no
"""The one line reader the shadow report tools share (S144-P-1308).

Seven report tools import ``load_jsonl`` from here. Six of them used to carry
a copy that read the whole file as text, so one bad byte or one too-deep line
ended the report. Standard library only, so a report still runs as
``python tools/<report>.py`` with no repo root on sys.path.
"""
from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path

_BOM = b"\xef\xbb\xbf"


def iter_jsonl(path: Path) -> Iterator[dict]:
    """Yield each dict row of a jsonl file, streaming (fail-soft).

    Read as bytes, one line at a time; each line is decoded on its own, so a
    non-UTF-8 line, a malformed or torn line, a line too deeply nested for the
    JSON parser (RecursionError, not a ValueError) and a non-dict row are each
    skipped alone. A missing / unreadable file, or a read error part-way, ends
    the stream - never raised. A UTF-8 BOM on the first line is dropped.

    Yields:
        One dict per readable row, in file order.

    """
    try:
        fh = Path(path).open("rb")  # noqa: SIM115 - closed in the finally below
    except (OSError, ValueError):  # ValueError: an embedded NUL in the path
        return
    try:
        first = True
        while True:
            try:
                raw = fh.readline()
            except OSError:
                return
            if not raw:
                return
            if first:
                first = False
                raw = raw.removeprefix(_BOM)
            try:
                line = raw.decode("utf-8").strip()
            except UnicodeDecodeError:
                continue
            if not line:
                continue
            try:
                rec = json.loads(line)
            except (ValueError, RecursionError):
                continue
            if isinstance(rec, dict):
                yield rec
    finally:
        fh.close()


def load_jsonl(path: Path) -> list[dict]:
    """Read a jsonl file into a list of dict rows (fail-soft to []).

    The same line rules as ``iter_jsonl``.
    """
    return list(iter_jsonl(path))
