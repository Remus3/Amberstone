"""s144 true-audit cycle 771: the patch-impact card and an unreadable db.

- S144-T-3067 core: a history db that exists but cannot be opened or read was
              reported as ok: true, "no readable match history yet", the same
              as no db at all.
- S144-T-3068 route: that answer was sent as a 200, so the card painted
              "Nothing to compare yet" and never asked again by itself.
"""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest

from core import patch_impact as pi
from dashboard import routes_patch_impact as rpi
from tests._tracked_db import tracked_db

_JUNK = b"this is not a sqlite file, padded out" * 40
_DOWN_OPEN = {"ok": False, "source": "unavailable", "error": "open"}
_DOWN_QUERY = {"ok": False, "source": "unavailable", "error": "query"}
_PATCHES = ["16.13.1", "16.14.1"]
_KEY_MAP = {222: {"id": "Jinx", "name": "Jinx"}}
_REPORT = {"sections": {"champions": {"changed": [
    {"id": "Jinx", "fields": {"stats.attackdamage": [59, 57]}}]}}}


class _Harness:
    def __init__(self, qs: str = "") -> None:
        self.path = "/api/patch-impact" + (f"?{qs}" if qs else "")
        self.sends: list[tuple[int, dict]] = []

    def _send(self, status: int, body: bytes, _content_type: str) -> None:
        self.sends.append((status, json.loads(body)))


@pytest.fixture(autouse=True)
def _fresh_cache():
    rpi._reset_caches()
    yield
    rpi._reset_caches()


@pytest.fixture
def db(tmp_path: Path, monkeypatch) -> Path:
    path = tmp_path / "rewind_history.db"
    monkeypatch.setattr(pi, "_REWIND_DB", path)
    return path


def _fill(path: Path, games: int) -> None:
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE matches (match_id TEXT, tracked_champion_id "
                 "INTEGER, map_id INTEGER, game_duration_s INTEGER, "
                 "tracked_win INTEGER)")
    conn.executemany("INSERT INTO matches VALUES (?, 222, 12, 1200, 1)",
                     [(f"g{i}",) for i in range(games)])
    conn.commit()
    conn.close()


def _impact(**kwargs) -> dict:
    return pi.compute_patch_impact(
        diff_fn=lambda *_a, **_k: _REPORT, patches=_PATCHES,
        key_map=_KEY_MAP, **kwargs)


def _ask(qs: str = "") -> tuple[int, dict]:
    h = _Harness(qs)
    rpi._serve_patch_impact(h)
    assert len(h.sends) == 1, "exactly one response per request"
    return h.sends[0]


def _real_core(monkeypatch) -> None:
    """The route over the real core, with only the snapshot diff injected."""
    real = pi.compute_patch_impact

    def wired(**kwargs):
        return real(diff_fn=lambda *_a, **_k: _REPORT, patches=_PATCHES,
                    key_map=_KEY_MAP, **kwargs)

    monkeypatch.setattr(rpi.patch_impact, "compute_patch_impact", wired)


def _script(monkeypatch, *answers) -> list:
    calls = []
    queue = list(answers)

    def fake(**kwargs):
        calls.append(kwargs)
        return dict(queue.pop(0))

    monkeypatch.setattr(rpi.patch_impact, "compute_patch_impact", fake)
    return calls


# --- core ---------------------------------------------------------------

def test_a_file_that_is_not_a_db_is_unavailable(db):
    db.write_bytes(_JUNK)
    assert _impact() == _DOWN_QUERY


def test_a_db_that_cannot_be_opened_is_unavailable(db):
    db.mkdir()  # exists, and sqlite cannot open a directory
    assert _impact() == _DOWN_OPEN


@pytest.mark.parametrize("exc", [OSError(1, "device gone"), ValueError("bad")])
def test_a_path_that_cannot_be_resolved_is_unavailable(monkeypatch, exc):
    class _BadPath:
        def exists(self):
            return True

        def resolve(self):
            raise exc

    monkeypatch.setattr(pi, "_REWIND_DB", _BadPath())
    assert _impact() == _DOWN_OPEN


def test_a_matches_table_without_its_columns_is_unavailable(db):
    conn = sqlite3.connect(db)
    conn.execute("CREATE TABLE matches (match_id TEXT)")
    conn.commit()
    conn.close()
    assert _impact() == _DOWN_QUERY


@pytest.mark.parametrize("sql", ["", "CREATE TABLE other (x)"])
def test_a_db_that_was_never_filled_is_no_history_yet(db, sql):
    db.touch()
    conn = sqlite3.connect(db)
    conn.execute(sql)
    conn.commit()
    conn.close()
    out = _impact()
    assert (out["ok"], out["champions"]) == (True, [])
    assert out["reason"] == "no readable match history yet"


def test_a_locked_db_is_unavailable_and_then_reads_again(db, monkeypatch):
    _fill(db, 6)
    real = pi._open_ro

    def impatient():
        conn = real()
        conn.execute("PRAGMA busy_timeout = 0")
        return conn

    monkeypatch.setattr(pi, "_open_ro", impatient)
    writer = sqlite3.connect(db, isolation_level=None)
    writer.execute("BEGIN EXCLUSIVE")
    try:
        assert _impact() == _DOWN_QUERY
    finally:
        writer.execute("ROLLBACK")
        writer.close()
    assert _impact()["n_matches"] == 6


def test_an_injected_conn_that_fails_is_unavailable_and_stays_open():
    conn = tracked_db()
    conn.execute("CREATE TABLE matches (match_id TEXT)")
    assert _impact(conn=conn) == _DOWN_QUERY
    assert conn.execute("SELECT 1").fetchone() == (1,)
    conn.close()


def test_an_absent_db_is_still_ok_with_its_reason(db):
    out = _impact()
    assert (out["ok"], out["n_matches"], out["champions"]) == (True, 0, [])
    assert out["reason"] == "no readable match history yet"
    assert not db.exists()


def test_an_empty_corpus_is_still_ok_with_no_reason(db):
    _fill(db, 0)
    out = _impact()
    assert (out["ok"], out["n_matches"], out["reason"]) == (True, 0, None)


def test_the_own_handle_is_closed_when_the_query_fails(db):
    db.write_bytes(_JUNK)
    _impact()
    db.unlink()  # Windows refuses this while a handle is open
    assert not db.exists()


# --- route --------------------------------------------------------------

def test_an_unreadable_db_is_a_503_then_recovers(db, monkeypatch):
    _real_core(monkeypatch)
    db.write_bytes(_JUNK)
    status, body = _ask()
    assert status == 503
    assert body.pop("elapsed_ms") >= 0
    assert body == {**_DOWN_QUERY, "cached": False}
    assert rpi._CACHE == {}

    db.unlink()
    _fill(db, 6)
    status, body = _ask()
    assert (status, body["n_matches"], body["cached"]) == (200, 6, False)
    status, body = _ask()
    assert (status, body["n_matches"], body["cached"]) == (200, 6, True)


def test_an_absent_db_is_still_a_200_and_not_cached(db, monkeypatch):
    _real_core(monkeypatch)
    status, body = _ask()
    assert (status, body["ok"]) == (200, True)
    assert body["reason"] == "no readable match history yet"
    assert rpi._CACHE == {}


@pytest.mark.parametrize("ok", [None, 0, 1, "true", "missing"])
def test_only_ok_true_is_an_answer(monkeypatch, ok):
    payload = {"ok": ok, "reason": None, "champions": []}
    if ok == "missing":
        del payload["ok"]
    _script(monkeypatch, payload)
    assert _ask()[0] == 503
    assert rpi._CACHE == {}


def test_a_failure_on_one_mode_leaves_another_modes_entry(monkeypatch):
    good = {"ok": True, "reason": None, "champions": []}
    calls = _script(monkeypatch, good, _DOWN_QUERY)
    assert _ask("mode=sr")[0] == 200
    assert _ask("mode=arena")[0] == 503
    status, body = _ask("mode=sr")
    assert (status, body["cached"], len(calls)) == (200, True, 2)
