"""P4 (s192): the Git Bash resolver never returns the WSL launcher, and a
miss skips with a reason that names what was found."""
from __future__ import annotations

import os
from pathlib import Path

import pytest

from tests import _git_bash
from tests._module_view import bind_which


def test_never_the_wsl_launcher():
    bash = _git_bash.git_bash()
    # None is a miss, not a pass (RM-2200): every CI and dev host here has bash.
    assert bash is not None, _git_bash.skip_reason()
    assert "system32" not in bash.lower(), bash


@pytest.mark.skipif(os.name != "nt", reason="Windows PATH shape")
def test_picks_git_bash_even_when_wsl_launcher_is_first_on_path(monkeypatch):
    real = _git_bash.git_bash()
    if real is None:
        pytest.fail(_git_bash.skip_reason() + " - Git for Windows is expected here")
    monkeypatch.delenv("CLAUDE_CODE_GIT_BASH_PATH", raising=False)
    monkeypatch.setenv("PATH", r"C:\Windows\System32;" + os.environ["PATH"])
    got = _git_bash.git_bash()
    assert got and "system32" not in got.lower() and Path(got).is_file(), got


def test_no_git_means_none_and_loud_reason(monkeypatch):
    monkeypatch.delenv("CLAUDE_CODE_GIT_BASH_PATH", raising=False)
    bind_which(monkeypatch, _git_bash, lambda n: None)
    if os.name == "nt":
        assert _git_bash.git_bash() is None
    reason = _git_bash.skip_reason()
    assert "no Git Bash found" in reason and "bash on PATH=None" in reason
