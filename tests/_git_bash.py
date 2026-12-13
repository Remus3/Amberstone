"""One resolution of Git Bash for tests (never System32's WSL launcher).

On Windows a PATH with System32 ahead of Git (a PowerShell-launched suite)
makes shutil.which("bash") pick bash.exe, the WSL LAUNCHER, which does not
hand its -c argument through verbatim. Resolve Git Bash explicitly:
CLAUDE_CODE_GIT_BASH_PATH, else bin/bash.exe or usr/bin/bash.exe beside the
git on PATH. A caller that cannot find one skips with skip_reason(), which
names what WAS found, so a skip is never silent.
"""
from __future__ import annotations

import os
import shutil
from pathlib import Path


def git_bash(name: str = "bash") -> str | None:
    if os.name != "nt":
        return shutil.which(name)
    override = os.environ.get("CLAUDE_CODE_GIT_BASH_PATH", "").strip()
    if override and Path(override).is_file():
        return override
    git = shutil.which("git")
    if not git:
        return None
    for parent in list(Path(git).resolve().parents)[:3]:
        for rel in (f"bin/{name}.exe", f"usr/bin/{name}.exe"):
            if (parent / rel).is_file():
                return str(parent / rel)
    return None


def skip_reason(what: str = "Git Bash") -> str:
    """Loud skip text: no Git Bash found; names the bash that PATH does hold."""
    on_path = shutil.which("bash")
    return (f"no {what} found (CLAUDE_CODE_GIT_BASH_PATH unset or missing, "
            f"no bin/bash.exe beside git={shutil.which('git')!r}); "
            f"bash on PATH={on_path!r} is not used when it is the WSL launcher")
