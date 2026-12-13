"""S144-Q-264: a later git word that echo / printf only PRINTS is not placed.

Filed (s144 queue cycle 366, verifier-found): the S144-Q-261 (b) late pass
places every later git-named word of a statement, so run from outside RC,
`git -C ../other commit -n; echo sudo -u git git -C ../rc commit -n` was
placed ['other', 'rc'] and `_bypass_hits_rc` was True, though the echo
statement runs nothing. The S144-Q-261 (a) late predicate counted the
echo statement alone too (`echo sudo -u git git -C ../rc commit -n` ->
[None]), and the S144-Q-272 held reading and the late pass did the same
for the variable forms (`G=git; ...; echo sudo -u $G $G -C ../rc commit
-n`, `m="sudo -u $G $G -C ../rc commit -n"; ...; echo $m`).

A count REMOVAL, under the s144 queue cycle 396 ruling (B): only where the
shell provably runs nothing. So the later git words of an `echo` /
`printf` statement are skipped only when the WHOLE command is plain
(_print_only_command): no substitution, group, pipe, redirect,
background, brace or CR anywhere in it (`echo $(..)`, PowerShell `echo
(..)`, `echo .. | bash`, `echo .. > s.sh; bash s.sh` stay counted), no
`printf -v`, and every statement is a bare assignment or headed by a
plain `git`, `echo`, `printf`, `cd`, `pwd`, `true`, `false` or `:` word
(`$E ..`, `./echo ..`, `command echo ..`, `then echo ..`, `$m` stay
counted). Every answer outside that set is unchanged.

Not this row (kept, pinned below): the FIRST git word of an echo
argument list (`echo git -C <rc> commit -n`) is read by the first-word
walk, whose answers the row keeps as the prefix (filed S144-Q-296). A
`--no-verify` echo is still counted by the pre-RM-698 whole-text rule.

The live half re-measures the reason on this box: PowerShell and bash
`echo` / `printf` print a later `git --version` instead of running it.

Reverses if: a shell is measured running an echo / printf argument with
none of the refused characters in the command (then that shape goes back
to counted), or the gate stops reading the late git words at all.
"""
from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

from tests import _git_bash as _gb
from tools import stop_claim_gate as gate

# Run from <tmp>/caller; ../rc is RC, ../other another repo.
# The later git word only an echo / printf prints is placed nowhere.
DROPPED = [
    ("git -C ../other commit -n; echo sudo -u git git -C ../rc commit -n",
     ["other"]),
    ("git -C ../other commit -n; printf x sudo -u git git -C ../rc commit -n",
     ["other"]),
    ("git -C ../other commit -n; echo git git -C ../rc commit -n", ["other"]),
    ("git -C ../other commit -n\necho sudo -u git git -C ../rc commit -n",
     ["other"]),
    ("cd ../other; git commit -n; echo sudo -u git git -C ../rc commit -n",
     ["other"]),
    ("G=git; git -C ../other commit -n; echo sudo -u $G $G -C ../rc commit -n",
     ["other"]),
    ('G=git; m="sudo -u $G $G -C ../rc commit -n"; git -C ../other commit -n;'
     " echo $m", ["other"]),
    # The pre-RM-698 whole-text rule still places this one (at caller); only
    # the late placement at RC goes.
    ("git -C ../other commit -n; echo sudo -u git git -C ../rc push"
     " --no-verify", ["other", "caller"]),
]
# An echo / printf statement alone: nothing runs, nothing is counted.
NOT_COUNTED = [
    "echo sudo -u git git -C ../rc commit -n",
    "printf '%s\\n' sudo -u git git -C ../rc commit -n",
    "G=git; echo sudo -u $G $G -C ../rc commit -n",
    'G=git; m="sudo -u $G $G -C ../rc commit -n"; echo $m',
]
# Unchanged: the shell may run the git word, or the gate cannot tell.
KEPT = [
    ("git -C ../other commit -n; echo $(sudo -u git git -C ../rc commit -n)",
     ["other", "rc"]),
    ("git -C ../other commit -n; echo `sudo -u git git -C ../rc commit -n`",
     ["other", "rc"]),
    ("git -C ../other commit -n; echo (sudo -u git git -C ../rc commit -n)",
     ["other", "rc"]),
    ("git -C ../other commit -n; echo sudo -u git git -C ../rc commit -n"
     " | bash", ["other", "rc"]),
    ("git -C ../other commit -n; echo sudo -u git git -C ../rc commit -n"
     " > s.sh; bash s.sh", ["other", "rc"]),
    ("printf -v c '%s ' sudo -u git git -C ../rc commit -n;"
     " git -C ../other commit -n; $c", ["other", "rc"]),
    ("E=echo; git -C ../other commit -n; $E sudo -u git git -C ../rc"
     " commit -n", ["other", "rc"]),
    ("git -C ../other commit -n; ./echo sudo -u git git -C ../rc commit -n",
     ["other", "rc"]),
    ("git -C ../other commit -n; command echo sudo -u git git -C ../rc"
     " commit -n", ["other", "rc"]),
    ("git -C ../other commit -n; if true; then echo sudo -u git git -C ../rc"
     " commit -n; fi", ["other", "rc"]),
    ('G=git; m="sudo -u $G $G -C ../rc commit -n"; git -C ../other commit -n;'
     " echo $m; $m", ["other", "rc", "rc"]),
    ("git -C ../other commit -n; echo a\rsudo -u git git -C ../rc commit -n",
     ["other", "rc"]),
    # Wrappers and launchers run the git word: still placed.
    ("git -C ../other commit -n; sudo -u git git -C ../rc commit -n",
     ["other", "rc"]),
    ("git -C ../other commit -n; time sudo -u git git -C ../rc commit -n",
     ["other", "rc"]),
    ("git -C ../other commit -n; nice git git -C ../rc commit -n",
     ["other", "rc"]),
    ("git -C ../other commit -n; echo x && sudo -u git git -C ../rc"
     " commit -n", ["other", "rc"]),
    ("git -C ../other commit -n; echo x | sudo -u git git -C ../rc"
     " commit -n", ["other", "rc"]),
    # The first git word of an echo argument list: not this row (S144-Q-296).
    ("git -C ../other commit -n; echo git -C ../rc commit -n",
     ["other", "rc"]),
    ("echo git -C ../rc commit -n", ["rc"]),
    ("G=git; echo $G -C ../rc commit -n", ["rc"]),
]


def _repos(tmp_path):
    for name in ("rc", "other", "caller"):
        (tmp_path / name / ".git").mkdir(parents=True, exist_ok=True)
    caller = (tmp_path / "caller").as_posix()
    return caller, gate._git_common_dir((tmp_path / "rc").as_posix())


def _names(targets):
    return [None if t is None else Path(t).name for t in targets]


@pytest.mark.parametrize(("shape", "expected"), DROPPED)
def test_a_printed_later_git_word_is_not_placed(shape, expected, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is True
    assert _names(gate._bypass_targets(shape, caller)) == expected
    assert gate._bypass_hits_rc(shape, caller, rc_common) is False


@pytest.mark.parametrize("shape", NOT_COUNTED)
def test_a_printed_later_git_word_alone_is_not_counted(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is False
    assert gate._bypass_targets(shape, caller) == []
    assert gate._bypass_hits_rc(shape, caller, rc_common) is False


@pytest.mark.parametrize(("shape", "expected"), KEPT)
def test_a_git_word_the_shell_may_run_stays_placed(shape, expected,
                                                   tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is True
    assert _names(gate._bypass_targets(shape, caller)) == expected
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


def test_print_only_command_refuses_each_unsafe_shape():
    plain = "git -C ../other commit -n; echo sudo -u git git -C ../rc commit -n"
    assert gate._print_only_command(plain) is True
    # Every head stays plain, so only the character refusal can say False.
    for unsafe in ("$(true)", "`true`", "(true)", "| true", "> s.sh",
                   "< s.sh", "& true", "&& true", "${x@P}", "\rtrue",
                   "\\\ntrue", '"a\\" b"', "'a\\' b'", "\x85true"):
        assert gate._print_only_command(plain + " " + unsafe) is False, unsafe
    for safe in ("x", '"a b"', "'a b'", "-n", "$G", "a\\b"):
        assert gate._print_only_command(plain + " " + safe) is True, safe
    for head in ("$E x", "./echo x", "command echo x", "then echo x",
                 "eval x", "bash x", "printf -v c x", "printf -vc x"):
        assert gate._print_only_command(plain + "; " + head) is False, head


# --- live: the shells print a later git word instead of running it --------

_PROBE = "sudo -u git git --version"


def _no_window():
    return {"creationflags": 0x08000000} if os.name == "nt" else {}


def _shells():
    found = []
    for name in ("powershell", "pwsh"):
        path = shutil.which(name)
        if path:
            found.append(pytest.param(
                [path, "-NoProfile", "-NonInteractive", "-Command"], id=name))
    bash = _gb.git_bash()
    if bash:
        found.append(pytest.param([bash, "-c"], id="bash"))
    else:  # loud, never a silent drop (s192 P4)
        found.append(pytest.param(
            "nobash", id="bash-missing",
            marks=pytest.mark.skip(reason=_gb.skip_reason())))
    return found or [pytest.param(None, id="none")]


@pytest.mark.parametrize("argv", _shells())
def test_the_shell_prints_a_later_git_word(argv):
    if argv is None:
        pytest.skip("no PowerShell or bash on this box")
    if shutil.which("git") is None:
        pytest.skip("no git on PATH: the probe cannot tell a run")

    def run(line):
        done = subprocess.run([*argv, line], capture_output=True, text=True,
                              timeout=120, check=False, **_no_window())
        return done.stdout + done.stderr

    # Positive control: this shell can run git and the probe sees it.
    if "git version" not in run("git --version"):
        pytest.skip("git does not run in this shell")
    lines = ["echo " + _PROBE]
    if argv[-1] == "-c":
        lines.append("printf '%s\\n' " + _PROBE)
    for line in lines:
        out = run(line)
        assert "git version" not in out, (line, out)
        assert "--version" in out, (line, out)
