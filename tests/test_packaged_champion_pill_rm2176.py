"""RM-2176: the packaged champion pill has a fallback source.

Before: ``dashboard/_phase3_local.py`` answered ``/api/locked-champion`` with a
fixed ``{"champion": null}`` in a profile that runs no Phase 3, because the
helper ``:8890`` calls lived in ``agents/agent5_ui/``, a folder no packaged
bundle carries. The helper is ``core/champion_fallback.py`` now, and both
servers call it.

The parity cases serve the REAL ``:8890`` handler beside the dashboard over one
fake League client and one temp match DB, so an argument or a shape that moves
on one side only fails here.
"""
from __future__ import annotations

import ast
import json
import socket
import sqlite3
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

import core.http_host_gate as host_gate
from core import champion_fallback as cf
from dashboard import _phase3_local
from dashboard._handler import Handler
from tools import build_portable as bp

ROOT = Path(__file__).resolve().parent.parent
_HELPER = "core/champion_fallback.py"
_PATH = "/api/locked-champion"


class _FakeLcu:
    """A League client that answers one canned champ-select session."""

    session: object = None

    def connect(self):
        return type(self).session is not None

    def _request(self, _method, endpoint):
        return type(self).session if endpoint == "/lol-champ-select/v1/session" else None


@pytest.fixture(autouse=True)
def sources(tmp_path, monkeypatch):
    """No live League client, match DB or queue log; an empty cache."""
    import lcu.lcu_client as real
    fake = type("Fake", (_FakeLcu,), {"session": None})
    monkeypatch.setattr(real, "LcuClient", fake)
    monkeypatch.setattr(cf, "_MATCH_DB_PATH", tmp_path / "match_history.db")
    monkeypatch.setattr(cf, "_QUEUE_LOG_PATH", tmp_path / "task_queue.jsonl")
    monkeypatch.setattr(cf, "_CACHE", {"champion": None, "source": None, "ts": 0.0, "mono": None})
    return fake


def _last_game(champion: str) -> None:
    conn = sqlite3.connect(cf._MATCH_DB_PATH)
    try:
        conn.execute("CREATE TABLE IF NOT EXISTS matches (id INTEGER PRIMARY KEY,"
                     " timestamp TEXT, mode TEXT, champion TEXT)")
        conn.execute("DELETE FROM matches")
        conn.execute("INSERT INTO matches (timestamp, mode, champion)"
                     " VALUES ('2026-03-10 12:00:00', 'ARAM', ?)", (champion,))
        conn.commit()
    finally:
        conn.close()


def _pick(fake, champion_id: int) -> None:
    fake.session = {"localPlayerCellId": 2, "myTeam": [
        {"cellId": 1, "championId": 222},
        {"cellId": 2, "championId": champion_id},
    ]}


def _start(srv):
    srv.daemon_threads = True
    thread = threading.Thread(target=srv.serve_forever, args=(0.02,), daemon=True)
    thread.start()
    return thread


def _stop(srv, thread):
    srv.shutdown()
    srv.server_close()
    thread.join(timeout=5)


@pytest.fixture
def served(monkeypatch):
    """The dashboard in a profile that runs no Phase 3."""
    monkeypatch.setattr(host_gate, "_allowed_names_cache", host_gate._LOOPBACK_NAMES)
    monkeypatch.delenv("RC_DASH_TOKEN", raising=False)
    monkeypatch.setenv("RC_PHASE3_SERVICE", "off")
    srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = _start(srv)
    yield srv.server_address[1]
    _stop(srv, thread)


@pytest.fixture
def supervisor(served, tmp_path):
    """The real ``:8890`` handler, on an ephemeral port."""
    from agents._supervisor_http import _QuietHandler, _WebServer
    root = tmp_path / "web"
    root.mkdir()
    srv = _WebServer(("127.0.0.1", 0),
                     lambda *a, **kw: _QuietHandler(*a, directory=str(root), **kw))
    thread = _start(srv)
    yield srv.server_address[1]
    _stop(srv, thread)


def _json(port: int, path: str) -> tuple[int, dict]:
    raw = (b"GET " + path.encode("ascii") + b" HTTP/1.1\r\nHost: 127.0.0.1\r\n"
           b"Connection: close\r\n\r\n")
    with socket.create_connection(("127.0.0.1", port), timeout=10) as sock:
        sock.sendall(raw)
        data = b""
        while chunk := sock.recv(65536):
            data += chunk
    head, _, body = data.partition(b"\r\n\r\n")
    return int(head.split()[1]), json.loads(body)


# -- the pill has a source -------------------------------------------------------

def test_the_last_game_names_the_champion(served):
    _last_game("Lee Sin")
    status, doc = _json(served, _PATH)
    assert (status, doc["champion"], doc["source"]) == (200, "Lee Sin", "match_db")


def test_a_live_pick_wins_over_the_last_game(served, sources):
    _last_game("Lee Sin")
    _pick(sources, 67)
    status, doc = _json(served, _PATH)
    assert (status, doc["champion"], doc["source"]) == (200, "Vayne", "lcu")


def test_with_no_source_the_answer_is_no_champion(served):
    status, doc = _json(served, _PATH)
    assert (status, doc["champion"], doc["source"]) == (200, None, "none")


def test_the_ten_second_cache_holds_and_fresh_skips_it(served):
    _last_game("Lee Sin")
    assert _json(served, _PATH)[1]["source"] == "match_db"
    _last_game("Jinx")
    assert _json(served, _PATH)[1]["champion"] == "Lee Sin"
    assert _json(served, f"{_PATH}?fresh=1")[1]["champion"] == "Jinx"


# -- the same reply as :8890 -------------------------------------------------------

_QUERIES = ("", "?fresh=1", "?fresh=true", "?fresh=0", "?fresh=", "?fresh=TRUE",
            "?fresh=yes", "?fresh=0&fresh=1", "?fresh=1&fresh=0", "?other=1")


@pytest.mark.parametrize("query", _QUERIES)
def test_both_servers_ask_the_helper_the_same_thing(query, served, supervisor, monkeypatch):
    calls = []

    def _echo(force_fresh=False):
        calls.append(force_fresh)
        return {"champion": "Ahri", "source": "lcu", "fetched_at_epoch": 1.5}

    monkeypatch.setattr(cf, "current_champion", _echo)
    assert _json(served, _PATH + query) == _json(supervisor, _PATH + query)
    assert calls == [query in {"?fresh=1", "?fresh=true", "?fresh=1&fresh=0"}] * 2


def test_a_real_answer_has_the_same_fields_on_both(served, supervisor):
    _last_game("Lee Sin")
    docs = [_json(port, f"{_PATH}?fresh=1")[1] for port in (served, supervisor)]
    for doc in docs:
        assert isinstance(doc.pop("fetched_at_epoch"), float)
    assert docs == [{"champion": "Lee Sin", "source": "match_db"}] * 2


def test_a_helper_failure_is_the_fixed_500(served, monkeypatch):
    def _boom(**_kw):
        raise RuntimeError("secret-text")

    monkeypatch.setattr(cf, "current_champion", _boom)
    assert _json(served, _PATH) == (500, {"error": "internal_error"})


# -- the bundle carries it -----------------------------------------------------------

def test_the_bundle_ships_the_helper_and_all_it_imports():
    index = bp.git_index_files(ROOT)
    universe = frozenset(index)
    plan = bp.plan_bundle(ROOT, index)
    closure = bp.import_closure(ROOT, bp.closure_roots(ROOT, universe), universe)
    assert _HELPER in closure.files, "nothing the bundle runs imports the helper"
    assert sorted(closure.files - set(plan.include)) == []
    assert bp.startup_read_refusal(ROOT, closure, set(plan.include), plan) is None


def test_one_helper_and_no_copy_left_in_the_phase3_tree():
    assert not (ROOT / "agents" / "agent5_ui" / "champion_fallback.py").exists()
    tree = ast.parse((ROOT / "agents" / "_supervisor_http.py").read_text(encoding="utf-8"))
    froms = {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
    assert "core.champion_fallback" in froms
    assert "agents.agent5_ui.champion_fallback" not in froms


def test_the_helper_reads_the_files_the_app_writes(monkeypatch):
    monkeypatch.undo()   # the module's own paths, not the temp ones above
    from agents.agent1_lead import scheduler
    from dashboard import builders_home
    assert cf._MATCH_DB_PATH == builders_home._APP_DIR / "data" / "match_history.db"
    assert cf._QUEUE_LOG_PATH == scheduler.QUEUE_LOG
    assert cf._DDRAGON_CHAMPS_PATH.is_file()


def test_a_reply_never_shares_the_cache():
    first = _phase3_local.local_answer(_PATH)[1]
    first["champion"] = "Teemo"
    assert _phase3_local.local_answer(_PATH)[1]["champion"] is None
