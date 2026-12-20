"""RM-2177: the packaged profile answers every Phase 3 proxy path.

Before: with ``RC_PHASE3_SERVICE=off`` (no Phase 3 supervisor on ``:8890``)
ten GETs in ``SUPERVISOR_PROXY_PATHS`` got a fixed 503 from
``dashboard/_phase3_local.py``, so the packaged adaptation panel read
"unavailable" and its COPY CARD button read "ERR". Eight of them are stateless
reads of ``coaches.adaptation_hint``, the module the bundle already ships for
``/api/trending``; the other two (queue, task detail) read the scheduler, which
such a profile does not have, so their answer is the empty one.

The parity cases serve the REAL ``:8890`` handler beside the dashboard over the
same temp mode DBs and compare the two replies, so a clamp, a default or an
error text that moves on one side only fails here.
"""
from __future__ import annotations

import json
import socket
import sqlite3
import threading
from datetime import datetime, timedelta, timezone
from http.server import ThreadingHTTPServer

import pytest

import core.http_host_gate as host_gate
from core import champion_fallback
from dashboard import _phase3_local
from dashboard._handler import SUPERVISOR_PROXY_PATHS, Handler


def _serve(srv):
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
    thread = _serve(srv)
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
    thread = _serve(srv)
    yield srv.server_address[1]
    _stop(srv, thread)


def _iso(days_ago: int, hour: int) -> str:
    base = datetime(2026, 3, 10, hour, 0, tzinfo=timezone.utc)
    return (base - timedelta(days=days_ago)).isoformat()


@pytest.fixture
def mode_dbs(tmp_path, monkeypatch):
    """Two mode DBs with synthetic games, buckets and a matchup."""
    import agents.agent2_backend.db_schema as dbs
    import coaches.adaptation_hint as ah
    db_dir = tmp_path / "db"
    db_dir.mkdir()
    monkeypatch.setattr(dbs, "DB_DIR", db_dir)
    monkeypatch.setattr(ah, "DB_DIR", db_dir)
    now = datetime.now(timezone.utc)
    for mode, champ in (("aram", "Ahri"), ("sr_ranked", "Vayne")):
        dbs.init_mode(mode)
        conn = sqlite3.connect(db_dir / f"{mode}.db")
        try:
            starts = [_iso(i % 9, (9, 14, 22)[i % 3]) for i in range(18)]
            starts += [(now - timedelta(minutes=m)).isoformat() for m in (3, 2, 1)]
            for i, started in enumerate(starts):
                conn.execute(
                    "INSERT INTO matches (started_at, champion, ally_champions,"
                    " enemy_champions, duration_sec, win, source, kills, deaths,"
                    " assists) VALUES (?, ?, '[]', '[]', ?, ?, 'live-phase3', ?, ?, ?)",
                    (started, champ if i % 4 else "Jinx", 700 + 110 * i,
                     int(i % 3 != 0), i % 11, i % 5, i % 13))
            conn.execute(
                "INSERT INTO adaptation_buckets (champion, games_played, wins,"
                " losses, avg_rating) VALUES (?, 61, 33, 28, 0.54),"
                " ('Jinx', 9, 3, 6, 0.33)", (champ,))
            for foe, delta in (("Zed", -0.3), ("Lux", 0.25)):
                conn.execute(
                    "INSERT INTO matchup_modifiers (champion, opponent_signature,"
                    " sample_count, activated, modifier_json)"
                    " VALUES (?, ?, 12, 1, ?)",
                    (champ, foe, json.dumps({"delta": delta, "observed_wr": 0.54 + delta,
                                             "baseline_wr": 0.54})))
            conn.commit()
        finally:
            conn.close()
    return db_dir


def _get(port: int, path: str) -> tuple[int, str, bytes]:
    raw = (b"GET " + path.encode("ascii") + b" HTTP/1.1\r\nHost: 127.0.0.1\r\n"
           b"Connection: close\r\n\r\n")
    with socket.create_connection(("127.0.0.1", port), timeout=10) as sock:
        sock.sendall(raw)
        data = b""
        while chunk := sock.recv(65536):
            data += chunk
    head, _, body = data.partition(b"\r\n\r\n")
    lines = head.decode("latin-1").split("\r\n")
    ctype = next((ln.split(":", 1)[1].strip() for ln in lines[1:]
                  if ln.lower().startswith("content-type:")), "")
    return int(lines[0].split()[1]), ctype, body


def _json(port: int, path: str) -> tuple[int, dict]:
    status, ctype, body = _get(port, path)
    assert ctype == "application/json", (path, status, ctype, body[:200])
    return status, json.loads(body)


# -- every path answers --------------------------------------------------------

_BARE = {"/api/task": "/api/task/t-1", "/api/insight-card": "/api/insight-card?champion=Ahri"}


@pytest.mark.parametrize("prefix", SUPERVISOR_PROXY_PATHS)
def test_no_proxy_path_is_refused_as_not_in_profile(prefix, served, mode_dbs, monkeypatch):
    # The champion pill's helper asks the League client and the live match DB.
    monkeypatch.setattr(champion_fallback, "current_champion",
                        lambda force_fresh=False: {"champion": None, "source": "none"})
    status, _, body = _get(served, _BARE.get(prefix, prefix))
    want = {"/api/minimap-crop": 204, "/api/task": 404}.get(prefix, 200)
    assert status == want, body
    assert b"phase3_not_in_profile" not in body


# -- the stateless reads equal :8890's reply -----------------------------------

_SAME = (
    "/api/adaptation?champion=Ahri&mode=aram",
    "/api/adaptation?champion=Ahri&mode=aram&enemies=Zed,%20Lux,",
    "/api/adaptation?champion=Ahri&mode=aram&enemies=Zed",
    "/api/adaptation?champion=Ahri",
    "/api/adaptation?champion=Nobody&mode=sr_ranked",
    "/api/adaptation?mode=aram",
    "/api/adaptation?mode=aram&top=1",
    "/api/adaptation?mode=aram&top=0",
    "/api/adaptation",
    "/api/insight-card?champion=Ahri&mode=aram&enemies=Zed",
    "/api/insight-card?champion=Ahri",
    "/api/insight-card?mode=aram",
    "/api/insight-card?champion=%20",
    "/api/session",
    "/api/session?since=2026-03-05T00:00:00%2B00:00",
    "/api/session?since=0d",
    "/api/session-games",
    "/api/session-games?since=2026-03-05T00:00:00%2B00:00",
    "/api/session-games?since=2026-03-05T00:00:00%2B00:00&limit=2",
    "/api/session-games?since=2026-03-05T00:00:00%2B00:00&limit=0",
    "/api/session-games?since=2026-03-05T00:00:00%2B00:00&limit=x",
    "/api/session-games?since=-1h",
    "/api/time-of-day",
    "/api/time-of-day?mode=aram&min=1",
    "/api/time-of-day?mode=aram&min=999&since=2026-03-05T00:00:00%2B00:00",
    "/api/time-of-day?mode=nope&min=x",
    "/api/time-of-day?since=0h",
    "/api/day-of-week",
    "/api/day-of-week?mode=sr_ranked&min=1",
    "/api/day-of-week?mode=aram&since=2026-03-05T00:00:00%2B00:00&min=0",
    "/api/day-of-week?since=0h",
    "/api/duration",
    "/api/duration?mode=aram&champion=Ahri&min=1",
    "/api/duration?champion=Jinx&since=2026-03-05T00:00:00%2B00:00",
    "/api/duration?since=0h",
    "/api/digest",
    "/api/digest?mode=aram&top=1",
    "/api/digest?mode=aram&top=99&since=2026-03-05T00:00:00%2B00:00",
    "/api/digest?since=0h",
)


@pytest.mark.parametrize("path", _SAME)
def test_the_local_answer_equals_the_supervisors(path, served, supervisor, mode_dbs):
    assert _json(served, path) == _json(supervisor, path)


def test_the_parity_corpus_is_not_empty_answers(supervisor, mode_dbs):
    """Two empty replies compare equal, so prove the DBs feed these reads."""
    day = "since=2026-03-05T00:00:00%2B00:00"
    assert _json(supervisor, f"/api/session?{day}")[1]["games"] > 6
    assert len(_json(supervisor, f"/api/session-games?{day}")[1]["games"]) > 6
    assert len(_json(supervisor, f"/api/session-games?{day}&limit=2")[1]["games"]) == 2
    assert _json(supervisor, "/api/time-of-day?mode=aram")[1]["total_games"] > 6
    assert _json(supervisor, "/api/day-of-week")[1]["total_games"] > 6
    assert _json(supervisor, "/api/duration?champion=Jinx")[1]["total_games"] > 2
    assert _json(supervisor, "/api/digest")[1]["count"] > 1
    assert len(_json(supervisor, "/api/adaptation?mode=aram")[1]["top"]) > 1
    assert _json(supervisor, "/api/adaptation?champion=Ahri&mode=aram")[1]["present"] is True
    assert _json(supervisor, "/api/insight-card?champion=Ahri&mode=aram")[1]["chars"] > 0
    # The enemies filter changes the text, so a dropped filter is visible.
    texts = {_json(supervisor, f"/api/adaptation?champion=Ahri&mode=aram{e}")[1]["hint"]
             for e in ("", "&enemies=Zed", "&enemies=Lux")}
    assert len(texts) == 3, texts
    assert _json(supervisor, "/api/session?since=0d")[0] == 400
    assert _json(supervisor, "/api/insight-card?mode=aram")[0] == 400


@pytest.fixture
def echo_helpers(monkeypatch):
    """Every helper answers with its own arguments."""
    import coaches.adaptation_hint as ah

    def _echo(name, wrap):
        def _call(*args, **kwargs):
            return wrap({"helper": name, "args": list(args), "kwargs": kwargs})
        monkeypatch.setattr(ah, name, _call)

    def _text(doc):
        return json.dumps(doc, sort_keys=True)

    for name in ("for_champion", "session_summary", "time_of_day_analysis",
                 "day_of_week_analysis", "duration_analysis", "coaching_digest"):
        _echo(name, lambda doc: doc)
    for name in ("top_champions", "session_games"):
        _echo(name, lambda doc: [doc])
    for name in ("format_hint_line", "insight_card"):
        _echo(name, _text)


def _bounds(path: str, key: str) -> list[str]:
    return [f"{path}?mode=aram&{key}={n}" for n in (-1, 0, 1, 2, 29, 30, 31, 49, 50, 51, "x", "")]


@pytest.mark.parametrize("path", [
    *_SAME, *_bounds("/api/time-of-day", "min"), *_bounds("/api/day-of-week", "min"),
    *_bounds("/api/duration", "min"), *_bounds("/api/digest", "top"),
    "/api/session-games?limit=500", "/api/session-games?limit=501",
    "/api/session-games?limit=-1", "/api/adaptation?top=200", "/api/adaptation?top=",
])
def test_both_sides_pass_the_helper_the_same_arguments(path, served, supervisor, echo_helpers):
    """Real rows can hide a moved clamp or a dropped filter; the arguments cannot."""
    assert _json(served, path) == _json(supervisor, path)


def test_a_junk_top_is_the_default_not_an_error(served, mode_dbs):
    assert (_json(served, "/api/adaptation?mode=aram&top=x")
            == _json(served, "/api/adaptation?mode=aram&top=10"))


# -- the scheduler reads are the empty ones --------------------------------------

def test_the_queue_is_an_empty_scheduler(served):
    assert _json(served, "/api/queue") == (
        200, {"total": 0, "by_status": {}, "ts": None, "phase3": False})


@pytest.mark.parametrize(("path", "status", "error"), [
    ("/api/task/abc-1_2", 404, "task not found"),
    ("/api/task/abc/extra", 404, "task not found"),
    ("/api/task/abc?x=1", 404, "task not found"),
    ("/api/task/", 400, "task id required"),
    ("/api/task", 400, "task id required"),
    ("/api/task//abc", 400, "task id required"),
    ("/api/task/" + "a" * 65, 400, "invalid task id"),
    ("/api/task/a%20b", 400, "invalid task id"),
])
def test_a_task_lookup_finds_nothing(path, status, error, served):
    got, doc = _json(served, path)
    assert (got, doc["error"]) == (status, error)


# -- failures --------------------------------------------------------------------

_HELPER_OF = {
    "/api/adaptation?champion=Ahri": "for_champion",
    "/api/adaptation": "top_champions",
    "/api/insight-card?champion=Ahri": "insight_card",
    "/api/session": "session_summary",
    "/api/session-games": "session_games",
    "/api/time-of-day": "time_of_day_analysis",
    "/api/day-of-week": "day_of_week_analysis",
    "/api/duration": "duration_analysis",
    "/api/digest": "coaching_digest",
}


@pytest.mark.parametrize("path", _HELPER_OF)
def test_a_helper_failure_is_the_fixed_500(path, served, monkeypatch):
    import coaches.adaptation_hint as ah

    def _boom(*_a, **_kw):
        raise ValueError("secret-text")

    monkeypatch.setattr(ah, _HELPER_OF[path], _boom)
    assert _json(served, path) == (500, {"error": "internal_error"})


def test_a_path_no_route_names_is_still_the_fixed_503():
    for path in ("/api/session/nope", "/api/digest/x", "/api/tasks", "/api/other"):
        assert _phase3_local.local_answer(path) == (503, {"error": "phase3_not_in_profile"})


def test_a_reply_is_never_a_shared_object():
    first = _phase3_local.local_answer("/api/queue")[1]
    first["by_status"]["ready"] = 9
    assert _phase3_local.local_answer("/api/queue")[1]["by_status"] == {}
