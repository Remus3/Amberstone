"""S144-P-1290: the inbox responder runner reads its hand-edited files BOM-tolerant.

tools/inbox_responder_runner.py (the DISARMED runner) reads four files a person
writes by hand, or with PowerShell 5.1 `Set-Content -Encoding UTF8`, which
prepends a BOM:

- load_agreement: ops/runtime/inbox_responder_agreement.json. A BOM read as
  "malformed:json", where ops/loop/inbox_tick.py (S144-P-1285) judges the same
  record on its fields, so the two readers of one record disagreed.
- _recorded_agreement_id: the same record, read beside a ledger before a
  rotation. A BOM read as "exists but unreadable" (vouched False).
- load_participants: the per-host ops/moon_sync_repos.json. A BOM read as zero
  participants, where the inbox tick, the poller and the sibling-name sweep
  read it (S144-P-1285..1287).
- _load_max_slots: ops/loop/config.json. A BOM read as the default 2.

A file nested past the recursion limit raised RecursionError out of all four;
it now reads as each reader's own "unreadable" answer. Every field check
still binds (the controls below).
"""
from __future__ import annotations

import json
import sys
from datetime import datetime
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import tools.inbox_responder_runner as runner  # noqa: E402

_BOM = b"\xef\xbb\xbf"
_DEEP = b"[" * 200000 + b"]" * 200000
_NOW = datetime(2026, 12, 17, 12, 0, 0)


def _put(path: Path, blob: bytes) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(blob)
    return path


def _agreement_blob() -> bytes:
    # An empty object: parsed, then refused on its first field check.
    return json.dumps({}).encode("ascii")


# --- load_agreement --------------------------------------------------------


def test_load_agreement_bom_record_is_judged_on_its_fields(tmp_path):
    _put(runner.agreement_path(tmp_path), _BOM + _agreement_blob())
    record, detail = runner.load_agreement(tmp_path, {}, now=_NOW)
    assert record is None
    assert detail == "malformed:counterparties"


def test_load_agreement_plain_record_control(tmp_path):
    _put(runner.agreement_path(tmp_path), _agreement_blob())
    assert runner.load_agreement(tmp_path, {}, now=_NOW) == (None, "malformed:counterparties")


def test_load_agreement_bom_plus_junk_stays_malformed_json(tmp_path):
    _put(runner.agreement_path(tmp_path), _BOM + b"{not json")
    assert runner.load_agreement(tmp_path, {}, now=_NOW) == (None, "malformed:json")


def test_load_agreement_too_deep_reads_as_malformed_json(tmp_path):
    _put(runner.agreement_path(tmp_path), _DEEP)
    assert runner.load_agreement(tmp_path, {}, now=_NOW) == (None, "malformed:json")


# --- _recorded_agreement_id ------------------------------------------------


def _ledger_beside(tmp_path: Path) -> Path:
    return runner._runtime(tmp_path) / "some_ledger.jsonl"


def test_recorded_agreement_id_reads_a_bom_record(tmp_path):
    record = {"counterparties": ["AB"], "agreement": "x"}
    _put(runner.agreement_path(tmp_path), _BOM + json.dumps(record).encode("ascii"))
    assert runner._recorded_agreement_id(_ledger_beside(tmp_path)) == (
        True, runner.agreement_id_of(record))


def test_recorded_agreement_id_too_deep_is_not_vouched(tmp_path):
    _put(runner.agreement_path(tmp_path), _DEEP)
    assert runner._recorded_agreement_id(_ledger_beside(tmp_path)) == (False, None)


# --- load_participants -----------------------------------------------------


def _config(base: Path) -> bytes:
    return json.dumps({"participants": {"AB": str(base)}}).encode("utf-8")


def _sibling(tmp_path: Path) -> Path:
    base = tmp_path / "sib"
    (base / "moon_sync_inbox").mkdir(parents=True)
    return base


def test_load_participants_reads_a_bom_config(tmp_path):
    base = _sibling(tmp_path)
    repo = tmp_path / "repo"
    _put(repo / "ops" / "moon_sync_repos.json", _BOM + _config(base))
    keep, detail = runner.load_participants(repo)
    assert keep == {"AB": base / "moon_sync_inbox"}
    assert detail == ""


def test_load_participants_plain_config_control(tmp_path):
    base = _sibling(tmp_path)
    repo = tmp_path / "repo"
    _put(repo / "ops" / "moon_sync_repos.json", _config(base))
    assert runner.load_participants(repo) == ({"AB": base / "moon_sync_inbox"}, "")


def test_load_participants_too_deep_reads_as_empty(tmp_path):
    repo = tmp_path / "repo"
    _put(repo / "ops" / "moon_sync_repos.json", _DEEP)
    assert runner.load_participants(repo) == ({}, "")


# --- _load_max_slots -------------------------------------------------------


@pytest.mark.parametrize("prefix", [b"", _BOM], ids=["plain", "bom"])
def test_load_max_slots_reads_the_configured_value(tmp_path, prefix):
    _put(tmp_path / "ops" / "loop" / "config.json",
         prefix + json.dumps({"max_concurrent_lanes": 5}).encode("ascii"))
    assert runner._load_max_slots(tmp_path) == 5


def test_load_max_slots_too_deep_reads_as_default(tmp_path):
    _put(tmp_path / "ops" / "loop" / "config.json", _DEEP)
    assert runner._load_max_slots(tmp_path) == 2


def test_load_max_slots_bom_plus_junk_reads_as_default(tmp_path):
    _put(tmp_path / "ops" / "loop" / "config.json", _BOM + b"{not json")
    assert runner._load_max_slots(tmp_path) == 2
