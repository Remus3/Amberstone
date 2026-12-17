"""S144-P-1261: the executor reads cycle_deadline_sec and cycle_budget_usd through vetted shapes.

Measured 2026-12-16 at lane/repo HEAD 4ac0e7159c against fakes (ops/loop/executor.py):

- AhkExecutor.run read ``self.cfg["cycle_deadline_sec"]`` raw, twice: an absent
  key raised KeyError, null / a string raised TypeError, ``true`` was a 1 s
  deadline (every cycle breached at once and went to stall recovery), NaN made
  the deadline never compare as passed and 0 or a negative value breached at once.
- SdkExecutor.run did ``float(cfg.get("cycle_deadline_sec", 5400))``: null raised
  TypeError and "abc" ValueError out of run (outside its failed-cycle handlers),
  ``true`` was a 1 s kit timeout, NaN / Infinity / 0 / a negative reached the kit.
- SdkExecutor.spawn_plan passed any truthy ``cycle_budget_usd`` to the CLI as
  ``--max-budget-usd str(value)``: true became "True", NaN "nan", a list its repr.

Both channels now share ``executor.cycle_deadline_sec(cfg, log)``: a positive
finite number (or a numeric string, which the sdk channel's float() already
accepted) is used, anything else is the 5400 s default and one log line. A
non-usable budget passes no flag and logs; a falsy budget stays silent (as before).
"""
from __future__ import annotations

import importlib.util
import math
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent

_spec = importlib.util.spec_from_file_location(
    "rc_loop_executor_cfg_shape_s144p1261", ROOT / "ops" / "loop" / "executor.py")
executor = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = executor
_spec.loader.exec_module(executor)

DEFAULT = 5400.0

_JUNK_DEADLINES = [
    pytest.param(None, id="null"),
    pytest.param(True, id="true"),
    pytest.param(False, id="false"),
    pytest.param("abc", id="junk-string"),
    pytest.param("", id="empty-string"),
    pytest.param(math.nan, id="nan"),
    pytest.param(math.inf, id="infinity"),
    pytest.param(-math.inf, id="minus-infinity"),
    pytest.param(0, id="zero"),
    pytest.param(-5, id="negative"),
    pytest.param("-5", id="negative-string"),
    pytest.param("nan", id="nan-string"),
    pytest.param(10 ** 400, id="int-past-float"),
    pytest.param([60], id="list"),
    pytest.param({"s": 60}, id="object"),
]

_GOOD_DEADLINES = [
    pytest.param(5, 5.0, id="int"),
    pytest.param(2.5, 2.5, id="float"),
    pytest.param(5400, 5400.0, id="default-value"),
    pytest.param("900", 900.0, id="numeric-string"),
    pytest.param(" 15 ", 15.0, id="padded-numeric-string"),
]


# ---- the shared helper -------------------------------------------------------

@pytest.mark.parametrize("raw", _JUNK_DEADLINES)
def test_a_junk_deadline_reads_as_the_default_and_logs(raw):
    logs: list = []
    assert executor.cycle_deadline_sec({"cycle_deadline_sec": raw}, logs.append) == DEFAULT
    assert len(logs) == 1 and "cycle_deadline_sec" in logs[0], logs


@pytest.mark.parametrize(("raw", "want"), _GOOD_DEADLINES)
def test_a_usable_deadline_is_read_as_seconds_silently(raw, want):
    logs: list = []
    assert executor.cycle_deadline_sec({"cycle_deadline_sec": raw}, logs.append) == want
    assert logs == []


def test_an_absent_deadline_is_the_default_silently():
    logs: list = []
    assert executor.cycle_deadline_sec({}, logs.append) == DEFAULT
    assert logs == []


def test_the_helper_needs_no_log():
    assert executor.cycle_deadline_sec({"cycle_deadline_sec": None}) == DEFAULT


def test_a_long_junk_value_is_clipped_in_the_log_line():
    logs: list = []
    executor.cycle_deadline_sec({"cycle_deadline_sec": "x" * 5000}, logs.append)
    assert len(logs) == 1 and len(logs[0]) < 400


# ---- the ahk channel ---------------------------------------------------------

def _ahk_run(cfg: dict) -> tuple[list, list, list]:
    """Run one ahk cycle against fakes; return (deadline offsets, logs, stops)."""
    offsets: list = []
    logs: list = []
    stopped: list = []

    def wait_for(p, d, watch_bridge=False):
        offsets.append(d - time.monotonic())
        return True

    deps = dict(log=logs.append, stop=stopped.append, awrite=lambda p, t: None,
                wait_for=wait_for, wait_gone=lambda p, d: True,
                rjson=lambda p, d=None: {"sha": "a" * 40}, stall_action=lambda n: "stop",
                stall_recovery_directive=lambda c: "")
    rec = executor.build({"channel": "ahk", **cfg}, Path("."), **deps).run(1, "body", "fixed")
    assert rec.sha == "a" * 40
    return offsets, logs, stopped


@pytest.mark.parametrize("raw", _JUNK_DEADLINES)
def test_the_ahk_channel_waits_the_default_on_a_junk_deadline(raw):
    offsets, logs, stopped = _ahk_run({"cycle_deadline_sec": raw})
    assert stopped == []
    assert len(offsets) == 1 and DEFAULT - 60 < offsets[0] <= DEFAULT, offsets
    assert any("cycle_deadline_sec" in m for m in logs), logs


def test_the_ahk_channel_waits_the_default_when_the_key_is_absent():
    offsets, _logs, _stopped = _ahk_run({})
    assert len(offsets) == 1 and DEFAULT - 60 < offsets[0] <= DEFAULT, offsets


def test_the_ahk_channel_keeps_a_usable_deadline_and_its_log_line():
    """Positive control: an int deadline waits that long and logs as before."""
    offsets, logs, _stopped = _ahk_run({"cycle_deadline_sec": 5})
    assert len(offsets) == 1 and 0 < offsets[0] <= 5, offsets
    assert "cycle 1: typed (ready consumed); deadline in 5s" in logs, logs


def test_the_ahk_stall_recovery_extends_by_the_vetted_deadline():
    offsets: list = []
    hits = {"n": 0}

    def wait_for(p, d, watch_bridge=False):
        offsets.append(d - time.monotonic())
        hits["n"] += 1
        return hits["n"] > 1

    deps = dict(log=lambda m: None, stop=lambda m: None, awrite=lambda p, t: None,
                wait_for=wait_for, wait_gone=lambda p, d: True,
                rjson=lambda p, d=None: {"sha": "b" * 40},
                stall_action=lambda n: "recover", stall_recovery_directive=lambda c: "r")
    executor.build({"channel": "ahk", "cycle_deadline_sec": True}, Path("."),
                   **deps).run(1, "body", "fixed")
    assert len(offsets) == 2
    assert all(DEFAULT - 60 < o <= DEFAULT for o in offsets), offsets


# ---- the sdk channel ---------------------------------------------------------

class _Refused(Exception):
    pass


class _FakeRoute:
    """Stands in for ops/loop/fleet_route: records the kit timeout, starts nothing."""

    RouteRefused = _Refused

    def __init__(self):
        self.timeouts: list = []

    def spawn(self, prompt, **kw):
        self.timeouts.append(kw.get("timeout"))
        raise RuntimeError("fake route: nothing started")


def _sdk_timeout(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, cfg: dict) -> tuple[float, list]:
    fake = _FakeRoute()
    monkeypatch.setattr(executor, "_fleet_route_module", lambda: fake)
    monkeypatch.setattr(executor, "_git_head", lambda root: "")
    logs: list = []
    ex = executor.build({"channel": "sdk", "repo_root": str(tmp_path), **cfg}, tmp_path,
                        log=logs.append, stop=lambda m: None, awrite=lambda p, t: None)
    rec = ex.run(1, "body", "fixed")
    assert rec.error == "spawn failed: RuntimeError", rec.error
    assert len(fake.timeouts) == 1
    return fake.timeouts[0], logs


@pytest.mark.parametrize("raw", _JUNK_DEADLINES)
def test_the_sdk_channel_hands_the_kit_the_default_on_a_junk_deadline(
        monkeypatch: pytest.MonkeyPatch, tmp_path: Path, raw):
    timeout, logs = _sdk_timeout(monkeypatch, tmp_path, {"cycle_deadline_sec": raw})
    assert timeout == DEFAULT
    assert any("cycle_deadline_sec" in m for m in logs), logs


@pytest.mark.parametrize(("raw", "want"), _GOOD_DEADLINES)
def test_the_sdk_channel_hands_the_kit_a_usable_deadline(
        monkeypatch: pytest.MonkeyPatch, tmp_path: Path, raw, want):
    timeout, _logs = _sdk_timeout(monkeypatch, tmp_path, {"cycle_deadline_sec": raw})
    assert timeout == want


def test_the_sdk_channel_defaults_an_absent_deadline(monkeypatch: pytest.MonkeyPatch,
                                                     tmp_path: Path):
    timeout, _logs = _sdk_timeout(monkeypatch, tmp_path, {})
    assert timeout == DEFAULT


# ---- the sdk budget flag -----------------------------------------------------

def _budget_extra(tmp_path: Path, raw) -> tuple[tuple, list]:
    logs: list = []
    cfg = {"channel": "sdk", "repo_root": str(tmp_path), "cycle_deadline_sec": 60}
    if raw is not _ABSENT:
        cfg["cycle_budget_usd"] = raw
    ex = executor.build(cfg, tmp_path, log=logs.append, stop=lambda m: None,
                        awrite=lambda p, t: None)
    return ex.spawn_plan(1)["extra"], logs


_ABSENT = object()


@pytest.mark.parametrize("raw", [
    pytest.param(True, id="true"),
    pytest.param("abc", id="junk-string"),
    pytest.param(math.nan, id="nan"),
    pytest.param(math.inf, id="infinity"),
    pytest.param(-5, id="negative"),
    pytest.param("-5", id="negative-string"),
    pytest.param("inf", id="inf-string"),
    pytest.param(10 ** 400, id="int-past-float"),
    pytest.param([25], id="list"),
    pytest.param({"usd": 25}, id="object"),
])
def test_a_junk_budget_passes_no_flag_and_logs(tmp_path: Path, raw):
    extra, logs = _budget_extra(tmp_path, raw)
    assert "--max-budget-usd" not in extra, extra
    assert len(logs) == 1 and "cycle_budget_usd" in logs[0], logs


@pytest.mark.parametrize("raw", [
    pytest.param(_ABSENT, id="absent"),
    pytest.param(None, id="null"),
    pytest.param(0, id="zero"),
    pytest.param(False, id="false"),
    pytest.param("", id="empty-string"),
])
def test_a_falsy_budget_passes_no_flag_silently(tmp_path: Path, raw):
    extra, logs = _budget_extra(tmp_path, raw)
    assert "--max-budget-usd" not in extra, extra
    assert logs == []


@pytest.mark.parametrize(("raw", "want"), [
    pytest.param(25.0, "25.0", id="float"),
    pytest.param(25, "25", id="int"),
    pytest.param("25", "25", id="numeric-string"),
    pytest.param(" 7.5 ", "7.5", id="padded-numeric-string"),
])
def test_a_usable_budget_rides_the_flag(tmp_path: Path, raw, want):
    """Positive control: the shapes that worked before still ride the flag (a padded string trimmed)."""
    extra, logs = _budget_extra(tmp_path, raw)
    assert extra[extra.index("--max-budget-usd") + 1] == want
    assert logs == []
