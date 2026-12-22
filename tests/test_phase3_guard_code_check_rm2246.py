"""RM-2246: a stale-code kill waits until the code on disk can start.

The real check runs against the repo's own ``agents.supervisor`` and against
small stand-ins in a temp folder. No process is killed here and no service is
started: the check only imports, in a child process of its own.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from ops import phase3_guard as guard
from ops import rc_supervisor as sup
from tests._module_view import bind_subprocess
from tests.test_rc_supervisor_phase3_deferral_s202c9 import PID, _incidents, _Rig

ROOT = Path(__file__).resolve().parent.parent
_NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0


# ------------------------------------------------------------ startup_error()


@pytest.fixture
def tree(tmp_path):
    (tmp_path / "agents").mkdir()
    main = tmp_path / "agents" / "supervisor.py"
    main.write_text("from agents import helper\nVALUE = helper.VALUE\n", encoding="utf-8")
    (tmp_path / "agents" / "helper.py").write_text("VALUE = 1\n", encoding="utf-8")
    return tmp_path


def _error(root: Path, *sources: Path) -> str:
    return guard.startup_error(root, sources, sup._run_quiet)


def test_code_that_imports_has_no_error(tree):
    assert _error(tree) == ""


def test_a_removed_name_is_an_error(tree):
    (tree / "agents" / "helper.py").write_text("OTHER = 1\n", encoding="utf-8")
    assert "VALUE" in _error(tree)


def test_a_missing_module_is_an_error(tree):
    (tree / "agents" / "helper.py").unlink()
    assert "helper" in _error(tree)


def test_a_syntax_error_is_found_before_a_process_starts(tree):
    """Also in a file that agents.supervisor imports only later."""
    late = tree / "agents" / "late.py"
    late.write_text("def f(:\n", encoding="utf-8")
    run = MagicMock()
    assert "late.py" in guard.startup_error(tree, [late], run)
    run.assert_not_called()


def test_a_changed_file_that_is_gone_again_is_skipped(tree):
    assert _error(tree, tree / "agents" / "gone.py") == ""


def test_an_import_that_never_ends_is_stopped(tree, monkeypatch):
    (tree / "agents" / "helper.py").write_text(
        "import time\ntime.sleep(600)\nVALUE = 1\n", encoding="utf-8")
    monkeypatch.setattr(guard, "IMPORT_TIMEOUT_S", 2.0)
    assert "did not end" in _error(tree)


def test_the_child_runs_the_services_interpreter_without_a_window(tree, monkeypatch):
    run = MagicMock(return_value=subprocess.CompletedProcess([], 0, b"", b""))
    bind_subprocess(monkeypatch, sup, run=run)
    assert _error(tree) == ""
    (argv,), kwargs = run.call_args
    assert argv[0] == sys.executable
    assert kwargs["creationflags"] == _NO_WINDOW
    assert kwargs["cwd"] == tree
    assert kwargs["timeout"] == guard.IMPORT_TIMEOUT_S


_SPY = """
import json, os, sys, threading
seen = []
def hook(name, args):
    if name in ("socket.bind", "socket.connect", "subprocess.Popen", "sqlite3.connect"):
        seen.append([name, str(args)[:200]])
    elif name == "open" and isinstance(args[1], str) and set(args[1]) & set("wax+"):
        seen.append([name, str(args[0])])
sys.addaudithook(hook)
import agents.supervisor
seen.extend(["thread", t.name] for t in threading.enumerate()
            if t is not threading.main_thread())
print("SPY" + json.dumps(seen))
"""


def test_importing_the_real_supervisor_starts_nothing(tmp_path):
    """The check is safe only while the import opens no port, thread or live file."""
    env = {**os.environ, "RC_PHASE3_STATE_DIR": str(tmp_path), "RC_PHASE3_LOG_DIR": str(tmp_path)}
    out = subprocess.run([sys.executable, "-B", "-c", _SPY], cwd=ROOT, env=env, text=True,
                         capture_output=True, timeout=120, check=False,
                         creationflags=_NO_WINDOW)
    line = next((ln for ln in out.stdout.splitlines() if ln.startswith("SPY")), None)
    assert line, out.stderr
    assert json.loads(line[3:]) == [["open", str(tmp_path / "supervisor.log")]]


def test_the_real_supervisor_passes_its_own_check():
    watcher = sup._Phase3Watcher
    sources = guard.changed_sources(ROOT, (
        watcher._WATCHED_CODE_FILES, watcher._WATCHED_CODE_DIRS,
        watcher._EXCLUDED_CODE_DIRS), 0.0)
    names = {p.relative_to(ROOT).as_posix() for p in sources}
    assert {"agents/supervisor.py", "core/queue_modes.py"} <= names
    assert not any(n.startswith("agents/daemon_slayer/") for n in names)
    assert guard.startup_error(ROOT, sources, sup._run_quiet) == ""


# ------------------------------------------------------------ KillGuard.code_hold()


class _Bench:
    """A KillGuard on a fake clock whose check answers what the test says."""

    def __init__(self, tmp_path: Path) -> None:
        self.now = 0.0
        self.answer = ""
        self.logs: list[str] = []
        self.checks = 0
        self.gate = threading.Event()
        self.gate.set()
        self.guard = guard.KillGuard(tmp_path, self.logs.append, MagicMock(), ((), (), ()))
        self.guard._clock = lambda: self.now
        self.guard._check = self._check

    def _check(self, _since) -> str:
        self.checks += 1
        answer = self.answer
        self.gate.wait(30)
        return answer

    def ask(self, code, advance_s: float = 0.0):
        """Ask, let a running check end, and ask again."""
        self.now += advance_s
        first = self.guard.code_hold(code, 0.0)
        if self.guard._job is None:
            return first
        self.guard._job.thread.join(30)
        return self.guard.code_hold(code, 0.0)


@pytest.fixture
def bench(tmp_path):
    return _Bench(tmp_path)


def test_good_code_lets_the_kill_through(bench):
    assert bench.guard.code_hold(1.0, 0.0) == "stale_code_checking"
    assert bench.ask(1.0) is None
    assert bench.checks == 1


def test_the_check_never_blocks_the_caller(bench):
    bench.gate.clear()
    assert bench.guard.code_hold(1.0, 0.0) == "stale_code_checking"
    assert bench.guard.code_hold(1.0, 0.0) == "stale_code_checking"
    assert bench.checks <= 1
    bench.gate.set()


def test_bad_code_holds_and_logs_once_per_code_state(bench):
    bench.answer = "ImportError: no name x"
    for _ in range(50):
        assert bench.ask(1.0, 60.0) == "stale_code_unstartable"
    assert len(bench.logs) == 1
    assert "no name x" in bench.logs[0]
    assert bench.ask(2.0) == "stale_code_unstartable"
    assert len(bench.logs) == 2


def test_the_reload_goes_ahead_once_the_edit_is_complete(bench):
    bench.answer = "SyntaxError"
    bench.ask(1.0)
    bench.answer = ""
    assert bench.ask(2.0) is None


def test_a_fix_outside_the_watched_files_is_found_by_the_retry(bench):
    """The code time does not move when another folder or a package is fixed."""
    bench.answer = "ImportError"
    bench.ask(1.0)
    bench.answer = ""
    assert bench.ask(1.0, guard.RETRY_S - 1.0) == "stale_code_unstartable"
    assert bench.checks == 1
    assert bench.ask(1.0, 1.0) is None


def test_an_edit_during_the_check_is_checked_again(bench):
    bench.gate.clear()
    bench.guard.code_hold(1.0, 0.0)
    bench.gate.set()
    bench.guard._job.thread.join(30)
    bench.answer = "SyntaxError"
    assert bench.guard.code_hold(2.0, 0.0) == "stale_code_checking"
    assert bench.ask(2.0) == "stale_code_unstartable"


def test_an_old_pass_is_not_used(bench):
    """A task can hold the kill for half an hour after the check."""
    bench.ask(1.0)
    bench.answer = "ImportError"
    assert bench.ask(1.0, guard.PASS_FRESH_S) == "stale_code_unstartable"


def test_a_check_that_dies_is_a_refusal(bench, monkeypatch):
    monkeypatch.setattr(threading, "excepthook", lambda _args: None)
    bench.guard._check = MagicMock(side_effect=ZeroDivisionError)
    assert bench.ask(1.0) == "stale_code_unstartable"


def test_a_check_that_cannot_run_is_a_refusal(bench):
    bench.guard._check = MagicMock(side_effect=OSError("no process"))
    assert bench.ask(1.0) == "stale_code_unstartable"
    assert "no process" in bench.logs[0]


def test_a_wedged_check_is_given_up_and_tried_again(bench):
    bench.gate.clear()
    assert bench.guard.code_hold(1.0, 0.0) == "stale_code_checking"
    bench.now += guard.ABANDON_S + 1.0
    assert bench.guard.code_hold(1.0, 0.0) == "stale_code_unstartable"
    bench.gate.set()
    assert bench.ask(1.0, guard.RETRY_S) is None


def test_an_unknown_code_time_never_kills(bench):
    assert bench.ask(None) == "stale_code_checking"
    assert bench.checks == 0


# ------------------------------------------------------------ the watcher


@pytest.fixture
def rig(tmp_path, monkeypatch):
    monkeypatch.delenv(sup.PHASE3_TASK_ROUTE_ENV, raising=False)
    rig = _Rig(tmp_path)
    rig.beat()
    rig.deploy()
    return rig


def test_unstartable_code_keeps_the_old_process(rig):
    rig.guard.code = "stale_code_unstartable"
    results = [rig.check(0.1) for _ in range(20)]
    rig.kill.assert_not_called()
    assert {r["state"] for r in results} == {"stale_code_unstartable"}
    assert sum(r["report"] for r in results) == 1
    assert _incidents(results[0])[0]["severity"] == "ERROR"
    rig.guard.code = None
    assert rig.check()["state"] == "restarting"
    rig.kill.assert_called_once_with(PID)


def test_a_running_check_is_no_incident(rig):
    rig.guard.code = "stale_code_checking"
    res = rig.check()
    assert (res["state"], res["report"]) == ("stale_code_checking", False)
    assert rig.logs == []
    rig.kill.assert_not_called()


def test_a_running_task_is_waited_for_before_the_check(rig):
    rig.row("t-1", "in_progress")
    rig.guard.code = "stale_code_unstartable"
    assert rig.check()["state"] == "stale_code_deferred"


def test_a_hung_process_is_killed_without_the_check(rig):
    rig.beat(age_s=120)
    rig.guard.code = "stale_code_unstartable"
    assert rig.check()["state"] == "restarting"


def test_the_watcher_on_the_real_guard_waits_for_the_edit(rig, monkeypatch):
    """End to end but for the identity and the kill: broken, then complete."""
    real = rig.watcher._guard = rig.real_guard
    monkeypatch.setattr(real, "identify", rig.guard.identify)

    def settle(advance_s: float = 0.0) -> str:
        state = rig.check(advance_s)["state"]
        if real._job is None:
            return state
        real._job.thread.join(60)
        return rig.check()["state"]

    main = rig.root / "agents" / "supervisor.py"
    main.write_text("import agents.not_there\n", encoding="utf-8")
    assert settle() == "stale_code_unstartable"
    assert any("not_there" in line for line in rig.logs)
    rig.kill.assert_not_called()
    main.write_text("DONE = True\n", encoding="utf-8")
    os.utime(main, (time.time() + 5, time.time() + 5))
    assert settle(1.0) == "restarting"
    rig.kill.assert_called_once_with(PID)
