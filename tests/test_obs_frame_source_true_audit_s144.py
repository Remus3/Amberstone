"""s144 true-audit (S144-T-911..918): core/obs_frame_source.py hardening.

The sync OBS frame facade was audited across all seven dimensions. Each
regression test below failed on the pre-audit file and names the weakness
it pins; the round-trip and pass-through tests pin behaviour that already
held, so the hardening cannot drift it.

  * S144-T-911 - a system HTTP proxy (HTTP_PROXY in the environment) routed
    the one-shot loopback round trip to OBS through that proxy, so every
    flag-on fetch failed as "ws_error" while OBS sat on 127.0.0.1.
  * S144-T-912 - the websockets client's default 1 MiB message cap closed
    the connection on a native-resolution GetSourceScreenshot reply larger
    than that, so a big frame read as "no_reply".
  * S144-T-913 - frame_timeout_s was taken as written: 600 blocked the
    caller ten minutes, and Infinity (Python's json accepts it) made the
    join raise and left a worker that could wait forever.
  * S144-T-914 - frame_max_age_s was taken as written: Infinity or 1e9
    served a keep-warm frame of any age, a previous game's frame included.
  * S144-T-915 - a junk host or port (null, a bool, out of range, a URL
    fragment) went straight into the websocket URL and reached the network
    or read as "ws_error"; a numeric password raised TypeError inside the
    handshake; an Infinity frame_width raised OverflowError.
  * S144-T-916 - the string "false" (any non-empty string) turned the
    DEFAULT-OFF frame source ON.
  * S144-T-917 - every call while OBS hung spawned another abandoned worker
    thread; nothing bounded how many were in flight at once.
  * S144-T-918 - an abandoned worker's closing handshake waited the
    websockets default 10 s per connection.

The OBS side is a real loopback websockets server speaking the OBS-WS v5
handshake - no live OBS, no network beyond 127.0.0.1.

All authored content is 7-bit ASCII.
"""
from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import math
import random
import threading
import time

import pytest
from tests._asyncio_isolation import run_coro as _run_coro
from tests._module_view import bind_module_view

from core import obs_frame_source as ofs
from core import obs_publisher as pub


@pytest.fixture(autouse=True)
def _clean_slot_and_cfg():
    pub._reset_frame_slot()
    ofs._reset_for_tests()
    yield
    pub._reset_frame_slot()
    ofs._reset_for_tests()


def _auth_response(password: str, salt: str, challenge: str) -> str:
    secret = base64.b64encode(
        hashlib.sha256((password + salt).encode("utf-8")).digest()
    ).decode("ascii")
    return base64.b64encode(
        hashlib.sha256((secret + challenge).encode("utf-8")).digest()
    ).decode("ascii")


async def _fake_obs_fetch(cfg_extra: dict, image: bytes, *,
                          password: "str | None" = None,
                          timeout_s: float = 3.0):
    """Serve one fake OBS-WS v5 session on loopback and run _fetch_async."""
    from websockets.asyncio.server import serve

    async def handler(ws):
        hello: dict = {"op": 0, "d": {"rpcVersion": 1}}
        if password is not None:
            hello["d"]["authentication"] = {"salt": "s4lt",
                                            "challenge": "ch4llenge"}
        await ws.send(json.dumps(hello))
        ident = json.loads(await ws.recv())
        if password is not None:
            want = _auth_response(password, "s4lt", "ch4llenge")
            if ident.get("d", {}).get("authentication") != want:
                await ws.close(4009, "Authentication failed")
                return
        await ws.send(json.dumps({"op": 2, "d": {"negotiatedRpcVersion": 1}}))
        req = json.loads(await ws.recv())
        rid = req["d"]["requestId"]
        b64 = base64.b64encode(image).decode("ascii")
        await ws.send(json.dumps({"op": 7, "d": {
            "requestId": rid, "requestType": "GetSourceScreenshot",
            "requestStatus": {"result": True, "code": 100},
            "responseData": {"imageData": "data:image/jpg;base64," + b64}}}))
        await ws.wait_closed()

    async with serve(handler, "127.0.0.1", 0, max_size=None) as server:
        port = server.sockets[0].getsockname()[1]
        cfg = {"frame_source": True, "host": "127.0.0.1", "port": port}
        cfg.update(cfg_extra)
        return await ofs._fetch_async(cfg, timeout_s)


# ---------------------------------------------------------------------------
# characterization: the happy path against the fake server
# ---------------------------------------------------------------------------

def test_fake_obs_round_trip_returns_the_frame():
    got = _run_coro(_fake_obs_fetch({}, b"jpeg-bytes"))
    assert got == b"jpeg-bytes"
    assert pub.peek_frame(max_age_s=5.0) == b"jpeg-bytes"


# ---------------------------------------------------------------------------
# S144-T-911 - a system proxy never carries the OBS round trip
# ---------------------------------------------------------------------------

def test_t911_http_proxy_env_does_not_route_the_obs_round_trip(monkeypatch):
    # Port 9 on loopback is closed: a proxied connect is refused at once.
    for name in ("HTTP_PROXY", "http_proxy", "ALL_PROXY", "all_proxy"):
        monkeypatch.setenv(name, "http://127.0.0.1:9")
    for name in ("NO_PROXY", "no_proxy"):
        monkeypatch.delenv(name, raising=False)
    got = _run_coro(_fake_obs_fetch({}, b"through-no-proxy"))
    assert got == b"through-no-proxy"


# ---------------------------------------------------------------------------
# S144-T-912 - a native-resolution frame over 1 MiB still arrives
# ---------------------------------------------------------------------------

def test_t912_frame_reply_over_one_mib_is_received():
    image = random.Random(912).randbytes(1_200_000)  # b64 reply ~1.6 MB
    got = _run_coro(_fake_obs_fetch({}, image), timeout=30.0)
    assert isinstance(got, bytes)
    assert got == image


# ---------------------------------------------------------------------------
# S144-T-913 - the fetch timeout is finite and bounded
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("raw", [600, 1e9, float("inf"), float("nan"),
                                 True, "fast", None, [1]])
def test_t913_config_timeout_is_clamped_finite(monkeypatch, raw):
    seen: list = []
    monkeypatch.setattr(ofs, "_get_obs_cfg",
                        lambda: {"frame_source": True, "frame_timeout_s": raw})
    monkeypatch.setattr(ofs, "_fetch_once",
                        lambda cfg, t: seen.append(t) or b"x")
    assert ofs.get_obs_frame() == b"x"
    assert len(seen) == 1
    t = seen[0]
    assert isinstance(t, float)
    assert math.isfinite(t)
    assert 0.05 <= t <= ofs._MAX_TIMEOUT_S


@pytest.mark.parametrize("raw", [1e6, float("inf"), -3.0])
def test_t913_caller_timeout_is_clamped_finite(monkeypatch, raw):
    seen: list = []
    monkeypatch.setattr(ofs, "_get_obs_cfg", lambda: {"frame_source": True})
    monkeypatch.setattr(ofs, "_fetch_once",
                        lambda cfg, t: seen.append(t) or b"x")
    assert ofs.get_obs_frame(timeout_s=raw) == b"x"
    assert 0.05 <= seen[0] <= ofs._MAX_TIMEOUT_S


@pytest.mark.parametrize("raw", [float("inf"), float("-inf"), float("nan")])
def test_t913_non_finite_timeout_reads_the_default(monkeypatch, raw):
    seen: list = []
    monkeypatch.setattr(ofs, "_get_obs_cfg",
                        lambda: {"frame_source": True, "frame_timeout_s": raw})
    monkeypatch.setattr(ofs, "_fetch_once",
                        lambda cfg, t: seen.append(t) or b"x")
    ofs.get_obs_frame()
    assert seen == [ofs._DEFAULT_TIMEOUT_S]


@pytest.mark.parametrize("raw", [float("nan"), float("-inf")])
def test_t914_non_finite_max_age_reads_the_default(monkeypatch, raw):
    _plant_old_frame(0.5)
    monkeypatch.setattr(ofs, "_get_obs_cfg",
                        lambda: {"frame_source": True, "frame_max_age_s": raw})
    monkeypatch.setattr(ofs, "_fetch_once", lambda cfg, t: b"fetched")
    assert ofs.get_obs_frame() == b"old-game-frame"


def test_t913_sane_timeout_passes_through(monkeypatch):
    seen: list = []
    monkeypatch.setattr(ofs, "_get_obs_cfg",
                        lambda: {"frame_source": True, "frame_timeout_s": 2.5})
    monkeypatch.setattr(ofs, "_fetch_once",
                        lambda cfg, t: seen.append(t) or b"x")
    ofs.get_obs_frame()
    assert seen == [2.5]


# ---------------------------------------------------------------------------
# S144-T-914 - an old keep-warm frame is never served as current
# ---------------------------------------------------------------------------

def _plant_old_frame(age_s: float) -> None:
    with pub._frame_slot_lock:
        pub._frame_slot["data"] = b"old-game-frame"
        pub._frame_slot["mono"] = time.monotonic() - age_s


@pytest.mark.parametrize("raw", [float("inf"), 1e9, "forever"])
def test_t914_unbounded_max_age_never_serves_an_hour_old_frame(monkeypatch,
                                                                raw):
    _plant_old_frame(3600.0)
    monkeypatch.setattr(ofs, "_get_obs_cfg",
                        lambda: {"frame_source": True, "frame_max_age_s": raw})
    monkeypatch.setattr(ofs, "_fetch_once", lambda cfg, t: b"fresh")
    assert ofs.get_obs_frame() == b"fresh"


def test_t914_fresh_warm_frame_is_still_served(monkeypatch):
    _plant_old_frame(0.5)
    monkeypatch.setattr(ofs, "_get_obs_cfg",
                        lambda: {"frame_source": True, "frame_max_age_s": 3.0})
    monkeypatch.setattr(ofs, "_fetch_once", lambda cfg, t: b"fetched")
    assert ofs.get_obs_frame() == b"old-game-frame"


# ---------------------------------------------------------------------------
# S144-T-915 - junk connection config is refused before any connect
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("extra", [
    {"host": None}, {"host": 127}, {"host": ""}, {"host": "evil.example/x"},
    {"host": "a b"}, {"host": "user@127.0.0.1"},
    {"port": True}, {"port": 0}, {"port": 70000}, {"port": "abc"},
    {"port": 4455.5}, {"port": None},
])
def test_t915_bad_host_or_port_is_a_config_error(extra):
    cfg = {"frame_source": True, "host": "127.0.0.1", "port": 4455}
    cfg.update(extra)
    got = _run_coro(ofs._fetch_async(cfg, 0.5))
    assert isinstance(got, ofs._FetchFailure)
    assert got.reason == "error"


@pytest.mark.parametrize("cfg", [None, [1], "obs", 7])
def test_t915_non_dict_cfg_is_a_config_error(cfg):
    got = _run_coro(ofs._fetch_async(cfg, 0.5))
    assert isinstance(got, ofs._FetchFailure)
    assert got.reason == "error"


def test_t915_port_as_digit_string_is_accepted():
    got = _run_coro(_fake_obs_fetch({}, b"ok"))
    assert got == b"ok"
    params = ofs._conn_params({"host": "127.0.0.1", "port": "4455"})
    assert params is not None
    assert params[0] == "ws://127.0.0.1:4455"


def test_t915_underscore_hostname_is_accepted():
    params = ofs._conn_params({"host": "obs_box", "port": 4455})
    assert params is not None
    assert params[0] == "ws://obs_box:4455"


def test_t917_failed_thread_start_frees_the_slot(monkeypatch):
    class _NoStart:
        def __init__(self, *a, **k):
            pass

        def start(self):
            raise MemoryError("no thread")

    bind_module_view(monkeypatch, ofs, "threading", Thread=_NoStart)
    for _ in range(ofs._MAX_INFLIGHT + 2):
        got = ofs._fetch_once({}, 0.05)
        assert isinstance(got, ofs._FetchFailure)
        assert got.reason == "error"
    assert ofs._inflight_count() == 0


def test_t915_ipv6_loopback_host_is_bracketed():
    params = ofs._conn_params({"host": "::1", "port": 4455})
    assert params is not None
    assert params[0] == "ws://[::1]:4455"


def test_t915_numeric_password_authenticates():
    got = _run_coro(_fake_obs_fetch({"password": 123456}, b"authed",
                                    password="123456"))
    assert got == b"authed"


def test_t915_string_password_still_authenticates():
    got = _run_coro(_fake_obs_fetch({"password": "hunter2"}, b"authed",
                                    password="hunter2"))
    assert got == b"authed"


@pytest.mark.parametrize("width", [float("inf"), float("nan"), "wide", [3]])
def test_t915_junk_frame_width_still_fetches(width):
    got = _run_coro(_fake_obs_fetch({"frame_width": width}, b"native"))
    assert got == b"native"


# ---------------------------------------------------------------------------
# S144-T-916 - only a JSON true turns the frame source on
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("raw", ["false", "true", "0", 1, [1], {"on": 1}])
def test_t916_non_bool_flag_stays_off(monkeypatch, raw):
    monkeypatch.setattr(ofs, "_get_obs_cfg", lambda: {"frame_source": raw})
    monkeypatch.setattr(ofs, "_fetch_once", lambda cfg, t: b"leak")
    assert ofs.obs_frame_source_enabled() is False
    assert ofs.get_obs_frame() is None


def test_t916_true_flag_is_on(monkeypatch):
    monkeypatch.setattr(ofs, "_get_obs_cfg", lambda: {"frame_source": True})
    monkeypatch.setattr(ofs, "_fetch_once", lambda cfg, t: b"on")
    assert ofs.obs_frame_source_enabled() is True
    assert ofs.get_obs_frame() == b"on"


# ---------------------------------------------------------------------------
# S144-T-917 - abandoned workers are capped, not stacked
# ---------------------------------------------------------------------------

def test_t917_hung_workers_are_capped(monkeypatch):
    release = threading.Event()
    started: list = []

    async def _hang(cfg, timeout_s):
        started.append(1)
        # release is a threading.Event set from the test thread, so an
        # asyncio.Event cannot stand in for it; poll it with an explicit exit.
        while True:
            if release.is_set():
                return
            await asyncio.sleep(0.01)

    monkeypatch.setattr(ofs, "_fetch_async", _hang)
    monkeypatch.setattr(ofs, "_JOIN_GRACE_S", 0.0)
    try:
        reasons = [ofs._fetch_once({}, 0.05) for _ in range(6)]
        assert all(isinstance(r, ofs._FetchFailure) for r in reasons)
        assert {r.reason for r in reasons} == {"timeout"}
        assert ofs._inflight_count() == ofs._MAX_INFLIGHT
        wait = time.monotonic() + 5.0
        while len(started) < ofs._MAX_INFLIGHT and time.monotonic() < wait:
            time.sleep(0.01)
        assert len(started) == ofs._MAX_INFLIGHT
    finally:
        release.set()
    deadline = time.monotonic() + 5.0
    while ofs._inflight_count() and time.monotonic() < deadline:
        time.sleep(0.01)
    assert ofs._inflight_count() == 0


def test_t917_slot_frees_after_worker_finishes(monkeypatch):
    async def _quick(cfg, timeout_s):
        return b"q"

    monkeypatch.setattr(ofs, "_fetch_async", _quick)
    for _ in range(ofs._MAX_INFLIGHT + 3):
        assert ofs._fetch_once({}, 0.5) == b"q"
    assert ofs._inflight_count() == 0


# ---------------------------------------------------------------------------
# S144-T-911 / 912 / 918 - the connect options, read off the real call
# ---------------------------------------------------------------------------

def test_t918_connect_options_bound_close_size_and_proxy():
    kwargs = ofs._connect_kwargs(1.5)
    assert kwargs["proxy"] is None
    assert kwargs["max_size"] >= 16 * 1024 * 1024
    assert 0 < kwargs["close_timeout"] <= 2.0
    assert 0 < kwargs["open_timeout"] <= 4.0
