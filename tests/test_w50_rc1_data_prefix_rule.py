"""W50-RC-1 (RM-2202): data refreshes commit under `chore(data): <patch> ...`, one per patch, and repo_insights prints added lines with and without data/.

The rule is a NON-blocking commit-msg warning (scripts/data_commit_prefix.py, called from
scripts/precommit_msg_check.py after the subject passes); the exit code never changes.
"""
from __future__ import annotations

import importlib.util
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


def _load(name: str, rel: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / rel)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


dcp = _load("data_commit_prefix", "scripts/data_commit_prefix.py")
ri = _load("repo_insights_w50", "tools/repo_insights.py")

DATA_ONLY = [("data/daemon_slayer/16.24.1/a.json", 400000), ("data/meta/x.json", 10)]
CODE_ONLY = [("tools/ds_feed_index.py", 14), ("tests/test_x.py", 3)]
MIXED_BIG = DATA_ONLY + CODE_ONLY
MIXED_SMALL = [("data/loadouts/ahri.json", 4), ("core/build_order.py", 20)]


def _codes(subject, rows, prior=()):
    return [w.split(":", 1)[0] for w in dcp.data_prefix_warnings(subject, rows, prior)]


# -- grammar -------------------------------------------------------------------

@pytest.mark.parametrize(("subject", "patch"), [
    ("chore(data): 16.24.1 DS build tables + DDragon mirror", "16.24.1"),
    ("chore(data): 16.9 refresh", "16.9"),
    ("chore(data)!: 16.24.1 drop old tables", "16.24.1"),
    ("chore(data): refresh with no patch", ""),
])
def test_data_prefix_patch_is_parsed(subject, patch):
    assert dcp.is_data_subject(subject)
    assert dcp.data_patch(subject) == patch


@pytest.mark.parametrize("subject", [
    "chore(ds-patch): 16.23.1 -> 16.24.1 + DDragon 16.24.1",
    "data(ds): patch refresh 16.12.1 -> 16.13.1",
    "chore: data 16.24.1",
    "feat(data): 16.24.1 new table",
])
def test_other_subjects_are_not_the_data_prefix(subject):
    assert not dcp.is_data_subject(subject)


def test_the_data_prefix_passes_the_conventional_commits_check():
    chk = _load("precommit_msg_check_w50", "scripts/precommit_msg_check.py")
    assert chk.validate("chore(data): 16.24.1 DS build tables") == (True, None)


# -- the rule ------------------------------------------------------------------

def test_prefixed_data_only_commit_is_clean():
    assert _codes("chore(data): 16.24.1 DS build tables", DATA_ONLY) == []


def test_data_only_commit_without_the_prefix_warns():
    assert _codes("chore(ds-patch): 16.23.1 -> 16.24.1", DATA_ONLY) == ["W-UNPREFIXED"]


def test_prefixed_commit_touching_code_warns():
    assert _codes("chore(data): 16.24.1 tables", MIXED_BIG) == ["W-CODE"]
    assert _codes("chore(data): 16.24.1 tables", CODE_ONLY) == ["W-CODE"]


def test_prefixed_commit_without_a_patch_warns():
    assert _codes("chore(data): refresh tables", DATA_ONLY) == ["W-PATCH"]


def test_big_mixed_commit_without_the_prefix_warns_to_split():
    assert _codes("chore(ds-patch): 16.23.1 -> 16.24.1, ENGINE 1.293.0", MIXED_BIG) == ["W-MIXED"]


def test_small_mixed_and_code_only_commits_are_clean():
    assert _codes("fix(loadouts): ahri rune page", MIXED_SMALL) == []
    assert _codes("feat(tools): new thing", CODE_ONLY) == []
    assert _codes("feat(tools): empty", []) == []


def test_mixed_threshold_is_inclusive():
    at = [("data/a.json", dcp.MIXED_DATA_ADD_LIMIT), ("tools/a.py", 1)]
    below = [("data/a.json", dcp.MIXED_DATA_ADD_LIMIT - 1), ("tools/a.py", 1)]
    assert _codes("feat: x", at) == ["W-MIXED"]
    assert _codes("feat: x", below) == []


def test_second_data_commit_for_one_patch_warns():
    prior = ["docs: x", "chore(data): 16.24.1 DS build tables"]
    assert _codes("chore(data): 16.24.1 more tables", DATA_ONLY, prior) == ["W-DUP"]
    assert _codes("chore(data): 16.25.1 tables", DATA_ONLY, prior) == []


def test_a_web_data_path_is_not_a_data_path():
    assert not dcp.is_data_path("web/data/items_index.json")
    assert dcp.is_data_path("data/meta/ddragon_items.json")


def test_merge_and_revert_subjects_are_skipped():
    assert _codes("Merge branch 'lane/ds'", DATA_ONLY) == []
    assert _codes("Revert \"chore(data): 16.24.1 x\"", MIXED_BIG) == []


def test_numstat_parse_counts_binary_as_zero():
    text = "10\t2\tdata/a.json\n-\t-\tdata/icon.png\n3\t0\ttools/a.py\n\n"
    assert dcp.parse_numstat(text) == [("data/a.json", 10), ("data/icon.png", 0), ("tools/a.py", 3)]


# -- the hook path never blocks --------------------------------------------------

def _git(cwd: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True)


@pytest.mark.skipif(shutil.which("git") is None, reason="git not on PATH")
def test_checker_warns_but_exits_zero_in_a_synthetic_repo(tmp_path):
    repo = tmp_path / "r"
    (repo / "data").mkdir(parents=True)
    _git(repo, "init", "-q")
    (repo / "data" / "a.json").write_bytes(b"1\n2\n3\n")
    _git(repo, "add", "data/a.json")
    msg = tmp_path / "msg.txt"
    msg.write_bytes(b"feat(tools): unprefixed data refresh\n")
    env = {**os.environ, "PYTHONUTF8": "1"}
    out = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "precommit_msg_check.py"), str(msg)],
        cwd=repo, capture_output=True, text=True, env=env, check=False,
    )
    assert out.returncode == 0, out.stderr
    assert "W-UNPREFIXED" in out.stderr
    assert dcp.staged_rows(repo) == [("data/a.json", 3)]



def _run_hook_copy(scripts: Path, msg: Path) -> subprocess.CompletedProcess:
    env = {**os.environ, "PYTHONUTF8": "1"}
    return subprocess.run(
        [sys.executable, str(scripts / "precommit_msg_check.py"), str(msg)],
        cwd=scripts, capture_output=True, text=True, env=env, check=False,
    )


def test_a_module_raising_any_exception_keeps_the_no_module_exit_code(tmp_path):
    """Verifier note 1 (s194): a RuntimeError from the optional module must not crash the hook."""
    msg = tmp_path / "msg.txt"
    msg.write_bytes(b"feat(tools): a valid subject\n")
    bare = tmp_path / "bare"
    bare.mkdir()
    shutil.copy2(ROOT / "scripts" / "precommit_msg_check.py", bare)
    raising = tmp_path / "raising"
    raising.mkdir()
    shutil.copy2(ROOT / "scripts" / "precommit_msg_check.py", raising)
    (raising / "data_commit_prefix.py").write_bytes(
        b"def warn(subject, cwd=None):\n    raise RuntimeError('boom')\n"
    )
    no_module = _run_hook_copy(bare, msg)
    with_raise = _run_hook_copy(raising, msg)
    assert no_module.returncode == 0, no_module.stderr
    assert with_raise.returncode == no_module.returncode, with_raise.stderr
    assert "Traceback" not in with_raise.stderr


# -- repo_insights prints both figures --------------------------------------------

def test_split_added_from_numstat():
    text = "100\t5\tdata/a.json\n7\t1\ttools/a.py\n-\t-\tdata/b.png\n2\t0\tweb/data/i.json\n"
    assert ri.split_added(text) == (109, 9, 6)


def test_lines_line_carries_both_figures():
    line = ri.format_added_lines(722654, 93906, 18070)
    assert line == "lines:  added 722,654 (93,906 excluding data/), deleted 18,070"


@pytest.mark.skipif(shutil.which("git") is None, reason="git not on PATH")
def test_lines_added_split_on_a_synthetic_repo(tmp_path, monkeypatch):
    repo = tmp_path / "r"
    (repo / "data").mkdir(parents=True)
    (repo / "tools").mkdir()
    _git(repo, "init", "-q")
    _git(repo, "config", "user.email", "t@example.invalid")
    _git(repo, "config", "user.name", "t")
    (repo / "data" / "a.json").write_bytes(b"1\n2\n3\n4\n")
    (repo / "tools" / "a.py").write_bytes(b"x = 1\n")
    _git(repo, "add", "-A")
    _git(repo, "-c", "commit.gpgsign=false", "commit", "-q", "--no-verify", "-m", "feat: x")
    monkeypatch.setattr(ri, "ROOT", repo)
    assert ri.lines_added_split("30 days ago") == (5, 1, 0)
