"""S144-Q-288: a bash backslash escape that quotes a quote or a blank is
read as bash reads it, so a nested `bash -c` launcher quoted with the
`'\\''` close-escape-reopen idiom (`bash -c 'bash -c '\\''git -C <rc>
commit -n'\\'''`), with `\\"` inside double quotes (`bash -c "bash -c
\\"git -C <rc> commit -n\\""`) or with a `\\ ` word escape (`bash -c git\\
-C\\ <rc>\\ commit\\ -n`) is counted at RC.

_tokens reads quote pairs only (`'...'`, `"..."`), never a backslash, so
`'bash -c '\\''git` paired the `''` after the backslash and the launcher
script came out as `bash -c \\git`: the nested commit was never counted
(depth 2 and deeper; with `--no-verify` the answer alternated by depth
parity). GNU bash runs the commit in every shape (measured with a stand-in
`git() { printf 'RAN %s\\n' "$*"; }`).

The fix (contextvar _BASH_ESCAPES, _escape_reading): _readings (EXTRA only)
adds one more reading of each text in which such an escape is written as
the quote pair the tokenizer already reads (`\\'` as `"'"`, `\\"` and `\\ `
as `'"'` / `' '`, `\\"` inside double quotes as `"'"'"`, `\\\\` there as one
backslash). The readings before it are still walked, and _bypass_targets
appends only the targets the walk with it places beyond the answer before
this row (_BASH_ESCAPES recording), so that answer stays its prefix.
"""
from __future__ import annotations

import contextvars
from pathlib import Path

import pytest

from tools import stop_claim_gate as gate

BS = "\\"
G = "git -C ../rc commit -n"


def _sq(body, depth):
    """BODY run DEPTH `bash -c '...'` levels deep, the `'\\''` idiom."""
    for _ in range(depth):
        body = "bash -c '" + body.replace("'", "'" + BS + "''") + "'"
    return body


def _dq(body, depth):
    """BODY run DEPTH `bash -c "..."` levels deep, escaped as bash needs."""
    for _ in range(depth):
        body = ('bash -c "' + body.replace(BS, BS + BS).replace('"', BS + '"')
                + '"')
    return body


# Run from <tmp>/caller; ../rc is RC. GNU bash runs the commit in each.
# Never counted before (_has_bypass False, []); now placed at RC.
PLACED_NOW = [
    _sq(G, 2),
    _sq(G, 3),
    _sq(G, 4),
    _dq(G, 2),
    _dq(G, 3),
    _dq(G, 4),
    "bash -c git" + BS + " -C" + BS + " ../rc" + BS + " commit" + BS + " -n",
    _sq("cd ../rc; git commit -n", 2),
    # An EV_BYPASS flag: before, the answer alternated by depth parity.
    _sq("git -C ../rc push --no-verify", 3),
    # Mixed: a double-quoted script inside the single-quote idiom.
    _sq(_dq(G, 1), 2),
    _dq(_sq(G, 1), 2),
]
# Past BYPASS_NEST_MAX the walk fails closed (S144-Q-287), now reached.
FAIL_CLOSED_NOW = [
    _sq(G, 5),
    _dq(G, 5),
]
# Counted before at a wrong place: that answer is kept as the prefix and
# the place bash runs it is appended.
APPENDED = [
    (_sq("cd ../rc && git commit -n -m 'a b'", 2), ["caller", "rc"]),
]
# Bash runs no commit in these (it prints the text): still uncounted.
NOT_COUNTED = [
    _sq("echo '" + G + "'", 1),
    "echo " + BS + "'" + G + BS + "'",
    'echo ' + BS + '"' + G + BS + '"',
    _sq("git -C ../rc status", 3),
    _dq("git -C ../rc log -n 3", 3),
    _dq('echo "' + G + '"', 1),
    "echo a" + BS + " b; git -C ../rc status",
]
# Already counted before this row, each answer measured on the base.
UNCHANGED = [
    (_sq(G, 1), ["rc"]),
    (_dq(G, 1), ["rc"]),
    ("git -C ../rc commit -m " + BS + "'x" + BS + "' -n", ["rc"]),
    (_sq("git -C ../rc push --no-verify", 2), ["rc"]),
    (_sq("git -C ../rc push --no-verify", 4), ["rc"]),
    # `git am -n` is placed through the raw text already (measured).
    (_sq("git -C ../rc am -n x.patch", 2), ["rc"]),
    ("git -C ../other commit -n; " + _sq(G, 1), ["other", "rc"]),
]


def _repos(tmp_path):
    for name in ("rc", "other", "caller"):
        (tmp_path / name / ".git").mkdir(parents=True, exist_ok=True)
    caller = (tmp_path / "caller").as_posix()
    return caller, gate._git_common_dir((tmp_path / "rc").as_posix())


def _names(targets):
    return [None if t is None else Path(t).name for t in targets]


def _old(func, *args, **kwargs):
    """FUNC(*ARGS) with the escape reading off: the walk before this row
    (on the base, where _BASH_ESCAPES does not exist, the walk as is)."""
    def run():
        mode = getattr(gate, "_BASH_ESCAPES", None)
        if mode is not None:
            mode.set(False)
        return func(*args, **kwargs)
    return contextvars.copy_context().run(run)


@pytest.mark.parametrize("shape", PLACED_NOW)
def test_an_escaped_launcher_nest_is_placed_at_rc(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert _old(gate._has_bypass, shape) is False
    assert _old(gate._bypass_targets, shape, caller) == []
    assert _old(gate._bypass_hits_rc, shape, caller, rc_common) is False
    assert gate._has_bypass(shape) is True
    assert _names(gate._bypass_targets(shape, caller)) == ["rc"]
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize("shape", FAIL_CLOSED_NOW)
def test_past_the_cap_an_escaped_nest_fails_closed(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert _old(gate._has_bypass, shape) is False
    assert _old(gate._bypass_targets, shape, caller) == []
    assert gate._has_bypass(shape) is True
    assert gate._bypass_targets(shape, caller) == [None]
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize(("shape", "names"), APPENDED)
def test_a_misplaced_answer_gains_the_place_bash_runs_it(shape, names,
                                                         tmp_path):
    caller, _rc = _repos(tmp_path)
    assert _names(_old(gate._bypass_targets, shape, caller)) == names[:1]
    assert _names(gate._bypass_targets(shape, caller)) == names


@pytest.mark.parametrize("shape", NOT_COUNTED)
def test_printed_text_stays_uncounted(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is False
    assert gate._bypass_targets(shape, caller) == []
    assert gate._bypass_hits_rc(shape, caller, rc_common) is False


@pytest.mark.parametrize(("shape", "names"), UNCHANGED)
def test_an_answer_counted_before_is_unchanged(shape, names, tmp_path):
    caller, _rc = _repos(tmp_path)
    assert _names(_old(gate._bypass_targets, shape, caller)) == names
    assert _names(gate._bypass_targets(shape, caller)) == names


@pytest.mark.parametrize("shape", PLACED_NOW + FAIL_CLOSED_NOW + NOT_COUNTED
                         + [s for s, _n in APPENDED]
                         + [s for s, _n in UNCHANGED])
def test_the_old_answer_is_a_prefix(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    old = _old(gate._bypass_targets, shape, caller)
    new = gate._bypass_targets(shape, caller)
    assert new[:len(old)] == old
    if _old(gate._bypass_hits_rc, shape, caller, rc_common):
        assert gate._bypass_hits_rc(shape, caller, rc_common)
    if _old(gate._has_bypass, shape):
        assert gate._has_bypass(shape)
    # The two never disagree on whether COMMAND is counted.
    assert gate._has_bypass(shape) is bool(new)


def test_the_rm698_walk_is_unchanged():
    """EXTRA=False is the RM-698 walk exactly: no escape reading."""
    for shape in (_sq(G, 2), _dq(G, 2), _sq(G, 3)):
        assert gate._has_bypass(shape, extra=False) is False
    assert gate._readings(_sq(G, 2)) == [_sq(G, 2)]


def test_escape_reading_writes_each_escape_as_a_quote_pair():
    read = gate._escape_reading
    assert read("a " + BS + "'b") == "a \"'\"b"
    assert read("a " + BS + '"b') == "a '\"'b"
    assert read("a" + BS + " b") == "a' 'b"
    assert read('"a ' + BS + '"b' + BS + '" c"') == (
        '"a "\'"\'"b"\'"\'" c"')
    assert read('"' + BS + BS + BS + '"x"') == '"' + BS + '"\'"\'"x"'
    assert gate._tokens(read(_sq(G, 2))) == ["bash", "-c", _sq(G, 1)]
    assert gate._tokens(read(_dq(G, 2))) == ["bash", "-c", _dq(G, 1)]


def test_escape_reading_keeps_text_with_nothing_to_read():
    read = gate._escape_reading
    for text in ("git -C C:" + BS + "x" + BS + "rc commit -n",
                 BS + BS + "server" + BS + "share",
                 "echo 'a" + BS + "' b",
                 '"a ' + BS + '$x"',
                 "git commit -n # it" + BS + "'s",
                 # Unterminated: bash runs nothing, so no reading.
                 "echo " + BS + "' 'x",
                 "a" + BS + "\nb"):
        assert read(text) == text


def test_readings_add_the_escape_reading_last():
    shape = _sq(G, 2)
    texts = gate._readings(shape, extra=True)
    assert texts[0] == shape
    assert texts[-1] == gate._escape_reading(shape) != shape


def _readings_in(mode, shape):
    def run():
        gate._BASH_ESCAPES.set(mode)
        return gate._readings(shape, extra=True), gate._readings(shape,
                                                                 extra=True)
    return contextvars.copy_context().run(run)


def test_recording_mode_adds_none_and_records_once():
    seen = []
    first, second = _readings_in(seen, _sq(G, 2))
    assert first == second == [_sq(G, 2)]
    assert seen == ["escape"]


def test_recording_mode_records_nothing_without_an_escape():
    seen = []
    _readings_in(seen, _sq(G, 1))
    assert seen == []


def test_off_mode_adds_none():
    first, _second = _readings_in(False, _sq(G, 2))
    assert first == [_sq(G, 2)]


def test_the_memo_keys_the_escape_mode():
    """One memo scope: the recording answer is never reused for True."""
    shape = _sq(G, 2)

    def both():
        token = gate._BASH_ESCAPES.set([])
        try:
            recording = gate._has_bypass(shape)
        finally:
            gate._BASH_ESCAPES.reset(token)
        return recording, gate._has_bypass(shape)

    assert contextvars.copy_context().run(gate._memo_scope, both) == (
        False, True)


def test_the_answer_before_this_row_is_computed_recording(monkeypatch,
                                                          tmp_path):
    """_bypass_targets computes the inner answer with _BASH_ESCAPES
    recording, and walks with it on only when an escape reading was seen."""
    caller, _rc = _repos(tmp_path)
    modes = []
    inner = gate._bypass_targets_capped

    def spy(command, cwd):
        modes.append(gate._BASH_ESCAPES.get())
        return inner(command, cwd)

    monkeypatch.setattr(gate, "_bypass_targets_capped", spy)
    gate._bypass_targets("git -C ../rc status", caller)
    assert len(modes) == 1 and isinstance(modes[0], list)
    modes.clear()
    assert _names(gate._bypass_targets(_sq(G, 2), caller)) == ["rc"]
    assert len(modes) == 2 and isinstance(modes[0], list)
    assert modes[1] is True


def test_a_fail_closed_answer_is_kept_exactly(monkeypatch, tmp_path):
    """An answer that already holds a None counts every statement: kept."""
    caller, _rc = _repos(tmp_path)

    def stand_in(command, cwd):
        mode = gate._BASH_ESCAPES.get()
        if isinstance(mode, list) and "escape" not in mode:
            mode.append("escape")
        return [None]

    monkeypatch.setattr(gate, "_bypass_targets_capped", stand_in)
    assert gate._bypass_targets(_sq(G, 2), caller) == [None]
