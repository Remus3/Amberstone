"""S144-R-241: the "is another ingest running?" checks see a pythonw.exe ingest.

The hourly replay pull (RC-ReplayRosterPull) runs under pythonw.exe. The three
tools that ask Windows for a running ingest asked for python.exe only, so
--wait-for-idle did not wait for it and the chain watch called it idle.
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

from tests._module_view import this_thread_only
from tests._timing_budget import fleet_test_guard
from tools import build_rank_baselines, replay_chain_watch, timeline_ingest

PROBES = {
    "timeline_ingest": timeline_ingest._other_ingest_running,
    "build_rank_baselines": build_rank_baselines._others_running,
    "replay_chain_watch": replay_chain_watch.busy,
}
BOTH_NAMES = {"python.exe", "pythonw.exe"}
_NO_WINDOW = 0x08000000 if os.name == "nt" else 0


@pytest.mark.parametrize("name", sorted(PROBES))
def test_the_probe_asks_for_both_interpreters(name, monkeypatch):
    commands = []

    def record(argv, **_kwargs):
        commands.append(argv[-1])
        return subprocess.CompletedProcess(argv, 0, stdout="0\n", stderr="")

    monkeypatch.setattr(subprocess, "run", this_thread_only(record, subprocess.run))
    assert not PROBES[name]()
    assert commands, "the probe ran no command"
    for command in commands:
        wql = re.search(r'-Filter "([^"]*)"', command)
        assert wql, command
        terms = wql.group(1).split(" OR ")
        assert {t.removeprefix("Name='").removesuffix("'") for t in terms} == BOTH_NAMES


@pytest.mark.skipif(os.name != "nt", reason="asks Windows for its process list")
@pytest.mark.parametrize("exe", sorted(BOTH_NAMES))
def test_a_running_pull_is_seen_under_either_interpreter(exe, tmp_path):
    interpreter = Path(sys.executable).with_name(exe)
    if not interpreter.exists():
        pytest.skip(f"no {exe} beside this interpreter")
    # Named like the real tool; it only waits for its stdin to close.
    dummy = tmp_path / "dummy_replay_roster_pull.py"
    dummy.write_text("import sys\nsys.stdin.read()\n", encoding="utf-8", newline="\n")
    proc = subprocess.Popen([str(interpreter), str(dummy)], stdin=subprocess.PIPE,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                            creationflags=_NO_WINDOW)
    try:
        seen = {name: probe() for name, probe in PROBES.items()}
        assert proc.poll() is None, "the dummy ended before the probes were done"
    finally:
        proc.stdin.close()
        try:
            proc.wait(timeout=30)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=fleet_test_guard.budget(30))
    assert seen["timeline_ingest"] is True
    assert seen["build_rank_baselines"] is True
    assert "replay_roster_pull" in seen["replay_chain_watch"]
