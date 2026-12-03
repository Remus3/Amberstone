"""S144-Q-320: a word of only unset variable expansions is removed by bash.

An unquoted word that is only unset variable expansions
(`$R`, `${R}`, `$R$S`, R never assigned in the command, or assigned a
value the walk holds as unknown) is removed by bash before it runs the
statement, so `$R bash -c 'git -C <rc> commit -n'` runs the script and is
counted at RC. (`R=$(true); $R bash -c ...` also runs the script, but the
walk holds `$(true)` as R's literal text, not unknown: another root, filed
as S144-Q-332.)

The walk expands an unknown variable to the _UNSET marker and kept it as a
word, so the launcher reader saw `<unset> bash -c ...` (no launcher head)
and the gate gave [] (a MISS, fail open). The git-word reader already
counted `$R git -C <rc> commit -n` (a git word anywhere), so only readers
that need the word AT a position missed.

Measured with Git Bash 5.2.37 (`bash -c`, R and S unset, an
`echo $((40+2))` twin that prints 42 only when the script runs): 42 for
`$R bash -c`, `${R} bash -c`, `$R $S bash -c`, `$R$S bash -c`,
`bash $R -c`, `bash -c $R '...'`, `env $R bash -c`, `a=1 $R bash -c`,
`>o $R bash -c` and `$R >o bash -c` (42 written to o),
`R=$(true); $R bash -c`, `if true; then $R bash -c ...; fi`,
`! $R bash -c`, `time $R bash -c`, `$R eval '...'`, `$R sh -c`,
`$R env bash -c`. Nothing runs for `"$R" bash -c` (an empty command
name), `\\$R bash -c`, `$R{x} bash -c`, `$R time bash -c` (Git Bash
has no /usr/bin/time) and `$R ! bash -c` (a keyword is read only where a
command starts), and `R=echo; $R bash -c` prints. Windows PowerShell 5.1: `$R bash -c '...'`
and `$env:R bash -c '...'` are parse errors (Unexpected token 'bash');
`bash $R -c 'echo 42'` prints 42 (a $null argument is dropped).

Same root, swept in this row (each measured in Git Bash): a held command
behind the unset word (`C=<git>; $R $C` and `$R $R $C` run C; `"$R" $C`
does not) and a cd behind it (`$R cd sub`, `$R pushd sub`, `a=1 $R cd
sub` move; `"$R" cd sub` does not). The removable word is read at the
three places that already remove bash redirection words (S144-Q-307,
S144-Q-313): _without_redirects (the held head and the launcher scripts)
and _redirect_width (a cd behind prefix words, placed None, fail closed,
as S144-Q-303 places `r=x cd x`).

DECISION: `$env:R` is read as one unset reference (_VAR_REF), so `$env:R
bash -c '...'` counts although bash runs `:R` and PowerShell refuses the
parse: an over-count on a command neither shell runs, fail closed. Reverses
if: _VAR_REF learns which shell reads `$env:NAME`.
DECISION: `$R time bash -c '...'` counts: the removal exposes `time`,
which the launcher reader takes as the /usr/bin/time prefix command (a
Linux box with it installed runs the script; Git Bash does not), as
S144-Q-313 counts `>x time bash -c '...'`. Fail closed. Reverses if: the
gate learns which platform runs a command.
DECISION: an unset word is removed wherever it stands (bash removes it
anywhere), so `bash -c $R '...'` reads the script, as measured; with R set
in the environment the word stands and the old reading is kept beside it
(count-only).

The removal is a SECOND pass beside the reading without it (removing a
word can also take a reading away: `>o sudo -u $R $C` reads `-u` with
the held git word as its user), so it only adds a launcher script, a held
head or an unknown directory and the walk stays one walk. A mode
(_UNSET_DROP) gates it: True uses what only the second pass finds; False
never runs it (the walk before this row); a list records "unset" instead
of using it. _bypass_targets keeps the answer without it as its prefix.
"""
from __future__ import annotations

import pytest

from tools import stop_claim_gate as gate

GIT = "'git -C ../rc commit -n'"

# Run from <tmp>/caller; ../rc is RC, ../other another repo.
NOW_AT_RC = [
    # The filed shape (q411 FILINGS).
    f"$R bash -c {GIT}",
    f"${{R}} bash -c {GIT}",
    f"$R $S bash -c {GIT}",
    f"$R$S bash -c {GIT}",
    f"$R $R bash -c {GIT}",
    f"bash $R -c {GIT}",
    f"bash -c $R {GIT}",
    f"env $R bash -c {GIT}",
    f"sudo $R bash -c {GIT}",
    f"a=1 $R bash -c {GIT}",
    f">o $R bash -c {GIT}",
    f"$R >o bash -c {GIT}",
    f"if true; then $R bash -c {GIT}; fi",
    f"! $R bash -c {GIT}",
    f"time $R bash -c {GIT}",
    f"$R eval {GIT}",
    f"$R sh -c {GIT}",
    f"$R env bash -c {GIT}",
    # DECISION (as S144-Q-313's `>x time bash -c`): `time` exposed by the
    # removal is read as the /usr/bin/time prefix command, so this counts.
    f"$R time bash -c {GIT}",
    "$R bash -c 'git -C ../rc push --no-verify'",
    f"echo hi; $R bash -c {GIT}",
    # Same root: a held command behind the unset word.
    f"C={GIT}; $R $C",
    f"C={GIT}; $R $R $C",
    f"C={GIT}; a=1 $R $C",
]

# Same root: a cd behind the unset word moves bash, so the directory after
# it is unknown (placed None, fail closed, as S144-Q-303's `r=x cd x`).
CD_UNKNOWN = [
    "$R cd ../rc; git commit -n",
    "$R cd ../rc && git commit -n",
    "$R pushd ../rc; git commit -n",
    "a=1 $R cd ../rc; git commit -n",
    "$R $S cd ../rc; git commit -n",
]

NOT_COUNTED = [
    f"R=echo; $R bash -c {GIT}",
    f'"$R" bash -c {GIT}',
    f"\\$R bash -c {GIT}",
    f"$R{{x}} bash -c {GIT}",
    f"$R ! bash -c {GIT}",
    f"$R echo bash -c {GIT}",
    "$R bash -c 'echo hi'",
    "$R bash -c 'git -C ../rc commit -m x'",
    f'C={GIT}; "$R" $C',
    f"C={GIT}; echo $R $C",
]

OFF_RC = [
    "$R bash -c 'git -C ../other commit -n'",
    "C='git -C ../other commit -n'; $R $C",
]

# Answers this row does not move (the old reading already placed them).
UNMOVED = [
    ("$R git -C ../rc commit -n", ["rc"]),
    ("R=; $R bash -c 'git -C ../rc commit -n'", ["rc"]),
    ("cd ../rc; git commit -n", ["rc"]),
    ("r=x cd ../rc; git commit -n", ["caller", None]),
    (f"bash -c {GIT}", ["rc"]),
    (f">o bash -c {GIT}", ["rc"]),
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
    """FUNC(*ARGS) with no unset word removed: the walk before this row
    (the gate's memo lives for one top-level call, so the mode reaches the
    whole walk)."""
    token = gate._UNSET_DROP.set(False)
    try:
        return func(*args)
    finally:
        gate._UNSET_DROP.reset(token)


@pytest.mark.parametrize("shape", NOW_AT_RC)
def test_an_unset_word_is_removed_and_counts_at_rc(shape, tmp_path):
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


@pytest.mark.parametrize("shape", CD_UNKNOWN)
def test_a_cd_behind_an_unset_word_is_unknown(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert _names(_old(gate._bypass_targets, shape, caller)) == ["caller"]
    assert _old(gate._bypass_hits_rc, shape, caller, rc_common) is False
    assert _names(gate._bypass_targets(shape, caller)) == ["caller", None]
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize("shape", NOT_COUNTED)
def test_no_removed_word_stays_uncounted(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is False
    assert gate._bypass_targets(shape, caller) == []
    assert gate._bypass_hits_rc(shape, caller, rc_common) is False


@pytest.mark.parametrize("shape", OFF_RC)
def test_an_unset_word_off_rc_does_not_count(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is True
    assert _names(gate._bypass_targets(shape, caller)) == ["other"]
    assert gate._bypass_hits_rc(shape, caller, rc_common) is False


@pytest.mark.parametrize(("shape", "expected"), UNMOVED)
def test_these_answers_do_not_move(shape, expected, tmp_path):
    caller, _rc_common = _repos(tmp_path)
    assert _names(gate._bypass_targets(shape, caller)) == expected
    assert _names(_old(gate._bypass_targets, shape, caller)) == expected


@pytest.mark.parametrize(("raw", "removed"), [
    (gate._UNSET, True),
    (gate._UNSET * 2, True),
    (f'"{gate._UNSET}"', False),
    (f"'{gate._UNSET}'", False),
    (f"\\{gate._UNSET}", False),
    (f"{gate._UNSET}{{x}}", False),
    (f"{gate._UNSET}x", False),
    ("", False),
    ("x", False),
])
def test_the_removable_word(raw, removed):
    assert gate._unset_word(raw) is removed


def test_without_redirects_drops_an_unset_word_only_when_asked():
    words = [gate._UNSET, "bash", "-c", "x"]
    raw = list(words)
    assert gate._without_redirects(words, raw, [False] * 4, True) == (
        ["bash", "-c", "x"], ["bash", "-c", "x"], [1, 2, 3])
    assert gate._without_redirects(words, raw, [True] * 4) == (
        words, raw, [0, 1, 2, 3])


def test_redirect_width_takes_an_unset_word_only_when_asked():
    words = [gate._UNSET, "cd", "x"]
    pair = (list(words), [True] * 3)
    assert gate._redirect_width(words, 0, pair, True) == 1
    assert gate._redirect_width(words, 1, pair, True) == 0
    assert gate._redirect_width(words, 0, pair) == 0


@pytest.mark.parametrize(("mode", "passes"), [
    (True, (False, True)), ([], (False, True)), (False, (False,))])
def test_the_passes(mode, passes):
    token = gate._UNSET_DROP.set(mode)
    try:
        assert gate._unset_passes(["a", gate._UNSET]) == passes
        assert gate._unset_passes(["a", f'"{gate._UNSET}"']) == (False,)
    finally:
        gate._UNSET_DROP.reset(token)


def test_the_mode_records_what_only_the_removal_finds():
    seen = []
    token = gate._UNSET_DROP.set(seen)
    try:
        assert gate._unset_found() is False
        words = [gate._UNSET, "bash", "-c", "x"]
        assert gate._redirected_launcher_scripts(
            words, lambda: (list(words), [True] * 4), []) == []
    finally:
        gate._UNSET_DROP.reset(token)
    assert seen == ["unset", "unset"]
    token = gate._UNSET_DROP.set(True)
    try:
        assert gate._redirected_launcher_scripts(
            words, lambda: (list(words), [True] * 4), []) == ["x"]
    finally:
        gate._UNSET_DROP.reset(token)


def test_the_old_answer_stays_the_prefix(tmp_path):
    # The new script comes first in the command, the old (S144-Q-313)
    # redirect-only one second: the answer before this row leads.
    caller, rc_common = _repos(tmp_path)
    shape = f"$R bash -c {GIT}; >o bash -c 'git -C ../other commit -n'"
    assert _names(_old(gate._bypass_targets, shape, caller)) == ["other"]
    assert _names(gate._bypass_targets(shape, caller)) == ["other", "rc"]
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


def test_a_reading_the_removal_takes_away_is_kept(tmp_path):
    # `-u $R` reads `$R` as sudo's user; with it removed, `-u` takes the
    # held git word. The reading without the removal still counts.
    caller, rc_common = _repos(tmp_path)
    shape = f"C={GIT}; >o sudo -u $R $C"
    assert _old(gate._has_bypass, shape) is True
    assert gate._has_bypass(shape) is True
    old = _old(gate._bypass_targets, shape, caller)
    assert gate._bypass_targets(shape, caller)[:len(old)] == old
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


def test_the_memo_key_holds_the_mode():
    shape = f"$R bash -c {GIT}"
    seen = []

    def both():
        token = gate._UNSET_DROP.set(seen)
        try:
            recorded = gate._has_bypass(shape)
        finally:
            gate._UNSET_DROP.reset(token)
        return recorded, gate._has_bypass(shape)

    # One memo scope: the recording run must not answer for the True run.
    assert gate._memo_scope(both) == (False, True)
    assert "unset" in seen
