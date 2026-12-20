"""S144-P-1263: the loop controller reads poll_sec and max_cycles through
vetted shapes.

Measured 2026-12-17 at lane/repo HEAD df180ef024:

- ``time.sleep(CFG["poll_sec"])`` in wait_for and wait_gone: an absent key
  raised KeyError, null / "abc" / a list raised TypeError, NaN and a negative
  raised ValueError, and Infinity slept forever - so the loop stopped polling
  STOP and DISARMED and never reached its own deadline.
- ``range(start_cycle, CFG["max_cycles"] + 1)`` in main(): an absent key raised
  KeyError and null / "abc" / a float raised TypeError, after the repo was
  claimed and the control files reset; true read as a ceiling of 1.

The fix: poll_interval(cfg, log_fn) keeps a finite number 0..60 (a bool is
junk); junk reads as the default 5 with one log line, an absent key as the
default silently. require_max_cycles(cfg, stop_fn) keeps an int of 1 or more
(a bool is junk) and refuses anything else through stop_fn - a run ceiling
the operator did not choose is never guessed for an unattended loop.
"""
from __future__ import annotations

import ast
import importlib.util
import json
import sys
import time
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parent.parent
_OPS_LOOP = _ROOT / "ops" / "loop"
_SRC = _OPS_LOOP / "loop_controller.py"


class _Stopped(Exception):
    """Raised by the fake stop_fn, as the real stop() exits."""


def _load():
    name = "loop_controller_uut_s144p1263"
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, _SRC)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def controller():
    return _load()


def _raise_stop(reason: str):
    raise _Stopped(reason)


# ---------------------------------------------------------------- poll_sec
@pytest.mark.parametrize(("raw", "want"), [
    (0, 0.0), (1, 1.0), (3, 3.0), (5, 5.0), (0.5, 0.5), (60, 60.0),
])
def test_usable_poll_reads_as_given(controller, raw, want):
    lines: list[str] = []
    got = controller.poll_interval({"poll_sec": raw}, lines.append)
    assert got == want
    assert type(got) is float
    assert lines == []


def test_absent_poll_is_the_default_silently(controller):
    lines: list[str] = []
    assert controller.poll_interval({}, lines.append) == controller.DEFAULT_POLL_SEC == 5.0
    assert lines == []


@pytest.mark.parametrize("raw", [
    None, "abc", "5", "", True, False, -1, -0.5, 61, 10**9, float("nan"),
    float("inf"), float("-inf"), [5], {"s": 5}, b"5",
])
def test_junk_poll_reads_as_the_default_and_logs(controller, raw):
    lines: list[str] = []
    got = controller.poll_interval({"poll_sec": raw}, lines.append)
    assert got == controller.DEFAULT_POLL_SEC == 5.0
    assert len(lines) == 1, lines
    assert "poll_sec" in lines[0]
    assert "default 5" in lines[0]
    assert len(lines[0]) < 160, lines[0]


def test_every_returned_poll_is_a_legal_bounded_sleep(controller):
    """Positive control: the raw shapes are what used to raise or hang."""
    with pytest.raises(ValueError, match="non-negative"):
        time.sleep(-1)
    with pytest.raises(TypeError):
        time.sleep("abc")
    for raw in (None, "abc", -1, float("nan"), float("inf"), 0, 5, 60):
        got = controller.poll_interval({"poll_sec": raw}, lambda _m: None)
        assert 0.0 <= got <= controller.POLL_SEC_CEILING == 60.0, raw


def test_the_declared_polls_read_unchanged(controller):
    """Every tracked ops/loop/config*.json poll_sec reads exactly as written."""
    seen = 0
    for path in sorted(_OPS_LOOP.glob("config*.json")):
        cfg = json.loads(path.read_text(encoding="utf-8"))
        if "poll_sec" not in cfg:
            continue
        lines: list[str] = []
        assert controller.poll_interval(cfg, lines.append) == cfg["poll_sec"], path.name
        assert lines == [], path.name
        seen += 1
    assert seen >= 3, "the config glob found too few files to mean anything"


@pytest.mark.parametrize("fn", ["wait_for", "wait_gone"])
@pytest.mark.parametrize("raw", ["abc", float("inf"), -1, None])
def test_wait_loops_sleep_the_vetted_poll(controller, monkeypatch, tmp_path, fn, raw):
    """A junk poll_sec neither raises nor hangs the wait: it sleeps the
    default, logs once per call, and the deadline still ends the wait."""
    monkeypatch.setattr(controller, "CTL", tmp_path)
    monkeypatch.setitem(controller.CFG, "poll_sec", raw)
    slept: list[float] = []
    logged: list[str] = []
    clock = [1000.0]

    def _sleep(s):
        slept.append(s)
        clock[0] += 10.0

    monkeypatch.setattr(controller.time, "sleep", _sleep)
    monkeypatch.setattr(controller.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(controller, "log", logged.append)
    target = tmp_path / "never"
    if fn == "wait_gone":
        target.write_text("x", encoding="utf-8")
    ok = getattr(controller, fn)(target, clock[0] + 35.0)
    assert ok is False
    assert slept == [5.0] * 4, slept
    assert sum("poll_sec" in m for m in logged) == 1, logged


def test_wait_loops_read_no_raw_poll():
    tree = ast.parse(_SRC.read_text(encoding="utf-8"))
    for name in ("wait_for", "wait_gone"):
        fn = next(n for n in tree.body
                  if isinstance(n, ast.FunctionDef) and n.name == name)
        text = ast.unparse(fn)
        assert "CFG['poll_sec']" not in text and 'CFG["poll_sec"]' not in text, name
        calls = [ast.unparse(c.func) for c in ast.walk(fn) if isinstance(c, ast.Call)]
        assert calls.count("poll_interval") == 1, (name, calls)


# -------------------------------------------------------------- max_cycles
@pytest.mark.parametrize("raw", [1, 2, 8, 100, 10**6])
def test_usable_ceiling_reads_as_given(controller, raw):
    assert controller.require_max_cycles({"max_cycles": raw}, _raise_stop) == raw


@pytest.mark.parametrize("raw", [
    "absent", None, "8", "abc", True, False, 0, -1, 8.0, float("nan"),
    float("inf"), [8], {"n": 8},
])
def test_junk_ceiling_is_refused_through_stop(controller, raw):
    cfg = {} if raw == "absent" else {"max_cycles": raw}
    with pytest.raises(_Stopped) as exc:
        controller.require_max_cycles(cfg, _raise_stop)
    reason = str(exc.value)
    assert "max_cycles" in reason
    assert "refusing" in reason
    assert len(reason) < 160, reason


def test_a_stop_fn_that_returns_runs_no_cycle(controller):
    """Defence in depth: if stop_fn ever returned, the range would be empty."""
    reasons: list[str] = []
    got = controller.require_max_cycles({"max_cycles": "abc"}, reasons.append)
    assert got == 0
    assert list(range(1, got + 1)) == []
    assert len(reasons) == 1


def test_the_declared_ceilings_read_unchanged(controller):
    seen = 0
    for path in sorted(_OPS_LOOP.glob("config*.json")):
        cfg = json.loads(path.read_text(encoding="utf-8"))
        if "max_cycles" not in cfg:
            continue
        assert controller.require_max_cycles(cfg, _raise_stop) == cfg["max_cycles"], path.name
        seen += 1
    assert seen >= 3


def test_main_ranges_over_the_vetted_ceiling():
    tree = ast.parse(_SRC.read_text(encoding="utf-8"))
    main = next(n for n in tree.body
                if isinstance(n, ast.FunctionDef) and n.name == "main")
    loops = [n for n in ast.walk(main)
             if isinstance(n, ast.For) and ast.unparse(n.target) == "cycle"]
    assert len(loops) == 1
    assert ast.unparse(loops[0].iter) == (
        "range(start_cycle, require_max_cycles(CFG, stop) + 1)")
