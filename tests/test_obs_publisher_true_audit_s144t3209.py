"""True-audit of core/obs_publisher.py (S144-T-3209..3214).

Each test drives the real publisher loop or helper against a fake
connection (no OBS, no network). Every value is hand-written.
"""
from __future__ import annotations

import asyncio
import json
import logging
import threading

import pytest
import websockets

from core import obs_publisher
from core.obs_publisher import OBSPublisher
from tests._asyncio_isolation import run_coro

_CFG = {"source_name": "Synthetic Text", "interval_s": 0.5}


class _WS:
    """Fake identified connection. `refuse` is how many SetInputSettings
    requests are refused first; `dead` makes recv raise ConnectionClosed."""

    def __init__(self, refuse=0, dead=False):
        self.refuse = refuse
        self.dead = dead
        self.texts: list = []
        self.queue: list = []

    async def send(self, raw):
        d = json.loads(raw)["d"]
        if d.get("requestType") != "SetInputSettings":
            return
        self.texts.append(d["requestData"]["inputSettings"]["text"])
        ok = len(self.texts) > self.refuse
        self.queue.append(json.dumps({"op": 7, "d": {
            "requestId": d["requestId"],
            "requestStatus": {"result": ok, "code": 100 if ok else 600}}}))

    async def recv(self):
        if self.queue:
            return self.queue.pop(0)
        if self.dead:
            raise websockets.exceptions.ConnectionClosedError(None, None)
        await asyncio.sleep(3600)
        return None


class _Conn:
    def __init__(self, ws):
        self.ws = ws

    async def __aenter__(self):
        return self.ws

    async def __aexit__(self, *exc):
        return False


def _drive(monkeypatch, connect, *, sleeps, identify=True, render=None):
    """Run the real loop until it has slept `sleeps` times; return (publisher, sleep durations)."""
    pub = OBSPublisher()
    slept: list = []
    real_sleep = asyncio.sleep

    async def _sleep(seconds, *_a):
        if seconds == 3600:
            await real_sleep(seconds)
            return
        slept.append(seconds)
        if len(slept) >= sleeps:
            pub._stop.set()
        await real_sleep(0)

    async def _identify(_ws, _password, event_subscriptions=0):
        return identify

    monkeypatch.setattr(obs_publisher.asyncio, "sleep", _sleep)
    monkeypatch.setattr(obs_publisher.websockets, "connect", connect)
    monkeypatch.setattr(obs_publisher, "_render_state", render or (lambda: "CLIENT"))
    monkeypatch.setattr(pub, "_identify", _identify)
    run_coro(asyncio.wait_for(pub._async_loop(dict(_CFG)), timeout=20), timeout=30)
    return pub, slept


def _warnings(caplog):
    return [r.getMessage() for r in caplog.records
            if r.name == "rc.obs_publisher" and r.levelno >= logging.WARNING]


# S144-T-3209: the state build does file, LCU and :2999 reads; it ran on the
# event loop the game pollers share.
def test_state_is_rendered_off_the_event_loop_thread(monkeypatch):
    seen: dict = {}
    ws = _WS()

    def _connect(_url, **_kw):
        seen["loop"] = threading.get_ident()
        return _Conn(ws)

    def _render():
        seen["render"] = threading.get_ident()
        return "CLIENT"

    _drive(monkeypatch, _connect, sleeps=1, render=_render)
    assert ws.texts == ["CLIENT"]
    assert seen["render"] != seen["loop"]


# S144-T-3210: a refused text push was discarded unread.
def test_refused_text_is_logged_once_and_sent_again(monkeypatch, caplog):
    ws = _WS(refuse=3)
    with caplog.at_level(logging.DEBUG, logger="rc.obs_publisher"):
        _drive(monkeypatch, lambda *_a, **_k: _Conn(ws), sleeps=6)
    # Three refusals, one accepted push, then silence while unchanged.
    assert ws.texts == ["CLIENT"] * 4
    hits = [m for m in _warnings(caplog) if "Synthetic Text" in m]
    assert len(hits) == 1
    assert "600" in hits[0]


def test_accepted_text_is_sent_once_and_never_warns(monkeypatch, caplog):
    ws = _WS()
    _drive(monkeypatch, lambda *_a, **_k: _Conn(ws), sleeps=4)
    assert ws.texts == ["CLIENT"]
    assert _warnings(caplog) == []


def test_another_requests_refusal_does_not_resend_the_text():
    pub = OBSPublisher()
    pub._last_pushed = "CLIENT"
    ws = _WS()
    for frame in ({"op": 7, "d": {"requestId": "rc-req-1",
                                  "requestStatus": {"result": False, "code": 600}}},
                  {"op": 7, "d": "junk"}, {"op": 7, "d": {"requestId": 7}},
                  {"op": 7, "d": {"requestId": "rc-text-1", "requestStatus": []}},
                  [1], None):
        ws.queue.append(json.dumps(frame))
    ws.queue.append(b"\xff not json")
    assert run_coro(pub._drain_pending(ws)) is True
    assert ws.queue == []
    assert pub._last_pushed == "CLIENT"


# S144-T-3211: a dead connection was noticed only when the text next changed.
def test_dead_connection_reconnects_while_the_text_is_unchanged(monkeypatch):
    conns = [_WS(dead=True), _WS()]
    used: list = []

    def _connect(_url, **_kw):
        used.append(conns[len(used)])
        return _Conn(used[-1])

    _, slept = _drive(monkeypatch, _connect, sleeps=2)
    assert len(used) == 2
    assert slept[0] == obs_publisher._BACKOFF_AFTER_DROP_S
    assert conns[1].texts == ["CLIENT"]


# S144-T-3212: a peer that never stops sending held the drain, and the loop, forever.
def test_drain_is_bounded_against_a_peer_that_never_stops(monkeypatch):
    monkeypatch.setattr(obs_publisher, "_DRAIN_MAX_S", 0.1, raising=False)

    class _Flood:
        async def recv(self):
            await asyncio.sleep(0.001)
            return "{}"

    async def _go():
        return await asyncio.wait_for(OBSPublisher()._drain_pending(_Flood()), timeout=3)

    assert run_coro(_go()) is True


# S144-T-3213: the module says an auth failure logs once; it logged on every retry.
def test_auth_failure_warns_once_per_outage(monkeypatch, caplog):
    _drive(monkeypatch, lambda *_a, **_k: _Conn(_WS()), sleeps=4, identify=False)
    assert len([m for m in _warnings(caplog) if "auth failed" in m]) == 1


def test_missing_password_warns_once_per_publisher_outage(caplog):
    hello = json.dumps({"op": 0, "d": {"authentication": {"salt": "s", "challenge": "c"}}})
    pub = OBSPublisher()
    for _ in range(3):
        ws = _WS()
        ws.queue.append(hello)
        assert run_coro(pub._identify(ws, "")) is False
    assert len([m for m in _warnings(caplog) if "requires a password" in m]) == 1


def test_same_unexpected_error_warns_once_and_a_new_type_warns_again(monkeypatch, caplog):
    errors = [ValueError("a"), ValueError("a"), ValueError("a"), KeyError("b")]

    def _connect(*_a, **_k):
        raise errors.pop(0)

    _drive(monkeypatch, _connect, sleeps=4)
    assert len([m for m in _warnings(caplog) if "unexpected error" in m]) == 2


def test_a_new_outage_after_a_good_connection_warns_again(monkeypatch, caplog):
    steps = [ValueError("a"), _WS(dead=True), ValueError("a")]

    def _connect(*_a, **_k):
        step = steps.pop(0)
        if isinstance(step, Exception):
            raise step
        return _Conn(step)

    _drive(monkeypatch, _connect, sleeps=3)
    assert len([m for m in _warnings(caplog) if "unexpected error" in m]) == 2


# S144-T-3214: malformed replies on the request lane.
@pytest.mark.parametrize("junk", ["text", [1], 5])
def test_a_malformed_reply_does_not_abandon_the_request(junk):
    class _Echo:
        def __init__(self):
            self.queue = [json.dumps({"op": 7, "d": junk})]

        async def send(self, raw):
            rid = json.loads(raw)["d"]["requestId"]
            self.queue.append(json.dumps({"op": 7, "d": {"requestId": rid, "good": 1}}))

        async def recv(self):
            return self.queue.pop(0)

    reply = run_coro(obs_publisher.request_response(_Echo(), "GetVersion"))
    assert reply is not None
    assert reply["good"] == 1


def test_text_that_is_not_base64_is_not_a_frame():
    assert obs_publisher._decode_image_data("not ready!!!") is None
    assert obs_publisher._decode_image_data("data:image/jpg;base64,QUJD") == b"ABC"
