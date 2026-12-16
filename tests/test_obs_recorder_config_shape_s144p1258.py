"""S144-P-1258 (S144-T-919 remainder, recorder config half): core/obs_recorder.py
reads its obs block through vetted parses.

Measured 2026-12-16 at lane/repo HEAD 83b67e1a12:
- _default_session_factory spliced the host raw and did int(port), so
  {"port": "abc"} raised ValueError, {"host": "a/b@c"} connected to
  ws://a/b@c:4455, {"host": null} to ws://None:4455, {"port": true} to port 1,
  {"port": 70000} to port 70000, and an integer password reached identify as
  an int (TypeError in the handshake).
- _int_cfg raised OverflowError for a JSON Infinity (json.loads accepts it), so
  ObsRecorder() itself raised, and read true as 1.
- poll_s Infinity (or any huge finite value) made run() never tick again, and
  poll_s true read as 1.0.

The factory now takes url and password from core.obs_frame_source.loop_settings
(the publisher's vetted parse, S144-P-1257); an unusable host or port returns
None before any connect. Every test here runs against fakes: no OBS, no socket,
no config file is touched.
"""
from __future__ import annotations

import math
import types

import pytest

from core import obs_publisher
from core import obs_recorder as orc
from tests._asyncio_isolation import run_coro

_INF = float("inf")
_NAN = float("nan")


class _FakeWs:
    async def close(self) -> None:
        return None


@pytest.fixture
def fake_obs(monkeypatch: pytest.MonkeyPatch) -> dict:
    """Record every connect URL and identify password; never open a socket."""
    seen: dict = {"urls": [], "passwords": []}

    async def connect(url: str, **_kw: object) -> _FakeWs:
        seen["urls"].append(url)
        return _FakeWs()

    async def identify(_ws: object, password: object, _events: int = 0) -> bool:
        seen["passwords"].append(password)
        return True

    monkeypatch.setitem(__import__("sys").modules, "websockets",
                        types.SimpleNamespace(connect=connect))
    monkeypatch.setattr(obs_publisher, "identify", identify)
    return seen


def _factory(cfg: object) -> object:
    return run_coro(orc._default_session_factory(cfg, lambda _e: None))


@pytest.mark.parametrize("cfg", [
    {"port": "abc"},
    {"port": None},
    {"port": True},
    {"port": 0},
    {"port": 70000},
    {"port": 4455.5},
    {"port": _INF},
    {"host": "a/b@c"},
    {"host": None},
    {"host": 5},
    {"host": "rc host"},
    "not-an-object",
    None,
])
def test_unusable_endpoint_never_connects(fake_obs: dict, cfg: object) -> None:
    assert _factory(cfg) is None
    assert fake_obs["urls"] == []


@pytest.mark.parametrize(("cfg", "url"), [
    ({}, "ws://127.0.0.1:4455"),
    ({"host": "127.0.0.1", "port": 4460}, "ws://127.0.0.1:4460"),
    ({"port": "4461"}, "ws://127.0.0.1:4461"),
    ({"port": 4462.0}, "ws://127.0.0.1:4462"),
    ({"host": "::1"}, "ws://[::1]:4455"),
    ({"host": "rc-host"}, "ws://rc-host:4455"),
])
def test_usable_endpoint_connects(fake_obs: dict, cfg: dict, url: str) -> None:
    """Positive control: the template and live shapes connect as before."""
    assert _factory(cfg) is not None
    assert fake_obs["urls"] == [url]


@pytest.mark.parametrize(("raw", "text"), [
    ("s3cret", "s3cret"),
    (1234, "1234"),
    (None, ""),
    (True, ""),
    (["x"], ""),
    ({"a": 1}, ""),
    (1.5, ""),
])
def test_password_reaches_identify_as_text(fake_obs: dict, raw: object, text: str) -> None:
    assert _factory({"password": raw}) is not None
    assert fake_obs["passwords"] == [text]
    assert all(isinstance(p, str) for p in fake_obs["passwords"])


@pytest.mark.parametrize("raw", [_INF, -_INF, _NAN, True, False, None, "x", [], {}, 0, -3])
def test_int_cfg_junk_reads_default(raw: object) -> None:
    for key in ("liveclient_failures_to_stop", "obs_failures_to_stop", "stall_polls"):
        assert orc._int_cfg({key: raw}, key) == orc._DEFAULTS[key]


@pytest.mark.parametrize(("raw", "want"), [(7, 7), ("7", 7), (7.9, 7)])
def test_int_cfg_usable_value_kept(raw: object, want: int) -> None:
    """Positive control: a positive integer, digit string or float still reads."""
    assert orc._int_cfg({"stall_polls": raw}, "stall_polls") == want


def test_infinite_failure_limit_does_not_break_the_constructor() -> None:
    rec = orc.ObsRecorder({"record": {"obs_failures_to_stop": _INF,
                                      "liveclient_failures_to_stop": _INF,
                                      "stall_polls": _INF}})
    assert rec._obs_limit == orc._DEFAULTS["obs_failures_to_stop"]
    assert rec._lc_limit == orc._DEFAULTS["liveclient_failures_to_stop"]
    assert rec._stall_polls == orc._DEFAULTS["stall_polls"]


@pytest.mark.parametrize(("raw", "want"), [
    (_INF, 1.0),
    (-_INF, 1.0),
    (_NAN, 1.0),
    (True, 1.0),
    (False, 1.0),
    (None, 1.0),
    ("x", 1.0),
    (1e9, 60.0),
    (0, 0.2),
    (-5, 0.2),
    (0.5, 0.5),
    ("2.5", 2.5),
    (3, 3.0),
])
def test_poll_s_is_finite_and_bounded(raw: object, want: float) -> None:
    poll = orc.ObsRecorder({"record": {"poll_s": raw}}).poll_s
    assert math.isfinite(poll)
    assert poll == pytest.approx(want)


def test_poll_s_cap_is_a_minute() -> None:
    assert math.isclose(orc._MAX_POLL_S, 60.0)


def test_template_shape_reads_its_own_values() -> None:
    """Positive control: the example config's record block reads unchanged."""
    rec = orc.ObsRecorder({"record": {"enabled": False, "obs_failures_to_stop": 5,
                                      "liveclient_failures_to_stop": 20,
                                      "stall_polls": 3, "poll_s": 1.0}})
    assert (rec._obs_limit, rec._lc_limit, rec._stall_polls, rec.poll_s) == (5, 20, 3, 1.0)
