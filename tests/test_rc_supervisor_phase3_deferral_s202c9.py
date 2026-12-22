"""s202 C9: the Phase 3 watcher defers a stale-code kill and leaves starts to the launcher.

Operator approval for the two edits to the frozen ``ops/rc_supervisor.py``
(chat, 2026-12-20): "frozen allowed".

Incident: at 2026-12-20 09:04Z the watcher killed ``agents.supervisor`` while
its own agent2 task was editing ``agents/``; the half-edit did not import, the
launcher gave up after 6 exits, and the watcher then recorded an incident
about every 30 s because it kept trying to start an unregistered task.

Every side effect is a fake: no process is killed or started.
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from agents import _supervisor_common as common
from ops import rc_supervisor as sup

PID = 9999


class FakeGuard:
    """Stands in for ops/phase3_guard.py: the pid is Phase 3 and the new code starts."""

    def __init__(self) -> None:
        self.who = "phase3"
        self.code: str | None = None

    def identify(self, _pid: int, _lock: dict) -> str:
        return self.who

    def code_hold(self, _code: float | None, _since: float | None) -> str | None:
        return self.code


class _Rig:
    """One watcher on a tmp tree, with a fake clock, pid check, guard and killer."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.guard = FakeGuard()
        self.state = root / "agents" / "state"
        self.state.mkdir(parents=True)
        self.lockfile = self.state / "lockfile"
        self.queue = self.state / "task_queue.jsonl"
        self.launcher = root / "rt" / "launcher_status.json"
        self.launcher.parent.mkdir()
        self.now = 1000.0
        self.alive = {PID}
        self.logs: list[str] = []
        self.kill = MagicMock(return_value=True)
        self.started = datetime.now(timezone.utc) - timedelta(hours=2)
        self.watcher = sup._Phase3Watcher(
            project_root=root, runtime_dir=root / "rt", log_fn=self.logs.append,
            lockfile_path=self.lockfile,
            budget_state_file=root / "rt" / "breaker.json",
            restarter=self.kill, pid_alive_fn=lambda pid: pid in self.alive,
            clock=lambda: self.now,
        )
        self.real_guard = self.watcher._guard
        self.watcher._guard = self.guard

    def beat(self, *, age_s: float = 0.0) -> None:
        hb = datetime.now(timezone.utc) - timedelta(seconds=age_s)
        self.lockfile.write_text(json.dumps({
            "pid": PID, "started_at": self.started.isoformat(),
            "heartbeat_at": hb.isoformat(), "host": "T"}), encoding="utf-8")

    def deploy(self) -> None:
        path = self.root / "agents" / "supervisor.py"
        path.write_text("# edited\n", encoding="utf-8")
        stamp = self.started.timestamp() + 600
        os.utime(path, (stamp, stamp))

    def row(self, task: str, status: str, *, after_start_s: float = 60.0) -> None:
        ts = (self.started + timedelta(seconds=after_start_s)).isoformat()
        with self.queue.open("a", encoding="utf-8", newline="\n") as f:
            f.write(json.dumps({"event": "x", "ts": ts, "task": {
                "id": task, "status": status, "updated_at": ts}}) + "\n")

    def host(self, state: str, *, age_s: float = 0.0) -> None:
        updated = datetime.now(timezone.utc) - timedelta(seconds=age_s)
        self.launcher.write_text(json.dumps({
            "updated": updated.isoformat(timespec="seconds"),
            "services": [{"name": "supervisor", "state": "running"},
                         {"name": "phase3_supervisor", "state": state}],
        }), encoding="utf-8")

    def check(self, advance_s: float = 0.0) -> dict:
        self.now += advance_s
        return self.watcher.check()


@pytest.fixture
def rig(tmp_path, monkeypatch):
    monkeypatch.delenv(sup.PHASE3_TASK_ROUTE_ENV, raising=False)
    return _Rig(tmp_path)


@pytest.fixture
def stale(rig):
    """A healthy supervisor on old code."""
    rig.beat()
    rig.deploy()
    return rig


# ------------------------------------------------------------ change 1: deferral


def test_idle_supervisor_on_stale_code_is_still_killed_at_once(stale):
    stale.row("t-1", "in_progress")
    stale.row("t-1", "completed", after_start_s=90)
    res = stale.check()
    assert (res["state"], res["trigger"]) == ("restarting", "stale_code")
    stale.kill.assert_called_once_with(PID)


def test_no_queue_file_means_no_deferral(stale):
    assert stale.check()["state"] == "restarting"


def test_running_task_defers_the_kill_and_logs_once(stale):
    stale.row("t-1", "in_progress")
    for _ in range(5):
        res = stale.check(1.0)
        assert res["state"] == "stale_code_deferred"
        assert res["acted"] is False
        assert not res.get("report")
    stale.kill.assert_not_called()
    assert len(stale.logs) == 1
    assert "t-1" in stale.logs[0]
    assert stale.watcher.to_dict()["last_state"] == "stale_code_deferred"


@pytest.mark.parametrize("terminal", ["completed", "failed"])
def test_kill_happens_once_when_the_task_ends(stale, terminal):
    stale.row("t-1", "in_progress")
    stale.check()
    stale.row("t-1", terminal, after_start_s=90)
    assert stale.check(1.0)["state"] == "restarting"
    assert stale.check(1.0)["state"] == "cooldown"
    stale.kill.assert_called_once_with(PID)


def test_kill_happens_when_the_bound_expires(stale):
    stale.row("t-1", "in_progress")
    bound = sup._Phase3Watcher._MAX_DEFERRAL_S
    stale.check()
    stale.beat()
    assert stale.check(bound - 1.0)["state"] == "stale_code_deferred"
    assert stale.check(1.0)["state"] == "restarting"
    assert "t-1" in stale.logs[-1]


def test_back_to_back_tasks_share_one_bound(stale):
    """A new task never renews the limit, so a busy queue cannot hold old code."""
    stale.row("t-1", "in_progress")
    stale.check()
    stale.row("t-1", "completed", after_start_s=90)
    stale.row("t-2", "in_progress", after_start_s=91)
    assert stale.check(900.0)["state"] == "stale_code_deferred"
    assert stale.check(sup._Phase3Watcher._MAX_DEFERRAL_S - 900.0)["state"] == "restarting"


def test_a_new_process_gets_its_own_bound(stale):
    stale.row("t-1", "in_progress")
    stale.check()
    stale.started += timedelta(minutes=30)
    stale.beat()
    stale.deploy()
    stale.row("t-2", "in_progress")
    res = stale.check(sup._Phase3Watcher._MAX_DEFERRAL_S)
    assert res["state"] == "stale_code_deferred"


def test_row_left_by_a_crashed_predecessor_never_defers(stale):
    stale.row("t-old", "in_progress", after_start_s=-30)
    assert stale.check()["state"] == "restarting"


def test_torn_and_foreign_lines_are_skipped(stale):
    stale.queue.write_bytes(b'\xff\xfe\n[1]\n{"task": 3}\n{"ts": 5, "task": {}}\n'
                            b'{"ts": "2099-01-01T00:00:00+00:00", "task": {"id": [1], "status": [2]}}\n')
    assert stale.check()["state"] == "restarting"
    stale.now += 100.0
    stale.row("t-1", "in_progress")
    with stale.queue.open("ab") as f:
        f.write(b'{"event":"completed","ts":"2026-')
    assert stale.check()["state"] == "stale_code_deferred"


def test_unreadable_queue_defers_within_the_bound(stale, monkeypatch):
    """The compactor holds a mandatory lock on the file, so a read can fail mid-task."""
    stale.row("t-1", "in_progress")
    real = Path.read_bytes

    def refuse(self):
        if self == stale.queue:
            raise PermissionError("locked")
        return real(self)

    monkeypatch.setattr(Path, "read_bytes", refuse)
    assert stale.check()["state"] == "stale_code_deferred"
    assert stale.check(sup._Phase3Watcher._MAX_DEFERRAL_S)["state"] == "restarting"


def test_unchanged_queue_is_parsed_once(stale, monkeypatch):
    stale.row("t-1", "in_progress")
    reads = []
    real = Path.read_bytes
    monkeypatch.setattr(Path, "read_bytes", lambda self: reads.append(self) or real(self))
    for _ in range(4):
        stale.check(1.0)
    assert reads.count(stale.queue) == 1


def test_hung_supervisor_is_killed_even_with_a_task_running(stale):
    stale.row("t-1", "in_progress")
    stale.check()
    stale.beat(age_s=120)
    res = stale.check(1.0)
    assert (res["state"], res["trigger"]) == ("restarting", "stale_heartbeat")
    stale.kill.assert_called_once_with(PID)


def test_bound_covers_the_default_task_and_matches_the_reconciler():
    bound = sup._Phase3Watcher._MAX_DEFERRAL_S
    assert bound > common.DEFAULT_SPAWN_TIMEOUT_SEC
    assert bound == common._RECONCILE_STALE_S


# ------------------------------------------------------------ change 2: the launcher owns starts


def _no_kill(monkeypatch):
    kill = MagicMock(return_value=True)
    monkeypatch.setattr(sup, "_kill_pid", kill)
    return kill


def test_default_restarter_only_ends_the_recorded_pid(rig, monkeypatch):
    rig.beat()
    kill = _no_kill(monkeypatch)
    monkeypatch.setattr(sup, "_pid_alive", MagicMock(side_effect=[True, False]))
    assert rig.watcher._default_restarter(PID) is True
    kill.assert_called_once_with(PID)


@pytest.mark.parametrize("pid", [None, PID])
def test_default_restarter_runs_nothing_when_no_process_is_left(rig, monkeypatch, pid):
    kill = _no_kill(monkeypatch)
    monkeypatch.setattr(sup, "_pid_alive", lambda _pid: False)
    assert rig.watcher._default_restarter(pid) is True
    kill.assert_not_called()


def test_dead_supervisor_is_reported_and_left_to_the_launcher(rig):
    rig.beat()
    rig.alive.clear()
    rig.host("pending")
    first = rig.check()
    assert (first["state"], first["trigger"]) == ("awaiting_launcher", "dead_pid")
    assert first["acted"] is False
    assert first["report"] is True
    assert not any(rig.check(1.0)["report"] for _ in range(120))
    rig.kill.assert_not_called()
    assert len(rig.logs) == 1


def test_launcher_gave_up_is_one_report_then_an_hourly_reminder(rig):
    rig.beat(age_s=120)
    rig.alive.clear()
    rig.host("failed")
    results = []
    for _ in range(120):
        rig.host("failed")
        results.append(rig.check(30.0))
    assert {r["state"] for r in results} == {"launcher_gave_up"}
    assert sum(r["report"] for r in results) == 1
    rig.host("failed")
    assert rig.check(60.0)["report"] is True
    rig.kill.assert_not_called()


def test_gave_up_is_a_state_change_after_awaiting(rig):
    rig.beat()
    rig.alive.clear()
    rig.host("pending")
    assert rig.check()["report"] is True
    rig.host("failed")
    res = rig.check(1.0)
    assert (res["state"], res["report"]) == ("launcher_gave_up", True)


def test_a_reused_pid_is_not_killed_after_the_launcher_gave_up(rig):
    rig.beat(age_s=3600)
    rig.host("failed")
    assert rig.check()["state"] == "launcher_gave_up"
    rig.kill.assert_not_called()


def test_recovery_re_arms_the_report(rig):
    rig.beat()
    rig.alive.clear()
    assert rig.check()["report"] is True
    rig.alive.add(PID)
    assert rig.check(1.0)["state"] == "healthy"
    rig.alive.clear()
    assert rig.check(1.0)["report"] is True


@pytest.mark.parametrize("raw", [b"", b"{", b"[]", b'{"services": 3}', b"\xff",
                                 b'{"updated": 1, "services": [null]}'])
def test_bad_launcher_status_never_reads_as_gave_up(rig, raw):
    rig.beat(age_s=120)
    rig.launcher.write_bytes(raw)
    assert rig.check()["state"] == "restarting"


def test_stale_launcher_status_is_ignored(rig):
    rig.beat(age_s=120)
    rig.host("failed", age_s=600)
    assert rig.check()["state"] == "restarting"


def test_the_gap_after_our_own_kill_is_not_an_incident(stale):
    stale.check()
    stale.alive.clear()
    res = stale.check(1.0)
    assert res["state"] == "cooldown"
    assert not res.get("report")


def test_a_kill_that_keeps_failing_reports_once(rig):
    rig.beat(age_s=120)
    rig.kill.return_value = False
    reports = [rig.check(31.0) for _ in range(4)]
    assert [r["state"] for r in reports] == ["restart_invocation_failed"] * 4
    assert [r["report"] for r in reports] == [True, False, False, False]


# ------------------------------------------------------------ what the incident log receives


def _incidents(result: dict) -> list[dict]:
    from ops.rc_incident_log import ACTIONS, RESULTS, SEVERITIES

    seen: list[dict] = []
    fake = SimpleNamespace(
        _phase3_watcher=SimpleNamespace(check=lambda: result), log=lambda _line: None,
        _record_incident=lambda severity, trigger, action, outcome, detail="": seen.append({
            "severity": severity, "trigger": trigger, "action": action,
            "result": outcome, "detail": detail}))
    sup.Supervisor._check_phase3(fake)
    for row in seen:   # a value outside these is rewritten to INFO / none / ok
        assert row["severity"] in SEVERITIES
        assert row["action"] in ACTIONS
        assert row["result"] in RESULTS
    return seen


@pytest.mark.parametrize(("state", "severity", "outcome"), [
    ("restarting", "WARN", "pending"),
    ("awaiting_launcher", "WARN", "pending"),
    ("launcher_gave_up", "ERROR", "failed"),
    ("restart_invocation_failed", "ERROR", "failed"),
])
def test_reported_states_reach_the_incident_log_readably(state, severity, outcome):
    rows = _incidents({"state": state, "trigger": "dead_pid", "report": True,
                       "pid": PID, "heartbeat_age_s": 4.0})
    assert len(rows) == 1
    assert rows[0]["severity"] == severity
    assert rows[0]["result"] == outcome
    assert rows[0]["trigger"] == "phase3_dead_pid"
    assert state in rows[0]["detail"]


def test_unreported_states_record_nothing():
    assert _incidents({"state": "launcher_gave_up", "trigger": "dead_pid", "report": False}) == []
    assert _incidents({"state": "healthy"}) == []
