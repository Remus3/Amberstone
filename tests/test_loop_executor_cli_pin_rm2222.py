"""RM-2222: the loop executor says so when the CLI it ran is not the pinned one.

`--append-subagent-system-prompt` is undocumented, so a CLI update can drop it
with no error: the loop keeps running and RC's standing rules stop reaching the
subagents. The executor passed the flag and never looked at the CLI version;
only a test went red.

The executor now reads the version the cycle's own run reported (the
stream-json init line) and logs a WARNING when it is not `PINNED_CLI`, or when
the run reported none. The pin lives in one module, `ops/loop/subagent_cli.py`,
read by the executor, by tests/test_subagent_prompt_flag.py and by
tools/repin_subagent_cli.py (which rewrites it).

Nothing here starts a process that reaches the real CLI: the spawn seam is a
fake that writes a synthetic stream log.
"""
from __future__ import annotations

import ast
import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

from ops.loop import executor, loop_controller, subagent_cli, usage_cause
from tools import repin_subagent_cli as repin

ROOT = Path(__file__).resolve().parents[1]
PIN_TEST = ROOT / "tests" / "test_subagent_prompt_flag.py"
OTHER = "9.9.9"

RESULT = {"type": "result", "subtype": "success", "is_error": False,
          "total_cost_usd": 0.5, "session_id": "sess",
          "structured_output": {"sha": "a" * 40, "tests_pass": "7",
                                "regressions": False, "summary": "ok"}}


def _init(version):
    return {"type": "system", "subtype": "init", "claude_code_version": version}


class _Proc:
    stdout = ""
    stderr = ""
    returncode = 0


def _fake_route(events, *, raises=None, reader=usage_cause):
    """The executor's door, writing `events` as the run's stream log."""
    class Route:
        class RouteRefused(Exception):
            reason = "x"

        @staticmethod
        def _usage_cause():
            return reader

        @staticmethod
        def spawn(_prompt, **kw):
            log = Path(kw["log_path"])
            log.parent.mkdir(parents=True, exist_ok=True)
            if events is not None:
                log.write_text("".join(json.dumps(e) + "\n" for e in events),
                               encoding="utf-8")
            if raises == "refused":
                raise Route.RouteRefused("no route")
            if raises is not None:
                raise raises
            return {}, _Proc()
    return Route


def _run(tmp_path, monkeypatch, route, **over):
    """(DoneRecord, the WARNING lines) of one sdk cycle."""
    lines = []
    cfg = {"channel": "sdk", "repo_root": str(tmp_path), "cycle_deadline_sec": 60,
           "subagent_prompt": "RULES"}
    cfg.update(over)
    monkeypatch.setattr(executor, "_fleet_route_module", lambda: route)
    ex = executor.build(cfg, tmp_path, log=lines.append, stop=lambda m: None,
                        awrite=lambda p, t: None)
    rec = ex.run(3, "b", "fixed")
    return rec, [ln for ln in lines if "WARNING" in ln]


# ---- the cycle's own run is checked ------------------------------------------

def test_a_cycle_on_another_cli_logs_both_versions_and_the_remedy(tmp_path, monkeypatch):
    rec, warned = _run(tmp_path, monkeypatch, _fake_route([_init(OTHER), RESULT]))
    assert len(warned) == 1, warned
    for want in ("cycle 3", OTHER, subagent_cli.PINNED_CLI, subagent_cli.FLAG,
                 "tools/repin_subagent_cli.py"):
        assert want in warned[0]
    assert warned[0].isascii() and "\n" not in warned[0]
    assert rec.error is None and rec.sha == "a" * 40, "a warning never fails the cycle"


def test_a_cycle_on_the_pinned_cli_is_quiet(tmp_path, monkeypatch):
    route = _fake_route([_init(subagent_cli.PINNED_CLI), RESULT])
    rec, warned = _run(tmp_path, monkeypatch, route)
    assert warned == [] and rec.error is None


@pytest.mark.parametrize("prompt", ["", "   ", None])
def test_a_cycle_without_the_flag_is_not_judged(tmp_path, monkeypatch, prompt):
    _rec, warned = _run(tmp_path, monkeypatch, _fake_route([_init(OTHER), RESULT]),
                        subagent_prompt=prompt)
    assert warned == []


@pytest.mark.parametrize("version", [subagent_cli.PINNED_CLI + "0", "1" + subagent_cli.PINNED_CLI,
                                     subagent_cli.PINNED_CLI + " (Claude Code)"])
def test_a_version_that_only_contains_the_pin_is_not_the_pin(tmp_path, monkeypatch, version):
    _rec, warned = _run(tmp_path, monkeypatch, _fake_route([_init(version), RESULT]))
    assert len(warned) == 1 and version in warned[0]


@pytest.mark.parametrize("events", [
    None,
    [RESULT],
    [_init(None), RESULT],
    [_init(""), RESULT],
    [_init(["2"]), RESULT],
    [{"type": "system", "subtype": "other", "claude_code_version": subagent_cli.PINNED_CLI},
     RESULT],
])
def test_a_run_that_reports_no_version_is_loud_too(tmp_path, monkeypatch, events):
    _rec, warned = _run(tmp_path, monkeypatch, _fake_route(events))
    assert len(warned) == 1 and "no CLI version" in warned[0]
    assert subagent_cli.PINNED_CLI in warned[0]


def test_a_timed_out_cycle_is_checked_as_well(tmp_path, monkeypatch):
    route = _fake_route([_init(OTHER)], raises=subprocess.TimeoutExpired(["x"], 60))
    rec, warned = _run(tmp_path, monkeypatch, route)
    assert rec.error.startswith("timeout")
    assert len(warned) == 1 and OTHER in warned[0]


@pytest.mark.parametrize("raises", ["refused", OSError("no exe")])
def test_a_cycle_that_started_nothing_is_not_judged(tmp_path, monkeypatch, raises):
    rec, warned = _run(tmp_path, monkeypatch, _fake_route(None, raises=raises))
    assert rec.error and warned == []


def test_a_failing_check_is_logged_and_never_fails_the_cycle(tmp_path, monkeypatch):
    class Reader:
        result_from_log = staticmethod(usage_cause.result_from_log)

        @staticmethod
        def cli_version_from_log(_path):
            raise RuntimeError("boom")

    rec, warned = _run(tmp_path, monkeypatch,
                       _fake_route([_init(OTHER), RESULT], reader=Reader))
    assert rec.error is None and rec.sha == "a" * 40
    assert len(warned) == 1 and "RuntimeError" in warned[0]


def test_the_version_is_read_once_per_cycle_from_the_first_init(tmp_path):
    log = tmp_path / "s.jsonl"
    log.write_text("not json\n" + json.dumps(_init(" 1.2.3 ")) + "\n"
                   + json.dumps(_init(OTHER)) + "\n", encoding="utf-8")
    assert usage_cause.cli_version_from_log(log) == "1.2.3"


def test_a_hostile_version_reaches_the_log_as_one_short_ascii_line(tmp_path):
    log = tmp_path / "s.jsonl"
    log.write_text(json.dumps(_init("9\x1b[31m\n" + chr(0xE9) + "x" * 5000)) + "\n",
                   encoding="utf-8")
    got = usage_cause.cli_version_from_log(log)
    assert got.isascii() and got.isprintable() and len(got) <= usage_cause.TOOL_CAP


# ---- one shared pin -----------------------------------------------------------

def _assigned_names(path):
    tree = ast.parse(path.read_text(encoding="utf-8"))
    return {t.id for node in ast.walk(tree) if isinstance(node, ast.Assign)
            for t in node.targets if isinstance(t, ast.Name)}


def _imported_from_the_shared_module(path):
    tree = ast.parse(path.read_text(encoding="utf-8"))
    return {a.name for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)
            and node.module == "ops.loop.subagent_cli" for a in node.names}


def test_the_pin_test_imports_the_pin_and_holds_none_of_its_own():
    assert {"FLAG", "PINNED_CLI"} <= _imported_from_the_shared_module(PIN_TEST)
    assert not {"FLAG", "PINNED_CLI"} & _assigned_names(PIN_TEST)
    assert {"FLAG", "PINNED_CLI"} <= _assigned_names(Path(subagent_cli.__file__))


def test_the_tool_rewrites_the_module_the_executor_reads():
    assert repin.PIN_FILE.resolve() == Path(subagent_cli.__file__).resolve()
    assert repin.FLAG is subagent_cli.FLAG
    assert Path(executor._subagent_cli_module().__file__).resolve() == repin.PIN_FILE.resolve()


def test_a_repin_of_the_real_module_changes_the_verdict(tmp_path):
    copy = tmp_path / "subagent_cli.py"
    copy.write_bytes(repin.PIN_FILE.read_bytes())
    results = [repin.ControlResult(n, True, version=None if n == "unknown" else OTHER, rc=1)
               for n in repin.CONTROLS]
    m = repin.Measurement(tmp_path, "QX", repin.CONTROLS, results)

    def same(name, _cw, _rc, _err, _log):
        return next(r for r in results if r.name == name)

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(repin, "grade", same)
        out = repin.write_pin(m, pin_file=copy, today="2026-12-18")
    assert out == {"old": subagent_cli.PINNED_CLI, "new": OTHER, "changed": True}
    spec = importlib.util.spec_from_file_location("rm2222_repinned", copy)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert mod.PINNED_CLI == OTHER
    assert mod.drift_reason(OTHER) is None
    assert mod.drift_reason(subagent_cli.PINNED_CLI)


def test_the_controller_restarts_when_the_pin_moves(tmp_path):
    name = Path(subagent_cli.__file__).name
    assert name in loop_controller.CODE_FILES
    for other in loop_controller.CODE_FILES:
        (tmp_path / other).write_text("x = 1\n", encoding="utf-8")
    before = loop_controller.code_file_digests(tmp_path)
    (tmp_path / name).write_text("x = 2\n", encoding="utf-8")
    assert name in loop_controller.stale_code_reason(before, tmp_path)


def test_the_executor_loaded_by_path_still_finds_the_pin(tmp_path):
    """The launcher loads executor.py by file path, with no repo root on sys.path."""
    code = ("import importlib.util, sys\n"
            "spec = importlib.util.spec_from_file_location('rc_loop_executor', sys.argv[1])\n"
            "mod = importlib.util.module_from_spec(spec)\n"
            "sys.modules[spec.name] = mod\n"
            "spec.loader.exec_module(mod)\n"
            "print(mod._subagent_cli_module().PINNED_CLI)\n")
    proc = subprocess.run([sys.executable, "-I", "-c", code, executor.__file__],
                          cwd=tmp_path, capture_output=True, text=True, timeout=60,
                          check=False, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout.strip() == subagent_cli.PINNED_CLI
