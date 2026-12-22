"""S144-R-83: a live rank is not a final placement.

The client writes ffaStanding 1..8 for all 8 players from the first real
rewrite on (the current rank by HP), not only once a player is out. The ingest
stored it as `final_standing` with conf 1.0 on every rewrite, and the
ground-truth bridge joins a post-game placement to a store player by that
column. The other half of the row - the start-of-game placeholder read as
eight eliminated players - was fixed as S144-T-3217; the sequence is kept here
as the row's own probe.

The real-shaped rewrite is the sanitised capture tests/fixtures/
tft_eog_round_s134.json; the ids added to it are synthetic.
"""
from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from tft.rounds.store import RoundStore
from tft.sources import eog_file as ef

CAPTURE = Path(__file__).resolve().parent / "fixtures" / "tft_eog_round_s134.json"
SALT = b"s144r83-synthetic-salt-0123456789"
MTIME = 1_792_930_000.0


def _live():
    """The mid-match capture at 741 s: all 8 alive, ranked 1..8 by HP."""
    doc = json.loads(CAPTURE.read_text(encoding="ascii"))
    for i, p in enumerate(doc["statsBlock"]["players"]):
        p.update(riotIdGameName=f"Synthetic{i}", riotIdTagLine="SYN", playerId=0)
    return doc


def _at(doc, length, edits=()):
    """`doc` at `length` seconds with {row: (health, ffaStanding)} applied."""
    out = copy.deepcopy(doc)
    out["statsBlock"]["gameLengthSeconds"] = length
    for i, (hp, rank) in dict(edits).items():
        out["statsBlock"]["players"][i].update(health=hp, ffaStanding=rank)
    return out


def _opening():
    doc = _at(_live(), 20, dict.fromkeys(range(8), (-1, -1)))
    for p in doc["statsBlock"]["players"]:
        p["boardPieces"] = []
    return doc


@pytest.fixture
def play(tmp_path):
    """Ingest each rewrite in turn and return the stored match."""
    store = RoundStore.open(tmp_path / "tft" / "tft_rounds.db")
    ing = ef.EogIngest(store, salt=SALT)

    def run(*docs):
        for doc in docs:
            at = MTIME + doc["statsBlock"]["gameLengthSeconds"]
            assert ing.ingest(ef.parse_eog(doc, salt=SALT, mtime=at)) is not None
        assert store.flush()
        return store.get_match(ing.match_id)

    yield run
    store.close()


def _finals(doc):
    return sorted(p["final_standing"] for p in doc["players"]
                  if p["final_standing"] is not None)


def test_a_live_rank_is_never_a_final_standing(play):
    doc = play(_opening(), _live())
    assert [p["final_standing"] for p in doc["players"]] == [None] * 8
    assert {p["final_standing_src"] for p in doc["players"]} == {"absent"}
    assert [p["eliminated_round_seq"] for p in doc["players"]] == [None] * 8
    assert doc["rounds"][0]["players"] == []  # nobody read as dead at the opening
    # the rank of the round itself is kept
    assert sorted(p["standing"] for p in doc["rounds"][-1]["players"]) == list(range(1, 9))


def test_only_the_eliminated_get_a_final_standing(play):
    doc = play(_opening(), _live(), _at(_live(), 811, {2: (-3, 8), 7: (0, 7)}))
    assert _finals(doc) == [7, 8]
    out = {p["player_key"] for p in doc["players"] if p["eliminated_round_seq"]}
    assert out == {p["player_key"] for p in doc["players"] if p["final_standing"]}


def test_the_last_player_alive_is_first(play):
    ranks = {0: (-4, 2), 1: (-1, 4), 2: (-3, 8), 4: (0, 5), 5: (-9, 6), 6: (-2, 3), 7: (0, 7)}
    doc = play(_live(), _at(_live(), 811, ranks))
    assert _finals(doc) == list(range(1, 9))


def test_an_unknown_player_leaves_the_leader_unplaced(play):
    # row 1 is unscored, so the game is not known to be over
    ranks = {0: (-4, 2), 1: (-1, -1), 2: (-3, 8), 4: (0, 5), 5: (-9, 6), 6: (-2, 3), 7: (0, 7)}
    assert _finals(play(_live(), _at(_live(), 811, ranks))) == [2, 3, 5, 6, 7, 8]
