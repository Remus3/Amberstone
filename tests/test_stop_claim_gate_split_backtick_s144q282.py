"""S144-Q-282: a backtick substitution split at a statement break inside it
is walked whole, so `echo `git -C <rc> commit -n; true`` is counted at RC.

_STATEMENT_BREAK splits a command at every `;`, `&&`, `||`, `|`, `&` and
newline outside quotes, inside a backtick span too. So `echo `cd ../rc; git
commit -n` x` read as `echo `cd ../rc` and ` git commit -n` x`, and in each
piece the backtick does not close, which _substitution_spans reads as a
PowerShell escape (S144-Q-270 / S144-Q-274: the twins `"a `$(x)"` and
`b `} until (..)` stay data). S144-Q-283 (a) walks a `$( ... )` split that
way whole (_split_bodies) but left backtick spans out, so _has_bypass
answered False and nothing was counted.

The fix (contextvar _SPLIT_TICKS, read by _split_bodies) walks the body of
a backtick span a statement piece opens and whose closing backtick lies
past the piece, cut at that backtick, from the piece's directory (bash runs
it in a subshell), as a split `$( ... )` body is walked. A backtick is
PowerShell's escape character, so a span is read only when it can only be
a bash substitution (decided): its opener is outside double quotes, at a
word start (the start of the command, or after whitespace or one of
`=;|&(`), and its body opens with a command-word character (a letter,
digit, `_`, `.`, `/`, `~`, or a `$` before a name or `{`). So `"a `$(x)";
"`b"`, `a`$(x); b``, ``$(x); b`` and `b `} until (..); `x`` stay data.
_bypass_targets computes the answer without these bodies first
(_SPLIT_TICKS recording) and keeps it whole as the prefix, appending only
targets it does not name yet, so _bypass_hits_rc can only gain a count.
"""
from __future__ import annotations

import contextvars
import time
from pathlib import Path

import pytest

from tools import stop_claim_gate as gate

# Run from <tmp>/caller; ../rc is RC, ../other another repo.
# Never counted before (_has_bypass False); now counted at RC.
COUNTED_NOW = [
    "echo `git -C ../rc commit -n; true`",
    "echo `cd ../rc; git commit -n` x",
    "echo `true; git -C ../rc commit -n` x",
    "echo `cd ../rc && git commit -n` x",
    "echo `cd ../rc\ngit commit -n` x",
    "r=`cd ../rc; git commit -n`",
    "r=`cd ../rc; git push --no-verify`",
    "echo `pushd ../rc; git commit -n`",
    "x; echo `cd ../rc; git commit -n` x",
    "echo a | (echo `cd ../rc; git commit -n`)",
    # The subshell sees the walk's variables (a seeded walk).
    "F=-n; echo `cd ../rc; git commit $F` x",
    "D=../rc; echo `cd $D; git commit -n` x",
    "G=git; echo `$G -C ../rc commit -n; true`",
    # Nested in a split `$( ... )` body.
    "echo $(true; echo `cd ../rc; git commit -n` x)",
]
# Exact answers with the bodies walked.
EXACT = [
    ("echo `cd ../other; git commit -n` x", ["other"]),
    # The subshell's cd never moves the statements after its close.
    ("r=`cd ../rc; git status`; git commit -n", ["caller"]),
    ("echo `cd ../rc; true` && git commit -n", ["caller"]),
    ("cd ../other; echo `cd ../rc; git commit -n` x", ["rc"]),
    # A split `$( ... )` inside a split backtick body: its own piece already
    # counted it (S144-Q-283 (a)), and the answer is unchanged.
    ("echo `true; echo $(cd ../rc; git commit -n) x`", ["rc"]),
    # Not split (the `;` is inside double quotes): read as before.
    ('echo "`cd ../rc; git commit -n`"', ["rc"]),
    # An unclosed backtick (a bash syntax error) is not walked whole; its
    # piece keeps the answer it had.
    ("echo `cd ../rc; git commit -n x", ["caller"]),
]
# Data in PowerShell (a backtick escapes the next character), or harmless
# in bash: not counted, before or after.
NO_BYPASS = [
    "echo '`cd ../rc; git commit -n`'",
    "echo \\`cd ../rc; git commit -n\\` x",
    "echo `cd ../rc; git status` x",
    "echo x # `cd ../rc; git commit -n`",
    # The PowerShell twins: a quoted opener, a glued opener, an escaped `$`
    # and an escaped `}` at a word start.
    'Write-Host "a`$(git -C ../rc commit -n)"; Write-Host "`b"',
    'Write-Host " `$(git -C ../rc commit -n)"; Write-Host "`b"',
    # PowerShell reads an unknown escape as the character itself, so each of
    # these echoes `git ...` as data; only the quoted / glued rule keeps it.
    'Write-Host " `git -C ../rc commit -n "; Write-Host "`b"',
    "echo a`git -C ../rc commit -n; echo b`",
    "echo a`$(git -C ../rc commit -n); echo b`",
    "echo `$(git -C ../rc commit -n); echo b`",
    "do { a; b `} until (git -C ../rc commit -n); echo `}",
    # A PowerShell assignment statement reads a backtick as its escape.
    '$r = "`$(git -C ../rc commit -n)"; echo `x`',
]


# The decided costs (_split_tick_opens): a body opening with a character
# _TICK_BODY_HEAD does not match is not walked whole, so a cd inside it
# never reaches the commit after it (a bash miss; each measured uncounted
# before and after this row) ...
DECIDED_MISS = [
    "echo `(cd ../rc; git commit -n)`",
    "echo `{ cd ../rc; git commit -n; }` x",
    "echo `! cd ../rc; git commit -n` x",
    "echo ` cd ../rc; git commit -n` x",
]
# ... (a piece reading still counts a git word placed in the piece itself:
# `echo ` git -C ../rc commit -n; true`` was counted before this row) ...
ALREADY_COUNTED = [
    "echo `{ git -C ../rc commit -n; }`",
    "echo `! git -C ../rc commit -n; true`",
    "echo ` git -C ../rc commit -n; true`",
]
# ... and a PowerShell backtick before a letter at a word start (an escape
# there: it only prints) is the filed bash shape, so it is counted.
DECIDED_OVER_COUNT = [
    "Write-Host `git -C ../rc commit -n; true`",
]


def _repos(tmp_path):
    for name in ("rc", "other", "caller"):
        (tmp_path / name / ".git").mkdir(parents=True, exist_ok=True)
    caller = (tmp_path / "caller").as_posix()
    return caller, gate._git_common_dir((tmp_path / "rc").as_posix())


def _names(targets):
    return [None if t is None else Path(t).name for t in targets]


def _old(func, *args, **kwargs):
    """FUNC(*ARGS) with the split backtick bodies off: the walk before this
    row (on the base, where _SPLIT_TICKS does not exist, the walk as is)."""
    def run():
        ticks = getattr(gate, "_SPLIT_TICKS", None)
        if ticks is not None:
            ticks.set(False)
        return func(*args, **kwargs)
    return contextvars.copy_context().run(run)


@pytest.mark.parametrize("shape", COUNTED_NOW)
def test_a_split_backtick_substitution_counts_at_rc(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert _old(gate._bypass_hits_rc, shape, caller, rc_common) is False
    assert gate._has_bypass(shape) is True
    assert "rc" in _names(gate._bypass_targets(shape, caller))
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize(("shape", "names"), EXACT)
def test_exact_answers(shape, names, tmp_path):
    caller, _rc = _repos(tmp_path)
    assert _names(gate._bypass_targets(shape, caller)) == names


@pytest.mark.parametrize("shape", NO_BYPASS)
def test_data_and_harmless_bodies_stay_uncounted(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._bypass_targets(shape, caller) == []
    assert gate._bypass_hits_rc(shape, caller, rc_common) is False


@pytest.mark.parametrize("shape", DECIDED_MISS)
def test_a_body_with_no_command_word_head_is_a_decided_miss(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert _old(gate._bypass_hits_rc, shape, caller, rc_common) is False
    assert gate._bypass_hits_rc(shape, caller, rc_common) is False


@pytest.mark.parametrize("shape", ALREADY_COUNTED)
def test_a_git_word_in_the_piece_itself_was_and_is_counted(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert _old(gate._bypass_hits_rc, shape, caller, rc_common) is True
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize("shape", DECIDED_OVER_COUNT)
def test_a_powershell_letter_escape_at_a_word_start_is_counted(shape,
                                                               tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert _old(gate._bypass_hits_rc, shape, caller, rc_common) is False
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize("shape", COUNTED_NOW + [s for s, _ in EXACT]
                         + NO_BYPASS + DECIDED_MISS + ALREADY_COUNTED
                         + DECIDED_OVER_COUNT)
def test_the_old_answer_is_a_prefix(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    old = _old(gate._bypass_targets, shape, caller)
    new = gate._bypass_targets(shape, caller)
    assert new[:len(old)] == old
    if _old(gate._bypass_hits_rc, shape, caller, rc_common):
        assert gate._bypass_hits_rc(shape, caller, rc_common)
    if _old(gate._has_bypass, shape):
        assert gate._has_bypass(shape)


def test_split_backtick_bodies_are_cut_at_the_closing_backtick():
    raw = "echo `cd ../rc; git commit -n` x; y"
    begin, stop = gate._statement_spans(raw)[0]
    assert raw[begin:stop] == "echo `cd ../rc"
    assert gate._split_bodies(raw, begin, stop) == ["cd ../rc; git commit -n"]
    # A backtick span closed inside its piece is not split: the argument
    # reader already reads it.
    raw = "echo `git commit -n`; y"
    begin, stop = gate._statement_spans(raw)[0]
    assert gate._split_bodies(raw, begin, stop) == []


def test_recording_mode_reads_none_and_records_once():
    raw = "echo `cd ../rc; git commit -n`"
    begin, stop = gate._statement_spans(raw)[0]
    seen = []

    def run():
        gate._SPLIT_TICKS.set(seen)
        return gate._split_bodies(raw, begin, stop)

    assert contextvars.copy_context().run(run) == []
    assert seen == ["ticks"]


def test_off_mode_reads_none():
    raw = "echo `cd ../rc; git commit -n`"
    begin, stop = gate._statement_spans(raw)[0]

    def run():
        gate._SPLIT_TICKS.set(False)
        return gate._split_bodies(raw, begin, stop)

    assert contextvars.copy_context().run(run) == []


def test_the_answer_before_this_row_is_computed_with_ticks_recording(
        monkeypatch, tmp_path):
    """_bypass_targets runs every inner layer with _SPLIT_TICKS recording
    first (the answer before S144-Q-282 exactly), then appends."""
    caller, _rc = _repos(tmp_path)
    modes = []
    inner = gate._bypass_targets_groups

    def spy(command, cwd):
        mode = gate._SPLIT_TICKS.get()
        modes.append(mode if isinstance(mode, bool) else "recording")
        return inner(command, cwd)

    monkeypatch.setattr(gate, "_bypass_targets_groups", spy)
    shape = "echo `cd ../rc; git commit -n` x"
    assert _names(gate._bypass_targets(shape, caller)) == ["rc"]
    assert modes == ["recording"]


def test_quoted_backtick_openers_are_recorded():
    raw = 'echo "a `b"; c` x'
    quoted = set()
    spans = list(gate._substitution_spans(raw, 0, None, None, quoted))
    assert [(start, width) for start, _e, width in spans] == [(9, 1)]
    assert quoted == {9}


def test_nested_split_backticks_cost_linear(tmp_path):
    """A bash backtick nest needs escaped inner backticks, so a long run of
    split spans one after another is the cost shape: each piece inside a
    body walked whole is not walked again (REACH)."""
    shape = "echo `a; b` " * 400 + "; echo `cd ../rc; git commit -n`"
    best = None
    for _ in range(2):
        start = time.perf_counter()
        gate._bypass_targets(shape, tmp_path.as_posix())
        elapsed = time.perf_counter() - start
        best = elapsed if best is None else min(best, elapsed)
    assert best < 1.5, best
