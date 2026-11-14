"""Lane 8 true-audit (session 144, cycle 423) of agents/agent2_backend/ws_server.py.

The session 124 pass (tests/test_ws_server_true_audit.py, W1-W7) pinned the
relay's lifecycle, handshake and parse paths. This pass reproduces what is left
on the FANOUT side, the half every live frame crosses:

  S144-T-1470  the fanout encoded with json.dumps' default allow_nan=True, so a
      NaN / Infinity / -Infinity value (an /ingest frame may carry the bare
      tokens, and 1e999 parses to inf) went out as a bare token that is not
      JSON. The dashboard's /push handler (web/js/main.js onmessage) runs
      JSON.parse in a try and RETURNS on a throw, so the WHOLE frame was
      dropped without a trace - and the last-frame replay on connect sent the
      same bytes again. A non-finite value now goes out as null, the
      JSON.stringify convention.
  S144-T-1471  one subscriber whose send raised anything but ConnectionClosed /
      RuntimeError / TimeoutError (a websockets InvalidState is an
      AssertionError, a ProtocolError is neither; an OSError) escaped the
      gather: the broadcast raised AFTER the other subscribers had the frame,
      the bad subscriber was never evicted, so every later broadcast - the
      heartbeat included - raised the same way for the life of the process,
      and an /ingest-driven broadcast killed the producer connection with it.
      Fault-injected: no live send has been measured raising one of these.
  S144-T-1472  a non-Mapping payload was fanned out to every subscriber and only
      THEN raised AttributeError (payload.get), so a caller that retries a
      raising broadcast (agents/agent2_backend/file_ingest.py) delivered it
      twice. It is now a TypeError before any send.

Every coroutine runs through tests._asyncio_isolation.run_coro; the module's
file loggers are replaced by an in-memory handler, so no test writes logs/ws/.
"""
from __future__ import annotations

import asyncio
import json
import logging
import time

import pytest
import websockets
from websockets.asyncio.client import connect
from websockets.protocol import State

from agents.agent2_backend import ws_server
from tests._asyncio_isolation import run_coro
from tests._timing_budget import fleet_test_guard


class _ListHandler(logging.Handler):
    def __init__(self) -> None:
        super().__init__(level=logging.DEBUG)
        self.records: list[logging.LogRecord] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.records.append(record)

    def messages(self) -> list[str]:
        return [r.getMessage() for r in self.records]


@pytest.fixture
def logs(monkeypatch):
    handler = _ListHandler()

    def _fake_build(name, _path):
        # An UNREGISTERED Logger, so no global logging state changes.
        lg = logging.Logger(f"test_ws_server_true_audit_s144t1470.{name}", logging.DEBUG)
        lg.addHandler(handler)
        lg.propagate = False
        return lg

    monkeypatch.setattr(ws_server, "_build_logger", _fake_build)
    return handler


def _run(coro, timeout=30.0):
    return run_coro(coro, timeout=timeout)


async def _serve(body):
    srv = ws_server.WSServer(host="127.0.0.1", port=0, origin_hosts=())
    await srv.start()
    try:
        port = srv._server.sockets[0].getsockname()[1]
        return await body(srv, f"ws://127.0.0.1:{port}")
    finally:
        await srv.stop()


def _reject_constant(token: str):
    raise ValueError(f"non-JSON token {token!r}")


def _strict_loads(text: str):
    """What a browser's JSON.parse accepts: no NaN / Infinity tokens."""
    return json.loads(text, parse_constant=_reject_constant)


async def _recv_strict(ws, timeout=2.0):
    return _strict_loads(await asyncio.wait_for(ws.recv(), timeout))


async def _wait_for(pred, timeout=5.0, step=0.01):
    deadline = time.monotonic() + fleet_test_guard.budget(timeout)
    while time.monotonic() < deadline:
        if pred():
            return True
        await asyncio.sleep(step)
    return pred()


class _FakeTransport:
    def __init__(self) -> None:
        self.aborted = False

    def abort(self) -> None:
        self.aborted = True


class _FakeWS:
    """A push subscriber double; ``send_exc`` is raised by every send."""

    def __init__(self, send_exc=None):
        self.send_exc = send_exc
        self.sent: list[str] = []
        self.close_calls: list[tuple[int, str]] = []
        self.remote_address = ("127.0.0.1", 50001)
        self.transport = _FakeTransport()

    async def send(self, msg):
        if self.send_exc is not None:
            raise self.send_exc
        self.sent.append(msg)

    async def close(self, code=1000, reason=""):
        self.close_calls.append((code, reason))


# ---------------------------------------------------------------- S144-T-1470


@pytest.mark.parametrize(
    ("token", "expected"),
    [
        ("NaN", None),
        ("Infinity", None),
        ("-Infinity", None),
        ("1e999", None),
        ("1.5", 1.5),
    ],
)
def test_t1470_ingest_non_finite_number_reaches_push_as_strict_json(logs, token, expected):
    async def body(srv, base):
        async with connect(base + "/push") as sub, connect(base + "/ingest") as ing:
            assert await _wait_for(lambda: srv.push_subscribers == 1)
            await ing.send(f'{{"type": "state", "v": {token}, "deep": [{{"w": {token}}}]}}')
            got = await _recv_strict(sub)
            assert got["v"] == expected
            assert got["deep"] == [{"w": expected}]
            assert got["type"] == "state"
            assert ing.state is State.OPEN

    _run(_serve(body))


def test_t1470_last_frame_replay_on_connect_is_strict_json(logs):
    async def body(srv, base):
        async with connect(base + "/ingest") as ing:
            await ing.send('{"type": "state", "v": NaN, "n": 7}')
            assert await _wait_for(lambda: srv.last_frame is not None)
        async with connect(base + "/push") as sub:
            got = await _recv_strict(sub)
            assert got["v"] is None and got["n"] == 7

    _run(_serve(body))


def test_t1470_internal_broadcast_with_non_finite_floats_is_strict_json(logs):
    async def body():
        srv = ws_server.WSServer(host="127.0.0.1", port=0, origin_hosts=())
        sub = _FakeWS()
        srv._push_clients.add(sub)
        payload = {
            "type": "health",
            "a": float("nan"),
            "b": [float("inf"), 2.5, {"c": float("-inf")}],
            "d": (1.0, float("nan")),
        }
        n = await srv.broadcast_push(payload)
        assert n == 1
        got = _strict_loads(sub.sent[0])
        assert got == {"type": "health", "a": None, "b": [None, 2.5, {"c": None}],
                       "d": [1.0, None]}
        # The caller's payload is not rewritten in place.
        assert payload["a"] != payload["a"]  # still NaN

    _run(body())


def test_t1470_finite_payload_bytes_are_unchanged(logs):
    async def body():
        srv = ws_server.WSServer(host="127.0.0.1", port=0, origin_hosts=())
        sub = _FakeWS()
        srv._push_clients.add(sub)
        payload = {"type": "state", "x": 1, "y": [0.1, "s", None, True]}
        await srv.broadcast_push(payload)
        assert sub.sent == [json.dumps(payload)]

    _run(body())


def test_t1470_deeply_nested_non_finite_payload_still_encodes(logs):
    # The fallback must not recurse in Python: a 1500-deep frame that the C
    # json scanner and encoder both handle would overflow a Python walk.
    depth = 1500

    async def body():
        srv = ws_server.WSServer(host="127.0.0.1", port=0, origin_hosts=())
        sub = _FakeWS()
        srv._push_clients.add(sub)
        nested = json.loads("[" * depth + "NaN" + "]" * depth)
        await srv.broadcast_push({"type": "state", "deep": nested})
        text = sub.sent[0]
        assert "NaN" not in text and "null" in text
        _strict_loads(text)

    _run(body())


# ---------------------------------------------------------------- S144-T-1471


@pytest.mark.parametrize(
    "exc",
    [
        websockets.exceptions.InvalidState("not open"),
        websockets.exceptions.ProtocolError("bad state"),
        OSError("transport gone"),
    ],
    ids=["InvalidState", "ProtocolError", "OSError"],
)
def test_t1471_one_failing_subscriber_is_evicted_not_raised(logs, exc):
    async def body():
        srv = ws_server.WSServer(host="127.0.0.1", port=0, origin_hosts=())
        ok, bad = _FakeWS(), _FakeWS(send_exc=exc)
        srv._push_clients.update({ok, bad})
        n1 = await srv.broadcast_push({"type": "state", "i": 1})
        n2 = await srv.broadcast_push({"type": "state", "i": 2})
        assert (n1, n2) == (1, 1)
        assert srv._push_clients == {ok}
        assert [json.loads(m)["i"] for m in ok.sent] == [1, 2]
        assert await _wait_for(lambda: bad.close_calls, timeout=2.0)
        assert bad.close_calls[0][0] == 1011

    _run(body())
    # The eviction is logged with the exception type, not swallowed silently.
    assert any(type(exc).__name__ in m for m in logs.messages()), logs.messages()


def test_t1471_failing_subscriber_does_not_kill_the_ingest_producer(logs):
    async def body(srv, base):
        bad = _FakeWS(send_exc=websockets.exceptions.InvalidState("not open"))
        async with connect(base + "/push") as sub, connect(base + "/ingest") as ing:
            assert await _wait_for(lambda: srv.push_subscribers == 1)
            srv._push_clients.add(bad)
            await ing.send(json.dumps({"type": "state", "i": 1}))
            assert (await _recv_strict(sub))["i"] == 1
            await ing.send(json.dumps({"type": "state", "i": 2}))
            assert (await _recv_strict(sub))["i"] == 2
            assert ing.state is State.OPEN
            assert bad not in srv._push_clients

    _run(_serve(body))


# ---------------------------------------------------------------- S144-T-1472


@pytest.mark.parametrize(
    "payload",
    [["type", "x"], "heartbeat", 3, None],
    ids=["list", "str", "int", "None"],
)
def test_t1472_non_mapping_payload_raises_before_any_send(logs, payload):
    async def body():
        srv = ws_server.WSServer(host="127.0.0.1", port=0, origin_hosts=())
        sub = _FakeWS()
        srv._push_clients.add(sub)
        with pytest.raises(TypeError):
            await srv.broadcast_push(payload)
        assert sub.sent == []
        assert srv._push_clients == {sub}

    _run(body())


def test_t1472_unserialisable_payload_raises_before_any_send(logs):
    async def body():
        srv = ws_server.WSServer(host="127.0.0.1", port=0, origin_hosts=())
        sub = _FakeWS()
        srv._push_clients.add(sub)
        with pytest.raises(TypeError):
            await srv.broadcast_push({"type": "state", "when": object()})
        assert sub.sent == []

    _run(body())
