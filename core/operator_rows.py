"""The operator's own rows in ``rewind_history.db``, over every account.

One person's games are stored under several player ids: one per account, and
a new one for the same account whenever the API key changes. The most frequent
id is therefore one account under one key, and with a regular duo partner it
can be somebody else.

The authority is the seat the match writers record on each match
(``matches.tracked_champion_id`` + ``tracked_team_id``), which they take from
the configured account and which does not depend on the key. An id is the
operator's when it sits on that seat. A match in which the pair fits two seats
(a mirror pick, a sentinel value) names nobody.

A database with no such seat (an old import, a small fixture) falls back to
the most frequent id. Nothing is stored: a catch-up run can add an id. The ids
are join keys for this database only, never for an API call.
``core/operator_identity.py`` is another thing, the configured Riot IDs.
"""
from __future__ import annotations

import json
import sqlite3
from typing import NamedTuple


class OperatorRows(NamedTuple):
    """The ``participants`` rowids of a player, as the JSON list a query binds.

    Use it as ``p.rowid IN (SELECT value FROM json_each(?))``: the SQL text
    stays static however many ids or rows there are.
    """

    rowids_json: str


# One player id, or the operator over every account.
Player = str | OperatorRows


def _seat_marks(conn: sqlite3.Connection) -> dict:
    """Return ``match_id -> (champion_id, team_id)`` for each recorded seat."""
    matches = {r[1] for r in conn.execute("PRAGMA table_info(matches)")}
    seats = {r[1] for r in conn.execute("PRAGMA table_info(participants)")}
    if (not {"match_id", "tracked_champion_id", "tracked_team_id"} <= matches
            or not {"match_id", "champion_id", "team_id", "puuid"} <= seats):
        return {}
    return {r[0]: (r[1], r[2]) for r in conn.execute(
        "SELECT match_id, tracked_champion_id, tracked_team_id FROM matches "
        "WHERE tracked_champion_id IS NOT NULL AND tracked_team_id IS NOT NULL")}


def _on_seat(conn: sqlite3.Connection, match_id: str, mark: tuple) -> list[tuple]:
    """Return ``(rowid, puuid)`` of the rows that fit a recorded seat."""
    return conn.execute(
        "SELECT rowid, puuid FROM participants "
        "WHERE match_id = ? AND champion_id = ? AND team_id = ?",
        (match_id, *mark)).fetchall()


def _add_rows(conn: sqlite3.Connection, puuid: str, found: dict) -> None:
    for match_id, rowid in conn.execute(
            "SELECT match_id, rowid FROM participants WHERE puuid = ?", (puuid,)):
        found.setdefault(match_id, []).append(rowid)


def _tracked(conn: sqlite3.Connection) -> tuple[list[str], dict]:
    """Return the tracked ids, and one rowid per match that holds any of them.

    A seat is looked up only in a match that no id found so far played, so
    the cost is the operator's rows, not every row of every match. Where a
    match holds two operator rows (both accounts played, or a seat is stored
    twice) the tracked seat counts, else the row stored first. A seat stored
    without an id adds no id, but its game still counts.
    """
    marks = _seat_marks(conn)
    puuids: list[str] = []
    found: dict = {}
    unnamed: dict = {}
    for match_id, mark in marks.items():
        if match_id in found:
            continue
        seat = _on_seat(conn, match_id, mark)
        if len(seat) != 1:
            continue
        if not seat[0][1]:
            unnamed[match_id] = seat[0][0]
        else:
            puuids.append(seat[0][1])
            _add_rows(conn, seat[0][1], found)
    chosen = unnamed
    for match_id, rowids in found.items():
        chosen[match_id] = min(rowids)
        if len(rowids) > 1 and match_id in marks:
            on_seat = {r[0] for r in _on_seat(conn, match_id, marks[match_id])}
            chosen[match_id] = min(on_seat.intersection(rowids) or rowids)
    return puuids, chosen


def _most_frequent(conn: sqlite3.Connection) -> tuple[str, ...]:
    # ``puuid ASC`` keeps a COUNT(*) tie the same on every call.
    row = conn.execute(
        "SELECT puuid FROM participants "
        "WHERE puuid IS NOT NULL AND puuid != '' "
        "GROUP BY puuid ORDER BY COUNT(*) DESC, puuid ASC LIMIT 1").fetchone()
    return (row[0],) if row else ()


def tracked_puuids(conn: sqlite3.Connection) -> tuple[str, ...]:
    """Return every id on a tracked seat, sorted; empty when no seat is recorded."""
    return tuple(sorted(_tracked(conn)[0]))


def operator_puuids(conn: sqlite3.Connection) -> tuple[str, ...]:
    """Return the operator's ids: the tracked ones, else the most frequent id."""
    return tracked_puuids(conn) or _most_frequent(conn)


def operator_rows(conn: sqlite3.Connection) -> OperatorRows:
    """Return the operator's rows, one per match; see ``_tracked``."""
    chosen = _tracked(conn)[1]
    if not chosen:
        found: dict = {}
        for puuid in _most_frequent(conn):
            _add_rows(conn, puuid, found)
        chosen = {match_id: min(rowids) for match_id, rowids in found.items()}
    return OperatorRows(json.dumps(sorted(chosen.values())))


def rows_param(conn: sqlite3.Connection, player: Player) -> str:
    """Return the bound value for ``player``: the operator's or one id's rows."""
    if isinstance(player, OperatorRows):
        return player.rowids_json
    return json.dumps([r[0] for r in conn.execute(
        "SELECT rowid FROM participants WHERE puuid = ?", (player,))])


def operator_puuid_in_match(conn: sqlite3.Connection, match_id: str) -> str | None:
    """Return the operator's id in one match, None when no tracked id played it.

    There is no most-frequent fallback here: the caller shows a grade, and a
    stranger's grade is worse than none.
    """
    rowid = _tracked(conn)[1].get(match_id)
    if rowid is None:
        return None
    return conn.execute(
        "SELECT puuid FROM participants WHERE rowid = ?", (rowid,)).fetchone()[0] or None
