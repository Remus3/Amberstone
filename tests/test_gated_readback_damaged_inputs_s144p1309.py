"""S144-P-1309: one damaged input never ends or empties a gated read-back.

``tools/gated_g717_arena_readback.py`` read a whole log with ``read_text``: one
non-UTF-8 byte made the log read as zero rows, which looks like "no game yet",
a too-deep line raised RecursionError, and a BOM or a raw U+2028 cost a row.
The G5 focus-layout and G5-05 mode-mod tools import that reader, so all three
now use ``tools/shadow_jsonl.py``. The same file's JSON and time readers let
RecursionError and OverflowError out, and refused a BOM file.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import pytest

from tools import (
    gated_g5_focus_layout,
    gated_g505_mode_mods,
    gated_g717_arena_readback as g,
    shadow_jsonl,
)

BOM = b"\xef\xbb\xbf"
TOO_DEEP = b"[" * 200_000
STARTED = "2026-10-27T13:00:00+00:00"
CUT = datetime(2026, 10, 27, 13, 0, 0, tzinfo=timezone.utc)
TOOLS = (g, gated_g5_focus_layout, gated_g505_mode_mods)
DAMAGE = {
    "non-utf8": b"\xff\xfe broken",
    "too-deep": TOO_DEEP,
    "torn": b'{"ts": ',
    "overflow-ts": b'{"ts": "0001-01-01T00:00:00+05:00"}',
}


def _row(**extra) -> bytes:
    rec = {"ts": "2026-10-27T14:00:00+00:00", "mode": "arena", "champ": "ChampA",
           "round": "~3", "enemy_comp": [], "deterministic": {"action": "BUY ITEMS"},
           "live_haiku": {"action": "CAMP PHASE"}}
    rec.update(extra)
    return json.dumps(rec).encode("ascii")


def _tree(root: Path, shadow: bytes) -> Path:
    for rel, body in ((g.SHADOW_REL, shadow),
                      (g.HEALTH_REL, json.dumps({"started_at": STARTED}).encode("ascii"))):
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_bytes(body)
    return root


@pytest.mark.parametrize("tool", TOOLS, ids=lambda t: t.__name__.rpartition(".")[2])
def test_the_tool_uses_the_shared_reader(tool):
    assert tool.load_jsonl is shadow_jsonl.load_jsonl


@pytest.mark.parametrize("damage", sorted(DAMAGE))
def test_one_damaged_line_keeps_the_cohort(tmp_path, capsys, damage):
    """The rows either side of the damage are still counted, end to end."""
    body = b"\n".join((_row(), DAMAGE[damage], _row())) + b"\n"
    rc = g.main(["--data-root", str(_tree(tmp_path, body)), "--json"])
    rep = json.loads(capsys.readouterr().out)
    assert rep["checks"]["cohort"]["samples"] == 2
    assert rep["checks"]["cohort"]["status"] == "PASS"
    assert rc == 1  # INCOMPLETE: no anvil row


def test_a_bom_log_keeps_its_first_row(tmp_path, capsys):
    """A placeholder in row 1 must fail the cohort, not vanish with the BOM."""
    first = _row(round=0, live_haiku={"action": ""})
    rc = g.main(["--data-root", str(_tree(tmp_path, BOM + first + b"\n" + _row() + b"\n")),
                 "--json"])
    rep = json.loads(capsys.readouterr().out)
    assert rep["checks"]["cohort"]["placeholder_rows"] == 1
    assert rc == 2


@pytest.mark.parametrize("text", ["0001-01-01T00:00:00+05:00", "9999-12-31T23:59:59-05:00"])
def test_parse_utc_reads_an_unplaceable_time_as_none(text):
    assert g.parse_utc(text) is None


def test_health_reads_through_a_bom_and_a_too_deep_file_is_unreadable(tmp_path):
    root = _tree(tmp_path, b"")
    health = root / g.HEALTH_REL
    health.write_bytes(BOM + health.read_bytes())
    assert g.resolve_cutoff(None, root) == (CUT, "health.json started_at")
    health.write_bytes(TOO_DEEP)
    assert g.resolve_cutoff(None, root) == (None, "health.json unreadable")


def test_coach_snapshot_reads_through_a_bom_and_a_too_deep_file_is_absent(tmp_path):
    coach = tmp_path / "coach.json"
    coach.write_bytes(BOM + b'{"mode": "arena", "camp_phase": true}')
    snap = g.snapshot_coach(coach)
    assert (snap["present"], snap["mode"], snap.get("camp_phase")) == (True, "arena", True)
    coach.write_bytes(TOO_DEEP)
    assert g.snapshot_coach(coach) == {"present": False}
