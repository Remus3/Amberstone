"""S144-P-1262: the loop controller reads max_concurrent_lanes and the C2 ETA
through vetted shapes.

Measured 2026-12-16 at lane/repo HEAD 255a1469b1:

- ``int(CFG.get("max_concurrent_lanes", 2))`` ran twice per cycle with no
  handler up to main(): null raised TypeError, "abc" ValueError, Infinity
  OverflowError, and true read as a width of 1.
- A width of 0 or below hung the controller: slots.try_acquire over range(0)
  never acquires and slots.reap over range(0) frees nothing, so slots.hold
  (timeout None) waits forever.
- ``prog.set_state("C2", ..., CFG.get("cycle_deadline_sec"))`` handed the raw
  value to the kit's checklist item(), which does int(eta_s): "abc", NaN,
  Infinity, a list or an object raised there, before the executor ran.

The fix: max_concurrent_lanes(raw, log_fn) keeps an integer 1..16 (an int, an
integral finite float or a decimal digit string) and reads everything else,
a bool included, as the default 2 with one log line; the C2 ETA is
executor.cycle_deadline_sec(CFG), the deadline the executor waits on.
"""
from __future__ import annotations

import ast
import importlib.util
import json
import sys
from pathlib import Path

import pytest

from ops.fleet_kit import fleet_checklist

_ROOT = Path(__file__).resolve().parent.parent
_OPS_LOOP = _ROOT / "ops" / "loop"
_SRC = _OPS_LOOP / "loop_controller.py"


def _load(stem: str, path: Path):
    """Load an ops/loop module by absolute path, the production idiom."""
    name = f"{stem}_uut_s144p1262"
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def controller():
    return _load("loop_controller", _SRC)


@pytest.fixture(scope="module")
def slots():
    return _load("slots", _OPS_LOOP / "slots.py")


@pytest.fixture(scope="module")
def executor():
    return _load("executor", _OPS_LOOP / "executor.py")


# ------------------------------------------------- max_concurrent_lanes shapes
@pytest.mark.parametrize(("raw", "want"), [
    (1, 1), (2, 2), (3, 3), (16, 16), (3.0, 3), ("3", 3), (" 4 ", 4),
])
def test_usable_width_reads_as_given(controller, raw, want):
    lines: list[str] = []
    assert controller.max_concurrent_lanes(raw, lines.append) == want
    assert lines == []


@pytest.mark.parametrize("raw", [
    None, "abc", "", "  ", True, False, 0, -1, -3, 17, 10**9, 2.5,
    float("nan"), float("inf"), float("-inf"), "3.0", "-2", "+2", "\u0663",
    [3], {"n": 3}, b"3",
])
def test_junk_width_reads_as_the_default_and_logs(controller, raw):
    lines: list[str] = []
    got = controller.max_concurrent_lanes(raw, lines.append)
    assert got == controller.DEFAULT_MAX_CONCURRENT_LANES == 2
    assert type(got) is int
    assert len(lines) == 1, lines
    assert "max_concurrent_lanes" in lines[0]
    assert "default 2" in lines[0]


def test_log_fn_is_required(controller):
    """The call site always passes the controller log, so the helper has no
    silent mode to fall into."""
    with pytest.raises(TypeError):
        controller.max_concurrent_lanes("abc")


def test_long_junk_is_clipped_in_the_log_line(controller):
    lines: list[str] = []
    controller.max_concurrent_lanes("x" * 500, lines.append)
    assert len(lines) == 1
    assert len(lines[0]) < 160, lines[0]


def test_the_default_is_never_wider_than_the_declared_width(controller):
    """A junk value falls back to a width no wider than ops/loop/config.json
    declares, so a fallback can only throttle, never widen the bucket."""
    cfg = json.loads((_OPS_LOOP / "config.json").read_text(encoding="utf-8"))
    lines: list[str] = []
    declared = controller.max_concurrent_lanes(cfg["max_concurrent_lanes"], lines.append)
    assert lines == []
    assert declared == cfg["max_concurrent_lanes"]
    assert declared >= controller.DEFAULT_MAX_CONCURRENT_LANES
    assert declared <= controller.MAX_CONCURRENT_LANES_CEILING


def test_every_returned_width_acquires_a_slot(controller, slots, tmp_path):
    """The hang this closes: a width of 0 never acquires. Every value the
    helper returns, junk or usable, acquires on an empty bucket."""
    # Positive control: the raw width 0 is the hang shape.
    assert slots.try_acquire(tmp_path / "zero", 0, {}) is None
    assert slots.reap(tmp_path / "zero", 0, 1.0) == 0
    for raw in (0, -1, None, "abc", True, 1, 3, 16):
        width = controller.max_concurrent_lanes(raw, lambda _m: None)
        root = tmp_path / f"w{width}_{abs(hash(repr(raw)))}"
        got = slots.try_acquire(root, width, {"pid": 1})
        assert got is not None, (raw, width)


# ---------------------------------------------------------- the C2 display ETA
@pytest.mark.parametrize("raw", [
    "abc", float("nan"), float("inf"), [1], {"a": 1}, None, True, 0, -5,
])
def test_c2_eta_never_raises_in_the_kit_item(executor, raw):
    """The C2 ETA goes through executor.cycle_deadline_sec, so a junk deadline
    reaches the kit's item() as the default, never as the raw value."""
    eta = executor.cycle_deadline_sec({"cycle_deadline_sec": raw})
    row = fleet_checklist.item("C2", "Run the executor", "running", eta)
    assert row["eta_s"] == int(executor.DEFAULT_CYCLE_DEADLINE_SEC)


def test_c2_eta_positive_control(executor):
    """The raw shape the controller used to pass raises in the kit item()."""
    with pytest.raises(ValueError, match="abc"):
        fleet_checklist.item("C2", "t", "running", "abc")
    with pytest.raises(OverflowError):
        fleet_checklist.item("C2", "t", "running", float("inf"))
    eta = executor.cycle_deadline_sec({"cycle_deadline_sec": 2700})
    assert fleet_checklist.item("C2", "t", "running", eta)["eta_s"] == 2700


# ------------------------------------------------------- the main() call sites
def _main_calls():
    tree = ast.parse(_SRC.read_text(encoding="utf-8"))
    main = next(n for n in tree.body
                if isinstance(n, ast.FunctionDef) and n.name == "main")
    return [n for n in ast.walk(main) if isinstance(n, ast.Call)]


def _name(func) -> str:
    return ast.unparse(func)


def test_main_reads_the_width_through_the_helper_only():
    calls = _main_calls()
    raw_int = [ast.unparse(c) for c in calls
               if _name(c.func) == "int" and "max_concurrent_lanes" in ast.unparse(c)]
    assert raw_int == [], raw_int
    helper = [c for c in calls if _name(c.func) == "max_concurrent_lanes"]
    assert len(helper) == 1, [ast.unparse(c) for c in helper]
    assert 'CFG.get("max_concurrent_lanes"' in ast.unparse(helper[0]).replace("'", '"')
    for fn in ("pre_hold_reap", "slots.hold"):
        site = [c for c in calls if _name(c.func) == fn]
        assert len(site) == 1, fn
        assert ast.unparse(site[0].args[0]) == "lanes", ast.unparse(site[0])


def test_main_c2_eta_is_the_executor_deadline():
    calls = _main_calls()
    c2 = [c for c in calls if _name(c.func) == "prog.set_state"
          and c.args and isinstance(c.args[0], ast.Constant) and c.args[0].value == "C2"]
    assert len(c2) == 1
    assert ast.unparse(c2[0].args[2]) == "executor.cycle_deadline_sec(CFG)"
