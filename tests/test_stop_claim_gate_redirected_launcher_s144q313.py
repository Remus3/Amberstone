"""S144-Q-313: a launcher behind bash redirection words runs its script,
so `>x bash -c 'git -C <rc> commit -n'` counts at RC.

Bash drops every unquoted redirection word from a simple command before
it runs it. Measured with Git Bash (`bash -c '<shape>'`, the script being
`touch RAN`, in an empty directory): `>x bash -c S`, `2>/dev/null bash -c
S`, `&>x bash -c S`, `<y bash -c S`, `<<<y bash -c S`, `> x bash -c S`,
`a=1 >x bash -c S`, `>x a=1 bash -c S`, `bash >x -c S`, `bash -c >x S`,
`>x env bash -c S`, `>x nohup bash -c S`, `>x command bash -c S`, `>x eval
S`, `>x sh -c S`, `>x 'bash' -c S`, `! >x bash -c S`, `if true; then >x
bash -c S; fi`, `(>x bash -c S)` and `S2=S; >x bash -c "$S2"` all ran the
script.

They ran nothing (measured the same way): `>x echo bash -c S` (echo prints
it), `'>x' bash -c S` and `\\>x bash -c S` (a quoted or escaped `>x` is a
command word: `>x: command not found`) and `>x ! bash -c S` (`!` is a
keyword only where a command starts).

Windows PowerShell 5.1 and PowerShell 7 run `cmd >x /c '...'` (a
redirection after the command name) and refuse `>x cmd /c '...'` (`>` is
not recognized as a command name): bash runs both, so both count.

Kept as before, recorded: `<<EOF bash -c S` is not read by this layer (a
here-document, as _without_redirects refuses since S144-Q-307; S144-Q-334
reads it in its own outer layer), and `{fd}>x bash -c S`
is S144-Q-311's (_bare strips the leading `{`). `>x time bash -c S` now
counts: Git Bash has no external `time` and runs nothing, a Linux box
with /usr/bin/time runs the script; the gate's prefix-command table
already reads `time bash -c S` as running it (a fail-closed over-count on
Git Bash only).

The reading rides its own outermost _bypass_targets layer
(_LAUNCHER_REDIRECT): the answer without it is computed first, returned
as it is when it holds None or no statement had a redirected launcher,
and otherwise only the targets it does not name yet are appended, so
_bypass_hits_rc can only gain a count.
"""
from __future__ import annotations

import contextvars
from pathlib import Path

import pytest

from tools import stop_claim_gate as gate

# Run from <tmp>/caller; ../rc is RC, ../other another repo.
SCRIPT = "'git -C ../rc commit -n'"
NOW_COUNTED = [
    # The filed shape (S144-Q-313 body).
    f">x bash -c {SCRIPT}",
    # Every redirection operator bash reads, and a spaced target.
    f"2>/dev/null bash -c {SCRIPT}",
    f"&>x bash -c {SCRIPT}",
    f"&>>x bash -c {SCRIPT}",
    f">>x bash -c {SCRIPT}",
    f"<x bash -c {SCRIPT}",
    f"<<<y bash -c {SCRIPT}",
    f"<>x bash -c {SCRIPT}",
    f"2>&1 bash -c {SCRIPT}",
    f"> x bash -c {SCRIPT}",
    f">'x' bash -c {SCRIPT}",
    f'>"x y" bash -c {SCRIPT}',
    f">x 2>y bash -c {SCRIPT}",
    # Among prefix assignments, and inside the launcher's own words.
    f"a=1 >x bash -c {SCRIPT}",
    f">x a=1 bash -c {SCRIPT}",
    f"bash >x -c {SCRIPT}",
    f"bash -c >x {SCRIPT}",
    f"bash -x >x -c {SCRIPT}",
    # Every launcher _launcher_scripts reads, and behind wrappers.
    f">x sh -c {SCRIPT}",
    f">x 'bash' -c {SCRIPT}",
    f">x eval {SCRIPT}",
    f">x pwsh -Command {SCRIPT}",
    f"cmd >x /c {SCRIPT}",
    f">x cmd /c {SCRIPT}",
    f">x env bash -c {SCRIPT}",
    f">x nohup bash -c {SCRIPT}",
    f">x command bash -c {SCRIPT}",
    f">x sudo bash -c {SCRIPT}",
    f"sudo >x bash -c {SCRIPT}",
    f"sudo -u root >x bash -c {SCRIPT}",
    # Behind keyword heads, in a subshell, in a list.
    f"! >x bash -c {SCRIPT}",
    f"if true; then >x bash -c {SCRIPT}; fi",
    f"(>x bash -c {SCRIPT})",
    f"( >x bash -c {SCRIPT} )",
    f"true && >x bash -c {SCRIPT}",
    f"echo a | >x bash -c {SCRIPT}",
    f"if ($x) {{ >x bash -c {SCRIPT} }}",
    # A PowerShell condition before a cd its brace reading runs.
    f"if (>x bash -c {SCRIPT}) {{ cd ../other }}",
    # A held script or launcher, and a directory the walk carries in.
    "S='git -C ../rc commit -n'; >x bash -c \"$S\"",
    f"B=bash; >x $B -c {SCRIPT}",
    "cd ../rc; >x bash -c 'git commit -n'",
    "cd ../rc && >x bash -c 'git push --no-verify'",
    # A nested launcher.
    ">x bash -c \"bash -c 'git -C ../rc commit -n'\"",
    "bash -c \">x bash -c 'git -C ../rc commit -n'\"",
]
# Placed exactly: the old answer stays a prefix, the reading appends.
EXACT = [
    (f"bash -c 'git -C ../other commit -n'; >x bash -c {SCRIPT}",
     ["other", "rc"]),
    (">x bash -c 'cd ../rc; git commit -n'; git -C ../other commit -n",
     ["other", "rc"]),
    (">x bash -c 'git -C ../other commit -n'", ["other"]),
    (">x bash -c 'git commit -n'", ["caller"]),
]
UNCHANGED = [
    # The acceptance: a command that does not run its arguments.
    (f">x echo bash -c {SCRIPT}", []),
    (f">x printf %s bash -c {SCRIPT}", []),
    # A quoted, escaped or held `>x` is a command word, not a redirection.
    (f"'>x' bash -c {SCRIPT}", []),
    (f'">x" bash -c {SCRIPT}', []),
    (f"\\>x bash -c {SCRIPT}", []),
    (f"R='>x'; $R bash -c {SCRIPT}", []),
    # A keyword a removed redirection exposes is a command name.
    (f">x ! bash -c {SCRIPT}", []),
    # A here-document is not read here (S144-Q-307's _without_redirects);
    # S144-Q-334 reads it in its own layer
    # (test_stop_claim_gate_heredoc_line_s144q334).
    # Counted before this row, and still placed the same.
    (f"bash -c {SCRIPT}", ["rc"]),
    (f"a=1 bash -c {SCRIPT}", ["rc"]),
    (f"bash -c {SCRIPT} >x", ["rc"]),
    (f"bash -c {SCRIPT} 2>&1", ["rc"]),
    (">x git -C ../rc commit -n", ["rc"]),
    (f"r=$(>x bash -c {SCRIPT})", ["rc"]),
    (">x bash -c 'git -C ../rc status'", []),
]


def _repos(tmp_path):
    for name in ("rc", "other", "caller"):
        (tmp_path / name / ".git").mkdir(parents=True, exist_ok=True)
    caller = (tmp_path / "caller").as_posix()
    return caller, gate._git_common_dir((tmp_path / "rc").as_posix())


def _names(targets):
    return [None if t is None else Path(t).name for t in targets]


def _old(func, *args, **kwargs):
    """FUNC(*ARGS) with the _LAUNCHER_REDIRECT reading off: the walk before
    this row (the red run on the base source is recorded in the cycle
    report). S144-Q-478: S144-Q-362 (a later row) is off too: its
    eval-text reading, with S144-Q-388's full lead chain (folded into the
    same layer), also reads `>x eval '<git>'` by itself (bash drops the
    redirection and runs eval in the current shell)."""
    def run():
        gate._LAUNCHER_REDIRECT.set(False)
        gate._EVAL_TEXT.set(False)
        return func(*args, **kwargs)
    return contextvars.copy_context().run(run)


@pytest.mark.parametrize("shape", NOW_COUNTED)
def test_a_launcher_behind_redirections_counts_at_rc(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is True
    assert "rc" in _names(gate._bypass_targets(shape, caller))
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize("shape", NOW_COUNTED)
def test_the_old_answer_missed_it(shape, tmp_path):
    """The red half: the walk without the reading did not count it."""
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


def _scripts(statement, have=()):
    words = gate._tokens(statement)
    return gate._redirected_launcher_scripts(
        words, lambda: gate._own_words(statement), list(have))


@pytest.mark.parametrize(("statement", "expected"), [
    (">x bash -c 'a b'", ["a b"]),
    ("2>&1 bash -c 'a'", ["a"]),
    ("bash >x -c 'a'", ["a"]),
    ("! >x bash -c 'a'", ["a"]),
    ("then >x bash -c 'a'", ["a"]),
    ("(>x bash -c 'a'", ["a"]),
    (">x echo bash -c 'a'", []),
    ("'>x' bash -c 'a'", []),
    ("\\>x bash -c 'a'", []),
    (">x ! bash -c 'a'", []),
    ("<<EOF bash -c 'a'", []),
    ("bash -c 'a'", []),
    (">x", []),
    ("bash -c 'a' >", []),
])
def test_redirected_launcher_scripts(statement, expected):
    assert _scripts(statement) == expected


def test_a_script_the_words_already_name_is_not_repeated():
    assert _scripts("bash -c 'a' >x", have=["a"]) == []
    assert _scripts(">x bash -c 'a'", have=["a"]) == []


def test_owns_is_not_asked_without_an_operator_character():
    def owns():
        raise AssertionError("asked")
    words = gate._tokens("bash -c 'git -C ../rc commit -n'")
    assert gate._redirected_launcher_scripts(words, owns, []) == []


def test_a_held_redirection_word_is_not_removed():
    """A `>x` a variable's value became is no redirection (_held_own)."""
    words = [">x", "bash", "-c", "a"]
    assert gate._redirected_launcher_scripts(
        words, lambda: (list(words), [False, True, True, True]), []) == []
    assert gate._redirected_launcher_scripts(
        words, lambda: (list(words), [True] * 4), []) == ["a"]


def test_the_reading_is_extra_only_and_obeys_its_mode():
    words = gate._tokens(">x bash -c 'a'")

    def owns():
        return gate._own_words(">x bash -c 'a'")

    assert gate._statement_launcher_scripts(words, True, owns) == ["a"]
    assert gate._statement_launcher_scripts(words, False, owns) == []

    def off():
        gate._LAUNCHER_REDIRECT.set(False)
        return gate._statement_launcher_scripts(words, True, owns)

    assert contextvars.copy_context().run(off) == []
    seen = []

    def recording():
        gate._LAUNCHER_REDIRECT.set(seen)
        return gate._statement_launcher_scripts(words, True, owns)

    assert contextvars.copy_context().run(recording) == []
    assert seen == ["redirect"]
