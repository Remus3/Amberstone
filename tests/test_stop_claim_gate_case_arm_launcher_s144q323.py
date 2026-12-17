"""S144-Q-323: a launcher past a bash case arm's pattern runs, so `case x
in x) bash -c 'git -C <rc> commit -n';; esac` counts at RC.

The S144-Q-314 arm reading read a held git head past the pattern only;
the launcher readers (_launcher_scripts, _redirected_launcher_scripts)
read a statement's first command, and `case x in x)` is not one, so the
script past the pattern was never walked. Measured with Git Bash (`bash
-c '<shape>'`, the script being `touch RAN`, each in an empty directory):
`case x in x) bash -c`, `(x)`, a later arm (`y) true;; x) bash -c`), a
nested case, and `x) >o`, `x) env`, `x) {`, `x) !`, `x) a=1`, `x)
nohup`, `x) time`, `x) $R`, `x) sh -c`, `x) eval`, `x) cmd //c` all ran
it; `x) echo bash -c`, `case bash in -c)` (the case WORD), `'x)' bash
-c` and `A='x)'; $A bash -c` did not.

The fix (_case_arm_launcher_scripts, under _CASE_ARM_LAUNCHER) is read
inside _statement_launcher_scripts, so every walk that reads a
statement's launchers reads it, and rides a new outermost layer of
_bypass_targets (_bypass_targets_case_launcher), whose recording keeps the
answer before it a prefix.

Same root, swept in: the S144-Q-321 reader of a git command with its
redirection words removed (_redirected_git_reads) read a statement's
first command only, so `case x in x) git >x -C <rc> commit -n;; esac`
(Git Bash: runs git in <rc>) was missed; it now reads the words past each
arm too, under the same mode (_case_arm_offsets is shared).
"""
from __future__ import annotations

import contextvars
from pathlib import Path

import pytest

from tools import stop_claim_gate as gate

# Run from <tmp>/caller; ../rc is RC, ../other another repo.
SCRIPT = "'git -C ../rc commit -n'"
NOW_COUNTED = [
    # The filed shapes (S144-Q-323 body).
    "case x in x) bash -c " + SCRIPT + ";; esac",
    "case x in x) >o bash -c " + SCRIPT + ";; esac",
    "case x in x) env bash -c " + SCRIPT + ";; esac",
    # The pattern forms bash reads, a later arm, a nested case.
    "case x in (x) bash -c " + SCRIPT + ";; esac",
    "case x in x ) bash -c " + SCRIPT + ";; esac",
    "case x in x|y) bash -c " + SCRIPT + ";; esac",
    "case x in 'x') bash -c " + SCRIPT + ";; esac",
    "case x in y) true;; x) bash -c " + SCRIPT + ";; esac",
    "case x in x) case y in y) bash -c " + SCRIPT + ";; esac;; esac",
    "case x in\nx) bash -c " + SCRIPT + ";;\nesac",
    # Behind the arm: keyword heads, prefix assignments, redirections,
    # unset words, wrappers and prefix commands.
    "case x in x) { bash -c " + SCRIPT + "; };; esac",
    "case x in x) ! bash -c " + SCRIPT + ";; esac",
    "case x in x) time bash -c " + SCRIPT + ";; esac",
    "case x in x) a=1 bash -c " + SCRIPT + ";; esac",
    "case x in x) 2>&1 bash -c " + SCRIPT + ";; esac",
    "case x in x) $R bash -c " + SCRIPT + ";; esac",
    "case x in x) nohup bash -c " + SCRIPT + ";; esac",
    # Every launcher kind.
    "case x in x) sh -c " + SCRIPT + ";; esac",
    'case x in x) bash -c "git -C ../rc commit -n";; esac',
    "case x in x) eval " + SCRIPT + ";; esac",
    'case x in x) cmd /c "git -C ../rc commit -n";; esac',
    "case x in x) powershell -Command " + SCRIPT + ";; esac",
    "case x in x) bash -c 'git -C ../rc push --no-verify';; esac",
    "case x in x) bash -c 'cd ../rc && git commit -n';; esac",
    # A held script or launcher, a case behind a keyword head, a list.
    "S='git -C ../rc commit -n'; case x in x) bash -c \"$S\";; esac",
    "L='bash -c'; case x in x) $L " + SCRIPT + ";; esac",
    "if true; then case x in x) bash -c " + SCRIPT + ";; esac; fi",
    "true && case x in x) bash -c " + SCRIPT + ";; esac",
    # Decided, fail closed (S144-Q-314): the pattern may not match.
    "case x in y) bash -c " + SCRIPT + ";; esac",
    # Swept in: a git command with its redirection words removed.
    "case x in x) git >x -C ../rc commit -n;; esac",
    "case x in x) a=1 git >x -C ../rc commit -n;; esac",
    "case x in y) true;; x) git 2>x -C ../rc commit -n;; esac",
    "case x in x) { git >x -C ../rc commit -n; };; esac",
]
# Placed exactly: the old answer stays a prefix, the reading appends.
EXACT = [
    ("case x in x) bash -c 'git -C ../other commit -n';; esac",
     ["other"]),
    ("case x in x) bash -c 'git commit -n';; esac", ["caller"]),
    ("cd ../other; case x in x) bash -c 'git commit -n';; esac",
     ["other"]),
    ("case x in x) bash -c " + SCRIPT + ";; esac; "
     "git -C ../other commit -n", ["other", "rc"]),
    ("git -C ../other commit -n; case x in x) bash -c " + SCRIPT
     + ";; esac", ["other", "rc"]),
    # Swept in: counted before at the caller, now where git runs too.
    ("case x in x) git >x -C ../rc push --no-verify;; esac",
     ["caller", "rc"]),
    ("case x in x) git >x -C ../other commit -n;; esac", ["other"]),
    # Decided, fail closed (S144-Q-314): bash syntax errors that run
    # nothing.
    ("x) bash -c " + SCRIPT, ["rc"]),
    ("(true) bash -c " + SCRIPT, ["rc"]),
]
UNCHANGED = [
    # A command past the arm that does not run its arguments.
    ("case x in x) echo bash -c " + SCRIPT + ";; esac", []),
    ("case x in x) command -v bash -c " + SCRIPT + ";; esac", []),
    # Not a bypass; no script.
    ("case x in x) bash -c 'git -C ../rc status';; esac", []),
    ("case x in x) bash script.sh;; esac", []),
    ("case bash in -c) true;; esac", []),
    # No arm: a held, quoted or escaped `)`, a substitution's close, a
    # function head, a printed case.
    ("A='x)'; $A bash -c " + SCRIPT, []),
    ("'x)' bash -c " + SCRIPT, []),
    ("x\\) bash -c " + SCRIPT, []),
    ("$(echo x) bash -c " + SCRIPT, []),
    ("$(true) bash -c " + SCRIPT, []),
    ("f() { bash -c " + SCRIPT + "; }", []),
    ("echo case x in x) bash -c " + SCRIPT + ";; esac", []),
    # Counted before this row, and still placed the same.
    ("bash -c " + SCRIPT, ["rc"]),
    ("case x in x) git -C ../rc commit -n;; esac", ["rc"]),
    ("case x in x) xargs git -C ../rc commit -n;; esac", ["rc"]),
    ("C='git -C ../rc commit -n'; case x in x) $C;; esac", ["rc"]),
    ("case x in x) true && bash -c " + SCRIPT + ";; esac", ["rc"]),
    ("r=$(case x in x) bash -c " + SCRIPT + ";; esac)", ["rc"]),
    # The git redirection reading: a printed, held or quoted `>x`, a
    # trailing redirection.
    ("case x in x) echo git >x -C ../rc commit -n;; esac", []),
    ("'x)' git >x -C ../rc commit -n", []),
    ("C='git >x -C ../rc commit -n'; case x in x) $C;; esac", []),
    ("case x in x) git -C ../rc commit -n >x;; esac", ["rc"]),
]


def _repos(tmp_path):
    for name in ("rc", "other", "caller"):
        (tmp_path / name / ".git").mkdir(parents=True, exist_ok=True)
    caller = (tmp_path / "caller").as_posix()
    return caller, gate._git_common_dir((tmp_path / "rc").as_posix())


def _names(targets):
    return [None if t is None else Path(t).name for t in targets]


def _old(func, *args, **kwargs):
    """FUNC(*ARGS) with the _CASE_ARM_LAUNCHER reading off: the walk
    before this row (the red run on the base source is recorded in the
    cycle report). S144-Q-362 (a later row) is off too: its eval-text
    reading also reads `case x in x) eval '<git>';; esac`, as the group
    `{ <git>` behind the arm."""
    def run():
        gate._CASE_ARM_LAUNCHER.set(False)
        gate._EVAL_TEXT.set(False)
        return func(*args, **kwargs)
    return contextvars.copy_context().run(run)


@pytest.mark.parametrize("shape", NOW_COUNTED)
def test_a_launcher_past_a_case_arm_counts_at_rc(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is True
    assert "rc" in _names(gate._bypass_targets(shape, caller))
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize("shape", NOW_COUNTED)
def test_the_old_answer_missed_it(shape, tmp_path):
    """The red half: the walk without the reading did not count it."""
    caller, rc_common = _repos(tmp_path)
    assert _old(gate._bypass_hits_rc, shape, caller, rc_common) is False
    assert _old(gate._has_bypass, shape) is False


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


def _words(text):
    return gate._tokens(gate._bare(text))


def _owns_of(text):
    return lambda: gate._own_words(gate._bare(text))


@pytest.mark.parametrize(("text", "expected"), [
    ("case x in x) bash -c 'a b'", ["a b"]),
    ("case x in (x) bash -c 'a b'", ["a b"]),
    ("case x in x ) bash -c 'a b'", ["a b"]),
    ("y) bash -c 'a b'", ["a b"]),
    ("then case x in x) bash -c 'a b'", ["a b"]),
    ("case x in x) { bash -c 'a b'", ["a b"]),
    ("case x in x) env bash -c 'a b'", ["a b"]),
    ("case x in x) >o bash -c 'a b'", ["a b"]),
    ("case x in x) case y in y) bash -c 'a b'", ["a b"]),
    ("case x in x) echo bash -c 'a b'", []),
    ("case bash in -c) true", []),
    ("bash -c 'a b'", []),
    ("f() { bash -c 'a b'", []),
    ("$(true) bash -c 'a b'", []),
])
def test_case_arm_launcher_scripts(text, expected):
    words = _words(text)
    assert gate._case_arm_launcher_scripts(
        words, _owns_of(text), []) == expected


def test_a_script_the_statement_already_reads_is_not_repeated():
    text = "case x in x) bash -c 'a b'"
    words = _words(text)
    owns = lambda: gate._own_words(text)  # noqa: E731
    assert gate._case_arm_launcher_scripts(words, owns, ["a b"]) == []


def test_an_arm_word_a_variable_held_is_no_arm():
    words = ["x)", "bash", "-c", "a b"]
    raw = ["x)", "bash", "-c", "'a b'"]
    held = lambda: (raw, [False, True, True, True])  # noqa: E731
    own = lambda: (raw, [True, True, True, True])  # noqa: E731
    assert gate._case_arm_launcher_scripts(words, held, []) == []
    assert gate._case_arm_launcher_scripts(words, own, []) == ["a b"]


def test_a_quoted_or_escaped_close_is_no_arm():
    words = ["x)", "bash", "-c", "a b"]
    for close in ("'x)'", '"x)"', "x\\)"):
        pair = ([close, "bash", "-c", "'a b'"], [True] * 4)
        assert gate._case_arm_launcher_scripts(
            words, lambda p=pair: p, []) == []
    pair = (['"x")', "bash", "-c", "'a b'"], [True] * 4)
    assert gate._case_arm_launcher_scripts(
        words, lambda: pair, []) == ["a b"]


def test_without_owns_the_arm_is_read():
    """When the (raw, own) pair cannot be had, the arm is read (fail
    closed), as _case_arm_git_starts reads it."""
    words = ["x)", "bash", "-c", "a b"]
    assert gate._case_arm_launcher_scripts(words, None, []) == ["a b"]
    assert gate._case_arm_launcher_scripts(words, lambda: None, []) == [
        "a b"]
    assert gate._case_arm_launcher_scripts(
        words, lambda: (["x)"], [True]), []) == ["a b"]


def test_the_redirection_reading_follows_its_mode():
    """The words past the arm are read behind redirection words only as
    _LAUNCHER_REDIRECT says: False reads none; a list records it."""
    text = "case x in x) >o bash -c 'a b'"
    words = _words(text)
    owns = lambda: gate._own_words(text)  # noqa: E731

    def run(mode):
        gate._LAUNCHER_REDIRECT.set(mode)
        return gate._case_arm_launcher_scripts(words, owns, [])
    assert contextvars.copy_context().run(run, True) == ["a b"]
    assert contextvars.copy_context().run(run, False) == []
    seen = []
    assert contextvars.copy_context().run(run, seen) == []
    assert seen == ["redirect"]


def test_the_arms_read_are_capped():
    """A chain of nested arms past _CASE_ARMS_MAX is not read further: the
    walk is bounded (each arm reads its suffix once)."""
    arms = ["case", "x", "in", "x)"] * (gate._CASE_ARMS_MAX + 2)
    tail = ["bash", "-c", "a b"]
    assert gate._case_arm_launcher_scripts(arms + tail, None, []) == []
    short = ["case", "x", "in", "x)"] * (gate._CASE_ARMS_MAX - 1)
    assert gate._case_arm_launcher_scripts(short + tail, None, []) == [
        "a b"]


def test_statement_launcher_scripts_follows_the_mode():
    """True appends the arm's scripts; a list records "case_launcher" and
    appends none; False reads none; a walk without EXTRA reads none."""
    text = "case x in x) bash -c 'a b'"
    words = _words(text)
    owns = _owns_of(text)

    def run(mode, extra=True):
        gate._CASE_ARM_LAUNCHER.set(mode)
        return gate._statement_launcher_scripts(words, extra, owns)
    assert contextvars.copy_context().run(run, True) == ["a b"]
    assert contextvars.copy_context().run(run, False) == []
    assert contextvars.copy_context().run(run, True, False) == []
    seen = []
    assert contextvars.copy_context().run(run, seen) == []
    assert seen == ["case_launcher"]


def test_the_layer_walks_twice_only_for_a_command_that_has_one(
        monkeypatch, tmp_path):
    """The outermost layer runs the walk below it once for a command with
    no arm launcher, twice for one with one."""
    caller, _rc_common = _repos(tmp_path)
    calls = []
    real = gate._bypass_targets_git_redirect

    def counted(command, cwd):
        calls.append(command)
        return real(command, cwd)
    monkeypatch.setattr(gate, "_bypass_targets_git_redirect", counted)
    gate._bypass_targets("case x in x) echo hi;; esac", caller)
    assert len(calls) == 1
    calls.clear()
    gate._bypass_targets("git -C ../rc commit -n", caller)
    assert len(calls) == 1
    calls.clear()
    gate._bypass_targets("case x in x) bash -c " + SCRIPT + ";; esac",
                         caller)
    assert len(calls) == 2


def test_redirected_git_reads_follow_the_mode():
    """The S144-Q-321 reads past an arm: True appends them (START indexes
    the whole statement); a list records "case_launcher" and appends
    none; False reads none."""
    text = "case x in x) git >x -C r commit -n"
    words = _words(text)

    def run(mode):
        gate._CASE_ARM_LAUNCHER.set(mode)
        return gate._redirected_git_reads(words, _owns_of(text))
    reads = contextvars.copy_context().run(run, True)
    assert [(kept, at, start) for kept, at, start in reads] == [
        (["git", "-C", "r", "commit", "-n"], 0, 4)]
    assert contextvars.copy_context().run(run, False) == []
    seen = []
    assert contextvars.copy_context().run(run, seen) == []
    assert seen == ["case_launcher"]


def test_case_arm_offsets():
    assert gate._case_arm_offsets(
        _words("case x in x) case y in y) git"), None, None) == [4, 8]
    # An arm with no words after it leaves no offset (a raw word list:
    # _bare strips a statement's trailing `)`).
    assert gate._case_arm_offsets(
        ["case", "x", "in", "x)"], None, None) == []
    assert gate._case_arm_offsets(
        ["case", "x", "in", "x)", "case", "y", "in", "y)"], None,
        None) == [4]
    assert gate._case_arm_offsets(_words("echo x) git"), None, None) == []
    assert gate._case_arm_offsets(_words("f() git"), None, None) == []


def test_a_command_with_no_close_paren_is_never_recorded(
        monkeypatch, tmp_path):
    """No case arm without a `)`: the layer walks once with the reading
    on, never in its recording mode."""
    caller, _rc_common = _repos(tmp_path)
    modes = []
    real = gate._bypass_targets_git_redirect

    def counted(command, cwd):
        modes.append(gate._CASE_ARM_LAUNCHER.get())
        return real(command, cwd)
    monkeypatch.setattr(gate, "_bypass_targets_git_redirect", counted)
    gate._bypass_targets("git -C ../rc commit -n >x", caller)
    assert modes == [True]
    modes.clear()
    gate._bypass_targets("case x in x) echo hi;; esac", caller)
    assert modes == [[]]


def test_the_memo_key_carries_the_mode():
    """One memo scope walked with the reading off, then on, answers each
    walk as it reads (a key without the mode would reuse the first)."""
    shape = "case x in x) bash -c " + SCRIPT + ";; esac"

    def run():
        gate._CASE_ARM_LAUNCHER.set(False)
        first = gate._memo_has_bypass(shape, 0, True, True, True, ())
        gate._CASE_ARM_LAUNCHER.set(True)
        second = gate._memo_has_bypass(shape, 0, True, True, True, ())
        return first, second
    answer = contextvars.copy_context().run(
        lambda: gate._memo_scope(run))
    assert answer == (False, True)
