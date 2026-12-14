r"""S144-Q-368: a bash function body reads `$@` / `$*` as the words its
call passes, so `f(){ git -C <rc> commit "$@"; }; f -n` counts at RC.

S144-Q-361 bound a call's words to `$1` .. `$9` only: a body that ran or
passed `$@` / `$*` (`${@}` / `${*}`) read it as the literal text `$@`,
so the most common wrapper shape (`f(){ git "$@"; }; f -C <rc> commit
-n`) was a MISS (fail open). `f(){ "$@"; }; f git -C <rc> commit -n`
already counted (the call's own words name git).

Measured with Git Bash 5.2.37 (each shape run from <tmp>/caller behind a
`git` function that touches RAN in its `-C` directory when `commit` is
given `-n` or `--no-verify`): bash runs the commit in rc for every
NOW_AT_RC shape, in other for OTHER_ONLY, and nothing for any NO_BYPASS
shape; for STILL_MISSES see its comment, for CONVENTION see the test.

DECISIONS (recorded in the commit):
- A mode of its own, _FUNC_CALL_ALL, read only under S144-Q-361's
  _FUNC_CALL_ARGS (no position is bound without it), with an OUTERMOST
  layer (the walk without the reading OR the walk with it; the old
  target list kept as the prefix). Alternative: widen _FUNC_CALL_ARGS.
  Rejected: that mode's old answer would then move. Reverses if: the
  two readings need one kill switch.
- Where S144-Q-361 binds the positions it also binds their count, under
  the key `#` (no reference names it), and every reference expansion
  (_expand, _held_text) reads `$@` / `$*` as `${1}` .. `${n}`: joined
  by `" "` for a `$@` inside double quotes in a word that opens with no
  assignment (each position stays its own word, as bash keeps it), and
  by a space otherwise (`$*`, an unquoted `$@`, and `C="$@"`, which bash
  joins). A `"$@"` span with no word bound is dropped whole (bash passes
  no word for it).
- A count the walk cannot know (an unknown word, or more than nine
  words) reads the nine positions and one unknown word after them: the
  tenth word is not read (STILL_MISSES). Reverses if: a measured miss
  needs more positions bound. It did: since S144-Q-453 a known count
  past nine is read, with its positions (CLOSED_BY_Q453).
- A body that reads `$@` / `$*` only inside single quotes, after a
  backslash, or that may move its positions (`shift` / `set`) binds
  none, as S144-Q-361 decided for `$1`.
- `"$@x"` reads as `"${1}x"` (bash's word), so `f -n` passes `-nx`: the
  gate counts it as it counts `git commit -nx` (a bundled short flag,
  fail closed; CONVENTION).
"""
from __future__ import annotations

from pathlib import Path

import pytest

from tools import stop_claim_gate as gate

# Run from <tmp>/caller; ../rc is RC, ../other another repo.
NOW_AT_RC = [
    # The filed shape (q442 FILINGS): the bypass flag from the call.
    'f(){ git -C ../rc commit "$@"; }; f -n',
    "f(){ git -C ../rc commit $@; }; f -n",
    "f(){ git -C ../rc commit $*; }; f -n",
    'f(){ git -C ../rc commit "$*"; }; f -n',
    "f(){ git -C ../rc commit ${@}; }; f -n",
    'f(){ git -C ../rc commit "${*}"; }; f -n',
    'f() { git -C ../rc commit "${@}"; }; f -n',
    'function f { git -C ../rc commit "$@"; }; f -n',
    # The git word from the call.
    'f(){ "$@" -C ../rc commit -n; }; f git',
    "f(){ $* -C ../rc commit -n; }; f git",
    # The wrapper: every word from the call, each its own word.
    'f(){ git "$@"; }; f -C ../rc commit -n',
    "f(){ git $*; }; f -C ../rc commit -n",
    "f(){ git \"$@\"; }; f -C ../rc commit '-n'",
    'f(){ git "$@" commit -n; }; f -C ../rc',
    # A word holding a blank stays one word; an unquoted one splits.
    "f(){ git -C ../rc commit \"$@\"; }; f 'a b' -n",
    'f(){ git -C ../rc commit $@; }; f "-n x"',
    # Eight words and the flag (nine bound positions).
    'f(){ git -C ../rc commit "$@"; }; f 1 2 3 4 5 6 7 8 -n',
    # A held value passed; a later flag; a pipeline.
    'f(){ git -C ../rc commit "$@"; } ; X=-n; f "$X"',
    'f(){ git -C ../rc commit "$@"; }; f --verify -n',
    'f(){ git -C ../rc commit "$@"; }; f -n | true',
    # A call in a body passes its own words.
    'g(){ git -C ../rc commit "$@"; }; f(){ g -n; }; f',
    # With a position, and behind a cd in the body.
    'f(){ git -C "$1" commit "$@"; }; f ../rc -n',
    'f(){ cd ../rc; git commit "$@"; }; f -n',
]
# Placed in the other repo only.
OTHER_ONLY = [
    'f(){ git -C ../other commit "$@"; }; f -n',
]
# Git Bash runs no bypassing commit for any of these.
NO_BYPASS = [
    'f(){ git -C ../rc commit "$@"; }; f',
    'f(){ git -C ../rc commit "$@"; }',
    'git -C ../rc commit "$@"',
    "f(){ git -C ../rc commit '$@'; }; f -n",
    'f(){ git -C ../rc commit "\\$@"; }; f -n',
    "f(){ git -C ../rc commit \\$@; }; f -n",
    "f(){ git -C ../rc commit \"'$@'\"; }; f -n",
    'f(){ git -C ../rc commit "x$@"; }; f -n',
    'f(){ git -C ../rc status "$@"; }; f -n',
    'f(){ git -C ../rc commit "$*"; }; f -n x',
    'f(){ git -C ../rc commit "$@"; }; f "-n x"',
    'f(){ x"$@" -C ../rc commit -n; }; f',
    # `-m` takes the word as its message (the stub counts it; git does
    # not run the hook bypass).
    'f(){ git -C ../rc commit -m "$*"; }; f -n',
]
# Counted before this row, and still counted, at the same targets.
UNCHANGED = [
    ('f(){ "$@"; }; f git -C ../rc commit -n', ["rc"]),
    ("f(){ $@; }; f git -C ../rc commit -n", ["rc"]),
    ('f(){ "$@" git -C ../rc commit -n; }; f', ["rc"]),
    ('f(){ C="$@"; }; f git -C ../rc commit -n; $C', ["rc"]),
    ("f(){ C=$@; }; f git -C ../rc commit -n; $C", ["rc"]),
    ('f(){ local C="$@"; $C; }; f git -C ../rc commit -n', ["rc"]),
    ('f(){ C="$*"; $C; }; f git -C ../rc commit -n', ["rc"]),
    ('f(){ git -C "$@" commit -n; }; f ../rc', [None]),
    ("f(){ git -C ../rc commit $1; }; f -n", ["rc"]),
]
# Git Bash runs the commit in rc; the walk still misses each (filed as
# the residue of this row): an unknown word, a git word joined from a
# call's word.
STILL_MISSES = [
    'f(){ git -C ../rc commit "$@"; }; f $UNKNOWN -n',
    'f(){ g"$@" -C ../rc commit -n; }; f it',
]
# Counted at rc since S144-Q-453 (a count past nine is known and binds
# its positions; pinned in
# tests/test_stop_claim_gate_call_pos_past_nine_s144q453.py). It was a
# miss here: a tenth word.
CLOSED_BY_Q453 = [
    'f(){ git -C ../rc commit "$@"; }; f 1 2 3 4 5 6 7 8 9 -n',
]
# Counted at rc since S144-Q-382 (a `shift` moves the positions; pinned
# in tests/test_stop_claim_gate_func_call_shift_s144q382.py).
CLOSED_BY_Q382 = [
    'f(){ shift; git -C ../rc commit "$@"; }; f x -n',
]
# Counted at rc since S144-Q-426 (a body's call to a body reading its own
# positions stays a statement and binds its own words; pinned in
# tests/test_stop_claim_gate_func_call_nested_s144q426.py). It was a miss
# here: an inlined callee's text.
CLOSED_BY_Q426 = [
    'g(){ git -C ../rc commit "$@"; }; f(){ g "$@"; }; f -n',
]


def _repos(tmp_path):
    for name in ("rc", "other", "caller"):
        (tmp_path / name / ".git").mkdir(parents=True, exist_ok=True)
    caller = (tmp_path / "caller").as_posix()
    return caller, gate._git_common_dir((tmp_path / "rc").as_posix())


def _names(targets):
    return [None if t is None else Path(t).name for t in targets]


def _old(func, *args, **kwargs):
    """FUNC under _FUNC_CALL_ALL False: the gate's answer before this row
    (the gate's memo lives for one top-level call, so the mode reaches
    the whole walk)."""
    token = gate._FUNC_CALL_ALL.set(False)
    try:
        return func(*args, **kwargs)
    finally:
        gate._FUNC_CALL_ALL.reset(token)


@pytest.mark.parametrize("shape", NOW_AT_RC)
def test_every_passed_word_counts_at_rc(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is True
    assert _names(gate._bypass_targets(shape, caller)) == ["rc"]
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize("shape", NOW_AT_RC + OTHER_ONLY)
def test_each_new_count_was_a_miss_before_this_row(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert _old(gate._has_bypass, shape) is False
    assert _old(gate._bypass_targets, shape, caller) == []
    assert _old(gate._bypass_hits_rc, shape, caller, rc_common) is False


@pytest.mark.parametrize("shape", OTHER_ONLY)
def test_placed_only_in_the_other_repo(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is True
    assert _names(gate._bypass_targets(shape, caller)) == ["other"]
    assert gate._bypass_hits_rc(shape, caller, rc_common) is False


@pytest.mark.parametrize("shape", NO_BYPASS)
def test_no_bypass(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is False
    assert gate._bypass_targets(shape, caller) == []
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


@pytest.mark.parametrize("shape", CLOSED_BY_Q382)
def test_closed_by_s144q382(shape, tmp_path):
    caller, _ = _repos(tmp_path)
    assert gate._has_bypass(shape) is True
    assert [Path(t).name for t in gate._bypass_targets(shape, caller)] == [
        "rc"]


@pytest.mark.parametrize("shape", CLOSED_BY_Q453)
def test_closed_by_s144q453(shape, tmp_path):
    caller, _ = _repos(tmp_path)
    assert gate._has_bypass(shape) is True
    assert [Path(t).name for t in gate._bypass_targets(shape, caller)] == [
        "rc"]


@pytest.mark.parametrize("shape", CLOSED_BY_Q426)
def test_closed_by_s144q426(shape, tmp_path):
    caller, _ = _repos(tmp_path)
    assert gate._has_bypass(shape) is True
    assert [Path(t).name for t in gate._bypass_targets(shape, caller)] == [
        "rc"]


@pytest.mark.parametrize(
    "shape",
    NOW_AT_RC + OTHER_ONLY + NO_BYPASS + STILL_MISSES + CLOSED_BY_Q382
    + CLOSED_BY_Q426 + [shape for shape, _names in UNCHANGED])
def test_the_old_answer_is_a_prefix(shape, tmp_path):
    caller, _ = _repos(tmp_path)
    old = _old(gate._bypass_targets, shape, caller)
    new = gate._bypass_targets(shape, caller)
    assert new[:len(old)] == old
    assert _old(gate._has_bypass, shape) <= gate._has_bypass(shape)


def test_a_glued_tail_reads_as_the_bundled_flag(tmp_path):
    """CONVENTION: `"$@x"` with `-n` passed is bash's `-nx`; the gate
    counts `git commit -nx` (a bundled short flag, fail closed), so the
    new reading counts it too. `"$1x"` is no position (the walk reads the
    name `1x`), so it stays as it was."""
    caller, _ = _repos(tmp_path)
    shape = 'f(){ git -C ../rc commit "$@x"; }; f -n'
    assert gate._has_bypass("git -C ../rc commit -nx") is True
    assert _old(gate._has_bypass, shape) is False
    assert gate._has_bypass(shape) is True
    assert _names(gate._bypass_targets(shape, caller)) == ["rc"]


def _bound(count, *words):
    variables = {gate._FUNC_ALL_COUNT: count}
    variables.update(zip(gate._FUNC_POSITIONS, words))
    return variables


@pytest.mark.parametrize(("text", "count", "read"), [
    ('git "$@"', "2", 'git "${1}" "${2}"'),
    ('git "${@}"', "2", 'git "${1}" "${2}"'),
    ("git $@", "2", "git ${1} ${2}"),
    ('git "$*"', "2", 'git "${1} ${2}"'),
    ("git ${*}", "2", "git ${1} ${2}"),
    ('git "a$@b"', "2", 'git "a${1}" "${2}b"'),
    ('C="$@"', "2", 'C="${1} ${2}"'),
    ('local C+="$@"', "2", 'local C+="${1} ${2}"'),
    ('git "$@" x', "0", "git  x"),
    ('git x"$@"', "0", "git x"),
    ('git "a$@"', "0", 'git "a"'),
    ("git $@ x", "0", "git  x"),
    ("git '$@' \"$@\"", "1", "git '$@' \"${1}\""),
    ('git \\$@ "\\$@"', "1", 'git \\$@ "\\$@"'),
    ('a; git "$@"', "1", 'a; git "${1}"'),
])
def test_func_all_text_reads_the_bound_positions(text, count, read):
    assert gate._func_all_text(text, _bound(count, "a", "b")) == read


def test_an_unknown_count_reads_nine_and_an_unknown_word():
    variables = _bound(gate._UNSET)
    nine = '" "'.join("${" + key + "}" for key in gate._FUNC_POSITIONS)
    assert gate._func_all_text('git "$@"', variables) == (
        'git "' + nine + '" "' + gate._UNSET + '"')


def test_a_tagged_count_is_read():
    """_expanded_own reads the values tagged (_tagged_values): the count
    is read past its marks, and an unknown word stays tagged."""
    tagged = gate._tagged_values(_bound("1", "-n"))
    assert gate._func_all_text("git $@", tagged) == "git ${1}"
    unknown = gate._tagged_values(_bound(gate._UNSET))
    assert gate._func_all_text("git $@", unknown).endswith(
        " " + unknown[gate._FUNC_ALL_COUNT])


def test_nothing_is_read_without_a_bound_count_or_the_mode():
    assert gate._func_all_text('git "$@"', {"1": "-n"}) == 'git "$@"'
    assert _old(gate._func_all_text, 'git "$@"', _bound("1", "-n")) == (
        'git "$@"')
    assert gate._expand('git "$@"', _bound("1", "-n")) == 'git "-n"'
    assert _old(gate._expand, 'git "$@"', _bound("1", "-n")) == 'git "$@"'


@pytest.mark.parametrize(("args", "count"), [
    ((), "0"),
    (("a", "'b c'"), "2"),
    (("$X",), "2"),
    (("''",), "1"),
    (("$E",), "0"),
    (("$NOPE",), gate._UNSET),
    (("*",), gate._UNSET),
    (tuple("123456789"), "9"),
    # S144-Q-453: a count past nine is known (it was _UNSET before).
    (tuple("123456789") + ("x",), "10"),
    (tuple("123456789") + ("x", "*"), gate._UNSET),
])
def test_func_all_count(args, count):
    variables = {"x": "p q", "e": ""}
    assert gate._func_all_count(variables, args) == count


def test_the_count_is_bound_only_with_the_mode():
    bound = gate._func_bind({}, ("-n",))
    assert bound[gate._FUNC_ALL_COUNT] == "1"
    assert gate._FUNC_ALL_COUNT not in _old(gate._func_bind, {}, ("-n",))
    assert gate._func_bind({}, None) == {}


def test_the_replay_restores_the_caller_count():
    state = gate._func_call_state()
    gate._func_calls(state, 'f(){ C="$*"')
    gate._func_calls(state, " }")
    variables = {}
    gate._func_replay_bound(state, ("f", ("a", "b")), variables)
    assert variables["c"] == "a b"
    assert gate._FUNC_ALL_COUNT not in variables
    assert _old(gate._func_pos_refs, 'C="$*"') is False
    assert gate._func_pos_refs('C="$*"') is True
    assert gate._func_pos_refs("C='$*'") is False


@pytest.mark.parametrize(("command", "hint"), [
    ('f(){ git "$@"; }; f -n', True),
    ("f(){ git ${*}; }; f -n", True),
    ('git "$@"', False),
    ("f(){ git $1; }; f -n", False),
    ("", False),
])
def test_func_all_hint(command, hint):
    assert gate._func_all_hint(command) is hint


def test_the_hints_read_every_position_only_with_the_mode():
    command = 'f(){ git -C ../rc commit "$@"; }; f -n'
    assert gate._func_args_hint(command) is True
    assert _old(gate._func_args_hint, command) is False
    assert gate._func_pos_hint(command) is True
    assert _old(gate._func_pos_hint, command) is False


@pytest.mark.parametrize(("off", "on", "answer", "modes"), [
    (True, False, True, [False]),
    (False, True, True, [False, True]),
    (False, False, False, [False, True]),
])
def test_the_walk_without_the_reading_is_kept(off, on, answer, modes,
                                              monkeypatch):
    """Structure: a top-level _has_bypass is the walk with _FUNC_CALL_ALL
    off OR, for a hinted command, the walk with it on, so a reading that
    drops a count cannot drop the old answer. No measured shape loses a
    count under the reading, so the layer is pinned with a stub walk."""
    seen = []

    def walk(command, *, extra, expand, late):
        del command, extra, expand, late
        mode = gate._FUNC_CALL_ALL.get()
        seen.append(mode)
        return on if mode is True else off
    monkeypatch.setattr(gate, "_has_bypass_call_all_walk", walk)
    assert gate._has_bypass('f(){ git "$@"; }; f -n') is answer
    assert seen == modes


def test_an_unhinted_command_is_walked_once_without_the_reading(
        monkeypatch):
    seen = []

    def walk(command, *, extra, expand, late):
        del command, extra, expand, late
        seen.append(gate._FUNC_CALL_ALL.get())
        return False
    monkeypatch.setattr(gate, "_has_bypass_call_all_walk", walk)
    assert gate._has_bypass("f(){ git $1; }; f -n") is False
    assert seen == [False]


def test_the_outer_walk_is_the_layer(monkeypatch):
    """Structure: _has_bypass_outer (the targets layers' count check) is
    the OUTERMOST layer, so it keeps the answer without the reading."""
    def walk(command, *, extra, expand, late):
        del command, extra, expand, late
        return gate._FUNC_CALL_ALL.get() is not True
    monkeypatch.setattr(gate, "_has_bypass_call_all_walk", walk)
    assert gate._has_bypass_outer('f(){ git "$@"; }; f -n') is True
    assert _old(gate._has_bypass_outer, 'f(){ git "$@"; }; f -n') is True


def test_the_targets_layer_keeps_the_old_list(monkeypatch, tmp_path):
    """Structure: _bypass_targets is the list with _FUNC_CALL_ALL off,
    then each target the walk with it on adds that the list does not
    name yet (and only when that walk counts the command)."""
    caller, _ = _repos(tmp_path)

    def targets(command, cwd):
        del command, cwd
        return ["a"] if gate._FUNC_CALL_ALL.get() is not True else ["b", "a"]
    monkeypatch.setattr(gate, "_bypass_targets_ps_sub_ref", targets)
    monkeypatch.setattr(gate, "_has_bypass_outer", lambda command: True)
    assert gate._bypass_targets('f(){ git "$@"; }; f -n', caller) == [
        "a", "b"]
    monkeypatch.setattr(gate, "_has_bypass_outer", lambda command: False)
    assert gate._bypass_targets('f(){ git "$@"; }; f -n x', caller) == [
        "a"]
    assert gate._bypass_targets("f(){ git $1; }; f -n", caller) == ["a"]
