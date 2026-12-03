"""S144-Q-333: an unquoted word that is only unset variable expansions
inside a git statement's own words (`git $R -C <rc> commit -n`, `git -C
<rc> $R commit -n`, `git -C $R <rc> commit -n`) is removed by bash before
git runs, so git sees `-C <rc> commit -n` and the statement is counted at
RC.

S144-Q-320 taught the launcher reader, the held head and the cd reader to
remove such a word, but the git-word readers (_git_bypass_at,
_git_target_at) still read it as a word: `git <unset> -C ...` reads the
unset word as the subcommand, so `commit -n` was never seen (a MISS, fail
open), and `git $R -C <rc> commit --no-verify` was counted but placed at
the caller, not at <rc>.

Measured with Git Bash 5.2.37 (R and S unset, `printf '<%s>'` over the
words after `git`): `<-C><../rc><commit><-n>` for `git $R -C ../rc
commit -n`, `git -C ../rc $R commit -n`, `git -C $R ../rc commit -n`,
`git ${R} -C ...`, `git $R$S -C ...` and `git -C ../rc commit $R -n`;
`<><-C>...` for `git "$R" -C ...` (an empty argument bash keeps, which
git reads as the subcommand) and `<{x}><-C>...` for `git $R{x} -C ...`
(text). Windows PowerShell 5.1 drops a $null argument the same way
(S144-Q-320 measured `bash $R -c 'echo 42'` printing 42).

The reading is S144-Q-321's: a git statement is read again with words
bash removes taken out (_redirected_git_reads), now including the unset
words (_without_redirects with UNSET), and a reading only that removal
makes is used as a mode says (_GIT_UNSET: True uses it; False never, the
walk before this row; a list records "git_unset" and uses nothing).
_bypass_targets keeps the answer without it as its prefix.
"""
from __future__ import annotations

import pytest

from tools import stop_claim_gate as gate

# Run from <tmp>/caller; ../rc is RC, ../other another repo.
NOW_AT_RC = [
    # The filed shapes (q419 FILINGS).
    "git $R -C ../rc commit -n",
    "git -C ../rc $R commit -n",
    # Measure-first shape named in the acceptance (-C takes ../rc).
    "git -C $R ../rc commit -n",
    # Same root, swept.
    "git ${R} -C ../rc commit -n",
    "git $R$S -C ../rc commit -n",
    "git $R $S -C ../rc commit -n",
    "git $R -C ../rc $S commit -n",
    "git $R -C ../rc am -n",
    "C=x; git $R -C ../rc commit -n",
    "if true; then git $R -C ../rc commit -n; fi",
    "a=1 git $R -C ../rc commit -n",
    "git $R -C ../rc commit -n >o",
    # A double-quoted value is expanded at the assignment (to `git  -C
    # ...`) and split at `$C`, so the empty word is gone (Git Bash:
    # `<git><-C><../rc><commit><-n>`).
    'C="git $R -C ../rc commit -n"; $C',
    # Sibling sweep: wrappers, launchers, groups, substitutions, case
    # arms, a held git word, a later git word and a held flag.
    "sudo git $R -C ../rc commit -n",
    "env git $R -C ../rc commit -n",
    "bash -c 'git $R -C ../rc commit -n'",
    "(git $R -C ../rc commit -n)",
    "{ git $R -C ../rc commit -n; }",
    "x=$(git $R -C ../rc commit -n)",
    "! git $R -C ../rc commit -n",
    "case x in x) git $R -C ../rc commit -n;; esac",
    "G=git; $G $R -C ../rc commit -n",
    "sudo -u git git $R -C ../rc commit -n",
    "F=-n; git $R -C ../rc commit $F",
    "git $R -C ../rc commit -nm x",
    "f(){ :; git $R -C ../rc commit -n; }; f",
]

# Counted before (a bypass flag anywhere), placed at the caller; the
# removal places it at <rc> too.
PLACED_TOO = [
    "git $R -C ../rc commit --no-verify",
    "git $R -C ../rc push --no-verify",
    "git $R -c core.hooksPath=/dev/null -C ../rc commit",
]

# Counted before and placed where the removal places it, or None (a `-C`
# that took the unset word cannot be placed: fail closed, kept).
UNMOVED = [
    ("git -C ../rc $R push --no-verify", ["rc"]),
    ("git -C $R ../rc push --no-verify", [None]),
    ("git -C ../rc commit $R -n", ["rc"]),
    ("git >x -C ../rc commit -n", ["rc"]),
    ("git >x -C ../rc push --no-verify", ["caller", "rc"]),
    ("git -C ../rc commit -n", ["rc"]),
]

# DECISION (recorded over-count, fail closed): _assigned expands `$R`
# inside a SINGLE-quoted value too (filed S144-Q-345), so the held value
# carries an unset word bash never makes (Git Bash: `C='git $R -C x';
# printf '<%s>' $C` prints `<git><$R><-C><x>`, and git reads `$R` as the
# subcommand). The removal reads it away, as S144-Q-320 already does for
# `C='$R bash -c "..."'; $C`. Reverses if: S144-Q-345 lands (then this
# shape moves to NOT_COUNTED).
OVER_COUNTED = [
    "C='git $R -C ../rc commit -n'; $C",
]

NOT_COUNTED = [
    # An empty argument bash keeps: git reads '' as the subcommand.
    'git "$R" -C ../rc commit -n',
    "git '$R' -C ../rc commit -n",
    # Text, not a removed word.
    "git \\$R -C ../rc commit -n",
    "git $R{x} -C ../rc commit -n",
    # R is set: its value stands.
    "R=status; git $R -C ../rc commit -n",
    # Printed, not run.
    "echo git $R -C ../rc commit -n",
    # Not a bypass once the word is removed.
    "git $R -C ../rc status -n",
    "git $R -C ../rc log -n 1",
    # `-m` takes `-n` as its message.
    "git $R -C ../rc commit -m -n",
]


def _repos(tmp_path):
    for name in ("rc", "other", "caller"):
        (tmp_path / name / ".git").mkdir(parents=True, exist_ok=True)
    caller = (tmp_path / "caller").as_posix()
    return caller, gate._git_common_dir((tmp_path / "rc").as_posix())


def _names(targets):
    return [None if t is None else str(t).rstrip("/").rsplit("/", 1)[-1]
            for t in targets]


def _old(func, *args):
    """FUNC(*ARGS) with no unset git word removed: the walk before this
    row (the gate's memo lives for one top-level call, so the mode reaches
    the whole walk)."""
    token = gate._GIT_UNSET.set(False)
    try:
        return func(*args)
    finally:
        gate._GIT_UNSET.reset(token)


@pytest.mark.parametrize("shape", NOW_AT_RC)
def test_an_unset_git_word_is_removed_and_counts_at_rc(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is True
    assert _names(gate._bypass_targets(shape, caller)) == ["rc"]
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize("shape", NOW_AT_RC)
def test_the_old_answer_missed_it(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert _old(gate._has_bypass, shape) is False
    assert _old(gate._bypass_targets, shape, caller) == []
    assert _old(gate._bypass_hits_rc, shape, caller, rc_common) is False


@pytest.mark.parametrize("shape", PLACED_TOO)
def test_a_counted_statement_is_placed_at_rc_too(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert _names(_old(gate._bypass_targets, shape, caller)) == ["caller"]
    assert _old(gate._bypass_hits_rc, shape, caller, rc_common) is False
    assert _names(gate._bypass_targets(shape, caller)) == ["caller", "rc"]
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize("shape", NOT_COUNTED)
def test_no_removed_git_word_stays_uncounted(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is False
    assert gate._bypass_targets(shape, caller) == []
    assert gate._bypass_hits_rc(shape, caller, rc_common) is False


def test_an_unset_git_word_off_rc_does_not_count(tmp_path):
    caller, rc_common = _repos(tmp_path)
    shape = "git $R -C ../other commit -n"
    assert gate._has_bypass(shape) is True
    assert _names(gate._bypass_targets(shape, caller)) == ["other"]
    assert gate._bypass_hits_rc(shape, caller, rc_common) is False


def test_the_old_answer_stays_the_prefix(tmp_path):
    # The new target comes first in the command, the old (S144-Q-321)
    # redirect-only one second: the answer before this row leads.
    caller, rc_common = _repos(tmp_path)
    shape = "git $R -C ../rc commit -n; git >x -C ../other commit -n"
    assert _names(_old(gate._bypass_targets, shape, caller)) == ["other"]
    assert _names(gate._bypass_targets(shape, caller)) == ["other", "rc"]
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize(("shape", "expected"), UNMOVED)
def test_these_answers_do_not_move(shape, expected, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert _names(gate._bypass_targets(shape, caller)) == expected
    assert _names(_old(gate._bypass_targets, shape, caller)) == expected
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize("shape", OVER_COUNTED)
def test_the_recorded_over_count(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert _old(gate._has_bypass, shape) is False
    assert gate._has_bypass(shape) is True
    assert _names(gate._bypass_targets(shape, caller)) == ["rc"]
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


def _reads(words, mode):
    token = gate._GIT_UNSET.set(mode)
    try:
        return gate._redirected_git_reads(
            words, lambda: (list(words), [True] * len(words)))
    finally:
        gate._GIT_UNSET.reset(token)


def test_the_reader_takes_the_unset_word_only_when_asked():
    words = ["git", gate._UNSET, "-C", "x", "commit", "-n"]
    assert _reads(words, True) == [
        (["git", "-C", "x", "commit", "-n"], 0, 0)]
    assert _reads(words, False) == []
    seen = []
    assert _reads(words, seen) == []
    assert seen and set(seen) == {"git_unset"}
    # A quoted unset word is an empty argument bash keeps.
    quoted = ["git", f'"{gate._UNSET}"', "-C", "x", "commit", "-n"]
    seen = []
    assert _reads(quoted, seen) == []
    assert seen == []


def test_the_memo_key_holds_the_mode():
    shape = "git $R -C ../rc commit -n"

    def both():
        token = gate._GIT_UNSET.set(False)
        try:
            off = gate._has_bypass(shape)
        finally:
            gate._GIT_UNSET.reset(token)
        return off, gate._has_bypass(shape)

    assert gate._memo_scope(both) == (False, True)


def test_has_bypass_needs_no_layer_the_reading_only_adds():
    # The removal only adds a reading (both of its readers OR it in), so
    # the walk with it counts everything the walk without it counts.
    for shape in (*NOW_AT_RC, *PLACED_TOO, *NOT_COUNTED):
        if _old(gate._has_bypass, shape):
            assert gate._has_bypass(shape) is True
