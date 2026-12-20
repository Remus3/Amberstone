"""S144-P-1269: the loop controller takes HEAD as the cycle's commit and only
cross-checks the executor's reported sha.

Measured 2026-12-17 at lane/repo HEAD f2fc068839 (ops/loop/loop_controller.py,
the C2 block): ``new_sha = rec.sha or head()``. After S144-P-1268 the executor
hands over a 7..64 hex id or "", but a well-formed id is still model text:

- a FABRICATED id (names no commit) skipped the HEAD read, so a cycle that
  committed nothing but reported a fresh id each time read as progress and the
  same-sha no-progress guard never fired; the auditor then diffed a range git
  cannot resolve;
- an ABBREVIATED id of the real HEAD never equals the 40-char prev_sha the
  loop seeds from head(), and a later cycle that reports nothing reads the full
  id, so one commit read as two (progress on a cycle that did nothing);
- a real but OLDER commit (the previous cycle's id repeated) was audited
  instead of what actually landed.

DONE_SCHEMA itself asks for "the live git HEAD after your commit", so HEAD is
the authority. The fix: ``cycle_sha(reported)`` returns HEAD; a reported id
that does not resolve to HEAD is logged (with what it names, if anything) and
HEAD wins. Only when HEAD cannot be read does a vetted reported id stand in,
which is the pre-fix behaviour for a git outage.
"""
from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parent.parent
_SRC = _ROOT / "ops" / "loop" / "loop_controller.py"
_HEAD = "a" * 40
_OLD = "b" * 40


def _load():
    name = "loop_controller_uut_s144p1269"
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, _SRC)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def controller():
    return _load()


@pytest.fixture
def logs(controller, monkeypatch):
    seen: list[str] = []
    monkeypatch.setattr(controller, "log", seen.append)
    return seen


def _fake_git(head: str, commits: dict[str, str]):
    """A git() double: rev-parse HEAD prints head; `<id>^{commit}` prints the
    full id commits maps it to, else nothing (what --verify -q does)."""
    calls: list[tuple[str, ...]] = []

    def git(*args):
        calls.append(args)
        if args == ("rev-parse", "HEAD"):
            return head
        if args[:3] == ("rev-parse", "--verify", "-q"):
            token = args[3]
            assert token.endswith("^{commit}"), token
            return commits.get(token[: -len("^{commit}")], "")
        raise AssertionError(f"unexpected git call {args}")

    git.calls = calls
    return git


def test_no_report_reads_head(controller, logs, monkeypatch):
    monkeypatch.setattr(controller, "git", _fake_git(_HEAD, {}))
    assert controller.cycle_sha("") == _HEAD
    assert logs == []


def test_reported_head_is_head_and_logs_nothing(controller, logs, monkeypatch):
    monkeypatch.setattr(controller, "git", _fake_git(_HEAD, {_HEAD: _HEAD}))
    assert controller.cycle_sha(_HEAD) == _HEAD
    assert logs == []


def test_an_abbreviated_head_reads_as_the_full_head(controller, logs, monkeypatch):
    """prev_sha is seeded from head() (40 chars): a short id must not read as
    a different commit."""
    monkeypatch.setattr(controller, "git", _fake_git(_HEAD, {"aaaaaaa": _HEAD}))
    assert controller.cycle_sha("aaaaaaa") == _HEAD
    assert logs == []


def test_a_fabricated_id_is_logged_and_head_wins(controller, logs, monkeypatch):
    monkeypatch.setattr(controller, "git", _fake_git(_HEAD, {}))
    assert controller.cycle_sha("deadbeef") == _HEAD
    assert len(logs) == 1, logs
    assert "deadbeef" in logs[0]
    assert "names no commit" in logs[0]
    assert "using HEAD" in logs[0]


def test_an_older_real_commit_is_logged_and_head_wins(controller, logs, monkeypatch):
    monkeypatch.setattr(controller, "git", _fake_git(_HEAD, {_OLD: _OLD}))
    assert controller.cycle_sha(_OLD) == _HEAD
    assert len(logs) == 1, logs
    assert "names bbbbbbbb" in logs[0]
    assert "aaaaaaaa" in logs[0]


def test_a_git_outage_keeps_the_vetted_report(controller, logs, monkeypatch):
    """HEAD unreadable (git() degraded to ""): the pre-fix behaviour stands."""
    monkeypatch.setattr(controller, "git", _fake_git("", {}))
    assert controller.cycle_sha(_OLD) == _OLD
    assert len(logs) == 1, logs
    assert "HEAD unreadable" in logs[0]


def test_a_git_outage_with_no_report_is_empty(controller, logs, monkeypatch):
    monkeypatch.setattr(controller, "git", _fake_git("", {}))
    assert controller.cycle_sha("") == ""
    assert logs == []


@pytest.mark.parametrize("raw", [None, 0, 12345678, b"aaaaaaa", ["a" * 40],
                                 "  ", "not a sha", "-q", "--all", "A" * 40 + "x"])
def test_a_report_that_is_not_a_hex_id_never_reaches_git(controller, logs,
                                                         monkeypatch, raw):
    """rec.sha is vetted by executor.done_sha, but cycle_sha re-vets: a value
    starting with '-' must never become a rev-parse option."""
    fake = _fake_git(_HEAD, {})
    monkeypatch.setattr(controller, "git", fake)
    assert controller.cycle_sha(raw) == _HEAD
    assert fake.calls == [("rev-parse", "HEAD")]


def test_a_mixed_case_report_compares_lower_case(controller, logs, monkeypatch):
    monkeypatch.setattr(controller, "git", _fake_git(_HEAD, {_HEAD: _HEAD}))
    assert controller.cycle_sha(_HEAD.upper()) == _HEAD
    assert logs == []


def test_the_log_line_is_clipped(controller, logs, monkeypatch):
    monkeypatch.setattr(controller, "git", _fake_git(_HEAD, {}))
    long_id = "c" * 64
    assert controller.cycle_sha(long_id) == _HEAD
    assert long_id not in logs[0]
    assert len(logs[0]) < 120, logs[0]


def test_the_c2_block_reads_the_cycle_commit_through_cycle_sha():
    src = _SRC.read_text(encoding="utf-8")
    assert "new_sha = cycle_sha(rec.sha)" in src
    assert "rec.sha or head()" not in src


def _git(repo: Path, *args: str) -> str:
    out = subprocess.run(["git", "-C", str(repo), *args], capture_output=True,
                         encoding="utf-8", check=True, timeout=60)
    return out.stdout.strip()


def test_against_a_real_repository(controller, logs, monkeypatch, tmp_path):
    """End to end through the real git() helper: HEAD wins over an older
    commit, an abbreviated HEAD expands, a fabricated id names no commit."""
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q")
    ident = ("-c", "user.name=t", "-c", "user.email=t@example.invalid",
             "-c", "commit.gpgsign=false", "-c", "core.hooksPath=")
    _git(repo, *ident, "commit", "-q", "--allow-empty", "-m", "one")
    old = _git(repo, "rev-parse", "HEAD")
    _git(repo, *ident, "commit", "-q", "--allow-empty", "-m", "two")
    new = _git(repo, "rev-parse", "HEAD")
    monkeypatch.setattr(controller, "ROOT", repo)

    assert controller.cycle_sha(new[:7]) == new
    assert controller.cycle_sha(old) == new
    assert controller.cycle_sha("0" * 40) == new
    assert controller.cycle_sha("") == new
    assert len(logs) == 2, logs
    assert f"names {old[:8]}" in logs[0]
    assert "names no commit" in logs[1]
