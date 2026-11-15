"""S144-Q-310: a cd behind a bash keyword or builtin head that runs it in
the CURRENT shell (`time cd <rc>`, `builtin cd <rc>`, `command cd <rc>`,
a case arm `x) cd <rc>`) moves the walk's directory.

Measured with Git Bash (`bash -c '<shape> sub; echo $PWD'` from a parent
directory): `time cd sub`, `time -p cd sub`, `time -- cd sub`, `time -p --
cd sub`, `time ! cd sub`, `time time cd sub`, `time r=x cd sub`, `time
>/dev/null cd sub`, `builtin cd sub`, `builtin -- cd sub`, `builtin
pushd sub`, `command cd sub`, `command -p cd sub`, `command -p -p cd
sub`, `command -pp cd sub`, `command -p -- cd sub`, `command -- cd sub`, `command builtin cd
sub`, `builtin command cd sub`, `time command cd sub`, `r=x builtin cd
sub`, `r=x command cd sub`, `>/dev/null builtin cd sub`, `builtin
>/dev/null cd sub`, `case x in x) cd sub;; esac`, `case x in (x) cd
sub;; esac`, `case x in x ) cd sub;; esac` and `case x in a|b) true;;
x) cd sub;; esac` all end in `sub`.

They stay where they were (measured the same way): `sudo cd sub`, `env
cd sub`, `nohup cd sub` (an external cd in a child, or none: there is no
cd binary on the PATH), `command -v cd sub`, `command -V cd`, `command
-pv cd`, `command -pV cd`, `command -p- cd sub`, `command -- -p cd sub`,
`time -pp cd sub`, `builtin -pp cd sub`, `builtin -p cd sub`, `builtin -- -- cd
sub`, `builtin r=x cd sub`, `command r=x cd sub`, `command time cd sub`
(an external time), `r=x time cd sub` (`time` is a keyword only at a
pipeline's start), `time -v cd sub`, `time -p -p cd sub`, `time -- -p cd
sub`, `Builtin cd sub`, `BUILTIN cd sub`, `Command cd sub`, `TIME cd sub`
(bash reads these words case-sensitively) and `case x in y) cd sub;;
esac` (the arm does not run).

Windows PowerShell 5.1 and PowerShell 7 run none of these heads: `time`,
`builtin` and `command` are unknown command names (the directory stays,
measured), and a case statement is a ParserError (nothing runs). The gate
reads both shells' commands, so the directory after such a statement is
UNKNOWN (None, fail closed), as for a cd behind prefix assignments
(S144-Q-303) or a keyword head (S144-Q-153). A case arm runs only when its
pattern matches, so it is unknown in bash too.

The reading rides the S144-Q-303 _PREFIX_CD layer (_prefixed_cd): the
answer without it is computed first, returned as it is when it holds None,
and otherwise only the targets it does not name yet are appended, so
_bypass_hits_rc can only gain a count.
"""
from __future__ import annotations

import contextvars
from pathlib import Path

import pytest

from tools import stop_claim_gate as gate

# Run from <tmp>/caller; ../rc is RC, ../other another repo.
NOW_COUNTED = [
    # The filed shapes (S144-Q-310 body) and their `r=x` twins.
    "time cd ../rc; git commit -n",
    "builtin cd ../rc; git commit -n",
    "command cd ../rc; git commit -n",
    "case x in x) cd ../rc; git commit -n;; esac",
    "case x in x) cd ../rc;; esac; git commit -n",
    "time r=x cd ../rc; git commit -n",
    "r=x builtin cd ../rc; git commit -n",
    "r=x command cd ../rc; git commit -n",
    # Head options bash reads.
    "time -p cd ../rc; git commit -n",
    "time -- cd ../rc; git commit -n",
    "time -p -- cd ../rc; git commit -n",
    "time ! cd ../rc; git commit -n",
    "! time cd ../rc; git commit -n",
    "time time cd ../rc; git commit -n",
    "builtin -- cd ../rc; git commit -n",
    "command -p cd ../rc; git commit -n",
    "command -p -p cd ../rc; git commit -n",
    "command -p -- cd ../rc; git commit -n",
    "command -- cd ../rc; git commit -n",
    "command -pp cd ../rc; git commit -n",
    "command -ppp -p -- cd ../rc; git commit -n",
    # Chained heads, and redirections among them.
    "command builtin cd ../rc; git commit -n",
    "builtin command cd ../rc; git commit -n",
    "time command cd ../rc; git commit -n",
    "time builtin cd ../rc; git commit -n",
    ">/dev/null builtin cd ../rc; git commit -n",
    "builtin >/dev/null cd ../rc; git commit -n",
    "command 2>/dev/null cd ../rc; git commit -n",
    "time >/dev/null cd ../rc; git commit -n",
    # Every cd word, and the directory pops.
    "builtin pushd ../rc; git commit -n",
    "builtin popd; git commit -n",
    "command chdir ../rc; git commit -n",
    "time cd; git commit -n",
    # Case arms: in any position, any pattern form.
    "case x in (x) cd ../rc;; esac; git commit -n",
    "case x in x ) cd ../rc;; esac; git commit -n",
    "case x in a|b) cd ../rc;; esac; git commit -n",
    "case x in y) true;; x) cd ../rc;; esac; git commit -n",
    "case x in\nx) cd ../rc;;\nesac\ngit commit -n",
    "case $v in *) cd ../rc ;; esac; git commit -n",
    "case x in x) builtin cd ../rc;; esac; git commit -n",
    "case x in x) r=x cd ../rc;; esac; git commit -n",
    # In a list, behind a keyword head, then a held command or launcher.
    "builtin cd ../rc && git commit -n",
    "if true; then builtin cd ../rc; fi; git commit -n",
    "builtin cd ../rc; G=git; $G commit -n",
    "command cd ../rc; bash -c 'git commit -n'",
    "time cd ../rc; C='git commit -n'; sudo $C",
]
# Bash runs these at ../rc/../other = <tmp>/other, PowerShell at
# <caller>/../other = <tmp>/other: the same place, but the walk keeps one
# HERE, so the relative path from an unknown HERE is None (fail closed).
FAIL_CLOSED_OVER_COUNT = [
    "builtin cd ../rc; git -C ../other commit -n",
]
UNCHANGED = [
    # A child process runs the cd (or none runs): the directory stays.
    ("sudo cd ../rc; git commit -n", ["caller"]),
    ("env cd ../rc; git commit -n", ["caller"]),
    ("nohup cd ../rc; git commit -n", ["caller"]),
    # `command -v` / `-V` print; an option bash refuses runs nothing.
    ("command -v cd ../rc; git commit -n", ["caller"]),
    ("command -V cd; git commit -n", ["caller"]),
    ("command -pv cd; git commit -n", ["caller"]),
    ("command -- -p cd ../rc; git commit -n", ["caller"]),
    ("command -pV cd; git commit -n", ["caller"]),
    ("command -vp cd; git commit -n", ["caller"]),
    ("command -p- cd ../rc; git commit -n", ["caller"]),
    ("time -pp cd ../rc; git commit -n", ["caller"]),
    ("builtin -pp cd ../rc; git commit -n", ["caller"]),
    ("builtin -p cd ../rc; git commit -n", ["caller"]),
    ("builtin -- -- cd ../rc; git commit -n", ["caller"]),
    ("time -v cd ../rc; git commit -n", ["caller"]),
    ("time -p -p cd ../rc; git commit -n", ["caller"]),
    ("time -- -p cd ../rc; git commit -n", ["caller"]),
    # An assignment after builtin / command is the command name.
    ("builtin r=x cd ../rc; git commit -n", ["caller"]),
    ("command r=x cd ../rc; git commit -n", ["caller"]),
    # `time` is a keyword only at a pipeline's start.
    ("command time cd ../rc; git commit -n", ["caller"]),
    ("builtin time cd ../rc; git commit -n", ["caller"]),
    # Bash reads the head words case-sensitively.
    ("Builtin cd ../rc; git commit -n", ["caller"]),
    ("COMMAND cd ../rc; git commit -n", ["caller"]),
    ("TIME cd ../rc; git commit -n", ["caller"]),
    # Not a cd behind the head, or the cd is an argument.
    ("builtin echo cd ../rc; git commit -n", ["caller"]),
    ("echo time cd ../rc; git commit -n", ["caller"]),
    ("case x in x) echo cd ../rc;; esac; git commit -n", ["caller"]),
    ("case x in", []),
    # No bypass after it: nothing is placed.
    ("builtin cd ../rc; git commit -m x", []),
    # A plain cd is unchanged.
    ("cd ../rc; git commit -n", ["rc"]),
    # The old answer held None: it is kept exactly.
    ("cd $X; builtin cd ../rc; git commit -n", [None]),
]
EXACT = [
    ("builtin cd ../rc; git commit -n", ["caller", None]),
    ("time cd ../rc; git commit -n", ["caller", None]),
    ("case x in x) cd ../rc;; esac; git commit -n", ["caller", None]),
    ("cd ../rc; command cd ../other; git commit -n", ["rc", None]),
    ("builtin cd ../rc; git -C ../other commit -n", ["other", None]),
    # Only statements after the cd move; one before it keeps HERE.
    ("git -C ../other commit -n; builtin cd ../rc; git commit -n",
     ["other", "caller", None]),
    # A cd in a subshell does not move the statements after it; the
    # reading does not scope the subshell, so None is appended (a
    # fail-closed over-count, as S144-Q-303 already gives
    # `(r=x cd ../rc); git -C ../other commit -n`).
    ("(builtin cd ../rc); git -C ../other commit -n", ["other", None]),
    ("(r=x cd ../rc); git -C ../other commit -n", ["other", None]),
]


def _repos(tmp_path):
    for name in ("rc", "other", "caller"):
        (tmp_path / name / ".git").mkdir(parents=True, exist_ok=True)
    caller = (tmp_path / "caller").as_posix()
    return caller, gate._git_common_dir((tmp_path / "rc").as_posix())


def _names(targets):
    return [None if t is None else Path(t).name for t in targets]


def _old(func, *args, **kwargs):
    """FUNC(*ARGS) with the _PREFIX_CD reading off: for these shapes, the
    walk before this row (S144-Q-303 placed none of them; the red run on
    the base source is recorded in the cycle report)."""
    def run():
        gate._PREFIX_CD.set(False)
        return func(*args, **kwargs)
    return contextvars.copy_context().run(run)


@pytest.mark.parametrize("shape", NOW_COUNTED + FAIL_CLOSED_OVER_COUNT)
def test_a_cd_behind_a_current_shell_head_counts_at_rc(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is True
    assert None in gate._bypass_targets(shape, caller)
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize("shape", NOW_COUNTED + FAIL_CLOSED_OVER_COUNT)
def test_the_old_answer_missed_it(shape, tmp_path):
    """The red half: the walk without the reading placed it off RC."""
    caller, rc_common = _repos(tmp_path)
    assert None not in _old(gate._bypass_targets, shape, caller)
    assert _old(gate._bypass_hits_rc, shape, caller, rc_common) is False


@pytest.mark.parametrize(("shape", "expected"), EXACT + UNCHANGED)
def test_each_statement_is_placed_where_it_runs(shape, expected, tmp_path):
    caller, _rc_common = _repos(tmp_path)
    assert _names(gate._bypass_targets(shape, caller)) == expected


@pytest.mark.parametrize(("shape", "expected"), UNCHANGED)
def test_the_old_answer_already_held_these(shape, expected, tmp_path):
    caller, _rc_common = _repos(tmp_path)
    assert _names(_old(gate._bypass_targets, shape, caller)) == expected


@pytest.mark.parametrize(
    "shape",
    NOW_COUNTED + FAIL_CLOSED_OVER_COUNT
    + [shape for shape, _expected in EXACT + UNCHANGED],
)
def test_the_old_answer_is_a_prefix(shape, tmp_path):
    """_bypass_hits_rc can only gain a count: the answer without the
    reading is a prefix of the new one, and _has_bypass is unchanged."""
    caller, rc_common = _repos(tmp_path)
    old = _old(gate._bypass_targets, shape, caller)
    new = gate._bypass_targets(shape, caller)
    assert new[:len(old)] == old
    assert gate._has_bypass(shape) is _old(gate._has_bypass, shape)
    if _old(gate._bypass_hits_rc, shape, caller, rc_common):
        assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize(("words", "expected"), [
    # Current-shell heads, their options and chains.
    (["time", "cd", "x"], True),
    (["time", "-p", "--", "cd", "x"], True),
    (["time", "!", "cd", "x"], True),
    (["time", "time", "-p", "cd", "x"], True),
    (["time", "r=x", "cd", "x"], True),
    (["builtin", "cd", "x"], True),
    (["builtin", "--", "pushd", "x"], True),
    (["builtin", "popd"], True),
    (["command", "-p", "-p", "--", "cd", "x"], True),
    (["command", "-pp", "cd", "x"], True),
    (["command", "-p-", "cd", "x"], False),
    (["command", "-", "cd", "x"], False),
    (["command", "-pv", "cd", "x"], False),
    (["time", "-pp", "cd", "x"], False),
    (["command", "builtin", "Set-Location", "x"], True),
    (["r=x", "command", "cd", "x"], True),
    (["time", "command", "cd", "x"], True),
    # Case arms.
    (["case", "x", "in", "x)", "cd", "y"], True),
    (["case", "x", "in", "(x)", "cd", "y"], True),
    (["x)", "cd", "y"], True),
    (["x", ")", "cd", "y"], True),
    (["*)", "builtin", "cd", "y"], True),
    (["x)", "{", "cd", "y"], True),
    # Not a cd bash runs in the current shell.
    (["time", "-v", "cd", "x"], False),
    (["time", "-p", "-p", "cd", "x"], False),
    (["time", "--", "-p", "cd", "x"], False),
    (["builtin", "-p", "cd", "x"], False),
    (["builtin", "--", "--", "cd", "x"], False),
    (["builtin", "r=x", "cd", "x"], False),
    (["builtin", "time", "cd", "x"], False),
    (["command", "-v", "cd"], False),
    (["command", "-pv", "cd"], False),
    (["command", "--", "-p", "cd", "x"], False),
    (["command", "time", "cd", "x"], False),
    (["r=x", "time", "cd", "x"], False),
    (["Builtin", "cd", "x"], False),
    (["TIME", "cd", "x"], False),
    (["sudo", "cd", "x"], False),
    (["env", "cd", "x"], False),
    (["builtin"], False),
    (["time"], False),
    (["case", "x", "in"], False),
    (["case", "x", "in", "x)", "echo", "cd"], False),
    (["x)"], False),
    ([")", "cd", "x"], False),
    (["cd", "x"], False),
])
def test_prefixed_cd_reads_current_shell_heads(words, expected):
    assert gate._prefixed_cd([words]) is expected


def test_the_s144q303_reading_is_unchanged():
    """A cd behind whole prefix assignments is still read."""
    assert gate._prefixed_cd([["r=x", "cd", "x"]]) is True
    assert gate._prefixed_cd([["export", "r=x", "cd", "x"]]) is False
