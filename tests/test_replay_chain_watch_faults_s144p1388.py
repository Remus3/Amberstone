"""S144-P-1388 - the replay chain watchdog sees a pythonw ingest and reports its faults.

RC-ReplayChainWatch runs tools/replay_chain_watch.py under pythonw.exe, so nobody
reads what it prints: the exit code is its one signal. It answered 0 when the busy
probe failed, when the re-enable did not take and when the miner crashed. And the
"is another ingest running" probes of three tools asked for python.exe only, while
RC-ReplayRosterPull, the ingest they name, runs under pythonw.exe.
"""
from __future__ import annotations

import subprocess
import sys
import uuid
from pathlib import Path
from types import SimpleNamespace

import pytest

from tests._module_view import this_thread_only
from tools import build_rank_baselines, replay_chain_watch, timeline_ingest

_PULL = "RC-ReplayRosterPull"


class _Box:
    """Stands in for ``subprocess`` inside the watchdog only."""

    SubprocessError = subprocess.SubprocessError

    def __init__(self, *, counts="0", states=("Ready",), miner=(0, "mined", "")):
        self.counts, self.states, self.miner = counts, list(states), miner
        self.enabled = self.mined = 0

    def run(self, argv, **_kwargs):
        command = argv[-1]
        if "Win32_Process" in command:
            answer = self.counts(command) if callable(self.counts) else self.counts
        elif "Enable-ScheduledTask" in command:
            self.enabled += 1
            answer = ""
        elif "Get-ScheduledTask" in command:
            answer = self.states.pop(0) if len(self.states) > 1 else self.states[0]
        else:
            self.mined += 1
            if isinstance(self.miner, Exception):
                raise self.miner
            code, out, err = self.miner
            return SimpleNamespace(returncode=code, stdout=out, stderr=err)
        if isinstance(answer, Exception):
            raise answer
        return SimpleNamespace(returncode=0, stdout=answer + "\n", stderr="")


@pytest.fixture
def watch(monkeypatch):
    def _watch(*argv, grew=False, **box_args):
        box = _Box(**box_args)
        monkeypatch.setattr(replay_chain_watch, "subprocess", box)
        monkeypatch.setattr(replay_chain_watch, "timelines_count", lambda: 5)
        monkeypatch.setattr(replay_chain_watch, "needs_mine", lambda: grew)
        return replay_chain_watch.main(list(argv)), box
    return _watch


_TIMEOUT = subprocess.TimeoutExpired("powershell", 60)


@pytest.mark.parametrize("answer", [_TIMEOUT, OSError("no powershell"), "", "Get-CimInstance : denied"])
def test_a_failed_busy_probe_changes_nothing_and_is_reported(watch, capsys, answer):
    rc, box = watch(counts=answer, states=["Disabled"], grew=True)
    assert (rc, box.enabled, box.mined) == (1, 0, 0)
    assert "cannot tell" in capsys.readouterr().out


def test_one_seen_ingest_is_enough_when_another_probe_fails(watch, capsys):
    rc, box = watch(counts=lambda c: "1" if "ladder_role_scout" in c else "", states=["Disabled"], grew=True)
    assert (rc, box.enabled, box.mined) == (0, 0, 0)
    assert "ladder_role_scout" in capsys.readouterr().out


def test_status_only_reports_an_unknown_busy_state(watch, capsys):
    rc, box = watch("--status", counts="", states=["Disabled"], grew=True)
    assert (rc, box.enabled, box.mined) == (0, 0, 0)
    assert "busy=unknown" in capsys.readouterr().out


def test_a_re_enable_that_took_is_a_success(watch, capsys):
    rc, box = watch(states=["Disabled", "Ready"])
    assert (rc, box.enabled) == (0, 1)
    assert f"re-enabled {_PULL} -> Ready" in capsys.readouterr().out


@pytest.mark.parametrize("after", ["Disabled", "", _TIMEOUT])
def test_a_re_enable_that_did_not_take_is_reported(watch, after):
    rc, box = watch(states=["Disabled", after])
    assert (rc, box.enabled) == (1, 1)


@pytest.mark.parametrize("state", ["", "Unknown", _TIMEOUT])
def test_an_unreadable_task_state_is_reported_and_still_mines(watch, capsys, state):
    rc, box = watch(states=[state], grew=True)
    assert (rc, box.enabled, box.mined) == (1, 0, 1)
    assert "already" not in capsys.readouterr().out


@pytest.mark.parametrize("state", ["Ready", "Running", "Queued"])
def test_a_live_task_is_left_alone(watch, state):
    rc, box = watch(states=[state])
    assert (rc, box.enabled, box.mined) == (0, 0, 0)


def test_a_good_mine_is_a_success(watch, capsys):
    rc, box = watch(grew=True)
    assert (rc, box.mined) == (0, 1)
    assert "mined" in capsys.readouterr().out


def test_a_failed_miner_is_reported_with_its_error(watch, capsys):
    rc, _ = watch(grew=True, miner=(3, "reading 5 matches", "ValueError: bad corpus"))
    out = capsys.readouterr().out
    assert rc == 1
    assert "reading 5 matches" in out
    assert "ValueError: bad corpus" in out


@pytest.mark.parametrize("fault", [subprocess.TimeoutExpired("miner", 3600), OSError("no python")])
def test_a_miner_that_cannot_finish_is_reported_not_raised(watch, capsys, fault):
    rc, _ = watch(grew=True, miner=fault)
    assert rc == 1
    assert "miner" in capsys.readouterr().out


@pytest.mark.parametrize(("module", "probe"), [
    (build_rank_baselines, "_others_running"), (timeline_ingest, "_other_ingest_running"),
    (replay_chain_watch, "busy")])
def test_every_ingest_probe_asks_for_both_interpreters(monkeypatch, module, probe):
    seen = []

    def _run(argv, **_kwargs):
        seen.append(argv[-1])
        return SimpleNamespace(returncode=0, stdout="0\n", stderr="")

    # timeline_ingest imports subprocess inside the probe, so the module itself is patched.
    monkeypatch.setattr(subprocess, "run", this_thread_only(_run, subprocess.run))
    assert not getattr(module, probe)()
    assert seen
    for command in seen:
        assert "Name='python.exe' OR Name='pythonw.exe'" in command


def test_a_failed_process_query_is_no_answer(monkeypatch):
    """Without Stop a failed query counts no rows and prints 0, which reads as not busy."""
    seen = []
    monkeypatch.setattr(replay_chain_watch, "_ps", lambda cmd: seen.append(cmd) or "0")
    assert replay_chain_watch.busy() == []
    assert len(seen) == len(replay_chain_watch.BUSY_PATTERNS)
    for command in seen:
        assert "-ErrorAction Stop | Where-Object" in command


@pytest.mark.skipif(sys.platform != "win32", reason="asks the real Windows process list")
def test_the_real_probe_sees_a_pythonw_process(monkeypatch):
    pythonw = Path(sys.base_prefix) / "pythonw.exe"
    if not pythonw.is_file():
        pytest.skip("no pythonw.exe beside this interpreter")
    marker = f"rc_probe_{uuid.uuid4().hex}"
    monkeypatch.setattr(replay_chain_watch, "BUSY_PATTERNS", (marker,))
    # The child waits on its stdin, so closing the pipe ends it whatever happens here.
    with subprocess.Popen([str(pythonw), "-c", "import sys; sys.stdin.read()", marker],
                          stdin=subprocess.PIPE, creationflags=subprocess.CREATE_NO_WINDOW):
        assert replay_chain_watch.busy() == [marker]
    assert replay_chain_watch.busy() == []
