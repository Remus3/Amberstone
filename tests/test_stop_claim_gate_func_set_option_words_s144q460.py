r"""S144-Q-460: an option-only `set` is read word by word, quotes removed.

S144-Q-455 and S144-Q-458 read an option-only `set` with one pattern
(_FUNC_SET_OPTIONS), so S144-Q-361 binds the call's words in a body
holding one. Five forms bash leaves the positions untouched for were
still read as a move, so `f(){ set -o posix; git -C <rc> commit $1; };
f -n` was a MISS (fail open): bash runs that commit with `-n` in <rc>.
The five: two `o` letters in one cluster (`-oo pipefail errexit`), a
partly quoted name (`'pipe'fail`), a quoted option word (`'-e'`), a
name neither row listed (`posix`, `vi`, `emacs`, `history`,
`ignoreeof`, `interactive-comments`, `nolog`, `igncr`) and a lone `+`.

Measured with Git Bash 5.2.37: each shape run from <tmp>/caller behind a
`git` function that prints its `-C` directory when it is given a bare
`-n` or `--no-verify`. NOW_AT_RC shapes run the commit in rc,
NOW_AT_OTHER in other, NOT_RUN shapes run no `-n`, READ_BY_Q461 shapes
run it in rc and were left uncounted by this row (S144-Q-461 counts
them).

DECISIONS (recorded in the commit):
- A word is read only when it is letters, `-` and `+`, bare or in
  `'...'` / `"..."` segments (nothing a quote could change), and is
  read with its quotes removed, as bash hands it to `set`.
- Read as bash's set_builtin reads them: a lone `-` ends the options,
  and binds no position only as the LAST word (`set '-' a` binds); a
  `--` binds (an empty list unsets every position); a lone `+` is a
  flag word with no letter (`set +` moves nothing, `set + a` binds `a`);
  every `o` in a cluster takes the next word as its name, in turn
  (`-oo pipefail errexit`); any other word binds positions.
- Names read: every name Git Bash 5.2.37 lists for `set -o` but
  `noexec` (bash runs nothing after it). `igncr` is MSYS only; another
  bash refuses it as an invalid name and still moves no position.
- Still a move here: a bare `set`, an `-o` with no name or with a `-` /
  `+` word or an unknown name after it, an `-o` cluster one name short,
  and `+o noexec` / `+n`. S144-Q-461 reads those (READ_BY_Q461 below;
  tests/test_stop_claim_gate_func_set_refused_s144q461.py).
- No new mode or layer: read in _func_set_kept beside _FUNC_SET_OPTIONS
  under S144-Q-382's mode (_FUNC_CALL_SHIFT), as S144-Q-455 and
  S144-Q-458 are, so the old answers stay a prefix.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tools import stop_claim_gate as gate

_RC = "git -C ../rc commit $1; }; f -n"

# Run from <tmp>/caller; ../rc is RC. Git Bash runs the commit in rc.
NOW_AT_RC = [
    "f(){ set -oo pipefail errexit; " + _RC,
    "f(){ set +oo pipefail errexit; " + _RC,
    "f(){ set -oeo pipefail errexit; " + _RC,
    "f(){ set -oo pipefail errexit -; " + _RC,
    "f(){ set -oo vi emacs; " + _RC,
    "f(){ set -o 'pipe'fail; " + _RC,
    'f(){ set -o "pipe"fail; ' + _RC,
    "f(){ set -o pipe'fail'; " + _RC,
    "f(){ set -o 'pipe'\"fail\"; " + _RC,
    "f(){ set '-e'; " + _RC,
    'f(){ set "-e"; ' + _RC,
    "f(){ set -'e'; " + _RC,
    "f(){ set '-'e; " + _RC,
    "f(){ set '-eu'; " + _RC,
    "f(){ set '-o' pipefail; " + _RC,
    "f(){ set '-oe' pipefail; " + _RC,
    "f(){ set -e '-'; " + _RC,
    "f(){ set '-'; " + _RC,
    'f(){ set "-"; ' + _RC,
    "f(){ set -o posix; " + _RC,
    "f(){ set +o posix; " + _RC,
    "f(){ set -o vi; " + _RC,
    "f(){ set -o emacs; " + _RC,
    "f(){ set -o history; " + _RC,
    "f(){ set -o ignoreeof; " + _RC,
    "f(){ set -o interactive-comments; " + _RC,
    "f(){ set +o interactive-comments; " + _RC,
    "f(){ set -o nolog; " + _RC,
    "f(){ set -o igncr; " + _RC,
    "f(){ set -oe posix; " + _RC,
    "f(){ set +; " + _RC,
    "f(){ set -e +; " + _RC,
    "f(){ set + -e; " + _RC,
    "f(){ set + +; " + _RC,
    "f(){ set + -o pipefail; " + _RC,
    "f(){ set '+'; " + _RC,
    "f(){ set + -; " + _RC,
    "f(){ set -oo pipefail errexit; git -C ../rc commit $2; }; f a -n",
    "f(){ set '-e'; git -C ../rc commit $2; }; f a -n",
    "f(){ set +; git -C ../rc commit $2; }; f a -n",
    "f(){ set -o posix; git -C ../rc commit $2; }; f a -n",
    "f(){ git -C ../rc commit $1; set +; }; f -n",
    "f(){ git -C ../rc commit $1; set -o vi; }; f -n",
    'f(){ set -o posix; git -C ../rc commit "$@"; }; f -n',
]
# Git Bash runs the commit in other: counted, not at rc.
NOW_AT_OTHER = [
    "f(){ set -o posix; git -C ../other commit $1; }; f -n",
    "f(){ set +; git -C ../other commit $1; }; f -n",
    "f(){ set -o 'pipe'fail; git -C ../other commit $1; }; f -n",
]
# Bash runs no `-n`: not counted before this row, and still not.
NOT_RUN = [
    "f(){ set + a; " + _RC,
    "f(){ set '-' a; " + _RC,
    "f(){ set '--'; " + _RC,
    'f(){ set "--" a; ' + _RC,
    "f(){ set ''; " + _RC,
    "f(){ set -e ''; " + _RC,
    "f(){ set -o posix a; " + _RC,
    "f(){ set -oo pipefail errexit a; " + _RC,
    "f(){ set -o 'pipe'fail a; " + _RC,
    "f(){ set '-e' a; " + _RC,
    "f(){ set + --; " + _RC,
    "f(){ set -o 'no'exec; " + _RC,
    "f(){ set '-n'; " + _RC,
    "f(){ set -oo pipefail noexec; " + _RC,
    "f(){ set -e - +; " + _RC,
    "f(){ set - a; " + _RC,
    "f(){ set -e - -; " + _RC,
    "f(){ set +; git -C ../rc commit $1; }; f a",
]
# Bash runs the commit in rc. Left a move by this row (a bare `set`, an
# `-o` with no name, with a `-` / `+` word or an unknown name after it, a
# cluster one name short, `+o noexec` / `+n`); S144-Q-461 counts them.
READ_BY_Q461 = [
    "f(){ set; " + _RC,
    "f(){ set -o; " + _RC,
    "f(){ set -o -e; " + _RC,
    "f(){ set -o -; " + _RC,
    "f(){ set -o bogus; " + _RC,
    "f(){ set -oo pipefail; " + _RC,
    "f(){ set +o 'no'exec; " + _RC,
    "f(){ set +n; " + _RC,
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
def test_each_new_count_was_a_miss_under_the_pattern_alone(
        shape, tmp_path, monkeypatch):
    caller, rc_common = _repos(tmp_path)
    monkeypatch.setattr(gate, "_func_set_option_words", lambda _text: False)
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


@pytest.mark.parametrize("shape", READ_BY_Q461)
def test_this_rows_residue_is_counted_since_q461(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is True
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize("text", [
    "set -oo pipefail errexit", "set +oo pipefail errexit",
    "set -oeo pipefail errexit", "set -oo pipefail errexit -",
    "set -ooo vi emacs posix", "set -o 'pipe'fail", 'set -o "pipe"fail',
    "set -o pipe'fail'", "set -o 'pipe'\"fail\"", "set -o ''pipefail",
    "set '-e'", 'set "-e"', "set -'e'", "set '-'e", "set '-eu'",
    "set '-o' pipefail", "set '-oe' pipefail", "set -e '-'", "set '-'",
    'set "-"', "set -o posix", "set +o posix", "set -o vi",
    "set -o emacs", "set -o history", "set -o ignoreeof",
    "set -o interactive-comments", "set -o nolog", "set -o igncr",
    "set +", "set -e +", "set + -e", "set + +", "set '+'", "set + -",
    "set\t+\t", "set -oe posix -",
])
def test_an_option_only_set_is_read_word_by_word(text):
    assert gate._func_set_option_words(text) is True
    assert gate._FUNC_SET_OPTIONS.fullmatch(text) is None


@pytest.mark.parametrize("text", [
    # S144-Q-455's and S144-Q-458's forms: the word reading holds them
    # too, so it never reads fewer.
    "set -e", "set +e", "set -eu", "set -o pipefail", "set -eo pipefail",
    "set -e -o pipefail -u", "set \t-e\t", "set -abhmpuvxBCEHPT",
    "set -t", "set -k", "set -f", "set -", "set -e -", "set -o 'pipefail'",
    'set -o "pipefail"', "set -oe pipefail", "set -eou pipefail",
    "set -oe 'pipefail' -", "set -o onecmd", "set -o privileged",
])
def test_the_patterns_forms_are_read_too(text):
    assert gate._FUNC_SET_OPTIONS.fullmatch(text) is not None
    assert gate._func_set_option_words(text) is True


@pytest.mark.parametrize("text", [
    "set --", "set '--'", 'set "--" a', "set - a", "set - -",
    "set - -e", "set -e - -", "set -e - +", "set + a", "set + --",
    "set ''", "set -e ''", "set -o posix a", "set -oo pipefail errexit a",
    "set -o 'pipe'fail a", "set '-e' a", "set -n", "set '-n'", "set -tn",
    "set -on noexec", "set -o noexec", "set -o 'no'exec",
    "set -oo pipefail noexec", "set -o $x", "set -$x",
    "set -o 'pipefail", "set -o pipefail'", "set -o 'pipefail\"",
    "set -o 'pi pe'fail", "set -o pipe\\fail", "set -t a", "set -e;x",
    "set -;x", "sets -t", "set -t\n-k", "set -\n", "set -e 2>/dev/null",
    "set -e*", "builtin set -e", "set -o pipefail x",
])
def test_any_other_set_is_not_read(text):
    assert gate._func_set_option_words(text) is False


@pytest.mark.parametrize("text", [
    # Not read by this row; S144-Q-461 reads them (bash moves nothing).
    "set", "set +o noexec", "set +n", "set -o", "set -o -e", "set -o -",
    "set -o +", "set -o bogus", "set -oo pipefail", "set -o PIPEFAIL",
    "set -o noglobx", "set -o 'noglob'x", "set +-", "set -i",
    "set -o '-e'",
])
def test_read_since_q461(text):
    assert gate._func_set_option_words(text) is True


@pytest.mark.parametrize(("statements", "moves"), [
    (("f(){ set -o posix", " git commit $1"), False),
    (("f(){ set +", " git commit $1"), False),
    (("f(){ git commit $1", " set '-e'"), False),
    (("f(){ set + a", " git commit $1"), True),
    (("f(){ set -o posix a", " git commit $1"), True),
])
def test_moves_reads_the_body(statements, moves):
    assert gate._func_moves(statements) is moves
    assert _before(gate._func_moves, statements) is True
