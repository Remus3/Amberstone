"""The Phase 3 watcher leaves a starting supervisor alone, up to a limit.

``acquire_lock`` (``agents/_supervisor_common.py``) writes the lockfile without
``heartbeat_at``; the first heartbeat follows when ``Supervisor.start`` ends.
The watcher read that gap as a dead supervisor and killed it. Every side effect
is a fake.
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from ops import rc_supervisor as sup
from tests.test_rc_supervisor_phase3_deferral_s202c9 import PID, _Rig

ROOT = Path(__file__).resolve().parent.parent
LIMIT = 60.0


@pytest.fixture
def rig(tmp_path, monkeypatch):
    monkeypatch.delenv(sup.PHASE3_TASK_ROUTE_ENV, raising=False)
    rig = _Rig(tmp_path)
    rig.host("running")
    return rig


def _claim(rig, started_at: object, pid: int = PID) -> None:
    """Write the lockfile as acquire_lock does: no heartbeat yet."""
    rig.lockfile.write_text(
        json.dumps({"pid": pid, "started_at": started_at, "host": "T"}), encoding="utf-8")


def _iso(offset_s: float = 0.0) -> str:
    return (datetime.now(timezone.utc) + timedelta(seconds=offset_s)).isoformat()


def test_a_starting_supervisor_is_left_alone_and_raises_nothing(rig):
    _claim(rig, _iso())
    for _ in range(30):
        res = rig.check(1.0)
        assert (res["state"], res["acted"], res["report"]) == ("phase3_starting", False, False)
    rig.kill.assert_not_called()
    assert rig.logs == []
    assert rig.watcher.to_dict()["last_state"] == "phase3_starting"
    rig.beat()
    assert rig.check(1.0)["state"] == "healthy"


# A clock set back or forward leaves a start time in the future or long ago.
@pytest.mark.parametrize("offset_s", [0.0, 86400.0, -86400.0])
def test_a_hung_start_is_killed_at_the_limit_whatever_the_clock_says(rig, offset_s):
    _claim(rig, _iso(offset_s))
    assert rig.check()["state"] == "phase3_starting"
    assert rig.check(LIMIT - 1.0)["state"] == "phase3_starting"
    rig.host("running")
    res = rig.check(1.0)
    assert (res["state"], res["trigger"]) == ("restarting", "missing_lockfile")
    rig.kill.assert_called_once_with(PID)


@pytest.mark.parametrize("started_at", [None, "soon", 5])
def test_an_unreadable_start_time_gives_no_endless_hold(rig, started_at):
    """The fake guard names it Phase 3; the real one calls it unknown (ERROR)."""
    _claim(rig, started_at)
    assert rig.check()["state"] == "phase3_starting"
    assert rig.check(LIMIT)["state"] == "restarting"


def test_the_real_guard_reports_a_lockfile_without_any_time(rig):
    rig.watcher._guard = rig.real_guard
    _claim(rig, None)
    res = rig.check()
    assert (res["state"], res["report"]) == ("identity_unknown", True)
    rig.kill.assert_not_called()


def test_each_process_gets_its_own_limit(rig):
    _claim(rig, _iso())
    rig.check()
    rig.alive.add(PID + 1)
    _claim(rig, _iso(), PID + 1)
    assert rig.check(LIMIT)["state"] == "phase3_starting"


def test_only_an_identified_process_is_starting(rig):
    rig.guard.who = "other"
    _claim(rig, _iso())
    assert rig.check()["state"] == "awaiting_launcher"


def test_a_broken_heartbeat_is_not_a_start(rig):
    rig.lockfile.write_text(json.dumps(
        {"pid": PID, "started_at": _iso(), "heartbeat_at": "x"}), encoding="utf-8")
    assert rig.check()["state"] == "restarting"


def test_kills_at_the_limit_never_make_the_launcher_give_up():
    """The launcher gives up after more than max_restarts exits inside window_s."""
    limit = sup._Phase3Watcher._START_LIMIT_S
    backoff = json.loads(
        (ROOT / "ops/launcher/services.json").read_text(encoding="utf-8"))["backoff"]
    assert limit == LIMIT
    assert limit >= backoff["stable_s"]
    assert (limit + backoff["initial_s"]) * backoff["max_restarts"] > backoff["window_s"]
