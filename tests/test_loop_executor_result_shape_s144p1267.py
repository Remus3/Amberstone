"""S144-P-1267: the sdk executor reads the CLI result record through a vetted shape.

Measured 2026-12-17 at lane/repo HEAD 5ffe025694 (ops/loop/executor.py
SdkExecutor.run), with a fake route standing in for the kit:

- ``float(res.get("total_cost_usd") or 0.0)``: a string ("abc"), an int past
  float range and a list RAISED (ValueError / OverflowError / TypeError) out of
  run(). loop_controller calls ``EXEC.run`` with no handler, so one junk
  receipt killed the whole loop. NaN, Infinity, a negative value and ``true``
  (1.0) were returned as the cycle's cost, and the controller rounds any truthy
  cost into budget.json as ``executor_usd`` (a bare NaN / Infinity token).
- The stdout fallback ``_json.loads(out)`` returning a list, a string, an int or
  null raised AttributeError on ``res.get`` - again out of run().
- ``res.get("session_id")`` was stored raw: an int, a list or a blank string
  became ``self.session_id`` and, with clear_each_cycle false, the next cycle's
  ``resume`` (a non-str argv entry, or an empty ``--resume``).

The fix:
- ``executor.receipt_usd(value)``: a finite number in 0..1e12 (the controller's
  own per-record ceiling) is the cost; anything else - a bool, a string, NaN,
  Infinity, a negative, an out-of-range int - is 0.0, which the controller
  already reads as "no receipt" (executor_usd is not written). A junk value is
  logged, clipped. A parity test pins it to the controller's ``_spend_ok`` gate.
- A result record that is not a JSON object is a failed cycle ("unparseable
  result: ..."), the same path unparseable stdout already took.
- ``executor.receipt_session_id(value)``: a non-blank str (stripped), else None,
  which is neither stored nor resumed.

Decision: a numeric STRING cost is no longer accepted. The CLI writes a JSON
number, and the controller's spend gate refuses strings; accepting one here
would let the two gates diverge (the S144-P-1266 decision, applied to the
executor's receipt).
"""
from __future__ import annotations

import importlib.util
import math
import sys
import types
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent

_spec = importlib.util.spec_from_file_location(
    "rc_loop_executor_result_shape_s144p1267", ROOT / "ops" / "loop" / "executor.py")
executor = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = executor
_spec.loader.exec_module(executor)


def _controller():
    name = "loop_controller_uut_s144p1267"
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(
        name, ROOT / "ops" / "loop" / "loop_controller.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


_JUNK_COST = [
    pytest.param("abc", id="string"),
    pytest.param("1.5", id="numeric-string"),
    pytest.param(float("nan"), id="nan"),
    pytest.param(float("inf"), id="inf"),
    pytest.param(float("-inf"), id="minus-inf"),
    pytest.param(-3.0, id="negative"),
    pytest.param(True, id="true"),
    pytest.param(10**400, id="huge-int"),
    pytest.param(2e12, id="past-ceiling"),
    pytest.param([1], id="list"),
    pytest.param({"usd": 1}, id="object"),
]

_GOOD_COST = [
    pytest.param(0.25, 0.25, id="float"),
    pytest.param(3, 3.0, id="int"),
    pytest.param(0, 0.0, id="zero"),
    pytest.param(1e12, 1e12, id="at-ceiling"),
]

_JUNK_SID = [
    pytest.param(5, id="int"),
    pytest.param(["a"], id="list"),
    pytest.param("", id="empty"),
    pytest.param("   ", id="blank"),
    pytest.param(True, id="true"),
    pytest.param({"id": "x"}, id="object"),
]


# ---- the helpers ---------------------------------------------------------------

@pytest.mark.parametrize("raw", _JUNK_COST)
def test_a_junk_cost_is_zero(raw):
    assert executor.receipt_usd(raw) == 0.0


def test_an_absent_cost_is_zero():
    assert executor.receipt_usd(None) == 0.0


@pytest.mark.parametrize(("raw", "want"), _GOOD_COST)
def test_a_usable_cost_is_kept(raw, want):
    got = executor.receipt_usd(raw)
    assert got == want
    assert type(got) is float


_PARITY = [None, 0, 0.0, 0.25, 3, 1e12, 2e12, -1, -0.5, True, False, "1.5", "abc",
           float("nan"), float("inf"), float("-inf"), 10**400, [1], {"a": 1}, b"1"]


@pytest.mark.parametrize("value", _PARITY, ids=[repr(v)[:20] for v in _PARITY])
def test_the_cost_gate_matches_the_controllers_spend_gate(value):
    """The executor's receipt and the controller's spend restore read the same
    shape; a drift would let one record a value the other refuses."""
    want = _controller()._spend_ok(value)
    assert executor.receipt_usd(value) == (0.0 if want is None else want)


@pytest.mark.parametrize("raw", _JUNK_SID)
def test_a_junk_session_id_is_none(raw):
    assert executor.receipt_session_id(raw) is None


def test_a_session_id_is_kept_stripped():
    assert executor.receipt_session_id(" abc-123 ") == "abc-123"
    assert executor.receipt_session_id(None) is None


# ---- run ---------------------------------------------------------------------

class _Refused(Exception):
    pass


def _route(res_from_log, stdout: str = "", rc: int = 0):
    class _Usage:
        @staticmethod
        def result_from_log(_path):
            return res_from_log

    class _Route:
        RouteRefused = _Refused

        @staticmethod
        def _usage_cause():
            return _Usage

        @staticmethod
        def spawn(_prompt, **_kw):
            return "", types.SimpleNamespace(stdout=stdout, stderr="", returncode=rc)

    return _Route


def _good(**over) -> dict:
    res = {"structured_output": dict.fromkeys(executor.DONE_SCHEMA["required"], "x"),
           "session_id": "sess-1", "total_cost_usd": 0.25}
    res.update(over)
    return res


def _run(monkeypatch, tmp_path: Path, route, cfg: dict | None = None):
    monkeypatch.setattr(executor, "_fleet_route_module", lambda: route)
    monkeypatch.setattr(executor, "_git_head", lambda root: "")
    logs: list = []
    ex = executor.build({"channel": "sdk", "repo_root": str(tmp_path),
                         "cycle_deadline_sec": 60, **(cfg or {})}, tmp_path,
                        log=logs.append, stop=lambda m: None, awrite=lambda p, t: None)
    rec = ex.run(1, "body", "fixed")
    return rec, ex, logs


@pytest.mark.parametrize("raw", _JUNK_COST)
def test_run_survives_a_junk_cost(monkeypatch, tmp_path, raw):
    rec, _ex, logs = _run(monkeypatch, tmp_path, _route(_good(total_cost_usd=raw)))
    assert rec.cost_usd == 0.0
    assert math.isfinite(rec.cost_usd)
    assert rec.error is None, rec.error
    assert any("total_cost_usd" in m for m in logs), logs


@pytest.mark.parametrize("raw", _JUNK_COST)
def test_run_survives_a_junk_cost_on_an_error_result(monkeypatch, tmp_path, raw):
    rec, _ex, _logs = _run(monkeypatch, tmp_path,
                           _route(_good(total_cost_usd=raw, is_error=True)))
    assert rec.cost_usd == 0.0
    assert rec.error


def test_run_keeps_a_usable_cost(monkeypatch, tmp_path):
    rec, _ex, logs = _run(monkeypatch, tmp_path, _route(_good(total_cost_usd=0.25)))
    assert rec.cost_usd == 0.25
    assert rec.error is None
    assert not any("total_cost_usd" in m for m in logs), logs


def test_run_with_no_cost_logs_nothing(monkeypatch, tmp_path):
    res = _good()
    del res["total_cost_usd"]
    rec, _ex, logs = _run(monkeypatch, tmp_path, _route(res))
    assert rec.cost_usd == 0.0
    assert not any("total_cost_usd" in m for m in logs), logs


def test_a_long_junk_cost_is_clipped_in_the_log(monkeypatch, tmp_path):
    _rec, _ex, logs = _run(monkeypatch, tmp_path, _route(_good(total_cost_usd="x" * 5000)))
    hits = [m for m in logs if "total_cost_usd" in m]
    assert hits
    assert all(len(m) < 400 for m in hits), [len(m) for m in hits]


@pytest.mark.parametrize("stdout", ["[1]", '"x"', "5", "null", "true"])
def test_a_non_object_result_is_a_failed_cycle(monkeypatch, tmp_path, stdout):
    rec, _ex, _logs = _run(monkeypatch, tmp_path, _route(None, stdout=stdout))
    assert rec.error is not None
    assert rec.error.startswith("unparseable result"), rec.error
    assert rec.cost_usd == 0.0


def test_an_object_result_on_stdout_still_parses(monkeypatch, tmp_path):
    import json
    rec, _ex, _logs = _run(monkeypatch, tmp_path, _route(None, stdout=json.dumps(_good())))
    assert rec.error is None, rec.error
    assert rec.cost_usd == 0.25
    assert rec.session_id == "sess-1"


@pytest.mark.parametrize("raw", _JUNK_SID)
def test_a_junk_session_id_is_not_stored_or_resumed(monkeypatch, tmp_path, raw):
    rec, ex, _logs = _run(monkeypatch, tmp_path, _route(_good(session_id=raw)),
                          {"clear_each_cycle": False})
    assert rec.session_id is None
    assert ex.session_id is None
    plan = ex.spawn_plan(2)
    assert plan["resume"] is None
    assert isinstance(plan["session_id"], str)


def test_a_good_session_id_is_resumed(monkeypatch, tmp_path):
    rec, ex, _logs = _run(monkeypatch, tmp_path, _route(_good(session_id=" sess-9 ")),
                          {"clear_each_cycle": False})
    assert rec.session_id == "sess-9"
    assert ex.spawn_plan(2)["resume"] == "sess-9"
