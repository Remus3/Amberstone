"""S144-Q-285: a spaced bash array value stays counted - CLOSED as a true count.

Filed (s144 queue cycle 383) as an over-count: `a=( git -C <rc> commit -n )`
answers _has_bypass True and places at RC, yet bash never runs an array
value. Under the s144 queue cycle 396 ruling (B), a count may be REMOVED
only for a shape where the shell provably runs nothing.

Measured s144 queue cycle 397 (Windows PowerShell 5.1 and PowerShell 7):
PowerShell RUNS the body. `a=( Write-Host RAN )` prints RAN before the
`a=` command fails to resolve, and so do `declare -a a=( .. )`, `local a=(
.. )`, `export a=( .. )`, `arr+=( .. )` and `echo a=( .. )`: the `( .. )`
is an argument-mode group (S144-Q-280), evaluated first. The gate reads
PowerShell and bash commands alike, so the count is right for PowerShell
and the row closes with no code change: these shapes stay counted (fail
closed), pinned below so a later over-count removal (S144-Q-264 /
S144-Q-271 / S144-Q-279) cannot take them.

The live half (test_powershell_runs_the_group) re-measures the reason on
this box and skips where neither PowerShell is installed.

Not this row: the GLUED `a=(git -C <rc> commit -n)` that S144-Q-280
decided as bash data is a PowerShell run too (measured the same way), so
it is an under-count; filed as S144-Q-295, not changed here.

Reverses if: a PowerShell release stops evaluating the group in these
shapes (the live test fails), or the gate stops reading PowerShell
commands - then the spaced array is a pure bash array and may be removed
under ruling B.
"""
from __future__ import annotations

import base64
import os
import shutil
import subprocess
from pathlib import Path

import pytest

from tools import stop_claim_gate as gate

# Run from <tmp>/caller; ../rc is RC, ../other another repo.
KEPT_AT_RC = [
    "a=( git -C ../rc commit -n )",
    "a=(  git -C ../rc commit -n)",
    "declare -a a=( git -C ../rc commit -n )",
    "local a=( git -C ../rc commit -n )",
    "export a=( git -C ../rc commit -n )",
    "arr+=( git -C ../rc commit -n )",
    "echo a=( git -C ../rc commit -n )",
    "a=( git -C ../rc push --no-verify )",
    "cd ../rc; a=( git commit -n )",
]
EXACT = [
    ("a=( git -C ../other commit -n )", ["other"]),
    ("cd ../other; a=( git commit -n )", ["other"]),
]
# No bypass in the body: nothing to count, in either shell.
NO_BYPASS = [
    "a=( git -C ../rc status )",
    "a=( git -C ../rc log -n 3 )",
    "a=( 'git -C ../rc commit -n' )",
]


def _repos(tmp_path):
    for name in ("rc", "other", "caller"):
        (tmp_path / name / ".git").mkdir(parents=True, exist_ok=True)
    caller = (tmp_path / "caller").as_posix()
    return caller, gate._git_common_dir((tmp_path / "rc").as_posix())


def _names(targets):
    return [None if t is None else Path(t).name for t in targets]


@pytest.mark.parametrize("shape", KEPT_AT_RC)
def test_a_spaced_array_body_stays_counted_at_rc(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is True
    assert gate._has_bypass(shape, late=False) is True
    assert _names(gate._bypass_targets(shape, caller)) == ["rc"]
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize(("shape", "expected"), EXACT)
def test_a_spaced_array_body_is_placed_where_it_runs(shape, expected,
                                                     tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert _names(gate._bypass_targets(shape, caller)) == expected
    assert gate._bypass_hits_rc(shape, caller, rc_common) is False


@pytest.mark.parametrize("shape", NO_BYPASS)
def test_a_spaced_array_without_a_bypass_is_not_counted(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is False
    assert gate._bypass_targets(shape, caller) == []
    assert gate._bypass_hits_rc(shape, caller, rc_common) is False


# The KEPT_AT_RC heads with a marker in place of the git command.
_PS_HEADS = ["a=( {} )", "declare -a a=( {} )", "local a=( {} )",
             "export a=( {} )", "arr+=( {} )", "echo a=( {} )"]


def _powershells():
    found = []
    for name in ("powershell", "pwsh"):
        path = shutil.which(name)
        if path:
            found.append(pytest.param(path, id=name))
    return found or [pytest.param(None, id="none")]


@pytest.mark.parametrize("exe", _powershells())
def test_powershell_runs_the_group(exe):
    """The reason the count is kept, measured live: each head prints its
    marker, so PowerShell ran the body."""
    if exe is None:
        pytest.skip("no PowerShell on this box")
    markers = [f"Q285MARK{i}" for i in range(len(_PS_HEADS))]
    script = "\n".join(
        "try { " + head.format("Write-Host " + marker) + " } catch { }"
        for head, marker in zip(_PS_HEADS, markers))
    encoded = base64.b64encode(script.encode("utf-16-le")).decode("ascii")
    kwargs = {}
    if os.name == "nt":
        kwargs["creationflags"] = 0x08000000  # CREATE_NO_WINDOW
    done = subprocess.run(
        [exe, "-NoProfile", "-NonInteractive", "-EncodedCommand", encoded],
        capture_output=True, text=True, timeout=120, check=False, **kwargs)
    ran = [marker for marker in markers if marker in done.stdout]
    assert ran == markers, (done.stdout, done.stderr)
