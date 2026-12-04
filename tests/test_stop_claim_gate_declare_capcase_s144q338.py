"""S144-Q-338: a declaration's `-c` (capitalize) attribute letter is read,
so `declare -c G=gIT; $G -C <rc> commit -n` counts at RC.

_DECLARE_OPTIONS left `c` out of declare / typeset, so _declare_reads
refused the whole command and the walk held nothing for G: the filed
shape gave [] (a miss, fail open), though _declare_value already
capitalized a value for the single `-c` attribute.

Measured on this host (Windows) with Git Bash 5.2.37 (`bash -c
'<shape>'` from <tmp>/caller with a `git` stub first on PATH that prints
its argv): `declare -c G=gIT` held `Git` and `$G -C ../rc commit -n` ran
git with `-C ../rc commit -n`; the same for `typeset -c`, `declare -gc`,
`declare +c` (removes it: `git` held as written), `declare -uc` / `-lc`
(two case letters: held as written, `gIT` / `GIT`, and git still ran:
the file system finds git.exe in any case, S144-Q-328), `command` /
`builtin` leads, a quoted `'-c'` / `-'c'` option word, a quoted
`dec'l'are`, `G+=` appends, a
substitution body and a function-body `local -c` / `declare -c`.
`readonly -c` and `export -c` are refused ("invalid option"), `local -c`
outside a function is refused, `declare -cp` sets nothing, `declare -cq`
is refused. A `-c` value capitalizes the WHOLE string once: `declare -c
M='gIT -C'` held `Git -c`.

The fix (_DECLARE_CAPCASE, the outermost layer of both readers):
_declare_options gives declare / typeset (and a function-body `local`)
the `c` letter. Such a value can REPLACE a counted one (`F=--no-verify;
declare -c F=x; git -C <rc> commit $F` ran `commit X`), so _has_bypass
walks with it off first (the answer before S144-Q-338 exactly) and again
only for a command _declare_capcase_hint names, and _bypass_targets
keeps that answer as a prefix (_bypass_targets_capcase).

Kept as decided (each with its Reverses-if):
- `declare -c C='git -C ../rc commit -n'; $C` holds `Git -c ../rc commit
  -n` (bash ran `-c ../rc commit -n`; real git refuses `-c ../rc`:
  "invalid key", rc 128, measured), and the walk now reads it as its
  plain twin `git -c ../rc commit -n` is read before this row: counted
  at the caller, an over-count, fail closed. Reverses if: the twin's
  over-count is fixed (then both read []).
- A later plain assignment to a `-c` name (`declare -c G; G=gIT; $G`)
  already counted before this row (the held `gIT` is a git word in any
  case), so the persisting attribute is not tracked. Reverses if: a
  shape is measured where the persisting attribute alone forms a git
  word (none can: the case letters never add a letter).
- A git word formed only by joining held values (`G=g; declare -c
  G+=IT; $G`, and with no declaration at all `G=g; G+=it; $G` or
  `G=gi; H=t; $G$H`) is still a miss: no git word is written, so no
  precheck sends it to the walk. Not this root; filed as S144-Q-350.
  Reverses if: that row ships.
"""
from __future__ import annotations

import contextvars
from pathlib import Path

import pytest

from tools import stop_claim_gate as gate

# Run from <tmp>/caller; ../rc is RC, ../other another repo.
NOW_COUNTED = [
    # The filed shape (S144-Q-338 body) and its declaration siblings.
    "declare -c G=gIT; $G -C ../rc commit -n",
    "typeset -c G=gIT; $G -C ../rc commit -n",
    "declare -gc G=gIT; ${G} -C ../rc commit -n",
    "declare -c G=GIT; $G -C ../rc commit -n",
    "declare -c G=gIT G2=x; $G -C ../rc commit -n",
    "declare '-c' G=gIT; $G -C ../rc commit -n",
    "declare -'c' G=gIT; $G -C ../rc commit -n",
    "dec'l'are -c G=gIT; $G -C ../rc commit -n",
    "declare -c 'G=gIT'; $G -C ../rc commit -n",
    "declare -c G+=gIT; $G -C ../rc commit -n",
    # `+c` removes the letter: the value as written.
    "declare +c G=git; $G -C ../rc commit -n",
    # Two case letters leave the value as written (still a git word).
    "declare -uc K=gIT; $K -C ../rc commit -n",
    "declare -lc L=GIT; $L -C ../rc commit -n",
    # Behind a lead, a launcher, a substitution body, a function body.
    "command declare -c G=gIT; $G -C ../rc commit -n",
    "builtin declare -c G=gIT; $G -C ../rc commit -n",
    "bash -c 'declare -c G=gIT; $G -C ../rc commit -n'",
    "declare -c G=gIT; r=$($G -C ../rc commit -n)",
    "f(){ local -c W=gIT; $W -C ../rc commit -n; }; f",
    "f(){ declare -c W=gIT; $W -C ../rc commit -n; }; f",
]
# Placed exactly: each statement where it runs.
EXACT = [
    ("declare -c G=gIT; cd ../other; $G commit -n", ["other"]),
    ("declare -c G=gIT; $G -C ../other commit -n", ["other"]),
    # A flag the legacy walk cannot place stays fail closed, as its
    # `declare -l` twin is (S144-Q-328).
    ("declare -c G=gIT; cd ../rc; $G push --no-verify", [None]),
    # Read as its plain twin `git -c ../rc commit -n` (docstring).
    ("declare -c C='git -C ../rc commit -n'; $C", ["caller"]),
    ("declare -c M='gIT -C'; $M ../rc commit -n", ["caller"]),
]
UNCHANGED = [
    # bash refuses it, sets nothing, or holds no git command.
    ("readonly -c G=gIT; $G -C ../rc commit -n", []),
    ("export -c G=gIT; $G -C ../rc commit -n", []),
    ("local -c G=gIT; $G -C ../rc commit -n", []),
    ("declare -cp G=gIT; $G -C ../rc commit -n", []),
    ("declare -cq G=gIT; $G -C ../rc commit -n", []),
    ("declare -c G=true; $G -C ../rc commit -n", []),
    ("declare -c G=gIT; G=true; $G -C ../rc commit -n", []),
    ("declare -c G=gIT; $G -C ../rc status", []),
    ("declare -c G=gIT; echo $G -C ../rc", []),
    # A `-c` value REPLACES a counted one (bash ran `commit X`); the
    # answer before this row (fail closed) is kept as the prefix.
    ("F=--no-verify; declare -c F=x; git -C ../rc commit $F", [None]),
    ("declare -c F=--no-verify; git -C ../rc commit $F", [None]),
    # The same with a placed count: the walk taking `-c` alone does not
    # count it, so only the answer before this row does (kept, an
    # over-count by that answer's own reading).
    ("F=-n; declare -c F=x; git -C ../rc commit $F", ["rc"]),
    # A `-c` declaration REPLACING an earlier declaration's value: the
    # walk taking `-c` holds X and counts nothing (both S144-Q-315
    # readings agree), so only the walk refusing it counts.
    ("declare C='git -C ../rc commit -n'; declare -c C=x; $C", ["rc"]),
    ("declare F=-n; declare -c F=x; git -C ../rc commit $F", ["rc"]),
    ("declare C='git -C ../rc push --no-verify'; declare -c C=x; $C",
     ["rc"]),
    # Counted before this row, and still placed the same.
    ("declare -c G; G=gIT; $G -C ../rc commit -n", ["rc"]),
    ("declare -l G=GIT; $G -C ../rc commit -n", ["rc"]),
    ("declare G=git; $G -C ../rc commit -n", ["rc"]),
    ("git -C ../rc commit -n", ["rc"]),
    ("git -c ../rc commit -n", ["caller"]),
]


def _repos(tmp_path):
    for name in ("rc", "other", "caller"):
        (tmp_path / name / ".git").mkdir(parents=True, exist_ok=True)
    caller = (tmp_path / "caller").as_posix()
    return caller, gate._git_common_dir((tmp_path / "rc").as_posix())


def _names(targets):
    return [None if t is None else Path(t).name for t in targets]


def _old(func, *args, **kwargs):
    """FUNC(*ARGS) with the `-c` letter refused: the walk before this row
    (the red run on the base source is recorded in the cycle report)."""
    def run():
        gate._DECLARE_CAPCASE.set(False)
        return func(*args, **kwargs)
    return contextvars.copy_context().run(run)


@pytest.mark.parametrize("shape", NOW_COUNTED)
def test_a_capitalized_declaration_counts_at_rc(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is True
    assert "rc" in _names(gate._bypass_targets(shape, caller))
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize("shape", NOW_COUNTED)
def test_the_old_answer_missed_it(shape, tmp_path):
    """The red half: the walk refusing `-c` did not count it."""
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
    refusing `-c` is a prefix of the new one."""
    caller, rc_common = _repos(tmp_path)
    old = _old(gate._bypass_targets, shape, caller)
    new = gate._bypass_targets(shape, caller)
    assert new[:len(old)] == old
    if _old(gate._has_bypass, shape):
        assert gate._has_bypass(shape) is True
    if _old(gate._bypass_hits_rc, shape, caller, rc_common):
        assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize(("statement", "old", "new"), [
    ("declare -c G=gIT", None, (frozenset("c"), [("g", "gIT", False)])),
    ("typeset -gc G=gIT", None,
     (frozenset("gc"), [("g", "gIT", False)])),
    ("declare +c G=git", None, (frozenset(), [("g", "git", False)])),
    ("readonly -c G=gIT", None, None),
    ("export -c G=gIT", None, None),
    ("declare -l G=GIT", (frozenset("l"), [("g", "GIT", False)]),
     (frozenset("l"), [("g", "GIT", False)])),
])
def test_declare_reads_takes_c_only_under_the_mode(statement, old, new):
    def strip(read):
        return None if read is None else read[:2]
    assert strip(_old(gate._declare_reads, statement)) == old
    assert strip(gate._declare_reads(statement)) == new


def test_a_function_body_local_takes_c_only_under_the_mode():
    read = gate._declare_reads("local -c W=gIT", local=True)
    assert read[:2] == (frozenset("c"), [("w", "gIT", False)])
    assert _old(gate._declare_reads, "local -c W=gIT", local=True) is None


def test_declare_options_reads_the_mode():
    assert "c" in gate._declare_options()["declare"]
    assert "c" in gate._declare_options()["typeset"]
    assert "c" not in gate._declare_options()["readonly"]
    assert "c" not in gate._declare_options()["export"]
    assert _old(gate._declare_options) is gate._DECLARE_OPTIONS
    assert "c" not in gate._DECLARE_OPTIONS["declare"]


@pytest.mark.parametrize(("command", "expected"), [
    ("declare -c G=gIT; $G -C ../rc commit -n", True),
    ("typeset -gc G=x", True),
    ("declare +c G=x", True),
    ("declare '-c' G=x", True),
    ("\\declare -c G=x", True),
    ("dec'l'are -c G=x", True),
    ("declare -'c' G=x", True),
    ('declare -"l"c G=x', True),
    ("f(){ local -c W=x; }", True),
    ("bash -c 'declare -lc G=x'", True),
    ("declare -l G=x", False),
    ("git -c core.hooksPath=x commit", False),
    ("redeclare -c G=x", False),
    ("declared -c G=x", False),
])
def test_declare_capcase_hint(command, expected):
    assert gate._declare_capcase_hint(command) is expected


def test_the_memo_keys_the_mode():
    """One memo scope serves both readings: an entry the walk refusing
    `-c` made must not answer the walk taking it."""
    shape = "declare -c G=gIT; $G -C ../rc commit -n"

    def run():
        token = gate._BYPASS_MEMO.set({})
        try:
            old = gate._has_bypass(shape, depth=1)
            gate._DECLARE_CAPCASE.set(True)
            return old, gate._has_bypass(shape, depth=1)
        finally:
            gate._BYPASS_MEMO.reset(token)

    def outer():
        gate._DECLARE_CAPCASE.set(False)
        return run()
    assert contextvars.copy_context().run(outer) == (False, True)
