"""scripts/build_champ_kda.py: a damaged champion-name file (S144-P-1352).

The names are labels; the recommender reads only the counts. So a name file
that cannot be read costs the labels, with a warning, never the build.
Every id here is synthetic.
"""
from __future__ import annotations

import json
import sqlite3

import pytest

from scripts import build_champ_kda as bck

_GOOD = {"data": {"Annie": {"key": "1", "name": "Annie"}}}


@pytest.fixture
def paths(tmp_path, monkeypatch):
    """One game, one kill by the tracked seat, all under tmp_path."""
    db = tmp_path / "rewind_history.db"
    conn = sqlite3.connect(str(db))
    conn.executescript("""
        CREATE TABLE matches (match_id TEXT, tracked_champion_id INTEGER);
        CREATE TABLE participants (match_id TEXT, participant_id INTEGER,
            puuid TEXT, champion_id INTEGER);
        CREATE TABLE timeline_events (match_id TEXT, event_type TEXT,
            killer_id INTEGER, victim_id INTEGER, assisting_ids_json TEXT);
        INSERT INTO matches VALUES ('XX1_1', 1);
        INSERT INTO participants VALUES ('XX1_1', 1, 'SYNTH-PUUID', 1);
        INSERT INTO timeline_events VALUES
            ('XX1_1', 'CHAMPION_KILL', 1, 6, '[]');
    """)
    conn.close()
    monkeypatch.setattr(bck, "REWIND_DB", db)
    monkeypatch.setattr(bck, "OUT", tmp_path / "out" / "champ_kda.json")
    monkeypatch.setattr(bck, "DDR", tmp_path / "names.json")
    return bck


def _entry(mod):
    assert mod.main() == 0
    return json.loads(mod.OUT.read_bytes())["champions"]["1"]


@pytest.mark.parametrize("prefix", [b"", b"\xef\xbb\xbf"], ids=["plain", "bom"])
def test_a_good_name_file_labels_the_entry(paths, capsys, prefix):
    paths.DDR.write_bytes(prefix + json.dumps(_GOOD).encode())
    entry = _entry(paths)
    assert (entry["name"], entry["kills"]) == ("Annie", 1)
    assert "warning" not in capsys.readouterr().err


@pytest.mark.parametrize("bad", [
    b'{"data": "\xff"}',
    b"[" * 200_000,
    b"{",
    b"[]",
    b'{"data": [1]}',
    b"{}",
], ids=["bad-byte", "too-deep", "cut-short", "list", "data-list", "no-data"])
def test_a_damaged_name_file_costs_the_labels_only(paths, capsys, bad):
    paths.DDR.write_bytes(bad)
    entry = _entry(paths)
    assert (entry["name"], entry["kills"]) == ("1", 1)
    assert "warning" in capsys.readouterr().err


def test_a_missing_name_file_warns_too(paths, capsys):
    assert _entry(paths)["name"] == "1"
    assert "warning" in capsys.readouterr().err


def test_one_bad_champion_row_costs_that_label_only(paths):
    rows = {"Bad": None, "Odd": {"key": [2]}, **_GOOD["data"]}
    paths.DDR.write_text(json.dumps({"data": rows}), encoding="utf-8")
    assert _entry(paths)["name"] == "Annie"
