r"""S144-Q-458: more option-only `set` forms move no position in a body.

S144-Q-455 reads an option-only `set` (_FUNC_SET_OPTIONS) as no move,
so S144-Q-361 binds the call's words in the body. It left out `-t`,
`-k`, `-f` (and their names), a lone `-`, a quoted option name and an
`-o` that is not its cluster's last letter (`-oe pipefail`), so
`f(){ set -t; git -C <rc> commit $1; }; f -n` was a MISS (fail open):
bash runs that commit with `-n` in <rc>.

Measured with Git Bash 5.2.37: each shape run from <tmp>/caller behind a
`git` function that prints its `-C` directory when it is given a bare
`-n` or `--no-verify`. NOW_AT_RC shapes run the commit in rc,
NOW_AT_OTHER in other, NOT_RUN shapes run no `-n`, STILL_MISSED shapes
run it in rc and stay uncounted (accepted residue, see that list).

DECISIONS (recorded in the commit):
- `t` / onecmd: bash still runs the rest of the function body after
  it, in a `bash -c` string and in a script file alike (measured; a
  script exits after the command that called the function, so later
  top-level lines do not run, which the top-level reading already
  ignores). It moves no position.
- `k` / keyword: it only changes how a literal `NAME=value` word in the
  source is read, never a word an expansion yields (assignment words
  are found before expansion), and the top-level reading already
  ignores it. It moves no position.
- `f` / noglob: it only turns pathname expansion off, which the static
  reading never does anyway. It moves no position.
- A lone `-` as the LAST word binds no position (`set -`, `set -e -`):
  bash leaves the positions as they are when no word follows it. Any
  word after it (`set - a`, `set - -`) binds new positions: still a
  move.
- An option name may be quoted whole (`'pipefail'`, `"pipefail"`): bash
  removes the quotes. A partly quoted name (`'pipe'fail`) and a quoted
  option word (`'-e'`) stay a move.
- `-o` / `+o` may stand anywhere in its cluster (`-oe pipefail`,
  `-eou pipefail`): bash reads the next word as its name and the rest
  of the cluster as letters. A cluster holding two `o` letters takes two
  names (`-oo pipefail errexit`) and stays a move.
- The long names of letters already read (`braceexpand`, `histexpand`,
  `physical`, `privileged`) are read too, as are `onecmd`, `keyword`,
  `noglob`. Every other name (`posix`, `emacs`, `vi`, `history`,
  `ignoreeof`, `interactive-comments`, `nolog`, `igncr`) and a lone `+`
  stay a move. `n` / noexec stays a move: bash runs nothing after it.
- No new mode or layer: read under S144-Q-382's mode (_FUNC_CALL_SHIFT)
  exactly as S144-Q-455 is, so its False is still the old reading and
  the old answers stay a prefix.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from tools import stop_claim_gate as gate

# S144-Q-455's pattern, verbatim: the reading before this row.
_Q455_OPTIONS = re.compile(
    r"set(?:[ \t]+(?:[-+][abehmpuvxBCEHPT]*o[ \t]+(?:allexport|errexit"
    r"|errtrace|functrace|hashall|monitor|noclobber|notify|nounset"
    r"|pipefail|verbose|xtrace)|[-+][abehmpuvxBCEHPT]+))+[ \t]*")

# Run from <tmp>/caller; ../rc is RC. Git Bash runs the commit in rc.
NOW_AT_RC = [
    "f(){ set -t; git -C ../rc commit $1; }; f -n",
    "f(){ set -k; git -C ../rc commit $1; }; f -n",
    "f(){ set -f; git -C ../rc commit $1; }; f -n",
    "f(){ set -tk; git -C ../rc commit $1; }; f -n",
    "f(){ set -; git -C ../rc commit $1; }; f -n",
    "f(){ set -e -; git -C ../rc commit $1; }; f -n",
    "f(){ set -o pipefail -; git -C ../rc commit $1; }; f -n",
    "f(){ set -o 'pipefail'; git -C ../rc commit $1; }; f -n",
    'f(){ set -o "pipefail"; git -C ../rc commit $1; }; f -n',
    "f(){ set -oe pipefail; git -C ../rc commit $1; }; f -n",
    "f(){ set -oe 'pipefail'; git -C ../rc commit $1; }; f -n",
    "f(){ set +oe pipefail; git -C ../rc commit $1; }; f -n",
    "f(){ set -eou pipefail; git -C ../rc commit $1; }; f -n",
    "f(){ set -o onecmd; git -C ../rc commit $1; }; f -n",
    "f(){ set -o keyword; git -C ../rc commit $1; }; f -n",
    "f(){ set -o noglob; git -C ../rc commit $1; }; f -n",
    "f(){ set -o braceexpand; git -C ../rc commit $1; }; f -n",
    "f(){ set -o histexpand; git -C ../rc commit $1; }; f -n",
    "f(){ set -o physical; git -C ../rc commit $1; }; f -n",
    "f(){ set -o privileged; git -C ../rc commit $1; }; f -n",
    "f(){ set -f; git -C ../rc commit $2; }; f a -n",
    "f(){ set -t; git -C ../rc commit $2; }; f a -n",
    "f(){ git -C ../rc commit $1; set -t; }; f -n",
    "f(){ git -C ../rc commit $1; set -; }; f -n",
    'f(){ set -k; git -C ../rc commit "$@"; }; f -n',
    # S144-Q-455 keeps the `set -- a`: no later statement reads a
    # position.
    "f(){ git -C ../rc commit $1; set -f; set -- a; }; f -n",
]
# Git Bash runs the commit in other: counted, not at rc.
NOW_AT_OTHER = [
    "f(){ set -t; git -C ../other commit $1; }; f -n",
    "f(){ set -; git -C ../other commit $1; }; f -n",
    "f(){ set -o 'noglob'; git -C ../other commit $1; }; f -n",
]
# Bash runs no `-n`: not counted before this row, and still not.
NOT_RUN = [
    "f(){ set - a; git -C ../rc commit $1; }; f -n",
    "f(){ set - -e; git -C ../rc commit $1; }; f -n",
    "f(){ set - -; git -C ../rc commit $1; }; f -n",
    "f(){ set -e - -; git -C ../rc commit $1; }; f -n",
    "f(){ set -o pipefail - a; git -C ../rc commit $1; }; f -n",
    "f(){ set -o 'pipefail' x; git -C ../rc commit $1; }; f -n",
    "f(){ set -t a; git -C ../rc commit $1; }; f -n",
    "f(){ set -f -- a; git -C ../rc commit $1; }; f -n",
    "f(){ set -tn; git -C ../rc commit $1; }; f -n",
    "f(){ set -on noexec; git -C ../rc commit $1; }; f -n",
    "f(){ set -o noexec -; git -C ../rc commit $1; }; f -n",
    "f(){ set -; git -C ../rc commit $1; }; f a",
    "f(){ set -k -; git -C ../rc commit $1; }; f a",
]
# Bash runs the commit in rc; not counted, accepted residue (each is
# still a move): two names for one cluster, a partly quoted name, a
# quoted option word, a name this row does not list, a lone `+`.
STILL_MISSED = [
    "f(){ set -oo pipefail errexit; git -C ../rc commit $1; }; f -n",
    "f(){ set -o 'pipe'fail; git -C ../rc commit $1; }; f -n",
    "f(){ set '-e'; git -C ../rc commit $1; }; f -n",
    "f(){ set -o posix; git -C ../rc commit $1; }; f -n",
    "f(){ set -o vi; git -C ../rc commit $1; }; f -n",
    "f(){ set +; git -C ../rc commit $1; }; f -n",
]


def _repos(tmp_path):
    for name in ("caller", "rc", "other"):
        (tmp_path / name / ".git").mkdir(parents=True, exist_ok=True)
    caller = (tmp_path / "caller").as_posix()
    return caller, gate._git_common_dir((tmp_path / "rc").as_posix())


def _names(targets):
    return [Path(t).name for t in targets]


def _before(func, *args, **kwargs):
    # S144-Q-382's mode off: the reading before S144-Q-382 exactly.
    token = gate._FUNC_CALL_SHIFT.set(False)
    try:
        return func(*args, **kwargs)
    finally:
        gate._FUNC_CALL_SHIFT.reset(token)


@pytest.mark.parametrize("shape", NOW_AT_RC)
def test_counts_at_rc(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is True
    assert gate._has_bypass_outer(shape) is True
    assert _names(gate._bypass_targets(shape, caller)) == ["rc"]
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize("shape", NOW_AT_OTHER)
def test_counts_at_other_not_rc(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is True
    assert _names(gate._bypass_targets(shape, caller)) == ["other"]
    assert gate._bypass_hits_rc(shape, caller, rc_common) is False


@pytest.mark.parametrize("shape", NOW_AT_RC + NOW_AT_OTHER)
def test_each_new_count_was_a_miss_under_q455s_pattern(
        shape, tmp_path, monkeypatch):
    caller, rc_common = _repos(tmp_path)
    monkeypatch.setattr(gate, "_FUNC_SET_OPTIONS", _Q455_OPTIONS)
    assert gate._has_bypass(shape) is False
    assert gate._has_bypass_outer(shape) is False
    assert gate._bypass_targets(shape, caller) == []
    assert gate._bypass_hits_rc(shape, caller, rc_common) is False


@pytest.mark.parametrize("shape", NOW_AT_RC + NOW_AT_OTHER)
def test_with_the_mode_off_each_is_still_the_old_miss(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert _before(gate._has_bypass, shape) is False
    assert _before(gate._has_bypass_outer, shape) is False
    assert _before(gate._bypass_targets, shape, caller) == []
    assert _before(gate._bypass_hits_rc, shape, caller, rc_common) is False


@pytest.mark.parametrize("shape", NOT_RUN)
def test_a_shape_bash_does_not_run_is_not_counted(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert _before(gate._has_bypass, shape) is False
    assert gate._has_bypass(shape) is False
    assert gate._bypass_targets(shape, caller) == []
    assert gate._bypass_hits_rc(shape, caller, rc_common) is False


@pytest.mark.parametrize("shape", STILL_MISSED)
def test_still_missed(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is False
    assert gate._bypass_hits_rc(shape, caller, rc_common) is False


@pytest.mark.parametrize("text", [
    "set -t", "set -k", "set -f", "set -tk", "set -abefhkmptuvxBCEHPT",
    "set -", "set -e -", "set -e -u -", "set -o pipefail -", "set \t-\t",
    "set -o 'pipefail'", 'set -o "pipefail"', "set -oe pipefail",
    "set +oe pipefail", "set -eou pipefail", "set -oe 'pipefail' -",
    "set -o onecmd", "set -o keyword", "set -o noglob",
    "set -o braceexpand", "set -o histexpand", "set -o physical",
    "set -o privileged",
])
def test_an_option_only_set_is_read(text):
    assert gate._FUNC_SET_OPTIONS.fullmatch(text) is not None
    assert _Q455_OPTIONS.fullmatch(text) is None


@pytest.mark.parametrize("text", [
    # S144-Q-455's own reading, unchanged.
    "set -e", "set +e", "set -eu", "set -o pipefail", "set -eo pipefail",
    "set -e -o pipefail -u", "set \t-e\t",
])
def test_q455s_forms_are_still_read(text):
    assert gate._FUNC_SET_OPTIONS.fullmatch(text) is not None


@pytest.mark.parametrize("text", [
    "set", "set +", "set --", "set - a", "set - -", "set - -e", "set -e - -",
    "set -e -- ", "set -o pipefail - a", "set -n", "set -tn", "set -fn",
    "set -o noexec", "set -on noexec", "set -oo pipefail errexit",
    "set -o 'pipe'fail", "set '-e'", "set -o 'pipefail' x",
    "set -o 'pipefail", "set -o pipefail'", "set -o 'pipefail\"",
    "set -o posix", "set -o vi", "set -o emacs", "set -o history",
    "set -o ignoreeof", "set -o interactive-comments", "set -o nolog",
    "set -o igncr", "set -o", "set -o -e", "set -o $x", "set -$x",
    "set -t a", "set -e;x", "set -;x", "sets -t", "set -o noglobx",
    "set -o 'noglob'x", "set -t\n-k", "set -\n",
])
def test_any_other_set_is_not_option_only(text):
    assert gate._FUNC_SET_OPTIONS.fullmatch(text) is None
