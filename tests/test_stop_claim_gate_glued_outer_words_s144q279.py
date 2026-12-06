"""S144-Q-279: the outer words glued onto an uncut assignment body.

_statement_bodies reads, for `r=$(git -C <rc> commit -m x) -n`, the UNCUT
body `git -C <rc> commit -m x) -n` (S144-Q-135; kept by S144-Q-278 because
two fail-closed [None] answers depend on it). Read as one command, the
outer `-n` is glued onto the body's last command, so the commit was
counted as a hook bypass at RC.

Shell semantics, measured live (pinned below): bash runs the body WITHOUT
the outer words (`r=$(f commit -m x) -n` calls f with `commit -m x`, then
runs a command named `-n`); Windows PowerShell 5.1 and PowerShell 7 never
run the body of the bash shape (CommandNotFoundException on `r=...`) and
refuse the PowerShell shape `$r = $(...) -n` at parse time. So no shell
gives the outer `-n` to the commit.

The fix (ruling B, s144 q396: an over-count fix may remove a count only
where the shell provably does not run it; ambiguous shapes stay counted):
a plain glued body (_glue_split) is read with its close written as a
statement break, so its last command ends there and the outer words are
read as the command bash runs them as. Plain = one opener and one close
(or two backticks), no quote, escape, comment, heredoc, brace or control
byte, no `$` in the outer words (a variable's value is not known from the
text: S144-Q-299), and an outer word that starts with `-` (one that could
glue a flag). _bypass_targets_glue computes the answer without it
first (the answer before S144-Q-279 exactly) and keeps it whenever it
holds None or no plain glued body was seen, so both S144-Q-278
FAIL_CLOSED answers are unchanged.
"""
from __future__ import annotations

import contextvars
import os
import shutil
import subprocess
from pathlib import Path

import pytest

from tools import stop_claim_gate as gate

# Run from <tmp>/caller; ../rc is RC, ../other another repo.
GLUED = [
    "r=$(git -C ../rc commit -m x) -n",
    "r=$(git -C ../rc commit -m x) true -n",
    "r=`git -C ../rc commit -m x` -n",
    "$r = $(git -C ../rc commit -m x) -n",
    "$r = (git -C ../rc commit -m x) -n",
    "r=$(git -C ../rc commit -m x) -n # c",
    "$r = $(git -C ../rc commit -m x) -ne 1",
]
# The same, run from inside RC (the body's git has no -C).
GLUED_IN_RC = [
    "r=$(git commit -m x) -n",
    "r=$(git commit -m x) true -n",
    "r=`git commit -m x` -n",
]
# Still counted at RC: the flag is the body's own, the outer words run a
# real git command, or the text is not plain (the close could be misread,
# so the shape is ambiguous and stays counted, fail closed). A split body
# moves only a multiplicity (_bypass_hits_rc reads any()): `-x` adds the
# body's own `-n` read in the first walk ([rc] -> [rc, rc]), and an outer
# git command is no longer read twice ([rc, rc] -> [rc]).
KEPT = [
    ("r=$(git -C ../rc commit -n) -x", ["rc", "rc"]),
    ("r=$(git -C ../rc commit -n) y", ["rc"]),
    ("r=$(echo) git -C ../rc commit -n", ["rc"]),
    ("r=$(git -C ../rc commit -m x) git -C ../rc commit -n", ["rc"]),
    ("git -C ../other commit -n; r=$(git -C ../rc commit -m x) git -C"
     " ../rc commit -n", ["other", "rc"]),
    ('r=$(git -C ../rc commit -m ")") -n', ["rc"]),
    ("r=$(git -C ../rc commit -m x $(echo y)) -n", ["rc"]),
    ("F=-n; r=$(git -C ../rc commit -m x) ${F}", ["rc"]),
    ("r=$(git -C ../rc commit -m x) <f -n", ["rc"]),
    ("r=$(git -C ../rc commit -m 'x') -n", ["rc"]),
    ("r=$(git -C ../rc commit -m x\\ y) -n", ["rc"]),
    # An outer variable is not split: its value is not known from the text
    # (exported, a prefix assignment, a conditional one). Filed S144-Q-299.
    ("F=-n; r=$(git -C ../rc commit -m x) $F", ["rc"]),
    ("$F = '-n'; $r = $(git -C ../rc commit -m x) $F", ["rc"]),
    ("G=git; r=$(git -C ../rc commit -m x) $G -C ../rc commit -n",
     ["rc", "rc"]),
]
# The S144-Q-278 FAIL_CLOSED shapes (their outer words are not flags).
FAIL_CLOSED = [
    "r=$(git -C ../other commit -n) x; r=$(echo a ; sudo -u git git -C"
    " ../rc commit -n) y; sudo -u git git -C ../other commit -n",
    "$r = (git -C ../other commit -n) + 1; $r = (echo a; sudo -u git git"
    " -C ../rc commit -n) + 1; sudo -u git git -C ../other commit -n",
]
# A plain glued body in a command whose answer before S144-Q-279 is the
# fail-closed [None] (only the later-git-word reading counts it): kept
# whole. With the split the body's own `-n` would place the first
# statement at <other> and drop the None (_bypass_hits_rc True -> False).
FAIL_CLOSED_GLUED = [
    "r=$(git -C ../other commit -n) -x; sudo -u git git -C ../other"
    " commit -n",
    "$r = (git -C ../other commit -n) -1; $r = (echo a; sudo -u git git"
    " -C ../rc commit -n) + 1; sudo -u git git -C ../other commit -n",
]
SPLITS = [
    ("r=$(git -C ../rc commit -m x) -n", "git -C ../rc commit -m x) -n",
     "git -C ../rc commit -m x ;  -n"),
    ("r=`git -C ../rc commit -m x` -n", "git -C ../rc commit -m x` -n",
     "git -C ../rc commit -m x ;  -n"),
    # The outer words stay a command of their own (bash runs them).
    ("r=$(echo) git -C ../rc commit -n", "echo) git -C ../rc commit -n",
     "echo ;  git -C ../rc commit -n"),
    # Not plain, an outer `$`, or no flag-shaped outer word: no split.
    ("r=$(git -C ../rc commit -m x) y", "git -C ../rc commit -m x) y",
     None),
    ('r=$(git -C ../rc commit -m ")") -n',
     'git -C ../rc commit -m ")") -n', None),
    ("r=$(git -C ../rc commit -m x) $F", "git -C ../rc commit -m x) $F",
     None),
    ("r=$(git -C ../rc commit -m x) -n $1",
     "git -C ../rc commit -m x) -n $1", None),
    ("r=$(git -C ../rc commit -n)", "git -C ../rc commit -n", None),
    # A body that is not the statement's uncut body is not split.
    ("r=$(git -C ../rc commit -m x) -n", "git -C ../rc commit -m x", None),
]


def _repos(tmp_path):
    for name in ("rc", "other", "caller"):
        (tmp_path / name / ".git").mkdir(parents=True, exist_ok=True)
    caller = (tmp_path / "caller").as_posix()
    return caller, gate._git_common_dir((tmp_path / "rc").as_posix())


def _names(targets):
    return [None if t is None else Path(t).name for t in targets]


def _fresh(func, *args):
    return contextvars.copy_context().run(func, *args)


@pytest.mark.parametrize("shape", GLUED)
def test_outer_words_are_not_glued_onto_the_body(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert _names(_fresh(gate._bypass_targets, shape, caller)) == []
    assert _fresh(gate._bypass_hits_rc, shape, caller, rc_common) is False


@pytest.mark.parametrize("shape", GLUED_IN_RC)
def test_outer_words_are_not_glued_run_from_inside_rc(shape, tmp_path):
    _caller, rc_common = _repos(tmp_path)
    rc = (tmp_path / "rc").as_posix()
    assert _fresh(gate._bypass_targets, shape, rc) == []
    assert _fresh(gate._bypass_hits_rc, shape, rc, rc_common) is False
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(gate, "_bypass_targets_glue",
                      gate._bypass_targets_escapes)
        assert _fresh(gate._bypass_hits_rc, shape, rc, rc_common) is True


@pytest.mark.parametrize("shape", GLUED)
def test_the_answer_before_s144q279_counted_them(shape, tmp_path,
                                                monkeypatch):
    """The removal is this row's alone: with the glue layer off (the walk
    before S144-Q-279) every glued shape still counts at RC."""
    caller, rc_common = _repos(tmp_path)
    monkeypatch.setattr(gate, "_bypass_targets_glue",
                        gate._bypass_targets_escapes)
    assert _fresh(gate._bypass_hits_rc, shape, caller, rc_common) is True


@pytest.mark.parametrize(("shape", "expected"), KEPT)
def test_real_and_ambiguous_shapes_stay_counted(shape, expected, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert _names(_fresh(gate._bypass_targets, shape, caller)) == expected
    assert _fresh(gate._bypass_hits_rc, shape, caller, rc_common) is True


@pytest.mark.parametrize("shape", FAIL_CLOSED)
def test_the_fail_closed_answers_are_unchanged(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert _names(_fresh(gate._bypass_targets, shape, caller)) == [None]
    assert _fresh(gate._bypass_hits_rc, shape, caller, rc_common) is True


@pytest.mark.parametrize("shape", FAIL_CLOSED_GLUED)
def test_a_fail_closed_answer_with_a_glued_body_is_kept(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert _names(_fresh(gate._bypass_targets, shape, caller)) == [None]
    assert _fresh(gate._bypass_hits_rc, shape, caller, rc_common) is True


def test_a_none_before_the_split_is_kept(tmp_path, monkeypatch):
    """When the answer without the split holds None it is returned as is,
    even for a command with a plain glued body (fail closed first)."""
    caller, _rc = _repos(tmp_path)
    shape = GLUED[0]
    monkeypatch.setattr(gate, "_bypass_targets_escapes",
                        lambda command, cwd: [None])
    assert _fresh(gate._bypass_targets, shape, caller) == [None]


@pytest.mark.parametrize(("statement", "body", "expected"), SPLITS)
def test_glue_split_reads_plain_glued_bodies_only(statement, body,
                                                  expected):
    assert _fresh(gate._glue_split, statement, body) == expected


def test_has_bypass_alone_is_unchanged():
    """Only the placed answer changes: _has_bypass (the main-thread
    hook_bypass predicate, any repo) still counts the glued shape, as it
    did before (filed separately)."""
    assert _fresh(gate._has_bypass, GLUED[0]) is True


def _no_window():
    if os.name == "nt":
        return {"creationflags": subprocess.CREATE_NO_WINDOW}
    return {}


def _git_bash():
    """Git Bash, the bash Claude Code runs hook and Bash-tool commands in -
    never System32's bash.exe, the WSL LAUNCHER, which does not hand its -c
    argument through verbatim (measured s181: `bash.exe -c 'echo
    $BASH_VERSION; uname -r'` answered a syntax error on an already
    expanded `5.3.9(1)-release`, and the line below answered
    `f: command not found` with 2 `-n` runs, not 3). A PATH with System32
    ahead of Git (a PowerShell-launched suite) made shutil.which("bash")
    pick the launcher. Same resolution as
    tests/test_fleet_kit_v26.py's _git_bash."""
    if os.name != "nt":
        return shutil.which("bash")
    override = os.environ.get("CLAUDE_CODE_GIT_BASH_PATH", "").strip()
    if override and Path(override).is_file():
        return override
    git = shutil.which("git")
    if not git:
        return None
    for parent in list(Path(git).resolve().parents)[:3]:
        for rel in ("bin/bash.exe", "usr/bin/bash.exe"):
            if (parent / rel).is_file():
                return str(parent / rel)
    return None


def test_git_bash_is_never_the_wsl_launcher():
    bash = _git_bash()
    assert bash is None or "system32" not in bash.lower(), bash


def test_bash_runs_the_body_without_the_outer_words():
    bash = _git_bash()
    if bash is None:
        pytest.skip("no bash on this box")
    # f prints its arguments; the outer `-n` runs as its own command (the
    # assignment is only that command's prefix, so r is not set after it).
    line = ('f(){ printf "<%s>" "$@"; }; r=$(f commit -m x) -n;'
            ' F=-n; r=$(f commit -m x) $F; r=`f commit -m x` -n; r=$(f'
            ' commit -m x) true -n; printf "[%s]" "$r"')
    done = subprocess.run([bash, "-c", line], capture_output=True,
                          text=True, timeout=120, check=False,
                          **_no_window())
    # $(...) output is not printed, so nothing reaches stdout but the
    # closing line, and stderr shows `-n` run three times as a command.
    assert done.stdout == "[]", done
    assert done.stderr.count("-n: command not found") == 3, done
    probe = ('f(){ printf "<%s>" "$@" >&2; }; r=$(f commit -m x) -n;'
             ' r=$(f commit -m x) true -n')
    done = subprocess.run([bash, "-c", probe], capture_output=True,
                          text=True, timeout=120, check=False,
                          **_no_window())
    assert done.stderr.count("<commit><-m><x>") == 2, done
    assert "<-n>" not in done.stderr, done


@pytest.mark.parametrize("exe", ["powershell.exe", "pwsh"])
def test_powershell_never_gives_the_outer_flag_to_the_body(exe):
    found = shutil.which(exe)
    if found is None:
        pytest.skip(exe + " not on this box")
    script = (
        "function f { [Console]::Out.Write('<' + ($args -join '><') + '>') }"
        "; foreach ($l in @('r=$(f commit -m x) -n',"
        " '$r = $(f commit -m x) -n', '$r = (f commit -m x) -n')) {"
        " try { Invoke-Expression $l } catch {"
        " [Console]::Out.Write('!' + $_.Exception.GetType().Name) } }")
    done = subprocess.run([found, "-NoProfile", "-Command", script],
                          capture_output=True, text=True, timeout=120,
                          check=False, **_no_window())
    assert done.stdout.strip() == ("!CommandNotFoundException"
                                   "!ParseException!ParseException"), done
