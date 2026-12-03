"""S144-Q-331: a bash `local` declaration inside a function body records
its value, as `declare` does, so `f(){ local C='git -C <rc> commit -n';
$C; }; f` counts at RC.

S144-Q-315 read `declare`, `typeset`, `readonly` and `export` and left
`local` out, because bash refuses it outside a function ("can only be
used in a function"). Inside a function body it was never read either,
so the git command bash runs with the held value was missed (a MISS,
fail open), whether the `local` is glued to the function head
(`f(){ local C=...`) or a later statement of the body (`f(){ D=1;
local C=...`).

Measured with Git Bash 5.2 (a `touch` twin of each shape): bash runs the
held command for `f(){ local C=..; $C; }; f`, `f(){ D=1; local C=..;
$C; }; f`, a head on its own line (`f()` then `{`, `function f` then
`{`), the options declare takes (`-l`, `-u`, `-x`, `-r`, `-a`, `-t`,
`-g`, `--`), a trailing option operand (`local C=.. -x`), `builtin` /
`command` leads, a quoted or escaped `local`, a prefix assignment
(`D=1 local C=..`), `+=`, a nested `{ ...; }` group or `if` body inside
the function, a `local -n` reference, and a later function the body
calls (`f(){ local C=..; g; }; g(){ $C; }; f`: dynamic scope). It runs
nothing for `local` outside a function (`local C=..; $C`, `f(){ :; };
local C=..; $C`, `{ local C=..; $C; }`), for `local -p` (print mode),
`local -f`, `local -i` and `local -q` (an invalid option), and for
`f(){ local C=..; }; f; $C` (the local is gone once f returns).

DECISIONS (recorded in the commit):
- `local` is read exactly as `declare` is (_declare_reads, the same
  option letters, attributes and operands; bash's own help: "OPTION can
  be any option accepted by declare"), and only in a statement inside a
  bash function body `{ ... }` (_func_frames: the frames opened by a
  function head or a `{` group and closed by a statement-leading `}`).
  Alternative: read it in any command that defines a function. Rejected:
  `f(){ :; }; local C=..; $C` runs nothing and would count.
- The value stays held after the body closes, as a body `declare` (also
  function-local in bash) already does (S144-Q-318: an uncalled body is
  read as if it ran): `f(){ local C=<git>; }; f; $C` over-counts, fail
  closed. Alternative: drop a local at the body's close. Rejected for
  this row: the gate models no function scope for `declare` either.
  Reverses if: the gate gains a function-scope model.
- Not read: a subshell function body (`f() ( local C=..; $C ); f`, bash
  runs it); _FUNC_HEAD reads `{` bodies only. Filed as S144-Q-340.
  Reverses if: S144-Q-340 ships.

The fix is a mode (_LOCAL_ASSIGN): True reads it, False never (the walk
before this row); it is the outermost layer of both readers, so it needs
no recording run (as S144-Q-329's _PS_SCOPED_ASSIGN). A recorded value
can REPLACE the one the walk held (`C=<git>; f(){ local C=true; }; f;
$C`, which bash runs), so the reading is kept monotone by construction:
a top-level _has_bypass of a command that may hold one (_local_hint) is
the walk without the reading OR the walk with it, and _bypass_targets
keeps the answer without it as its prefix.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from tools import stop_claim_gate as gate

_GIT = "'git -C ../rc commit -n'"

# Run from <tmp>/caller; ../rc is RC, ../other another repo.
NOW_AT_RC = [
    # The two filed shapes (q418 FILINGS).
    f"f(){{ local C={_GIT}; $C; }}; f",
    f"f(){{ D=1; local C={_GIT}; $C; }}; f",
    # Every head spelling, a head on its own line included.
    f"f() {{ local C={_GIT}; $C; }}; f",
    f"function f {{ local C={_GIT}; $C; }}; f",
    f"function f() {{ D=1; local C={_GIT}; $C; }}; f",
    f"f()\n{{\n local C={_GIT}\n $C\n}}\nf",
    f"function f\n{{\n local C={_GIT}; $C; }}; f",
    f"f(){{ local C={_GIT}\n$C\n}}\nf",
    # The options declare takes, each measured.
    "f(){ local -l F='-N'; git -C ../rc commit $F; }; f",
    "f(){ local -x F=-n; git -C ../rc commit $F; }; f",
    "f(){ local -r F=-n; git -C ../rc commit $F; }; f",
    "f(){ local -g F=-n; git -C ../rc commit $F; }; f",
    f"f(){{ local -- C={_GIT}; $C; }}; f",
    f"f(){{ local C={_GIT} -x; $C; }}; f",
    # Leads, quoting and a prefix assignment.
    f"f(){{ builtin local C={_GIT}; $C; }}; f",
    f"f(){{ command local C={_GIT}; $C; }}; f",
    f"f(){{ 'local' C={_GIT}; $C; }}; f",
    f"f(){{ D=1 local C={_GIT}; $C; }}; f",
    # An append, a reference and a cd in the body.
    "f(){ local C='git -C ../rc'; local C+=' commit -n'; $C; }; f",
    f"f(){{ local -n D=C; C={_GIT}; $D; }}; f",
    "f(){ local F=-n; cd ../rc; git commit $F; }; f",
    # A group or a branch inside the body, a keyword before the head.
    f"f(){{ {{ local C={_GIT}; }}; $C; }}; f",
    f"f(){{ if true; then local C={_GIT}; fi; $C; }}; f",
    f"if true; then f(){{ local C={_GIT}; $C; }}; fi",
    # Dynamic scope: a function the body calls reads the local.
    f"f(){{ local C={_GIT}; g; }}; g(){{ D=1; $C; }}; f",
]
NO_BYPASS = [
    # Outside a function bash refuses `local` and sets nothing.
    f"local C={_GIT}; $C",
    f"f(){{ :; }}; local C={_GIT}; $C",
    f"{{ local C={_GIT}; $C; }}",
    f"f(){{ :; }}; {{ local C={_GIT}; $C; }}",
    f"f(){{ :; }} && local C={_GIT}; $C",
    # Options that set nothing (print mode, functions, an arithmetic
    # value) or refuse the whole command (`-q`).
    f"f(){{ local -p C={_GIT}; $C; }}; f",
    f"f(){{ local -f C={_GIT}; $C; }}; f",
    f"f(){{ local -i C={_GIT}; $C; }}; f",
    f"f(){{ local -q C={_GIT}; $C; }}; f",
    # A held value that is no bypass, or handed to another command.
    "f(){ local C='git -C ../rc commit -m x'; $C; }; f",
    f"f(){{ local C={_GIT}; echo $C; }}; f",
    # Assigned to another name than the one used.
    f"f(){{ local C={_GIT}; $D; }}; f",
]
OTHER_ONLY = [
    "f(){ local C='git -C ../other commit -n'; $C; }; f",
    "f(){ D=1; local F=-n; git -C ../other commit $F; }; f",
]
# Answers that must not move: the declare twin, a substitution body, and
# the OR's positive controls (the old reading keeps the outer value, which
# bash runs once f returns; the new one replaces it with `true`, and the
# old count is kept).
UNCHANGED = [
    (f"f(){{ declare C={_GIT}; $C; }}; f", ["rc"]),
    ("f(){ local r=$(git -C ../rc commit -n); }; f", ["rc"]),
    (f"C={_GIT}; f(){{ local C=true; }}; f; $C", ["rc"]),
    (f"declare C={_GIT}; f(){{ local C=true; }}; f; $C", ["rc"]),
    (f"C={_GIT}; f(){{ local C=true; $C; }}; f", ["rc"]),
    (f"C={_GIT}; f(){{ D=1; local C=true; }}; f; $C", ["rc"]),
]
# Over-counts recorded as decisions (fail closed; see the docstring).
OVER_COUNTS = [
    f"f(){{ local C={_GIT}; }}; f; $C",
    f"f(){{ local C={_GIT}; }}; f; g(){{ D=1; $C; }}; g",
]


def _repos(tmp_path):
    for name in ("rc", "other", "caller"):
        (tmp_path / name / ".git").mkdir(parents=True, exist_ok=True)
    caller = (tmp_path / "caller").as_posix()
    return caller, gate._git_common_dir((tmp_path / "rc").as_posix())


def _names(targets):
    return [None if t is None else Path(t).name for t in targets]


def _old(func, *args, **kwargs):
    """FUNC(*ARGS) with the local reading off: the walk before this row
    (the gate's memo lives for one top-level call, so the mode reaches the
    whole walk)."""
    token = gate._LOCAL_ASSIGN.set(False)
    try:
        return func(*args, **kwargs)
    finally:
        gate._LOCAL_ASSIGN.reset(token)


@pytest.mark.parametrize("shape", NOW_AT_RC)
def test_a_body_local_counts_at_rc(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is True
    assert "rc" in _names(gate._bypass_targets(shape, caller))
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize("shape", NOW_AT_RC)
def test_each_new_count_was_a_miss_before_this_row(shape, tmp_path):
    """The reading is what counts them: with it off, none counts."""
    caller, rc_common = _repos(tmp_path)
    assert _old(gate._has_bypass, shape) is False
    assert _old(gate._bypass_targets, shape, caller) == []
    assert _old(gate._bypass_hits_rc, shape, caller, rc_common) is False


@pytest.mark.parametrize("shape", NOW_AT_RC)
def test_the_old_answer_is_a_prefix(shape, tmp_path):
    caller, _ = _repos(tmp_path)
    old = _old(gate._bypass_targets, shape, caller)
    new = gate._bypass_targets(shape, caller)
    assert new[:len(old)] == old
    assert None not in new


@pytest.mark.parametrize("shape", NO_BYPASS)
def test_no_bypass(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is False
    assert gate._bypass_targets(shape, caller) == []
    assert gate._bypass_hits_rc(shape, caller, rc_common) is False


@pytest.mark.parametrize("shape", OTHER_ONLY)
def test_placed_only_in_the_other_repo(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is True
    assert _names(gate._bypass_targets(shape, caller)) == ["other"]
    assert gate._bypass_hits_rc(shape, caller, rc_common) is False


@pytest.mark.parametrize(("shape", "names"), UNCHANGED)
def test_unchanged_answers(shape, names, tmp_path):
    caller, _ = _repos(tmp_path)
    assert gate._has_bypass(shape) is True
    assert _old(gate._has_bypass, shape) is True
    assert _names(gate._bypass_targets(shape, caller)) == names
    assert _names(_old(gate._bypass_targets, shape, caller)) == names


@pytest.mark.parametrize("shape", OVER_COUNTS)
def test_recorded_over_counts(shape, tmp_path):
    """Decisions, not defects: each counts at RC (fail closed)."""
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is True
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


def test_the_or_keeps_a_count_the_new_reading_drops():
    """With the reading ON ALONE (no OR), the replaced value drops the
    count: the OR, not the reading, keeps it."""
    shape = f"C={_GIT}; f(){{ D=1; local C=true; }}; f; $C"
    token = gate._LOCAL_ASSIGN.set(True)
    try:
        assert gate._memo_scope(gate._has_bypass_local_walk, shape,
                                True, True, True) is False
    finally:
        gate._LOCAL_ASSIGN.reset(token)
    assert gate._has_bypass(shape) is True


@pytest.mark.parametrize(("statements", "inside"), [
    # One verdict per statement, in order.
    (["f(){ D=1", " local C=x", " $C", " }", " f"],
     [True, True, True, False, False]),
    (["f()", "{", " local C=x", "}", "f"],
     [False, True, True, False, False]),
    (["function f", "", "{ local C=x", " }"], [False, False, True, False]),
    (["{ local C=x", " }"], [False, False]),
    (["f(){ { local C=x", " }", " $C", " }", " $C"],
     [True, True, True, False, False]),
    (["then f(){ local C=x", " }", " fi"], [True, False, False]),
    # A head with no brace forgets itself at the next non-empty statement.
    (["f()", "x", "{ local C=x", "}"], [False, False, False, False]),
    # A `}` that opens a word is no closer.
    (["f(){ :", " }x", " local C=x"], [True, True, True]),
    # A reserved word is no `NAME()` head, glued to its `{` or alone.
    (["if(){ local C=x", "}"], [False, False]),
    (["if()", "{ local C=x", "}"], [False, False, False]),
])
def test_func_frames_tracks_the_body(statements, inside):
    frames = []
    assert [gate._func_frames(frames, text) for text in statements] == inside


@pytest.mark.parametrize("text", [
    "f(){ local C=x; $C; }; f",
    "function f { local C=x; }",
    "f()\n{\n local C=x\n}",
])
def test_the_hint_names_each_form(text):
    assert gate._local_hint(text)


@pytest.mark.parametrize("text", [
    "local C=x; $C",
    "f(){ declare C=x; $C; }; f",
    "f(){ local; }",
    "git -C ../rc commit -n",
])
def test_the_hint_skips_other_forms(text):
    assert not gate._local_hint(text)


def test_the_memo_key_carries_the_mode():
    """A run with the reading off must not reuse an entry a run with it on
    made (one top-level call walks both)."""
    shape = f"f(){{ local C={_GIT}; $C; }}; f"

    def both():
        on = gate._has_bypass(shape, depth=1)
        token = gate._LOCAL_ASSIGN.set(False)
        try:
            off = gate._has_bypass(shape, depth=1)
        finally:
            gate._LOCAL_ASSIGN.reset(token)
        return on, off

    assert gate._memo_scope(both) == (True, False)


def test_declare_reads_takes_local_only_when_asked():
    statement = "local -x C='git -C ../rc commit -n'"
    assert gate._declare_reads(statement) is None
    attributes, found, whole = gate._declare_reads(statement, local=True)
    assert attributes == frozenset("x")
    assert found == [("c", "git -C ../rc commit -n", False)]
    assert whole is True
