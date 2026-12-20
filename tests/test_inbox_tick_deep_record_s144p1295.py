"""The inbox tick reads a too-deep JSONL line or lock file as unreadable (S144-P-1295).

ops/loop/inbox_tick.py parsed three more machine-written files in a try that
caught ValueError (or ValueError / TypeError / AttributeError) but not
RecursionError:

- _jsonl: the tolerant JSONL reader behind _failed_triages (the kit usage
  ledger) and pending() (the rc-provenance rows of the work queue). Its
  docstring promises "non-JSON lines are skipped", but one line nested past
  the recursion limit raised out of it, so every triage-failure count and
  every pending() call failed for as long as that line stayed in the file.
- _take_lock: the stale-lock check parses the lock file's "ts". A too-deep
  lock file raised out of every tick, --send and close() until a person
  deleted it; a malformed lock instead falls back to the file's mtime.
- _legacy_doc: the RM-685 migration's per-line parse. One too-deep line
  ended the migration (and left the lock to the finally) instead of being
  kept byte-for-byte like any other non-legacy line.

The fix adds RecursionError, never RuntimeError, to the three caught sets.
Measured on CPython 3.14: json.loads("[" * 200000 + "]" * 200000) raises
RecursionError. A plain RuntimeError (a programming error) still surfaces.

Out of scope, filed: the kit's own fleet_inbox JSONL reader (ops/fleet_kit/,
MAIN's) has the same gap, so pending() still depends on it for queue rows.
"""
from __future__ import annotations

import importlib.util
import json
import os
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parent.parent


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


tick_mod = _load("rc_loop_inbox_tick_deep_test_s144p1295",
                 ROOT / "ops" / "loop" / "inbox_tick.py")

DEEP = "[" * 200000 + "]" * 200000


def test_premise_deep_line_raises_recursion_error():
    with pytest.raises(RecursionError):
        json.loads(DEEP)


# ---- _jsonl / _failed_triages ------------------------------------------------

def test_jsonl_skips_a_too_deep_line_and_keeps_the_rest(tmp_path):
    p = tmp_path / "rows.jsonl"
    p.write_bytes((json.dumps({"a": 1}) + "\n" + DEEP + "\n"
                   + json.dumps({"b": 2}) + "\n").encode("ascii"))
    assert tick_mod._jsonl(p) == [{"a": 1}, {"b": 2}]


def test_jsonl_keeps_a_deep_but_legal_line(tmp_path):
    # Positive control: nesting under the limit is still a row.
    doc = {"k": [[[[1]]]]}
    p = tmp_path / "rows.jsonl"
    p.write_bytes((json.dumps(doc) + "\n").encode("ascii"))
    assert tick_mod._jsonl(p) == [doc]


def test_failed_triages_counts_past_a_too_deep_usage_line(tmp_path):
    usage = tmp_path / tick_mod.fleet_headless.USAGE_REL
    usage.parent.mkdir(parents=True, exist_ok=True)
    bad = {"note": "n1.md", "kind": "triage", "rc": 1, "error": "boom"}
    ok = {"note": "n1.md", "kind": "triage", "rc": 0}
    usage.write_bytes("\n".join([json.dumps(bad), DEEP, json.dumps(bad),
                                 json.dumps(ok)]).encode("ascii") + b"\n")
    assert tick_mod._failed_triages(tmp_path, "n1.md") == 2


def test_jsonl_still_surfaces_a_plain_runtime_error(tmp_path, monkeypatch):
    p = tmp_path / "rows.jsonl"
    p.write_bytes(b'{"a": 1}\n')

    def boom(_s, *a, **k):
        raise RuntimeError("programming error")

    # Module-local fake: only this test module's copy of inbox_tick sees it.
    monkeypatch.setattr(tick_mod, "json", SimpleNamespace(loads=boom))
    with pytest.raises(RuntimeError, match="programming error"):
        tick_mod._jsonl(p)


# ---- _take_lock ----------------------------------------------------------------

def _plant_lock(root: Path, raw: bytes, mtime: float) -> Path:
    lock = root / tick_mod.LOCK_REL
    lock.parent.mkdir(parents=True, exist_ok=True)
    lock.write_bytes(raw)
    os.utime(lock, (mtime, mtime))
    return lock


def test_take_lock_breaks_a_stale_too_deep_lock(tmp_path):
    now = 1_800_000_000.0
    _plant_lock(tmp_path, DEEP.encode("ascii"), now - tick_mod.LOCK_STALE_S - 60)
    claim = tick_mod._take_lock(tmp_path, clock=lambda: now)
    assert claim
    assert json.loads((tmp_path / tick_mod.LOCK_REL).read_bytes())["ts"] == now


def test_take_lock_honours_a_fresh_too_deep_lock(tmp_path):
    # A too-deep lock falls back to its mtime like any malformed lock: a
    # fresh one is still held (no break, no raise).
    now = 1_800_000_000.0
    lock = _plant_lock(tmp_path, DEEP.encode("ascii"), now - 5)
    assert tick_mod._take_lock(tmp_path, clock=lambda: now) is None
    assert lock.read_bytes() == DEEP.encode("ascii")


# ---- _legacy_doc / migrate_legacy ---------------------------------------------

def test_legacy_doc_reads_a_too_deep_line_as_not_legacy():
    assert tick_mod._legacy_doc(DEEP) is None


def test_migrate_keeps_a_too_deep_line_and_converts_the_legacy_row(tmp_path):
    work = tmp_path / tick_mod.WORK_REL
    work.parent.mkdir(parents=True, exist_ok=True)
    legacy = {"ts": "2026-10-07T22:00:00", "note": "n1.md", "state": "open",
              "cls": "ORDER", "sender": "MAIN"}
    raw = (DEEP + "\n" + json.dumps(legacy) + "\n").encode("ascii")
    work.write_bytes(raw)
    res = tick_mod.migrate_legacy(tmp_path, inbox=tmp_path / "inbox")
    assert res["locked"] is False
    assert res["legacy"] == 1 and res["queued"] == 1
    lines = work.read_bytes().splitlines()
    assert lines[0] == DEEP.encode("ascii")
    assert json.loads(lines[1])["op"] == "queued"
    assert not (tmp_path / tick_mod.LOCK_REL).exists()
