"""S144-Q-283 (a): a substitution split at a statement break inside it is
walked whole, so a `cd` inside it moves the command after it.

_STATEMENT_BREAK splits a command at every `;`, `&&`, `||`, `|`, `&` and
newline outside quotes, inside a `$( ... )` too. So `r=$(cd ../rc; git
commit -n)` read as two statements: `r=$(cd ../rc` (an assignment whose
body `cd ../rc` is walked with its own copy of the directory, as a
launcher script is) and `git commit -n)` (placed from the caller). The cd
moved nothing, and the commit at RC was placed at the caller: a miss at
RC. The same split glues the words after the close onto the last inner
command (`echo $(cd ../rc; git commit -n) x` reads `git commit -n) x`),
so _has_bypass answered False and the command was never counted at all;
and a variable the substitution assigns before the break is lost
(`r=$(F=-n; git commit $F)`).

The fix (_split_bodies, contextvar _SPLIT_SUBS) walks the body of each
`$( ... )` / `<( ... )` / `>( ... )` that a statement opens and whose
matching close lies past the statement's end, cut at that close, from the
statement's directory and with the walk's variables, in _has_bypass and in
placement (EXTRA only). A bash substitution is a subshell: the cd inside
it never moves the statements after the close (`r=$(cd ../rc; git
status); git commit -n` stays at the caller). _bypass_targets computes the
answer without these bodies first (_SPLIT_SUBS recording) and keeps it
whole as the prefix, appending only targets it does not name yet, so
_bypass_hits_rc can only gain a count. That second walk is a split walk
(_IN_SPLIT): a piece inside a split body is read only in that body, so a cd
in a later inner statement no longer leaks past the close (`r=$(true; cd
../other); git commit -n` run from RC is placed at RC too) and each
character is walked once there.

An opener the plain close (_substitution_close) leaves unclosed is closed
the aware way (_substitution_close_aware: a `#` comment and a heredoc body
skipped), and the rest of that reading closes the aware way too
(_substitution_spans HELD, _split_bodies REACH item 1): a `(` in a heredoc
body or a comment no longer reads a valid substitution as unclosed, so a
later split body is still walked (the q379 verifier's round-3 repros). An
opener neither reading closes ends the split reading (bash rejects the
command), so a long unclosed nest stays linear: at most one plain scan and
one aware scan per reading run to the end.
"""
from __future__ import annotations

import contextvars
import time
from pathlib import Path

import pytest

from tests._timing_budget import best_pair, scaling_ratio
from tools import stop_claim_gate as gate

# Run from <tmp>/caller; ../rc is RC, ../other another repo.
# Counted before, placed at the caller only; now placed at RC too.
PLACED_NOW = [
    ("r=$(cd ../rc; git commit -n)", ["caller"]),
    ("echo $(cd ../rc; git commit -n)", ["caller"]),
    ("r=$(cd ../rc && git commit -n)", ["caller"]),
    ("echo $(cd ../rc && git commit -n)", ["caller"]),
    ("r=$(cd ../rc\ngit commit -n)", ["caller"]),
    ("r=$(cd ../rc; git push --no-verify)", ["caller"]),
    ("r=$(pushd ../rc; git commit -n)", ["caller"]),
    ("r=$(cd ../rc; F=-n; git commit $F)", ["caller"]),
    ("echo $(echo $(cd ../rc; git commit -n))", ["caller"]),
    ("echo $(a; echo $(cd ../rc; git commit -n); b)", ["caller"]),
    ("cd ../other; r=$(cd ../rc; git commit -n)", ["other"]),
    ("D=../rc; r=$(cd $D; git commit -n)", ["caller"]),
    # PowerShell runs a `$( ... )` in the same scope; the inner commit runs
    # at RC either way.
    ("$r = $(cd ../rc; git commit -n)", ["caller"]),
    ("echo $(cd ../rc && git commit -n) | cat", ["caller"]),
    # The inner split body is walked from the outer body's directory.
    ("echo $(cd ../rc; echo $(git commit -n; true))", ["caller"]),
]
# Never counted before (_has_bypass False); now counted at RC.
COUNTED_NOW = [
    "echo $(cd ../rc; git commit -n) x",
    "r=$(cd ../rc; git commit -n) x",
    "echo $(true; git -C ../rc commit -n) x",
    "diff <(cd ../rc; git commit -n) x",
    "r=$(F=-n; cd ../rc; git commit $F)",
    # The subshell sees the walk's variables (a seeded walk).
    "F=-n; echo $(cd ../rc; git commit $F) x",
    "G=git; echo $(cd ../rc; $G commit -n) x",
]
# Exact answers with the bodies walked.
EXACT = [
    ("r=$(cd ../other; git commit -n)", ["caller", "other"]),
    # The subshell's cd never moves the statements after its close.
    ("r=$(cd ../rc; git status); git commit -n", ["caller"]),
    ("echo $(cd ../rc; true) && git commit -n", ["caller"]),
    ("r=$(cd ../rc; git status) && git -C ../other commit -n", ["other"]),
    ("(cd ../rc; git commit -n)", ["rc"]),
    ('echo "$(cd ../rc; git commit -n)"', ["rc"]),
    # S144-Q-284: a git word only a `#` comment names is placed nowhere
    # (it was ["caller"], an over-count: bash runs no commit here).
    ("echo x # $(cd ../rc; git commit -n)", []),
    # A `#` right after a break opens a word: a comment too.
    ("true;# $(cd ../rc; git commit -n)", []),
    # An unclosed substitution (a bash syntax error) is not walked whole;
    # its piece keeps the answer it had.
    ("echo $(cd ../rc; git commit -n x", ["caller"]),
]
NO_BYPASS = [
    "echo '$(cd ../rc; git commit -n)'",
    "echo \\$(cd ../rc; git commit -n) x",
    "echo $(cd ../rc; git status) x",
    "r=$(cd ../rc; git log -n 3) x",
]


def _repos(tmp_path):
    for name in ("rc", "other", "caller"):
        (tmp_path / name / ".git").mkdir(parents=True, exist_ok=True)
    caller = (tmp_path / "caller").as_posix()
    return caller, gate._git_common_dir((tmp_path / "rc").as_posix())


def _names(targets):
    return [None if t is None else Path(t).name for t in targets]


def _old(func, *args, **kwargs):
    """FUNC(*ARGS) with the split bodies off: the walk before this row."""
    def run():
        gate._SPLIT_SUBS.set(False)
        return func(*args, **kwargs)
    return contextvars.copy_context().run(run)


@pytest.mark.parametrize(("shape", "before"), PLACED_NOW)
def test_a_split_substitution_is_placed_where_it_runs(shape, before,
                                                       tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert _names(_old(gate._bypass_targets, shape, caller)) == before
    assert _old(gate._bypass_hits_rc, shape, caller, rc_common) is False
    assert _names(gate._bypass_targets(shape, caller)) == [*before, "rc"]
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize("shape", COUNTED_NOW)
def test_a_split_substitution_glued_to_outer_words_counts(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert _old(gate._has_bypass, shape) is False
    assert _old(gate._bypass_targets, shape, caller) == []
    assert gate._has_bypass(shape) is True
    assert gate._has_bypass(shape, late=False) is True
    assert _names(gate._bypass_targets(shape, caller)) == ["rc"]
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize(("shape", "names"), EXACT)
def test_exact_answers(shape, names, tmp_path):
    caller, _rc = _repos(tmp_path)
    assert _names(gate._bypass_targets(shape, caller)) == names


@pytest.mark.parametrize("shape", NO_BYPASS)
def test_data_and_harmless_bodies_stay_uncounted(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is False
    assert gate._bypass_targets(shape, caller) == []
    assert gate._bypass_hits_rc(shape, caller, rc_common) is False


@pytest.mark.parametrize("shape", [s for s, _ in PLACED_NOW] + COUNTED_NOW
                         + [s for s, _ in EXACT] + NO_BYPASS)
def test_the_old_answer_is_a_prefix(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    old = _old(gate._bypass_targets, shape, caller)
    new = gate._bypass_targets(shape, caller)
    assert new[:len(old)] == old
    if _old(gate._bypass_hits_rc, shape, caller, rc_common):
        assert gate._bypass_hits_rc(shape, caller, rc_common)
    if _old(gate._has_bypass, shape):
        assert gate._has_bypass(shape)


def test_split_bodies_are_cut_at_the_matching_close():
    raw = "r=$(cd ../rc; git commit -n) x; y"
    spans = gate._statement_spans(raw)
    begin, stop = spans[0]
    assert raw[begin:stop] == "r=$(cd ../rc"
    assert gate._split_bodies(raw, begin, stop) == ["cd ../rc; git commit -n"]
    # A substitution closed inside its statement is not split: the
    # argument and assignment readers already read it.
    raw = "echo $(git commit -n); y"
    begin, stop = gate._statement_spans(raw)[0]
    assert gate._split_bodies(raw, begin, stop) == []


def test_recording_mode_reads_none_and_records_once():
    raw = "echo $(cd ../rc; git commit -n)"
    begin, stop = gate._statement_spans(raw)[0]
    seen = []

    def run():
        gate._SPLIT_SUBS.set(seen)
        return gate._split_bodies(raw, begin, stop)

    assert contextvars.copy_context().run(run) == []
    assert seen == ["split"]


def test_statements_are_the_spans():
    raw = "a; b && c | d\ne 'x;y'"
    assert gate._statements(raw) == [
        raw[a:b] for a, b in gate._statement_spans(raw)]
    assert gate._statements(raw) == ["a", " b ", " c ", " d", "e 'x;y'"]


def test_nested_split_substitutions_cost_linear_not_exponential(tmp_path):
    """A piece inside a body already walked whole is not walked again
    (_split_bodies REACH); without it each level re-walks every inner
    body (depth 50 measured past 100 s). Depth 200 measured about 0.1 s."""
    shape = "echo $(a; " * 200 + "git commit -n" + ")" * 200
    best = None
    for _ in range(2):
        start = time.perf_counter()
        gate._bypass_targets(shape, tmp_path.as_posix())
        elapsed = time.perf_counter() - start
        best = elapsed if best is None else min(best, elapsed)
    assert best < 1.0, best


# Run from RC itself: a cd in a LATER inner statement of a split
# substitution was read as a top-level statement, so it moved the commit
# after the close away from RC (a miss at RC). The whole-body walk keeps it
# inside the subshell; the old (leaked) target stays the prefix.
FROM_RC = [
    ("r=$(true; cd ../other); git commit -n", ["other", "rc"]),
    # Inside a split body too: its own split bodies' pieces are read only
    # in those bodies (_IN_SPLIT), so the inner cd does not leak there.
    ("echo $(r=$(true; cd ../other); git commit -n)", ["other", "rc"]),
]


@pytest.mark.parametrize(("shape", "names"), FROM_RC)
def test_an_inner_cd_never_leaks_past_the_close(shape, names, tmp_path):
    _caller, rc_common = _repos(tmp_path)
    rc = (tmp_path / "rc").as_posix()
    assert _names(_old(gate._bypass_targets, shape, rc)) == names[:1]
    assert _old(gate._bypass_hits_rc, shape, rc, rc_common) is False
    assert _names(gate._bypass_targets(shape, rc)) == names
    assert gate._bypass_hits_rc(shape, rc, rc_common) is True


def test_an_unclosed_nest_costs_linear_not_quadratic(tmp_path):
    """An opener neither close reads ends the split reading of that
    reading (bash rejects the command): without that every later piece
    scanned to the end again (900 levels measured 3.4 s; with it 0.37 s)."""
    shape = "echo $(a; " * 900 + "git commit -n"
    best = None
    for _ in range(2):
        start = time.perf_counter()
        gate._bypass_targets(shape, tmp_path.as_posix())
        elapsed = time.perf_counter() - start
        best = elapsed if best is None else min(best, elapsed)
    assert best < 1.5, best


# A `(` in a heredoc body or a `#` comment made the plain close read a
# valid earlier substitution as unclosed, and the unclosed rule then ended
# the split reading, so the later split body was never walked (a miss at
# RC). The aware close reads their real `)`.
HIDDEN_CLOSE = [
    "echo $(cat <<EOF\n(\nEOF\n) ; r=$(cd ../rc; git commit -n)",
    "echo $(a # ( \n b) ; r=$(cd ../rc; git commit -n)",
    "echo $(cat <<EOF\n(\nEOF\n) ; echo $(cd ../rc; git commit -n)",
    "r=$(a # (\n); s=$(cd ../rc && git commit -n)",
]


@pytest.mark.parametrize("shape", HIDDEN_CLOSE)
def test_a_close_hidden_by_a_heredoc_or_comment_keeps_later_bodies(
        shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert _names(_old(gate._bypass_targets, shape, caller)) == ["caller"]
    assert _old(gate._bypass_hits_rc, shape, caller, rc_common) is False
    assert _names(gate._bypass_targets(shape, caller)) == ["caller", "rc"]
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize("shape", HIDDEN_CLOSE)
def test_hidden_close_old_answer_is_a_prefix(shape, tmp_path):
    caller, _rc = _repos(tmp_path)
    old = _old(gate._bypass_targets, shape, caller)
    assert gate._bypass_targets(shape, caller)[:len(old)] == old


def test_spans_close_the_aware_way_after_one_plain_miss():
    """HELD item 1 turns True at the first opener the plain close leaves
    unclosed; that opener and every later one close the aware way."""
    raw = "echo $(a # (\n b) $(c # (\n d)"
    held = [0, False]
    spans = list(gate._substitution_spans(raw, 0, None, held))
    assert held[1] is True
    assert [raw[start:end - 1] for start, end, _w in spans] == [
        "a # (\n b", "c # (\n d"]
    # Without HELD the plain close reads the first opener as unclosed.
    assert [end for _s, end, _w in gate._substitution_spans(raw)] == [None]


def test_split_bodies_read_past_a_hidden_close():
    raw = "echo $(cat <<EOF\n(\nEOF\n) ; r=$(cd ../rc; git commit -n)"
    reach = [0, False]
    bodies = []
    for begin, stop in gate._statement_spans(raw):
        bodies.extend(gate._split_bodies(raw, begin, stop, reach))
    assert "cd ../rc; git commit -n" in bodies
    assert reach[0] < len(raw) or bodies[-1] == "cd ../rc; git commit -n"


@pytest.mark.parametrize("unit", [
    "echo $(x # (\n); ",   # each closes only the aware way
    "echo $(a # (\n; ",    # never closes either way
    "echo $(cat <<E\n(\nE\n); ",
])
def test_a_hidden_close_nest_costs_linear(unit, tmp_path):
    """Only the first plain scan per reading may run to the end; after it
    the reading closes the aware way, so the cost stays linear in the units
    (measured 0.4-1.0 s at about 14000 characters). Read as the 900/300 time
    ratio (linear about 3, quadratic about 9; s181 measured 3.0-3.3 here)
    rather than a seconds bar, which tracked the machine: 0.6-1.35 s locally,
    1.59-1.75 s on CI runners against the old 1.5 s bar (best_pair in
    tests/_timing_budget.py)."""
    def run(k):
        shape = unit * k + "git -C ../rc commit -n"
        return lambda: gate._bypass_targets(shape, tmp_path.as_posix())

    t_small, t_big = best_pair(run(300), run(900))
    assert scaling_ratio(t_small, t_big) < 5.0, (t_small, t_big)
