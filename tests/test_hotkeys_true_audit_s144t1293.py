"""Lane 8 (true-audit) s144 cycle 388 - core/hotkeys.py.

core/hotkeys.py holds the coach registry every coach joins on start
(coaches/_base_coach.py BaseCoach.__init__ / shutdown, a live path) and the
Ctrl+Tab force-scan listener. Findings, each pinned below RED-first:

- S144-T-1293 the module docstring said Ctrl+Tab triggers a forced scan and the
  listener "runs as a daemon thread", but no shipped code calls start(): the
  one importer (app/__init__.py `_start_hotkeys`) was a dead import dropped on
  2026-05-01. The docstring now says the listener is dormant, and a guard keeps
  that sentence honest for as long as start() has no shipped caller.
- S144-T-1294 stop() then start() left TWO listener threads: the old one only
  re-read a shared `_running` flag that start() had set back to True, so every
  press fired two force scans. Each listener now owns its own stop event.
- S144-T-1295 with no GetAsyncKeyState at all (no ctypes.windll) the loop
  logged a WARNING and backed off forever - one line every 5 s, all day. It now
  logs once and ends.
- S144-T-1296 the glitch counter never reset after a good tick, so after six
  blips spread over any length of time every later blip cost the full 5 s
  back-off (the docstring promised a transient blip recovers fast).
- S144-T-1297 one try covered both per-coach signals, so a coach whose
  `_overlay` is not a dict (or whose ai_bar raises) never had `_last_vision`
  reset - no forced scan for that coach.
- S144-T-1298 a failed force_scan.json write was swallowed with `pass`: no log,
  and the TFT worker (which reads only the marker) silently missed the press.
  An OSError is now logged; anything else propagates.
- S144-T-1299 the cooldown was seeded with last_fire = 0.0 against
  time.monotonic(), so a press within 3 s of the monotonic origin was dropped.
- S144-T-1300 unregister_coach REBOUND the module list while register_coach
  appended to whatever list it had read: a registration landing between the
  comprehension and the rebind was lost. Both now run under one lock and
  mutate the list in place.
"""

from __future__ import annotations

import ast
import ctypes
import inspect
import logging
import subprocess
import threading
import time
import types
from pathlib import Path

import pytest

from core import hotkeys

_REPO = Path(__file__).resolve().parent.parent


# --------------------------------------------------------------------------
# helpers
# --------------------------------------------------------------------------

def _fake_windll(monkeypatch, key_state):
    """Install a fake ctypes.windll whose GetAsyncKeyState is ``key_state``."""
    fake = types.SimpleNamespace(
        user32=types.SimpleNamespace(GetAsyncKeyState=key_state))
    monkeypatch.setattr(ctypes, "windll", fake, raising=False)


class _Clock:
    """A fake ``time`` module: records sleeps and stops the loop after N."""

    def __init__(self, stop_after, mono=1000.0):
        self.sleeps = []
        self.stop_after = stop_after
        self.mono = mono
        self.stop = None

    def monotonic(self):
        return self.mono

    def time(self):
        return 1.7e9

    def sleep(self, seconds):
        self.sleeps.append(seconds)
        self.mono += seconds
        if len(self.sleeps) >= self.stop_after:
            self.stop()


def _run_loop_sync(monkeypatch, clock):
    """Run hotkeys._listen_loop in this thread until ``clock`` stops it."""
    ev = threading.Event()

    def _stop():
        ev.set()
        if hasattr(hotkeys, "_running"):
            hotkeys._running = False

    clock.stop = _stop
    monkeypatch.setattr(hotkeys, "time", clock)
    if inspect.signature(hotkeys._listen_loop).parameters:
        hotkeys._listen_loop(ev)
    else:  # pre-fix shape: a no-arg loop reading the module flag
        monkeypatch.setattr(hotkeys, "_running", True, raising=False)
        hotkeys._listen_loop()


def _listeners():
    return [t for t in threading.enumerate()
            if t.name == "HotkeyListener" and t.is_alive()]


@pytest.fixture
def no_listener():
    """Stop and reap every listener this test started."""
    yield
    hotkeys.stop()
    deadline = time.monotonic() + 3.0
    while _listeners() and time.monotonic() < deadline:
        if hasattr(hotkeys, "_running"):
            hotkeys._running = False
        time.sleep(0.02)


class _Coach:
    def __init__(self, overlay=None, last_vision=123.0):
        self._overlay = overlay
        self._last_vision = last_vision


# --------------------------------------------------------------------------
# S144-T-1293 - the dormant listener is documented as dormant
# --------------------------------------------------------------------------

_START_CALL = ("hotkeys.start(", "import start as", "import start\n",
               "hotkeys import start")


def _shipped_start_callers():
    out = subprocess.run(
        ["git", "ls-files", "*.py"], cwd=_REPO, capture_output=True,
        text=True, check=True, timeout=60,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
    hits = []
    for rel in out.split():
        if rel.startswith(("tests/", "agents/agent3_testing/")) or \
                rel == "core/hotkeys.py":
            continue
        try:
            text = (_REPO / rel).read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        if "hotkeys" in text and any(s in text for s in _START_CALL):
            hits.append(rel)
    return hits


def test_docstring_says_the_listener_is_not_started_while_nothing_starts_it():
    callers = _shipped_start_callers()
    doc = " ".join((hotkeys.__doc__ or "").split())
    if callers:
        pytest.skip(f"start() has shipped callers now: {callers}")
    assert "No shipped code calls start()" in doc, doc


# --------------------------------------------------------------------------
# S144-T-1294 - stop() then start() leaves one listener, not two
# --------------------------------------------------------------------------

def test_stop_then_start_leaves_exactly_one_listener(monkeypatch, tmp_path,
                                                     no_listener):
    monkeypatch.setattr(hotkeys, "_APP_DIR", tmp_path)
    _fake_windll(monkeypatch, lambda vk: 0)
    hotkeys.start()
    time.sleep(0.15)
    hotkeys.stop()
    hotkeys.start()
    # Wait (bounded) for the old thread to see its stop flag; pre-fix it
    # never does, so the count stays at two for the whole window.
    deadline = time.monotonic() + 3.0
    while len(_listeners()) > 1 and time.monotonic() < deadline:
        time.sleep(0.05)
    assert len(_listeners()) == 1, _listeners()


def test_start_twice_is_one_listener(monkeypatch, tmp_path, no_listener):
    monkeypatch.setattr(hotkeys, "_APP_DIR", tmp_path)
    _fake_windll(monkeypatch, lambda vk: 0)
    hotkeys.start()
    hotkeys.start()
    time.sleep(0.15)
    assert len(_listeners()) == 1


def test_stop_ends_the_listener(monkeypatch, tmp_path, no_listener):
    monkeypatch.setattr(hotkeys, "_APP_DIR", tmp_path)
    _fake_windll(monkeypatch, lambda vk: 0)
    hotkeys.start()
    time.sleep(0.1)
    hotkeys.stop()
    deadline = time.monotonic() + 2.0
    while _listeners() and time.monotonic() < deadline:
        time.sleep(0.02)
    assert _listeners() == []


# --------------------------------------------------------------------------
# S144-T-1295 - no GetAsyncKeyState: one warning, then the listener ends
# --------------------------------------------------------------------------

def test_absent_key_state_api_logs_once_and_ends(monkeypatch, caplog):
    monkeypatch.delattr(ctypes, "windll", raising=False)
    clock = _Clock(stop_after=6)
    with caplog.at_level(logging.WARNING, logger="rc.hotkeys"):
        _run_loop_sync(monkeypatch, clock)
    warnings = [r for r in caplog.records if r.name == "rc.hotkeys"
                and r.levelno >= logging.WARNING]
    assert len(warnings) == 1, [r.getMessage() for r in warnings]
    assert clock.sleeps == []


# --------------------------------------------------------------------------
# S144-T-1296 - a good tick resets the glitch back-off
# --------------------------------------------------------------------------

def test_glitch_backoff_resets_after_a_good_tick(monkeypatch):
    # Seven separate blips, each followed by healthy ticks. Every blip is a
    # FIRST failure after recovery, so each back-off is the short one.
    calls = {"n": 0}

    def key_state(vk):
        calls["n"] += 1
        # Two calls per tick (Ctrl, Tab). Fail on the first call of every
        # third tick.
        if calls["n"] % 6 == 1:
            raise OSError("driver hiccup")
        return 0

    _fake_windll(monkeypatch, key_state)
    clock = _Clock(stop_after=21)
    _run_loop_sync(monkeypatch, clock)
    backoffs = [s for s in clock.sleeps if s > 0.05]
    assert len(backoffs) >= 6, clock.sleeps
    assert max(backoffs) == pytest.approx(min(backoffs)), backoffs


def test_consecutive_glitches_still_back_off_and_cap(monkeypatch):
    def key_state(vk):
        raise OSError("down")

    _fake_windll(monkeypatch, key_state)
    clock = _Clock(stop_after=10)
    _run_loop_sync(monkeypatch, clock)
    assert clock.sleeps == sorted(clock.sleeps)
    assert clock.sleeps[0] < clock.sleeps[-1]
    assert max(clock.sleeps) == 5.0


# --------------------------------------------------------------------------
# S144-T-1297 - every coach gets its _last_vision reset
# --------------------------------------------------------------------------

@pytest.mark.parametrize("overlay", [None, "not-a-dict", 7, ["ai_bar"]])
def test_non_dict_overlay_still_resets_last_vision(monkeypatch, tmp_path,
                                                   overlay):
    monkeypatch.setattr(hotkeys, "_APP_DIR", tmp_path)
    coach = _Coach(overlay=overlay)
    monkeypatch.setattr(hotkeys, "_coaches", [coach])
    hotkeys._trigger_force_scan()
    assert coach._last_vision == 0.0


def test_raising_ai_bar_still_resets_last_vision(monkeypatch, tmp_path):
    monkeypatch.setattr(hotkeys, "_APP_DIR", tmp_path)

    class _Bar:
        def set_force_scan(self):
            raise RuntimeError("bar gone")

    coach = _Coach(overlay={"ai_bar": _Bar()})
    monkeypatch.setattr(hotkeys, "_coaches", [coach])
    hotkeys._trigger_force_scan()
    assert coach._last_vision == 0.0


def test_ai_bar_is_signalled_and_other_coaches_still_reset(monkeypatch,
                                                           tmp_path):
    monkeypatch.setattr(hotkeys, "_APP_DIR", tmp_path)
    seen = []

    class _Bar:
        def set_force_scan(self):
            seen.append("bar")

    bad = _Coach(overlay=None)
    good = _Coach(overlay={"ai_bar": _Bar()})
    monkeypatch.setattr(hotkeys, "_coaches", [bad, good])
    hotkeys._trigger_force_scan()
    assert seen == ["bar"]
    assert bad._last_vision == 0.0
    assert good._last_vision == 0.0


# --------------------------------------------------------------------------
# S144-T-1298 - a failed marker write is logged, not swallowed
# --------------------------------------------------------------------------

def test_marker_write_oserror_is_logged_and_coaches_still_signalled(
        monkeypatch, tmp_path, caplog):
    monkeypatch.setattr(hotkeys, "_APP_DIR", tmp_path)

    def boom(path, payload, **kw):
        raise PermissionError(13, "denied")

    monkeypatch.setattr(hotkeys, "atomic_write_json", boom)
    coach = _Coach(overlay={})
    monkeypatch.setattr(hotkeys, "_coaches", [coach])
    with caplog.at_level(logging.WARNING, logger="rc.hotkeys"):
        hotkeys._trigger_force_scan()
    msgs = [r.getMessage() for r in caplog.records
            if r.name == "rc.hotkeys" and r.levelno >= logging.WARNING]
    assert any("force_scan.json" in m for m in msgs), msgs
    assert coach._last_vision == 0.0


def test_marker_write_unexpected_error_propagates(monkeypatch, tmp_path):
    monkeypatch.setattr(hotkeys, "_APP_DIR", tmp_path)

    def boom(path, payload, **kw):
        raise RuntimeError("bug")

    monkeypatch.setattr(hotkeys, "atomic_write_json", boom)
    monkeypatch.setattr(hotkeys, "_coaches", [])
    with pytest.raises(RuntimeError):
        hotkeys._trigger_force_scan()


# --------------------------------------------------------------------------
# S144-T-1299 - the first press fires whatever the monotonic origin is
# --------------------------------------------------------------------------

def test_first_press_fires_near_the_monotonic_origin(monkeypatch):
    fired = []
    monkeypatch.setattr(hotkeys, "_trigger_force_scan",
                        lambda: fired.append(1))
    _fake_windll(monkeypatch, lambda vk: 0x8000)
    clock = _Clock(stop_after=1, mono=1.0)
    _run_loop_sync(monkeypatch, clock)
    assert fired == [1]


def test_held_combo_fires_once_and_cooldown_holds(monkeypatch):
    fired = []
    monkeypatch.setattr(hotkeys, "_trigger_force_scan",
                        lambda: fired.append(1))
    state = {"tick": 0}

    def key_state(vk):
        # Pressed on ticks 0-1, released on 2, pressed again on 3 (inside the
        # 3 s cooldown at 50 ms ticks), so exactly one fire.
        return 0x8000 if (state["tick"] // 2) % 2 == 0 or \
            state["tick"] == 3 else 0

    _fake_windll(monkeypatch, key_state)
    clock = _Clock(stop_after=5)
    real_sleep = clock.sleep

    def sleep(seconds):
        state["tick"] += 1
        real_sleep(seconds)

    clock.sleep = sleep
    _run_loop_sync(monkeypatch, clock)
    assert fired == [1]


# --------------------------------------------------------------------------
# S144-T-1300 - a registration racing an unregister is never lost
# --------------------------------------------------------------------------

def test_register_racing_unregister_is_not_lost(monkeypatch):
    a, b, c = object(), object(), object()
    worker = {}

    class _HookList(list):
        fired = False

        def __iter__(self):
            yield from list.__iter__(self)
            if not _HookList.fired:
                _HookList.fired = True
                t = threading.Thread(target=hotkeys.register_coach, args=(c,))
                worker["t"] = t
                t.start()
                t.join(0.5)

    monkeypatch.setattr(hotkeys, "_coaches", _HookList([a, b]))
    hotkeys.unregister_coach(a)
    worker["t"].join(5)
    assert not worker["t"].is_alive()
    assert c in list(list.__iter__(hotkeys._coaches))
    assert a not in list(list.__iter__(hotkeys._coaches))


def test_register_is_idempotent_and_unregister_removes(monkeypatch):
    monkeypatch.setattr(hotkeys, "_coaches", [])
    a = object()
    hotkeys.register_coach(a)
    hotkeys.register_coach(a)
    assert hotkeys._coaches == [a]
    hotkeys.unregister_coach(a)
    hotkeys.unregister_coach(a)
    assert hotkeys._coaches == []


def test_unregister_mutates_the_registry_in_place():
    src = inspect.getsource(hotkeys.unregister_coach)
    tree = ast.parse(src)
    assert not [n for n in ast.walk(tree) if isinstance(n, ast.Global)]
