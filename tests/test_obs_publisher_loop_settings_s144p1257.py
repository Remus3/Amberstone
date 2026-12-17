"""The OBS publisher loop reads its obs block through one vetted parse (S144-P-1257).

S144-T-919 (filed by the true-audit lane) named the root causes in
``core/obs_publisher.py`` ``OBSPublisher._async_loop``: it took the obs block
of config/coach_settings.json raw - ``int(port)``, ``float(interval_s)`` and
``float(frame_timeout_s)`` (so "abc" or null raised before the loop and
killed the publisher, NaN or Infinity reached ``asyncio.sleep``, and 0 or a
negative interval spun the loop), ``bool(frame_source)`` (so the string
"false" turned the keep-warm grab ON while the frame facade, which only
honours a JSON true since S144-T-916, refused the frames), a non-str password
(a TypeError inside the handshake) and an unvetted host spliced into the URL.
Two siblings in the same module: ``_load_obs_config`` handed a non-object obs
block ("obs": "on") straight to ``start_background``, which raised
AttributeError on ``.get``; and ``start_background`` started on any truthy
``enabled``, so "enabled": "false" turned the publisher on.

The fix routes the loop through ``core.obs_frame_source.loop_settings``, built
on the helpers the facade already vets its own config with (S144-T-913..916),
returns {} for a non-object obs block, and starts only on a JSON true.
"""
from __future__ import annotations

import asyncio
import json
import math

import pytest

from core import obs_frame_source, obs_publisher
from tests._asyncio_isolation import run_coro

_DEFAULTS = {
    "url": "ws://127.0.0.1:4455",
    "password": "",
    "source_name": "RC State",
    "interval_s": 2.0,
    "frame_source_on": False,
    "frame_source_name": "Game Capture",
    "frame_width": 0,
    "frame_timeout_s": 1.5,
}


def test_an_empty_block_reads_every_default():
    assert obs_frame_source.loop_settings({}) == _DEFAULTS


def test_a_well_formed_block_is_honoured():
    """Positive control: every key as the template writes it, non-default values."""
    cfg = {"host": "localhost", "port": "4456", "password": "pw",
           "source_name": "Mine", "interval_s": 3.0, "frame_source": True,
           "frame_source_name": "Cap", "frame_timeout_s": 2.5,
           "frame_width": 640}
    assert obs_frame_source.loop_settings(cfg) == {
        "url": "ws://localhost:4456", "password": "pw", "source_name": "Mine",
        "interval_s": 3.0, "frame_source_on": True, "frame_source_name": "Cap",
        "frame_width": 640, "frame_timeout_s": 2.5}


@pytest.mark.parametrize("raw", ["false", "true", 1, "yes", [1], {"a": 1}])
def test_only_a_json_true_turns_the_keep_warm_grab_on(raw):
    assert obs_frame_source.loop_settings({"frame_source": raw})["frame_source_on"] is False


@pytest.mark.parametrize("raw", [math.nan, math.inf, -math.inf, "abc", None, True, [1], {}])
def test_an_unusable_interval_reads_the_default(raw):
    assert obs_frame_source.loop_settings({"interval_s": raw})["interval_s"] == 2.0


@pytest.mark.parametrize(("raw", "want"), [(0, 0.5), (-1, 0.5), (0.1, 0.5), ("1.5", 1.5), (1e9, 60.0)])
def test_the_interval_is_clamped(raw, want):
    assert obs_frame_source.loop_settings({"interval_s": raw})["interval_s"] == want


@pytest.mark.parametrize(("raw", "want"), [(math.nan, 1.5), (math.inf, 1.5), ("x", 1.5), (None, 1.5), (100, 5.0), (0, 0.05)])
def test_the_frame_timeout_is_finite_and_clamped(raw, want):
    assert obs_frame_source.loop_settings({"frame_timeout_s": raw})["frame_timeout_s"] == want


@pytest.mark.parametrize("port", ["abc", None, 0, 70000, True, 1.5, [1], ""])
def test_an_unusable_port_refuses(port):
    assert obs_frame_source.loop_settings({"port": port}) is None


@pytest.mark.parametrize("host", ["a/b", "x@y", "h ost", 5, None, ""])
def test_an_unusable_host_refuses(host):
    assert obs_frame_source.loop_settings({"host": host}) is None


@pytest.mark.parametrize(("raw", "want"), [(1234, "1234"), (None, ""), ([1], ""), (True, ""), ("s", "s")])
def test_the_password_is_text(raw, want):
    assert obs_frame_source.loop_settings({"password": raw})["password"] == want


@pytest.mark.parametrize("raw", [5, "", "  ", None, ["RC"]])
def test_an_unusable_text_source_name_reads_the_default(raw):
    assert obs_frame_source.loop_settings({"source_name": raw})["source_name"] == "RC State"


@pytest.mark.parametrize("cfg", [None, [], "obs", 5])
def test_a_non_object_block_refuses(cfg):
    assert obs_frame_source.loop_settings(cfg) is None


@pytest.mark.parametrize("block", ["on", [1], 5, True])
def test_load_obs_config_reads_a_non_object_block_as_absent(tmp_path, monkeypatch, block):
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "coach_settings.json").write_text(
        json.dumps({"obs": block}), encoding="utf-8")
    monkeypatch.setattr(obs_publisher, "_APP_DIR", tmp_path)
    assert obs_publisher._load_obs_config() == {}


def test_load_obs_config_keeps_an_object_block(tmp_path, monkeypatch):
    """Positive control for the case above: the same file shape with an object."""
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "coach_settings.json").write_text(
        json.dumps({"obs": {"enabled": True}}), encoding="utf-8")
    monkeypatch.setattr(obs_publisher, "_APP_DIR", tmp_path)
    assert obs_publisher._load_obs_config() == {"enabled": True}


class _FakeTask:
    def done(self):
        return False

    def cancel(self):
        pass


def _spawned_for(monkeypatch, block):
    import app._loop as _loop_mod

    spawned = []

    class _Sched:
        def spawn_task(self, coro):
            coro.close()
            spawned.append(1)
            return _FakeTask()

    monkeypatch.setattr(obs_publisher, "_load_obs_config", lambda: block)
    monkeypatch.setattr(_loop_mod, "get_loop", lambda: _Sched())
    obs_publisher.OBSPublisher().start_background()
    return len(spawned)


@pytest.mark.parametrize("enabled", ["false", "true", 1, [1]])
def test_start_background_starts_only_on_a_json_true(monkeypatch, enabled):
    assert _spawned_for(monkeypatch, {"enabled": enabled}) == 0


def test_start_background_starts_on_true(monkeypatch):
    """Positive control for the case above."""
    assert _spawned_for(monkeypatch, {"enabled": True}) == 1


def test_start_background_survives_a_non_object_block_on_disk(tmp_path, monkeypatch):
    """The real loader feeds start_background; "obs": "on" raised AttributeError before."""
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "coach_settings.json").write_text(
        json.dumps({"obs": "on"}), encoding="utf-8")
    monkeypatch.setattr(obs_publisher, "_APP_DIR", tmp_path)
    assert _spawned_for(monkeypatch, obs_publisher._load_obs_config()) == 0


class _FakeWS:
    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False


def _drive_one_tick(monkeypatch, cfg):
    """Run the real _async_loop for one tick against fakes; return what it did."""
    seen = {"connect": [], "identify": [], "text": [], "grab": []}
    pub = obs_publisher.OBSPublisher()

    def _connect(url, **_kw):
        seen["connect"].append(url)
        return _FakeWS()

    async def _identify(_self, _ws, password):
        seen["identify"].append(password)
        return True

    async def _set_text(_self, _ws, source_name, text):
        seen["text"].append((source_name, text))
        pub._stop.set()

    async def _drain(_self, _ws):
        return None

    async def _grab(_ws, name, **kw):
        seen["grab"].append((name, kw.get("timeout_s"), kw.get("image_width")))

    monkeypatch.setattr(obs_publisher.websockets, "connect", _connect)
    monkeypatch.setattr(obs_publisher.OBSPublisher, "_identify", _identify)
    monkeypatch.setattr(obs_publisher.OBSPublisher, "_set_text", _set_text)
    monkeypatch.setattr(obs_publisher.OBSPublisher, "_drain_pending", _drain)
    monkeypatch.setattr(obs_publisher, "grab_source_screenshot", _grab)
    monkeypatch.setattr(obs_publisher, "_render_state", lambda: "state")
    run_coro(asyncio.wait_for(pub._async_loop(cfg), timeout=10))
    return seen


def test_the_loop_does_not_grab_when_frame_source_is_the_string_false(monkeypatch):
    seen = _drive_one_tick(monkeypatch, {"frame_source": "false", "interval_s": 0})
    assert seen["text"] == [("RC State", "state")]
    assert seen["grab"] == []


def test_the_loop_grabs_with_vetted_values_when_frame_source_is_true(monkeypatch):
    """Positive control: the same tick with a JSON true grabs, using the clamped timeout."""
    seen = _drive_one_tick(monkeypatch, {"frame_source": True, "frame_timeout_s": math.inf,
                                         "frame_width": "junk", "password": 1234,
                                         "interval_s": math.nan})
    assert seen["connect"] == ["ws://127.0.0.1:4455"]
    assert seen["identify"] == ["1234"]
    assert seen["grab"] == [("Game Capture", 1.5, 0)]


@pytest.mark.parametrize("cfg", [{"port": "abc"}, {"port": None}, {"host": "a/b@c"}, {"interval_s": None, "port": 0}])
def test_an_unusable_endpoint_ends_the_loop_with_a_warning_and_no_connect(monkeypatch, caplog, cfg):
    seen = []
    monkeypatch.setattr(obs_publisher.websockets, "connect",
                        lambda url, **_kw: seen.append(url))
    pub = obs_publisher.OBSPublisher()
    with caplog.at_level("WARNING", logger=obs_publisher._log.name):
        run_coro(asyncio.wait_for(pub._async_loop(cfg), timeout=10))
    assert seen == []
    assert any("unusable host or port" in r.getMessage() for r in caplog.records)
