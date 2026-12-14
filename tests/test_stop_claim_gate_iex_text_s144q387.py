r"""S144-Q-387: a PowerShell `iex` / `Invoke-Expression` of a literal string
is read as the text it runs, so `iex '$F = "-n"'; git -C <rc> commit $F`
counts at RC.

PowerShell runs the string an iex is given in the CALLER's scope: an
assignment or a Set-Location in it holds for the statements after it
(the PowerShell sibling of S144-Q-362's bash eval). The walk read the
string only as a launcher script with no variables (S144-Q-127 part 2),
so an assignment there reached nothing after it: a MISS (fail open), and
a commit behind `iex 'cd <rc>'` was placed in the caller only.

Measured with Windows PowerShell 5.1 (each shape run from <tmp>/caller
behind a `git` function that touches RAN in its `-C` directory, or the
current location, when it is given `-n`): PowerShell runs the commit in
rc for every NOW_AT_RC and ADDED_RC shape (in other for ADDED_OTHER and
OTHER_ONLY) and
runs nothing for any NO_BYPASS shape; STILL_MISSES and
STILL_MISSED_AS_TWIN run in rc and are left (see their comments); each
OVER_COUNTS shape runs nothing.

DECISIONS (recorded in the commit):
- The reading is folded into S144-Q-362's eval-text reading (_EVAL_TEXT,
  _eval_text_hint, _eval_reading): an iex is PowerShell's eval, so the
  same mode, layer and memo key carry it, and _EVAL_TEXT False is the
  walk before both rows.
- An iex is read only at a statement's head (the text's start, `;`, a
  newline, `{` or `(`), with an optional `-Command` word (any prefix of
  it, any case) and ONE literal string: single-quoted (`''` is a quote)
  or double-quoted with backtick escapes (`` `n `` / `` `t `` / `` `r ``
  as their characters, `` `0 `` / `` `a `` / `` `b `` / `` `f `` /
  `` `v `` not read, any other `` `X `` as X; `""` is a quote) and no
  unescaped `$` (an expansion the reading cannot follow). The statement
  must end right after it: `;`, a newline, `}`, `)`, a pipe (PowerShell
  runs a pipeline's first command in the caller's scope: measured) or
  the text's end.
- The iex and its string are replaced by a blank, the string's text
  with its comments removed (_comment_free, as the walk removed the
  command's own) and a newline, in the EXTRA eval reading beside the
  others; an iex in the text is read on the next pass.
- A backtick escape can form the git word or the flag only in the
  reading (`iex "cd <rc>`ngit commit -n"`), so _has_bypass_walk's entry
  prechecks read the command's eval reading beside it when it names an
  iex (EXTRA under _EVAL_TEXT); this only lets more commands be walked.
- OVER_COUNTS: the reading inherits the walk's own reading of the same
  text without iex (each twin is counted by the walk before this row):
  an iex in a bare script block literal or in a `& { }` child scope.
  Fail closed. Reverses if: the walk drops those counts for the twin.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from tools import stop_claim_gate as gate

_GIT = "git -C ../rc commit $F"

# Run from <tmp>/caller; ../rc is RC, ../other another repo.
NOW_AT_RC = [
    # The two filed shapes.
    "iex '$F = \"-n\"'; " + _GIT,
    "Invoke-Expression '$C = \"git\"'; & $C -C ../rc commit -n",
    # Case, `-Command` and its prefixes, spacing.
    "IEX '$F = \"-n\"'; " + _GIT,
    "INVOKE-EXPRESSION '$F = \"-n\"'; " + _GIT,
    "iex -Command '$F = \"-n\"'; " + _GIT,
    "iex -c '$F = \"-n\"'; " + _GIT,
    "iex   '$F = \"-n\"' ; " + _GIT,
    # Quote rules: a doubled single quote, backtick escapes, `""`.
    "iex '$F = ''-n'''; " + _GIT,
    "iex \"`$F = '-n'\"; " + _GIT,
    "iex \"`$F = `\"-n`\"\"; " + _GIT,
    "iex \"`$F = \"\"-n\"\"\"; " + _GIT,
    # More than one statement, a comment, a defined function.
    "iex '$F = \"-n\"; $G = \"x\"'; " + _GIT,
    "iex '$F = \"-n\" # c'; " + _GIT,
    "iex 'function g { $global:F = \"-n\" }'; g; " + _GIT,
    # Heads and ends: a newline, a block, a dot-sourced block, a paren,
    # a pipeline.
    "iex '$F = \"-n\"'\n" + _GIT,
    "if ($true) { iex '$F = \"-n\"' }; " + _GIT,
    "(iex '$F = \"-n\"'); " + _GIT,
    "iex '$F = \"-n\"' | Out-Null; " + _GIT,
    "iex '$F = \"-n\"'|Out-Null; " + _GIT,
    # Nested: the text's own iex is read on the next pass.
    "iex \"iex '`$F = ''-n'''\"; " + _GIT,
    # A backtick escape forms the git word or the flag only in the
    # reading (verifier round 1): the walk's prechecks read it too.
    "iex \"Set-Location ../rc`ngit commit -n\"",
    "iex \"cd ../rc`ngit commit -n\"",
    "iex \"git -C ../rc commit `-n\"",
    "iex \"`git -C ../rc commit -n\"",
    "iex \"`$F = '-n'`ngit -C ../rc commit `$F\"",
]
# Missed before; PowerShell runs the commit in the other repo only.
OTHER_ONLY = [
    "iex \"cd ../other`ngit commit -n\"",
]
# Counted before but placed only in the caller: now placed where the
# iex's Set-Location moves the walk too.
ADDED_RC = [
    ("iex \"cd ../rc\"; git commit -n", ["caller"], ["caller", "rc"]),
]
ADDED_OTHER = [
    ("iex 'cd ../other'; git commit -n", ["caller"], ["caller", "other"]),
]
NO_BYPASS = [
    # An expanded `$` (the text is ` = '-n'`), reassigned after, not a
    # head, a second argument (an error: the iex never runs), a value
    # that is no bypass, a function scope.
    "iex \"$F = '-n'\"; " + _GIT,
    "iex '$F = \"-n\"'; $F = 'x'; " + _GIT,
    "echo iex '$F = \"-n\"'; " + _GIT,
    "Write-Output iex '$F = \"-n\"'; " + _GIT,
    "iex '$F = \"-n\"' 'x'; " + _GIT,
    "iex '$F = \"x\"'; " + _GIT,
    "iex \"`$F = '-n'`n`$F = 'x'\"; " + _GIT,
    "function f { iex '$F = \"-n\"' }; f; " + _GIT,
    "iex \"x`ngit -C ../rc commit\"",
]
# Answers that must not move: the walk already read these.
UNCHANGED = [
    ("iex 'git -C ../rc commit -n'", ["rc"]),
    ("iex 'cd ../rc; git commit -n'", ["rc"]),
]
# PowerShell runs each in rc; the reading leaves each: a colon-bound
# `-Command:`, a redirection or an assignment around the iex, a string
# built by an expression.
STILL_MISSES = [
    "iex -Command:'$F = \"-n\"'; " + _GIT,
    "iex '$F = \"-n\"' > $null; " + _GIT,
    "$x = iex '$F = \"-n\"'; " + _GIT,
    "iex ('$F' + ' = \"-n\"'); " + _GIT,
]
# PowerShell runs each in rc; the reading reads the iex, but the walk
# misses the twin without iex too (a dot-sourced block runs in the
# caller's scope), so the miss is the walk's, not this reading's.
STILL_MISSED_AS_TWIN = [
    (". { iex '$F = \"-n\"' }; " + _GIT, ". { $F = \"-n\" }; " + _GIT),
]
# Over-counts recorded as decisions (fail closed; see the docstring),
# each with its twin without iex, which the walk before this row already
# counted. PowerShell runs neither commit with `-n`.
OVER_COUNTS = [
    ("{iex '$F = \"-n\"'}; " + _GIT, "{ $F = \"-n\" }; " + _GIT),
    ("& { iex '$F = \"-n\"' }; " + _GIT, "& { $F = \"-n\" }; " + _GIT),
]


def _repos(tmp_path):
    for name in ("rc", "other", "caller"):
        (tmp_path / name / ".git").mkdir(parents=True, exist_ok=True)
    caller = (tmp_path / "caller").as_posix()
    return caller, gate._git_common_dir((tmp_path / "rc").as_posix())


def _names(targets):
    return [None if t is None else Path(t).name for t in targets]


def _old(func, *args, **kwargs):
    # The walk before S144-Q-362 and this row: no eval or iex text read.
    token = gate._EVAL_TEXT.set(False)
    try:
        return func(*args, **kwargs)
    finally:
        gate._EVAL_TEXT.reset(token)


@pytest.mark.parametrize("shape", NOW_AT_RC)
def test_an_iex_text_counts_at_rc(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is True
    assert _names(gate._bypass_targets(shape, caller)) == ["rc"]
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize("shape", NOW_AT_RC)
def test_each_new_count_was_a_miss_before_this_row(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert _old(gate._has_bypass, shape) is False
    assert _old(gate._bypass_targets, shape, caller) == []
    assert _old(gate._bypass_hits_rc, shape, caller, rc_common) is False


@pytest.mark.parametrize(("shape", "old", "new"), ADDED_RC)
def test_an_iex_cd_places_the_commit_at_rc(shape, old, new, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert _names(_old(gate._bypass_targets, shape, caller)) == old
    assert _old(gate._bypass_hits_rc, shape, caller, rc_common) is False
    assert _names(gate._bypass_targets(shape, caller)) == new
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize(("shape", "old", "new"), ADDED_OTHER)
def test_an_iex_cd_places_the_commit_elsewhere(shape, old, new, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert _names(_old(gate._bypass_targets, shape, caller)) == old
    assert _names(gate._bypass_targets(shape, caller)) == new
    assert gate._bypass_hits_rc(shape, caller, rc_common) is False


@pytest.mark.parametrize("shape", [
    *NOW_AT_RC, *(s for s, _, _ in ADDED_RC), *(s for s, _, _ in ADDED_OTHER),
    *NO_BYPASS, *OTHER_ONLY, *(s for s, _ in UNCHANGED), *STILL_MISSES,
    *(s for s, _ in STILL_MISSED_AS_TWIN), *(s for s, _ in OVER_COUNTS)])
def test_the_old_answer_is_a_prefix(shape, tmp_path):
    caller, _ = _repos(tmp_path)
    old = _old(gate._bypass_targets, shape, caller)
    new = gate._bypass_targets(shape, caller)
    assert new[:len(old)] == old
    assert _old(gate._has_bypass, shape) <= gate._has_bypass(shape)


@pytest.mark.parametrize("shape", NO_BYPASS)
def test_no_bypass(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is False
    assert gate._bypass_targets(shape, caller) == []
    assert gate._bypass_hits_rc(shape, caller, rc_common) is False


@pytest.mark.parametrize("shape", OTHER_ONLY)
def test_placed_only_in_the_other_repo(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert _old(gate._has_bypass, shape) is False
    assert gate._has_bypass(shape) is True
    assert _names(gate._bypass_targets(shape, caller)) == ["other"]
    assert gate._bypass_hits_rc(shape, caller, rc_common) is False


@pytest.mark.parametrize(("shape", "names"), UNCHANGED)
def test_unchanged_answers(shape, names, tmp_path):
    caller, _ = _repos(tmp_path)
    assert gate._has_bypass(shape) is bool(names)
    assert _old(gate._has_bypass, shape) is bool(names)
    assert _names(gate._bypass_targets(shape, caller)) == names
    assert _names(_old(gate._bypass_targets, shape, caller)) == names


@pytest.mark.parametrize("shape", STILL_MISSES)
def test_still_misses(shape, tmp_path):
    caller, _ = _repos(tmp_path)
    assert gate._has_bypass(shape) is False
    assert gate._bypass_targets(shape, caller) == []


@pytest.mark.parametrize(("shape", "twin"), STILL_MISSED_AS_TWIN)
def test_still_missed_as_its_twin(shape, twin, tmp_path):
    caller, _ = _repos(tmp_path)
    for text in (shape, twin):
        assert gate._has_bypass(text) is False
        assert gate._bypass_targets(text, caller) == []


@pytest.mark.parametrize(("shape", "twin"), OVER_COUNTS)
def test_recorded_over_counts(shape, twin, tmp_path):
    """Counted as the walk already counts the same text without iex."""
    caller, rc_common = _repos(tmp_path)
    assert _old(gate._has_bypass, shape) is False
    assert gate._has_bypass(shape) is True
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True
    assert _old(gate._has_bypass, twin) is True
    assert _old(gate._bypass_hits_rc, twin, caller, rc_common) is True


@pytest.mark.parametrize(("text", "read"), [
    ("iex '$F = 1'; x", " $F = 1\n; x"),
    ("Invoke-Expression -Command 'a' | b", " a\n | b"),
    ("if (1) { iex 'a''b' }", "if (1) {  a'b\n }"),
    ("iex \"`$a`tb`\"c\"\"d\"", " $a\tb\"c\"d\n"),
    ("iex \"iex 'a'\"", "  a\n\n"),
    ("(iex 'a')", "( a\n)"),
    ("iex 'a # c'; b", " a \n; b"),
])
def test_iex_reading(text, read):
    assert gate._eval_reading(text) == read


@pytest.mark.parametrize("text", [
    "iex $X", "iex \"$X\"", "iex \"a`0\"", "iex ('a')", "iex 'a' 'b'",
    "iex 'a' > $null", "iex -Command:'a'", "iex -Verbose 'a'",
    "echo iex 'a'", "$x = iex 'a'", "x | iex 'a'", "iex", "iex ''",
    "iex 'open", "iex \"open", "iex @'\na\n'@", "Get-iex 'a'",
    "iex.exe 'a'", "iex 'a' # c", "iex '# c'", "${iex 'a'}",
])
def test_iex_reading_leaves(text):
    assert gate._eval_reading(text) == text


def test_the_readings_with_the_mode_off():
    text = "iex 'a'; $C"
    assert " a\n; $C" in gate._readings(text, extra=True)
    assert " a\n; $C" not in gate._readings(text, extra=False)
    assert " a\n; $C" not in _old(gate._readings, text, extra=True)


def test_eval_text_hint_names_iex():
    assert gate._eval_text_hint("x; iex 'a'") is True
    assert gate._eval_text_hint("x; Invoke-Expression 'a'") is True
    assert gate._eval_text_hint("x; IEX\t'a'") is True
    assert gate._eval_text_hint("Get-iex 'a'") is False
    assert gate._eval_text_hint("$iex 'a'") is False
