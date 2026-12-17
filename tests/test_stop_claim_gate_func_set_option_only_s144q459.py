r"""S144-Q-459: an option-only `set` no longer ends a `set -- WORDS` reading.

S144-Q-447 reads a body's `set -- WORDS` (_func_shift_entry) and ends
that reading at any later statement holding a `set`, `shift`, `eval`,
`source` or `.` word (_func_set_lost), an option-only `set` included.
So `f(){ set -- -n; set -e; git -C <rc> commit $1; }; f a` was a MISS
(fail open): bash runs that commit with `-n` in <rc>, the gate read the
call's `a`.

Measured with Git Bash 5.2.37: each shape run from <tmp>/caller behind a
`git` function that prints its `-C` directory when it is given a bare
`-n` or `--no-verify`. NOW_AT_RC shapes run the commit in rc,
NOW_AT_OTHER in other, NOT_RUN shapes run no `-n`, UNCHANGED_AT_RC
shapes were counted at rc before and still are, STILL_MISSED shapes run
it in rc and stay uncounted, COUNTED_NOT_RUN shapes run none and are
counted (accepted, see that list).

DECISIONS (recorded in the commit):
- A statement whose text past its heads is an option-only `set`, as
  S144-Q-455 / S144-Q-458 / S144-Q-460 / S144-Q-461 read one for
  _func_set_kept (_FUNC_SET_OPTIONS or _func_set_option_words), no
  longer ends the reading. Both readers call one predicate,
  _func_set_option_only, so they agree.
- The rest of the statement is still read for a lost word: the `set` is
  cut out of the raw statement first (_func_set_ends), so a head or a
  joined continuation holding `eval` / `shift` / `set -- a` still ends
  it.
- A refused `set` (`-i`, an unknown name) moves no position, so it is
  read too, with S144-Q-461's accepted over-count: after an EARLIER
  `set -e` bash leaves the function at the refusal (COUNTED_NOT_RUN),
  the class the gate already counts for any failing command under
  errexit. Counting is the fail-closed side.
- `-n` / `-o noexec`, `r`, a `set` that binds words, an expanded,
  redirected or partly read word still end the reading, as before.
- No new mode or layer: read under S144-Q-382's mode (_FUNC_CALL_SHIFT),
  so the old answers stay a prefix.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tools import stop_claim_gate as gate

_RC = "git -C ../rc commit $1; }; f a"

# Run from <tmp>/caller; ../rc is RC. Git Bash runs the commit in rc.
NOW_AT_RC = [
    "f(){ set -- -n; set -e; " + _RC,
    "f(){ set -- -n; set -t; " + _RC,
    "f(){ set -- -n; set -u; " + _RC,
    "f(){ set -- -n; set +e; " + _RC,
    "f(){ set -- -n; set -o pipefail; " + _RC,
    "f(){ set -- -n; set -eu; " + _RC,
    "f(){ set -- -n; set -e -o pipefail; " + _RC,
    "f(){ set -- -n; set -x; " + _RC,
    "f(){ set -- -n; set -; " + _RC,
    "f(){ set -- -n; set +; " + _RC,
    "f(){ set -- -n; set; " + _RC,
    "f(){ set -- -n; set -o; " + _RC,
    "f(){ set -- -n; set -o posix; " + _RC,
    "f(){ set -- -n; set -o vi; " + _RC,
    "f(){ set -- -n; set -oo pipefail errexit; " + _RC,
    "f(){ set -- -n; set '-e'; " + _RC,
    "f(){ set -- -n; set -o 'pipe'fail; " + _RC,
    "f(){ set -- -n; set -o 'pipefail'; " + _RC,
    'f(){ set -- -n; set -o "pipefail"; ' + _RC,
    "f(){ set -- -n; set -oe pipefail; " + _RC,
    "f(){ set -- -n; set +n; " + _RC,
    "f(){ set -- -n; set +o noexec; " + _RC,
    "f(){ set -- -n; set -k; " + _RC,
    "f(){ set -- -n; set -f; " + _RC,
    "f(){ set -- -n; set -e; set -u; " + _RC,
    "f(){ set -- -n; set -e && " + _RC,
    "f(){ set -- -n; true && set -e; " + _RC,
    "f(){ set -- -n; if true; then set -e; fi; " + _RC,
    "f(){ set -- -n; { set -e; }; " + _RC,
    "f(){ set -- -n; set -e; g(){ :; }; " + _RC,
    # Read past the `set -e` as the base reads each without it.
    "f(){ set -- -n; set -e; eval :; " + _RC,
    "f(){ set -- -n; set -e; echo ${1:-x}; " + _RC,
    "f(){ set -- -n; set -e; for x in 1; do :; done; " + _RC,
    # A refused `set` moves no position (S144-Q-461).
    "f(){ set -- -n; set -i; " + _RC,
    "f(){ set -- -n; set -o bogus; " + _RC,
    "f(){ set -- -n; set -s; " + _RC,
    "f(){ set -- a -n; set -e; git -C ../rc commit $2; }; f x",
    "f(){ set -- x -n; set -e; shift; git -C ../rc commit $1; }; f a",
    "f(){ set -- -n; set -e; git -C ../rc commit ${@:1}; }; f a",
    "f(){ set -- -n; set -e; git -C ../rc commit $*; }; f a",
    "g(){ git -C ../rc commit $1; }; f(){ set -- -n; set -e; g $@; }; f a",
    ('g(){ git -C ../rc commit $1; }; f(){ set -- -n; set -e; g "$@"; }; '
     "f a"),
]
# Git Bash runs the commit in other: counted, not at rc.
NOW_AT_OTHER = [
    "f(){ set -- -n; set -e; git -C ../other commit $1; }; f a",
]
# Bash runs no `-n`: not counted before this row, and still not.
NOT_RUN = [
    "f(){ set -- a; set -e; git -C ../rc commit $1; }; f -n",
    "f(){ set -- a; set -u; git -C ../rc commit $1; }; f -n",
    "f(){ set -- a; set -o pipefail; git -C ../rc commit $1; }; f -n",
    "f(){ set -- -n; set -n; " + _RC,
    "f(){ set -- a; set -n; git -C ../rc commit $1; }; f -n",
    "f(){ set -- -n; set -o noexec; " + _RC,
    "f(){ set -- -n; set -e -- a; git -C ../rc commit $1; }; f x",
    "f(){ set -- -n; set - a; git -C ../rc commit $1; }; f x",
    "f(){ set -- -n; set a; git -C ../rc commit $1; }; f x",
    "f(){ set -- -n; set -e a; git -C ../rc commit $1; }; f x",
    "f(){ set -- -n; set -e; shift; " + _RC,
    "f(){ set -- -n; set -e; set -- a; git -C ../rc commit $1; }; f x",
    "f(){ set -- -n; set -e; eval 'set -- a'; git -C ../rc commit $1; }; f x",
    "f(){ set -- -n; set -e; eval set -- a; git -C ../rc commit $1; }; f x",
    ("f(){ set -- -n; set -e; for x in 1; do set -- a; done; "
     "git -C ../rc commit $1; }; f x"),
    "f(){ set -- a; set -e; eval :; git -C ../rc commit $1; }; f -n",
    "f(){ set -- a; set -e; echo ${1:-x}; git -C ../rc commit $1; }; f -n",
    "f(){ set -- a; set -e && git -C ../rc commit $1; }; f -n",
    "f(){ set -- a; { set -e; }; git -C ../rc commit $1; }; f -n",
]
# Counted at rc before this row and still (bash runs each in rc).
UNCHANGED_AT_RC = [
    "f(){ set -- a; set -e -- -n; git -C ../rc commit $1; }; f x",
    "f(){ set -e; set -- -n; " + _RC,
]
# Bash runs the commit in rc; not counted, accepted residue: `r` stays a
# move (S144-Q-461); a `source` / `.`, an expanded word or a redirected
# `set` ends the reading (S144-Q-447: a lost word that is not an
# option-only `set` as read here).
STILL_MISSED = [
    "f(){ set -- -n; set -r; " + _RC,
    "f(){ set -- -n; set -e; source /dev/null; " + _RC,
    "f(){ set -- -n; set -e; . /dev/null; " + _RC,
    "f(){ set -- -n; set -e $x; " + _RC,
    "f(){ set -- -n; set -e 2>/dev/null; " + _RC,
]
# Bash runs none (it leaves the function at the refused `set`, errexit
# being on); counted: S144-Q-461's accepted over-count, the class the
# base already counts for a failing command under errexit.
COUNTED_NOT_RUN = [
    "f(){ set -- -n; set -e; set -i; " + _RC,
    "f(){ set -- -n; set -e; set -o bogus; " + _RC,
    "f(){ set -e; set -- -n; set -o bogus; " + _RC,
]
_BASE_COUNTED = "f(){ set -e; false; git -C ../rc commit $1; }; f -n"


def _repos(tmp_path):
    for name in ("caller", "rc", "other"):
        (tmp_path / name / ".git").mkdir(parents=True, exist_ok=True)
    caller = (tmp_path / "caller").as_posix()
    return caller, gate._git_common_dir((tmp_path / "rc").as_posix())


def _names(targets):
    return [Path(t).name for t in targets]


def _with(var, value, func, *args, **kwargs):
    token = var.set(value)
    try:
        return func(*args, **kwargs)
    finally:
        var.reset(token)


def _before(func, *args, **kwargs):
    # S144-Q-382's mode off: no `set` is read.
    return _with(gate._FUNC_CALL_SHIFT, False, func, *args, **kwargs)


def _q447(raw, _text):
    # S144-Q-447's ending, before this row: any `set` word ends it.
    return gate._func_set_lost(raw)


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
def test_each_new_count_was_a_miss_under_the_q447_ending(
        shape, tmp_path, monkeypatch):
    caller, rc_common = _repos(tmp_path)
    monkeypatch.setattr(gate, "_func_set_ends", _q447)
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


@pytest.mark.parametrize("shape", UNCHANGED_AT_RC)
def test_an_unchanged_shape_counted_before(shape, tmp_path, monkeypatch):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is True
    assert _names(gate._bypass_targets(shape, caller)) == ["rc"]
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True
    monkeypatch.setattr(gate, "_func_set_ends", _q447)
    assert gate._has_bypass(shape) is True
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize("shape", STILL_MISSED)
def test_still_missed(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is False
    assert gate._bypass_hits_rc(shape, caller, rc_common) is False


@pytest.mark.parametrize("shape", COUNTED_NOT_RUN)
def test_an_earlier_errexit_is_the_accepted_over_count(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True
    # The base already counts the same class.
    assert gate._bypass_hits_rc(_BASE_COUNTED, caller, rc_common) is True


@pytest.mark.parametrize(("raw", "text"), [
    ("set -e", "set -e"),
    (" set -e", "set -e"),
    (" then set -e", "set -e"),
    ("set -o pipefail", "set -o pipefail"),
    ("set", "set"),
    ("set -i", "set -i"),
    ("set +n", "set +n"),
    ("set '-e'", "set '-e'"),
    (" set -e ", " set -e "),
])
def test_an_option_only_set_does_not_end_it(raw, text):
    assert gate._func_set_ends(raw, text) is False
    assert gate._func_set_lost(raw) is True


@pytest.mark.parametrize(("raw", "text"), [
    ("set -n", "set -n"),
    ("set -o noexec", "set -o noexec"),
    ("set -r", "set -r"),
    ("set -- a", "set -- a"),
    ("set - a", "set - a"),
    ("set -e a", "set -e a"),
    ("set -e $x", "set -e $x"),
    ("set -e 2>/dev/null", "set -e 2>/dev/null"),
    ("set -e; shift", "set -e; shift"),
    ("shift", "shift"),
    ("eval :", "eval :"),
    ("source x", "source x"),
    (". x", ". x"),
    # The `set` is cut out first; the rest still ends the reading.
    ("x=$(eval a; set -e", "set -e"),
    ("eval set -e", "set -e"),
    ("set -e", "set -- a"),
])
def test_any_other_lost_word_still_ends_it(raw, text):
    assert gate._func_set_ends(raw, text) is True


@pytest.mark.parametrize("raw", ["git commit $1", "echo a", " then :"])
def test_a_statement_with_no_lost_word_never_ends_it(raw):
    assert gate._func_set_ends(raw, raw) is False


@pytest.mark.parametrize("text", [
    "set -e", "set -o pipefail", "set -eo pipefail", "set -", "set",
    "set -o", "set -o posix", "set '-e'", "set -i", "set -o bogus",
    "set -n", "set -o noexec", "set -r", "set -- a", "set - a", "set a",
    "set -e a", "set -e $x", "set -e 2>/dev/null", "sets", "shift",
])
def test_both_readers_agree(text):
    # _func_set_kept (S144-Q-455) reads the same option-only `set`.
    assert gate._func_set_option_only(text) is bool(
        gate._FUNC_SET_OPTIONS.fullmatch(text)
        or gate._func_set_option_words(text))
    if gate._func_set_option_only(text):
        assert gate._func_set_kept((text,), 0) is True
