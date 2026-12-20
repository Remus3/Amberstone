"""S144-P-1333: two readers of the catch-up state file survive any bad file.

``data/rewind_catchup.state.json`` names the operator's account ids. A file
that could not be used reached its readers in three ways:

  * ``scripts/postmortem_analyze.py`` raised AttributeError on a JSON list and
    RecursionError on a too-deep file, and read a BOM file as no account;
  * ``dashboard/routes_post_game_rubric.py`` raised on a too-deep file and on
    an integer past the digit limit (a 500, not its documented 503), and read
    a BOM file as no account.

Both only read the file, so every unusable shape is "no account". The same
analyzer also ended on one too-deep ``assisting_ids_json`` cell.

Every file here is synthetic and lives in tmp_path.
"""
from __future__ import annotations

import json

import pytest

from dashboard import routes_post_game_rubric as route
from scripts import postmortem_analyze as pm
from tests._tracked_db import tracked_db

_IDS = {"puuid": "CURRENT", "stale_puuid": "STALE"}
_DEEP = b"[" * 100_000 + b"]" * 100_000

_UNUSABLE = {
    "not_json": b"{ not json",
    "empty": b"",
    "not_utf8": b'{"puuid": "\xff\xfe"}',
    "list": b'["CURRENT"]',
    "string": b'"CURRENT"',
    "null": b"null",
    "too_deep": _DEEP,
    "deep_field": b'{"puuid": "CURRENT", "x": ' + _DEEP + b"}",
    "huge_int": b'{"puuid": "CURRENT", "n": ' + b"9" * 5000 + b"}",
    "no_ids": b"{}",
    "ids_wrong_type": b'{"puuid": 7, "stale_puuid": ["STALE"]}',
}


@pytest.fixture
def state(tmp_path, monkeypatch):
    """Point both readers at one synthetic state path (absent until written)."""
    path = tmp_path / "state.json"
    monkeypatch.setattr(pm, "CATCHUP_STATE", path)
    monkeypatch.setattr(route, "_STATE_JSON", path)
    return path


@pytest.mark.parametrize("bom", [b"", b"\xef\xbb\xbf"], ids=["plain", "bom"])
def test_a_usable_file_gives_both_ids(state, bom):
    state.write_bytes(bom + json.dumps(_IDS).encode("ascii"))
    assert pm._load_default_puuids() == ["CURRENT", "STALE"]
    assert route._load_operator_puuid() == ("CURRENT", "STALE")


@pytest.mark.parametrize("name", sorted(_UNUSABLE))
def test_the_analyzer_reads_an_unusable_file_as_no_account(state, name):
    state.write_bytes(_UNUSABLE[name])
    assert pm._load_default_puuids() == []
    assert state.read_bytes() == _UNUSABLE[name]


@pytest.mark.parametrize("name", sorted(_UNUSABLE))
def test_the_route_reads_an_unusable_file_as_no_account(state, name):
    state.write_bytes(_UNUSABLE[name])
    assert route._load_operator_puuid() == (None, None)


def test_an_absent_file_or_a_directory_is_no_account(state):
    assert pm._load_default_puuids() == []
    assert route._load_operator_puuid() == (None, None)
    state.mkdir()
    assert pm._load_default_puuids() == []
    assert route._load_operator_puuid() == (None, None)


def test_the_analyzer_exits_2_and_names_the_state_file(state, tmp_path, capsys):
    state.write_bytes(b'["CURRENT"]')
    out = tmp_path / "out.json"
    assert pm.main(["--db", str(tmp_path / "no.db"), "--output", str(out)]) == 2
    err = capsys.readouterr().err
    assert state.name in err
    assert "unreadable" in err
    assert "--puuid" in err
    assert not out.exists()


def test_one_too_deep_assists_cell_does_not_end_the_report():
    conn = tracked_db()
    try:
        conn.execute("CREATE TABLE participants (match_id, participant_id, puuid)")
        conn.execute(
            "CREATE TABLE timeline_events (match_id, timestamp_ms, victim_id,"
            " killer_id, assisting_ids_json, event_type)",
        )
        conn.execute("INSERT INTO participants VALUES ('M1', 1, 'CURRENT')")
        conn.executemany(
            "INSERT INTO timeline_events VALUES ('M1', ?, 1, 6, ?, 'CHAMPION_KILL')",
            [(1000, _DEEP.decode("ascii")), (2000, "[7, 8]")],
        )
        deaths = pm.iter_deaths(conn, ["CURRENT"])
    finally:
        conn.close()
    assert [d.assists for d in deaths] == [(), (7, 8)]
