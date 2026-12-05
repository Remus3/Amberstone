r"""S144-Q-384: a call's words are read as bash reads them.

tools/stop_claim_gate.py binds the words a bash function call passes to
the positions `$1` .. `$9` of the body it runs (S144-Q-361). Each word
was split by _TOKEN and read by _expand and _tokens, which know no
ANSI-C quote (`$'-n'`), no locale quote (`$"-n"`), no backslash (`\-n`)
and no brace expansion (`{-n,b}`, held unknown), and which split a
command substitution (`$(echo a b)`) or an escaped blank (`a\ b`) into
several words. So `f(){ git -C <rc> commit $1; }; f $'-n'` was a MISS
(fail open). Measured with Git Bash 5.2.37 (a stub `git` function, run
from <tmp>/caller): bash runs the commit in rc for each NOW_AT_RC shape
and for none of NO_BYPASS.

DECISIONS (recorded in the commit):
- The words are split again from the call's text (_call_words): quotes,
  `$'...'` with its escapes, `$"..."` (no message catalog: read as
  "..."), backslashes, and `$( ... )` / backtick spans are one piece of
  a word. A text the splitter cannot close keeps the old reading.
- A comma brace group outside quotes is expanded (`{a,b}`, more groups,
  an empty alternative dropped as bash drops an empty word); a nested
  group, a sequence (`{1..2}`) or a glob stays unknown, as before.
- A command substitution's OUTPUT is held unknown (_UNSET): the walk
  reads no substitution's output anywhere (`C=$(printf -- -n); git -C
  <rc> commit $C` is False at the top level too). Unquoted, its word
  count is unknown, so every later position is unknown too; inside
  double quotes it is one word and later positions stay known. The
  substitution's own commands are walked already (`f $(git -C <rc>
  commit -n)` counted before this row). So `f $(printf -- -n)` is still
  a MISS (STILL_MISSED, filed as S144-Q-412).
- `f(){ git -C <rc> commit $2; }; f a\ -n` was counted (an over-count:
  bash binds `a -n` to $1) and stays counted: the layer keeps the old
  answer.

The fix is a mode (_FUNC_CALL_WORDS): True reads the words so, False
never (the reading before this row). It moves _has_bypass, so the memo
key reads it; a top-level _has_bypass of a command _func_call_words_hint
names is the walk without it OR the walk with it (_has_bypass_call_words,
the OUTERMOST layer), and _bypass_targets keeps the answer without it as
its prefix (the OUTERMOST layer, _bypass_targets_call_words).
"""
from __future__ import annotations

import functools
from pathlib import Path

import pytest

from tools import stop_claim_gate as gate

_C = "f(){ git -C ../rc commit $1; }; f "
_RUN = "f(){ $1 -C ../rc commit -n; }; f "

# Run from <tmp>/caller; ../rc is RC. Git Bash runs the commit in rc.
NOW_AT_RC = [
    # The filed shapes.
    _C + "$'-n'",
    _C + '$"-n"',
    _C + "\\-n",
    _C + "{-n,b}",
    # Escapes and joins.
    _C + "\\-\\n",
    _C + "-$'n'",
    _C + "$'\\x2dn'",
    _C + "$'\\055n'",
    _C + "$'\\u002dn'",
    "f(){ git -C ../rc commit \"$1\"; }; f $'-n'",
    # A brace group moves the later positions.
    "f(){ git -C ../rc commit $3; }; f {a,b} -n",
    # The git word itself.
    _RUN + "$'git'",
    _RUN + "{git,x}",
    _RUN + "g\\it",
    # The whole command.
    "f(){ C=$1; $C; }; f $'git -C ../rc commit -n'",
    "f(){ $1; }; f $'git -C ../rc commit -n'",
    "f(){ $1; }; f $\"git -C ../rc commit -n\"",
]
# Counted before this row and still.
UNCHANGED_AT_RC = [
    "f(){ git -C ../rc commit $2; }; f a\\ b -n",
    "f(){ git -C ../rc commit $2; }; f $'a b' -n",
    "f(){ git -C ../rc commit $2; }; f \"$(echo a b)\" -n",
    "f(){ :; }; f $(git -C ../rc commit -n)",
]
# Bash runs no commit for any of these.
NO_BYPASS = [
    _C + "$'-x'",
    _C + '$"-x"',
    _C + "\\-x",
    "f(){ git -C ../rc commit $2; }; f $'-n' x",
    _C + "\\{-n,b}",
    _C + "\"{-n,b}\"",
    _C + "{,}",
    "f(){ git -C ../rc commit $2; }; f {-n,b}",
    _C + "$'\\x2dx'",
    _C + "$'\\\\-n'",
    _C + "'$'-n",
    _C + "{-n}",
    # `echo -n` prints nothing.
    _C + "$(echo -n)",
    _C + "`echo -n`",
]
# Git Bash runs the commit in rc, and the walk still reads no
# substitution's output (filed as S144-Q-412).
STILL_MISSED = [
    _C + "$(printf -- -n)",
    _C + "`printf -- -n`",
    _C + "\"$(printf -- -n)\"",
    _RUN + "$(echo git)",
    "f(){ git -C ../rc commit $2; }; f $(echo x) -n",
]
# Over-counts (fail closed), before this row and still: bash binds `a -n`
# to $1, and the layer keeps the old answer.
OVER_COUNTS = [
    "f(){ git -C ../rc commit $2; }; f a\\ -n",
]


def _repos(tmp_path):
    for name in ("rc", "other", "caller"):
        (tmp_path / name / ".git").mkdir(parents=True, exist_ok=True)
    caller = (tmp_path / "caller").as_posix()
    return caller, gate._git_common_dir((tmp_path / "rc").as_posix())


def _names(targets):
    return [None if t is None else Path(t).name for t in targets]


def _old(func, *args, **kwargs):
    """FUNC under _FUNC_CALL_WORDS False: the gate's answer before this
    row (the gate's memo lives for one top-level call, so the mode
    reaches the whole walk)."""
    token = gate._FUNC_CALL_WORDS.set(False)
    try:
        return func(*args, **kwargs)
    finally:
        gate._FUNC_CALL_WORDS.reset(token)


@pytest.mark.parametrize("shape", NOW_AT_RC)
def test_a_call_word_read_as_bash_reads_it_counts_at_rc(shape, tmp_path):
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


@pytest.mark.parametrize("shape", UNCHANGED_AT_RC + OVER_COUNTS)
def test_unchanged_at_rc(shape, tmp_path):
    caller, _ = _repos(tmp_path)
    assert gate._has_bypass(shape) is True
    assert _old(gate._has_bypass, shape) is True
    assert _names(gate._bypass_targets(shape, caller)) == ["rc"]
    assert _names(_old(gate._bypass_targets, shape, caller)) == ["rc"]


@pytest.mark.parametrize("shape", NO_BYPASS)
def test_no_bypass(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is False
    assert gate._bypass_targets(shape, caller) == []
    assert gate._bypass_hits_rc(shape, caller, rc_common) is False


@pytest.mark.parametrize("shape", STILL_MISSED)
def test_a_substitution_output_is_still_unknown(shape, tmp_path):
    caller, _ = _repos(tmp_path)
    assert gate._has_bypass(shape) is False
    assert gate._bypass_targets(shape, caller) == []


@pytest.mark.parametrize(
    "shape", NOW_AT_RC + UNCHANGED_AT_RC + NO_BYPASS + STILL_MISSED
    + OVER_COUNTS)
def test_the_old_answer_is_a_prefix(shape, tmp_path):
    caller, _ = _repos(tmp_path)
    old = _old(gate._bypass_targets, shape, caller)
    new = gate._bypass_targets(shape, caller)
    assert new[:len(old)] == old
    assert _old(gate._has_bypass, shape) <= gate._has_bypass(shape)


@pytest.mark.parametrize(("args", "values"), [
    # Quotes, escapes, joins.
    (("$'-n'",), ["-n"]),
    (('$"-n"',), ["-n"]),
    (("\\-n",), ["-n"]),
    (("-$'n'",), ["-n"]),
    (("$'a\\'b'",), ["a'b"]),
    (("$'\\x2dn'", "$'\\055n'", "$'\\u002dn'"), ["-n", "-n", "-n"]),
    (("$'\\cA'",), ["\x01"]),
    (("$'a\\zb'",), ["a\\zb"]),
    (("$''",), [""]),
    (('"a\\$b"', '"a\\zb"'), ["a$b", "a\\zb"]),
    # The call's text is split again.
    (("a\\", "b", "-n"), ["a b", "-n"]),
    (("$'a", "b'", "-n"), ["a b", "-n"]),
    # Brace expansion.
    (("{-n,b}",), ["-n", "b"]),
    (("a{b,c}d",), ["abd", "acd"]),
    (("{a,b}{c,d}",), ["ac", "ad", "bc", "bd"]),
    (("{,-n}",), ["-n"]),
    (("{,}", "x"), ["x"]),
    (("x{,}",), ["x", "x"]),
    (("{-n,'x y'}",), ["-n", "x y"]),
    (("\\{-n,b}", "'{'-n,b}"), ["{-n,b}", "{-n,b}"]),
    # A variable inside a word is read as before.
    (("$x", "{$x,c}"), ["p", "q", "p", "q", "c"]),
])
def test_call_words(args, values):
    pos = gate._func_positions({"x": "p q"}, args)
    assert [pos[key] for key in "123456789"][:len(values)] == values
    assert all(pos[key] == "" for key in "123456789"[len(values):])


@pytest.mark.parametrize(("args", "values"), [
    # A count the reading cannot know: that position and every later one.
    (("a", "$(echo b)", "c"), ["a", gate._UNSET, gate._UNSET]),
    (("a", "`echo", "b`", "c"), ["a", gate._UNSET, gate._UNSET]),
    (("x$(echo)", "c"), [gate._UNSET, gate._UNSET]),
    (("{1..2}", "c"), [gate._UNSET, gate._UNSET]),
    (("{a,{b,c}}", "c"), [gate._UNSET, gate._UNSET]),
    (("{-n}",), [gate._UNSET, gate._UNSET]),
    # A parameter expansion (`${x,c}` changes case) is no brace group.
    (("${x,c}", "d"), [gate._UNSET, gate._UNSET]),
    (("*", "c"), [gate._UNSET, gate._UNSET]),
    (("$nope", "c"), [gate._UNSET, gate._UNSET]),
    # One word inside double quotes: later positions stay known.
    (('"$(echo a b)"', "-n"), [gate._UNSET, "-n"]),
    (('"x`echo a`"', "-n"), [gate._UNSET, "-n"]),
])
def test_unknown_words(args, values):
    pos = gate._func_positions({"x": "p q"}, args)
    assert [pos[key] for key in "123456789"][:len(values)] == values


@pytest.mark.parametrize("args", [
    ("$'a",),
    ('"a',),
    ("'a",),
    ("$(a",),
    ("`a",),
])
def test_an_unclosed_text_keeps_the_old_reading(args):
    assert gate._func_positions({}, args) == _old(
        gate._func_positions, {}, args)


@pytest.mark.parametrize(("args", "count"), [
    (("{-n,b}",), "2"),
    (("$'a b'", "-n"), "2"),
    (("a\\", "b"), "1"),
    (("$(echo a b)",), gate._UNSET),
    (('"$(echo a b)"',), "1"),
    (("{,}",), "0"),
])
def test_the_count_reads_the_words_so(args, count):
    assert gate._func_all_count({}, args) == count


def test_the_count_with_the_mode_off():
    assert _old(gate._func_all_count, {}, ("{-n,b}",)) == gate._UNSET
    # The old reading joined `$` to the quoted span: one word.
    assert _old(gate._func_all_count, {}, ("$'a b'",)) == "1"


def test_the_positions_with_the_mode_off():
    assert _old(gate._func_positions, {}, ("$'-n'",))["1"] == "$-n"
    assert _old(gate._func_positions, {}, ("{-n,b}",))["1"] == gate._UNSET


def test_the_hint_names_only_a_call_word_quote_escape_or_brace():
    assert gate._func_call_words_hint(NOW_AT_RC[0])
    assert gate._func_call_words_hint(_C + "\\-n")
    assert gate._func_call_words_hint(_C + "{-n,b}")
    assert gate._func_call_words_hint(_C + "$(echo -n)")
    assert gate._func_call_words_hint(_C + "`echo -n`")
    assert not gate._func_call_words_hint(_C + "-n")
    assert not gate._func_call_words_hint(_C + "'-n'")
    assert not gate._func_call_words_hint("git -C ../rc commit $'-n'")


def test_the_memo_key_reads_the_mode():
    shape = NOW_AT_RC[0]
    assert gate._has_bypass(shape) is True
    assert _old(gate._has_bypass, shape) is False


def test_the_layer_base_is_the_walk_with_the_mode_off():
    for shape in NOW_AT_RC:
        assert gate._memo_scope(
            lambda command: _old(gate._has_bypass_call_words_walk, command,
                                 extra=True, expand=True, late=True),
            shape) is False


def test_the_outer_dispatch_reads_the_new_layer(monkeypatch):
    shape = NOW_AT_RC[0]
    assert gate._has_bypass_outer(shape) is True
    assert _old(gate._has_bypass_outer, shape) is False
    seen = []
    real = gate._has_bypass_call_words

    def spy(command, **kwargs):
        seen.append(command)
        return real(command, **kwargs)

    monkeypatch.setattr(gate, "_has_bypass_call_words", spy)
    assert gate._has_bypass_outer(shape) is True
    assert gate._has_bypass(shape) is True
    assert seen == [shape, shape]


def test_the_layer_walks_without_the_reading_first(monkeypatch):
    seen = []
    real = gate._has_bypass_call_words_walk

    def spy(command, **kwargs):
        seen.append(gate._FUNC_CALL_WORDS.get())
        return real(command, **kwargs)

    monkeypatch.setattr(gate, "_has_bypass_call_words_walk", spy)

    def layer(command):
        return gate._memo_scope(functools.partial(
            gate._has_bypass_call_words, extra=True, expand=True,
            late=True), command)

    # Not counted without the reading, and hinted: walked again with it.
    assert layer(NO_BYPASS[0]) is False
    assert seen == [False, True]
    # Counted without it: that answer stands.
    seen.clear()
    assert layer(OVER_COUNTS[0]) is True
    assert seen == [False]
    # Not hinted: the answer without it.
    seen.clear()
    assert layer(_C + "-x") is False
    assert seen == [False]


def test_the_targets_layer_needs_the_reading_walk_to_count(monkeypatch):
    """A reading that only drops a count must not add its targets."""
    def inner(command, cwd):
        return ["new"] if gate._FUNC_CALL_WORDS.get() is True else ["old"]

    monkeypatch.setattr(gate, "_bypass_targets_call_local", inner)
    shape = NOW_AT_RC[0]
    monkeypatch.setattr(gate, "_has_bypass_call_words_walk",
                        lambda command, **kwargs: False)
    assert gate._bypass_targets_call_words(shape, ".") == ["old"]
    monkeypatch.setattr(gate, "_has_bypass_call_words_walk",
                        lambda command, **kwargs: True)
    assert gate._bypass_targets_call_words(shape, ".") == ["old", "new"]
    assert _old(gate._bypass_targets_call_words, shape, ".") == ["old"]
