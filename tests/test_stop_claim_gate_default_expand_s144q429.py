r"""S144-Q-429: a bash default expansion `${NAME:-WORD}` / `${NAME-WORD}`
is read.

_expand and _held_text read `$NAME` and `${NAME}` but no operator form, so
`${1:-}` stayed literal text: `f(){ git -C <rc> commit ${1:-}; }; f -n`
was a MISS (fail open), and so were its nested twin and the plain
variable form `X=-n; git -C <rc> commit ${X:-}`.

Measured with Git Bash 5.2.37: each NOW_AT_RC shape run from <tmp>/caller
behind a `git` function that prints its `-C` directory when it is given
`-n` runs the commit in rc; each NOW_AT_OTHER shape runs it in other.
NOT_RUN shapes bash runs with no `-n`. STILL_MISSED shapes bash runs in
rc; they are other forms, filed (see that list).

DECISIONS (recorded in the commit):
- `${NAME:-WORD}` reads NAME's value as `${NAME}` reads it, or WORD when
  that value is empty; `${NAME-WORD}` reads WORD only when NAME is unset.
  A position past the count a call bound (S144-Q-368) is unset (bash:
  `f(){ ... ${2--n}; }; f a` passes `-n`); with no bound count a position
  past the last word reads empty, as `${N}` does. An unknown value stays
  unknown (_UNSET), as an unknown `${NAME}` does.
- Only a WORD of plain characters is read: one holding `$`, a quote, a
  backslash or a `}`, and every other operator (`:+`, `:=`, `:?`, `#`,
  `%`, `/`), stay unread, as before this row.
- The fix is a mode (_DEFAULT_EXPAND), as for S144-Q-426: False is the
  reading before this row exactly; a top-level _has_bypass of a command
  _default_hint names is the walk without it OR the walk with it, and
  _bypass_targets keeps the answer without it as its prefix. The memo
  key reads the mode.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from tools import stop_claim_gate as gate

# Run from <tmp>/caller; ../rc is RC. Git Bash runs the commit in rc.
NOW_AT_RC = [
    "f(){ git -C ../rc commit ${1:-}; }; f -n",
    "f(){ git -C ../rc commit ${1-}; }; f -n",
    "f(){ git -C ../rc commit ${1:-x}; }; f -n",
    "f(){ git -C ../rc commit ${1:--n}; }; f",
    'f(){ git -C ../rc commit ${1:--n}; }; f ""',
    "f(){ git -C ../rc commit ${2--n}; }; f a",
    "f(){ git -C ../rc commit ${2:--n}; }; f a",
    # The nested twin (a body's call binds g's `$1` from f's `$2`).
    "g(){ git -C ../rc commit ${1:-}; }; f(){ g $2; }; f a -n",
    'f(){ git -C ../rc commit "${1:-}"; }; f -n',
    "f(){ ${1:-true}; }; f 'git -C ../rc commit -n'",
    "f(){ git -C ../rc commit ${1:-} ${2:-}; }; f -q -n",
    # The sibling sweep: the same reading of a plain variable.
    "X=-n; git -C ../rc commit ${X:-}",
    "X=; git -C ../rc commit ${X:--n}",
    "X=-n; git -C ../rc commit ${X-x}",
    "C='git -C ../rc commit -n'; ${C:-}",
    "X=-n; C=${X:-}; git -C ../rc commit $C",
    # A substitution body reads the walk's held value (_body_reads_seed).
    "F=-n; r=$(git -C ../rc commit ${F:-})",
    "F=-n; r=$(git -C ../rc commit ${F-x})",
    "F=; r=$(git -C ../rc commit ${F:--n})",
]
# Bash runs the commit in rc. Placed at rc before this row with no count
# (the literal `-n}` word), counted since.
NOW_COUNTED_AT_RC = [
    "f(){ git -C ../rc commit ${1:-a -n}; }; f",
]
# Git Bash runs the commit in other: counted, not at rc.
NOW_AT_OTHER = [
    "f(){ git -C ../other commit ${1:-}; }; f -n",
]
# Bash runs no `-n`: not counted before this row, and still not.
NOT_RUN = [
    "f(){ git -C ../rc commit ${1:-x}; }; f",
    'f(){ git -C ../rc commit ${1--n}; }; f ""',
    "f(){ git -C ../rc commit ${1:-}; }; f x",
    "X=; git -C ../rc commit ${X-x}",
    "X=-n; git -C ../rc commit ${X:+x}",
    "X=-n; git -C ../rc commit '${X:-}'",
    "F=x; r=$(git -C ../rc commit ${F:--n})",
]
# Counted at rc before this row and still (bash runs each in rc).
UNCHANGED_AT_RC = [
    "git -C ../rc commit -n ${X:-}",
    "f(){ git -C ../rc commit $1 ${2:-}; }; f -n",
]
# Bash runs the commit in rc; not counted, other forms (filed S144-Q-444):
# the alternate form `${N:+WORD}`, a name nothing in the command assigns
# (its value is unknown, as `$X` is), and a WORD with a `$` or a quote.
STILL_MISSED = [
    "f(){ git -C ../rc commit ${1:+-n}; }; f a",
    "git -C ../rc commit ${X:--n}",
    'f(){ git -C ../rc commit ${1:-$2}; }; f "" -n',
    'f(){ git -C ../rc commit ${1:-"-n"}; }; f',
]


def _repos(tmp_path):
    for name in ("caller", "rc", "other"):
        (tmp_path / name / ".git").mkdir(parents=True, exist_ok=True)
    caller = (tmp_path / "caller").as_posix()
    return caller, gate._git_common_dir((tmp_path / "rc").as_posix())


def _names(targets):
    return [Path(t).name for t in targets]


def _before(func, *args, **kwargs):
    token = gate._DEFAULT_EXPAND.set(False)
    try:
        return func(*args, **kwargs)
    finally:
        gate._DEFAULT_EXPAND.reset(token)


@pytest.mark.parametrize("shape", NOW_AT_RC)
def test_counts_at_rc(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is True
    assert gate._has_bypass_outer(shape) is True
    assert _names(gate._bypass_targets(shape, caller)) == ["rc"]
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize("shape", NOW_COUNTED_AT_RC)
def test_a_placed_shape_is_now_counted(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert _before(gate._has_bypass, shape) is False
    assert _names(_before(gate._bypass_targets, shape, caller)) == ["rc"]
    assert gate._has_bypass(shape) is True
    assert gate._has_bypass_outer(shape) is True
    assert _names(gate._bypass_targets(shape, caller)) == ["rc"]
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize("shape", NOW_AT_OTHER)
def test_counts_at_other_not_rc(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is True
    assert _names(gate._bypass_targets(shape, caller)) == ["other"]
    assert gate._bypass_hits_rc(shape, caller, rc_common) is False


@pytest.mark.parametrize("shape", NOW_AT_RC + NOW_AT_OTHER)
def test_each_new_count_was_a_miss_before_this_row(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert _before(gate._has_bypass, shape) is False
    assert _before(gate._has_bypass_outer, shape) is False
    assert _before(gate._bypass_targets, shape, caller) == []
    assert _before(gate._bypass_hits_rc, shape, caller, rc_common) is False


@pytest.mark.parametrize("shape", NOT_RUN)
def test_a_shape_bash_does_not_run_is_not_counted(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert _before(gate._has_bypass, shape) is False
    assert gate._has_bypass(shape) is False
    assert gate._bypass_targets(shape, caller) == []
    assert gate._bypass_hits_rc(shape, caller, rc_common) is False


@pytest.mark.parametrize("shape", UNCHANGED_AT_RC)
def test_an_unchanged_shape_counted_before(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert _before(gate._has_bypass, shape) is True
    assert _names(_before(gate._bypass_targets, shape, caller)) == ["rc"]
    assert gate._has_bypass(shape) is True
    assert _names(gate._bypass_targets(shape, caller)) == ["rc"]
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize("shape", STILL_MISSED)
def test_still_missed(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is False
    assert gate._bypass_hits_rc(shape, caller, rc_common) is False


@pytest.mark.parametrize(("text", "variables", "expected"), [
    ("${X:-y}", {"x": ""}, "y"),
    ("${X-y}", {"x": ""}, ""),
    ("${X:-y}", {"x": "v"}, "v"),
    ("${X-y}", {"x": "v"}, "v"),
    ("${x:-y}", {"x": ""}, "y"),
    ("a${X:-y}b", {"x": ""}, "ayb"),
    ("${X:-}", {"x": "-n"}, "-n"),
    # A position past the count a call bound is unset; one inside it is
    # bound (empty or not).
    ("${2-w}", {"1": "a", "2": "", "#": "1"}, "w"),
    ("${2:-w}", {"1": "a", "2": "", "#": "1"}, "w"),
    ("${1-w}", {"1": "", "#": "1"}, ""),
    ("${1:-w}", {"1": "", "#": "1"}, "w"),
    # With no bound count a position past the last word reads empty.
    ("${2-w}", {"1": "a", "2": ""}, ""),
])
def test_the_expansion_reads_the_default(text, variables, expected):
    assert gate._expand(text, variables) == expected


@pytest.mark.parametrize(("text", "variables"), [
    ("${X:-y}", {}),
    ("${X-y}", {}),
    ("${X:-y}", {"x": gate._UNSET}),
    ("${1:-y}", {}),
])
def test_an_unknown_value_stays_unknown(text, variables):
    assert gate._expand(text, variables) == gate._UNSET


@pytest.mark.parametrize("text", [
    "'${X:-y}'",
    "${X:-$Y}",
    '${X:-"y"}',
    "${X:+y}",
    "${X:=y}",
    "${X#y}",
    "${!X:-y}",
])
def test_other_forms_stay_unread(text):
    assert gate._expand(text, {"x": ""}) == _before(gate._expand, text,
                                                    {"x": ""})
    assert "${" in gate._expand(text, {"x": ""})


def test_with_the_mode_off_the_text_is_unread():
    assert _before(gate._expand, "${X:-y}", {"x": ""}) == "${X:-y}"


def test_the_held_text_reads_the_default():
    assert gate._held_text("git commit ${X:--n}", {"x": ""}) == (
        "git commit -n")
    assert _before(gate._held_text, "git commit ${X:--n}", {"x": ""}) == (
        "git commit ${X:--n}")


def test_an_indirect_reference_is_still_read_beside_it():
    variables = {"d": "c", "c": "-n", "x": ""}
    assert gate._expand("${!D} ${X:-y}", variables) == "-n y"


def test_the_variable_use_precheck_finds_the_form():
    assert gate._var_use().search("git commit ${X:-}") is not None
    assert _before(gate._var_use).search("git commit ${X:-}") is None


def test_a_default_position_reads_a_bound_position():
    assert gate._func_pos_refs("git commit ${1:-}") is True
    assert gate._func_pos_refs("git commit ${2--n}") is True
    assert gate._func_pos_refs("git commit '${1:-}'") is False
    assert _before(gate._func_pos_refs, "git commit ${1:-}") is False


def test_a_body_reading_a_default_position_binds_the_count():
    bound = gate._func_bind({}, ("a",), "git commit ${2--n}")
    assert bound[gate._FUNC_ALL_COUNT] == "1"
    token = gate._FUNC_CALL_ALL.set(False)
    try:
        assert gate._FUNC_ALL_COUNT in gate._func_bind(
            {}, ("a",), "git commit ${2--n}")
        # No default position in the body: no count, as before this row.
        assert gate._FUNC_ALL_COUNT not in gate._func_bind(
            {}, ("a",), "git commit ${X:-}")
        assert gate._FUNC_ALL_COUNT not in _before(
            gate._func_bind, {}, ("a",), "git commit ${2--n}")
    finally:
        gate._FUNC_CALL_ALL.reset(token)


@pytest.mark.parametrize("command",
                         NOW_AT_RC + NOW_COUNTED_AT_RC + NOW_AT_OTHER)
def test_the_hint_names_every_new_shape(command):
    assert gate._default_hint(command) is True


@pytest.mark.parametrize("command", [
    "f(){ git -C ../rc commit $1; }; f -n",
    "git -C ../rc commit ${X}",
    "git -C ../rc commit ${X:+y}",
    "git -C ../rc commit ${X:-$Y}",
])
def test_the_hint_skips_a_command_it_cannot_move(command):
    assert gate._default_hint(command) is False


def test_the_layer_walks_without_the_reading_first(monkeypatch):
    seen = []
    real = gate._has_bypass_default_walk

    def spy(command, **kwargs):
        seen.append(gate._DEFAULT_EXPAND.get())
        return real(command, **kwargs)

    monkeypatch.setattr(gate, "_has_bypass_default_walk", spy)
    # Not counted without the reading, and hinted: walked again with it.
    assert gate._has_bypass(NOW_AT_RC[0]) is True
    assert seen == [False, True]
    # Counted without it: that answer stands.
    seen.clear()
    assert gate._has_bypass(UNCHANGED_AT_RC[0]) is True
    assert seen == [False]
    # Not hinted: the answer without it.
    seen.clear()
    assert gate._has_bypass("git -C ../rc commit -m x") is False
    assert seen == [False]


def test_the_outer_dispatch_reads_the_new_layer(monkeypatch):
    seen = []
    real = gate._has_bypass_default

    def spy(command, **kwargs):
        seen.append(command)
        return real(command, **kwargs)

    monkeypatch.setattr(gate, "_has_bypass_default", spy)
    assert gate._has_bypass_outer(NOW_AT_RC[0]) is True
    assert gate._has_bypass(NOW_AT_RC[0]) is True
    assert seen == [NOW_AT_RC[0], NOW_AT_RC[0]]


def test_the_memo_key_reads_the_mode():
    shape = NOW_AT_RC[12]

    # Warm the memo with the mode off, inside one scope, then read on.
    def both():
        old = _before(gate._has_bypass, shape, 0, True, True, True,
                      (("y", "z"),))
        new = gate._has_bypass(shape, 0, True, True, True, (("y", "z"),))
        return old, new
    assert gate._memo_scope(both) == (False, True)
