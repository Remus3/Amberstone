"""True-audit (s144 lane 8, cycle 589) of ``coaches/_adaptation_common.py``.

The module is the shared foundation of every ``coaches.adaptation_hint``
read: ``_db`` resolves a mode's SQLite file for the champion hint, the
leaderboard, the session views and the clock analyses, and
``_start_of_today_iso`` is the default ``since`` of ``session_summary`` /
``session_games`` (``GET /api/session``, ``/api/session-games``) and the
CLI's ``--since today``.

Findings pinned here, each measured on the pre-audit file:

* S144-T-2375 ``_start_of_today_iso`` returned local midnight stamped
  with the LOCAL offset ("2026-12-04T00:00:00-06:00" on this box) while
  every stored ``started_at`` is "+00:00" (``game_ingest``
  ``_parse_iso_or_now``), and the session reads string-compare
  ``started_at >= ?``. So "today" admitted every game from 18:00 local
  yesterday onward on a UTC-6 box (and a UTC+ box dropped early-today
  games). It now returns the UTC instant of local midnight in the stored
  "+00:00" form, so the string compare and an instant compare agree.
* S144-T-2376 the offset came from NOW, not from midnight, so on a DST
  change day the boundary was one hour off as an instant. Midnight is now
  built on the wall clock and given the offset in force AT midnight.
* S144-T-2377 ``_db`` documents "it never raises", but a facade
  ``DB_DIR`` patched to a ``str`` (or to anything not a Path) raised
  TypeError at ``base / "<mode>.db"`` out of every caller. A str or
  os.PathLike now resolves; anything else is "no DB".
* S144-T-2378 ``_db`` used ``exists()``, so a DIRECTORY named
  ``<mode>.db`` was handed to ``sqlite3.connect`` and every read logged a
  failure instead of the documented "missing DB returns empty". Only a
  regular file is a DB now.
"""
from __future__ import annotations

import os
import sqlite3
import sys
from datetime import datetime, timedelta, timezone, tzinfo
from pathlib import Path

import pytest

from coaches import _adaptation_common as common


# -- a deterministic DST zone (no tzdata on this box) -------------------------
class _CentralUS(tzinfo):
    """US Central for 2026 only: CDT from 2026-03-08 02:00 to 2026-11-01 02:00."""

    _start = datetime(2026, 3, 8, 2)
    _end = datetime(2026, 11, 1, 2)

    def utcoffset(self, dt):
        naive = dt.replace(tzinfo=None)
        if self._start <= naive < self._end:
            return timedelta(hours=-5)
        return timedelta(hours=-6)

    def dst(self, dt):
        return self.utcoffset(dt) - timedelta(hours=-6)

    def tzname(self, dt):
        return "CDT" if self.dst(dt) else "CST"


def _local_midnight_utc() -> datetime:
    midnight = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
    return midnight.astimezone().astimezone(timezone.utc)


# -- S144-T-2375: the stored form ---------------------------------------------
def test_t2375_today_is_utc_stamped_like_the_stored_rows():
    out = common._start_of_today_iso()
    assert out.endswith("+00:00"), out
    assert datetime.fromisoformat(out) == _local_midnight_utc()


def test_t2375_today_string_compares_correctly_against_utc_rows():
    since = common._start_of_today_iso()
    midnight = _local_midnight_utc()
    before = (midnight - timedelta(minutes=1)).isoformat()
    after = (midnight + timedelta(minutes=1)).isoformat()
    after_us = (midnight + timedelta(microseconds=5)).isoformat()
    assert not before >= since
    assert after >= since
    assert after_us >= since
    assert midnight.isoformat() >= since


@pytest.fixture
def env(tmp_path: Path, monkeypatch):
    import agents.agent2_backend.db_schema as dbs
    from coaches import adaptation_hint
    monkeypatch.setattr(dbs, "DB_DIR", tmp_path)
    monkeypatch.setattr(adaptation_hint, "DB_DIR", tmp_path)
    dbs.init_mode("aram")
    return tmp_path


def _insert(db: Path, started_at: str, champion: str) -> None:
    conn = sqlite3.connect(db)
    try:
        conn.execute(
            """INSERT INTO matches
               (started_at, champion, ally_champions, enemy_champions,
                duration_sec, win, source, kills, deaths, assists)
               VALUES (?, ?, '[]', '[]', 1500, 1, 'test', 5, 2, 7)""",
            (started_at, champion),
        )
        conn.commit()
    finally:
        conn.close()


def test_t2375_session_today_excludes_last_night_and_keeps_this_morning(env):
    from coaches.adaptation_hint import session_games, session_summary

    midnight = _local_midnight_utc()
    if midnight + timedelta(minutes=30) > datetime.now(timezone.utc):
        pytest.skip("the first 30 minutes after local midnight")
    # Stored the way game_ingest stores: an aware UTC "+00:00" stamp.
    _insert(env / "aram.db", (midnight - timedelta(minutes=30)).isoformat(), "Yesterday")
    _insert(env / "aram.db", (midnight + timedelta(minutes=30)).isoformat(), "Today")

    summary = session_summary()
    assert summary["games"] == 1, summary
    assert [g["champion"] for g in session_games()] == ["Today"]


# -- S144-T-2376: the offset in force at midnight -----------------------------
def test_t2376_offset_comes_from_midnight_not_now_spring_forward():
    now = datetime(2026, 3, 8, 12, 0, tzinfo=_CentralUS())   # CDT, -05:00
    # Local midnight that day was still CST (-06:00) -> 06:00Z.
    assert common._start_of_today_iso(now) == "2026-03-08T06:00:00+00:00"


def test_t2376_offset_comes_from_midnight_not_now_fall_back():
    now = datetime(2026, 11, 1, 12, 0, tzinfo=_CentralUS())  # CST, -06:00
    # Local midnight that day was still CDT (-05:00) -> 05:00Z.
    assert common._start_of_today_iso(now) == "2026-11-01T05:00:00+00:00"


def test_t2376_ordinary_day_and_utc_now():
    now = datetime(2026, 6, 15, 23, 59, tzinfo=_CentralUS())
    assert common._start_of_today_iso(now) == "2026-06-15T05:00:00+00:00"
    utc_now = datetime(2026, 6, 15, 3, 0, tzinfo=timezone.utc)
    assert common._start_of_today_iso(utc_now) == "2026-06-15T00:00:00+00:00"


def test_t2376_naive_now_uses_the_os_offset_at_midnight():
    noon = datetime(2026, 3, 8, 12, 0)
    at_midnight = datetime(2026, 3, 8).astimezone().utcoffset()
    at_noon = noon.astimezone().utcoffset()
    if at_midnight == at_noon:
        pytest.skip("this box's zone has no DST change on 2026-03-08")
    expected = datetime(2026, 3, 8).astimezone().astimezone(timezone.utc).isoformat()
    assert common._start_of_today_iso(noon) == expected


# -- S144-T-2377: a facade DB_DIR that is not a Path ----------------------------
def test_t2377_str_db_dir_resolves(tmp_path, monkeypatch):
    from coaches import adaptation_hint
    (tmp_path / "aram.db").write_bytes(b"")
    monkeypatch.setattr(adaptation_hint, "DB_DIR", str(tmp_path))
    assert common._db("aram") == tmp_path / "aram.db"


def test_t2377_pathlike_db_dir_resolves(tmp_path, monkeypatch):
    from coaches import adaptation_hint

    class _PL:
        def __fspath__(self):
            return str(tmp_path)

    (tmp_path / "arena.db").write_bytes(b"")
    monkeypatch.setattr(adaptation_hint, "DB_DIR", _PL())
    assert common._db("arena") == tmp_path / "arena.db"


@pytest.mark.parametrize("junk", [None, 5, 1.5, b"x", ["a"], object()])
def test_t2377_junk_db_dir_is_no_db_not_a_raise(monkeypatch, junk):
    from coaches import adaptation_hint
    monkeypatch.setattr(adaptation_hint, "DB_DIR", junk)
    assert common._db("aram") is None


@pytest.mark.parametrize("value", [b"some-dir", 7])
def test_t2377_pathlike_with_non_text_fspath_is_no_db(monkeypatch, value):
    from coaches import adaptation_hint

    class _PL:
        def __fspath__(self):
            return value

    monkeypatch.setattr(adaptation_hint, "DB_DIR", _PL())
    assert common._db("aram") is None


def test_t2377_non_str_mode_equal_to_a_mode_is_no_db(tmp_path, monkeypatch):
    from coaches import adaptation_hint

    class _Sly:
        def __eq__(self, other):
            return True

        __hash__ = object.__hash__

        def __str__(self):
            return "elsewhere"

    (tmp_path / "elsewhere.db").write_bytes(b"")
    monkeypatch.setattr(adaptation_hint, "DB_DIR", tmp_path)
    assert common._db(_Sly()) is None


def test_t2377_junk_db_dir_keeps_callers_empty(monkeypatch):
    from coaches import adaptation_hint
    monkeypatch.setattr(adaptation_hint, "DB_DIR", None)
    assert adaptation_hint.top_champions("aram") == []
    assert adaptation_hint.session_games() == []
    assert adaptation_hint.matchup_delta("Ahri", "aram", "Zed") is None


# -- S144-T-2378: only a regular file is a DB ---------------------------------
def test_t2378_directory_named_like_a_db_is_no_db(tmp_path, monkeypatch):
    from coaches import adaptation_hint
    (tmp_path / "aram.db").mkdir()
    monkeypatch.setattr(adaptation_hint, "DB_DIR", tmp_path)
    assert common._db("aram") is None


# -- characterization (unchanged behaviour) -----------------------------------
def test_char_existing_file_resolves_and_missing_is_none(tmp_path, monkeypatch):
    from coaches import adaptation_hint
    (tmp_path / "sr_ranked.db").write_bytes(b"")
    monkeypatch.setattr(adaptation_hint, "DB_DIR", tmp_path)
    assert common._db("sr_ranked") == tmp_path / "sr_ranked.db"
    assert common._db("aram") is None


@pytest.mark.parametrize("mode", ["tft", "", "ARAM", "../aram", None, 3, ["aram"]])
def test_char_unsupported_mode_is_none(tmp_path, monkeypatch, mode):
    from coaches import adaptation_hint
    (tmp_path / "aram.db").write_bytes(b"")
    monkeypatch.setattr(adaptation_hint, "DB_DIR", tmp_path)
    assert common._db(mode) is None


def test_char_without_the_facade_uses_the_module_default(tmp_path, monkeypatch):
    (tmp_path / "brawl.db").write_bytes(b"")
    monkeypatch.delitem(sys.modules, "coaches.adaptation_hint", raising=False)
    monkeypatch.setattr(common, "DB_DIR", tmp_path)
    assert common._db("brawl") == tmp_path / "brawl.db"


def test_char_parse_since_today_matches(monkeypatch):
    from coaches.adaptation_hint import _parse_since
    assert _parse_since("today") == common._start_of_today_iso()
    assert _parse_since("") == common._start_of_today_iso()


def test_module_is_ascii_lf():
    raw = Path(common.__file__).read_bytes()
    assert raw.isascii()
    assert b"\r" not in raw
    assert os.path.basename(common.__file__) == "_adaptation_common.py"
