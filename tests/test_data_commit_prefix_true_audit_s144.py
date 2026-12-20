r"""S144-T true-audit (first pass) of scripts/data_commit_prefix.py, the warn-only commit-msg data-prefix rule.

Each test pins one finding (ids S144-T-2837..2840):
- 2837: `git diff --numstat` without -z C-quotes a path holding a tab, a double
  quote, a backslash or a control character even under core.quotepath=false, so
  `"data/x\ty.json"` read as a CODE path (spurious W-CODE on a real data commit,
  a missed W-UNPREFIXED) - measured against real git below.
- 2838: warn() promises "never raise", but with sys.stderr None (a pythonw parent)
  the write raised AttributeError out of it.
- 2839: _git_out() promises '' on any failure, but returned the stdout of a git run
  that exited non-zero.
- 2840: the patch id regex used Unicode \d, so full-width or Arabic-Indic digits
  counted as a patch id and suppressed W-PATCH.
"""
from __future__ import annotations

import importlib.util
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from tests._module_view import bind_subprocess, bind_which

ROOT = Path(__file__).resolve().parent.parent


def _load():
    spec = importlib.util.spec_from_file_location("data_commit_prefix_ta", ROOT / "scripts" / "data_commit_prefix.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


dcp = _load()

QUOTE_PATH = 'data/q"uote.json'
TAB_PATH = "data/t\tab.json"


def _git(cwd: Path, *args: str, stdin: bytes | None = None) -> str:
    res = subprocess.run(["git", *args], cwd=cwd, input=stdin, capture_output=True, check=True)
    return res.stdout.decode("utf-8").strip()


# -- 2837: quoted paths ------------------------------------------------------------

@pytest.mark.skipif(shutil.which("git") is None, reason="git not on PATH")
def test_staged_rows_reads_a_path_git_would_quote_verbatim(tmp_path):
    repo = tmp_path / "r"
    repo.mkdir()
    _git(repo, "init", "-q")
    blob = _git(repo, "hash-object", "-w", "--stdin", stdin=b"1\n2\n")
    for path in (QUOTE_PATH, TAB_PATH):
        # protectNTFS=false for this one command only: Git for Windows refuses these
        # names by default, but an index built elsewhere (the repo is public) holds them.
        _git(repo, "-c", "core.protectNTFS=false", "update-index", "--add", "--cacheinfo", f"100644,{blob},{path}")
    rows = sorted(dcp.staged_rows(repo))
    assert rows == [(QUOTE_PATH, 2), (TAB_PATH, 2)]
    assert dcp.data_prefix_warnings("chore(data): 16.24.1 tables", rows) == []
    assert [w.split(":", 1)[0] for w in dcp.data_prefix_warnings("feat(x): y", rows)] == ["W-UNPREFIXED"]


def test_parse_numstat_reads_nul_terminated_records_with_a_tab_in_the_path():
    text = f"2\t0\t{TAB_PATH}\x00-\t-\tdata/i.png\x003\t1\ttools/a.py\x00"
    assert dcp.parse_numstat(text) == [(TAB_PATH, 2), ("data/i.png", 0), ("tools/a.py", 3)]


def test_parse_numstat_still_reads_the_newline_form():
    assert dcp.parse_numstat("10\t2\tdata/a.json\n\n3\t0\ttools/a.py\n") == [("data/a.json", 10), ("tools/a.py", 3)]


# -- 2838: no stderr ----------------------------------------------------------------

def test_warn_never_raises_when_stderr_is_none(monkeypatch):
    monkeypatch.setattr(dcp, "staged_rows", lambda _cwd: [("data/a.json", 1)])
    monkeypatch.setattr(dcp, "prior_subjects", lambda _cwd: [])
    monkeypatch.setattr(sys, "stderr", None)
    dcp.warn("chore(data): refresh with no patch", Path())


def test_warn_still_writes_its_warning_to_stderr(monkeypatch, capsys):
    monkeypatch.setattr(dcp, "staged_rows", lambda _cwd: [("data/a.json", 1)])
    monkeypatch.setattr(dcp, "prior_subjects", lambda _cwd: [])
    dcp.warn("chore(data): refresh with no patch", Path())
    assert "W-PATCH" in capsys.readouterr().err


# -- 2839: failed git run -----------------------------------------------------------

def test_git_out_is_empty_when_git_exits_non_zero(monkeypatch):
    bind_which(monkeypatch, dcp, lambda _name: "git")

    def fake_run(args, **_kw):
        return subprocess.CompletedProcess(args, 128, stdout="1\t0\tdata/partial.json\n", stderr="fatal: x\n")

    bind_subprocess(monkeypatch, dcp, run=fake_run)
    assert dcp._git_out(Path(), "diff", "--cached", "--numstat") == ""


def test_git_out_returns_stdout_when_git_succeeds(monkeypatch):
    bind_which(monkeypatch, dcp, lambda _name: "git")
    bind_subprocess(monkeypatch, dcp, run=lambda args, **_kw: subprocess.CompletedProcess(args, 0, stdout="ok\n", stderr=""))
    assert dcp._git_out(Path(), "log") == "ok\n"


# -- 2840: ASCII digits only --------------------------------------------------------

@pytest.mark.parametrize("digits", [
    "\uff11\uff16.\uff12\uff14",  # full-width 16.24
    "\u0661\u0666.\u0662\u0664",  # Arabic-Indic 16.24
])
def test_non_ascii_digits_are_not_a_patch_id(digits):
    subject = f"chore(data): {digits} tables"
    assert dcp.data_patch(subject) == ""
    codes = [w.split(":", 1)[0] for w in dcp.data_prefix_warnings(subject, [("data/a.json", 1)])]
    assert codes == ["W-PATCH"]


def test_parse_numstat_counts_a_non_ascii_digit_count_as_zero_not_a_crash():
    assert dcp.parse_numstat("\u00b2\t0\tdata/a.json\n") == [("data/a.json", 0)]
