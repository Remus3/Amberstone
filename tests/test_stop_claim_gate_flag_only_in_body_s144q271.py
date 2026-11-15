"""S144-Q-271: a flagged statement whose flag lies only inside a body it
runs BEFORE its own git word is placed by that body alone.

S144-Q-268 walks the bounded bodies before a flagged ("hit") statement's
own git word, but the statement was still placed from its own words too:
`r=$(git -C <other> push --no-verify) git -C <rc> status` gave [<rc>,
<other>], so `_bypass_hits_rc` counted it from outside RC although the RC
command bypasses nothing. An over-count, removed under ruling B (q396):
only where the shell provably does not run a bypass at the own git word,
every fail-closed and real-bypass answer unchanged, ambiguous shapes kept.

The bash semantics (measured live below): a substitution in a prefix
assignment is the assignment's VALUE, never an argument of the command
after it (`r=$(printf %s --no-verify) printf [%s] A B` prints `[A][B]`).
PowerShell reads `r=$(...)` as the command NAME, so the words after it are
its arguments and the command is not found: no git command runs there at
all. A PowerShell condition (`if ($(...)) { git status }`) runs the braced
command with its own words only.

Kept (the own words stay placed): a flag the own words carry (`commit -n`,
`--no-verify`, `core.hooksPath=`, also a quoted `-m "--no-verify"`), any `$`
or backtick left once the bodies are blanked (a variable or a substitution
can supply a flag), a git-environment prefix assignment, an `env -S`
string, and a body the walk places nowhere (`r=$(echo --no-verify)`).
"""
from __future__ import annotations

import base64
import contextvars
import os
import shutil
import subprocess
from pathlib import Path

import pytest

from tools import stop_claim_gate as gate

# (cwd, shape, answer): run from <tmp>/<cwd>; ../rc is RC, ../other another
# repo. The flag is only in the body, so only the body's target is left.
MOVED = [
    ("caller", "r=$(git -C ../other push --no-verify) git -C ../rc status",
     ["other"]),
    ("caller", "r=$(git -C ../other push --no-verify) git -C ../rc commit",
     ["other"]),
    ("caller", "r=`git -C ../other push --no-verify` git -C ../rc status",
     ["other"]),
    ("caller",
     "r=$(git -C ../other push --no-verify) sudo git -C ../rc status",
     ["other"]),
    ("caller",
     "if ($(git -C ../other push --no-verify)) { git -C ../rc status }",
     ["other"]),
    ("caller",
     "while (git -C ../other push --no-verify) { git -C ../rc status }",
     ["other"]),
    ("caller", "r=$(git -C ../other push --no-verify) git status",
     ["other"]),
    ("rc", "r=$(git -C ../other push --no-verify) git status", ["other"]),
    ("rc", "r=$(git -C ../other push --no-verify) git commit -m x",
     ["other"]),
    # A bash `#` comment is not an argument (S144-Q-284).
    ("caller",
     "r=$(git -C ../other push --no-verify) git -C ../rc commit # -n",
     ["other"]),
]
# The body's own bypass at RC is never lost; the caller-side own target goes.
BODY_AT_RC = [
    ("caller", "r=$(git -C ../rc push --no-verify) git -C ../other status",
     ["rc"]),
    ("caller", "r=$(git -C ../rc push --no-verify) git status", ["rc"]),
    ("rc", "r=$(git -C ../rc push --no-verify) git status", ["rc"]),
    ("caller", "r=$(git -C ../rc push --no-verify) git -C ../rc status",
     ["rc"]),
    ("caller",
     "if ($(git -C ../rc push --no-verify)) { git -C ../other status }",
     ["rc"]),
]
# Unchanged answers (measured on the base): the own words carry a flag or
# can, or the body places nothing. S144-Q-279 (a multiplicity only): a
# plain glued uncut body is read split at its close, so the own words are
# no longer read a second time through it (["rc", "rc", ...] -> ["rc",
# ...]; not for `$(echo -n)`, whose second paren is not plain, nor for an
# outer `$F`, whose value is not known from the text).
KEPT = [
    ("r=$(git -C ../other push --no-verify) git -C ../rc commit -n",
     ["rc", "other"]),
    ("r=$(git -C ../other push --no-verify) git -C ../rc commit --no-verify",
     ["rc", "other"]),
    ("r=$(git -C ../other push --no-verify) git -C ../rc -c"
     " core.hooksPath=/dev/null commit", ["rc", "other"]),
    ('r=$(git -C ../other push --no-verify) git -C ../rc commit -m'
     ' "--no-verify"', ["rc", "other"]),
    ("r=$(git -C ../other push --no-verify) git -C ../rc commit $F",
     ["rc", "other"]),
    ("F=-n; r=$(git -C ../other push --no-verify) git -C ../rc commit $F",
     ["rc", "rc", "other"]),
    ("r=$(git -C ../other push --no-verify) git -C ../rc commit $(echo -n)",
     ["rc", "rc", "other"]),
    ("r=$(git -C ../other push --no-verify) git -C ../rc commit `echo -n`",
     ["rc", "other"]),
    ("GIT_CONFIG_PARAMETERS=$(git -C ../other push --no-verify) git -C"
     " ../rc commit", ["rc", "other"]),
    ('r=$(git -C ../other push --no-verify) env -S "git -C ../rc commit -n"',
     [None]),
    ("r=$(echo --no-verify) git -C ../rc commit", ["rc"]),
    ("r=$(git -C ../other status) git -C ../rc push --no-verify",
     ["rc"]),
    ("r=$(git -C ../other push --no-verify) git -C ../rc commit -n;"
     " git -C ../rc status", ["rc", "other"]),
    ("git -C ../rc push --no-verify", ["rc"]),
    # Verifier round 1: own words the gate does not read as a bypass on
    # their own, but git or the shell can (an abbreviated long flag, an
    # escaped `-n`, a config alias, a cluster, a splat, an unknown word
    # that may be an alias): ambiguous, so they stay placed.
    ("r=$(git -C ../other push --no-verify) git -C ../rc commit --no-ver",
     ["rc", "other"]),
    ("r=$(git -C ../other push --no-verify) git -C ../rc commit --no-v",
     ["rc", "other"]),
    ("if ($(git -C ../other push --no-verify)) { git -C ../rc commit"
     " --no-ver }", ["rc", "other"]),
    ("r=$(git -C ../other push --no-verify) git -C ../rc commit \\-n",
     ["rc", "other"]),
    ("r=$(git -C ../other push --no-verify) git -C ../rc -c alias.c=commit"
     " c -n", ["rc", "other"]),
    ("r=$(git -C ../other push --no-verify) git -C ../rc commit -an",
     ["rc", "other"]),
    ("r=$(git -C ../other push --no-verify) git -C ../rc commit -nm x",
     ["rc", "other"]),
    ("r=$(git -C ../other push --no-verify) git -C ../rc commit @a",
     ["rc", "other"]),
    ("r=$(git -C ../other push --no-verify) git -C ../rc ci",
     ["rc", "other"]),
]
# A real RC bypass in another statement keeps its own count (a multiset:
# only the dropped statement's occurrence leaves).
MIXED = [
    ("r=$(git -C ../other push --no-verify) git -C ../rc status;"
     " git -C ../rc commit -n", ["other", "rc"]),
    ("git -C ../rc commit -n; r=$(git -C ../other push --no-verify)"
     " git -C ../rc status", ["rc", "other"]),
]


def _repos(tmp_path):
    for name in ("rc", "other", "caller"):
        (tmp_path / name / ".git").mkdir(parents=True, exist_ok=True)
    return gate._git_common_dir((tmp_path / "rc").as_posix())


def _cwd(tmp_path, name):
    return (tmp_path / name).as_posix()


def _names(targets):
    return [None if t is None else Path(t).name for t in targets]


def _head(func, *args):
    """FUNC(*ARGS) with the S144-Q-265 hit bodies only: no "later" body is
    walked, so nothing is dropped (the answer before S144-Q-268)."""
    def run():
        gate._HIT_BODIES.set("own")
        return func(*args)
    return contextvars.copy_context().run(run)


@pytest.mark.parametrize(("where", "shape", "expected"), MOVED)
def test_a_flag_only_in_the_body_places_the_body_only(
        where, shape, expected, tmp_path):
    rc_common = _repos(tmp_path)
    cwd = _cwd(tmp_path, where)
    assert gate._has_bypass(shape) is True
    assert _names(gate._bypass_targets(shape, cwd)) == expected
    assert gate._bypass_hits_rc(shape, cwd, rc_common) is False


@pytest.mark.parametrize(("where", "shape", "expected"), MOVED)
def test_without_the_later_walk_the_own_words_stay_placed(
        where, shape, expected, tmp_path):
    """The removal rides only in the walk that places the body: with the
    "later" bodies off (S144-Q-265 only) nothing is dropped, so the own
    words are still placed there and the answer differs."""
    _repos(tmp_path)
    cwd = _cwd(tmp_path, where)
    head = _names(_head(gate._bypass_targets, shape, cwd))
    assert head and head != expected


@pytest.mark.parametrize(("where", "shape", "expected"), BODY_AT_RC)
def test_a_body_bypass_at_rc_still_counts(where, shape, expected, tmp_path):
    rc_common = _repos(tmp_path)
    cwd = _cwd(tmp_path, where)
    assert _names(gate._bypass_targets(shape, cwd)) == expected
    assert gate._bypass_hits_rc(shape, cwd, rc_common) is True


@pytest.mark.parametrize(("shape", "expected"), KEPT + MIXED)
def test_own_words_that_can_bypass_stay_placed(shape, expected, tmp_path):
    rc_common = _repos(tmp_path)
    cwd = _cwd(tmp_path, "caller")
    assert _names(gate._bypass_targets(shape, cwd)) == expected
    assert gate._bypass_hits_rc(shape, cwd, rc_common) is True


@pytest.mark.parametrize(
    ("statement", "bodies", "expected"),
    [
        ("r=$(git -C ../o push --no-verify) git -C ../r status",
         ["git -C ../o push --no-verify"], True),
        ("if ($(git -C ../o push --no-verify)) { git status }",
         ["git -C ../o push --no-verify"], True),
        ("r=$(git -C ../o push --no-verify) git commit -n",
         ["git -C ../o push --no-verify"], False),
        ("r=$(git -C ../o push --no-verify) git commit $F",
         ["git -C ../o push --no-verify"], False),
        ("r=$(git -C ../o push --no-verify) git commit -m '--no-verify'",
         ["git -C ../o push --no-verify"], False),
        ("GIT_DIR=$(git -C ../o push --no-verify) git status",
         ["git -C ../o push --no-verify"], False),
        # A body not found as written is doubt.
        ("r=$(git -C ../o push --no-verify) git status", ["nowhere"], False),
        ("r=$(git -C ../o push --no-verify) git commit --no-ver",
         ["git -C ../o push --no-verify"], False),
        ("r=$(git -C ../o push --no-verify) git commit \\-n",
         ["git -C ../o push --no-verify"], False),
    ],
)
def test_flag_only_in_bodies(statement, bodies, expected):
    assert gate._flag_only_in_bodies(statement, bodies) is expected


@pytest.mark.parametrize(
    ("words", "expected"),
    [
        (["git", "-C", "../r", "status"], True),
        (["sudo", "git", "-C", "../r", "commit", "-m", "x"], True),
        (["local", "r=", "git"], True),
        (["git", "-C", "../r", "commit", "--no-ver"], False),
        (["git", "-C", "../r", "commit", "--no-edit"], False),
        (["git", "-C", "../r", "commit", "-an"], False),
        (["git", "-C", "../r", "-c", "alias.c=commit", "c"], False),
        (["git", "--git-dir", "x", "status"], False),
        (["git", "-C", "../r", "ci"], False),
        (["echo", "x"], False),
    ],
)
def test_plain_git_words(words, expected):
    assert gate._plain_git_words(words) is expected


def test_without_is_a_multiset_difference():
    assert gate._without(["a", "b", "a"], ["a", "c"]) == ["b", "a"]
    assert gate._without([None, "a"], ["a"]) == [None]


def _git_bash():
    for name in ("bash",):
        path = shutil.which(name)
        if path and "system32" not in path.lower():
            return path
    return None


def _no_window():
    return {"creationflags": 0x08000000} if os.name == "nt" else {}


def test_bash_does_not_hand_the_substitution_to_the_command():
    """The bash semantics the removal rests on, measured live: the
    substitution's words are the assignment's value, not the next
    command's arguments."""
    exe = _git_bash()
    if exe is None:
        pytest.skip("no bash on this box (the WSL launcher is not used)")
    done = subprocess.run(
        [exe, "-c", 'r=$(printf "%s" --no-verify) printf "[%s]" A B; echo;'
         ' r=`printf "%s" --no-verify` printf "[%s]" C'],
        capture_output=True, text=True, timeout=120, check=False,
        **_no_window())
    assert done.stdout.split() == ["[A][B]", "[C]"], (done.stdout,
                                                     done.stderr)


def _powershells():
    found = []
    for name in ("powershell", "pwsh"):
        path = shutil.which(name)
        if path:
            found.append(pytest.param(path, id=name))
    return found or [pytest.param(None, id="none")]


@pytest.mark.parametrize("exe", _powershells())
def test_powershell_runs_no_command_after_the_assignment_word(exe):
    """PowerShell reads `r=$(...)` as a command name: the command after it
    never runs. A condition runs its braced command with its own words."""
    if exe is None:
        pytest.skip("no PowerShell on this box")
    script = "\n".join([
        "try { r=$(Write-Output Q271BODY) Write-Output Q271OUTER }"
        " catch { 'Q271NOTFOUND' }",
        "if ($(Write-Output --no-verify)) { Write-Output Q271COND }",
    ])
    encoded = base64.b64encode(script.encode("utf-16-le")).decode("ascii")
    done = subprocess.run(
        [exe, "-NoProfile", "-NonInteractive", "-EncodedCommand", encoded],
        capture_output=True, text=True, timeout=120, check=False,
        **_no_window())
    lines = done.stdout.split()
    assert "Q271NOTFOUND" in lines, (done.stdout, done.stderr)
    assert "Q271OUTER" not in lines
    assert "Q271COND" in lines
