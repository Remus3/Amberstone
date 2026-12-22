"""RM-2248: the Phase 3 watcher never ends a process it cannot identify.

The only real processes here are children this file starts itself; the
supervisor stand-in is an ``agents/supervisor.py`` in a temp folder, which
opens no port and writes no file.
"""
from __future__ import annotations

import json
import subprocess
import sys
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from ops import phase3_guard as guard
from ops import rc_supervisor as sup
from tests.test_rc_supervisor_phase3_deferral_s202c9 import PID, _Rig

ROOT = Path(__file__).resolve().parent.parent
_SLEEPER = "import sys\nprint('up', flush=True)\nsys.stdin.read()\n"


def _lock(**ages_s: float) -> dict:
    now = datetime.now(timezone.utc)
    return {field: (now - timedelta(seconds=age)).isoformat() for field, age in ages_s.items()}


@pytest.fixture
def child(tmp_path):
    """Start throwaway children and end them; each has printed one line."""
    (tmp_path / "agents").mkdir()
    (tmp_path / "agents" / "supervisor.py").write_text(_SLEEPER, encoding="utf-8")
    procs = []

    def start(*args: str) -> subprocess.Popen:
        flags = 0x08000000 if sys.platform == "win32" else 0
        proc = subprocess.Popen([sys.executable, *args], cwd=tmp_path, text=True,
                                stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                creationflags=flags)
        procs.append(proc)
        assert proc.stdout.readline().strip() == "up"
        return proc

    yield start
    for proc in procs:
        proc.kill()
        proc.communicate()


# ------------------------------------------------------------ identify()


def test_the_process_that_wrote_the_lockfile_is_phase3(child):
    proc = child("-m", "agents.supervisor")
    assert guard.identify(proc.pid, _lock(started_at=0, heartbeat_at=0)) == guard.PHASE3


def test_a_later_process_is_not_phase3_even_with_the_same_command(child):
    proc = child("-m", "agents.supervisor")
    assert guard.identify(proc.pid, _lock(started_at=3600, heartbeat_at=60)) == guard.OTHER


def test_an_unrelated_python_is_not_phase3_even_when_it_is_older(child):
    proc = child("-c", _SLEEPER, "agents.supervisor")
    assert guard.identify(proc.pid, _lock(started_at=0)) == guard.OTHER


def test_an_old_lockfile_is_judged_by_its_heartbeat(child):
    proc = child("-m", "agents.supervisor")
    assert guard.identify(proc.pid, _lock(heartbeat_at=0)) == guard.PHASE3
    assert guard.identify(proc.pid, _lock(heartbeat_at=3600)) == guard.OTHER


@pytest.mark.parametrize("lock", [{}, {"started_at": None}, {"started_at": "soon", "heartbeat_at": 5}])
def test_a_lockfile_without_a_time_identifies_nothing(child, lock):
    proc = child("-m", "agents.supervisor")
    assert guard.identify(proc.pid, lock) == guard.UNKNOWN


def test_a_naive_time_reads_as_utc():
    assert guard.recorded_epoch({"started_at": "2026-12-20T00:00:00"}) == datetime(
        2026, 12, 20, tzinfo=timezone.utc).timestamp()


def test_an_ended_process_is_gone(child):
    proc = child("-m", "agents.supervisor")
    proc.kill()
    proc.wait(timeout=30)
    assert guard.identify(proc.pid, _lock(started_at=0)) in {guard.GONE, guard.OTHER}


def _fake_psutil(monkeypatch, *, created=0.0, cmdline=None, error=None):
    import psutil

    def process(_pid):
        if error is not None:
            raise error
        return SimpleNamespace(create_time=lambda: created, cmdline=lambda: cmdline)

    monkeypatch.setattr(guard, "psutil", SimpleNamespace(
        Process=process, Error=psutil.Error, NoSuchProcess=psutil.NoSuchProcess))


def test_a_refused_or_failing_query_is_unknown(monkeypatch):
    import psutil

    for error in (psutil.AccessDenied(PID), OSError("no"), ValueError("no"), OverflowError("no")):
        _fake_psutil(monkeypatch, error=error)
        assert guard.identify(PID, _lock(started_at=0)) == guard.UNKNOWN
    _fake_psutil(monkeypatch, error=psutil.NoSuchProcess(PID))
    assert guard.identify(PID, _lock(started_at=0)) == guard.GONE


def test_an_unreadable_command_line_is_unknown(monkeypatch):
    _fake_psutil(monkeypatch, cmdline=[])
    assert guard.identify(PID, _lock(started_at=0)) == guard.UNKNOWN


def test_without_psutil_nothing_is_identified(monkeypatch):
    monkeypatch.setattr(guard, "psutil", None)
    assert guard.identify(PID, _lock(started_at=0)) == guard.UNKNOWN


# ------------------------------------------------------------ the kill itself


@pytest.fixture
def rig(tmp_path, monkeypatch):
    monkeypatch.delenv(sup.PHASE3_TASK_ROUTE_ENV, raising=False)
    return _Rig(tmp_path / "rig")


@pytest.fixture
def kill_path(rig, monkeypatch):
    """The real kill path of a watcher on the real guard; the kill is a fake."""
    rig.watcher._guard = rig.real_guard
    kill = MagicMock(return_value=True)
    monkeypatch.setattr(sup, "_kill_pid", kill)
    return SimpleNamespace(rig=rig, kill=kill)


def _write_lock(rig, pid: int, *, started_ago_s: float) -> None:
    now = datetime.now(timezone.utc)
    rig.lockfile.write_text(json.dumps({
        "pid": pid, "started_at": (now - timedelta(seconds=started_ago_s)).isoformat(),
        "heartbeat_at": now.isoformat(), "host": "T"}), encoding="utf-8")


def test_the_kill_ends_the_identified_process(kill_path, child, monkeypatch):
    proc = child("-m", "agents.supervisor")
    _write_lock(kill_path.rig, proc.pid, started_ago_s=0)
    monkeypatch.setattr(sup, "_pid_alive", MagicMock(side_effect=[True, False]))
    assert kill_path.rig.watcher._default_restarter(proc.pid) is True
    kill_path.kill.assert_called_once_with(proc.pid)


def test_the_kill_checks_the_identity_again(kill_path, child, monkeypatch):
    """The id changed hands after the decision to kill."""
    proc = child("-m", "agents.supervisor")
    _write_lock(kill_path.rig, proc.pid, started_ago_s=3600)
    monkeypatch.setattr(sup, "_pid_alive", lambda _pid: True)
    assert kill_path.rig.watcher._default_restarter(proc.pid) is False
    kill_path.kill.assert_not_called()


def test_the_kill_is_off_when_a_new_supervisor_took_the_lockfile(kill_path, child, monkeypatch):
    proc = child("-m", "agents.supervisor")
    _write_lock(kill_path.rig, proc.pid + 1, started_ago_s=0)
    monkeypatch.setattr(sup, "_pid_alive", lambda _pid: True)
    assert kill_path.rig.watcher._default_restarter(proc.pid) is False
    kill_path.kill.assert_not_called()


@pytest.mark.skipif(sys.platform != "win32", reason="the kill is a Windows call")
def test_the_real_kill_ends_this_tests_own_child(rig, child):
    rig.watcher._guard = rig.real_guard
    proc = child("-m", "agents.supervisor")
    _write_lock(rig, proc.pid, started_ago_s=0)
    waiter = threading.Thread(target=proc.wait, daemon=True)
    waiter.start()   # collects the child, as the service host does
    rig.watcher._default_restarter(proc.pid)
    waiter.join(30)
    assert proc.returncode == 1


# ------------------------------------------------------------ loading the guard


def _run(code: str, cwd: Path) -> str:
    out = subprocess.run([sys.executable, "-B", "-c", code], cwd=cwd, text=True, timeout=60,
                         capture_output=True, check=False,
                         creationflags=0x08000000 if sys.platform == "win32" else 0)
    assert out.returncode == 0, out.stderr
    return out.stdout.strip()


def test_the_guard_loads_when_the_supervisor_runs_as_a_script():
    """The launcher runs ops/rc_supervisor.py by path, so ``ops`` is no package there."""
    code = "import rc_supervisor as s\nprint(s.KillGuard.__module__)"
    assert _run(code, ROOT / "ops") == "phase3_guard"


def test_half_an_edit_of_the_guard_does_not_stop_the_supervisor(tmp_path):
    (tmp_path / "phase3_guard.py").write_text("def f(:\n", encoding="utf-8")
    source = (ROOT / "ops" / "rc_supervisor.py").read_bytes()
    (tmp_path / "rc_supervisor.py").write_bytes(source)
    assert _run("import rc_supervisor as s\nprint(s.KillGuard)", tmp_path) == "None"


def test_without_the_guard_nothing_is_ended(rig):
    rig.watcher._guard = None
    rig.beat(age_s=600)
    rig.host("running")
    results = [rig.check(0.1) for _ in range(20)]
    assert {r["state"] for r in results} == {"identity_unknown"}
    assert sum(r["report"] for r in results) == 1
    rig.kill.assert_not_called()


# ------------------------------------------------------------ the decision


_HOSTS = {
    "missing": lambda _rig: None,
    "stale": lambda rig: rig.host("failed", age_s=600),
    "pending": lambda rig: rig.host("pending"),
    "halted": lambda rig: rig.host("halted"),
    "running": lambda rig: rig.host("running"),
    "failed": lambda rig: rig.host("failed"),
}


@pytest.mark.parametrize("host", sorted(_HOSTS))
@pytest.mark.parametrize("trigger", ["stale_heartbeat", "stale_code"])
@pytest.mark.parametrize("who", [guard.OTHER, guard.UNKNOWN])
def test_no_kill_and_one_report_when_the_pid_is_not_phase3(rig, who, trigger, host):
    rig.guard.who = who
    if trigger == "stale_code":
        rig.beat()
        rig.deploy()
    else:
        rig.beat(age_s=600)
    _HOSTS[host](rig)
    results = [rig.check(0.1) for _ in range(20)]
    rig.kill.assert_not_called()
    assert {r["trigger"] for r in results} == {trigger}
    assert sum(r["report"] for r in results) == 1
    assert len(rig.logs) == 1
    assert who in rig.logs[0]


def test_an_unidentified_process_has_its_own_state(rig):
    rig.guard.who = guard.UNKNOWN
    rig.beat(age_s=600)
    rig.host("running")
    assert rig.check()["state"] == "identity_unknown"


def test_a_hung_phase3_is_still_killed_at_once(rig):
    rig.beat(age_s=600)
    rig.host("running")
    assert rig.check()["state"] == "restarting"
    rig.kill.assert_called_once_with(PID)
