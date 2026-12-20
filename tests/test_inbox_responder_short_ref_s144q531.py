"""S144-Q-531: a same-named tag or branch never stands in for the public tip.

git resolves `origin/main` to refs/tags/origin/main and refs/heads/origin/main
before refs/remotes/origin/main. The responder calls a byte public when it is
reachable from the pushed branch, so a local ref of that name, pointing at a
commit nobody pushed, must neither widen the export nor pass the pre-check.
These arms run real git: the resolution order is git's, so a stub cannot show it.
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from tools.inbox_responder_exec import precheck_measure
from tools.inbox_responder_export import ExportFailed, ensure_export

PUBLIC_REF = "refs/remotes/origin/main"
SHADOWS = [("tag", "origin/main"), ("branch", "origin/main")]


def _git(cwd: Path, *args: str) -> str:
    done = subprocess.run(["git", *args], cwd=str(cwd), check=True, capture_output=True)
    return done.stdout.decode("ascii").strip()


@pytest.fixture
def repo(tmp_path: Path) -> SimpleNamespace:
    """A repo whose origin/main is one commit behind an unpushed local commit."""
    if shutil.which("git") is None:
        pytest.skip("git not on PATH - this fixture builds a real repo")
    work = tmp_path / "work repo"
    work.mkdir()
    _git(work, "init", "-b", "main")
    _git(work, "config", "user.email", "rc@example.invalid")
    _git(work, "config", "user.name", "RC Test")
    _git(work, "config", "commit.gpgsign", "false")
    (work / "tracked.txt").write_bytes(b"public\n")
    _git(work, "add", "tracked.txt")
    _git(work, "commit", "-m", "public tree")
    public = _git(work, "rev-parse", "HEAD")
    _git(work, "update-ref", PUBLIC_REF, public)
    (work / "unpushed.txt").write_bytes(b"not public yet\n")
    _git(work, "add", "unpushed.txt")
    _git(work, "commit", "-m", "local only")
    return SimpleNamespace(work=work, public=public, private=_git(work, "rev-parse", "HEAD"))


def _export(repo: SimpleNamespace, state_root: Path, **kw: str) -> Path:
    def runner(args: list, *, timeout_s: float) -> SimpleNamespace:
        return _run(["git", *args], repo.work, timeout_s)

    return ensure_export(repo.work, state_root, runner=runner, timeout_s=60,
                         max_bytes=4096 * 1024, **kw)


def _run(argv: list, cwd: Path, timeout_s: float) -> SimpleNamespace:
    done = subprocess.run(argv, cwd=str(cwd), capture_output=True, timeout=timeout_s, check=False)
    return SimpleNamespace(exit_code=done.returncode, stdout=done.stdout, stderr=done.stderr,
                           timed_out=False, exc=None)


def _precheck(repo: SimpleNamespace, *argv: str) -> str | None:
    return precheck_measure(
        ["git", *argv], timeout_s=60,
        runner=lambda args, *, timeout_s: _run(args, repo.work, timeout_s))


@pytest.mark.parametrize("shadow", SHADOWS)
@pytest.mark.parametrize("kw", [{}, {"ref": "origin/main"}, {"ref": PUBLIC_REF}])
def test_the_export_holds_the_pushed_tree_past_a_same_named_ref(
        repo: SimpleNamespace, tmp_path: Path, shadow: tuple, kw: dict) -> None:
    _git(repo.work, *shadow, repo.private)
    out = _export(repo, tmp_path / "state", **kw)
    assert out.name == repo.public[:12]
    assert sorted(p.name for p in out.iterdir()) == ["tracked.txt"]


@pytest.mark.parametrize("shadow", SHADOWS)
def test_the_export_refuses_when_only_a_same_named_ref_exists(
        repo: SimpleNamespace, tmp_path: Path, shadow: tuple) -> None:
    _git(repo.work, "update-ref", "-d", PUBLIC_REF)
    _git(repo.work, *shadow, repo.private)
    with pytest.raises(ExportFailed) as caught:
        _export(repo, tmp_path / "state", ref="origin/main")
    assert caught.value.detail == "no-origin-main"
    assert not (tmp_path / "state").exists()


def test_the_export_still_takes_a_ref_without_a_slash(
        repo: SimpleNamespace, tmp_path: Path) -> None:
    assert _export(repo, tmp_path / "state", ref="HEAD").name == repo.private[:12]


@pytest.mark.parametrize("shadow", SHADOWS)
def test_the_precheck_holds_an_unpushed_commit_past_a_same_named_ref(
        repo: SimpleNamespace, shadow: tuple) -> None:
    _git(repo.work, *shadow, repo.private)
    assert _precheck(repo, "show", "--stat", repo.private) == "executor:rev-not-public"
    # The measure would print what the short name resolves to: the unpushed commit.
    assert _precheck(repo, "log", "origin/main") == "executor:rev-not-public"
    assert _precheck(repo, "show", "--stat", repo.public) is None


def test_the_precheck_allows_the_short_name_when_nothing_shadows_it(
        repo: SimpleNamespace) -> None:
    assert _precheck(repo, "log", "origin/main", "-n", "1") is None
    assert _precheck(repo, "show", "--stat", repo.private) == "executor:rev-not-public"
