"""Lane 8 true-audit regressions for core/player_gpi.py (s144 cycle 416).

Each test pins one finding of the audit:

* S144-T-119 - ``confidence`` is graded on the SCORED set (``window_n``),
  not on ``min(window, n_games)``, so a 2-game since_ts window is "low".
* S144-T-118 - ``strongest_axis`` / ``weakest_axis`` (and the tip) are None
  when the extreme score is shared by 2+ relative axes, never the first
  tied axis by tuple order.
* S144-T-1439 - a stat cell that is not a finite number (text, inf) drops
  that one game instead of raising ValueError out of compute_gpi (which
  took both the /api/player-profile and /api/player-snapshot cards down
  for as long as the row existed); the drop is logged, never silent.
* S144-T-1440 - a junk ``win`` cell reads as an unknown result, never
  raises and never counts as a win (``int(2)`` used to be truthy).
* S144-T-1441 - the "winning games" reference polygon counts RESOLVED wins
  only (core.resolved_wr.classify), so an early-surrender remake win past
  the 300 s floor no longer enters it.
* S144-T-1442 - list_champions skips a champion id that is not an integer
  instead of raising ValueError out of int().

Hermetic: every DB is an in-memory sqlite built here.
"""
from __future__ import annotations

import logging
from pathlib import Path

import pytest

from core import player_gpi
from tests._tracked_db import tracked_db

_MATCH_COLS = (
    "match_id TEXT PRIMARY KEY, game_duration_s INTEGER, game_creation_ts INTEGER, "
    "has_stats INTEGER, map_id INTEGER, tracked_champion_id INTEGER, "
    "tracked_team_id INTEGER"
)
_PART_COLS = (
    "id INTEGER PRIMARY KEY, match_id TEXT, champion_id INTEGER, team_id INTEGER, "
    "total_minions_killed INTEGER, neutral_minions_killed INTEGER, "
    "vision_score INTEGER, gold_earned INTEGER, total_damage_dealt_to_champs INTEGER, "
    "deaths INTEGER, kills INTEGER, assists INTEGER, dragon_kills INTEGER, "
    "baron_kills INTEGER, turret_takedowns INTEGER, inhibitor_takedowns INTEGER, "
    "win INTEGER"
)

_HOUR_MS = 3_600_000
_NOW = 1_700_000_000_000


class _Db:
    """In-memory rewind DB; ``add`` inserts one operator game, newest last."""

    def __init__(self, surrender_col: bool = False) -> None:
        self.conn = tracked_db()
        part = _PART_COLS
        if surrender_col:
            part += ", game_ended_in_early_surrender INTEGER"
        self.surrender_col = surrender_col
        self.conn.execute(f"CREATE TABLE matches ({_MATCH_COLS})")
        self.conn.execute(f"CREATE TABLE participants ({part})")
        self._n = 0

    def add(self, *, champ=22, dmg=12000, deaths=6, cs=180, vis=30, gold=12000,
            obj=2, kills=5, assists=8, dur_s=1800, win=1, ts=None,
            surrender=0):
        self._n += 1
        mid = f"T{self._n}"
        if ts is None:
            ts = _NOW - (1000 - self._n) * _HOUR_MS
        self.conn.execute(
            "INSERT INTO matches VALUES (?,?,?,?,?,?,?)",
            (mid, dur_s, ts, 1, 11, champ, 100),
        )
        vals = [self._n, mid, champ, 100, cs, 0, vis, gold, dmg, deaths, kills,
                assists, obj, 0, 0, 0, win]
        if self.surrender_col:
            vals.append(surrender)
        marks = ",".join("?" * len(vals))
        self.conn.execute(f"INSERT INTO participants VALUES ({marks})", vals)
        return self

    def gpi(self, **kw):
        return player_gpi.compute_gpi(mode="sr", conn=self.conn, **kw)


# ---------------------------------------------------------------- S144-T-119

def test_since_window_of_two_games_is_low_confidence():
    db = _Db()
    for i in range(20):
        db.add(ts=_NOW - i * _HOUR_MS, deaths=2 + i % 3)
    out = db.gpi(since_ts=_NOW - 2 * _HOUR_MS + 1)
    assert out["window_n"] == 2
    assert out["n_games"] == 20
    assert out["confidence"] == "low"


def test_since_window_of_min_games_is_high_confidence():
    db = _Db()
    for i in range(20):
        db.add(ts=_NOW - i * _HOUR_MS)
    out = db.gpi(since_ts=_NOW - player_gpi.MIN_GAMES * _HOUR_MS + 1)
    assert out["window_n"] == player_gpi.MIN_GAMES
    assert out["confidence"] == "high"


def test_empty_since_window_is_low_confidence():
    db = _Db()
    for i in range(12):
        db.add(ts=_NOW - (i + 10) * _HOUR_MS)
    out = db.gpi(since_ts=_NOW)
    assert out["window_n"] == 0
    assert out["confidence"] == "low"


def test_count_window_confidence_unchanged():
    db = _Db()
    for _ in range(30):
        db.add()
    assert db.gpi(window=5)["confidence"] == "low"
    assert db.gpi(window=10)["confidence"] == "high"
    assert db.gpi(window=40)["confidence"] == "high"


# ---------------------------------------------------------------- S144-T-118

def test_flat_profile_names_no_strongest_no_weakest_no_tip():
    db = _Db()
    for _ in range(12):
        db.add()
    out = db.gpi(window=12)
    assert out["confidence"] == "high"
    assert out["strongest_axis"] is None
    assert out["weakest_axis"] is None
    assert out["tip"] is None


def _two_way_tie_db(top_tie: bool) -> _Db:
    db = _Db()
    # Older 20: low dmg + low cs + HIGH vision; recent 10: high dmg + high cs +
    # LOW vision. Gold / obj / deaths flat -> those three axes score 50.
    for _ in range(20):
        db.add(dmg=9000 if top_tie else 27000, cs=120 if top_tie else 240,
               vis=60 if top_tie else 10)
    for _ in range(10):
        db.add(dmg=27000 if top_tie else 9000, cs=240 if top_tie else 120,
               vis=2 if top_tie else 60)
    return db


def test_two_axes_tied_at_the_top_name_no_strongest():
    out = _two_way_tie_db(top_tie=True).gpi(window=10)
    by = {a["key"]: a["score"] for a in out["axes"]}
    assert by["aggression"] == by["farming"] > by["vision"]
    assert out["strongest_axis"] is None
    # The bottom is unique, so the weakest call-out and its tip stand.
    assert out["weakest_axis"] == "vision"
    assert out["tip"] == player_gpi._AXIS_TIPS["vision"]


def test_two_axes_tied_at_the_bottom_name_no_weakest_and_no_tip():
    out = _two_way_tie_db(top_tie=False).gpi(window=10)
    by = {a["key"]: a["score"] for a in out["axes"]}
    assert by["aggression"] == by["farming"] < by["vision"]
    assert out["weakest_axis"] is None
    assert out["tip"] is None
    assert out["strongest_axis"] == "vision"


# --------------------------------------------------------------- S144-T-1439

@pytest.mark.parametrize("field,value", [
    ("dmg", "not-a-number"),
    ("cs", float("inf")),
    ("deaths", b"\x00"),
    ("dur_s", "1800s"),       # text passes the SQL >= 300 floor (TEXT > INTEGER)
])
def test_unusable_stat_cell_drops_that_game_not_the_profile(field, value, caplog):
    db = _Db()
    for _ in range(12):
        db.add()
    db.add(**{field: value})
    with caplog.at_level(logging.WARNING, logger="core.player_gpi"):
        out = db.gpi(window=20)
    assert out["ok"] is True
    assert out["n_games"] == 12
    assert out["window_n"] == 12
    assert any("skipped 1" in r.getMessage() for r in caplog.records)


def test_junk_timestamp_never_raises_under_since_filter():
    db = _Db()
    for i in range(12):
        db.add(ts=_NOW - i * _HOUR_MS)
    db.add(ts="yesterday")
    out = db.gpi(since_ts=_NOW - 3 * _HOUR_MS + 1)
    assert out["n_games"] == 13
    assert out["window_n"] == 3


def test_null_stat_cells_still_count_as_zero():
    # Characterization: an unset (NULL) stat is a zero, not a dropped game.
    db = _Db()
    for _ in range(11):
        db.add()
    db.add(dmg=None, vis=None)
    assert db.gpi()["n_games"] == 12


# --------------------------------------------------------------- S144-T-1440

@pytest.mark.parametrize("value", ["maybe", 2, -1, 0.5])
def test_junk_win_reads_unknown(value):
    db = _Db()
    for _ in range(12):
        db.add(win=0)
    for _ in range(5):
        db.add(win=value)
    out = db.gpi(window=20)
    assert out["n_games"] == 17
    assert out["reference"] is None         # no real wins at all
    assert out["win_streak"] == {"kind": "loss", "n": 12}
    assert out["win_rate"] == 0.0           # 0 of 12 resolved


# --------------------------------------------------------------- S144-T-1441

def test_reference_excludes_early_surrender_remake_win():
    db = _Db(surrender_col=True)
    for _ in range(10):
        db.add(win=0)
    for _ in range(4):
        db.add(win=1)
    # A remake past the 300 s duration floor, flagged by Match-V5.
    db.add(win=1, dur_s=320, surrender=1)
    out = db.gpi(window=20)
    assert out["n_games"] == 15
    assert out["reference"] is None         # 4 resolved wins < MIN_REFERENCE_GAMES


def test_reference_counts_resolved_wins():
    db = _Db(surrender_col=True)
    for _ in range(10):
        db.add(win=0)
    for _ in range(5):
        db.add(win=1)
    out = db.gpi(window=20)
    assert out["reference"]["n"] == 5


# --------------------------------------------------------------- S144-T-1442

def test_list_champions_skips_non_integer_champion_id():
    db = _Db()
    for _ in range(3):
        db.add(champ=22)
    db.add(champ="Ahri")
    db.add(champ=1.5)
    assert player_gpi.list_champions("sr", conn=db.conn) == [
        {"champion_id": 22, "n_games": 3}]


def test_module_stays_ascii_lf():
    raw = Path(player_gpi.__file__).read_bytes()
    assert raw.decode("ascii")
    assert b"\r\n" not in raw
