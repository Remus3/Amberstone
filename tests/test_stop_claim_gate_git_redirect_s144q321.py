"""S144-Q-321: a bash redirection between `git` and its global options is
removed before git runs, so `git >x -C <rc> commit -n` counts at RC.

The git-word readers (_git_bypass_at, _git_target_at) read a git
statement's global options only while each word starts with `-`, so a
redirection word there (`>x`, `>|x`, `> x`, `2>x`, `&>x`, `<y`) ended the
options and was read as the subcommand: `git >x -C ../rc commit -n` gave
_has_bypass False, and `git >x -C ../rc push --no-verify` was placed at
the caller, not at RC. Measured (Git Bash 5.2, `bash -c '<shape>'` from
<tmp>/caller with ../rc a git repo, the command being `git ... rev-parse
--show-toplevel`): `git >x -C ../rc ...`, `git >|x`, `git > x`, `git 1>x`,
`git &>x`, `git 2>x`, `git <y`, `git -C ../rc >x ...`, `git >x -c a.b=c
-C ../rc ...`, `env git >x`, `nohup git >x`, `a=1 git >x`, `! git >x`,
`(git >x ...)`, `if true; then git >x ...; fi`, `G=git; $G >x ...` and
`F=--show-toplevel; git >x -C ../rc rev-parse $F` all ran git in ../rc.
powershell.exe 5.1 ran `git >x -C ../rc ...` and `git -C ../rc >x ...`
in ../rc too.

Not a redirection (measured the same way: git exits `'>x' is not a git
command`): a quoted `'>x'`, an escaped `\\>x` and a `>x` a variable holds
(`C='>x'; git $C ...`, `C='git >x -C ../rc ...'; $C`). `echo git >x -C
../rc commit -n` writes the git words to x and runs nothing (the row's
acceptance: it stays uncounted).

The reading rides a mode (_GIT_REDIRECT): the statement's own words with
their redirection words removed (_without_redirects) are read as the
command bash runs (behind keyword heads, wrappers and prefix assignments,
as S144-Q-307 / S144-Q-313 read them), and only a git command whose
reading or placement differs from the reading without the removal is
used. The new outermost _bypass_targets layer computes the answer without
it first and appends only the targets it does not name yet, so
_bypass_hits_rc can only gain a count.
"""
from __future__ import annotations

import contextvars
import functools
from pathlib import Path

import pytest

from tools import stop_claim_gate as gate

# Run from <tmp>/caller; ../rc is RC, ../other another repo.
NOW_COUNTED = [
    # The filed shapes (S144-Q-321 body).
    "git >x -C ../rc commit -n",
    "git >|x -C ../rc commit -n",
    # Every operator form bash removes, between git and -C.
    "git > x -C ../rc commit -n",
    "git 1>x -C ../rc commit -n",
    "git 2>x -C ../rc commit -n",
    "git &>x -C ../rc commit -n",
    "git >>x -C ../rc commit -n",
    "git <y -C ../rc commit -n",
    "git 2>&1 -C ../rc commit -n",
    # Between -C and the subcommand, and between two global options.
    "git -C ../rc >x commit -n",
    "git >x -c a.b=c -C ../rc commit -n",
    "git -c a.b=c >x -C ../rc commit -n",
    # A flag the old reading already counted, now placed at RC too.
    "git >x -C ../rc push --no-verify",
    # Behind keyword heads, wrappers and prefix assignments.
    "if true; then git >x -C ../rc commit -n; fi",
    "{ git >x -C ../rc commit -n; }",
    "(git >x -C ../rc commit -n)",
    "! git >x -C ../rc commit -n",
    "a=1 git >x -C ../rc commit -n",
    "nohup git >x -C ../rc commit -n",
    "sudo git >x -C ../rc commit -n",
    "env git >x -C ../rc commit -n",
    "true && git >x -C ../rc commit -n",
    # A launcher script, and a value the walk expands.
    "bash -c 'git >x -C ../rc commit -n'",
    "F=-n; git >x -C ../rc commit $F",
    "D=../rc; git >x -C $D commit -n",
    "G=git; $G >x -C ../rc commit -n",
]
# Placed exactly: the old answer stays a prefix, the reading appends.
EXACT = [
    ("git >x -C ../rc commit -n", ["rc"]),
    ("git >x -C ../rc push --no-verify", ["caller", "rc"]),
    ("git >x -C ../rc commit -n; git -C ../other commit -n",
     ["other", "rc"]),
    ("git -C ../other commit -n; git >x -C ../rc commit -n",
     ["other", "rc"]),
    ("git >x commit -n", ["caller"]),
    ("git >x -C ../other commit -n", ["other"]),
    # A wrapper that moves, or a git location assignment: None (fail
    # closed, as _git_target_at places them without a redirection).
    ("env -C ../other git >x -C ../rc commit -n", [None]),
    ("GIT_DIR=x git >x -C ../rc commit -n", [None]),
    ("cd ../rc; git >x commit -n", ["rc"]),
]
UNCHANGED = [
    # The acceptance: a redirection after the subcommand stays counted,
    # and an echo statement stays uncounted.
    ("git -C ../rc commit -n >x", ["rc"]),
    ("git -C ../rc commit >x -n", ["rc"]),
    ("echo git >x -C ../rc commit -n", []),
    ("printf %s git >x -C ../rc commit -n", []),
    ("echo >x git -C ../rc commit -n", ["rc"]),
    # Not a redirection: a quoted, escaped or held `>x` is a git argument
    # (git exits `'>x' is not a git command`).
    ("git '>x' -C ../rc commit -n", []),
    ('git ">x" -C ../rc commit -n', []),
    ("git \\>x -C ../rc commit -n", []),
    ("C='>x'; git $C -C ../rc commit -n", []),
    ("C='git >x -C ../rc commit -n'; $C", []),
    # No bypass once the redirection is removed.
    ("git >x -C ../rc status", []),
    ("git >x -C ../rc commit -m -n", []),
    ("git >x -C ../rc commit", []),
    # A here-document is not read here (_without_redirects); S144-Q-334
    # reads it in its own layer (test_stop_claim_gate_heredoc_line_s144q334).
    # The redirection is inside an echo substitution: bash writes the
    # words to x and runs nothing (Git Bash, measured); a split
    # `a=$(echo` fragment is no prefix assignment (_assigned_git_head).
    ("a=$(echo git >x -C ../rc commit -n)", []),
    # A keyword head a removed word exposes ends the reading (Git Bash:
    # `>x ! env git ...` and `>x then a=1 git ...` exit 127, `!: command
    # not found` / `then: command not found`).
    (">x ! env git >y -C ../rc commit -n", []),
    (">x then a=1 git >y -C ../rc commit -n", []),
    # Counted before this row, and still placed the same.
    (">x git -C ../rc commit -n", ["rc"]),
    ("git -C ../rc >x push --no-verify", ["rc"]),
    ("git -C ../rc commit -n 2>&1", ["rc"]),
    ("git -C ../other commit -n >x", ["other"]),
]


def _repos(tmp_path):
    for name in ("rc", "other", "caller"):
        (tmp_path / name / ".git").mkdir(parents=True, exist_ok=True)
    caller = (tmp_path / "caller").as_posix()
    return caller, gate._git_common_dir((tmp_path / "rc").as_posix())


def _names(targets):
    return [None if t is None else Path(t).name for t in targets]


def _old(func, *args, **kwargs):
    """FUNC(*ARGS) with the _GIT_REDIRECT reading off: the walk before
    this row (the red run on the base source is recorded in the cycle
    report)."""
    def run():
        gate._GIT_REDIRECT.set(False)
        return func(*args, **kwargs)
    return contextvars.copy_context().run(run)


@pytest.mark.parametrize("shape", NOW_COUNTED)
def test_a_git_statement_behind_a_redirection_word_counts_at_rc(shape,
                                                                 tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is True
    assert "rc" in _names(gate._bypass_targets(shape, caller))
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize("shape", NOW_COUNTED)
def test_the_old_answer_missed_it(shape, tmp_path):
    """The red half: the walk without the reading did not count it at
    RC."""
    caller, rc_common = _repos(tmp_path)
    assert _old(gate._bypass_hits_rc, shape, caller, rc_common) is False


@pytest.mark.parametrize(("shape", "expected"), EXACT + UNCHANGED)
def test_each_statement_is_placed_where_it_runs(shape, expected, tmp_path):
    caller, _rc_common = _repos(tmp_path)
    assert _names(gate._bypass_targets(shape, caller)) == expected


@pytest.mark.parametrize(("shape", "expected"), UNCHANGED)
def test_the_old_answer_already_held_these(shape, expected, tmp_path):
    caller, _rc_common = _repos(tmp_path)
    assert _names(_old(gate._bypass_targets, shape, caller)) == expected
    assert gate._has_bypass(shape) is _old(gate._has_bypass, shape)


@pytest.mark.parametrize(
    "shape", NOW_COUNTED + [shape for shape, _expected in EXACT + UNCHANGED])
def test_the_old_answer_is_a_prefix(shape, tmp_path):
    """_bypass_hits_rc and _has_bypass can only gain a count: the answer
    without the reading is a prefix of the new one."""
    caller, rc_common = _repos(tmp_path)
    old = _old(gate._bypass_targets, shape, caller)
    new = gate._bypass_targets(shape, caller)
    assert new[:len(old)] == old
    if _old(gate._has_bypass, shape):
        assert gate._has_bypass(shape) is True
    if _old(gate._bypass_hits_rc, shape, caller, rc_common):
        assert gate._bypass_hits_rc(shape, caller, rc_common) is True


def _recorded(func, *args):
    """FUNC(*ARGS) with _GIT_REDIRECT recording, and what it recorded."""
    seen = []

    def run():
        gate._GIT_REDIRECT.set(seen)
        return func(*args)
    return contextvars.copy_context().run(run), seen


@pytest.mark.parametrize("shape", [
    "git >x -C ../rc commit -n",
    "git >x -C ../rc push --no-verify",
    "F=-n; git >x -C ../rc commit $F",
])
def test_a_recording_walk_answers_as_before_and_records(shape, tmp_path):
    caller, _rc_common = _repos(tmp_path)
    found, seen = _recorded(gate._has_bypass, shape)
    assert found is _old(gate._has_bypass, shape)
    targets, seen_targets = _recorded(gate._bypass_targets_clobber, shape,
                                      caller)
    assert targets == _old(gate._bypass_targets, shape, caller)
    assert "git_redirect" in seen + seen_targets


@pytest.mark.parametrize("shape", [
    # No redirection, or one the reading without the removal already
    # reads the same: nothing is recorded, so no second walk runs.
    "git -C ../rc commit -n",
    "git -C ../rc commit -n >x",
    "git -C ../rc commit -n 2>&1",
    ">x git -C ../rc commit -n",
    "echo git >x -C ../rc commit -n",
    "git '>x' -C ../rc commit -n",
])
def test_nothing_is_recorded_where_the_reading_changes_nothing(shape,
                                                               tmp_path):
    caller, _rc_common = _repos(tmp_path)
    _found, seen = _recorded(gate._has_bypass, shape)
    _targets, seen_targets = _recorded(gate._bypass_targets_clobber, shape,
                                       caller)
    assert seen == [] and seen_targets == []


@pytest.mark.parametrize("shape", [
    # The same git word reads the bypass with the redirection in place:
    # the reading adds nothing (S144-Q-261 (a)'s later git word under
    # late=False is the case the walk can reach).
    "sudo -u git git -C ../rc commit -n >x",
    "git -C ../rc commit -n >x",
])
def test_the_predicate_reads_only_what_the_removal_changes(shape):
    words = gate._tokens(shape)
    owns = functools.partial(gate._own_words, shape)
    assert gate._redirected_git_reads(words, owns)
    assert gate._redirected_git_bypass(words, owns) is False
    assert gate._redirected_git_targets("/c", words, owns) == []
    _found, seen = _recorded(gate._has_bypass, shape, 0, True, True, False)
    assert seen == []


def test_the_predicate_reads_the_hidden_bypass():
    shape = "git >x -C ../rc commit -n"
    words = gate._tokens(shape)
    owns = functools.partial(gate._own_words, shape)
    assert gate._redirected_git_bypass(words, owns) is True
    assert gate._redirected_git_targets("/c", words, owns) == ["/c/../rc"]


def test_a_recording_entry_is_not_reused_by_a_reading_walk():
    """The memo key holds the mode: a recording walk's False must not
    answer the reading walk after it in the same scope."""
    shape = "git >x -C ../rc commit -n"

    def run():
        gate._GIT_REDIRECT.set([])
        first = gate._has_bypass(shape)
        gate._GIT_REDIRECT.set(True)
        return first, gate._has_bypass(shape)
    found = contextvars.copy_context().run(gate._memo_scope, run)
    assert found == (False, True)


def test_the_new_layer_is_the_outermost():
    """_bypass_targets enters the S144-Q-321 layer first, so every older
    layer's answer is the prefix it keeps."""
    seen = []
    real = gate._bypass_targets_git_redirect

    def spy(command, cwd):
        seen.append(gate._BYPASS_MEMO.get() is not None)
        return real(command, cwd)
    gate_dict = vars(gate)
    gate_dict["_bypass_targets_git_redirect"] = spy
    try:
        gate._bypass_targets("git >x -C ../rc commit -n", None)
    finally:
        gate_dict["_bypass_targets_git_redirect"] = real
    assert seen == [True]
