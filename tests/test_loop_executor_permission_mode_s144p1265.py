"""S144-P-1265: the sdk executor reads permission_mode through a vetted shape.

Measured 2026-12-17 at lane/repo HEAD c071ab75a2 (ops/loop/executor.py
SdkExecutor.spawn_plan): ``self.cfg.get("permission_mode", "bypassPermissions")``
went into the CLI argv raw. null, 5, true, a list and an object rode the
``--permission-mode`` slot as non-str argv entries (a TypeError at Popen, read
back only as "spawn failed: TypeError"); "", "  ", "bogus" and " plan " reached
the CLI, which refuses an unknown mode, so the cycle failed with a CLI error
that never named the config key.

The value is now vetted by ``executor.permission_mode(cfg)``: an absent key is
the unchanged default ``bypassPermissions``; a string naming one of the CLI's
modes (the kit's ``PERMISSION_MODES``, surrounding whitespace stripped) is kept;
anything else raises ValueError naming the key. It is a LOUD refusal on
purpose, never a fallback: the default is the WIDEST mode, so falling back on a
junk value would silently widen a run whose config asked for something else.
SdkExecutor.run builds the plan inside its existing failed-start handler, so the
refusal is a failed cycle ("spawn failed: ValueError", the log line naming the
key) before anything starts.
"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent

_spec = importlib.util.spec_from_file_location(
    "rc_loop_executor_permission_mode_s144p1265", ROOT / "ops" / "loop" / "executor.py")
executor = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = executor
_spec.loader.exec_module(executor)

_kit_spec = importlib.util.spec_from_file_location(
    "rc_fleet_headless_permission_mode_s144p1265",
    ROOT / "ops" / "fleet_kit" / "fleet_headless.py")
kit = importlib.util.module_from_spec(_kit_spec)
sys.modules[_kit_spec.name] = kit
_kit_spec.loader.exec_module(kit)

_JUNK = [
    pytest.param(None, id="null"),
    pytest.param(True, id="true"),
    pytest.param(False, id="false"),
    pytest.param(5, id="int"),
    pytest.param(1.5, id="float"),
    pytest.param("", id="empty-string"),
    pytest.param("   ", id="blank-string"),
    pytest.param("bogus", id="unknown-mode"),
    pytest.param("BYPASSPERMISSIONS", id="wrong-case"),
    pytest.param("plan --dangerously-skip-permissions", id="smuggled-flag"),
    pytest.param(["plan"], id="list"),
    pytest.param({"mode": "plan"}, id="object"),
    pytest.param(b"plan", id="bytes"),
]

_GOOD = [
    pytest.param("plan", "plan", id="plan"),
    pytest.param("default", "default", id="default"),
    pytest.param("acceptEdits", "acceptEdits", id="acceptEdits"),
    pytest.param("dontAsk", "dontAsk", id="dontAsk"),
    pytest.param("bypassPermissions", "bypassPermissions", id="bypassPermissions"),
    pytest.param(" plan ", "plan", id="padded"),
]


# ---- the helper --------------------------------------------------------------

def test_the_mode_vocabulary_is_the_kits():
    """A local copy that drifted from the kit would refuse a mode the kit's own
    command line accepts, or accept one it refuses."""
    assert executor.PERMISSION_MODES == kit.PERMISSION_MODES


def test_an_absent_key_is_the_unchanged_default():
    assert executor.permission_mode({}) == "bypassPermissions"
    assert executor.permission_mode(None) == "bypassPermissions"


@pytest.mark.parametrize(("raw", "want"), _GOOD)
def test_a_known_mode_is_kept(raw, want):
    assert executor.permission_mode({"permission_mode": raw}) == want


@pytest.mark.parametrize("raw", _JUNK)
def test_a_junk_mode_is_refused_naming_the_key(raw):
    with pytest.raises(ValueError, match="permission_mode") as info:
        executor.permission_mode({"permission_mode": raw})
    # Never a silent widening: the message must not read as if a mode was picked.
    assert "using" not in str(info.value)


def test_a_long_junk_value_is_clipped_in_the_refusal():
    with pytest.raises(ValueError, match="permission_mode") as info:
        executor.permission_mode({"permission_mode": "x" * 5000})
    assert len(str(info.value)) < 400


# ---- spawn_plan ----------------------------------------------------------------

def _sdk(tmp_path: Path, cfg: dict):
    logs: list = []
    ex = executor.build({"channel": "sdk", "repo_root": str(tmp_path),
                         "cycle_deadline_sec": 60, **cfg}, tmp_path,
                        log=logs.append, stop=lambda m: None, awrite=lambda p, t: None)
    return ex, logs


def _mode_in(extra: tuple) -> str:
    i = extra.index("--permission-mode")
    return extra[i + 1]


@pytest.mark.parametrize(("raw", "want"), _GOOD)
def test_spawn_plan_carries_the_vetted_mode(tmp_path: Path, raw, want):
    ex, _logs = _sdk(tmp_path, {"permission_mode": raw})
    assert _mode_in(ex.spawn_plan(1)["extra"]) == want


def test_spawn_plan_defaults_an_absent_mode(tmp_path: Path):
    ex, _logs = _sdk(tmp_path, {})
    assert _mode_in(ex.spawn_plan(1)["extra"]) == "bypassPermissions"


@pytest.mark.parametrize("raw", _JUNK)
def test_spawn_plan_refuses_a_junk_mode(tmp_path: Path, raw):
    ex, _logs = _sdk(tmp_path, {"permission_mode": raw})
    with pytest.raises(ValueError, match="permission_mode"):
        ex.spawn_plan(1)


def test_every_extra_entry_is_a_str(tmp_path: Path):
    ex, _logs = _sdk(tmp_path, {"permission_mode": "plan"})
    assert all(isinstance(a, str) for a in ex.spawn_plan(1)["extra"])


# ---- run: a refusal is a failed cycle that starts nothing ---------------------

class _Refused(Exception):
    pass


class _FakeRoute:
    """Stands in for ops/loop/fleet_route: records each spawn, starts nothing."""

    RouteRefused = _Refused

    def __init__(self):
        self.calls: list = []

    def spawn(self, prompt, **kw):
        self.calls.append(kw)
        raise RuntimeError("fake route: nothing started")


def _run(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, cfg: dict):
    fake = _FakeRoute()
    monkeypatch.setattr(executor, "_fleet_route_module", lambda: fake)
    monkeypatch.setattr(executor, "_git_head", lambda root: "")
    ex, logs = _sdk(tmp_path, cfg)
    rec = ex.run(1, "body", "fixed")
    return rec, fake, logs


@pytest.mark.parametrize("raw", _JUNK)
def test_run_refuses_a_junk_mode_before_any_spawn(monkeypatch: pytest.MonkeyPatch,
                                                  tmp_path: Path, raw):
    rec, fake, logs = _run(monkeypatch, tmp_path, {"permission_mode": raw})
    assert fake.calls == []
    assert rec.error == "spawn failed: ValueError", rec.error
    assert any("spawn failed - ValueError: permission_mode" in m for m in logs), logs


def test_run_spawns_with_a_known_mode(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    rec, fake, _logs = _run(monkeypatch, tmp_path, {"permission_mode": " plan "})
    # Positive control: the fake starts nothing, so the cycle fails at the spawn.
    assert rec.error == "spawn failed: RuntimeError", rec.error
    assert len(fake.calls) == 1
    assert _mode_in(fake.calls[0]["extra"]) == "plan"


def test_run_spawns_with_the_default_when_absent(monkeypatch: pytest.MonkeyPatch,
                                                 tmp_path: Path):
    _rec, fake, _logs = _run(monkeypatch, tmp_path, {})
    assert len(fake.calls) == 1
    assert _mode_in(fake.calls[0]["extra"]) == "bypassPermissions"
