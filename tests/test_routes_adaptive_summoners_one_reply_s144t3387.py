# arch: true-audit s144 cycle 876 tests for dashboard/routes_adaptive_summoners | section=tests | frozen=no
"""dashboard/routes_adaptive_summoners.py: one reply per request.

S144-T-3387 (this module's two sites): both routes sent their reply inside
their own try, so a client that hung up was logged as a route fault and then
sent a second reply, a 500.

The corpus is a throwaway under tmp_path.
"""
from __future__ import annotations

import json
import logging
import sqlite3

import pytest

from dashboard import routes_adaptive_summoners as mod

_ADAPT = "/api/champ-select/adaptive-summoners"
_RATES = "/api/champ-select/spell-winrates"
_JSON = "application/json"
_SECRET = "secret detail"

_CASES = [
    (_ADAPT + "?champion=Jinx&role=BOT&base=4,7", 200),
    (_ADAPT, 400),
    (_RATES + "?champion=Jinx&mode=CLASSIC", 200),
    (_RATES, 400),
]


class _Handler:
    def __init__(self, path, exc=None):
        self.path = path
        self.exc = exc
        self.sent = []

    def _send(self, code, body, ctype):
        self.sent.append((code, body, ctype))
        if self.exc is not None:
            raise self.exc


def _serve(path, exc=None):
    """Run the handler the real route table picks for `path`."""
    h = _Handler(path, exc)
    route = next(fn for matcher, fn in mod.GET_ROUTES if matcher(path))
    if exc is None:
        route(h)
    else:
        with pytest.raises(type(exc)):
            route(h)
    return h


@pytest.fixture(autouse=True)
def corpus(tmp_path, monkeypatch):
    db = tmp_path / "postgame_stats.db"
    conn = sqlite3.connect(db)
    conn.execute("CREATE TABLE sr_player_stats (champion_name TEXT, "
                 "spell1_id INTEGER, spell2_id INTEGER, team_result TEXT)")
    conn.executemany("INSERT INTO sr_player_stats VALUES (?, ?, ?, ?)",
                     [("Jinx", 4, 7, "WIN"), ("Jinx", 7, 4, "LOSS")])
    conn.commit()
    conn.close()
    monkeypatch.setattr(mod, "_postgame_db_path", lambda: db)
    return db


# A sqlite3.Error from the send must not be read as a match-store failure.
@pytest.mark.parametrize("exc", [ConnectionAbortedError("gone"), RuntimeError("bug"),
                                 sqlite3.OperationalError("bug")])
@pytest.mark.parametrize(("path", "code"), _CASES)
def test_a_failed_send_is_not_answered_again_or_logged(caplog, path, code, exc):
    with caplog.at_level(logging.WARNING, logger="rc.web_dashboard"):
        h = _serve(path, exc)
    assert [s[0] for s in h.sent] == [code]
    assert not caplog.records


@pytest.mark.parametrize("path", [_ADAPT, _RATES, _ADAPT + "?champion=%20"])
def test_a_missing_champion_is_one_fixed_400(path):
    assert _serve(path).sent == [
        (400, b'{"ok":false,"error":"champion required"}', _JSON)]


def test_the_adaptive_answer_is_sent_whole():
    (code, body, ctype), = _serve(
        _ADAPT + "?champion=Jinx&role=bot&base=4,7,9&enemy_ids=").sent
    got = json.loads(body)
    assert (code, ctype) == (200, _JSON)
    assert got.pop("threat")["cc_threat"] == 0.0
    assert got.pop("reason").startswith("baseline")
    assert got == {
        "ok": True, "champion": "Jinx", "role": "BOT", "enemy_count": 0,
        "enemy_names": [], "base": [4, 7], "summoners": [4, 7],
        "swapped": False, "swap_from_id": None, "swap_from": None,
        "swap_to_id": None, "swap_to": None,
    }


@pytest.mark.parametrize(("extra", "min_n", "best"), [
    ("", 1, [4, 7]), ("&min_n=x", 1, [4, 7]), ("&min_n=-3", 1, [4, 7]),
    ("&min_n=3", 3, None)])
def test_the_win_rate_answer_is_sent_whole(extra, min_n, best):
    (code, body, ctype), = _serve(_RATES + "?champion=Jinx" + extra).sent
    pair = {"pair": [4, 7], "n": 2, "wins": 1, "wr_pct": 50.0,
            "spell_names": ["Flash", "Heal"]}
    assert (code, ctype) == (200, _JSON)
    assert json.loads(body) == {
        "ok": True, "champion": "Jinx", "mode": "CLASSIC", "min_n": min_n,
        "pairs": [pair] if best else [], "best": best}


@pytest.mark.parametrize(("path", "patched", "exc", "code", "error"), [
    (_CASES[0][0], "_recommend", ValueError(_SECRET), 500,
     "internal error - see logs"),
    (_CASES[2][0], "compute_champ_spell_winrates", ValueError(_SECRET), 500,
     "internal error - see logs"),
    (_CASES[2][0], "compute_champ_spell_winrates",
     sqlite3.OperationalError(_SECRET), 503,
     "match store unavailable - retry shortly"),
])
def test_a_route_fault_is_one_logged_fixed_reply(monkeypatch, caplog, path,
                                                 patched, exc, code, error):
    def _boom(*_a, **_k):
        raise exc

    monkeypatch.setattr(mod, patched, _boom)
    with caplog.at_level(logging.WARNING, logger="rc.web_dashboard"):
        h = _serve(path)
    (got_code, body, ctype), = h.sent
    assert (got_code, ctype) == (code, _JSON)
    assert json.loads(body) == {"ok": False, "error": error}
    assert len(caplog.records) == 1
    assert type(exc).__name__ in caplog.text
    assert _SECRET not in caplog.text
