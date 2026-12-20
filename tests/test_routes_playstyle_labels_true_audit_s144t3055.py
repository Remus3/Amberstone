"""s144 true-audit cycle 766: GET /api/playstyle-labels failure answers.

- S144-T-3055 an ok: false answer from the core (a locked or unreadable
              history db) was cached for 5 minutes and sent as a 200, so the
              card's own retries were served the same failure again.
- S144-T-3056 an unexpected failure was logged as the bare exception text:
              KeyError("kp") read "'kp'", with no type and no traceback.
"""
from __future__ import annotations

import json
import logging
import sqlite3
from pathlib import Path

import pytest

from core import playstyle_labels as core_pl
from dashboard import routes_playstyle_labels as rpl

_GOOD = {"ok": True, "n": 0, "baseline": {}, "champions": []}
_DOWN = {"ok": False, "source": "unavailable", "error": "query"}


class _Harness:
    def __init__(self, qs: str = "") -> None:
        self.path = "/api/playstyle-labels" + (f"?{qs}" if qs else "")
        self.sends: list[tuple[int, dict]] = []
        self.lock_held: list[bool] = []

    def _send(self, status: int, body: bytes, _content_type: str) -> None:
        self.lock_held.append(rpl._CACHE_LOCK.locked())
        self.sends.append((status, json.loads(body)))


@pytest.fixture(autouse=True)
def _fresh_cache():
    rpl._reset_caches()
    yield
    rpl._reset_caches()


def _script(monkeypatch, *answers) -> list:
    """Make the core return (or raise) each answer in turn; return the calls."""
    calls = []
    queue = list(answers)

    def fake(**kwargs):
        calls.append(kwargs)
        answer = queue.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    monkeypatch.setattr(rpl.playstyle_labels, "compute_playstyle_labels", fake)
    return calls


def _ask(qs: str = "") -> tuple[int, dict]:
    h = _Harness(qs)
    rpl._serve_playstyle_labels(h)
    assert len(h.sends) == 1, "exactly one response per request"
    assert h.lock_held == [False]
    return h.sends[0]


def test_a_failed_answer_is_a_503_and_never_stored(monkeypatch):
    _script(monkeypatch, _DOWN)
    status, body = _ask()
    assert status == 503
    assert rpl._CACHE == {}
    assert body["ok"] is False
    assert body["source"] == "unavailable"
    assert body["cached"] is False
    assert body["elapsed_ms"] >= 0


def test_the_next_request_asks_the_core_again_and_recovers(monkeypatch):
    calls = _script(monkeypatch, _DOWN, _GOOD)
    assert _ask()[0] == 503
    status, body = _ask()
    assert len(calls) == 2
    assert (status, body["ok"], body["cached"]) == (200, True, False)
    # the good answer is the one that is kept
    status, body = _ask()
    assert len(calls) == 2
    assert (status, body["ok"], body["cached"]) == (200, True, True)


@pytest.mark.parametrize("ok", [None, 0, 1, "true", "missing"])
def test_only_ok_true_is_an_answer(monkeypatch, ok):
    payload = {**_GOOD, "ok": ok}
    if ok == "missing":
        del payload["ok"]
    _script(monkeypatch, payload)
    assert _ask()[0] == 503
    assert rpl._CACHE == {}


def test_a_failure_on_one_filter_leaves_another_filters_entry(monkeypatch):
    calls = _script(monkeypatch, _GOOD, _DOWN)
    assert _ask("queue=450")[0] == 200
    assert _ask("queue=420")[0] == 503
    status, body = _ask("queue=450")
    assert (status, body["cached"], len(calls)) == (200, True, 2)


def test_a_failed_refresh_after_the_ttl_is_not_hidden(monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(rpl, "_clock", lambda: now[0])
    _script(monkeypatch, _GOOD, _DOWN, _GOOD)
    assert _ask()[0] == 200
    now[0] += rpl._CACHE_TTL_S + 1
    assert _ask()[0] == 503
    assert _ask()[0] == 200


def test_real_core_unreadable_db_then_repaired(monkeypatch, tmp_path: Path):
    """End to end over the real core: a db with no matches table, then one."""
    db = tmp_path / "rewind_history.db"
    sqlite3.connect(db).close()
    db.write_bytes(b"this is not a sqlite file, padded out" * 40)
    real = core_pl.compute_playstyle_labels
    monkeypatch.setattr(rpl.playstyle_labels, "compute_playstyle_labels",
                        lambda **kw: real(db_path=db, **kw))
    status, body = _ask()
    assert (status, body["source"]) == (503, "unavailable")
    db.unlink()
    conn = sqlite3.connect(db)
    conn.execute(
        "CREATE TABLE matches (queue_id INTEGER, tracked_champion_id INTEGER, "
        "tracked_champion_name TEXT, tracked_win INTEGER, "
        "tracked_kills INTEGER, tracked_deaths INTEGER, "
        "tracked_assists INTEGER, tracked_kp REAL)")
    conn.execute("INSERT INTO matches VALUES (450, 64, 'LeeSin', 1, 5, 3, 9, 50)")
    conn.commit()
    conn.close()
    status, body = _ask()
    assert (status, body["ok"], body["n"]) == (200, True, 1)


def test_an_unexpected_failure_logs_its_type_and_traceback(monkeypatch, caplog):
    _script(monkeypatch, KeyError("kp"))
    with caplog.at_level(logging.WARNING, logger="rc.web_dashboard"):
        status, body = _ask()
    assert status == 500
    assert body == {"ok": False, "error": "internal error - see logs"}
    record, = [r for r in caplog.records if "playstyle-labels" in r.message]
    assert record.exc_info is not None
    assert record.exc_info[0] is KeyError
    assert rpl._CACHE == {}
