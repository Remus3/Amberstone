"""fleet_route.usage_failures reads the kit's usage ledger fail-soft (S144-P-1292).

usage_failures (the RC-5 `--usage-failures` count) read the jsonl as utf-8
and skipped a line json.loads refused with ValueError. Two gaps:

- a UTF-8 BOM in front of the first row made json.loads refuse that row
  ("Unexpected UTF-8 BOM"), so the count silently dropped it;
- one too-deeply nested line raised RecursionError, which ValueError does not
  catch, so the read-only count (and the CLI) died with a traceback instead of
  skipping the line the way it skips any other unreadable line.

The fix decodes utf-8-sig and treats a too-deep line as one more unreadable
line. Both are measured on CPython 3.14: json.loads("[" * 200000 + ...) raises
RecursionError, and json.loads of "{}" led by a U+FEFF BOM raises ValueError.
"""
from __future__ import annotations

import json

import pytest

from ops.loop import fleet_route

_DEEP = "[" * 200000 + "]" * 200000


def _row(note, rc=1):
    return {"note": note, "rc": rc, "error": None}


def _ledger_bytes(root, data: bytes):
    path = root / fleet_route.kit().USAGE_REL
    path.parent.mkdir(parents=True)
    path.write_bytes(data)
    return path


def _lines(rows):
    return "".join(json.dumps(r) + "\n" for r in rows).encode("ascii")


def test_the_deep_fixture_really_is_too_deep_for_json():
    # Positive control: without it a "skips the deep line" pass proves nothing.
    with pytest.raises(RecursionError):
        json.loads(_DEEP)


def test_a_bom_ledger_keeps_its_first_row(tmp_path):
    _ledger_bytes(tmp_path, b"\xef\xbb\xbf" + _lines([_row("first"), _row("ok", 0)]))
    got = fleet_route.usage_failures(root=tmp_path)
    assert got == {"rows": 2, "failed": 1, "designed_negative": 0,
                   "failed_notes": {"first": 1}}


def test_a_too_deep_line_is_skipped_like_any_unreadable_line(tmp_path):
    data = (_lines([_row("before")]) + _DEEP.encode("ascii") + b"\n"
            + _lines([_row("after"), _row("ok", 0)]))
    _ledger_bytes(tmp_path, data)
    got = fleet_route.usage_failures(root=tmp_path)
    assert got == {"rows": 3, "failed": 2, "designed_negative": 0,
                   "failed_notes": {"before": 1, "after": 1}}


def test_the_cli_count_survives_a_too_deep_line(tmp_path, capsys, monkeypatch):
    def no_spawn(*a, **k):
        raise AssertionError("the count must not start a run")

    monkeypatch.setattr(fleet_route, "spawn", no_spawn)
    _ledger_bytes(tmp_path, b"\xef\xbb\xbf" + _lines([_row("lane")])
                  + _DEEP.encode("ascii") + b"\n")
    rc = fleet_route.main(["--usage-failures", "--root", str(tmp_path)])
    assert rc == 0
    doc = json.loads(capsys.readouterr().out)
    assert doc["rows"] == 1
    assert doc["failed_notes"] == {"lane": 1}


def test_a_bom_only_ledger_and_garbage_still_read_as_empty(tmp_path):
    # Near-miss: the BOM decode must not turn a BOM-only or junk file into rows.
    _ledger_bytes(tmp_path, b"\xef\xbb\xbfnot json\n[]\n")
    assert fleet_route.usage_failures(root=tmp_path) == {
        "rows": 0, "failed": 0, "designed_negative": 0, "failed_notes": {}}
