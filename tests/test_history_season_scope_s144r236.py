"""The History season tabs show ranked seasons, not rolling 90-day windows.

S144-R-236: dashboard/builders.py `_build_history` read the scope `season` as
the last 90 days and `prior_season` as the 90 days before that, so the tabs
"Whole Season" and "Prior Season" listed the wrong games (and the first one
could be empty while the season had games). The windows now come from the dated
table in core/ranked_seasons.py.

Rows are synthetic and the clock is fixed.
"""
import copy
import datetime as _dt
import re

import pytest

from dashboard import builders

FMT = "%Y-%m-%d %H:%M:%S"
DEC_19 = "2026-12-19 10:00:00"

S1_GAME = "2026-04-20 20:00:00"
S2_FIRST = "2026-05-01 20:00:00"
S2_LAST = "2026-07-28 20:00:00"
GAP_GAME = "2026-07-29 11:30:00"
S3_GAME = "2026-08-02 20:00:00"
STORE = (S3_GAME, GAP_GAME, S2_LAST, S2_FIRST, S1_GAME)


def _row(stamp):
    return {
        "timestamp": stamp, "mode": "SR", "champion": "Jinx", "grade": "A",
        "kda": "5/2/7", "duration_s": 1800, "kills": 5, "deaths": 2,
        "assists": 7, "label": "", "win": True, "result": "win",
        "game_mode": "CLASSIC",
    }


@pytest.fixture
def shown(monkeypatch):
    """Give a callable that lists the stamps one scope shows, newest first."""
    real = _dt.datetime
    monkeypatch.setattr(builders, "_ro_conn", lambda path: None)

    def _shown(scope, now, stamps=STORE):
        fixed = real.strptime(now, FMT)

        class _Frozen(real):
            @classmethod
            def now(cls, tz=None):
                del tz
                return fixed

        rows = [_row(s) for s in sorted(stamps, reverse=True)]
        with monkeypatch.context() as m:
            m.setattr(builders, "_load_match_rows",
                      lambda limit=None: copy.deepcopy(rows))
            m.setattr(_dt, "datetime", _Frozen)
            out = builders._build_history(scope)
        assert out["scope"] == scope
        return [r["timestamp"] for s in out["sessions"] for r in s["matches"]]

    return _shown


def test_whole_season_holds_a_game_older_than_90_days(shown):
    assert shown("season", DEC_19) == [S3_GAME]
    assert S3_GAME not in shown("prior_season", DEC_19)


def test_prior_season_is_the_season_before(shown):
    # The game between the two seasons belongs to the one that just ended.
    assert shown("prior_season", DEC_19) == [GAP_GAME, S2_LAST, S2_FIRST]


def test_a_game_older_than_the_prior_season_is_only_in_the_whole_db(shown):
    for scope in ("14d", "season", "prior_season"):
        assert S1_GAME not in shown(scope, DEC_19), scope
    assert S1_GAME in shown("all", DEC_19)


@pytest.mark.parametrize(("now", "current"), [
    ("2026-07-29 11:45:00", [GAP_GAME, S2_LAST, S2_FIRST]),
    ("2026-07-29 11:59:59", [GAP_GAME, S2_LAST, S2_FIRST]),
    ("2026-07-29 12:00:00", []),
])
def test_the_current_season_changes_at_its_start_time(shown, now, current):
    stamps = (GAP_GAME, S2_LAST, S2_FIRST, S1_GAME)
    assert shown("season", now, stamps) == current
    prior = shown("prior_season", now, stamps)
    assert prior == ([S1_GAME] if current else [GAP_GAME, S2_LAST, S2_FIRST])


def test_a_game_at_the_start_second_is_in_the_new_season(shown):
    start = "2026-07-29 12:00:00"
    before = "2026-07-29 11:59:59"
    assert shown("season", DEC_19, (start, before)) == [start]
    assert shown("prior_season", DEC_19, (start, before)) == [before]


def _plus(stamp, **delta):
    return (_dt.datetime.strptime(stamp, FMT) + _dt.timedelta(**delta)).strftime(FMT)


def test_the_last_known_season_stays_when_no_later_one_is_listed(shown):
    # Aimed at whatever row is last in the REAL table, so a new season row
    # re-aims it instead of reddening it (s201 made a name pin fail here; the
    # s202 hand-off asked to re-point it). Every expected list is non-empty,
    # so an empty store or an empty table cannot pass.
    from core import ranked_seasons as rs

    assert rs.SEASONS, "the season table is empty"
    last = rs.SEASONS[-1]
    assert last.end, "the last season has no end: pick `now` from its start"
    before = _plus(last.start, seconds=-1)
    first = last.start
    late = _plus(last.end, hours=-2)
    after_end = _plus(last.end, hours=3)
    now = _plus(last.end, hours=9)
    stamps = (after_end, late, first, before)
    # `end` bounds nothing: past it, with no later row, the scope stays put.
    assert shown("season", now, stamps) == [after_end, late, first]
    assert before not in shown("season", now, stamps)


def test_the_next_season_takes_over_and_the_last_becomes_prior(shown, monkeypatch):
    # Today the real table ends at 2026 Season 3, so the row added here is
    # Season 4 (2027 Season 1). It is SYNTHETIC and lives in this test only:
    # Riot has not dated it (core/ranked_seasons.py), and its start is derived
    # from the last real row, so a new real row re-aims the test by itself.
    from core import ranked_seasons as rs

    assert len(rs.SEASONS) >= 2, "needs a season before the last one"
    prev, last = rs.SEASONS[-2], rs.SEASONS[-1]
    assert last.end, "the last season has no end to place the next one after"
    next_start = _plus(last.end, days=1, hours=12)
    monkeypatch.setattr(rs, "SEASONS", (
        *rs.SEASONS, rs.RankedSeason("next season (test row)", next_start, None, "Patch test row")))
    prev_game = _plus(prev.start, days=1)
    last_game = _plus(last.start, days=1)
    in_gap = _plus(last.end, hours=6)  # after the last season's end, before the next
    next_game = _plus(next_start, days=1)
    stamps = (next_game, in_gap, last_game, prev_game)
    now = _plus(next_start, days=12)
    assert shown("season", now, stamps) == [next_game]
    # The gap game belongs to the season that just ended.
    assert shown("prior_season", now, stamps) == [in_gap, last_game]
    # One second before the next season starts, the last one is still current.
    edge = _plus(next_start, seconds=-1)
    assert shown("season", edge, stamps[1:]) == [in_gap, last_game]
    assert shown("prior_season", edge, stamps[1:]) == [prev_game]


def test_no_season_has_begun_or_none_comes_before(shown):
    stamps = ("2026-02-01 20:00:00", "2026-01-02 20:00:00")
    now = "2026-03-01 10:00:00"
    assert shown("season", now, stamps) == ["2026-02-01 20:00:00"]
    # The table starts with 2026 Season 1: no earlier season is guessed.
    assert shown("prior_season", now, stamps) == []
    assert shown("season", "2026-01-05 10:00:00", stamps[1:]) == []
    assert shown("prior_season", "2026-01-05 10:00:00", stamps[1:]) == []


def test_the_lookup_gives_none_outside_the_table():
    from core import ranked_seasons as rs

    first = rs.SEASONS[0].start
    assert rs.season_window(first) == (first, rs.SEASONS[1].start)
    assert rs.season_window(first, 1) is None
    assert rs.season_window("2026-01-08 11:59:59") is None
    assert rs.season_window("2026-01-08 11:59:59", 1) is None


def test_14d_and_all_are_unchanged(shown):
    stamps = ("2026-12-18 20:00:00", "2026-12-05 10:00:00",
              "2026-12-05 09:59:59", *STORE)
    assert shown("14d", DEC_19, stamps) == list(stamps[:2])
    assert shown("all", DEC_19, stamps) == list(stamps)


def test_the_season_table_is_ordered_sourced_and_has_no_overlap():
    from core import ranked_seasons as rs

    stamp = re.compile(r"\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}")
    assert rs.SEASONS
    for s in rs.SEASONS:
        assert s.name.strip(), s
        assert s.source.startswith("Patch "), s
        # The store compares text, so the text must be a real, padded stamp.
        for text in (s.start, *([s.end] if s.end else [])):
            assert stamp.fullmatch(text), s
            _dt.datetime.strptime(text, FMT)
        assert s.end is None or s.start < s.end, s
    for older, newer in zip(rs.SEASONS, rs.SEASONS[1:]):
        assert older.end, older
        assert older.end < newer.start, (older, newer)
    assert len({s.name for s in rs.SEASONS}) == len(rs.SEASONS)


def test_the_2026_seasons_are_the_dates_riot_published():
    from core import ranked_seasons as rs

    got = [(s.name, s.start, s.end) for s in rs.SEASONS if s.name.startswith("2026 ")]
    assert got == [
        ("2026 Season 1", "2026-01-08 12:00:00", "2026-04-28 23:59:59"),
        ("2026 Season 2", "2026-04-29 12:00:00", "2026-07-28 23:59:00"),
        ("2026 Season 3", "2026-07-29 12:00:00", "2027-01-06 23:59:00"),
    ]
