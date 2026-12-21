"""S144-R-121: RC serves the route the rc-gep companion posts to, and the events
reach ``/api/state`` ``tft_hud``.

Before this, ``POST /api/tft/gep`` matched no route, so every event the companion
forwarded was answered 404 and piled up in its spool.
"""
from __future__ import annotations

import http.client
import json
import re
import threading
import time
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

from dashboard import _dispatch, routes_tft_gep
from dashboard._handler import Handler
from tests._timing_budget import fleet_test_guard
from tft.hud import publish as hud_mod
from tft.sources import gep

ROOT = Path(__file__).resolve().parent.parent
PATH = "/api/tft/gep"


class _Handler:
    """The handler seam the dispatcher and the route use."""

    path = PATH

    def __init__(self) -> None:
        self.code, self.doc = None, None

    def _send(self, code, body, ctype):
        assert ctype == "application/json"
        self.code, self.doc = code, json.loads(body)


@pytest.fixture
def journal(tmp_path, monkeypatch) -> Path:
    monkeypatch.setenv("RC_STATE_ROOT", str(tmp_path))
    return tmp_path / "data" / "tft" / "gep_events.jsonl"


@pytest.fixture
def hud(monkeypatch):
    pub = hud_mod.HudPublisher()
    pub.open_session()
    monkeypatch.setattr(gep, "HUD", pub)
    return pub


def _info(name: str, value: object, **over) -> dict:
    feature, key = name.split(".")
    return {"type": "new-info-update", "gameId": 28164, "ts": time.time() * 1000,
            "event": {"feature": feature, "key": key, "value": value}, **over}


def _post(body: object) -> _Handler:
    h = _Handler()
    assert _dispatch.dispatch_post(h, body) is True, "no route matched"
    return h


def _lines(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()] if path.is_file() else []


# -- the contract with the companion -------------------------------------------


def _companion(rel: str) -> str:
    return (ROOT / "rc-gep" / "src" / rel).read_text(encoding="utf-8")


def test_rc_serves_the_path_the_companion_targets():
    endpoint = re.search(r'DEFAULT_ENDPOINT = "http://127\.0\.0\.1:8888([^"]+)"', _companion("forward.js"))
    routes = _dispatch._gather_post()
    assert len(routes) > 20
    assert sum(1 for matcher, _ in routes if matcher(endpoint[1])) == 1


def test_the_allowlists_are_the_companions():
    source = _companion("features.js")
    info_map = source[source.index("export const INFO_MAP"):source.index("export const STAR_LEVEL_KEYS")]
    keys = set(re.findall(r'^\s+"([a-z_]+\.[a-z_]+)":', info_map, re.MULTILINE))
    assert keys == gep.INFO_KEYS
    ids = re.search(r"export const TFT_GAME_IDS = Object\.freeze\(\[([^\]]+)\]", source)
    assert {int(n) for n in re.findall(r"\d+", ids[1])} == gep.GAME_IDS


# -- the event log -------------------------------------------------------------


@pytest.mark.usefixtures("hud")
def test_one_event_is_one_line_under_the_state_root(journal):
    body = _info("me.gold", "52", extra="not an envelope key")
    h = _post(body)
    assert (h.code, h.doc) == (202, {"ok": True, "kept": True})
    assert _lines(journal) == [{k: body[k] for k in ("type", "gameId", "ts", "event")}]


@pytest.mark.usefixtures("hud")
def test_augments_and_secrets_never_reach_the_log(journal):
    _post(_info("match_info.round_type", json.dumps({
        "stage": "2-1", "picked_augment": "X", "nest": [{"god_offer": 1, "puuid": "abc", "port": 1, "report": 2}]})))
    _post(_info("board.board_pieces", {"cell_1": {"name": "Yorick", "Augments": ["X"], "auth": "s"}}))
    first, second = (row["event"]["value"] for row in _lines(journal))
    assert json.loads(first) == {"stage": "2-1", "nest": [{"puuid": "[REDACTED]", "port": "[REDACTED]", "report": 2}]}
    assert second == {"cell_1": {"name": "Yorick", "auth": "[REDACTED]"}}


@pytest.mark.usefixtures("hud")
def test_only_the_name_of_a_game_event_is_kept(journal):
    _post({**_info("me.gold", 1), "type": "new-game-event",
           "event": {"name": "round_start", "data": {"opponent": "someone"}}})
    assert _lines(journal)[0]["event"] == {"name": "round_start"}


@pytest.mark.parametrize("body", [
    _info("roster.player_status", {"someone": {"health": 40}}),
    _info("match_info.opponent", "someone"),
    _info("me.augments", ["x"]),
    _info("me.gold", 5, gameId=5426),
    _info("me.gold", 5, gameId=[28164]),
    _info("me.gold", 5, type="other"),
    _info("me.gold", 5, event=["me", "gold"]),
    {},
])
def test_an_event_rc_does_not_want_is_accepted_and_dropped(journal, hud, body):
    """2xx: any other answer would keep it in the companion's spool for good."""
    h = _post(body)
    assert (h.code, h.doc) == (202, {"ok": True, "kept": False})
    assert _lines(journal) == []
    assert hud.block() is None


def test_a_body_that_is_not_an_object_is_refused(journal):
    h = _Handler()
    routes_tft_gep._serve_gep(h, [1])
    assert h.code == 400
    assert _lines(journal) == []


@pytest.mark.usefixtures("hud")
def test_the_log_is_capped_and_drops_the_oldest_whole_lines(journal, monkeypatch):
    monkeypatch.setattr(gep, "JOURNAL_MAX_BYTES", 2000)
    for gold in range(60):
        assert _post(_info("me.gold", gold)).code == 202
        assert journal.stat().st_size <= 2000
    kept = [row["event"]["value"] for row in _lines(journal)]
    assert kept == list(range(60 - len(kept), 60))
    assert len(kept) >= 5


@pytest.mark.usefixtures("journal")
def test_an_unwritable_log_asks_for_the_event_again_without_the_raw_error(hud, monkeypatch):
    def full(*_a):
        raise OSError(28, "No space left on C:/secret/path")

    monkeypatch.setattr(gep, "append_lines", full)
    h = _post(_info("me.gold", 5))
    assert (h.code, h.doc) == (503, {"ok": False, "error": "journal_unavailable"})
    assert hud.block()["fields"]["gold"]["value"] == 5, "the display does not wait for the disk"


# -- the reader: events into tft_hud -------------------------------------------


@pytest.mark.usefixtures("journal")
@pytest.mark.parametrize(("name", "value", "field", "shown"), [
    ("me.gold", "52", "gold", 52),
    ("me.gold", 0, "gold", 0),
    ("me.gold", 50.0, "gold", 50),
    ("me.gold", "50.0", "gold", 50),
    ("me.xp", {"level": 8.0}, "level", 8),
    ("me.level", "7", "level", 7),
    ("me.xp", '{"level":8,"current_xp":2,"xp_max":48}', "level", 8),
    ("me.xp", {"level": "8"}, "level", 8),
    ("me.health", "87", "hp", 87),
    ("match_info.round_type", '{"stage":"3-2","name":"PVP"}', "stage", "3-2"),
])
def test_an_event_shows_at_once(hud, name, value, field, shown):
    seen = hud.generation()
    _post(_info(name, value))
    assert hud.generation() != seen, "a waiting stream wakes"
    fields = hud.block()["fields"]
    assert {k: (v["value"], v["src"], v["stale"]) for k, v in fields.items()} == {field: (shown, "gep", False)}


@pytest.mark.parametrize(("name", "value"), [
    ("me.gold", "lots"), ("me.gold", None), ("me.gold", 50.5), ("me.gold", "50.5"), ("me.gold", "NaN"),
    ("me.gold", float("nan")), ("me.gold", float("inf")), ("me.gold", 1000.0), ("me.gold", -1.0), ("me.gold", True),
    ("me.xp", "7"), ("me.xp", "{" * 3),
    ("match_info.round_type", {"stage": "9-9"}), ("board.board_pieces", {"cell_1": {"level": 2}}),
])
def test_a_value_that_is_not_one_is_logged_and_not_shown(journal, hud, name, value):
    assert _post(_info(name, value)).doc["kept"] is True
    assert len(_lines(journal)) == 1
    assert hud.block() is None


@pytest.mark.parametrize("ts", [0, None, "now", "an hour old", "from the future", float("nan")])
def test_a_replayed_or_undated_event_is_logged_and_not_shown(journal, hud, ts):
    """``npm run replay`` drains the spool of an earlier game into this one."""
    # Built here: a clock value in a parameter gives every xdist worker its own test id.
    ts = {"an hour old": (time.time() - 3600) * 1000, "from the future": (time.time() + 9e6) * 1000}.get(ts, ts)
    assert _post(_info("me.gold", 5, ts=ts)).code == 202
    assert len(_lines(journal)) == 1
    assert hud.block() is None


# -- through the real server ---------------------------------------------------


@pytest.mark.parametrize(("headers", "code", "kept"), [
    ({}, 202, 1),
    ({"Origin": "https://attacker.example"}, 403, 0),
    ({"Referer": "https://attacker.example/page"}, 403, 0),
    ({"Host": "attacker.example"}, 421, 0),
    ({"Host": "attacker.example", "Origin": "http://attacker.example"}, 421, 0),
])
def test_the_shared_post_guard_covers_the_route(journal, hud, headers, code, kept):
    """A web page in the player's browser must not reach the route."""
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.daemon_threads = True
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    conn = http.client.HTTPConnection("127.0.0.1", server.server_address[1], timeout=fleet_test_guard.budget(10.0))
    try:
        conn.request("POST", PATH, json.dumps(_info("me.gold", 7)), {"Content-Type": "application/json", **headers})
        reply = conn.getresponse()
        reply.read()
    finally:
        conn.close()
        server.shutdown()
        server.server_close()
        thread.join(fleet_test_guard.budget(10.0))
    assert reply.status == code
    assert len(_lines(journal)) == kept
    assert (hud.block() is not None) is bool(kept)
