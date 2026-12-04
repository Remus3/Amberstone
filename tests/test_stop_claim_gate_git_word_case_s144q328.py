"""S144-Q-328: a git word in another case, or one only a case attribute
forms, reaches the bypass walk, so `declare -l G=GIT; $G -C <rc> commit
-n` and `GIT -C <rc> commit -n` count at RC.

The walk's git-word prechecks (_BYPASS_GIT_WORD, _ENV_SPLIT_GIT_WORD)
matched lower case only, while _head_name compares a command head
lower-cased, so a command whose only git word was in another case never
reached the walk: `declare -l G=GIT; $G -C <rc> commit -n` (the filed
shape: bash holds G=git) gave False, a miss, fail open; so did a held
value a `-u` attribute upper-cases and a substitution body reads
(`declare -u G=git; r=$($G -C <rc> commit -n)`: _seed_names_git).

Measured on this host (Windows) with Git Bash 5.2 (`bash -c '<shape>'`)
and PowerShell 5.1: `GIT --version`, `Git.exe --version`, `GIT.EXE
--version`, `G=GIT; $G --version`, `declare -l G=GIT; $G --version`,
`declare -gl`, `typeset -l ... ${G}`, `bash -c 'GIT --version'`,
`command GIT`, `env GIT` and PowerShell `GIT --version` / `& Git
--version` all ran git (the file system finds git.exe in any case), and
`declare -l C="GIT --VERSION"; $C` ran `git --version`.

The fix (_GIT_WORD_ANY_CASE, the outermost layer of both readers): the
prechecks match a git word in any case (_git_word_in,
_env_split_git_word_in). _has_bypass walks with them off first (the
answer before S144-Q-328 exactly) and again only for a command
_git_case_hint names; _bypass_targets keeps that answer as a prefix
(_bypass_targets_git_case).

Kept as decided (each with its Reverses-if):
- A printed git word in another case counts as its lower-case twin
  already does (`echo GIT -C <rc> commit -n` -> [<rc>], as `echo git -C
  <rc> commit -n` was before this row): fail closed. Reverses if: such
  a count is measured blocking real work (then fix both twins).
- `declare -c` (capitalize) is still refused by _DECLARE_OPTIONS though
  bash 5.2 takes it (`declare -c G=gIT` held `Git`, measured): a
  separate root cause, filed by this cycle rather than widened here.
  Reverses if: that row ships. (Shipped by S144-Q-338: `declare -c` is
  now read, tests/test_stop_claim_gate_declare_capcase_s144q338.py.)
"""
from __future__ import annotations

import contextvars
from pathlib import Path

import pytest

from tools import stop_claim_gate as gate

# Run from <tmp>/caller; ../rc is RC, ../other another repo.
NOW_COUNTED = [
    # The filed shape (S144-Q-328 body) and its case-attribute siblings.
    "declare -l G=GIT; $G -C ../rc commit -n",
    "typeset -l G=GIT; $G -C ../rc commit -n",
    "declare -gl G=GIT; $G -C ../rc commit -n",
    "declare -l G=GIT; ${G} -C ../rc commit -n",
    "declare -l C='GIT COMMIT -N'; cd ../rc; $C",
    # A held value a `-u` attribute upper-cases, read in a substitution
    # body (_seed_names_git): no git word in another case is written, so
    # only _git_case_hint's declaration half sends it to the walk.
    "declare -u G=git; r=$($G -C ../rc commit -n)",
    "declare -u G=git; echo $($G -C ../rc commit -n)",
    "declare -u C='git -C ../rc commit'; r=$($C -n)",
    # A head in another case (the same precheck missed it).
    "GIT -C ../rc commit -n",
    "Git -C ../rc commit -n",
    "GIT.EXE -C ../rc commit -n",
    "Git.exe -C ../rc push --no-verify",
    "cd ../rc; GIT commit -n",
    "x=1 GIT -C ../rc commit -n",
    "G=GIT; $G -C ../rc commit -n",
    "r=$(GIT -C ../rc commit -n)",
    # Behind a launcher, a wrapper, a PowerShell call operator.
    "bash -c 'GIT -C ../rc commit -n'",
    "sudo GIT -C ../rc commit -n",
    "command GIT -C ../rc commit -n",
    "env GIT -C ../rc commit -n",
    "& GIT -C ../rc commit -n",
    "$G='GIT'; & $G -C ../rc commit -n",
    # A PowerShell substitution body reading a held flag (_body_reads_seed,
    # _flag_seeded_bodies_bypass).
    "$F = '-n'; $r = $(GIT -C ../rc commit $F)",
]
# Placed exactly: each statement where it runs.
EXACT = [
    ("GIT -C ../other commit -n", ["other"]),
    ("GIT commit -n", ["caller"]),
    ("declare -l G=GIT; cd ../other; $G commit -n", ["other"]),
    # A flag the legacy walk cannot place stays fail closed, as its
    # lower-case twin (`G=git; cd ../rc; $G commit --no-verify`) is.
    ("declare -l G=GIT; cd ../rc; $G commit --no-verify", [None]),
    # A flagged statement the legacy reading places itself gains no
    # fail-closed None (_placed_reading reads the head in any case), as
    # its lower-case twin gains none.
    ("GIT -C ../other push --no-verify", ["other"]),
    ("cd ../other; GIT push --no-verify", ["other"]),
    # An `env -S` split git word (S144-Q-145), unplaced as its lower-case
    # twin is (Git Bash measured `env -S 'FOO=1\_GIT\_--version'` ran
    # git).
    ("env -S 'FOO=1\\_GIT\\_-C\\_../rc\\_commit\\_-n'", [None]),
    # Printed, counted as its lower-case twin is (docstring).
    ("echo GIT -C ../rc commit -n", ["rc"]),
]
UNCHANGED = [
    # No git word bash would run, or no bypass.
    ("declare -l G=GIT; $G -C ../rc status", []),
    ("GIT -C ../rc status", []),
    ("GITX -C ../rc commit -n", []),
    ("digit -C ../rc commit -n", []),
    ("declare -l G=GIT; G=true; $G -C ../rc commit -n", []),
    # Counted before this row, and still placed the same.
    ("git -C ../rc commit -n", ["rc"]),
    ("git -C ../other push --no-verify", ["other"]),
    ("env -S 'FOO=1\\_git\\_-C\\_../rc\\_commit\\_-n'", [None]),
    ("declare -u G=git; $G -C ../rc commit -n", ["rc"]),
    ("GIT -C ../rc commit -n; git -C ../other commit -n", ["rc", "other"]),
    ("git -C ../other commit -n; GIT -C ../rc commit -n", ["other", "rc"]),
    ("echo GIT --no-verify; git -C ../other commit -n",
     ["caller", "other", None]),
]


def _repos(tmp_path):
    for name in ("rc", "other", "caller"):
        (tmp_path / name / ".git").mkdir(parents=True, exist_ok=True)
    caller = (tmp_path / "caller").as_posix()
    return caller, gate._git_common_dir((tmp_path / "rc").as_posix())


def _names(targets):
    return [None if t is None else Path(t).name for t in targets]


def _lower_names(targets):
    """_names lower-cased: a `-u` value places `../RC`, which is RC on this
    file system (_bypass_hits_rc measured True for it)."""
    return [None if name is None else name.lower()
            for name in _names(targets)]


def _old(func, *args, **kwargs):
    """FUNC(*ARGS) with the any-case prechecks off: the walk before this
    row (the red run on the base source is recorded in the cycle
    report). S144-Q-350's joined git-word admission, read later, is off
    too: it also admits `G=GIT; $G ...` (a `G` piece and a `$` use), and
    the walk's head reading then lower-cases GIT."""
    def run():
        gate._GIT_WORD_ANY_CASE.set(False)
        gate._GIT_JOINED.set(False)
        return func(*args, **kwargs)
    return contextvars.copy_context().run(run)


def _case_folding_fs(tmp_path) -> bool:
    """True when this file system finds `rc` under the name `RC`."""
    return (tmp_path / "RC").exists()


@pytest.mark.parametrize("shape", NOW_COUNTED)
def test_a_git_word_in_any_case_counts_at_rc(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is True
    assert "rc" in _lower_names(gate._bypass_targets(shape, caller))
    # A `-u` attribute that upper-cases the PATH too (`C='git -C ../rc
    # commit'`) places `../RC`. That is RC only on a case-folding file
    # system (NTFS here); on Linux ext4 `../RC` is another, absent directory
    # (CI runs 47227470619 / 47497669412 answered False, and git itself
    # would fail there), so the expectation follows the file system.
    names = _names(gate._bypass_targets(shape, caller))
    want = _case_folding_fs(tmp_path) if "RC" in names else True
    assert gate._bypass_hits_rc(shape, caller, rc_common) is want


@pytest.mark.parametrize("shape", NOW_COUNTED)
def test_the_old_answer_missed_it(shape, tmp_path):
    """The red half: the walk with lower-case prechecks did not count it."""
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
    with lower-case prechecks is a prefix of the new one."""
    caller, rc_common = _repos(tmp_path)
    old = _old(gate._bypass_targets, shape, caller)
    new = gate._bypass_targets(shape, caller)
    assert new[:len(old)] == old
    if _old(gate._has_bypass, shape):
        assert gate._has_bypass(shape) is True
    if _old(gate._bypass_hits_rc, shape, caller, rc_common):
        assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize(("text", "lower", "any_case"), [
    ("git commit", True, True),
    ("GIT commit", False, True),
    ("Git.exe commit", False, True),
    ("digit commit", False, False),
    ("GITX commit", False, False),
])
def test_git_word_in_reads_the_mode(text, lower, any_case):
    assert bool(_old(gate._git_word_in, text)) is lower
    assert bool(gate._git_word_in(text)) is any_case


@pytest.mark.parametrize(("text", "lower", "any_case"), [
    ("env\\_-S\\_git\\_commit", True, True),
    ("env\\_-S\\_GIT\\_commit", False, True),
    ("env\\_-S\\_gitx", False, False),
])
def test_env_split_git_word_in_reads_the_mode(text, lower, any_case):
    assert bool(_old(gate._env_split_git_word_in, text)) is lower
    assert bool(gate._env_split_git_word_in(text)) is any_case


@pytest.mark.parametrize(("command", "expected"), [
    ("git -C ../rc commit -n", False),
    ("echo git; git status", False),
    ("GIT -C ../rc commit -n", True),
    ("Git commit", True),
    ("env\\_-S\\_GIT\\_commit", True),
    ("declare -l G=x", True),
    ("typeset G=x", True),
    ("redeclare G=x", False),
    ("digit GITX", False),
])
def test_git_case_hint(command, expected):
    assert gate._git_case_hint(command) is expected


def test_the_memo_keys_the_mode():
    """One memo scope serves both readings: an entry the lower-case walk
    made must not answer the any-case walk."""
    shape = "GIT -C ../rc commit -n"

    def run():
        token = gate._BYPASS_MEMO.set({})
        try:
            lower = gate._has_bypass(shape, depth=1)
            gate._GIT_WORD_ANY_CASE.set(True)
            return lower, gate._has_bypass(shape, depth=1)
        finally:
            gate._BYPASS_MEMO.reset(token)

    def outer():
        gate._GIT_WORD_ANY_CASE.set(False)
        return run()
    assert contextvars.copy_context().run(outer) == (False, True)
