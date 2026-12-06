"""True-audit (s144 lane 8, cycle 362) of ``coaches/adaptation_hint_session.py``.

Second pass over the module behind the supervisor's ``GET /api/session`` /
``GET /api/session-games`` and the ``--session`` / ``--games`` CLI (the first
pass, cycle 139, is ``tests/test_adaptation_hint_session_true_audit_s144.py``).
Each finding below was measured red on the old file:

* S144-T-1135 ``since`` was string-compared with ``started_at``.
  ``_parse_since`` (and the default ``_start_of_today_iso``) returns a LOCAL
  offset stamp ("...-06:00" on this box) while every stored stamp is
  "+00:00", so for a negative offset the previous evening's games (the
  offset's hours before local midnight) counted as "today", and for a
  positive offset the first hours of today dropped. Rows are now windowed by
  their UTC instant (the rule ``coaches/adaptation_hint_temporal.py``
  ``_window`` already follows): a naive stamp is UTC, a naive ``since`` is
  local wall-clock, a ``since`` or stamp that does not parse admits nothing.
* S144-T-1136 results ignored RM-610: a remake (1-299 s) was a game, a win or
  a loss and a KDA sample in ``session_summary``, and read as W / L in the
  timeline; a text result the classifier reads ("win") was unknown. Results
  now go through ``core.resolved_wr.classify``: a remake leaves every summary
  count, and the timeline keeps listing it (as ``resolved_wr`` asks of a
  list) with ``win`` None and a new trailing ``result`` badge
  ("win" / "loss" / "remake" / "unknown").
* S144-T-1137 the timeline was sorted by the started_at STRING, so mixed
  offsets put games out of order and ``limit`` kept the wrong tail; a junk
  TEXT stamp ("zzz" sorts above every digit) passed the ``>=`` filter and
  showed in today's session. The sort is by instant now and a stamp that
  does not parse is not a session row.
* S144-T-1138 a mode DB that vanished between ``_db``'s exists() check and
  the plain ``sqlite3.connect`` was re-created as an empty file; the DB now
  opens as a URI ``mode=rw`` (never create), through the temporal module's
  opener.
"""
from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta, timezone
from typing import TYPE_CHECKING

import pytest

if TYPE_CHECKING:
    from pathlib import Path

MODES = ("aram", "sr_ranked")


@pytest.fixture
def env(tmp_path: Path, monkeypatch):
    import agents.agent2_backend.db_schema as dbs
    from coaches import adaptation_hint
    monkeypatch.setattr(dbs, "DB_DIR", tmp_path)
    monkeypatch.setattr(adaptation_hint, "DB_DIR", tmp_path)
    for mode in MODES:
        dbs.init_mode(mode)
    return tmp_path


def _insert(db: Path, champ, win, started_at, duration=1200,
            k=5, d=2, a=7) -> None:
    conn = sqlite3.connect(db)
    try:
        conn.execute(
            """INSERT INTO matches
               (started_at, champion, ally_champions, enemy_champions,
                duration_sec, win, source, kills, deaths, assists)
               VALUES (?, ?, '[]', '[]', ?, ?, 'live-phase3', ?, ?, ?)""",
            (started_at, champ, duration, win, k, d, a),
        )
        conn.commit()
    finally:
        conn.close()


def _summary(since):
    from coaches.adaptation_hint import session_summary
    return session_summary(since)


def _games(since, limit=None):
    from coaches.adaptation_hint import session_games
    return session_games(since, limit=limit)


# -- S144-T-1135 since windows by instant ------------------------------

OFFSET_SINCE = "2026-06-01T00:00:00-06:00"     # = 2026-06-01T06:00Z


def test_t1135_offset_since_drops_the_previous_evening(env):
    _insert(env / "aram.db", "Evening", 1, "2026-06-01T03:00:00+00:00")
    _insert(env / "aram.db", "Morning", 0, "2026-06-01T07:00:00+00:00")
    data = _summary(OFFSET_SINCE)
    assert data["games"] == 1
    assert [c["champion"] for c in data["champions"]] == ["Morning"]
    assert data["since"] == OFFSET_SINCE
    assert [r["champion"] for r in _games(OFFSET_SINCE)] == ["Morning"]


def test_t1135_positive_offset_since_keeps_the_first_hours(env):
    # 2026-06-01T00:00+05:00 = 2026-05-31T19:00Z: a 20:00Z game is inside.
    _insert(env / "aram.db", "Early", 1, "2026-05-31T20:00:00+00:00")
    since = "2026-06-01T00:00:00+05:00"
    assert _summary(since)["games"] == 1
    assert [r["champion"] for r in _games(since)] == ["Early"]


def test_t1135_naive_started_at_is_utc(env):
    _insert(env / "aram.db", "Naive", 1, "2026-06-01T05:00:00")
    assert _summary("2026-06-01T04:00:00+00:00")["games"] == 1
    assert _summary("2026-06-01T06:00:00+00:00")["games"] == 0


def test_t1135_naive_since_is_local_wall_clock(env):
    local_now = datetime.now().astimezone()
    inside = (local_now - timedelta(hours=1)).astimezone(timezone.utc)
    outside = (local_now - timedelta(hours=3)).astimezone(timezone.utc)
    _insert(env / "aram.db", "In", 1, inside.isoformat())
    _insert(env / "aram.db", "Out", 1, outside.isoformat())
    naive_since = (local_now - timedelta(hours=2)).replace(tzinfo=None)
    data = _summary(naive_since.isoformat())
    assert [c["champion"] for c in data["champions"]] == ["In"]
    assert [r["champion"] for r in _games(naive_since.isoformat())] == ["In"]


@pytest.mark.parametrize("since", ["garbage", "2026-13-45T00:00:00+00:00"])
def test_t1135_unparseable_since_admits_no_game(env, since):
    _insert(env / "aram.db", "Ahri", 1, "2026-06-01T07:00:00+00:00")
    assert _summary(since)["games"] == 0
    assert _games(since) == []


def test_t1135_default_since_is_today_by_instant(env, monkeypatch):
    import coaches.adaptation_hint_session as s
    monkeypatch.setattr(s, "_start_of_today_iso", lambda: OFFSET_SINCE)
    _insert(env / "aram.db", "Evening", 1, "2026-06-01T03:00:00+00:00")
    _insert(env / "aram.db", "Morning", 1, "2026-06-01T07:00:00+00:00")
    assert _summary(None)["games"] == 1
    assert [r["champion"] for r in _games(None)] == ["Morning"]


# -- S144-T-1136 RM-610 results ----------------------------------------

def test_t1136_remake_leaves_every_summary_count(env):
    t = "2026-06-01T07:00:00+00:00"
    _insert(env / "aram.db", "Ahri", 1, t, duration=1500, k=10, d=2, a=10)
    _insert(env / "aram.db", "Remade", 1, t, duration=200, k=0, d=9, a=0)
    _insert(env / "aram.db", "Ahri", 0, t, duration=299, k=0, d=9, a=0)
    data = _summary(OFFSET_SINCE)
    assert data["games"] == 1
    assert (data["wins"], data["losses"]) == (1, 0)
    assert data["win_rate"] == 1.0
    assert data["avg_kda"]["sample"] == 1
    assert data["avg_kda"]["ratio"] == 10.0
    assert data["per_mode"]["aram"]["games"] == 1
    assert data["per_mode"]["aram"]["kda_sample"] == 1
    assert [c["champion"] for c in data["champions"]] == ["Ahri"]
    assert data["champions"][0]["games"] == 1


def test_t1136_three_hundred_seconds_is_a_game(env):
    _insert(env / "aram.db", "Ahri", 0, "2026-06-01T07:00:00+00:00",
            duration=300)
    data = _summary(OFFSET_SINCE)
    assert (data["games"], data["losses"]) == (1, 1)


def test_t1136_timeline_badges_a_remake(env):
    _insert(env / "aram.db", "Remade", 1, "2026-06-01T07:00:00+00:00",
            duration=200)
    _insert(env / "aram.db", "Ahri", 0, "2026-06-01T08:00:00+00:00")
    _insert(env / "aram.db", "Lux", None, "2026-06-01T09:00:00+00:00")
    _insert(env / "aram.db", "Jinx", 1, "2026-06-01T10:00:00+00:00")
    rows = _games(OFFSET_SINCE)
    assert [(r["champion"], r["win"], r["result"]) for r in rows] == [
        ("Remade", None, "remake"), ("Ahri", 0, "loss"),
        ("Lux", None, "unknown"), ("Jinx", 1, "win")]
    assert rows[0]["duration_sec"] == 200
    assert list(rows[0])[-1] == "result"


def test_t1136_text_result_reads_through_the_classifier(env):
    # INTEGER affinity keeps "win" as TEXT; RM-610 reads it as a win.
    _insert(env / "aram.db", "Ahri", "win", "2026-06-01T07:00:00+00:00")
    data = _summary(OFFSET_SINCE)
    assert (data["games"], data["wins"]) == (1, 1)
    assert _games(OFFSET_SINCE)[0]["win"] == 1


def test_t1136_junk_result_is_a_game_but_no_record(env):
    _insert(env / "aram.db", "Ahri", "maybe", "2026-06-01T07:00:00+00:00")
    data = _summary(OFFSET_SINCE)
    assert (data["games"], data["wins"], data["losses"]) == (1, 0, 0)
    assert data["win_rate"] is None
    row = _games(OFFSET_SINCE)[0]
    assert (row["win"], row["result"]) == (None, "unknown")


# -- S144-T-1137 timeline order by instant -----------------------------

def test_t1137_mixed_offsets_sort_by_instant(env):
    _insert(env / "aram.db", "A", 1, "2026-06-01T10:00:00+00:00")
    # 05:30-06:00 = 11:30Z, later than A although its text sorts first.
    _insert(env / "sr_ranked.db", "B", 1, "2026-06-01T05:30:00-06:00")
    since = "2026-06-01T00:00:00+00:00"
    assert [r["champion"] for r in _games(since)] == ["A", "B"]
    assert [r["champion"] for r in _games(since, limit=1)] == ["B"]
    assert _games(since)[1]["started_at"] == "2026-06-01T05:30:00-06:00"


def test_t1137_unparseable_stamp_is_not_a_session_row(env):
    _insert(env / "aram.db", "Junk", 1, "zzz")
    _insert(env / "aram.db", "Ahri", 1, "2026-06-01T07:00:00+00:00")
    assert [r["champion"] for r in _games(OFFSET_SINCE)] == ["Ahri"]
    assert _summary(OFFSET_SINCE)["games"] == 1


# -- S144-T-1138 a vanished DB is never re-created ---------------------

@pytest.mark.parametrize("fn", ["summary", "games"])
def test_t1138_vanished_db_is_not_created(env, monkeypatch, fn):
    import coaches.adaptation_hint_session as s
    gone = env / "gone.db"
    monkeypatch.setattr(s, "_db", lambda mode: gone)
    out = (_summary if fn == "summary" else _games)(OFFSET_SINCE)
    assert not gone.exists()
    if fn == "summary":
        assert out["games"] == 0
    else:
        assert out == []
