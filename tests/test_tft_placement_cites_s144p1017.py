"""S144-P-1017: tests/test_tft_placement_rm616.py names fixture fields by key.

Slice 14 of the S144-P-998 series (position cites in test files), acting on
the S144-P-1016 next-candidate note.

The file cited the two sanitised LCU fixtures by line ("eog :298",
"hist :1369", ... 22 cites in the module docstring, one constant comment and
the header / set-core-name / placement / history asserts). The cites were
accurate when written but pointed at lines of a fixture that is re-sanitised
whenever the QA recorder is re-run, so any re-capture would have left every one
of them silently wrong. Each cite now names the JSON key it means.

This guard pins the repair:

  1. no ``name.ext:NNN`` cite, no ``eog :NNN`` / ``hist :NNN`` cite and no bare
     `` :NNN`` cite in the file (a regex positive control proves the patterns
     still match the old shapes);
  2. the replacement prose is present;
  3. every key the prose names really exists in the fixture it names, at the
     level it names, with the value the assert relies on (read from the parsed
     JSON, never a text search);
  4. the file is ASCII and LF.

Tier-1, read-only.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TARGET = ROOT / "tests" / "test_tft_placement_rm616.py"
EOG = ROOT / "tests" / "fixtures" / "tft_eog_stats_set18.json"
HIST = ROOT / "tests" / "fixtures" / "tft_match_history_set18.json"

_POSITION_CITE = re.compile(r"\b[\w./-]+\.(?:js|mjs|html|py|css|json|ps1):\d+")
_FIXTURE_CITE = re.compile(r"\b(?:eog|hist)\s*:\d+")
# ``:2999`` is the Live Client port, not a line number.
_BARE_CITE = re.compile(r"(?<=[\s(/]):(?!2999\b)\d{2,}\b")

_REPLACEMENT_PROSE = (
    "cited by fixture key\n(never by fixture line: a re-sanitised fixture shifts every line):",
    "EOG placement is `ffaStanding` (on localPlayer and on players[0]);",
    "History: `placement` on the participant.",
    'EOG `setCoreName` is "" on localPlayer but "TFTSet18" on the',
    "(localPlayer.health = 100);",
    "(localPlayer and each players[] entry)",
    "(all-zero\n    `puuid`) and keeps the local one.",
    "# eog `gameId`",
    "# eog `gameLength`",
    "# eog `queueId`",
    "# eog `isRanked`",
    "# the isLocalPlayer entry",
    "# eog `ffaStanding`",
    "# localPlayer `health`",
    "# history `game_id`",
    "# history `game_length`",
    "# history `queue_id`",
    "# history `tft_set_core_name`",
    "# history `game_datetime` ms",
    "# history participant keys `level`, `gold_left`, `last_round`",
    "# history `time_eliminated`",
)


def _text() -> str:
    return TARGET.read_bytes().decode("ascii")


def _eog() -> dict:
    return json.loads(EOG.read_text(encoding="utf-8"))


def _hist_game() -> dict:
    return json.loads(HIST.read_text(encoding="utf-8"))["games"][0]["json"]


def test_target_carries_no_position_cite():
    text = _text()
    assert not _POSITION_CITE.findall(text), _POSITION_CITE.findall(text)
    assert not _FIXTURE_CITE.findall(text), _FIXTURE_CITE.findall(text)
    assert not _BARE_CITE.findall(text), _BARE_CITE.findall(text)


def test_cite_regexes_still_match_the_old_shapes():
    assert _FIXTURE_CITE.findall("(eog :298 localPlayer, :609 players[0])") == ["eog :298"]
    assert _FIXTURE_CITE.findall("# hist :1369") == ["hist :1369"]
    assert _BARE_CITE.findall("(eog :298 localPlayer, :609 players[0])") == [":298", ":609"]
    assert _BARE_CITE.findall("# hist :24-26") == [":24"]
    assert _POSITION_CITE.findall("see tft/tft_placement.py:120 here") == [
        "tft/tft_placement.py:120"]
    assert not _BARE_CITE.findall("Live Client :2999 port")


def test_replacement_prose_present():
    text = _text()
    missing = [s for s in _REPLACEMENT_PROSE if s not in text]
    assert not missing, missing


def test_every_eog_key_named_exists_where_named():
    d = _eog()
    for key in ("gameId", "gameLength", "queueId", "isRanked"):
        assert key in d, key
    lp = d["localPlayer"]
    assert lp["ffaStanding"] == 1
    assert lp["health"] == 100
    assert lp["setCoreName"] == ""
    assert lp["augments"] == []
    assert d["players"][0]["ffaStanding"] == 1
    local = [p for p in d["players"] if p.get("isLocalPlayer")]
    assert len(local) == 1 and local[0]["setCoreName"] == "TFTSet18"
    assert all(p["augments"] == [] for p in d["players"])
    assert "placement" not in lp


def test_every_history_key_named_exists_where_named():
    g = _hist_game()
    for key in ("game_id", "game_length", "queue_id", "tft_set_core_name",
                "game_datetime"):
        assert key in g, key
    me = g["participants"][0]
    for key in ("placement", "level", "gold_left", "last_round",
                "time_eliminated", "puuid"):
        assert key in me, key
    assert "augments" not in me
    assert any(p["puuid"] == "00000000-0000-0000-0000-000000000000"
               for p in g["participants"])


def test_target_is_ascii_and_lf():
    raw = TARGET.read_bytes()
    assert all(b < 128 for b in raw)
    assert b"\r" not in raw
