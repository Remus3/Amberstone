"""S144-P-1388 - the replay chain watchdog sees a pythonw ingest and reports its faults.

RC-ReplayChainWatch runs tools/replay_chain_watch.py under pythonw.exe, so nobody
reads what it prints: the exit code is its one signal. It answered 0 when the busy
probe failed, when the re-enable did not take and when the miner crashed. And the
"is another ingest running" probes of three tools asked for python.exe only, while
RC-ReplayRosterPull, the ingest they name, runs under pythonw.exe.
"""
from __future__ import annotations

import re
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
    TimeoutExpired = subprocess.TimeoutExpired

    def __init__(self, *, counts="0 0 0 0", states=("Ready",), miner=(0, "mined", "")):
        self.counts, self.states, self.miner = counts, list(states), miner
        self.enabled = self.mined = self.asked = 0

    def run(self, argv, **_kwargs):
        command = argv[-1]
        if "Win32_Process" in command:
            self.asked += 1
            answer = self.counts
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
def log(tmp_path, monkeypatch):
    path = tmp_path / "logs" / "replay_chain_watch.log"
    monkeypatch.setattr(replay_chain_watch, "LOG", path)
    return path


@pytest.fixture
def watch(monkeypatch, log):
    def _watch(*argv, grew=False, **box_args):
        box = _Box(**box_args)
        monkeypatch.setattr(replay_chain_watch, "subprocess", box)
        monkeypatch.setattr(replay_chain_watch, "timelines_count", lambda: 5)
        monkeypatch.setattr(replay_chain_watch, "needs_mine", lambda: grew)
        return replay_chain_watch.main(list(argv)), box
    return _watch


_TIMEOUT = subprocess.TimeoutExpired("powershell", 60)
_UNKNOWN = 3  # RM-2276: "could not tell", apart from 1 (a failed act) and argparse's 2


@pytest.mark.parametrize(("answer", "reason"), [
    (_TIMEOUT, "no answer in 60 s"), (OSError("no powershell"), "no powershell"), ("", "no answer"),
    ("Get-CimInstance : denied", "denied"), ("0 0 0", "0 0 0"), ("0 0 0 x", "0 0 0 x")])
def test_a_failed_busy_probe_changes_nothing_and_is_logged(watch, log, capsys, answer, reason):
    rc, box = watch(counts=answer, states=["Disabled"], grew=True)
    assert (rc, box.enabled, box.mined) == (_UNKNOWN, 0, 0)
    assert "cannot tell" in capsys.readouterr().out
    lines = log.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 1
    assert re.match(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\S* cannot tell", lines[0]), lines
    assert reason in lines[0]


def test_one_query_answers_for_every_name(watch, capsys):
    """RM-2276: four queries were four chances to pass the limit on a busy machine."""
    rc, box = watch(counts="0 0 0 2", states=["Disabled"], grew=True)
    assert (rc, box.asked, box.enabled, box.mined) == (0, 1, 0, 0)
    assert "busy=['ladder_role_scout']" in capsys.readouterr().out


def test_status_only_reports_an_unknown_busy_state(watch, log, capsys):
    rc, box = watch("--status", counts="", states=["Disabled"], grew=True)
    assert (rc, box.enabled, box.mined) == (0, 0, 0)
    assert "busy=unknown" in capsys.readouterr().out
    assert not log.exists()


def test_a_pass_that_could_tell_logs_nothing(watch, log):
    assert watch(states=["Disabled", "Ready"], grew=True)[0] == 0
    assert not log.exists()


def test_a_log_that_cannot_be_written_does_not_change_the_answer(watch, monkeypatch, tmp_path):
    blocker = tmp_path / "file"
    blocker.write_text("", encoding="utf-8", newline="\n")
    monkeypatch.setattr(replay_chain_watch, "LOG", blocker / "watch.log")
    assert watch(counts="")[0] == _UNKNOWN


def test_a_re_enable_that_took_is_a_success(watch, capsys):
    rc, box = watch(states=["Disabled", "Ready"])
    assert (rc, box.enabled) == (0, 1)
    assert f"re-enabled {_PULL} -> Ready" in capsys.readouterr().out


@pytest.mark.parametrize("after", ["Disabled", "", _TIMEOUT])
def test_a_re_enable_that_did_not_take_is_reported(watch, after):
    rc, box = watch(states=["Disabled", after])
    assert (rc, box.enabled) == (1, 1)


@pytest.mark.parametrize("state", ["", "Unknown", _TIMEOUT])
def test_an_unreadable_task_state_is_logged_and_still_mines(watch, log, capsys, state):
    rc, box = watch(states=[state], grew=True)
    assert (rc, box.enabled, box.mined) == (_UNKNOWN, 0, 1)
    assert "already" not in capsys.readouterr().out
    assert len(log.read_text(encoding="utf-8").splitlines()) == 1


def test_a_failed_miner_outranks_an_unreadable_task_state(watch):
    assert watch(states=[""], grew=True, miner=(3, "", "bad"))[0] == 1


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
    monkeypatch.setattr(replay_chain_watch, "_ps", lambda cmd: seen.append(cmd) or "0 0 0 0")
    assert replay_chain_watch.busy() == []
    assert len(seen) == 1
    assert "-ErrorAction Stop" in seen[0]
    assert seen[0].startswith("$ErrorActionPreference = 'Stop';")


@pytest.mark.skipif(sys.platform != "win32", reason="runs the real PowerShell query")
def test_the_real_query_gives_no_answer_when_windows_refuses_it(monkeypatch):
    real = replay_chain_watch._ps
    monkeypatch.setattr(replay_chain_watch, "_ps",
                        lambda cmd: real(cmd.replace("Win32_Process", "Win32_NoSuchClass")))
    running, reason = replay_chain_watch._ask_busy()
    assert running is None
    assert "exit 1" in reason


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
