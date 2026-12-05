r"""S144-Q-385: a bash indirect expansion `${!NAME}` is read.

tools/stop_claim_gate.py read `$NAME` and `${NAME}` (_VAR_REF) but never
`${!NAME}`, which bash expands to the value of the variable whose name
NAME holds. So `D=C; C='git -C <rc> commit -n'; ${!D}` was a MISS (fail
open). Measured with Git Bash 5.2.37 (a stub `git` function, run from
<tmp>/caller): bash runs the commit in rc for each NOW_AT_RC shape and
for none of NO_BYPASS.

DECISIONS (recorded in the commit):
- Only the bare form `${!NAME}` is read: NAME's value, read through its
  references (_nameref_get), must be a bash name (`[A-Za-z_]\w*`), and
  the expansion is then the one `${VALUE}` reads (so a VALUE that is a
  `declare -n` reference is read through it, as bash does).
- When NAME is itself a `declare -n` reference, bash expands to the name
  the reference chain ends at, not to its value (measured: `declare -n
  D=C; ...; ${!D}` runs `C`), so that name is the expansion.
- Any other value (unset, empty, a digit, `C:-x`, `C[0]`) is held unknown
  (_UNSET), as an unknown `$NAME` is. `${!NAME*}`, `${!NAME@}`,
  `${!arr[@]}` and an operator form (`${!D:-x}`, `${!D/x/y}`) stay
  unread (STILL_MISSED for the operator forms).
- The walk's names are case-folded (as for `$NAME`), so `D=c; C=<git>;
  ${!D}` and `C=<git>; ${!D}x` are over-counts (fail closed), as `${C}x`
  already was.

The fix is a mode (_INDIRECT_EXPAND): True reads them, False never (the
reading before this row). It moves _has_bypass, so the memo key reads
it; a top-level _has_bypass of a command _indirect_hint names is the walk
without it OR the walk with it (_has_bypass_indirect, the OUTERMOST
layer), and _bypass_targets keeps the answer without it as its prefix
(the OUTERMOST layer, _bypass_targets_indirect).
"""
from __future__ import annotations

import functools
from pathlib import Path

import pytest

from tools import stop_claim_gate as gate

_GIT = "C='git -C ../rc commit -n'; "

# Run from <tmp>/caller; ../rc is RC. Git Bash runs the commit in rc.
NOW_AT_RC = [
    # The filed shapes.
    "D=C; " + _GIT + "${!D}",
    "f(){ eval \"D=C\"; }; f; " + _GIT + "${!D}",
    # A held flag or git word.
    "D=F; F=-n; git -C ../rc commit ${!D}",
    "D=F; F=-n; git -C ../rc commit \"${!D}\"",
    "D=G; G=git; ${!D} -C ../rc commit -n",
    # The value names a reference: read through it.
    "D=C; declare -n C=G; G='git -C ../rc commit -n'; ${!D}",
    # Later statements.
    "D=C; " + _GIT + "${!D} && echo after",
    "D=C; " + _GIT + "${!D}''",
    # Siblings: an assignment value, a function body, a loop body and a
    # substitution body with a held flag (_body_reads_seed).
    "D=F; F=-n; X=${!D}; git -C ../rc commit $X",
    _GIT + "D=C; f(){ ${!D}; }; f",
    _GIT + "D=C; for i in 1; do ${!D}; done",
    "D=F; F=-n; r=$(git -C ../rc commit ${!D})",
]
# Bash runs no commit for any of these.
NO_BYPASS = [
    # Quoted, the whole value is one word (`"$C"` likewise).
    "D=C; " + _GIT + "\"${!D}\"",
    # A reference expands to its target's name.
    "declare -n D=C; " + _GIT + "${!D}",
    "declare -n D=E; declare -n E=C; " + _GIT + "${!D}",
    # One level only: ${!D} is E's value, the word C.
    "D=E; E=C; " + _GIT + "${!D}",
    # Not a name.
    "D='C:-x'; " + _GIT + "${!D}",
    "D=; " + _GIT + "${!D}",
    "D=' C'; " + _GIT + "${!D}",
    # Single quotes.
    "D=C; " + _GIT + "'${!D}'",
    # The value runs no bypass.
    "D=C; C='git -C ../rc commit -x'; ${!D}",
    "D=F; F=-x; git -C ../rc commit ${!D}",
    # A prefix list.
    "D=C; " + _GIT + "echo ${!D*}",
    "D=F; F=-n; r=$(git -C ../rc commit '${!D}')",
    "D=F; F=-x; r=$(git -C ../rc commit ${!D})",
]
# Over-counts (fail closed): the walk's names are case-folded and
# `${C}x` was counted before this row.
OVER_COUNTS = [
    "D=c; " + _GIT + "${!D}",
    "D=C; " + _GIT + "${!D}x",
]
# Git Bash runs the commit in rc; an operator form stays unread.
STILL_MISSED = [
    "D=C; " + _GIT + "${!D:-x}",
    "D=C; " + _GIT + "${!D/x/y}",
    # A position names the variable (filed as S144-Q-413).
    _GIT + "f(){ ${!1}; }; f C",
]


def _repos(tmp_path):
    for name in ("rc", "other", "caller"):
        (tmp_path / name / ".git").mkdir(parents=True, exist_ok=True)
    caller = (tmp_path / "caller").as_posix()
    return caller, gate._git_common_dir((tmp_path / "rc").as_posix())


def _names(targets):
    return [None if t is None else Path(t).name for t in targets]


def _old(func, *args, **kwargs):
    """FUNC under _INDIRECT_EXPAND False: the gate's answer before this
    row (the gate's memo lives for one top-level call, so the mode
    reaches the whole walk)."""
    token = gate._INDIRECT_EXPAND.set(False)
    try:
        return func(*args, **kwargs)
    finally:
        gate._INDIRECT_EXPAND.reset(token)


@pytest.mark.parametrize("shape", NOW_AT_RC)
def test_an_indirect_expansion_counts_at_rc(shape, tmp_path):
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


@pytest.mark.parametrize("shape", NO_BYPASS)
def test_no_bypass(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is False
    assert gate._bypass_targets(shape, caller) == []
    assert gate._bypass_hits_rc(shape, caller, rc_common) is False


@pytest.mark.parametrize("shape", OVER_COUNTS)
def test_over_counts_fail_closed(shape, tmp_path):
    caller, _rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is True
    assert _names(gate._bypass_targets(shape, caller)) == ["rc"]


@pytest.mark.parametrize("shape", STILL_MISSED)
def test_an_operator_form_is_still_unread(shape, tmp_path):
    caller, _rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is False
    assert gate._bypass_targets(shape, caller) == []


@pytest.mark.parametrize(
    "shape", NOW_AT_RC + NO_BYPASS + OVER_COUNTS + STILL_MISSED)
def test_the_old_answer_is_a_prefix(shape, tmp_path):
    caller, _rc_common = _repos(tmp_path)
    old = _old(gate._bypass_targets, shape, caller)
    new = gate._bypass_targets(shape, caller)
    assert new[:len(old)] == old
    assert _old(gate._has_bypass, shape) <= gate._has_bypass(shape)


@pytest.mark.parametrize(("text", "variables", "expected"), [
    ("${!D}", {"d": "c", "c": "git"}, "git"),
    ("x${!D}y", {"d": "f", "f": "-n"}, "x-ny"),
    ("${!D} $D", {"d": "c", "c": "git"}, "git c"),
    # Read once: the value is not expanded again.
    ("${!D}", {"d": "c", "c": "$X", "x": "git"}, "$X"),
    ("'${!D}'", {"d": "c", "c": "git"}, "'${!D}'"),
    ("${!D}", {"d": "1"}, gate._UNSET),
    ("${!D}", {"d": "c:-x"}, gate._UNSET),
    ("${!D}", {"d": ""}, gate._UNSET),
    ("${!D}", {}, gate._UNSET),
    ("${!D}", {"d": "c"}, gate._UNSET),
    ("${!D*}", {"d": "c", "c": "git"}, "${!D*}"),
    ("${!D:-x}", {"d": "c", "c": "git"}, "${!D:-x}"),
])
def test_expand_reads_an_indirect_reference(text, variables, expected):
    assert gate._expand(text, variables) == expected


def test_expand_reads_a_reference_as_its_target_name():
    variables = {"c": "git"}
    gate._nameref_set(variables, "d", "e")
    gate._nameref_set(variables, "e", "c")
    assert gate._expand("${!D}", variables) == "c"
    gate._nameref_set(variables, "e", "d")
    assert gate._expand("${!D}", variables) == gate._UNSET


def test_expand_reads_a_value_through_its_reference():
    variables = {"d": "c", "g": "git"}
    gate._nameref_set(variables, "c", "g")
    assert gate._expand("${!D}", variables) == "git"


def test_held_text_reads_an_indirect_reference():
    assert gate._held_text("${!D} -C x", {"d": "g", "g": "git"}) == "git -C x"
    assert _old(gate._held_text, "${!D}", {"d": "g", "g": "git"}) == "${!D}"


def test_the_mode_off_reads_none():
    assert _old(gate._expand, "${!D}", {"d": "c", "c": "git"}) == "${!D}"
    assert _old(lambda: gate._var_use().search("${!D}")) is None
    assert gate._var_use().search("${!D}") is not None


def test_the_hint_names_only_an_indirect_reference():
    assert gate._indirect_hint("D=C; ${!D}")
    assert gate._indirect_hint("git commit ${!D}")
    assert not gate._indirect_hint("C=git; $C; ${C}")
    assert not gate._indirect_hint("echo ${!D*}")
    assert not gate._indirect_hint("echo ${!D:-x}")


def test_a_substitution_body_reads_an_indirect_name():
    seed = (("d", "f"), ("f", "-n"))
    body = "git -C ../rc commit ${!D}"
    assert gate._body_reads_seed(body, seed) is True
    assert _old(gate._body_reads_seed, body, seed) is False
    assert gate._body_reads_seed("git commit '${!D}'", seed) is False
    assert gate._body_reads_seed("git commit ${!E}", seed) is False


def test_the_memo_key_reads_the_mode():
    shape = NOW_AT_RC[0]
    assert gate._has_bypass(shape) is True
    assert _old(gate._has_bypass, shape) is False


def test_the_outer_dispatch_reads_the_new_layer(monkeypatch):
    shape = NOW_AT_RC[0]
    assert gate._has_bypass_outer(shape) is True
    assert _old(gate._has_bypass_outer, shape) is False
    calls = []
    real = gate._has_bypass_indirect

    def spy(*args, **kwargs):
        calls.append(args[0])
        return real(*args, **kwargs)
    monkeypatch.setattr(gate, "_has_bypass_indirect", spy)
    assert gate._has_bypass_outer(shape) is True
    assert gate._has_bypass(shape) is True
    assert calls == [shape, shape]


def test_the_layer_walks_without_the_reading_first(monkeypatch):
    modes = []
    real = gate._has_bypass_indirect_walk

    def spy(command, **kwargs):
        modes.append(gate._INDIRECT_EXPAND.get())
        return real(command, **kwargs)
    monkeypatch.setattr(gate, "_has_bypass_indirect_walk", spy)
    assert gate._memo_scope(functools.partial(
        gate._has_bypass_indirect, extra=True, expand=True,
        late=True), NOW_AT_RC[0]) is True
    assert modes == [False, True]
    modes.clear()
    # An unhinted command is walked once, with the mode off.
    assert gate._memo_scope(functools.partial(
        gate._has_bypass_indirect, extra=True, expand=True,
        late=True), "C=x; $C") is False
    assert modes == [False]


def test_the_targets_layer_needs_the_reading_walk_to_count(monkeypatch):
    """A reading that only drops a count must not add its targets."""
    def inner(command, cwd):
        return ["new"] if gate._INDIRECT_EXPAND.get() is True else ["old"]

    monkeypatch.setattr(gate, "_bypass_targets_call_words", inner)
    shape = NOW_AT_RC[0]
    monkeypatch.setattr(gate, "_has_bypass_indirect_walk",
                        lambda command, **kwargs: False)
    assert gate._bypass_targets_indirect(shape, ".") == ["old"]
    monkeypatch.setattr(gate, "_has_bypass_indirect_walk",
                        lambda command, **kwargs: True)
    assert gate._bypass_targets_indirect(shape, ".") == ["old", "new"]
    assert _old(gate._bypass_targets_indirect, shape, ".") == ["old"]
    # Not hinted, or a base that cannot place: the base alone.
    assert gate._bypass_targets_indirect("C=x; $C", ".") == ["old"]
    monkeypatch.setattr(gate, "_bypass_targets_call_words",
                        lambda command, cwd: [None])
    assert gate._bypass_targets_indirect(shape, ".") == [None]
