"""S144-P-1285: the inbox tick reads its hand-edited config files BOM-tolerant.

ops/loop/inbox_tick.py reads three files a person writes by hand (or with
PowerShell 5.1 `Set-Content -Encoding UTF8`, which prepends a BOM):

- load_roster: the per-host ops/moon_sync_repos.json (copied from the tracked
  example). A BOM read as ({}, set()), so every counterparty was "unmapped" and
  the tick silently disarmed.
- load_agreement: ops/runtime/inbox_responder_agreement.json. A BOM read as
  "malformed:json", disarming an operator-armed tick.
- _raw_agreement: the same record, read for MAIN's inbox path at --send. A BOM
  read as None.

tools/outbound_reciprocity_check.py already reads the same config utf-8-sig.
A file nested past the recursion limit raised RecursionError out of all three;
it now reads as unreadable. Every field check in validate_agreement still
binds (the controls below).
"""
from __future__ import annotations

import importlib.util
import json
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


tick_mod = _load("rc_loop_inbox_tick_bom_test_s144p1285",
                 ROOT / "ops" / "loop" / "inbox_tick.py")

NOW = datetime(2026, 10, 7, 22, 0, 0)
PARTS = {"CS": Path("cs"), "EW": Path("ew")}
RETIRED = {"LL"}
DEEP = "[" * 200000 + "]" * 200000
# Assembled so the sibling-name sweep's structural drive-root arm never reads
# these synthetic roots as a real drive path (tests/test_ci_sibling_sweep_tree_wiring.py).
_CS_ROOT = "X" + ":/cs"
_EW_ROOT = "X" + ":/ew"


def _record(**over) -> dict:
    rec = {
        "schema": tick_mod.AGREEMENT_SCHEMA,
        "counterparties": ["CS", "EW", "MAIN"],
        "main": {"code": "MAIN", "outbox": "X:/example-supervisor/moon_sync_outbox",
                 "inbox": "X:/example-supervisor/moon_sync_inbox"},
        "budget": "kit",
        "expires": "2026-11-01T00:00:00",
    }
    rec.update(over)
    return rec


def _put(root: Path, rel: Path, data: bytes) -> None:
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data)


def _bom(doc) -> bytes:
    return b"\xef\xbb\xbf" + json.dumps(doc).encode("ascii")


# ---- load_roster -----------------------------------------------------------

def test_load_roster_reads_a_bom_config(tmp_path):
    cfg = {"participants": {"CS": _CS_ROOT, "EW": _EW_ROOT}, "retired": {"LL": "x"}}
    _put(tmp_path, tick_mod.CONFIG_REL, _bom(cfg))
    parts, retired = tick_mod.load_roster(tmp_path)
    assert sorted(parts) == ["CS", "EW"]
    assert parts["CS"] == Path(_CS_ROOT) / tick_mod.INBOX_DIR
    assert retired == {"LL"}


def test_load_roster_reads_a_too_deep_config_as_absent(tmp_path):
    _put(tmp_path, tick_mod.CONFIG_REL, DEEP.encode("ascii"))
    assert tick_mod.load_roster(tmp_path) == ({}, set())


def test_load_roster_plain_config_control(tmp_path):
    cfg = {"participants": {"CS": _CS_ROOT}}
    _put(tmp_path, tick_mod.CONFIG_REL, json.dumps(cfg).encode("ascii"))
    parts, retired = tick_mod.load_roster(tmp_path)
    assert list(parts) == ["CS"]
    assert retired == set()


# ---- load_agreement --------------------------------------------------------

def test_load_agreement_reads_a_bom_record(tmp_path):
    _put(tmp_path, tick_mod.AGREEMENT_REL, _bom(_record()))
    rec, detail = tick_mod.load_agreement(tmp_path, participants=PARTS,
                                          retired=RETIRED, now=NOW)
    assert rec is not None, detail
    assert detail == ""


def test_load_agreement_reads_a_too_deep_record_as_malformed(tmp_path):
    _put(tmp_path, tick_mod.AGREEMENT_REL, DEEP.encode("ascii"))
    got = tick_mod.load_agreement(tmp_path, participants=PARTS,
                                  retired=RETIRED, now=NOW)
    assert got == (None, "malformed:json")


def test_a_bom_record_still_meets_every_field_check(tmp_path):
    # control: reading the BOM never loosens the gate
    _put(tmp_path, tick_mod.AGREEMENT_REL, _bom(_record(budget="own")))
    rec, detail = tick_mod.load_agreement(tmp_path, participants=PARTS,
                                          retired=RETIRED, now=NOW)
    assert rec is None
    assert detail.startswith("malformed:")


def test_a_bom_record_past_its_expiry_stays_disarmed(tmp_path):
    _put(tmp_path, tick_mod.AGREEMENT_REL, _bom(_record(expires="2026-10-01T00:00:00")))
    rec, detail = tick_mod.load_agreement(tmp_path, participants=PARTS,
                                          retired=RETIRED, now=NOW)
    assert rec is None
    assert detail == "expired"


# ---- _raw_agreement --------------------------------------------------------

def test_raw_agreement_reads_a_bom_record(tmp_path):
    _put(tmp_path, tick_mod.AGREEMENT_REL, _bom(_record()))
    data = tick_mod._raw_agreement(tmp_path)
    assert isinstance(data, dict)
    assert data["main"]["inbox"] == "X:/example-supervisor/moon_sync_inbox"


def test_raw_agreement_reads_a_too_deep_record_as_none(tmp_path):
    _put(tmp_path, tick_mod.AGREEMENT_REL, DEEP.encode("ascii"))
    assert tick_mod._raw_agreement(tmp_path) is None
