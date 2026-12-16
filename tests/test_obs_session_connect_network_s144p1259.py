"""S144-P-1259 (S144-T-919, network half): the two long-lived OBS sessions
connect with no system proxy and a frame-sized message cap.

``core/obs_publisher.py`` ``OBSPublisher._async_loop`` and
``core/obs_recorder.py`` ``_default_session_factory`` both opened their
obs-websocket session with ``websockets.connect(url, open_timeout=4)``, so:

  * the websockets default ``proxy=True`` read HTTP_PROXY / ALL_PROXY from
    the environment and carried the loopback hop to OBS through that proxy
    (the one-shot frame fetch was fixed for this in S144-T-911);
  * the websockets default ``max_size`` of 1 MiB closed the connection on a
    larger reply, and the publisher's keep-warm grab asks OBS for a
    native-resolution screenshot over that same session (S144-T-912 fixed
    the one-shot fetch only).

Both now pass ``core.obs_frame_source.session_connect_kwargs()``: no proxy,
the facade's ``_MAX_MESSAGE_BYTES`` cap, and the same 4 s open bound as
before.

The OBS side is a real loopback websockets server speaking the OBS-WS v5
handshake - no live OBS, no network beyond 127.0.0.1. Port 9 on loopback is
closed, so a proxied connect is refused at once.

All authored content is 7-bit ASCII.
"""
from __future__ import annotations

import asyncio
import base64
import json
import random
import time

import pytest
from tests._asyncio_isolation import run_coro as _run_coro

from core import obs_frame_source as ofs
from core import obs_publisher as pub
from core import obs_recorder as rec

_BIG = 1_200_000  # base64 reply is about 1.6 MB, over the 1 MiB default


@pytest.fixture(autouse=True)
def _clean_slot():
    pub._reset_frame_slot()
    ofs._reset_for_tests()
    yield
    pub._reset_frame_slot()
    ofs._reset_for_tests()


@pytest.fixture
def proxy_env(monkeypatch):
    for name in ("HTTP_PROXY", "http_proxy", "ALL_PROXY", "all_proxy"):
        monkeypatch.setenv(name, "http://127.0.0.1:9")
    for name in ("NO_PROXY", "no_proxy"):
        monkeypatch.delenv(name, raising=False)


@pytest.fixture
def no_proxy_env(monkeypatch):
    for name in ("HTTP_PROXY", "http_proxy", "ALL_PROXY", "all_proxy",
                 "HTTPS_PROXY", "https_proxy"):
        monkeypatch.delenv(name, raising=False)


async def _handshake(ws) -> None:
    await ws.send(json.dumps({"op": 0, "d": {"rpcVersion": 1}}))
    await ws.recv()  # Identify (op 1); no password
    await ws.send(json.dumps({"op": 2, "d": {"negotiatedRpcVersion": 1}}))


def _reply(req: dict, image: bytes) -> dict:
    d = req.get("d", {})
    data = {}
    if d.get("requestType") == "GetSourceScreenshot":
        b64 = base64.b64encode(image).decode("ascii")
        data = {"imageData": "data:image/jpg;base64," + b64}
    return {"op": 7, "d": {"requestId": d.get("requestId"),
                           "requestType": d.get("requestType"),
                           "requestStatus": {"result": True, "code": 100},
                           "responseData": data}}


async def _publisher_grab(image: bytes) -> "bytes | None":
    """Run the real publisher loop against a fake OBS until a keep-warm frame
    lands (or 6 s pass); return the warm frame."""
    from websockets.asyncio.server import serve
    from websockets.exceptions import ConnectionClosed

    async def handler(ws):
        await _handshake(ws)
        try:
            while True:
                req = json.loads(await ws.recv())
                await ws.send(json.dumps(_reply(req, image)))
        except ConnectionClosed:
            return

    async with serve(handler, "127.0.0.1", 0, max_size=None) as server:
        port = server.sockets[0].getsockname()[1]
        publisher = pub.OBSPublisher()
        cfg = {"host": "127.0.0.1", "port": port, "frame_source": True,
               "frame_timeout_s": 4.0, "interval_s": 0.5}
        task = asyncio.ensure_future(publisher._async_loop(cfg))
        deadline = time.monotonic() + 6.0
        got = None
        while time.monotonic() < deadline and got is None:
            await asyncio.sleep(0.05)
            got = pub.peek_frame(max_age_s=30.0)
        publisher._stop.set()
        task.cancel()
        try:
            await task
        except (asyncio.CancelledError, Exception):  # noqa: BLE001
            pass
        return got


async def _recorder_event(payload: str) -> "tuple[bool, list]":
    """Open the recorder's real session against a fake OBS that sends one
    op 5 event; return (session opened, events seen)."""
    from websockets.asyncio.server import serve
    from websockets.exceptions import ConnectionClosed

    async def handler(ws):
        await _handshake(ws)
        await ws.send(json.dumps({"op": 5, "d": {
            "eventType": "RecordStateChanged",
            "eventData": {"outputActive": True, "blob": payload}}}))
        try:
            await ws.wait_closed()
        except ConnectionClosed:
            return

    seen: list = []
    async with serve(handler, "127.0.0.1", 0, max_size=None) as server:
        port = server.sockets[0].getsockname()[1]
        session = await rec._default_session_factory(
            {"host": "127.0.0.1", "port": port}, seen.append)
        if session is None:
            return False, seen
        try:
            deadline = time.monotonic() + 4.0
            while not seen and time.monotonic() < deadline:
                if not await session.pump(timeout_s=0.2):
                    break
        finally:
            await session.close()
        return True, seen


# ---------------------------------------------------------------------------
# the shared options
# ---------------------------------------------------------------------------

def test_session_connect_kwargs_bypass_the_proxy_and_lift_the_cap():
    kw = ofs.session_connect_kwargs()
    assert kw["proxy"] is None
    assert kw["max_size"] == ofs._MAX_MESSAGE_BYTES
    assert kw["max_size"] > _BIG * 2
    assert kw["open_timeout"] == 4.0


def test_session_connect_kwargs_is_a_fresh_dict():
    kw = ofs.session_connect_kwargs()
    kw["proxy"] = True
    assert ofs.session_connect_kwargs()["proxy"] is None


# ---------------------------------------------------------------------------
# the publisher session
# ---------------------------------------------------------------------------

def test_publisher_small_frame_round_trip(no_proxy_env):
    """Characterization / positive control for the fake server."""
    assert _run_coro(_publisher_grab(b"small-frame")) == b"small-frame"


def test_publisher_ignores_a_system_proxy(proxy_env):
    assert _run_coro(_publisher_grab(b"through-no-proxy")) == b"through-no-proxy"


def test_publisher_keep_warm_frame_over_one_mib_arrives(no_proxy_env):
    image = random.Random(919).randbytes(_BIG)
    assert _run_coro(_publisher_grab(image)) == image


# ---------------------------------------------------------------------------
# the recorder session
# ---------------------------------------------------------------------------

def test_recorder_small_event_round_trip(no_proxy_env):
    """Characterization / positive control for the fake server."""
    opened, seen = _run_coro(_recorder_event("x"))
    assert opened
    assert [e["eventType"] for e in seen] == ["RecordStateChanged"]


def test_recorder_ignores_a_system_proxy(proxy_env):
    opened, seen = _run_coro(_recorder_event("x"))
    assert opened
    assert len(seen) == 1


def test_recorder_event_over_one_mib_arrives(no_proxy_env):
    blob = "a" * (_BIG + 400_000)
    opened, seen = _run_coro(_recorder_event(blob))
    assert opened
    assert len(seen) == 1
    assert seen[0]["eventData"]["blob"] == blob
