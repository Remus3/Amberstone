r"""S144-Q-363: Windows PowerShell 5.1 drops an EMPTY-STRING argument to a
native command, quoted or not, so `$R=''; bash "$R" -c 'git -C <rc>
commit -n'` counts at RC.

The walk expanded a double-quoted reference to an empty PowerShell value
as `""`, an empty word it keeps (as bash does), so bash read `""` as its
script and never saw `-c`. S144-Q-320 drops only an UNQUOTED empty or
unknown word, and S144-Q-346's docstring filed this quoted twin.

Measured with Windows PowerShell 5.1 (powershell.exe, Git Bash's bash
and git on PATH, an `echo RAN` twin of each shape sent with
-EncodedCommand): bash runs the script for `$R=''`, `$R=""`, `$R=$null`
and `$R=$(true)` followed by `bash "$R" -c ...`, and for `"$R$R"`,
`"${R}"`, `"$env:R"` (`$env:R=''`), `"${env:R}"`, `"$global:R"`
(`$global:R=''`), `"$env:U"` (never assigned), `& bash "$R" -c`,
`bash -c "$R" ...`, `env "$R" bash -c`, `bash "$R" "$S" -c` (`$S=$null`),
`bash "$R" '-c' ...` and a double-quoted script; `git "$R" --version`
runs git. It runs nothing for `"x$R"`, `"$R"x`, `'$R'`, `$R='x'`, and
`echo "$R" bash -c ...` prints. PowerShell 7.6 (pwsh) passes an empty
string for every one of them (`bash: : No such file or directory`), and
so does Git Bash for `R=; bash "$R" -c ...` (rc 127).

DECISIONS (recorded in the commit):
- A new mode (_PS_EMPTY_ARG) with its own OUTERMOST layers
  (_has_bypass_ps_empty OR, _bypass_targets_ps_empty prefix): the
  reading changes what a word becomes, so the old answer must stay
  exactly reachable. Alternative: widen S144-Q-320's _unset_word to a
  quoted run. Rejected: that reads bash's `R=; bash "$R"` too, which runs
  nothing (Git Bash, measured). Reverses if: the gate learns which shell
  runs a command.
- Only a reference PowerShell owns is read: a name a PowerShell
  statement assigned (_PS_HELD) or a PowerShell-only spelling (`$env:`,
  `$global:`, ...: bash reads `$env:U` as `:U`). A plain name nothing
  assigned (`bash "$U" -c ...`) and the literal words `""` and `''` are
  NOT read: PowerShell 5.1 drops them too, but bash keeps them, and
  nothing in the command says which shell runs it (STILL_MISSES, filed
  as S144-Q-389). Reverses if: the gate learns which shell runs a
  command.
- Under pwsh 7 every NOW_AT_RC shape runs nothing (an empty argument is
  passed), so each over-counts there: fail closed, as S144-Q-346 records
  for `$R="$(true)"`. Reverses if: the gate learns which PowerShell runs
  a command.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from tools import stop_claim_gate as gate

_GIT = "'git -C ../rc commit -n'"
_OTHER = "'git -C ../other commit -n'"

# Run from <tmp>/caller; ../rc is RC, ../other another repo.
NOW_AT_RC = [
    # The two filed shapes (q440 FILINGS).
    f"$R=''; bash \"$R\" -c {_GIT}",
    f'$R=$(true); bash "$R" -c {_GIT}',
    # Each empty or unknown value.
    f'$R=$null; bash "$R" -c {_GIT}',
    f'$R=""; bash "$R" -c {_GIT}',
    f"$R='x'; $R=''; bash \"$R\" -c {_GIT}",
    # Each reference spelling.
    f"$R=''; bash \"$R$R\" -c {_GIT}",
    f"$R=''; bash \"${{R}}\" -c {_GIT}",
    f"$env:R=''; bash \"$env:R\" -c {_GIT}",
    f"$env:R=''; bash \"${{env:R}}\" -c {_GIT}",
    f"$global:R=''; bash \"$global:R\" -c {_GIT}",
    f'bash "$env:U" -c {_GIT}',
    # Each place the dropped word reaches.
    f"$R=''; & bash \"$R\" -c {_GIT}",
    f"$R=''; bash -c \"$R\" {_GIT}",
    f"$R=''; env \"$R\" bash -c {_GIT}",
    f"$R=''; $S=$null; bash \"$R\" \"$S\" -c {_GIT}",
    f"$R=''; bash \"$R\" '-c' {_GIT}",
    "$R=''; bash \"$R\" -c \"git -C ../rc commit -n\"",
    "$R=''; git \"$R\" -C ../rc commit -n",
    # The sibling sweep (each measured in PowerShell 5.1): git's own
    # option value, a later cd, a held copy, a called body.
    "$R=''; git -C \"$R\" ../rc commit -n",
    "$R=''; cd ../rc; git \"$R\" commit -n",
    "$R=''; bash \"$R\" -c 'cd ../rc; git commit -n'",
    f"$R=''; $C=\"$R\"; bash \"$C\" -c {_GIT}",
    f"function f {{ bash \"$R\" -c {_GIT} }}; $R=''; f",
]
NO_BYPASS = [
    # A reference glued to text is a word PowerShell keeps.
    f"$R=''; bash \"x$R\" -c {_GIT}",
    f"$R=''; bash \"$R\"x -c {_GIT}",
    # A literal reference, a set value, a printed script.
    f"$R=''; bash '$R' -c {_GIT}",
    f"$R='x'; bash \"$R\" -c {_GIT}",
    f"$R=''; echo \"$R\" bash -c {_GIT}",
    # bash keeps a quoted empty word (Git Bash: rc 127).
    f'R=; bash "$R" -c {_GIT}',
    f"R=''; bash \"$R\" -c {_GIT}",
]
OTHER_ONLY = [
    f"$R=''; bash \"$R\" -c {_OTHER}",
    '$R=$null; git "$R" -C ../other commit -n',
]
# Misses kept as decisions (PowerShell 5.1 runs each; bash does not, and
# nothing says which shell runs it): filed S144-Q-389.
STILL_MISSES = [
    f'bash "$U" -c {_GIT}',
    f'bash "" -c {_GIT}',
    f"bash '' -c {_GIT}",
]
# Answers that must not move: the unquoted twins (S144-Q-320 /
# S144-Q-346 already drop them).
UNCHANGED = [
    (f"$R=''; bash $R -c {_GIT}", ["rc"]),
    (f"$R=$(true); bash $R -c {_GIT}", ["rc"]),
    ("$R=''; git -C ../rc commit -n \"$R\"", ["rc"]),
]


def _repos(tmp_path):
    for name in ("rc", "other", "caller"):
        (tmp_path / name / ".git").mkdir(parents=True, exist_ok=True)
    caller = (tmp_path / "caller").as_posix()
    return caller, gate._git_common_dir((tmp_path / "rc").as_posix())


def _names(targets):
    return [None if t is None else Path(t).name for t in targets]


def _old(func, *args, **kwargs):
    """FUNC(*ARGS) with the reading off: the walk before this row (the
    gate's memo lives for one top-level call, so the mode reaches the
    whole walk)."""
    token = gate._PS_EMPTY_ARG.set(False)
    try:
        return func(*args, **kwargs)
    finally:
        gate._PS_EMPTY_ARG.reset(token)


@pytest.mark.parametrize("shape", NOW_AT_RC)
def test_a_dropped_empty_argument_counts_at_rc(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is True
    assert _names(gate._bypass_targets(shape, caller)) == ["rc"]
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize("shape", NOW_AT_RC)
def test_each_new_count_was_a_miss_before_this_row(shape, tmp_path):
    """The reading is what counts them: with it off, none counts."""
    caller, rc_common = _repos(tmp_path)
    assert _old(gate._has_bypass, shape) is False
    assert _old(gate._bypass_targets, shape, caller) == []
    assert _old(gate._bypass_hits_rc, shape, caller, rc_common) is False


@pytest.mark.parametrize("shape", NOW_AT_RC + OTHER_ONLY)
def test_the_old_answer_is_a_prefix(shape, tmp_path):
    caller, _ = _repos(tmp_path)
    old = _old(gate._bypass_targets, shape, caller)
    new = gate._bypass_targets(shape, caller)
    assert new[:len(old)] == old
    assert None not in new


@pytest.mark.parametrize("shape", NO_BYPASS + STILL_MISSES)
def test_no_bypass(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is False
    assert gate._bypass_targets(shape, caller) == []
    assert gate._bypass_hits_rc(shape, caller, rc_common) is False


@pytest.mark.parametrize("shape", OTHER_ONLY)
def test_placed_only_in_the_other_repo(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is True
    assert _names(gate._bypass_targets(shape, caller)) == ["other"]
    assert gate._bypass_hits_rc(shape, caller, rc_common) is False


def test_a_new_target_is_appended_after_the_old_answer(tmp_path):
    """The walk with the reading places the dropped word's script first
    (statement order); the answer keeps the old one first and appends."""
    caller, rc_common = _repos(tmp_path)
    shape = f"$R=''; bash \"$R\" -c {_OTHER}; git -C ../rc commit -n"
    assert _names(_old(gate._bypass_targets, shape, caller)) == ["rc"]
    assert _names(gate._bypass_targets(shape, caller)) == ["rc", "other"]
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize(("shape", "names"), UNCHANGED)
def test_unchanged_answers(shape, names, tmp_path):
    caller, _ = _repos(tmp_path)
    assert gate._has_bypass(shape) is True
    assert _old(gate._has_bypass, shape) is True
    assert _names(gate._bypass_targets(shape, caller)) == names
    assert _names(_old(gate._bypass_targets, shape, caller)) == names


def _ps(**values):
    variables = dict(values)
    variables[gate._PS_HELD] = frozenset(values)
    return variables


@pytest.mark.parametrize(("word", "variables", "read"), [
    ('"$R"', _ps(r=""), "$R"),
    ('"$R"', _ps(r=gate._UNSET), "$R"),
    ('"$R$S"', _ps(r="", s=gate._UNSET), "$R$S"),
    ('"${R}"', _ps(r=""), "${R}"),
    ('"$env:R"', {}, "$env:R"),
    # A value the walk tagged as its own (S144-Q-307) reads the same.
    ('"$R"', _ps(r=gate._OWN_MARK + gate._UNSET + gate._OWN_MARK), "$R"),
    # Kept: a set value, a bash name, a name nothing assigned, text
    # around a reference, a space, a single quote, no reference.
    ('"$R"', _ps(r="x"), '"$R"'),
    ('"$R"', {"r": ""}, '"$R"'),
    ('"$U"', {}, '"$U"'),
    ('"$R$S"', _ps(r=""), '"$R$S"'),
    ('"x$R"', _ps(r=""), '"x$R"'),
    ('"$R:x"', _ps(r=""), '"$R:x"'),
    ('"$R $R"', _ps(r=""), '"$R $R"'),
    ("\"$R'x'\"", _ps(r=""), "\"$R'x'\""),
    ('"$$"', {}, '"$$"'),
    ("'$R'", _ps(r=""), "'$R'"),
    ("$R", _ps(r=""), "$R"),
    ('""', {}, '""'),
])
def test_ps_empty_word_reads_only_owned_empty_references(word, variables,
                                                         read):
    powershell = variables.get(gate._PS_HELD, frozenset())
    assert gate._ps_empty_word(word, variables, powershell) == read


def test_held_text_reads_it_only_under_the_mode():
    variables = _ps(r="")
    assert gate._held_text('bash "$R" -c x', variables) == "bash  -c x"
    assert _old(gate._held_text, 'bash "$R" -c x', variables) == (
        'bash "" -c x')


@pytest.mark.parametrize("text", [
    'bash "$R" -c x', 'git "${R}"', 'env "$env:R" bash',
])
def test_the_hint_names_each_form(text):
    assert gate._ps_empty_arg_hint(text)


@pytest.mark.parametrize("text", [
    "bash $R -c x", "bash '$R' -c x", 'bash "x$R"', 'bash ""',
])
def test_the_hint_skips_other_forms(text):
    assert not gate._ps_empty_arg_hint(text)


def test_the_memo_key_carries_the_mode():
    """A run with the reading off must not reuse an entry a run with it on
    made (one top-level call walks both)."""
    shape = f"$R=''; bash \"$R\" -c {_GIT}"

    def both():
        on = gate._has_bypass(shape, depth=1)
        token = gate._PS_EMPTY_ARG.set(False)
        try:
            off = gate._has_bypass(shape, depth=1)
        finally:
            gate._PS_EMPTY_ARG.reset(token)
        return on, off

    assert gate._memo_scope(both) == (True, False)
