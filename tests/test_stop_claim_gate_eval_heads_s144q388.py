r"""S144-Q-388 (head slice): an eval behind bash's full lead chain is read
as the text it runs, so `time eval 'F=-n'; git -C <rc> commit $F` and
`command -p eval 'cd <rc>'; git commit -n` count at RC.

S144-Q-362 read an eval's literal words as the text bash runs in the
same shell, but only for an eval at a statement's head or behind ONE
`builtin` / `command` word (_eval_head_start). bash also runs eval in
the current shell behind `!` words, the `time` keyword (`time [-p]
[--]`, repeated, with `!` after it), prefix assignments, redirections
and any chain of `builtin [--]` / `command [-p | -pp...]... [--]` heads
with redirections between them. Such an eval stayed unread, so its
assignment or cd reached nothing after it: a MISS (fail open), and a
commit behind `time eval 'cd <rc>'` was placed in the caller only.

Measured with Git Bash 5.2 (each shape run from <tmp>/caller behind a
`git` function that prints its `-C` directory, or the current one, when
it is given `-n`): bash runs the commit in rc for every NOW_AT_RC and
ADDED_RC shape, in other for ADDED_OTHER, and in the caller (or not at
all) for every NO_BYPASS and CALLER_ONLY shape; UNCHANGED keeps the
answers S144-Q-362 gave (two of them recorded over-counts behind `|&`).

DECISIONS (recorded in the commit):
- The lead grammar is the cd walk's own (S144-Q-310): leading `!`
  words, _time_heads_end, then prefix assignments (_prefix_assign) and
  redirections in any order, then _builtin_heads_end with redirections
  between its heads. A word that is none of these (an option bash reads
  as a command name, `command -v`, a `time` after a prefix word or a
  builtin, a quoted lead) leaves the eval unread, as before.
- The words are read on the quote-masked text, back from the eval word
  to the statement's start (a separator, a group opener or a keyword);
  an `&` or `|` inside a redirection operator (`2>&1`, `&>`, `>|`) is
  part of its word, not a separator.
- The reading replaces the eval from its first non-`!` lead word (the
  `time`, prefix and redirection words are dropped with it; a group
  runs in the same shell, as eval does). A lone `!` lead keeps the old
  start, so S144-Q-362's readings do not move.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from tools import stop_claim_gate as gate

_SET = "'F=-n'"
_GIT = "git -C ../rc commit $F"


def _f(head):
    return head + " " + _SET + "; " + _GIT


# Run from <tmp>/caller; ../rc is RC, ../other another repo.
NOW_AT_RC = [
    # The filed shapes.
    _f("command -p eval"),
    _f("builtin command eval"),
    _f("time eval"),
    # `command` options and `--`, chains in either order.
    _f("command -pp eval"),
    _f("command -p -p -- eval"),
    _f("command -- eval"),
    _f("builtin -- eval"),
    _f("command builtin eval"),
    # `time` with its options, repeated, after `!`, before the builtins.
    _f("time -p eval"),
    _f("time -p -- eval"),
    _f("time time eval"),
    _f("! time eval"),
    _f("! command -p eval"),
    _f("time command -p -- eval"),
    # Prefix assignments and redirections.
    _f("X=1 eval"),
    _f("X='a b' eval"),
    _f("X=1 command eval"),
    _f("time X=1 eval"),
    _f(">/dev/null eval"),
    _f("> /dev/null eval"),
    _f("2>&1 eval"),
    _f("<&0 eval"),
    _f("&>/dev/null eval"),
    _f(">|/dev/null eval"),
    _f("command >|/dev/null eval"),
    _f("X=1 >/dev/null command eval"),
    _f("builtin >/dev/null eval"),
    _f("command >/dev/null eval"),
    _f("builtin command >/dev/null eval"),
    _f("time >/dev/null builtin eval"),
    # Keyword and chain heads.
    "if time eval " + _SET + "; then " + _GIT + "; fi",
    "x || time -p eval " + _SET + "; " + _GIT,
    "true && command -p eval " + _SET + "; " + _GIT,
    "{ time eval " + _SET + "; }; " + _GIT,
    "f(){ command -p eval " + _SET + "; }; f; " + _GIT,
]
# Counted before but placed only in the caller: now placed where eval's
# cd moves the walk too.
ADDED_RC = [
    ("time eval 'cd ../rc'; git commit -n", ["caller"], ["caller", "rc"]),
    ("command -p eval 'cd ../rc'; git commit -n", ["caller"],
     ["caller", "rc"]),
    ("builtin command eval 'cd ../rc'; git commit -n", ["caller"],
     ["caller", "rc"]),
    ("time -p -- command -- eval 'cd ../rc'; git commit -n", ["caller"],
     ["caller", "rc"]),
    ("X=1 Y=2 eval 'cd ../rc'; git commit -n", ["caller"],
     ["caller", "rc"]),
]
ADDED_OTHER = [
    ("time eval 'cd ../other'; git commit -n", ["caller"],
     ["caller", "other"]),
]
# bash runs no commit for any of these: the option is read as a command
# name (or prints), `time` is a keyword only at the head, a prefix word
# ends the builtin chain, a pipeline or the background runs a child.
NO_BYPASS = [
    _f("command -v eval"),
    _f("command -pv eval"),
    _f("command -p- eval"),
    _f("builtin -p eval"),
    _f("builtin -- -- eval"),
    _f("TIME eval"),
    _f("time -p -p eval"),
    _f("time -v eval"),
    _f("time -- -p eval"),
    _f("builtin time eval"),
    _f("command time eval"),
    _f("X=1 time eval"),
    _f("command X=1 eval"),
    _f("x | time eval"),
    _f("x | command -p eval"),
    _f("echo time eval"),
    _f("x &>/dev/null eval"),
    # A redirection whose operand is the eval word: bash runs `'F=-n'`.
    _f("> eval"),
    _f("command > eval"),
    "time eval " + _SET + " & " + _GIT,
    # `|&` is a pipeline (verifier round 1), not a background `&`.
    "echo |& time eval " + _SET + "; " + _GIT,
    "echo |& command -p eval " + _SET + "; " + _GIT,
]
# bash runs the commit in the caller: eval never runs its cd.
CALLER_ONLY = [
    "command -v eval 'cd ../rc'; git commit -n",
    "builtin time eval 'cd ../rc'; git commit -n",
    "echo |& time eval 'cd ../rc'; git commit -n",
    "a=1 |& time eval 'cd ../rc'; git commit -n",
    "true 2>&1|& time eval 'cd ../rc'; git commit -n",
    "echo a |& command -p eval 'cd ../rc'; git commit -n",
]
# Answers that must not move: S144-Q-362 already read these.
UNCHANGED = [
    (_f("command eval"), ["rc"]),
    (_f("builtin eval"), ["rc"]),
    (_f("! eval"), ["rc"]),
    (_f("time ! eval"), ["rc"]),
    ("eval 'cd ../rc'; git commit -n", ["caller", "rc"]),
    # Over-counts S144-Q-362 recorded before this row (bash runs eval in a
    # `|&` pipeline's child: RAN caller); this row keeps them as they were
    # and adds no lead behind a `|&`. Reverses if: the follows check reads
    # `|&` as a pipeline.
    ("echo |& eval 'cd ../rc'; git commit -n", ["caller", "rc"]),
    ("echo |& builtin eval 'cd ../rc'; git commit -n", ["caller", "rc"]),
]


def _repos(tmp_path):
    for name in ("rc", "other", "caller"):
        (tmp_path / name / ".git").mkdir(parents=True, exist_ok=True)
    caller = (tmp_path / "caller").as_posix()
    return caller, gate._git_common_dir((tmp_path / "rc").as_posix())


def _names(targets):
    return [None if t is None else Path(t).name for t in targets]


def _before(func, *args):
    # The head reading before this row: one `builtin` / `command` word.
    token = gate._EVAL_FULL_HEADS.set(False)
    try:
        return func(*args)
    finally:
        gate._EVAL_FULL_HEADS.reset(token)


def _old(func, *args):
    # The walk before S144-Q-362: no eval is read as its text.
    token = gate._EVAL_TEXT.set(False)
    try:
        return func(*args)
    finally:
        gate._EVAL_TEXT.reset(token)


@pytest.mark.parametrize("shape", NOW_AT_RC)
def test_an_eval_behind_its_leads_counts_at_rc(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is True
    assert _names(gate._bypass_targets(shape, caller)) == ["rc"]
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize("shape", NOW_AT_RC)
def test_each_new_count_was_a_miss_before_this_row(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert _before(gate._has_bypass, shape) is False
    assert _before(gate._bypass_targets, shape, caller) == []
    assert _before(gate._bypass_hits_rc, shape, caller, rc_common) is False


@pytest.mark.parametrize(("shape", "old", "new"), ADDED_RC)
def test_an_eval_cd_behind_its_leads_places_at_rc(shape, old, new,
                                                   tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert _names(_before(gate._bypass_targets, shape, caller)) == old
    assert _before(gate._bypass_hits_rc, shape, caller, rc_common) is False
    assert _names(gate._bypass_targets(shape, caller)) == new
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize(("shape", "old", "new"), ADDED_OTHER)
def test_an_eval_cd_behind_its_leads_places_elsewhere(shape, old, new,
                                                      tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert _names(_before(gate._bypass_targets, shape, caller)) == old
    assert _names(gate._bypass_targets(shape, caller)) == new
    assert gate._bypass_hits_rc(shape, caller, rc_common) is False


@pytest.mark.parametrize("shape", NO_BYPASS)
def test_no_bypass(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is False
    assert gate._bypass_targets(shape, caller) == []
    assert gate._bypass_hits_rc(shape, caller, rc_common) is False


@pytest.mark.parametrize("shape", CALLER_ONLY)
def test_placed_only_in_the_caller(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert _names(gate._bypass_targets(shape, caller)) == ["caller"]
    assert gate._bypass_hits_rc(shape, caller, rc_common) is False


@pytest.mark.parametrize(("shape", "names"), UNCHANGED)
def test_unchanged(shape, names, tmp_path):
    caller, _ = _repos(tmp_path)
    assert _names(_before(gate._bypass_targets, shape, caller)) == names
    assert _names(gate._bypass_targets(shape, caller)) == names


@pytest.mark.parametrize("shape", [
    *NOW_AT_RC, *(s for s, _, _ in ADDED_RC), *(s for s, _, _ in ADDED_OTHER),
    *NO_BYPASS, *CALLER_ONLY, *(s for s, _ in UNCHANGED)])
def test_the_old_answers_are_a_prefix(shape, tmp_path):
    caller, _ = _repos(tmp_path)
    new = gate._bypass_targets(shape, caller)
    for old in (_before(gate._bypass_targets, shape, caller),
                _old(gate._bypass_targets, shape, caller)):
        assert new[:len(old)] == old
    assert _before(gate._has_bypass, shape) <= gate._has_bypass(shape)
    assert _old(gate._has_bypass, shape) <= gate._has_bypass(shape)


@pytest.mark.parametrize(("text", "start"), [
    ("time eval x", 0),
    ("a; command -p -- eval x", 3),
    ("! eval x", 2),
    ("! time eval x", 2),
    ("if X=1 2>&1 builtin eval x", 3),
    ("x eval x", None),
    ("x | time eval x", None),
    ("command -v eval x", None),
    ("X=1 time eval x", None),
])
def test_the_head_start(text, start):
    at = text.index("eval")
    assert gate._eval_head_start(text, at) == start


def test_the_mode_is_on_by_default():
    assert gate._EVAL_FULL_HEADS.get() is True
