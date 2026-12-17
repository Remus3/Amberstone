"""win_reconcile hardening, true-audit lane s144 cycle 564 (S144-T-2242, S144-T-2243).

``agents/agent2_backend/win_reconcile.py`` copies the authoritative WIN /
LOSS from ``data/postgame_stats.db`` into live-phase3 mode-DB rows. The
supervisor runs ``reconcile_all`` first in its post-game auto-analyze, inside
one try, so anything it raises also skips ``analyze_all``, the cold-streak
detector, the insight detector and the advisory sweeper.

S144-T-2242: a live row whose ``ended_at`` parses but sits at the edge of the
datetime range (year 1 or 9999) made the window arithmetic raise
OverflowError. ``reconcile_mode`` only caught ``sqlite3.Error``, so the
error escaped ``reconcile_all`` on every post-game idle (the row is never
patched, so it is read again next time), and every mode after it in the
table went unreconciled too. Such a row is now an unparseable ``ended_at``.

S144-T-2243: ambiguity only compared the closest candidate with the second
closest, so a third in-window candidate within 5 s of the closest with the
OPPOSITE result was ignored and the closest result was written as if certain.
Every candidate within 5 s of the closest now counts.
"""
from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta, timezone
from typing import TYPE_CHECKING

import pytest

import agents.agent2_backend.win_reconcile as wr
from agents.agent2_backend.db_schema import SCHEMA_STATEMENTS
from lcu.lcu_postgame_collector import _MODES_SQL

if TYPE_CHECKING:
    from pathlib import Path

_ENDED = datetime(2026, 4, 22, 16, 0, tzinfo=timezone.utc)


def _make_db(path: Path, statements) -> None:
    conn = sqlite3.connect(path)
    try:
        for stmt in statements:
            conn.executescript(stmt)
        conn.commit()
    finally:
        conn.close()


_SEQ = {"n": 0}


def _add_postgame(
    pg: Path, champion: str, captured: datetime, result: str,
    *, mode: str = "ARAM",
) -> None:
    _SEQ["n"] += 1
    mid = f"SYN-2242-{_SEQ['n']}"
    tbl = mode.lower()
    cap = captured.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    conn = sqlite3.connect(pg)
    try:
        conn.execute(
            f"INSERT INTO {tbl}_matches (match_id, game_mode, captured_at)"
            " VALUES (?, ?, ?)",
            (mid, mode, cap),
        )
        conn.execute(
            f"INSERT INTO {tbl}_player_stats (match_id, game_mode,"
            " champion_name, team_result, is_local_player)"
            " VALUES (?, ?, ?, ?, 1)",
            (mid, mode, champion, result),
        )
        conn.commit()
    finally:
        conn.close()


def _add_live(db: Path, champion: str, ended_at: str) -> int:
    conn = sqlite3.connect(db)
    try:
        cur = conn.execute(
            "INSERT INTO matches (started_at, ended_at, champion,"
            " ally_champions, enemy_champions, duration_sec, win, source)"
            " VALUES ('2026-04-22T15:40:00+00:00', ?, ?, '[]', '[]', 1200,"
            " NULL, 'live-phase3')",
            (ended_at, champion),
        )
        conn.commit()
        return int(cur.lastrowid)
    finally:
        conn.close()


def _win(db: Path, mid: int):
    conn = sqlite3.connect(db)
    try:
        return conn.execute(
            "SELECT win FROM matches WHERE match_id = ?", (mid,)
        ).fetchone()[0]
    finally:
        conn.close()


@pytest.fixture
def dbs(tmp_path: Path, monkeypatch) -> dict:
    mode_dir = tmp_path / "db"
    mode_dir.mkdir()
    aram = mode_dir / "aram.db"
    arena = mode_dir / "arena.db"
    _make_db(aram, SCHEMA_STATEMENTS)
    _make_db(arena, SCHEMA_STATEMENTS)
    pg = tmp_path / "postgame_stats.db"
    _make_db(pg, _MODES_SQL.values())
    monkeypatch.setattr(wr, "MODE_DB_DIR", mode_dir)
    monkeypatch.setattr(wr, "POSTGAME_DB", pg)
    return {"aram": aram, "arena": arena, "pg": pg}


# -- S144-T-2242: an edge-of-range ended_at never raises -------------------

_EDGE_ENDED = [
    "0001-01-01T00:00:00",
    "9999-12-31T23:59:59",
    "0001-01-01T00:30:00+01:00",
    "9999-12-31T23:00:00-05:00",
    "1999-12-31T23:59:59+00:00",
    "9001-01-01T00:00:00+00:00",
]


@pytest.mark.parametrize("ended", _EDGE_ENDED)
def test_edge_of_range_ended_at_is_skipped_not_raised(dbs: dict, ended: str) -> None:
    mid = _add_live(dbs["aram"], "Ahri", ended)
    out = wr.reconcile_mode("aram")
    assert out["skipped_bad_ended_at"] == 1, out
    assert out["patched"] == 0, out
    assert "error" not in out, out
    assert _win(dbs["aram"], mid) is None


@pytest.mark.parametrize("ended", ["0001-01-01T00:00:00", "9999-12-31T23:59:59"])
def test_edge_row_does_not_block_its_own_mode_or_later_modes(
    dbs: dict, ended: str,
) -> None:
    """The junk row sits beside a good row in aram, and arena comes after
    aram in the mode table: both good rows are still patched."""
    _add_live(dbs["aram"], "Ahri", ended)
    good_aram = _add_live(dbs["aram"], "Lux", _ENDED.isoformat())
    good_arena = _add_live(dbs["arena"], "Garen", _ENDED.isoformat())
    _add_postgame(dbs["pg"], "Lux", _ENDED + timedelta(seconds=20), "WIN")
    _add_postgame(
        dbs["pg"], "Garen", _ENDED + timedelta(seconds=25), "LOSS", mode="ARENA",
    )
    out = wr.reconcile_all()
    assert out["aram"]["patched"] == 1, out["aram"]
    assert out["aram"]["skipped_bad_ended_at"] == 1, out["aram"]
    assert out["arena"]["patched"] == 1, out["arena"]
    assert _win(dbs["aram"], good_aram) == 1
    assert _win(dbs["arena"], good_arena) == 0


@pytest.mark.parametrize("ts", _EDGE_ENDED)
def test_parse_iso_refuses_out_of_band_years(ts: str) -> None:
    assert wr._parse_iso(ts) is None


@pytest.mark.parametrize(
    ("ts", "want"),
    [
        ("2000-01-01T00:00:00", datetime(2000, 1, 1, tzinfo=timezone.utc)),
        ("2026-04-22T16:00:00Z", _ENDED),
        ("2026-04-22T18:00:00+02:00", _ENDED),
        ("9000-06-01T00:00:00+00:00", datetime(9000, 6, 1, tzinfo=timezone.utc)),
    ],
)
def test_parse_iso_keeps_in_band_values(ts: str, want: datetime) -> None:
    assert wr._parse_iso(ts) == want


def test_lookup_with_an_edge_datetime_returns_a_reason_not_raises(dbs: dict) -> None:
    """The lookup is a module-level helper; a direct caller handing it an
    edge datetime gets a reason, not an OverflowError."""
    conn = sqlite3.connect(dbs["pg"])
    try:
        for edge in (
            datetime(1, 1, 1, tzinfo=timezone.utc),
            datetime(9999, 12, 31, 23, 59, 59, tzinfo=timezone.utc),
            datetime(1, 1, 1),
        ):
            win, reason = wr._lookup_postgame_result(
                conn, "aram_player_stats", "Ahri", edge, 600,
            )
            assert win is None
            assert reason == "ended_at out of range"
    finally:
        conn.close()


# -- S144-T-2243: every close candidate counts for ambiguity ----------------

def test_third_close_candidate_with_opposite_result_is_ambiguous(dbs: dict) -> None:
    mid = _add_live(dbs["aram"], "Ahri", _ENDED.isoformat())
    _add_postgame(dbs["pg"], "Ahri", _ENDED, "WIN")
    _add_postgame(dbs["pg"], "Ahri", _ENDED + timedelta(seconds=2), "WIN")
    _add_postgame(dbs["pg"], "Ahri", _ENDED + timedelta(seconds=4), "LOSS")
    out = wr.reconcile_mode("aram")
    assert out["skipped_ambig"] == 1, out
    assert out["patched"] == 0, out
    assert _win(dbs["aram"], mid) is None


def test_far_candidate_with_opposite_result_does_not_block(dbs: dict) -> None:
    """A candidate 5 s or more behind the closest is not a tie."""
    mid = _add_live(dbs["aram"], "Ahri", _ENDED.isoformat())
    _add_postgame(dbs["pg"], "Ahri", _ENDED, "WIN")
    _add_postgame(dbs["pg"], "Ahri", _ENDED + timedelta(seconds=2), "WIN")
    _add_postgame(dbs["pg"], "Ahri", _ENDED + timedelta(seconds=5), "LOSS")
    out = wr.reconcile_mode("aram")
    assert out["patched"] == 1, out
    assert _win(dbs["aram"], mid) == 1


def test_close_candidates_with_the_same_result_still_match(dbs: dict) -> None:
    mid = _add_live(dbs["aram"], "Ahri", _ENDED.isoformat())
    for sec in (0, 1, 3):
        _add_postgame(dbs["pg"], "Ahri", _ENDED + timedelta(seconds=sec), "LOSS")
    out = wr.reconcile_mode("aram")
    assert out["patched"] == 1, out
    assert _win(dbs["aram"], mid) == 0


def test_module_doc_states_the_closest_candidate_rule() -> None:
    """The header used to claim any multi-candidate window is skipped; the
    code picks the closest unless a close candidate disagrees."""
    doc = " ".join((wr.__doc__ or "").split())
    assert "if multiple postgame rows are in-window, skip rather than guess" not in doc
    assert "within 5 s of the closest carries a different result" in doc


def test_result_case_and_padding_are_normalised_before_compare_and_map(dbs: dict) -> None:
    """A padded or lower-case result still maps (HEAD did this for the
    closest only), and two close candidates that differ only in case are
    the same result, not a tie."""
    mid = _add_live(dbs["aram"], "Ahri", _ENDED.isoformat())
    _add_postgame(dbs["pg"], "Ahri", _ENDED, " win")
    _add_postgame(dbs["pg"], "Ahri", _ENDED + timedelta(seconds=2), "WIN")
    out = wr.reconcile_mode("aram")
    assert out["skipped_ambig"] == 0, out
    assert out["patched"] == 1, out
    assert _win(dbs["aram"], mid) == 1
