"""s197: ops/loop/run_lane.ps1 starts no worker while the git hooks are off.

On 2026-12-16 a lane worker unset core.hooksPath. Worktrees share one config file, so
every lane committed ungated for over four hours and nothing noticed. run_lane.ps1 is the
one runner every lane launch goes through, so it asks executor.gate_inactive_reason()
about the lane worktree right before the route. Driven on scratch repos, never this one.
"""
from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

from ops.loop import executor

ROOT = Path(__file__).resolve().parent.parent
LOOP = ROOT / "ops" / "loop"
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
FAKE_ROUTE = (
    "import os\n"
    "open(os.environ['RC_HOOKS_GUARD_RAN'], 'w', encoding='ascii').close()\n"
)


def _powershell_51():
    root = os.environ.get("SYSTEMROOT")
    exe = Path(root) / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe" \
        if root else None
    return exe if exe is not None and exe.is_file() else None


def _env():
    env = {k: v for k, v in os.environ.items()
           if k != "RC_LANE_MODEL" and not k.startswith("GIT_")}
    # the machine's own git config never answers for the scratch repo
    env["GIT_CONFIG_GLOBAL"] = os.devnull
    env["GIT_CONFIG_NOSYSTEM"] = "1"
    return env


def _git(repo, *args):
    subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True,
                   timeout=60, env=_env(), creationflags=NO_WINDOW)


@pytest.fixture
def lane(tmp_path):
    """A main checkout holding the runner and a lane repo, both under a spaced path."""
    main = tmp_path / "main tree" / "ops" / "loop"
    main.mkdir(parents=True)
    (main.parent / "fleet_kit").mkdir()
    for name in ("run_lane.ps1", "executor.py"):
        (main / name).write_bytes((LOOP / name).read_bytes())
    (main / "fleet_route.py").write_text(FAKE_ROUTE, encoding="ascii")
    repo = tmp_path / "lane tree"
    hooks = repo / ".githooks"
    hooks.mkdir(parents=True)
    for name in executor.HOOK_NAMES:
        hook = hooks / name
        hook.write_text("#!/bin/sh\nexit 0\n", encoding="ascii")
        hook.chmod(0o755)
    _git(tmp_path, "init", "-q", str(repo))
    _git(repo, "config", "core.hooksPath", ".githooks")
    return main, repo


def _run(tmp_path, main, repo):
    prompt = tmp_path / "s144-queue.md"
    prompt.write_text("prompt\n", encoding="ascii")
    ran, log = tmp_path / "ran", tmp_path / "lane.log"
    proc = subprocess.run(
        [str(_powershell_51()), "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
         str(main / "run_lane.ps1"), "-PromptFile", str(prompt), "-Cwd", str(repo),
         "-Log", str(log)],
        env={**_env(), "RC_HOOKS_GUARD_RAN": str(ran)}, cwd=str(tmp_path),
        capture_output=True, text=True, timeout=120, check=False, creationflags=NO_WINDOW)
    return proc.returncode, ran.exists(), log.read_text(encoding="utf-8-sig", errors="replace")


pytestmark = pytest.mark.skipif(_powershell_51() is None,
                                reason="Windows PowerShell 5.1 not present")


def test_live_hooks_let_the_worker_start(tmp_path, lane):
    rc, ran, log = _run(tmp_path, *lane)
    assert (rc, ran) == (0, True), log


def test_an_unset_hooks_path_starts_nothing(tmp_path, lane):
    main, repo = lane
    _git(repo, "config", "--unset", "core.hooksPath")
    rc, ran, log = _run(tmp_path, main, repo)
    assert (rc, ran) == (3, False), log
    assert "git hooks are off" in log
    assert "core.hooksPath is unset" in log


def test_a_check_that_cannot_run_starts_nothing(tmp_path, lane):
    main, repo = lane
    (main / "executor.py").unlink()
    rc, ran, log = _run(tmp_path, main, repo)
    assert (rc, ran) == (3, False), log
    assert "git hooks are off" in log
