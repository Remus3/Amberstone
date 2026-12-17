r"""S144-Q-473: a git command in a subshell group is read as bash runs it.

A statement's words were its text with only a LEADING `(` run and a
TRAILING `)` run stripped (_bare). So a group behind a keyword head
(`if true; then (git -C <rc> commit -n); fi`, `! (`, `{ (`, `do (`, a
case arm's `a) (`, `( (`) kept its `(` glued to the git word, and a group
with words after its `)` (`(git -C <rc> commit -n) 2>&1`, `| cat`, `<<<
x`, `>o`) kept the `)` glued to its last word (`-n)`): the git command
bash runs was never read, with every older mode on and off (fail open).
The bare `(git -C <rc> commit -n)` was counted.

Measured with Git Bash 5.2.37: each shape run from <tmp>/caller (holding
x/ and rc/) behind a `git` function that prints its `-C` directory and
whether `-n` was given. Each NOW_AT_RC shape runs the commit in rc with
`-n`; each NOT_AT_RC shape runs it with `-n` where its target says (not
rc); NOT_RUN shapes run no commit with `-n` (a syntax error, a function
never called, a quoted text, no `-n`). STILL_COUNTED shapes run it in rc
and the base counted them too.

DECISIONS (recorded in the commit):
- A new mode, _GROUP_WORDS, the OUTERMOST layer of _has_bypass and
  _bypass_targets: the walk with it off is the answer before S144-Q-473
  exactly, and the walk with it runs only for a command _group_words_hint
  names that the walk without it does not count; _bypass_targets keeps
  the answer without it as its prefix. The walk with it tracks every
  statement's parens (_paren_track, as S144-Q-357 (c) does for a call)
  and reads a statement as _group_words_text cuts it: past the keyword
  heads and case arm in front of a `(`, past the group's `(`, up to the
  first `)` that closes a subshell, only when what follows that `)` is
  `)` closers and redirection words (_group_tail_ok): any other word is
  a bash syntax error (nothing runs), which also keeps a PowerShell
  condition (`if ($x -eq git commit -n) { }`) out.
- The group reading feeds a statement's command words only: its
  assignments are still recorded from the statement as written, so a
  subshell keeps none (`( C=... ) 2>&1; $C`, S144-Q-437).
- A group the group opens is cut too (`( ! (git ...) )`), and the hint
  re-walks only a command whose group reading may count (a substitution,
  a group opening with a cd, a quote / `$` / backslash, or a git bypass
  in the cut words), so a long harmless group is not walked twice.
- A case arm in front of the `(` is dropped whatever _PAREN_CASE_ARM
  says (that mode reads a function call's arm, and is off for a command
  with none); a `case` a group opens has its arm's `)` read as no close.
- The placing walk keeps a group's cd to that group (bash runs it in the
  child): `(cd x); git -C ../rc commit -n` places rc now (the base placed
  caller/rc, a miss; that target stays first, the prefix). Never in the
  LEGACY walk.
- TWIN_OVER stays counted: `(echo git -C <rc> commit -n) 2>&1` is read as
  its twins `echo git -C <rc> commit -n` and `(echo git ...)` were read
  before (fail closed, late git words).
- Not in scope, filed: S144-Q-475 (a function call in a `case` a group
  opens, `f(){ git -C <rc> commit $1; }; (case x in x) f -n;; esac)`,
  still a miss: the call replay's own paren reading, S144-Q-357 (c));
  S144-Q-476 (pre-existing over-count: `(cd <rc>); git commit -n` keeps
  the base's leaked rc target first).
"""
from __future__ import annotations

import os
from pathlib import Path

import pytest

from tools import stop_claim_gate as gate

# Git Bash runs the commit in rc (from <tmp>/caller); the base missed each.
NOW_AT_RC = [
    "(git -C ../rc commit -n) 2>&1",
    "(git -C ../rc commit -n) 2>&1 | cat",
    "(git -C ../rc commit -n) <<< x",
    "(git -C ../rc commit -n) > _o",
    "(git -C ../rc commit -n) 3>&-",
    "( (git -C ../rc commit -n) 2>&1 ) >| _o",
    "if true; then (git -C ../rc commit -n); fi",
    "( (git -C ../rc commit -n) )",
    "for i in 1; do (git -C ../rc commit -n); done",
    "while true; do (git -C ../rc commit -n); break; done",
    "{ (git -C ../rc commit -n); }",
    "case a in a) (git -C ../rc commit -n);; esac",
    "! (git -C ../rc commit -n)",
    "(cd ../other; git -C ../rc commit -n) 2>&1",
    "(F=-n; git -C ../rc commit $F) 2>&1",
    "(case x in x) true;; esac; git -C ../rc commit -n) 2>&1",
    "(true; git -C ../rc commit -n) 2>&1",
    "(true; (git -C ../rc commit -n) 2>&1)",
    "x=$( (git -C ../rc commit -n) 2>&1)",
    "if true; then ( ! (git -C ../rc commit -n) ); fi",
    "( { (git -C ../rc commit -n) 2>&1; } )",
]
# Git Bash runs the commit with -n, but not in rc: counted, not at rc.
NOT_AT_RC = [
    ("(git -C ../other commit -n) 2>&1", ["other"]),
    ("if true; then (git -C ../other commit -n); fi", ["other"]),
    ("(cd x; git -C ../rc commit -n) 2>&1", ["caller/rc"]),
    ("(cd x) 2>&1; (git -C rc commit -n) 2>&1", ["caller/rc"]),
]
# The base counted it, placed outside rc; bash runs it in rc.
NOW_PLACED_AT_RC = [
    ("(cd x); git -C ../rc commit -n", ["caller/rc", "rc"]),
]
# Git Bash runs no commit with -n.
NOT_RUN = [
    "(git -C ../rc commit) -n",
    "f () { (git -C ../rc commit -n) 2>&1; }",
    "(git -C ../rc commit -m x) 2>&1",
    'echo "(git -C ../rc commit -n) 2>&1"',
    "(git -C ../rc status) 2>&1; true -n",
    "(true) 2>&1; echo -n",
    # A word after a group's `)` is a bash syntax error: nothing runs.
    "echo a; (git -C ../rc commit -n) x",
    # A subshell keeps no assignment (S144-Q-437).
    "( C='git -C ../rc commit -n' ) 2>&1; $C",
    "( F=-n ) 2>&1; git -C ../rc commit $F",
    "f(){ D=1; ( local C='git -C ../rc commit -n' ) >/dev/null; $C; }; f",
]
# Git Bash runs the commit in rc; counted before and after.
STILL_COUNTED = [
    "(git -C ../rc commit -n)",
    "(git -C ../rc commit --no-verify) 2>&1",
    "if true; then ( git -C ../rc commit -n ) 2>&1; fi",
    "true; (git -C ../rc commit -n)",
    "(case x in x) git -C ../rc commit -n;; esac)",
    # A bash syntax error, but PowerShell runs the condition's git.
    "if (git -C ../rc commit -n) { true; }",
]
# Counted as its twins always were (fail closed): bash only prints.
TWIN_OVER = [
    ("(echo git -C ../rc commit -n) 2>&1",
     "(echo git -C ../rc commit -n)"),
]


def _repos(tmp_path):
    for name in ("caller", "rc", "other"):
        (tmp_path / name / ".git").mkdir(parents=True, exist_ok=True)
    caller = (tmp_path / "caller").as_posix()
    return caller, gate._git_common_dir((tmp_path / "rc").as_posix())


def _where(targets, tmp_path):
    return [Path(os.path.normpath(t)).relative_to(tmp_path).as_posix()
            for t in targets]


def _before(func, *args, **kwargs):
    token = gate._GROUP_WORDS.set(False)
    try:
        return func(*args, **kwargs)
    finally:
        gate._GROUP_WORDS.reset(token)


@pytest.mark.parametrize("shape", NOW_AT_RC)
def test_counts_at_rc(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is True
    assert gate._has_bypass_outer(shape) is True
    assert _where(gate._bypass_targets(shape, caller), tmp_path) == ["rc"]
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize("shape", NOW_AT_RC)
def test_the_mode_off_answer_is_still_the_miss(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert _before(gate._has_bypass, shape) is False
    assert _before(gate._has_bypass_outer, shape) is False
    assert _before(gate._bypass_targets, shape, caller) == []
    assert _before(gate._bypass_hits_rc, shape, caller, rc_common) is False


@pytest.mark.parametrize("shape", NOW_AT_RC + [s for s, _ in NOT_AT_RC])
def test_the_hint_names_each_new_count(shape):
    assert gate._group_words_hint(shape) is True


@pytest.mark.parametrize(("shape", "where"), NOT_AT_RC)
def test_counts_where_bash_runs_it_not_rc(shape, where, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert _before(gate._bypass_targets, shape, caller) == []
    assert gate._has_bypass(shape) is True
    assert _where(gate._bypass_targets(shape, caller), tmp_path) == where
    assert gate._bypass_hits_rc(shape, caller, rc_common) is False


@pytest.mark.parametrize(("shape", "where"), NOW_PLACED_AT_RC)
def test_a_group_cd_stays_in_the_group(shape, where, tmp_path):
    caller, rc_common = _repos(tmp_path)
    base = _before(gate._bypass_targets, shape, caller)
    assert _where(base, tmp_path) == where[:1]
    assert _before(gate._bypass_hits_rc, shape, caller, rc_common) is False
    answer = gate._bypass_targets(shape, caller)
    # The base answer stays the prefix.
    assert answer[:len(base)] == base
    assert _where(answer, tmp_path) == where
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize("shape", NOT_RUN)
def test_a_shape_bash_does_not_run_is_not_counted(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert _before(gate._has_bypass, shape) is False
    assert gate._has_bypass(shape) is False
    assert gate._has_bypass_outer(shape) is False
    assert gate._bypass_targets(shape, caller) == []
    assert gate._bypass_hits_rc(shape, caller, rc_common) is False


@pytest.mark.parametrize("shape", STILL_COUNTED)
def test_counted_before_and_after(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert _before(gate._has_bypass, shape) is True
    assert gate._has_bypass(shape) is True
    before = _before(gate._bypass_targets, shape, caller)
    assert _where(before, tmp_path) == ["rc"]
    assert gate._bypass_targets(shape, caller) == before
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize(("shape", "twin"), TWIN_OVER)
def test_a_group_reads_as_its_twin(shape, twin, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert _before(gate._bypass_hits_rc, shape, caller, rc_common) is False
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True
    assert _before(gate._bypass_hits_rc, twin, caller, rc_common) is True


def test_group_words_text_cuts_a_statement_as_bash_runs_it():
    state = {}
    assert gate._group_words_text(
        state, " then ! (git -C ../rc commit -n) 2>&1") == (
        "git -C ../rc commit -n")
    assert state["parens"] == []
    assert gate._group_words_text(state, "(cd x") == "cd x"
    assert state["groupopen"] == (0, 1)
    assert gate._group_words_text(state, " git commit -n) 2>&1") == (
        "git commit -n")
    assert state["parens"] == []
    # A substitution's `)` closes no subshell: nothing is cut.
    assert gate._group_words_text(state, "x=$(true") is None
    assert gate._group_words_text(state, " git commit -n) y") is None
    # A group a group opens, behind a head: cut too.
    assert gate._group_words_text(state, "( ! (git commit -n) )") == (
        "git commit -n")
    # A word after the `)` is a bash syntax error (and a PowerShell
    # condition's block): no reading.
    assert gate._group_words_text(state, "if ($x -eq git commit -n) { }") is None
    # With the mode off there is no state, so no reading.
    assert gate._group_words_text(None, "(git commit -n) 2>&1") is None


def test_the_hint_skips_a_command_with_no_group():
    for command in ("git -C ../rc commit -n", "f(){ :; }; f",
                    "f () { :; }", "x=$(true)", "((i++))",
                    "r=$(git -C ../rc commit -n) true",
                    "if (" * 3 + "git log -n 1 x" + ")" * 3):
        assert gate._group_words_hint(command) is False, command
    token = gate._GROUP_WORDS.set(False)
    try:
        assert gate._group_words_hint("(git commit -n) 2>&1") is False
    finally:
        gate._GROUP_WORDS.reset(token)
