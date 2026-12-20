"""S144-Q-530: a git call that fails is never read as "nothing is staged".

`_git` returned "" on a timeout or a spawn error and ignored the exit code, so
the gate saw an empty staged diff and passed the commit with no check run. The
git channel now refuses with one line; the Claude channel passes with one
context line, because the git hook still gates the same commit.
"""

import io
import json
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

import precommit_gate as G  # noqa: E402

# G's own `subprocess` name only, never the shared module (RM-801).
from tests._module_view import bind_subprocess  # noqa: E402

SECRET = "synthetic-git-stderr"  # rc-credential-scan: allow-fixture
FAULTS = {
    "timeout": (subprocess.TimeoutExpired("git", 20), "TimeoutExpired"),
    "spawn": (FileNotFoundError(SECRET), "FileNotFoundError"),
    "exit128": (128, "exit code 128"),
}
CALLS = {"staged-diff": "--unified=0", "name-status": "--name-status"}


def _is_call(argv, marker):
    return marker in argv


def _fake_git(monkeypatch, marker, fault):
    """Real argv in, synthetic answers out; only the `marker` call fails."""
    seen = []

    def run(argv, **_kw):
        seen.append(list(argv))
        if _is_call(argv, marker):
            if isinstance(fault, BaseException):
                raise fault
            return subprocess.CompletedProcess(argv, fault, stdout="", stderr=SECRET)
        return subprocess.CompletedProcess(argv, 0, stdout="", stderr="")

    bind_subprocess(monkeypatch, G, run=run)
    return seen


def _run(monkeypatch, capsys, payload):
    monkeypatch.setattr("sys.stdin", io.StringIO(payload))
    rc = G.safe_main(["precommit_gate.py"])
    cap = capsys.readouterr()
    return rc, cap.out, cap.err


def _claude_payload(message="x"):
    return json.dumps({"tool_name": "Bash",
                       "tool_input": {"command": f"git commit -m {message}"}})


@pytest.mark.parametrize("call", sorted(CALLS))
@pytest.mark.parametrize("kind", sorted(FAULTS))
def test_the_git_channel_refuses_with_one_line(call, kind, monkeypatch, capsys):
    fault, named = FAULTS[kind]
    seen = _fake_git(monkeypatch, CALLS[call], fault)
    rc, out, err = _run(monkeypatch, capsys, "git commit")
    assert any(_is_call(argv, CALLS[call]) for argv in seen)
    assert rc == 1, "a failed git call read as an empty commit"
    lines = [ln for ln in err.splitlines() if ln.strip()]
    assert len(lines) == 1, err
    assert "BLOCKED" in lines[0] and "git diff" in lines[0] and named in lines[0]
    assert SECRET not in err and out == ""


@pytest.mark.parametrize("call", sorted(CALLS))
@pytest.mark.parametrize("kind", sorted(FAULTS))
def test_the_claude_channel_passes_with_one_context_line(call, kind, monkeypatch, capsys):
    fault, named = FAULTS[kind]
    _fake_git(monkeypatch, CALLS[call], fault)
    rc, out, err = _run(monkeypatch, capsys, _claude_payload())
    assert rc == 0 and err == ""
    lines = out.splitlines()
    assert len(lines) == 1, out
    context = json.loads(lines[0])["hookSpecificOutput"]["additionalContext"]
    assert "git diff" in context and named in context
    assert SECRET not in out


def test_the_claude_channel_still_blocks_a_bad_message(monkeypatch, capsys):
    """The message is in the command itself, so it needs no git answer."""
    _fake_git(monkeypatch, CALLS["staged-diff"], 128)
    rc, _out, err = _run(monkeypatch, capsys, _claude_payload("a" + chr(0x2014)))
    assert rc == 2 and "commit message  banned glyph" in err


@pytest.mark.parametrize("kind", sorted(FAULTS))
def test_a_failed_root_lookup_still_falls_back_to_the_cwd(kind, monkeypatch, capsys):
    seen = _fake_git(monkeypatch, "rev-parse", FAULTS[kind][0])
    assert _run(monkeypatch, capsys, "git commit") == (0, "", "")
    assert sum("diff" in argv for argv in seen) == 2


def test_an_empty_diff_still_passes(monkeypatch, capsys):
    _fake_git(monkeypatch, "never-sent", 1)
    assert _run(monkeypatch, capsys, "git commit") == (0, "", "")


def test_real_git_outside_a_repository_refuses(monkeypatch, tmp_path, capsys):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path.parent))
    for name in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE"):
        monkeypatch.delenv(name, raising=False)
    rc, out, err = _run(monkeypatch, capsys, "git commit")
    assert rc == 1 and out == ""
    assert "git diff" in err and "exit code" in err


def test_real_git_passes_a_first_commit_with_nothing_wrong(monkeypatch, tmp_path, capsys):
    """No HEAD yet: git still answers the staged diff, so this is no failure."""
    for name in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE"):
        monkeypatch.delenv(name, raising=False)
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True, timeout=60)
    (tmp_path / "note.txt").write_text("plain\n", encoding="utf-8")
    subprocess.run(["git", "add", "note.txt"], cwd=tmp_path, check=True, timeout=60)
    monkeypatch.chdir(tmp_path)
    assert _run(monkeypatch, capsys, "git commit") == (0, "", "")
