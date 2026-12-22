"""RM-2249 (d) and (e): the Phase 3 watcher asks the launcher before it kills or waits.

(d) A stale-code kill ends a WORKING process, so it is off once the launcher
gave up on Phase 3: nothing would start it again. (e) A dead Phase 3 with no
current launcher status is an ERROR again, because nobody is known to be
starting it. Every side effect is a fake.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import pytest

from ops import rc_supervisor as sup
from tests.test_rc_supervisor_phase3_deferral_s202c9 import PID, _incidents, _Rig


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


@pytest.fixture
def dead(rig):
    rig.beat()
    rig.alive.clear()
    return rig


# ------------------------------------------------------------ (d)


def test_stale_code_is_not_killed_after_the_launcher_gave_up(stale):
    stale.host("failed")
    results = [stale.check(0.1) for _ in range(20)]
    stale.kill.assert_not_called()
    assert {(r["state"], r["trigger"]) for r in results} == {("launcher_gave_up", "stale_code")}
    assert sum(r["report"] for r in results) == 1
    assert _incidents(results[0])[0]["severity"] == "ERROR"


@pytest.mark.parametrize("state", ["running", "pending"])
def test_the_reload_happens_once_the_launcher_is_back(stale, state):
    stale.host("failed")
    stale.check()
    stale.host(state)
    assert stale.check(1.0)["state"] == "restarting"
    stale.kill.assert_called_once_with(PID)


def test_an_old_gave_up_does_not_hold_the_reload(stale):
    """The status is out of date, so it says nothing about the launcher now."""
    stale.host("failed", age_s=600)
    assert stale.check()["state"] == "restarting"


# ------------------------------------------------------------ (e)


@pytest.mark.parametrize("age_s", [None, 600.0])
def test_a_dead_supervisor_without_a_current_launcher_status_is_an_error(dead, age_s):
    if age_s is not None:
        dead.host("running", age_s=age_s)
    results = [dead.check(1.0) for _ in range(60)]
    assert {r["state"] for r in results} == {"launcher_silent"}
    assert sum(r["report"] for r in results) == 1
    row = _incidents(results[0])[0]
    assert (row["severity"], row["result"]) == ("ERROR", "failed")
    dead.kill.assert_not_called()


def test_it_is_only_a_warning_while_the_launcher_reports(dead):
    dead.host("pending")
    row = _incidents(dead.check())[0]
    assert (row["severity"], row["result"]) == ("WARN", "pending")


def test_a_launcher_without_a_phase3_service_is_an_error(dead):
    dead.launcher.write_text(json.dumps({
        "updated": datetime.now(timezone.utc).isoformat(), "services": []}), encoding="utf-8")
    assert dead.check()["state"] == "launcher_silent"


def test_a_status_read_that_collides_with_the_rewrite_changes_nothing(dead, monkeypatch):
    dead.host("pending")
    assert dead.check()["state"] == "awaiting_launcher"
    real = Path.read_text

    def refuse(self, *args, **kwargs):
        if self == dead.launcher:
            raise PermissionError("in use")
        return real(self, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", refuse)
    res = dead.check(1.0)
    assert (res["state"], res["report"]) == ("awaiting_launcher", False)


def test_the_last_readable_status_still_gets_old(dead, monkeypatch):
    dead.host("pending")
    dead.check()
    dead.launcher.unlink()
    later = sup.time.time() + 60
    monkeypatch.setattr(sup, "time", type("T", (), {"time": staticmethod(lambda: later)}))
    assert dead.check(1.0)["state"] == "launcher_silent"
