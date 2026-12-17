r"""S144-Q-362: an `eval` of literal words is read as the text it runs, so
`f(){ eval "C='git -C <rc> commit -n'"; }; C=x; f; $C` counts at RC.

bash joins eval's words and runs them in the SAME shell: an assignment
or a cd in them holds for the statements after the eval, at the top
level and in a called body alike. The walk read eval's text only as a
launcher script with no variables (S144-Q-150), so an assignment or a
cd there reached nothing after it: a MISS (fail open), and a commit
behind `eval 'cd <rc>'` was placed in the caller only.

Measured with Git Bash 5.2.37 (each shape run from <tmp>/caller behind a
`git` function that touches RAN in its `-C` directory when it is given
`-n`): bash runs the commit in rc for every NOW_AT_RC and ADDED_RC shape
(in other for OTHER_ONLY and ADDED_OTHER) and runs nothing for any
NO_BYPASS or OVER_COUNTS shape; for STILL_MISSES see its comment.

DECISIONS (recorded in the commit):
- An `eval` is read only at a command's head (the text's start, a
  separator, a group opener, a case arm's `)`, a `!` or a keyword; with
  a `builtin` / `command` word before it), and only when every word is
  literal: no `$`, backtick, glob, brace, tilde or `(` outside quotes,
  no `$` or backtick inside double quotes (quotes are removed as bash
  removes them). Its redirection words are dropped (a here-string's
  too); a here-document, a comment, a lone `&` or `|` after it, or a
  `|` before it leaves it unread (a background or pipeline eval runs in
  a child).
- The eval, with its `builtin` / `command` word, is replaced by a blank,
  `{ <its words joined by a blank>` and a newline `}` (a group runs in
  the same shell), in an EXTRA reading beside the others (_readings); an
  eval in eval's text is read on the next pass, up to three.
- OVER_COUNTS: the reading inherits the walk's own reading of the same
  text without eval (each twin is counted by the walk before this row):
  an assignment in `( ... )`, after a `local` in a called body, before
  an `unset`, and a call in a pipeline. Fail closed. Reverses if: the
  walk drops those counts for the twin.

The fix is a mode (_EVAL_TEXT): True reads the eval text, False never
(the walk before this row). It moves _has_bypass, so the memo key reads
it; a top-level _has_bypass of a command _eval_text_hint names is the
walk without it OR the walk with it (_has_bypass_eval_text, the
OUTERMOST layer), and _bypass_targets keeps the answer without it as its
prefix (the OUTERMOST layer, _bypass_targets_eval_text).
"""
from __future__ import annotations

from pathlib import Path

import pytest

from tools import stop_claim_gate as gate

_SET = "\"C='git -C ../rc commit -n'\""

# Run from <tmp>/caller; ../rc is RC, ../other another repo.
NOW_AT_RC = [
    # The filed shape, and the same at the top level.
    "f(){ eval " + _SET + "; }; C=x; f; $C",
    "eval " + _SET + "; $C",
    "C=x; eval " + _SET + "; $C",
    "f(){ eval 'git -C ../rc commit -n'; }; f",
    "f(){ eval C=\"'git -C ../rc commit -n'\"; }; f; $C",
    "f(){ eval \"C='-n'\"; }; f; git -C ../rc commit $C",
    "eval -- " + _SET + "; $C",
    "eval C=git; $C -C ../rc commit -n",
    "eval 'C=git' 'D=-n'; $C -C ../rc commit $D",
    "eval 'C=\"git -C ../rc commit -n\"'; $C",
    'eval "C=\\"git -C ../rc commit -n\\""; $C',
    'eval "C=git\\ -C\\ ../rc\\ commit\\ -n"; $C',
    'eval "F=-n"; git -C ../rc commit $F',
    # Nested: eval's text is read again.
    "eval \"eval 'C=git'\"; $C -C ../rc commit -n",
    "eval \"eval \\\"eval 'C=git'\\\"\"; $C -C ../rc commit -n",
    "eval 'f(){ C=git; }'; f; $C -C ../rc commit -n",
    # Heads: a keyword, a case arm, `!`, a group, `builtin`, `command`,
    # a chain, newlines, the `function` head.
    "if true; then eval " + _SET + "; fi; $C",
    "case x in x) eval " + _SET + ";; esac; $C",
    "! eval " + _SET + "; $C",
    "{ eval " + _SET + "; }; $C",
    "{ eval " + _SET + " ;} ; $C",
    "builtin eval " + _SET + "; $C",
    "command eval " + _SET + "; $C",
    "eval " + _SET + " || true; $C",
    "f(){ eval " + _SET + "; }\nf\n$C",
    "function f { eval " + _SET + "; }; f; $C",
    # Redirection words are dropped.
    "eval " + _SET + " >/dev/null; $C",
    "eval " + _SET + " > out.txt; $C",
    "eval " + _SET + " 2>&1; $C",
    "eval " + _SET + " &> /dev/null; $C",
    "eval " + _SET + " <<< x; $C",
]
# Counted before but placed only in the caller: now placed where eval's
# cd moves the walk too.
ADDED_RC = [
    ("eval 'cd ../rc'; git commit -n", ["caller"], ["caller", "rc"]),
    ("x(){ eval 'cd ../rc'; }; x; git commit -n", ["caller"],
     ["caller", "rc"]),
    ('f(){ eval "cd ../rc"; }; f; git commit -n', ["caller"],
     ["caller", "rc"]),
]
ADDED_OTHER = [
    ("eval 'cd ../other'; git commit -n", ["caller"], ["caller", "other"]),
]
NO_BYPASS = [
    # Not a head, not a commit, reassigned, never called, empty.
    "echo eval " + _SET + "; $C",
    "x eval " + _SET + "; $C",
    "echo \"eval 'git -C ../rc commit -n'\"",
    "eval \"C='git -C ../rc commit'\"; $C",
    "eval " + _SET + "; C=x; $C",
    "eval " + _SET + "\nC=x\n$C",
    "f(){ eval " + _SET + "; }; C=x; $C",
    'eval "  "; git -C ../rc commit',
    'eval "C=x"; git -C ../rc commit $C',
    # A prefix assignment (eval's text is `C=<git> true`), two words
    # read as a prefix assignment and a command, a comment.
    "eval \"C='git -C ../rc commit -n' true\"; $C",
    "eval \"C='git -C ../rc'\" \"'commit -n'\"; $C",
    "eval '#'\"C='git -C ../rc commit -n'\"; $C",
    # A redirection to an empty name fails, so eval never runs.
    "eval " + _SET + " >''; $C",
    "eval " + _SET + " 2> ''; $C",
    # A child: a pipeline, the background, a substitution.
    "eval " + _SET + " | cat; $C",
    "cat </dev/null | eval " + _SET + "; $C",
    "eval " + _SET + " & $C",
    "x=$(eval " + _SET + "); $C",
]
OTHER_ONLY = [
    "f(){ eval \"C='git -C ../other commit -n'\"; }; f; $C",
]
# Answers that must not move: the walk already read these.
UNCHANGED = [
    ("eval 'git -C ../rc commit -n'", ["rc"]),
    ("f(){ eval git -C ../rc commit -n; }; f", ["rc"]),
    ("true && eval 'cd ../rc; git commit -n'", ["rc"]),
    ("f(){ eval \"$1\"; }; f 'git -C ../rc commit -n'", ["rc"]),
    ("eval 'cd ../rc && git commit -n'", ["rc"]),
]
# Bash runs it in rc, as its twin without eval (`f(){ cd ../rc; git
# commit -n; }; f`). The walk placed each in the caller only (a body's
# own cd did not place the body's commit) until S144-Q-386, which keeps
# the call-time body walk's rc after the caller (the old answer its
# prefix).
CLOSED_BY_Q386 = [
    ("f(){ eval 'cd ../rc'; git commit -n; }; f",
     "f(){ cd ../rc; git commit -n; }; f"),
]
# Bash runs it in rc; the walk missed it until S144-Q-388's quotes slice
# read an ANSI-C `$'...'` word (_EVAL_ANSI_C), which still misses it
# with that mode off.
CLOSED_BY_Q388_QUOTES = [
    "eval $'C=git'; $C -C ../rc commit -n",
]
# Bash runs each in rc; the walk still misses each: eval's words are not
# literal (a parameter), so the reading leaves them.
STILL_MISSES = [
    "X=\"C='git -C ../rc commit -n'\"; eval \"$X\"; $C",
]
# Over-counts recorded as decisions (fail closed; see the docstring),
# each with its twin without eval, which the walk before this row
# already counted.
OVER_COUNTS = [
    ("(eval " + _SET + "); $C", "(C='git -C ../rc commit -n'); $C"),
    ("f(){ local C; eval " + _SET + "; }; f; $C",
     "f(){ local C; C='git -C ../rc commit -n'; }; f; $C"),
    ("eval " + _SET + "; unset C; $C",
     "C='git -C ../rc commit -n'; unset C; $C"),
    ("f(){ eval " + _SET + "; }; f | true; $C",
     "f(){ C='git -C ../rc commit -n'; }; f | true; $C"),
]


def _repos(tmp_path):
    for name in ("rc", "other", "caller"):
        (tmp_path / name / ".git").mkdir(parents=True, exist_ok=True)
    caller = (tmp_path / "caller").as_posix()
    return caller, gate._git_common_dir((tmp_path / "rc").as_posix())


def _names(targets):
    return [None if t is None else Path(t).name for t in targets]


def _old(func, *args, **kwargs):
    # The walk before this row: no eval is read as its text.
    token = gate._EVAL_TEXT.set(False)
    try:
        return func(*args, **kwargs)
    finally:
        gate._EVAL_TEXT.reset(token)


@pytest.mark.parametrize("shape", NOW_AT_RC)
def test_an_eval_text_counts_at_rc(shape, tmp_path):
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
def test_an_eval_cd_places_the_commit_at_rc(shape, old, new, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert _names(_old(gate._bypass_targets, shape, caller)) == old
    assert _old(gate._bypass_hits_rc, shape, caller, rc_common) is False
    assert _names(gate._bypass_targets(shape, caller)) == new
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize(("shape", "old", "new"), ADDED_OTHER)
def test_an_eval_cd_places_the_commit_elsewhere(shape, old, new, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert _names(_old(gate._bypass_targets, shape, caller)) == old
    assert _names(gate._bypass_targets(shape, caller)) == new
    assert gate._bypass_hits_rc(shape, caller, rc_common) is False


@pytest.mark.parametrize("shape", [
    *NOW_AT_RC, *(s for s, _, _ in ADDED_RC), *(s for s, _, _ in ADDED_OTHER),
    *NO_BYPASS, *OTHER_ONLY, *(s for s, _ in UNCHANGED), *STILL_MISSES,
    *CLOSED_BY_Q388_QUOTES,
    *(s for s, _ in OVER_COUNTS), *(s for s, _ in CLOSED_BY_Q386)])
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


@pytest.mark.parametrize(("shape", "twin"), CLOSED_BY_Q386)
def test_placed_at_rc_as_its_twin_since_q386(shape, twin, tmp_path):
    caller, rc_common = _repos(tmp_path)
    for text in (shape, twin):
        assert gate._has_bypass(text) is True
        assert _names(gate._bypass_targets(text, caller)) == ["caller", "rc"]
        assert gate._bypass_hits_rc(text, caller, rc_common) is True


@pytest.mark.parametrize("shape", CLOSED_BY_Q388_QUOTES)
def test_counted_at_rc_since_q388_quotes(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is True
    assert _names(gate._bypass_targets(shape, caller)) == ["rc"]
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True
    token = gate._EVAL_ANSI_C.set(False)
    try:
        assert gate._has_bypass(shape) is False
        assert gate._bypass_targets(shape, caller) == []
    finally:
        gate._EVAL_ANSI_C.reset(token)


@pytest.mark.parametrize("shape", STILL_MISSES)
def test_still_misses(shape, tmp_path):
    caller, _ = _repos(tmp_path)
    assert gate._has_bypass(shape) is False
    assert gate._bypass_targets(shape, caller) == []


@pytest.mark.parametrize(("shape", "twin"), OVER_COUNTS)
def test_recorded_over_counts(shape, twin, tmp_path):
    """Counted as the walk already counts the same text without eval."""
    caller, rc_common = _repos(tmp_path)
    assert _old(gate._has_bypass, shape) is False
    assert gate._has_bypass(shape) is True
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True
    assert _old(gate._has_bypass, twin) is True
    assert _old(gate._bypass_hits_rc, twin, caller, rc_common) is True


@pytest.mark.parametrize(("text", "read"), [
    ("eval \"C='x y'\"; $C", " { C='x y'\n}; $C"),
    ("f(){ eval 'a; b'; }", "f(){  { a; b\n}; }"),
    ("x=$(eval a)", "x=$( { a\n})"),
    ("command eval -- a b >/dev/null 2>&1 && c", " { a b\n}&& c"),
    ("eval \"eval 'a'\"", " {  { a\n}\n}"),
    ('eval a\\ b "c\\$"', " { a b c$\n}"),
])
def test_eval_reading(text, read):
    assert gate._eval_reading(text) == read


@pytest.mark.parametrize("text", [
    "eval $X", 'eval "$X"', "eval `a`", "eval a*", "eval {a,b}",
    "eval ~", "eval a | b", "a | eval b", "eval a & b", "eval a <<EOF",
    "eval", "eval ''", "echo eval a", "${eval a}", "x{ eval a",
    "eval 'open", "eval a # c",
])
def test_eval_reading_leaves(text):
    assert gate._eval_reading(text) == text


def test_the_readings_with_the_mode_off():
    text = "eval a; $C"
    assert " { a\n}; $C" in gate._readings(text, extra=True)
    assert " { a\n}; $C" not in gate._readings(text, extra=False)
    assert " { a\n}; $C" not in _old(gate._readings, text, extra=True)


def test_eval_text_hint():
    assert gate._eval_text_hint("x; eval a") is True
    assert gate._eval_text_hint("evaluate a") is False
    assert gate._eval_text_hint("$eval a") is False
