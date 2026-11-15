"""S144-Q-284: a git word inside a `#` comment is not counted as a bypass.

The walk read a `#` comment as words, so `echo a # git -C <rc> commit -n`
was counted as a hook bypass at RC, though bash and PowerShell run no
commit there. The fix (_comment_free) drops each comment it can read the
way both shells read it, at the outermost _has_bypass / _bypass_targets
call only. Any text it cannot read that way is walked as before.

Direction ruling (s144 queue cycle 396, a separate adjudicator, decision
B): an over-count fix may remove a count only for a shape where the shell
provably does not run the git word, and every other answer must stay as
it was. An ambiguous shape stays counted (fail closed).

Each RUNS shape below was measured in Git Bash with the git word replaced
by `echo RAN`. The commit runs there, so it must keep its count. Each
REFUSED shape holds text where a word-start `#` is not a comment (bash
arithmetic, `${ }`, a subscript, an escaped blank, `$'..'`, a carriage
return, a heredoc), or text this reader does not model (a backtick, a
PowerShell block comment, here-string or `--%`, a substitution inside
double quotes). It is read exactly as before.

Reverses if: a transcript shows a command whose git word bash or
PowerShell runs, but _comment_free drops it (then refuse that shape too).
"""
from __future__ import annotations

from pathlib import Path

import pytest

from tools import stop_claim_gate as gate

# Run from <tmp>/caller; ../rc is RC, ../other another repo.
# bash and PowerShell run no commit in any of these: the git word is
# commented out.
COMMENTED = [
    "echo a # git -C ../rc commit -n",
    "echo $(echo a # git -C ../rc commit -n)",
    "r=$(echo a # git -C ../rc commit -n\n)",
    "echo a #x; git -C ../rc commit -n",
    "echo a; # git -C ../rc commit -n",
    "echo a|# git -C ../rc commit -n",
    "echo a\t# git -C ../rc commit -n",
    "(# git -C ../rc commit -n\n)",
    "x=(a # git -C ../rc commit -n\n)",
    "# git -C ../rc commit -n",
]
# The commit is outside the comment and bash runs it (measured).
RUNS = [
    "git -C ../rc commit -n # x",
    "echo a # x\ngit -C ../rc commit -n",
    "echo 'a # b'; git -C ../rc commit -n",
    'echo "a # b"; git -C ../rc commit -n',
    "echo a#b; git -C ../rc commit -n",
    "echo $(echo a # )\ngit -C ../rc commit -n)",
    "x=(a #b\n); git -C ../rc commit -n",
    "echo a # x\n# y\ngit -C ../rc commit -n",
    # After a substitution's close a `#` is inside the word.
    "echo $(echo a)#$(git -C ../rc commit -n)",
]
# Text this reader refuses: walked exactly as before (all count at RC at
# the base, most because the shell runs the commit).
REFUSED = [
    "(( 1 # 2 )); git -C ../rc commit -n",
    "x=${y:- #a}; git -C ../rc commit -n",
    "a[ #0]=1; git -C ../rc commit -n",
    "for (( i=0; i<1; i++ #\n)); do git -C ../rc commit -n; done",
    "echo a\r# x\r; git -C ../rc commit -n",
    "echo \\ #x; git -C ../rc commit -n",
    "echo $'a\\' # x'; git -C ../rc commit -n",
    "cat <<EOF\n'\nEOF\necho ' # x'; git -C ../rc commit -n",
    "echo $[ 1 #2 ]; git -C ../rc commit -n",
    "echo `echo # x`; git -C ../rc commit -n",
    "<# a #> git -C ../rc commit -n",
    '@" # x"@; git -C ../rc commit -n',
    "cmd --% a # b; git -C ../rc commit -n",
    "echo \"$(echo ')' # x)\"; git -C ../rc commit -n",
    'echo "$(echo "a # b")"; git -C ../rc commit -n',
    "echo 'a # git -C ../rc commit -n",
]


def _repos(tmp_path):
    for name in ("rc", "other", "caller"):
        (tmp_path / name / ".git").mkdir(parents=True, exist_ok=True)
    caller = (tmp_path / "caller").as_posix()
    return caller, gate._git_common_dir((tmp_path / "rc").as_posix())


def _names(targets):
    return [None if t is None else Path(t).name for t in targets]


@pytest.mark.parametrize("command", COMMENTED)
def test_a_commented_git_word_is_not_counted(tmp_path, command):
    caller, rc = _repos(tmp_path)
    assert gate._has_bypass(command) is False
    assert gate._bypass_targets(command, caller) == []
    assert gate._bypass_hits_rc(command, caller, rc) is False


@pytest.mark.parametrize("command", RUNS + REFUSED)
def test_a_commit_outside_the_comment_keeps_its_count(tmp_path, command):
    caller, rc = _repos(tmp_path)
    assert gate._has_bypass(command) is True
    assert _names(gate._bypass_targets(command, caller)) == ["rc"]
    assert gate._bypass_hits_rc(command, caller, rc) is True


@pytest.mark.parametrize("command", REFUSED)
def test_refused_text_is_read_unchanged(command):
    assert gate._comment_free(command) is command


@pytest.mark.parametrize(("command", "expected"), [
    ("echo a # git -C ../rc commit -n", "echo a "),
    ("echo a # x\ngit -C ../rc commit -n", "echo a \ngit -C ../rc commit -n"),
    ("echo a # x\n# y\nb", "echo a \n\nb"),
    ("echo 'a # b' # c", "echo 'a # b' "),
    ("git commit -m a#b", "git commit -m a#b"),
    ("echo $# ${#x}", "echo $# ${#x}"),
    ("echo $(a)#b # c", "echo $(a)#b "),
    ("echo a;#b\nc&#d\ne|#f", "echo a;\nc&\ne|"),
])
def test_comment_free_drops_only_the_comment(command, expected):
    assert gate._comment_free(command) == expected


def test_comment_free_is_idempotent():
    for command in COMMENTED + RUNS:
        once = gate._comment_free(command)
        assert gate._comment_free(once) == once


def test_a_commented_other_repo_bypass_still_places_the_live_one(tmp_path):
    caller, rc = _repos(tmp_path)
    command = "git -C ../other commit -n # git -C ../rc commit -n"
    assert _names(gate._bypass_targets(command, caller)) == ["other"]
    assert gate._bypass_hits_rc(command, caller, rc) is False
    live = "git -C ../rc commit -n # git -C ../other commit -n"
    assert _names(gate._bypass_targets(live, caller)) == ["rc"]
    assert gate._bypass_hits_rc(live, caller, rc) is True


def test_the_hook_finding_skips_a_commented_bypass(tmp_path):
    caller, rc = _repos(tmp_path)
    sub = {"bypass": [
        ("a1", "echo a # git -C ../rc commit -n", caller, "t1"),
        ("a2", "git -C ../rc commit -n # x", caller, "t2"),
    ]}
    findings = gate._bypass_findings(sub, rc_common=rc)
    assert [f["turn"] for f in findings] == ["t2"]
