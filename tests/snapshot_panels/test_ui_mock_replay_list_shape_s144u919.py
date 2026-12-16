"""S144-U-919 - the ?ui_mock=1 Replay list rows carry every field the
store's list row does, with the store's own game-mode words.

core/replay_history.py list_matches() builds each /api/replay/matches row
with a game_mode key (S144-U-918 made the Replay list and meta line read
it for a queue its table does not name). web/data/ui_mock/replay.json rows
carried no game_mode, so the mock list never exercised the field natively
and the S144-U-918 painted test had to inject it by route rewrite.

Values are the store's (measured read-only in data/rewind_history.db,
SELECT queue_id, game_mode, count(*) FROM matches GROUP BY 1, 2):
400 -> CLASSIC (141 rows), 420 -> CLASSIC (516), 450 -> ARAM (2073),
1700 -> CHERRY (151). Every mock row's queue is one of these.

The key set is read from list_matches' own row literal (AST), so a field
the store adds later fails here until the mock carries it too.
"""
from __future__ import annotations

import ast
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
MOCK = ROOT / "web" / "data" / "ui_mock" / "replay.json"
STORE = ROOT / "core" / "replay_history.py"

# queue id -> the store's game_mode word for it (rewind_history.db).
_STORE_MODE = {400: "CLASSIC", 420: "CLASSIC", 450: "ARAM", 1700: "CHERRY"}


def _row_keys() -> tuple[set[str], set[str]]:
    """(top-level keys, tracked keys) of list_matches' appended row."""
    tree = ast.parse(STORE.read_text(encoding="utf-8"))
    fn = next(n for n in tree.body
              if isinstance(n, ast.FunctionDef) and n.name == "list_matches")
    rows = [c.args[0] for c in ast.walk(fn)
            if isinstance(c, ast.Call)
            and isinstance(c.func, ast.Attribute)
            and c.func.attr == "append"
            and isinstance(c.func.value, ast.Name)
            and c.func.value.id == "out"
            and c.args and isinstance(c.args[0], ast.Dict)]
    assert len(rows) == 1, "list_matches appends one row literal"
    row = rows[0]
    top = {k.value for k in row.keys if isinstance(k, ast.Constant)}
    tracked = next(v for k, v in zip(row.keys, row.values)
                   if isinstance(k, ast.Constant) and k.value == "tracked")
    assert isinstance(tracked, ast.Dict)
    sub = {k.value for k in tracked.keys if isinstance(k, ast.Constant)}
    return top, sub


def _matches() -> list[dict]:
    data = json.loads(MOCK.read_text(encoding="utf-8"))
    rows = data["matches"]
    assert isinstance(rows, list) and rows, "mock carries match rows"
    return rows


def test_store_row_keys_are_read():
    top, sub = _row_keys()
    # Anchor: an empty or wrong parse would pass every check below.
    assert {"match_id", "queue_id", "game_mode", "tracked"} <= top, top
    assert {"champion_id", "champion_name", "win"} <= sub, sub


@pytest.mark.parametrize("idx", range(4))
def test_mock_row_carries_every_store_key(idx):
    rows = _matches()
    assert len(rows) == 4
    top, sub = _row_keys()
    row = rows[idx]
    assert top <= set(row), (row["match_id"], sorted(top - set(row)))
    assert sub <= set(row["tracked"]), (
        row["match_id"], sorted(sub - set(row["tracked"])))


@pytest.mark.parametrize("idx", range(4))
def test_mock_row_game_mode_is_the_stores_word(idx):
    row = _matches()[idx]
    q = row["queue_id"]
    assert q in _STORE_MODE, (row["match_id"], q)
    assert row["game_mode"] == _STORE_MODE[q], (row["match_id"], q,
                                                row.get("game_mode"))
