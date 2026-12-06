"""Guard (S144-P-905): the real `.githooks/pre-push` keeps its exit contract, run end to end.

The hook is the one gate between a commit and the remote, and its comments
promise a contract that no test ran: each gate gets the captured ref lines on
stdin, a gate that halts (2) or faults (3) ends the hook with THAT code before
anything later runs (the identity gate with 1), the LFS upload is never reached
after a refusal, and on the clean path the hook's status is LFS's own. Existing
files pin text (tests/test_fleet_kit_v13_identity.py pins the identity gate
first, tests/test_sibling_name_sweep.py and
tests/test_credential_history_scan_rm492.py pin "gate before LFS, LFS last",
tests/test_fleet_kit_v19.py pins the identity line); none executes the hook, so
a `|| true` after a gate, an `exit 1` that replaced `exit "$SWEEP_RC"`, or a
replay that stopped feeding LFS its refs would all stay green.

Method: the REAL hook body is copied into a throwaway `git init` repo whose
`ops/fleet_kit/fleet_identity.py`, `tools/sibling_name_sweep.py` and
`tools/credential_history_scan.py` are logging stubs with a chosen exit code,
and whose PATH carries a fake `git-lfs` that logs its argv and stdin and exits
with a chosen code. Each case asserts the hook's exit status AND the exact list
of steps that ran, so a gate that exits early is told apart from a harness that
ran nothing. The first test is the positive control: a clean push must run all
four steps in order, hand the same ref lines to every one, pass the `$@`
arguments through and return LFS's status; every refusal test is meaningless
without it.

Blind spots, stated: the stubs replace the gates, so what each real gate
decides is covered by its own test file, not here; the FAULT-3 branches that
fire when no python is on PATH cannot be reached from a hook that already ran
the identity gate with `python` (a missing python makes that gate exit 1
first), so the 3 asserted here is the gates' own FAULT code propagating, not
those branches; a hook run by git itself (not `sh <hook>`) is covered by
tests/test_git_hook_gate_e2e.py for the commit-time hooks only. A gate script
that is absent makes the hook skip it silently by design (`[ -f ... ]`); that
is filed, not pinned.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
HOOK = ROOT / ".githooks" / "pre-push"

_SH = shutil.which("sh")
_GIT = shutil.which("git")
pytestmark = pytest.mark.skipif(
    _SH is None or _GIT is None, reason="needs sh and git on PATH")

REF_LINE = (
    "refs/heads/work 1111111111111111111111111111111111111111 "
    "refs/heads/work 0000000000000000000000000000000000000000"
)
ARGS = ("origin", "https://example.invalid/repo.git")

_GIT_REDIRECTS = (
    "GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_OBJECT_DIRECTORY",
    "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_COMMON_DIR", "GIT_NAMESPACE",
    "GIT_PREFIX",
)

_PY_STUB = """\
import os
import sys
data = sys.stdin.read().strip()
with open(os.environ["STUB_LOG"], "a", encoding="ascii") as fh:
    fh.write("%s|%s|%s\\n" % ("{name}", " ".join(sys.argv[1:]), data))
sys.exit({rc})
"""

_LFS_STUB = """#!/bin/sh
printf 'lfs|%s|%s\\n' "$*" "$(cat)" >> "$STUB_LOG"
exit {rc}
"""


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="ascii", newline="\n") as fh:
        fh.write(text)


def _holds_git_lfs(d: Path) -> bool:
    return any((d / n).exists() for n in ("git-lfs", "git-lfs.exe"))


def _fixture(tmp_path: Path, *, identity: int = 0, sweep: int = 0,
             cred: int = 0, lfs: int = 0, with_lfs: bool = True) -> dict:
    """Throwaway repo holding the real hook and stub gates; returns the run kit."""
    repo = tmp_path / "repo"
    repo.mkdir()
    env = {k: v for k, v in os.environ.items() if k not in _GIT_REDIRECTS}
    subprocess.run([_GIT, "init", "-q"], cwd=repo, env=env, check=True,
                   capture_output=True)
    (repo / ".githooks").mkdir()
    shutil.copyfile(HOOK, repo / ".githooks" / "pre-push")
    _write(repo / "ops" / "fleet_kit" / "fleet_identity.py",
           _PY_STUB.format(name="identity", rc=identity))
    _write(repo / "tools" / "sibling_name_sweep.py",
           _PY_STUB.format(name="sweep", rc=sweep))
    _write(repo / "tools" / "credential_history_scan.py",
           _PY_STUB.format(name="cred", rc=cred))
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    if with_lfs:
        _write(bin_dir / "git-lfs", _LFS_STUB.format(rc=lfs))
        # POSIX `command -v` and git's own lookup skip a file without the
        # execute bit, so a 0644 stub was passed over for the runner's real
        # /usr/bin/git-lfs (measured: CI runs 47227470619 / 47497669412 got
        # 2, real LFS refusing the fake ref, where the stub's 0 / 7 was due).
        # Windows ignores the mode, which is why the local run stayed green.
        (bin_dir / "git-lfs").chmod(0o755)
    # The hook calls the identity gate as bare `python`; a Linux box may
    # ship only python3, so the interpreter under test is put on PATH by
    # that name (POSIX only; on Windows the venv dir already holds it).
    py_dir = tmp_path / "pybin"
    py_dir.mkdir()
    if os.name != "nt":
        (py_dir / "python").symlink_to(sys.executable)
    # The hook needs python (the identity gate calls it by name), cat and
    # mktemp (coreutils next to sh), git. No `git-lfs` anywhere else.
    # Git's own directory also holds the real git-lfs, so the no-lfs case
    # leaves it off: the hook stops at its first line, before it needs git.
    dirs = [bin_dir if with_lfs else None, py_dir,
            Path(sys.executable).parent, Path(_SH).parent,
            Path(_GIT).parent if with_lfs else None]
    dirs = [d for d in dirs if d is not None]
    if not with_lfs:
        # On Linux sh, git and the real git-lfs share /usr/bin (CI runs
        # 47227470619 / 47497669412: the hook went on and ran the identity
        # gate), so every dir holding a git-lfs is dropped; sh itself is
        # invoked by absolute path and the first line needs only builtins.
        dirs = [d for d in dirs if not _holds_git_lfs(d)]
    path = os.pathsep.join(str(d) for d in dirs)
    env.update({"PATH": path, "PYTHON": "python",
                "STUB_LOG": str(tmp_path / "steps.log")})
    return {"repo": repo, "env": env, "log": tmp_path / "steps.log"}


def _run(kit: dict) -> tuple[int, list[tuple[str, str, str]]]:
    proc = subprocess.run(
        [_SH, ".githooks/pre-push", *ARGS], cwd=kit["repo"], env=kit["env"],
        input=REF_LINE + "\n", capture_output=True, text=True, timeout=120,
        check=False)
    log = kit["log"]
    steps = []
    if log.exists():
        for line in log.read_text(encoding="ascii").splitlines():
            name, args, stdin = line.split("|", 2)
            steps.append((name, args, stdin))
    return proc.returncode, steps


def _names(steps: list[tuple[str, str, str]]) -> list[str]:
    return [s[0] for s in steps]


def test_a_clean_push_runs_every_step_in_order_with_the_refs_replayed(tmp_path):
    """Positive control for every refusal below."""
    rc, steps = _run(_fixture(tmp_path))
    assert rc == 0
    assert _names(steps) == ["identity", "sweep", "cred", "lfs"], steps
    for name, _args, stdin in steps:
        assert stdin == REF_LINE, (name, stdin)
    assert steps[0][1] == "pre-push " + " ".join(ARGS)
    assert steps[1][1] == "--pre-push " + " ".join(ARGS)
    assert steps[2][1] == "--pre-push " + " ".join(ARGS)
    assert steps[3][1] == "pre-push " + " ".join(ARGS)


@pytest.mark.parametrize("rc_in", [1, 2, 7])
def test_a_refusing_identity_gate_ends_the_hook_with_one_before_any_other_step(
        tmp_path, rc_in):
    rc, steps = _run(_fixture(tmp_path, identity=rc_in))
    assert rc == 1
    assert _names(steps) == ["identity"], steps


@pytest.mark.parametrize("rc_in", [2, 3, 9])
def test_a_halting_or_faulting_sweep_ends_the_hook_with_its_code_before_lfs(
        tmp_path, rc_in):
    rc, steps = _run(_fixture(tmp_path, sweep=rc_in))
    assert rc == rc_in
    assert _names(steps) == ["identity", "sweep"], steps


@pytest.mark.parametrize("rc_in", [2, 3, 9])
def test_a_halting_or_faulting_credential_scan_ends_the_hook_with_its_code_before_lfs(
        tmp_path, rc_in):
    rc, steps = _run(_fixture(tmp_path, cred=rc_in))
    assert rc == rc_in
    assert _names(steps) == ["identity", "sweep", "cred"], steps


def test_on_the_clean_path_the_hook_status_is_the_lfs_status(tmp_path):
    rc, steps = _run(_fixture(tmp_path, lfs=7))
    assert rc == 7
    assert _names(steps) == ["identity", "sweep", "cred", "lfs"], steps


def test_a_missing_git_lfs_stops_the_hook_with_two_before_any_gate_runs(tmp_path):
    kit = _fixture(tmp_path, with_lfs=False)
    # Precondition: the PATH the hook sees really holds no git-lfs, else a
    # pass here would only say the box had one.
    held = [d for d in kit["env"]["PATH"].split(os.pathsep) if _holds_git_lfs(Path(d))]
    assert held == []
    rc, steps = _run(kit)
    assert rc == 2
    assert steps == []
