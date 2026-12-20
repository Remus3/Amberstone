# arch: dated League ranked seasons (the History season tabs) | section=core | frozen=no
"""When each League ranked season starts and ends (S144-R-236).

Pure data plus one lookup, stdlib only, no I/O. Reader: dashboard/builders.py
`_build_history`, for the History scopes `season` and `prior_season`.

Riot states every time in LOCAL SERVER TIME. data/match_history.db stores the
machine's local time, so both are compared as plain text in one format,
"YYYY-MM-DD HH:MM:SS", with no time-zone conversion.

A season's window runs from its start up to, not including, the start of the
next one, so a game played between two seasons counts for the one that just
ended. `end` is for the record only and bounds nothing.

ADDING A SEASON: append one row when a patch note states its start. Do not
guess a date and do not derive one from the patch number. Until then the last
row stays the current season. 2027 Season 1 is missing on purpose: the 26.24
notes give no date for it.

SOURCES (official patch notes, under
https://www.leagueoflegends.com/en-us/news/game-updates/, re-read 2026-12-19):
  26.1   patch-26-1-notes: Season 1 starts 2026-01-08 at 12:00:00.
  26.8   league-of-legends-patch-26-8-notes: Season 1 ends April 28 at
         23:59:59, Season 2 starts April 29 at 12:00:00.
  26.14  league-of-legends-patch-26-14-notes: Season 2 ends July 28 at 23:59,
         Season 3 starts July 29 at noon (26.15 repeats the start).
  26.24  league-of-legends-patch-26-24-notes: Season 3 ends 2027-01-06 at
         23:59:00.
"""
from __future__ import annotations

from bisect import bisect_right
from dataclasses import dataclass


@dataclass(frozen=True)
class RankedSeason:
    """One ranked season; `end` is None while Riot has not given it."""

    name: str
    start: str
    end: str | None
    source: str


# Oldest first.
SEASONS: tuple[RankedSeason, ...] = (
    RankedSeason("2026 Season 1", "2026-01-08 12:00:00", "2026-04-28 23:59:59",
                 "Patch 26.1 and 26.8 notes"),
    RankedSeason("2026 Season 2", "2026-04-29 12:00:00", "2026-07-28 23:59:00",
                 "Patch 26.8 and 26.14 notes"),
    RankedSeason("2026 Season 3", "2026-07-29 12:00:00", "2027-01-06 23:59:00",
                 "Patch 26.14 and 26.24 notes"),
)


def season_window(now: str, back: int = 0) -> tuple[str, str | None] | None:
    """Return (start, next start) of the season `back` before the current one.

    `now` is a local "YYYY-MM-DD HH:MM:SS" stamp. The second value is None for
    the last season in the table. None means the table holds no such season.
    """
    starts = [s.start for s in SEASONS]
    i = bisect_right(starts, now) - 1 - back
    if i < 0:
        return None
    return starts[i], starts[i + 1] if i + 1 < len(starts) else None
