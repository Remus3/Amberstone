"""S144-Q-287: past BYPASS_NEST_MAX a nested git statement whose own words
carry a bypass fails closed, so `r=$(x=$(x=$(x=$(x=$(git -C <rc> commit
-n)))))` (five levels) is counted, placed None.

_has_bypass walks a launcher script or a substitution body one level
deeper each time, at most BYPASS_NEST_MAX (4) levels; past that only an
EV_BYPASS flag in the raw text (`--no-verify`, `--no-gpg-sign`,
`core.hooksPath=`) failed closed. A `git commit -n` (S144-Q-127's own-words
reading) five levels deep answered [] - an assignment nest, an unclosed
one, an escaped backtick nest (the q385 verifier's depth-5 observation) and
a PowerShell `$(` nest - though bash runs the commit.

The fix (contextvar _NEST_CAP, _capped_bypass): past the cap a script is
also counted when one of its statements, read flat (every substitution
opener and closer, group bracket and backslash a statement break, quote
characters dropped, _nest_flat), is a git statement _git_words_bypass
flags. Such a command cannot be placed, so _bypass_targets APPENDS a None
to the answer before this row (_NEST_CAP recording), which stays its
prefix: _bypass_hits_rc can only gain a count.
"""
from __future__ import annotations

import contextvars
import shlex
from pathlib import Path

import pytest

from tools import stop_claim_gate as gate

G = "git -C ../rc commit -n"
BS = "\\"
BT = "`"


def _assign_nest(depth, body, close=True):
    return "r=" + "$(x=" * (depth - 1) + "$(" + body + (
        ")" * depth if close else "")


def _ps_nest(depth, body):
    return "$r = " + "$($x = " * (depth - 1) + "$(" + body + ")" * depth


def _tick_nest(depth, body):
    """BODY run DEPTH backtick levels deep, escaped as bash needs it."""
    text = body
    for _ in range(depth):
        text = ("echo " + BT + text.replace(BS, BS + BS).replace(BT, BS + BT)
                + BT)
    return text


# Run from <tmp>/caller; ../rc is RC. Bash runs the commit in each.
# Never counted before (_has_bypass False, []); now counted, placed None.
COUNTED_NOW = [
    _assign_nest(5, G),
    _assign_nest(6, G),
    _assign_nest(9, G),
    # Unclosed: the filed shape (bash rejects an unclosed nest, but the
    # gate fails closed on what it cannot read).
    _assign_nest(5, G, close=False),
    _assign_nest(30, G, close=False),
    # The q385 verifier's observation: an escaped backtick nest 5 deep.
    _tick_nest(5, G),
    _tick_nest(6, G),
    _ps_nest(5, G),
    _ps_nest(9, G),
    # A `git am -n`, the own-words reading's other shape.
    _assign_nest(5, "git -C ../rc am -n x.patch"),
    # A git word after an option value ending in git (S144-Q-261 (a)
    # LATE: the predicate reads the first 4 git-named words).
    _tick_nest(5, "sudo -u git git -C ../rc commit -n"),
    _tick_nest(5, "nice -n 5 git -C ../rc commit -n"),
]
# Below the cap nothing changes: still placed at RC by the walk.
PLACED_AS_BEFORE = [
    (_assign_nest(4, G), ["rc"]),
    (_tick_nest(4, G), ["rc"]),
    (_ps_nest(4, G), ["rc"]),
]
# Past the cap with no bypassing git statement: still nothing.
NO_BYPASS = [
    _assign_nest(5, "git -C ../rc status"),
    _assign_nest(9, "git -C ../rc log -n 3"),
    _assign_nest(5, "echo commit -n"),
    # A bare `-n` beside a git word is not counted blind.
    _assign_nest(5, "git -C ../rc status; echo -n x"),
    _assign_nest(5, "git -C ../rc commit -m done"),
    _tick_nest(6, "git -C ../rc status"),
]
# Decided over-count: read flat, a quoted git command five levels deep is
# a statement (quotes dropped), so it fails closed though bash prints it.
DECIDED_OVERCOUNT = [
    _assign_nest(5, "echo '" + G + "'"),
]
# Already counted before this row, each answer measured on the base:
# unchanged (the layer appends only to an answer with no None).
UNCHANGED = [
    # An EV_BYPASS flag past the cap (each assignment statement is placed
    # at the caller as a flagged statement, the deep one None).
    (_assign_nest(5, "git -C ../rc push --no-verify"),
     ["caller", None, "caller", "caller", "caller", "caller"]),
    # A quoted flag (S144-Q-127's fail-closed None).
    (_assign_nest(5, "git -C ../rc push '--no-verify'"), [None]),
    # Behind a statement break in the deepest body (the split walk).
    (_assign_nest(5, "true; " + G), [None, "rc"]),
    # A placed statement beside a deep one keeps its answer.
    ("git -C ../other commit -n; " + _assign_nest(5, G), ["other", None]),
    ("git -C ../other commit -n; " + _assign_nest(4, G), ["other", "rc"]),
]


def _repos(tmp_path):
    for name in ("rc", "other", "caller"):
        (tmp_path / name / ".git").mkdir(parents=True, exist_ok=True)
    caller = (tmp_path / "caller").as_posix()
    return caller, gate._git_common_dir((tmp_path / "rc").as_posix())


def _names(targets):
    return [None if t is None else Path(t).name for t in targets]


def _old(func, *args, **kwargs):
    """FUNC(*ARGS) with the nest-cap reading off: the walk before this row
    (on the base, where _NEST_CAP does not exist, the walk as is)."""
    def run():
        mode = getattr(gate, "_NEST_CAP", None)
        if mode is not None:
            mode.set(False)
        return func(*args, **kwargs)
    return contextvars.copy_context().run(run)


@pytest.mark.parametrize("shape", COUNTED_NOW)
def test_a_bypass_past_the_nest_cap_fails_closed(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert _old(gate._has_bypass, shape) is False
    assert _old(gate._bypass_targets, shape, caller) == []
    assert _old(gate._bypass_hits_rc, shape, caller, rc_common) is False
    assert gate._has_bypass(shape) is True
    assert gate._bypass_targets(shape, caller) == [None]
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize(("shape", "names"), PLACED_AS_BEFORE)
def test_below_the_cap_the_walk_places_it(shape, names, tmp_path):
    caller, _rc = _repos(tmp_path)
    assert _names(_old(gate._bypass_targets, shape, caller)) == names
    assert _names(gate._bypass_targets(shape, caller)) == names


@pytest.mark.parametrize("shape", NO_BYPASS)
def test_no_bypass_past_the_cap_stays_uncounted(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is False
    assert gate._bypass_targets(shape, caller) == []
    assert gate._bypass_hits_rc(shape, caller, rc_common) is False


@pytest.mark.parametrize("shape", DECIDED_OVERCOUNT)
def test_a_quoted_deep_command_is_the_decided_overcount(shape, tmp_path):
    caller, _rc = _repos(tmp_path)
    assert _old(gate._has_bypass, shape) is False
    assert gate._bypass_targets(shape, caller) == [None]


@pytest.mark.parametrize(("shape", "names"), UNCHANGED)
def test_an_answer_counted_before_is_unchanged(shape, names, tmp_path):
    caller, _rc = _repos(tmp_path)
    assert _names(_old(gate._bypass_targets, shape, caller)) == names
    assert _names(gate._bypass_targets(shape, caller)) == names


def _launcher_nest(depth, body):
    for _ in range(depth):
        body = "bash -c " + shlex.quote(body)
    return body


def test_the_rm698_walk_is_unchanged():
    """EXTRA=False is the RM-698 walk exactly: no own-words reading, also
    for a launcher nest, which that walk does follow past the cap."""
    for shape in COUNTED_NOW:
        assert gate._has_bypass(shape, extra=False) is False
    shape = _launcher_nest(gate.BYPASS_NEST_MAX + 2, "git commit -n -m x")
    assert gate._has_bypass(shape, extra=False) is False
    assert gate._has_bypass(shape) is True


def _inner_stand_in(monkeypatch, answer):
    """_bypass_targets_unescape replaced: it records "cap" in _NEST_CAP's
    list (as a walk that met a capped bypass would) and returns ANSWER."""
    def stand_in(command, cwd):
        mode = gate._NEST_CAP.get()
        if isinstance(mode, list) and "cap" not in mode:
            mode.append("cap")
        return list(answer)

    monkeypatch.setattr(gate, "_bypass_targets_unescape", stand_in)


def test_no_none_is_appended_when_has_bypass_does_not_count(monkeypatch,
                                                            tmp_path):
    """The layer appends only for a command _has_bypass counts, so the two
    can never disagree."""
    caller, _rc = _repos(tmp_path)
    _inner_stand_in(monkeypatch, [])
    assert gate._bypass_targets("git -C ../rc status", caller) == []


def test_a_fail_closed_answer_is_kept_exactly(monkeypatch, tmp_path):
    """An answer that already holds a None counts every statement: kept."""
    caller, _rc = _repos(tmp_path)
    _inner_stand_in(monkeypatch, [None])
    assert gate._bypass_targets(_assign_nest(5, G), caller) == [None]


def test_the_memo_keys_the_nest_cap_mode():
    """One memo scope: the recording answer is never reused for True."""
    shape = _assign_nest(5, G)

    def both():
        token = gate._NEST_CAP.set([])
        try:
            recording = gate._has_bypass(shape)
        finally:
            gate._NEST_CAP.reset(token)
        return recording, gate._has_bypass(shape)

    assert contextvars.copy_context().run(gate._memo_scope, both) == (
        False, True)


@pytest.mark.parametrize("shape", COUNTED_NOW + NO_BYPASS
                         + DECIDED_OVERCOUNT
                         + [s for s, _n in PLACED_AS_BEFORE]
                         + [s for s, _n in UNCHANGED])
def test_the_old_answer_is_a_prefix(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    old = _old(gate._bypass_targets, shape, caller)
    new = gate._bypass_targets(shape, caller)
    assert new[:len(old)] == old
    if _old(gate._bypass_hits_rc, shape, caller, rc_common):
        assert gate._bypass_hits_rc(shape, caller, rc_common)
    if _old(gate._has_bypass, shape):
        assert gate._has_bypass(shape)


def test_a_placed_answer_gains_a_none_for_a_deep_bypass(monkeypatch,
                                                        tmp_path):
    """The layer keeps an answer with no None whole as the prefix and
    appends the None (a stand-in inner answer: on the base every command
    measured with a placed target and a deep bypass already holds one)."""
    caller, _rc = _repos(tmp_path)
    shape = _assign_nest(5, G)
    inner = gate._bypass_targets_unescape

    def stand_in(command, cwd):
        return ["placed", *inner(command, cwd)]

    monkeypatch.setattr(gate, "_bypass_targets_unescape", stand_in)
    assert gate._bypass_targets(shape, caller) == ["placed", None]


def test_nest_flat_breaks_every_opener_and_drops_quotes():
    flat = gate._nest_flat("r=$(x=`a \\`git 'commit' -n\\`` {b})")
    statements = [s.split() for s in gate._statements(flat)]
    assert ["git", "commit", "-n"] in statements


def test_capped_bypass_reads_the_flat_statements():
    assert gate._capped_bypass("x=$(" + G, late=True) is True
    assert gate._capped_bypass("x=$(git status)", late=True) is False
    assert gate._capped_bypass("sudo -u git git commit -n", late=True) is True
    assert gate._capped_bypass("sudo -u git git commit -n",
                               late=False) is False


def test_recording_mode_reads_none_and_records_once():
    seen = []

    def run():
        gate._NEST_CAP.set(seen)
        return (gate._capped_bypass("x=$(" + G, late=True),
                gate._capped_bypass("x=$(" + G, late=True))

    assert contextvars.copy_context().run(run) == (False, False)
    assert seen == ["cap"]


def test_off_mode_reads_none():
    def run():
        gate._NEST_CAP.set(False)
        return gate._capped_bypass("x=$(" + G, late=True)

    assert contextvars.copy_context().run(run) is False


def test_the_answer_before_this_row_is_computed_recording(monkeypatch,
                                                          tmp_path):
    """_bypass_targets computes the inner answer with _NEST_CAP recording,
    and walks with it on only when a capped bypass was seen."""
    caller, _rc = _repos(tmp_path)
    modes = []
    inner = gate._bypass_targets_unescape

    def spy(command, cwd):
        modes.append(gate._NEST_CAP.get())
        return inner(command, cwd)

    monkeypatch.setattr(gate, "_bypass_targets_unescape", spy)
    gate._bypass_targets("git -C ../rc status", caller)
    assert len(modes) == 1 and isinstance(modes[0], list)
