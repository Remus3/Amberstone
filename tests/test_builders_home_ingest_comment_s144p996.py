"""S144-P-996 (RM-1503 python half): the Recent-row comment in
dashboard/builders_home.py said `items` and `mode_subtype` were placeholder
fields that the match_history.db ingest did not capture, with a
TODO(s218-dummy-data) tag. Both ship: they are read from the lcu_match_detail
blob in raw_data (_lcu_build_items, _lcu_queue_subtype). The comment now says
what the code does, and the "Recent 5" reference (the list is 3 rows) is fixed.

The web/js/main.js half of RM-1503 is the uiux lane's file and is not touched.
"""
from __future__ import annotations

import ast
import re
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "dashboard" / "builders_home.py"

STALE = (
    "TODO(s218-dummy-data)",
    "placeholder fields",
    "neither is captured",
    "wire when ingest ships",
    "same reason as Recent 5",
)

NEW_PROSE = (
    "`items` + `mode_subtype` come from the lcu_match_detail blob",
    "same reason as Recent 3",
)


def _text() -> str:
    return SRC.read_text(encoding="utf-8")


def test_no_stale_ingest_prose():
    text = _text()
    assert [s for s in STALE if s in text] == []


def test_replacement_prose_present():
    text = " ".join(_text().split())
    flat = re.sub(r"\s*#\s*", " ", text)
    assert [s for s in NEW_PROSE if " ".join(s.split()) not in flat] == []


def test_recent_row_still_reads_the_ingest_blob():
    tree = ast.parse(_text())
    names = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)}
    defs = {n.name for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)}
    assert {"_lcu_build_items", "_lcu_queue_subtype"} <= defs
    assert {"_lcu_build_items", "_lcu_queue_subtype"} <= names
    # S144-U-930: the row reads its blob through _own_game_raw, which
    # withholds only a later game's detail (the pre-item-211 ingest race).
    assert "own = _own_game_raw(raw_data, ts, dur)" in _text()
    assert '"mode_subtype": _lcu_queue_subtype(own)' in _text()
    assert '"items": _lcu_build_items(own)' in _text()


def test_recent_limit_is_three():
    assert "ORDER BY timestamp DESC LIMIT 3" in _text()


def test_stale_rule_bites():
    sample = "x # TODO(s218-dummy-data): wire\n"
    assert "TODO(s218-dummy-data)" in sample
