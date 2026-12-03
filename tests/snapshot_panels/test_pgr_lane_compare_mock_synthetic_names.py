"""
tests/snapshot_panels/test_pgr_lane_compare_mock_synthetic_names.py
S144-U-583 (s144 uiux cycle 539): the Post Game Review LANE MATCHUP mock
names its ten players with synthetic names, never the Riot game names of
the recorded game its stat line comes from.

WHY. web/data/ui_mock/pgr_lane_compare.json (drawn by
web/js/panels/pgr_lane_compare.js under ?ui_mock=1 when the page has no
found match, and the card's audit fixture) carries the stat line of one
recorded Summoner's Rift game (kills / deaths / assists / cs / gold /
damage / level per participant, read-only from data/rewind_history.db,
equal value for value). The operator's own row was already renamed
"SamplePlayer", but the other nine rows kept the players' real Riot game
names, in a tracked file of a public repo, and the card prints the lane
opponent's one. The rule (the uiux lane directive, RM-906's forward half)
is that a tracked fixture never carries a real Riot ID; VALUES are rooted
in real games, NAMES are synthetic.

Ruling: the nine names are "MockBlue<Role>" / "MockRed<Role>" in the
roster's role-slot order (pid 1-5 blue top / jungle / mid / bot / support,
6-10 red, the operator on pid 9); every stat stays the recorded value.
This file never restates a real name: the store-backed case reads the
stored names at run time and skips when the store is absent (CI).

No game, match or player id is used.
"""
import json
import sqlite3
import subprocess
from pathlib import Path

import pytest

from tests.snapshot_panels.test_pgr_lane_compare_mock_mode import (
    _AUDIT, _CARD, _LANE, _open,
)

ROOT = Path(__file__).resolve().parents[2]
FIXTURE = ROOT / "web" / "data" / "ui_mock" / "pgr_lane_compare.json"
FIXTURE_DIRS = (ROOT / "web" / "data" / "ui_mock",
                ROOT / "tests" / "snapshot_panels" / "fixtures")

# pid -> (team, synthetic name, champion id, K, D, A, cs, gold, damage, level)
EXPECTED = [
    (1, 100, "MockBlueTop", 6, 9, 3, 4, 204, 13288, 25717, 18),
    (2, 100, "MockBlueJg", 32, 8, 2, 8, 221, 14361, 17739, 17),
    (3, 100, "MockBlueMid", 50, 3, 9, 12, 199, 11767, 25922, 16),
    (4, 100, "MockBlueBot", 222, 12, 6, 7, 343, 18902, 30619, 17),
    (5, 100, "MockBlueSupp", 12, 3, 4, 21, 18, 10163, 9731, 15),
    (6, 200, "MockRedTop", 83, 2, 5, 3, 261, 12532, 20774, 18),
    (7, 200, "MockRedJg", 80, 9, 3, 4, 196, 15300, 20275, 16),
    (8, 200, "MockRedMid", 90, 4, 6, 8, 281, 13911, 29733, 17),
    (9, 200, "SamplePlayer", 22, 5, 11, 10, 213, 13394, 29198, 14),
    (10, 200, "MockRedSupp", 147, 4, 10, 8, 47, 9500, 23851, 14),
]

# Every key a fixture uses (or a producer could send) for a player's name.
NAME_KEYS = frozenset({
    "game_name", "gameName", "riot_id", "riotId", "riotIdGameName",
    "riot_id_game_name", "summoner_name", "summonerName",
})


def _roster():
    data = json.loads(FIXTURE.read_text(encoding="utf-8"))
    return data["match"]["enriched"]["roster"]


def test_lane_fixture_names_are_synthetic_and_stats_are_the_recorded_game():
    roster = _roster()
    got = [
        (r["participant_id"], r["team_id"], r["game_name"], r["champion_id"],
         r["kills"], r["deaths"], r["assists"], r["cs"], r["gold"],
         r["damage_to_champs"], r["champ_level"])
        for r in roster
    ]
    assert got == EXPECTED
    assert [r["participant_id"] for r in roster if r["is_me"]] == [9]
    # The @10 snapshot the card leads with stays on the operator and the
    # lane opponent only.
    at_n = {r["participant_id"]: (r["gold_at_n"], r["cs_at_n"],
                                  r["at_n_minute"])
            for r in roster if "gold_at_n" in r}
    assert at_n == {4: (6840, 95, 10), 9: (5180, 58, 10)}


def _store_path():
    """data/rewind_history.db of this checkout or, from a linked worktree,
    of the main checkout (the store is gitignored and never in a
    worktree). None when absent."""
    cands = [ROOT / "data" / "rewind_history.db"]
    try:
        common = subprocess.run(
            ["git", "rev-parse", "--path-format=absolute", "--git-common-dir"],
            cwd=ROOT, capture_output=True, text=True, timeout=30,
            check=False).stdout.strip()
        if common:
            cands.append(Path(common).parent / "data" / "rewind_history.db")
    except (OSError, subprocess.SubprocessError):
        pass
    for p in cands:
        if p.is_file():
            return p
    return None


def _stored_names(path):
    con = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)
    try:
        out = set()
        for col in ("riot_id_game_name", "summoner_name"):
            out.update(
                str(v).strip().lower()
                for (v,) in con.execute(
                    f"SELECT DISTINCT {col} FROM participants"
                    f" WHERE {col} IS NOT NULL AND {col} <> ''"))
        return out
    finally:
        con.close()


def _name_values(obj, key=None):
    if isinstance(obj, dict):
        for k, v in obj.items():
            yield from _name_values(v, k)
    elif isinstance(obj, list):
        for v in obj:
            yield from _name_values(v, key)
    elif isinstance(obj, str) and key in NAME_KEYS:
        yield obj


def test_no_fixture_name_field_is_a_stored_player_name():
    path = _store_path()
    if path is None:
        pytest.skip("data/rewind_history.db absent (CI): nothing to compare")
    stored = _stored_names(path)
    assert len(stored) > 100, len(stored)
    files = sorted(p for d in FIXTURE_DIRS for p in d.glob("*.json"))
    assert FIXTURE in files and len(files) > 20, len(files)
    seen = 0
    hits = []
    for f in files:
        data = json.loads(f.read_text(encoding="utf-8"))
        for v in _name_values(data):
            seen += 1
            base = v.split("#", 1)[0].strip().lower()
            if base and base in stored:
                # Report the file and a count only, never the name.
                hits.append(f.name)
    assert seen > 50, seen
    assert hits == [], sorted(set(hits))


@pytest.mark.parametrize("viewport", [(1920, 920), (1920, 1080)])
def test_lane_fixture_card_draws_the_synthetic_names(
        mock_server, pw_browser, viewport):
    ctx, page, errors, fetches = _open(mock_server, pw_browser, "sr",
                                       viewport)
    try:
        page.evaluate(
            "async () => { const l = await import("
            "'/js/panels/pgr_lane_compare.js');"
            " l.renderPgrLaneCompare({ found: false }); }")
        page.wait_for_function(
            "(id) => { const h = document.getElementById(id);"
            " return h && !h.hidden && h.querySelector('.plc-card'); }",
            arg=_LANE, timeout=10_000)
        card = page.evaluate(_CARD, _LANE)
        page.click(".lm-tab[data-tab='build']")
        page.wait_for_function(
            "(id) => { const c = document.querySelector('#' + id"
            " + ' .plc-card'); return c && c.getBoundingClientRect()"
            ".width > 0; }", arg=_LANE, timeout=10_000)
        audit = page.evaluate(_AUDIT, _LANE)
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    assert len(fetches) == 1, fetches
    # The operator (pid 9, Ashe) against the blue bot laner (pid 4, Jinx).
    assert card["names"] == ["SamplePlayer", "MockBlueBot"], card
    assert card["kda"] == ["5/11/10", "12/6/7"], card
    assert card["rows"][:2] == [["Gold @10", "5,180", "6,840"],
                                ["CS @10", "58", "95"]], card
    assert audit["page"] <= 0, audit
    assert audit["card"] <= 0 and max(audit["rows"]) <= 0, audit
    assert audit["width"] > 0 and audit["height"] > 0, audit
    assert min(audit["fonts"]) >= 16, audit


def test_this_file_is_ascii_and_lf():
    raw = Path(__file__).read_bytes()
    assert b"\r" not in raw
    raw.decode("ascii")
