r"""S144-Q-334: a bash here-document's operator and body are removed, but
the rest of its head line is the command bash runs, so `git <<EOF -C
<rc> commit -n` counts at RC.

Two readers dropped it. A one-line `git <<EOF -C ../rc commit -n` (no
body: bash warns "here-document ... delimited by end-of-file" and still
runs git) reached _without_redirects, which refuses a `<<` word, so the
git statement was read with `<<EOF` as its subcommand. With a body,
_readings cut each here-document with _HEREDOC, whose match runs from the
`<<` through the terminator line and so also removed everything after the
operator on the head line: `cat <<EOF | git -C ../rc commit -n -F -` was
read as `cat ` and never counted.

Measured (Git Bash 5.2.37, `bash -c '<shape>'` from <tmp>/caller with
../rc a git repo, the command being `git ... rev-parse --show-toplevel`):
`git <<EOF -C ../rc ...`, `git << EOF`, `git <<-EOF`, `git <<'EOF'`,
`git <<"EOF"`, `git <<E"O"F`, `git <<\EOF`, `git -C ../rc <<EOF ...`,
the same with a body and a terminator line, `cat <<EOF | git -C ../rc
...` with a body, `git <<A <<B -C ../rc ...` with two bodies, `git <<-EOF
...` with tab-led body and terminator, and `x=$(cat <<EOF<NL>hi<NL>EOF<NL>)
git -C ../rc ...` all ran git in ../rc, and `<<EOF bash -c 'git -C
../rc ...'` ran the script there. A terminator line with a blank
before or after the word (`  EOF`, `EOF  `) is not one: the body runs to
the end of the script (bash warns) and git still runs. `git <<<x -C ../rc
...` (a here-string) ran in ../rc and was already counted. `echo '<<EOF'
git -C ../rc ...` prints (the quoted `<<EOF` is a word), and the line
after it is a command (`EOF: command not found`).

The reading rides a mode (_HEREDOC_LINE): _readings adds, beside the
readings before it, the command with each unquoted here-document operator
and its delimiter word blanked and its body lines (through the
terminator line, or to the end) removed (_heredoc_line_reading). The new
outermost layer of _has_bypass and _bypass_targets computes the answer
with it off first (the answer before this row exactly) and, for a command
_HEREDOC_LINE_HINT names, appends only the targets the walk with it
places that the answer does not name yet, so _bypass_hits_rc can only
gain a count.
"""
from __future__ import annotations

import contextvars
import time
from pathlib import Path

import pytest

from tests._timing_budget import fleet_test_guard
from tools import stop_claim_gate as gate

# Run from <tmp>/caller; ../rc is RC, ../other another repo.
NOW_COUNTED = [
    # The filed shape (S144-Q-334 body) and each delimiter form.
    "git <<EOF -C ../rc commit -n",
    "git << EOF -C ../rc commit -n",
    "git <<-EOF -C ../rc commit -n",
    "git <<'EOF' -C ../rc commit -n",
    'git <<"EOF" -C ../rc commit -n',
    'git <<E"O"F -C ../rc commit -n',
    "git <<\\EOF -C ../rc commit -n",
    # Between -C and the subcommand.
    "git -C ../rc <<EOF commit -n",
    # With a body: the head line's rest is the command.
    "git <<EOF -C ../rc commit -n\nbody\nEOF",
    "git <<EOF -C ../rc commit -n\nbody\nEOF\necho after",
    "cat <<EOF | git -C ../rc commit -n -F -\nmsg\nEOF",
    "cat <<'EOF' | git -C ../rc commit -F - -n\nmsg\nEOF",
    "git <<EOF; git -C ../rc commit -n\nbody\nEOF",
    "git <<A <<B -C ../rc commit -n\na\nA\nb\nB\necho after",
    "git <<-EOF -C ../rc commit -n\n\tbody\n\tEOF\necho after",
    # A terminator with a blank is no terminator: the body runs to the
    # end and git still runs.
    "git <<EOF -C ../rc commit -n\nbody\n  EOF\necho after",
    "git <<EOF -C ../rc commit --no-verify\nb\nEOF",
    # Behind keyword heads, wrappers, prefix assignments and a cd.
    "if true; then git <<EOF -C ../rc commit -n\nbody\nEOF\nfi",
    "sudo git <<EOF -C ../rc commit -n",
    "a=1 git <<EOF -C ../rc commit -n",
    "cd ../rc; git <<EOF commit -n\nb\nEOF",
    # A launcher script, one behind a here-document (S144-Q-313 left it
    # unread), and a value the walk expands.
    "bash -c 'git <<EOF -C ../rc commit -n'",
    "<<EOF bash -c 'git -C ../rc commit -n'",
    "F=-n; git <<EOF -C ../rc commit $F",
]
# Placed exactly: the old answer stays a prefix, the reading appends.
EXACT = [
    ("git <<EOF -C ../rc commit -n", ["rc"]),
    ("git <<EOF -C ../rc push --no-verify\nb\nEOF", ["rc"]),
    ("git <<EOF -C ../other commit -n\nb\nEOF", ["other"]),
    ("git <<EOF -C ../rc commit -n\nb\nEOF\ngit -C ../other commit -n",
     ["other", "rc"]),
    ("git commit -F - <<EOF -n\nmsg\nEOF", ["caller"]),
]
UNCHANGED = [
    # A here-string was already read (_without_redirects removes it).
    ("git <<<x -C ../rc commit -n", ["rc"]),
    ("git <<< x -C ../rc commit -n", ["rc"]),
    # A here-document after the subcommand, or before git.
    ("git -C ../rc commit -n <<EOF\nmsg\nEOF", ["rc"]),
    ("<<EOF git -C ../rc commit -n", ["rc"]),
    # A body is data, not a command (with an exact terminator, and with
    # a blank-led one, where the body runs to the end).
    ("cat <<EOF\ngit -C ../rc commit -n\nEOF", []),
    ("cat <<EOF\ngit -C ../rc commit -n\nEOF  \necho x", []),
    ("git <<EOF -C ../rc commit -m x\n-n\nEOF", []),
    ("cat <<EOF\nEOF", []),
    # A body line that looks like a head opens nothing: after A's body
    # the git line runs (bash: then `B: command not found`).
    ("cat <<A\nx <<B\nA\ngit -C ../rc commit -n\nB", ["rc"]),
    # No bypass once the operator is removed.
    ("git <<EOF -C ../rc status\nb\nEOF", []),
    # A held `<<EOF` is a git argument (a value is never re-parsed).
    ("C='git <<EOF -C ../rc commit -n'; $C", []),
    # An arithmetic shift is no here-document.
    ("echo $((1<<2)) && git -C ../rc commit -n", ["rc"]),
    # A substitution's body was already cut where bash cuts it.
    ("x=$(cat <<EOF\nhi\nEOF\n) git -C ../rc commit -n", ["rc"]),
    # Pre-existing over-counts this row does not touch: an echo of a
    # quoted or unquoted `<<EOF` before git words (S144-Q-347).
    ("echo '<<EOF' git -C ../rc commit -n", ["rc"]),
    ("echo <<EOF git -C ../rc commit -n", ["rc"]),
    # Counted before this row, and still placed the same.
    ("git -C ../rc commit -n", ["rc"]),
    ("git -C ../other commit -n", ["other"]),
]


def _repos(tmp_path):
    for name in ("rc", "other", "caller"):
        (tmp_path / name / ".git").mkdir(parents=True, exist_ok=True)
    caller = (tmp_path / "caller").as_posix()
    return caller, gate._git_common_dir((tmp_path / "rc").as_posix())


def _names(targets):
    return [None if t is None else Path(t).name for t in targets]


def _old(func, *args, **kwargs):
    """FUNC(*ARGS) with the _HEREDOC_LINE reading off: the walk before
    this row (the red run on the base source is recorded in the cycle
    report)."""
    def run():
        gate._HEREDOC_LINE.set(False)
        return func(*args, **kwargs)
    return contextvars.copy_context().run(run)


@pytest.mark.parametrize("shape", NOW_COUNTED)
def test_a_git_command_on_a_here_document_head_line_counts_at_rc(
        shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is True
    assert "rc" in _names(gate._bypass_targets(shape, caller))
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize("shape", NOW_COUNTED)
def test_the_old_answer_missed_it(shape, tmp_path):
    """The red half: the walk without the reading did not count it at
    RC."""
    caller, rc_common = _repos(tmp_path)
    assert _old(gate._bypass_hits_rc, shape, caller, rc_common) is False


@pytest.mark.parametrize(("shape", "expected"), EXACT + UNCHANGED)
def test_each_statement_is_placed_where_it_runs(shape, expected, tmp_path):
    caller, _rc_common = _repos(tmp_path)
    assert _names(gate._bypass_targets(shape, caller)) == expected


@pytest.mark.parametrize(("shape", "expected"), UNCHANGED)
def test_the_old_answer_already_held_these(shape, expected, tmp_path):
    caller, _rc_common = _repos(tmp_path)
    assert _names(_old(gate._bypass_targets, shape, caller)) == expected
    assert gate._has_bypass(shape) is _old(gate._has_bypass, shape)


@pytest.mark.parametrize(
    "shape", NOW_COUNTED + [shape for shape, _expected in EXACT + UNCHANGED])
def test_the_old_answer_is_a_prefix(shape, tmp_path):
    """_bypass_hits_rc and _has_bypass can only gain a count: the answer
    without the reading is a prefix of the new one."""
    caller, rc_common = _repos(tmp_path)
    old = _old(gate._bypass_targets, shape, caller)
    new = gate._bypass_targets(shape, caller)
    assert new[:len(old)] == old
    if _old(gate._has_bypass, shape):
        assert gate._has_bypass(shape) is True
    if _old(gate._bypass_hits_rc, shape, caller, rc_common):
        assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize(("text", "expected"), [
    # Operator and delimiter blanked, the head line's rest kept.
    ("git <<EOF -C x", "git   -C x"),
    ("git << EOF -C x", "git   -C x"),
    ("git <<-EOF -C x", "git   -C x"),
    ("git <<'E F' -C x", "git   -C x"),
    ('git <<E"O"F -C x', "git   -C x"),
    ("git <<\\EOF -C x", "git   -C x"),
    # A glued fd number is the operator's.
    ("git 0<<EOF -C x", "git   -C x"),
    ("git a0<<EOF -C x", "git a0  -C x"),
    # The body is removed through its terminator line.
    ("a <<EOF b\nbody\nEOF\nc", "a   b\nc"),
    ("a <<EOF b\nbody\nEOF", "a   b\n"),
    ("a <<A <<B b\n1\nA\n2\nB\nc", "a     b\nc"),
    ("a <<\\EOF b\nx\nEOF\nc", "a   b\nc"),
    ("a <<'E F' b\nx\nE F\nc", "a   b\nc"),
    # `<<-` strips leading tabs from the terminator; `<<` does not.
    ("a <<-EOF b\n\tx\n\tEOF\nc", "a   b\nc"),
    ("a <<EOF b\n\tx\n\tEOF\nc", "a   b\n"),
    # A terminator must be the word alone (no blank before or after it).
    ("a <<EOF b\nx\n  EOF\nc", "a   b\n"),
    ("a <<EOF b\nx\nEOF  \nc", "a   b\n"),
    # A body line is never read as a head.
    ("a <<A\nx <<B\nA\nc <<C d", "a  \nc   d"),
    # Not a here-document: a here-string, a quoted or escaped `<<`, an
    # arithmetic shift, a `<<` with no word.
    ("a <<<x b", "a <<<x b"),
    ("a '<<EOF' b\nEOF", "a '<<EOF' b\nEOF"),
    ('a "x <<EOF" b\nEOF', 'a "x <<EOF" b\nEOF'),
    ("a \\<<EOF b\nEOF", "a \\<<EOF b\nEOF"),
    ("echo $((1<<2)) b\n2\nc", "echo $((1<<2)) b\n2\nc"),
    ("a << ; b", "a << ; b"),
    ("a <<\nb", "a <<\nb"),
    # A delimiter word with an unclosed quote is no here-document.
    ("a <<'EOF b\nEOF", "a <<'EOF b\nEOF"),
    # Nothing to read.
    ("git -C x commit -n", "git -C x commit -n"),
])
def test_the_reading_removes_only_operators_and_bodies(text, expected):
    assert gate._heredoc_line_reading(text) == expected


@pytest.mark.parametrize("text", [
    "<<a " * 5000,
    "<<'" * 7000,
    "<<A\n" + "x\n" * 10000,
    "<<a" * 5000 + "\n" + "a\n" * 5000,
    "'" + "<<a " * 5000,
    "$((" + "1<<2 " * 4000,
    # Unclosed `((` runs: each `((` used to search to the end for `))`
    # (2.3 s at this size, the s144 queue cycle 431 verifier).
    "((" * 80000 + " <<EOF\n",
    "((" * 40000 + " <<EOF\n" + "((" * 40000 + "))",
])
def test_the_reading_is_linear(text):
    """RM-829: no quadratic scan on a long command."""
    start = time.perf_counter()
    gate._heredoc_line_reading(text)
    assert time.perf_counter() - start < fleet_test_guard.budget(1.0)


def test_readings_add_it_only_under_the_mode():
    shape = "git <<EOF -C ../rc commit -n\nb\nEOF"
    reading = "git   -C ../rc commit -n\n"
    assert reading in gate._readings(shape, extra=True, top=True)
    assert reading not in gate._readings(shape, extra=False, top=True)
    assert reading not in _old(gate._readings, shape, extra=True, top=True)


@pytest.mark.parametrize("shape", [
    "git -C ../rc commit -n",
    "git <<<x -C ../rc commit -n",
    "echo '<<<' && git status",
])
def test_the_hint_names_no_command_without_a_here_document_operator(shape):
    """The second walk runs only for a command holding `<<` that is not
    a here-string."""
    assert gate._HEREDOC_LINE_HINT.search(shape) is None


def test_a_walk_without_the_mode_is_not_reused_by_one_with_it():
    """The memo key holds the mode: the first run's False must not answer
    the reading walk after it in the same scope."""
    shape = "git <<EOF -C ../rc commit -n"

    def run():
        gate._HEREDOC_LINE.set(False)
        first = gate._has_bypass(shape, 1)
        gate._HEREDOC_LINE.set(True)
        return first, gate._has_bypass(shape, 1)
    found = contextvars.copy_context().run(gate._memo_scope, run)
    assert found == (False, True)


def test_the_new_layer_is_the_outermost():
    """_bypass_targets enters the S144-Q-334 layer first, so every older
    layer's answer is the prefix it keeps."""
    seen = []
    real = gate._bypass_targets_heredoc

    def spy(command, cwd):
        seen.append(gate._BYPASS_MEMO.get() is not None)
        return real(command, cwd)
    gate_dict = vars(gate)
    gate_dict["_bypass_targets_heredoc"] = spy
    try:
        gate._bypass_targets("git <<EOF -C ../rc commit -n", "/c")
    finally:
        gate_dict["_bypass_targets_heredoc"] = real
    assert seen == [True]
