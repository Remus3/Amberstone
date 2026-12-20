"""S144-P-1325 and S144-P-1326: a bad account list ends a replay tool in one line.

``tools/timeline_ingest.py`` and ``tools/replay_roster_pull.py`` read the list
of accounts they work on (``data/ladder_role_mains.json`` or the roster) with
no error handling, so a missing, malformed or wrong-shape file ended the run in
a traceback. ``core.replay_roster.load_roster`` promises a ValueError for every
rejection but let RecursionError (JSON nested deeper than the parser allows)
through, and so did the pull's read of its 403 acknowledgement file.

Contract: each tool prints one line naming the file and exits 1 (the hard-fail
code of RM-510) before any Riot call and before the corpus directory is made.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from core import replay_roster as rr
from tools import replay_roster_pull as pull, timeline_ingest as ti

TOO_DEEP = b"[" * 200_000
_BOM = b"\xef\xbb\xbf"
# What no JSON-object reader can use, whatever keys it wants.
BAD_BYTES = {
    "malformed": b"{not json",
    "empty": b"",
    "not-utf8": b'{"roles": "\xff"}',
    "too-deep": TOO_DEEP,
    "list": b"[]",
    "null": b"null",
}
BAD_LADDER = BAD_BYTES | {
    "no-roles": b"{}",
    "roles-list": b'{"roles": []}',
    "role-not-a-list": b'{"roles": {"TOP": {"riot_id": "ExampleTop#NA1"}}}',
    "row-not-an-object": b'{"roles": {"TOP": ["ExampleTop#NA1"]}}',
    "riot-id-not-text": b'{"roles": {"TOP": [{"riot_id": 7}]}}',
}


def _no_call(*_args, **_kwargs):
    raise AssertionError("a run with no account list must not reach Riot")


@pytest.fixture(autouse=True)
def _offline(tmp_path, monkeypatch):
    """Every path under tmp_path, and any Riot call a failure."""
    (tmp_path / "data").mkdir()
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(rr, "DEFAULT_ROSTER", tmp_path / "data" / "replay_roster.json")
    monkeypatch.setattr(rr, "EXAMPLE_ROSTER", tmp_path / "data" / "example.json")
    monkeypatch.setattr(pull, "_STATUS_PATH", tmp_path / "status.json")
    monkeypatch.setattr(pull, "_ACK_PATH", tmp_path / "ack.json")
    for name in ("get_account_by_riot_id", "_call", "get_match", "get_match_timeline"):
        monkeypatch.setattr(ti.riot_api, name, _no_call)
    monkeypatch.setattr(ti, "_pace", lambda: None)
    monkeypatch.setattr(pull, "_pace", lambda: None)


def _ladder_file() -> Path:
    return Path("data") / "ladder_role_mains.json"


def _one_line_naming(capsys, name: str) -> None:
    lines = capsys.readouterr().out.splitlines()
    assert len(lines) == 1, lines
    assert name in lines[0]


# --------------------------------------------------- timeline_ingest, ladder


@pytest.mark.parametrize("bad", BAD_LADDER.values(), ids=BAD_LADDER.keys())
def test_the_ingest_names_a_bad_ladder_file_and_exits_1(bad, tmp_path, capsys):
    _ladder_file().write_bytes(bad)
    assert ti.main(["--source", "ladder", "--root", str(tmp_path / "corpus")]) == 1
    _one_line_naming(capsys, "ladder_role_mains.json")
    assert not (tmp_path / "corpus").exists()


def test_the_ingest_names_a_missing_ladder_file_and_exits_1(tmp_path, capsys):
    assert ti.main(["--source", "ladder", "--root", str(tmp_path / "corpus")]) == 1
    _one_line_naming(capsys, "ladder_role_mains.json")


@pytest.mark.parametrize("bom", [b"", _BOM], ids=["plain", "bom"])
def test_the_ingest_takes_each_ladder_account_once(bom, tmp_path, monkeypatch):
    roles = {
        "TOP": [{"riot_id": "ExampleTop#NA1"}, {"riot_id": "exampletop#na1"}],
        "MID": [{"riot_id": "Example Mid#NA1"}, {"riot_id": ""}, {"lp": 3},
                {"riot_id": "untagged"}],
    }
    _ladder_file().write_bytes(bom + json.dumps({"roles": roles}).encode("ascii"))
    asked = []
    monkeypatch.setattr(ti.riot_api, "get_account_by_riot_id",
                        lambda name, tag: asked.append((name, tag)))
    ti.main(["--source", "ladder", "--root", str(tmp_path / "corpus")])
    assert asked == [("ExampleTop", "NA1"), ("Example Mid", "NA1")]


# ------------------------------------------------------- the roster, both tools


@pytest.mark.parametrize("bad", BAD_BYTES.values(), ids=BAD_BYTES.keys())
@pytest.mark.parametrize("tool", [ti, pull], ids=["ingest", "pull"])
def test_a_tool_names_a_bad_roster_and_exits_1(tool, bad, tmp_path, capsys):
    rr.DEFAULT_ROSTER.write_bytes(bad)
    assert tool.main(["--root", str(tmp_path / "corpus")]) == 1
    _one_line_naming(capsys, "replay_roster.json")
    assert not (tmp_path / "corpus").exists()


def test_the_pull_names_the_roster_it_was_given(tmp_path, capsys):
    missing = tmp_path / "mine.json"
    assert pull.main(["--roster", str(missing), "--root", str(tmp_path / "corpus")]) == 1
    _one_line_naming(capsys, "mine.json")


def test_the_pull_says_which_roster_row_is_wrong(capsys):
    rr.DEFAULT_ROSTER.write_bytes(
        b'{"players": [{"role": "TOP", "riot_id": "ExampleUntagged"}]}')
    assert pull.main([]) == 1
    _one_line_naming(capsys, "ExampleUntagged")


def test_the_roster_loader_refuses_a_too_deep_file_with_value_error(tmp_path):
    path = tmp_path / "r.json"
    path.write_bytes(TOO_DEEP)
    with pytest.raises(ValueError, match=r"r\.json is nested too deep"):
        rr.load_roster(path)


# ------------------------------------------------ the pull's 403 acknowledgement


def test_a_too_deep_ack_file_acknowledges_nothing():
    pull._ACK_PATH.write_bytes(TOO_DEEP)
    assert pull._blocked_acknowledged("fp") is False


def test_an_ack_file_saved_with_a_bom_still_acknowledges():
    pull._ACK_PATH.write_bytes(_BOM + b'{"replays_forbidden_ack": {"fp": "ruled"}}')
    assert pull._blocked_acknowledged("fp") is True
    assert pull._blocked_acknowledged("other") is False
