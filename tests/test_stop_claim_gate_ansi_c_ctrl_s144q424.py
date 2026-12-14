r"""S144-Q-424: a `\c` in a `$'...'` span is read as bash 5.2 reads it.

S144-Q-384's _ansi_c_span found the span's end while it decoded the
escapes, and _ansi_c_escape's `\cX` took the next character whatever it
was. So a `\c` right before the closing quote took the quote as its
control character and the span never closed: `eval $'git -C <rc> commit
-n \c'` was a MISS (fail open), and so was a call word such as `f(){
$1; }; f $'git -C <rc> commit -n \c'`.

bash reads the span in two steps. The parser finds the closing quote
first, a backslash escaping the next character (so `\c'` does not close
on the quote, but `\c` pairs and the `'` closes). Then the text between
is decoded: `\c` at the end of it stays `\c`, `\c\\` is one control
character (034) that takes both backslashes, `\c\X` takes one, and
`\c?` is DEL (0177).

Measured with Git Bash 5.2.37: DECODED is `printf '%s' <literal> | od
-c`; each NOW_AT_RC shape run from <tmp>/caller behind a `git` function
that prints its `-C` directory, or the current one, when it is given
`-n`, runs the commit in rc. UNCHANGED shapes held their answer before
this row and hold it after. TWINS read as their `\x27` / double-quoted
twins, a recorded over-count included (bash's eval finds no closing
quote and runs nothing; the twins were counted before this row).
STILL_MISSED shapes run the commit in rc and are not counted, for another
root cause, filed: a `#` comment in eval's text (S144-Q-388). A `\'` in
a call word's `$'...'` span was one too until S144-Q-425 shipped (now
pinned counted in its own test file); its `\c\'` twin counted before
this row only because the old reading closed the span at that quote, as
the word splitter did; the mode layer keeps it counted.

DECISIONS (recorded in the commit):
- _ansi_c_span finds the end first (a backslash skips one character) and
  decodes only the text between, so an escape can never move the end.
- A `\c` with nothing after it in that text stays `\c`, as bash keeps it.
- The fix is a mode (_ANSI_C_CTRL), as for S144-Q-385: False is the
  reading before this row exactly; a top-level _has_bypass of a command
  holding `$'` and `\c` (_ansi_c_ctrl_hint) is the walk without it OR the
  walk with it, and _bypass_targets keeps the answer without it as its
  prefix. Without the layer `f(){ $1; }; f $'git -C <rc> commit -n
  \c\'x'`, counted before, would be lost (a fail-open regression).
"""
from __future__ import annotations

from pathlib import Path

import pytest

from tools import stop_claim_gate as gate

# literal -> (decoded text, or None when bash finds no closing quote).
DECODED = [
    ("$'a\\c'", "a\\c"),
    ("$'\\c'", "\\c"),
    ("$'a\\c\\'b'", "a\x1c'b"),
    ("$'\\c\\\\n'", "\x1cn"),
    ("$'x\\c\\\\'", "x\x1c"),
    ("$'\\c\\\\\\\\'", "\x1c\\"),
    ("$'\\c?'", "\x7f"),
    ("$'\\c\\x41'", "\x1cx41"),
    ("$'\\cA'", "\x01"),
    ("$'\\ca'", "\x01"),
    ("$'\\cAB'", "\x01B"),
    ("$'\\c\\'", None),
]

# Run from <tmp>/caller; ../rc is RC. Git Bash runs the commit in rc.
NOW_AT_RC = [
    "eval $'git -C ../rc commit -n \\c'",
    "eval $'git -C ../rc commit -n #\\c\\\\'",
    "eval $'F=-n; true \\c'; git -C ../rc commit $F",
    "eval $'F=-n; true \\c\\\\'; git -C ../rc commit $F",
    "f(){ $1; }; f $'git -C ../rc commit -n \\c'",
    "f(){ $1; }; f $'git -C ../rc commit -n #\\c\\\\'",
    "f(){ git -C ../rc commit $1; }; f $'-n' $'\\c'",
]
# The cd lands in rc too; the old caller placement stays a prefix.
ADDED_RC = [
    "eval $'cd ../rc #\\c'; git commit -n",
    "eval $'cd ../rc #\\c\\\\'; git commit -n",
    "eval $'cd ../rc #\\c\\'x'; git commit -n",
]
# Counted before this row and still.
UNCHANGED_AT_RC = [
    "eval $'git -C ../rc commit -n \\cA'",
    "eval $'git -C ../rc commit -n #\\c?'",
    # Kept by the mode layer: the reading with it misses (S144-Q-425).
    "f(){ $1; }; f $'git -C ../rc commit -n \\c\\'x'",
    "f(){ git -C ../rc commit $2; }; f $'\\c\\\\' -n",
    "f(){ git -C ../rc commit $2; }; f $'\\c\\'' -n",
]

# shape -> its twin; bash runs nothing for either (eval finds no quote).
TWINS = [
    ("eval $'F=-n; true \\c\\'x'; git -C ../rc commit $F",
     "eval $'F=-n; true \\x27x'; git -C ../rc commit $F"),
    ("eval $'F=-n; true \\c\\'x'; git -C ../rc commit $F",
     "eval \"F=-n; true 'x\"; git -C ../rc commit $F"),
]
# bash runs the commit in rc; not counted, other root causes (filed).
STILL_MISSED = [
    "eval $'F=-n #\\c'; git -C ../rc commit $F",
    "eval $'F=-n #\\c\\\\'; git -C ../rc commit $F",
    "eval $'F=-n #\\c\\'x'; git -C ../rc commit $F",
    "eval 'F=-n #x'; git -C ../rc commit $F",
]


def _repos(tmp_path):
    for name in ("caller", "rc", "other"):
        (tmp_path / name / ".git").mkdir(parents=True, exist_ok=True)
    caller = (tmp_path / "caller").as_posix()
    return caller, gate._git_common_dir((tmp_path / "rc").as_posix())


def _names(targets):
    return [Path(t).name for t in targets]


@pytest.mark.parametrize(("literal", "text"), DECODED)
def test_the_span_reads_as_bash_reads_it(literal, text):
    span = gate._ansi_c_span(literal + " tail", 0)
    if text is None:
        assert span is None
    else:
        assert span == (text, len(literal))


def test_an_escape_never_moves_the_end():
    # The end is where bash's parser closes the quote, whatever follows.
    for literal, text in DECODED:
        if text is not None:
            assert gate._ansi_c_span(literal + "'x'", 0)[1] == len(literal)


@pytest.mark.parametrize("shape", NOW_AT_RC + UNCHANGED_AT_RC)
def test_counts_at_rc(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is True
    assert _names(gate._bypass_targets(shape, caller)) == ["rc"]
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize("shape", ADDED_RC)
def test_a_cd_places_at_rc(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert _names(gate._bypass_targets(shape, caller)) == ["caller", "rc"]
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


def _before(func, *args):
    token = gate._ANSI_C_CTRL.set(False)
    try:
        return func(*args)
    finally:
        gate._ANSI_C_CTRL.reset(token)


@pytest.mark.parametrize("shape", NOW_AT_RC)
def test_each_new_count_was_a_miss_before_this_row(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert _before(gate._has_bypass, shape) is False
    assert _before(gate._bypass_targets, shape, caller) == []
    assert _before(gate._bypass_hits_rc, shape, caller, rc_common) is False


@pytest.mark.parametrize("shape", ADDED_RC)
def test_a_cd_was_placed_only_in_the_caller_before(shape, tmp_path):
    caller, _rc_common = _repos(tmp_path)
    assert _names(_before(gate._bypass_targets, shape, caller)) == [
        "caller"]


@pytest.mark.parametrize("shape", UNCHANGED_AT_RC)
def test_an_unchanged_shape_counted_before(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert _before(gate._has_bypass, shape) is True
    assert _names(_before(gate._bypass_targets, shape, caller)) == ["rc"]


@pytest.mark.parametrize(("shape", "twin"), TWINS)
def test_reads_as_its_twin(shape, twin, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is gate._has_bypass(twin)
    assert (_names(gate._bypass_targets(shape, caller))
            == _names(gate._bypass_targets(twin, caller)))
    assert (gate._bypass_hits_rc(shape, caller, rc_common)
            is gate._bypass_hits_rc(twin, caller, rc_common))


@pytest.mark.parametrize("shape", STILL_MISSED)
def test_still_missed(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is False
    assert gate._bypass_hits_rc(shape, caller, rc_common) is False


def test_the_old_reading_is_kept_with_the_mode_off():
    # The `\c` took the quote (0x27 & 0x1F), so the next `'` closed.
    assert _before(gate._ansi_c_span, "$'a\\c'b' tail", 0) == (
        "a\x07b", 8)
    assert _before(gate._ansi_c_span, "$'\\c\\\\n'", 0) == (
        "\x1c\n", 8)
    assert _before(gate._ansi_c_span, "$'a\\c'", 0) is None


@pytest.mark.parametrize("command", [shape for shape, _text in DECODED]
                         + NOW_AT_RC + ADDED_RC + UNCHANGED_AT_RC)
def test_the_hint_names_every_shape(command):
    assert gate._ansi_c_ctrl_hint(command) is True


@pytest.mark.parametrize("command", [
    "eval $'git -C ../rc commit -n'", "echo \\c; git commit -n",
    "eval 'x\\c'"])
def test_the_hint_skips_a_command_without_both(command):
    assert gate._ansi_c_ctrl_hint(command) is False
