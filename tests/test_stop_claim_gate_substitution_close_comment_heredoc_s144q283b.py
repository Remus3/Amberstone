"""S144-Q-283 (b): a substitution is also read to the close that skips a
`#` comment and a heredoc body inside it (_substitution_close_aware).

Bash parses a `$( ... )` body as a whole command (measured with GNU bash
5.2): a `#` that starts a word (after whitespace, `;`, `&`, `|`, `(` or
`)`) comments out the rest of its line, `)` and `(` included, and a
heredoc body (`<<WORD`, `<<-WORD`, `<<'WORD'`, `<<"WORD"`) is data up to
its terminator line, whose own `)` may close the substitution (`EOF)`).
_substitution_close counts every unquoted `(` / `)`, so a commented `)`
closed the body early and a commented `(` left it unclosed. Inside a
double-quoted value (where _statements does not split at the newline)
`echo "$(echo a # )<NL>git -C <rc> commit -n)" x` read the body `echo a # `
and missed the commit (_has_bypass False, _bypass_targets []).

The aware close is an ADDED reading only: _substitution_close is
unchanged, _argument_bodies adds the body the aware close cuts when it
differs (_SUB_AWARE), and _bypass_targets keeps the answer without them
whole as its prefix (_bypass_targets_aware). Verifier rounds 1 and 2
refuted drafts that REPLACED the close: an unended comment, a `<<<`, an
arithmetic `<<` and a glued `EOF)` each turned a count into a miss.

PowerShell comments a `#` that starts a word the same way, so a comment
is skipped in both modes; PowerShell has no heredoc, so `<<` stays text
there. A `#` inside a word (`a#b`, `$#`, `${#x}`), a here-string (`<<<`)
and an arithmetic shift are not comments or heredocs.
"""
from __future__ import annotations

import contextvars
from pathlib import Path

import pytest

from tools import stop_claim_gate as gate

NL = "\n"

# (body text, the prefix of it that _substitution_close_aware reads up to the
# closing `)`), bash mode, body starting at index 0.
BASH_CLOSES = [
    ("cat <<EOF" + NL + "(" + NL + "EOF" + NL + ") x",
     "cat <<EOF" + NL + "(" + NL + "EOF" + NL + ")"),
    ("cat <<EOF" + NL + ")" + NL + "EOF" + NL + "b) x",
     "cat <<EOF" + NL + ")" + NL + "EOF" + NL + "b)"),
    ("cat <<-'EOF'" + NL + "\t)" + NL + "\tEOF" + NL + "b) x",
     "cat <<-'EOF'" + NL + "\t)" + NL + "\tEOF" + NL + "b)"),
    ('cat << "EOF"' + NL + ")" + NL + "EOF" + NL + "b) x",
     'cat << "EOF"' + NL + ")" + NL + "EOF" + NL + "b)"),
    # The rest of the heredoc's own line is still command text.
    ("cat <<EOF; echo c" + NL + ")" + NL + "EOF" + NL + ") x",
     "cat <<EOF; echo c" + NL + ")" + NL + "EOF" + NL + ")"),
    # Two heredocs on one line: both bodies are data, in order.
    ("cat <<A <<B" + NL + ")" + NL + "A" + NL + "(" + NL + "B" + NL
     + ") x",
     "cat <<A <<B" + NL + ")" + NL + "A" + NL + "(" + NL + "B" + NL + ")"),
    # A newline after the heredoc ended is a plain newline again.
    ("cat <<EOF" + NL + "x" + NL + "EOF" + NL + "echo a" + NL + "b) x",
     "cat <<EOF" + NL + "x" + NL + "EOF" + NL + "echo a" + NL + "b)"),
    # Bash closes the substitution at a terminator glued to its `)`.
    ("cat <<EOF" + NL + "(" + NL + "EOF) x",
     "cat <<EOF" + NL + "(" + NL + "EOF)"),
    ("a # (" + NL + " b) x", "a # (" + NL + " b)"),
    ("echo a # )" + NL + " b) x", "echo a # )" + NL + " b)"),
    ("echo a;# )" + NL + "b) x", "echo a;# )" + NL + "b)"),
    ("# )" + NL + "b) x", "# )" + NL + "b)"),
    ("echo a|# )" + NL + "b) x", "echo a|# )" + NL + "b)"),
    ("echo a&# )" + NL + "b) x", "echo a&# )" + NL + "b)"),
    ("(a)# )" + NL + "b) x", "(a)# )" + NL + "b)"),
    ("echo a #" + NL + "b) x", "echo a #" + NL + "b)"),
    # A comment after a heredoc's line ends that line, then the body.
    ("cat <<EOF # )" + NL + ")" + NL + "EOF" + NL + "b) x",
     "cat <<EOF # )" + NL + ")" + NL + "EOF" + NL + "b)"),
    # Not a comment, not a heredoc: read as before.
    ("echo a#b) x", "echo a#b)"),
    ("echo $#) x", "echo $#)"),
    ("echo ${#x}) x", "echo ${#x})"),
    ("echo '#' ) x", "echo '#' )"),
    ('echo "# )" ) x', 'echo "# )" )'),
    ("echo \\# ) x", "echo \\# )"),
    ("cat <<< x) y", "cat <<< x)"),
    ("echo $(( 2#101 ))) x", "echo $(( 2#101 )))"),
    ("a) # (", "a)"),
]

# The aware reading does not close (an unended comment or heredoc); the
# old close still answers for _substitution_close (verifier round 1:
# returning None there lost a count the old close made).
BASH_UNCLOSED = [
    "a # )",
    "a # ) b",
    "a # ))",
    "cat <<EOF" + NL + ") x",
    "cat <<EOF" + NL + ")" + NL + "EOFX" + NL + ") x",
    "cat <<A <<B" + NL + "A" + NL + ") x",
]

# Verifier round 1: a `<<<` here-string and an arithmetic shift are not
# heredocs, even with a newline after them.
NOT_HEREDOC = [
    ("cat <<< x" + NL + "b) y", "cat <<< x" + NL + "b)"),
    ("cat <<<x" + NL + "b) y", "cat <<<x" + NL + "b)"),
    ("echo $((1<<2))" + NL + "b) y", "echo $((1<<2))" + NL + "b)"),
    ("echo $(( x << y ))" + NL + "b # )" + NL + "c) y",
     "echo $(( x << y ))" + NL + "b # )" + NL + "c)"),
    ("(( x <<= 1 ))" + NL + "b # )" + NL + "c) y",
     "(( x <<= 1 ))" + NL + "b # )" + NL + "c)"),
    ("( (a) ) <<EOF" + NL + ")" + NL + "EOF" + NL + "b) y",
     "( (a) ) <<EOF" + NL + ")" + NL + "EOF" + NL + "b)"),
    ("cat <<<x <<EOF" + NL + ")" + NL + "EOF" + NL + "b) y",
     "cat <<<x <<EOF" + NL + ")" + NL + "EOF" + NL + "b)"),
    # A heredoc after the arithmetic closed is a heredoc again.
    ("echo $((1<<2)); cat <<EOF" + NL + ")" + NL + "EOF" + NL + "b) y",
     "echo $((1<<2)); cat <<EOF" + NL + ")" + NL + "EOF" + NL + "b)"),
    # A newline after the heredoc ended starts no body again, so a later
    # comment still reads (the old close would stop at its `)`).
    ("cat <<EOF" + NL + "x" + NL + "EOF" + NL + "echo a # )" + NL + "b) y",
     "cat <<EOF" + NL + "x" + NL + "EOF" + NL + "echo a # )" + NL + "b)"),
    # A substitution nested in double quotes reads its own comment (here
    # the commented `"` would otherwise open a quote).
    ('"$(a # ")' + NL + 'b)" ) x', '"$(a # ")' + NL + 'b)" )'),
]

# PowerShell: a `#` that starts a word is a comment; `<<` is text.
PS_CLOSES = [
    ("a # )" + NL + " b) x", "a # )" + NL + " b)"),
    ("a;# (" + NL + "b) x", "a;# (" + NL + "b)"),
    ("cat <<EOF" + NL + ")" + NL + "EOF" + NL + ") x",
     "cat <<EOF" + NL + ")"),
    ("a#b) x", "a#b)"),
    ("a `# ) x", "a `# )"),
]


@pytest.mark.parametrize(("text", "read"), BASH_CLOSES)
def test_bash_closes_at_the_real_paren(text, read):
    assert gate._substitution_close_aware(text, 0, False) == len(read)


@pytest.mark.parametrize("text", BASH_UNCLOSED)
def test_an_unended_comment_or_heredoc_is_unclosed(text):
    assert gate._substitution_close_aware(text, 0, False) is None


@pytest.mark.parametrize(("text", "read"), NOT_HEREDOC)
def test_a_here_string_or_a_shift_is_not_a_heredoc(text, read):
    assert gate._substitution_close_aware(text, 0, False) == len(read)


@pytest.mark.parametrize(("text", "read"), PS_CLOSES)
def test_powershell_closes_at_the_real_paren(text, read):
    assert gate._substitution_close_aware(text, 0, True) == len(read)


def test_a_comment_starting_at_the_body_is_read_from_its_opener():
    """The body starts right after `$(`, so a `#` there starts a word."""
    text = "x=$(# )" + NL + "b) y"
    assert gate._substitution_close_aware(text, 4, False) == len(
        "x=$(# )" + NL + "b)")


def test_a_double_quoted_nest_reads_its_own_comment():
    text = '"$(a # ")' + NL + 'b)" ) x'
    assert gate._substitution_close_aware(text, 0, False) == len(text) - 2


# _substitution_close itself is unchanged: it still counts every `(` and
# `)` (the values HEAD returned, measured before this row).
OLD_CLOSE = [
    ("echo a # )" + NL + " b) x", 10),
    ("a # (" + NL + " b) x", None),
    ("cat <<EOF" + NL + "(" + NL + "EOF" + NL + ") x", None),
    ("cat <<< x" + NL + "b) y", 12),
    ("echo $((1<<2))" + NL + "b) y", 17),
    ("a # ))", 5),
]


@pytest.mark.parametrize(("text", "end"), OLD_CLOSE)
def test_the_old_close_is_unchanged(text, end):
    assert gate._substitution_close(text, 0, False) == end
    assert gate._substitution_scan(text, 0, False, 0, False) == end


def _repos(tmp_path):
    for name in ("rc", "other", "caller"):
        (tmp_path / name / ".git").mkdir(parents=True, exist_ok=True)
    caller = (tmp_path / "caller").as_posix()
    return caller, gate._git_common_dir((tmp_path / "rc").as_posix())


def _names(targets):
    return [None if t is None else Path(t).name for t in targets]


# Run from <tmp>/caller; ../rc is RC. Missed before: the commented `)`
# closed the argument body early, or the commented `(` left it unclosed.
NOW_AT_RC = [
    'echo "$(echo a # )' + NL + 'git -C ../rc commit -n)" x',
    'echo "$(a # (' + NL + 'git -C ../rc commit -n)" x',
    'echo "$(echo a;# )' + NL + 'git -C ../rc commit -n)" x',
    'printf %s "$(# )' + NL + 'git -C ../rc commit -n)"',
]
# Counted before and still counted at RC.
STILL_AT_RC = [
    'r="$(echo a # )' + NL + 'git -C ../rc commit -n)"',
    'r="$(a # (' + NL + 'git -C ../rc commit -n)"',
    "echo $(echo a # )" + NL + "git -C ../rc commit -n)",
    'echo "$(cat <<EOF' + NL + ")" + NL + "EOF" + NL
    + 'git -C ../rc commit -n)" x',
    "echo $(echo a#) $(git -C ../rc commit -n)",
    "echo $(git -C ../rc commit -n)",
    # Verifier round 1 (each went True -> False on the first draft).
    'echo "$(cat <<< x' + NL + 'git -C ../rc commit -n)" x',
    'echo "$(echo $((1<<2))' + NL + 'git -C ../rc commit -n)" x',
    'echo "$(cat <<EOF' + NL + 'git -C ../rc commit -n)" x',
    "r=$(git -C ../rc commit -n # ))",
    'r="$(git -C ../rc commit -n # ))"',
    # Verifier round 2 (each went True -> False on the second draft).
    'r="$(echo <<EOF' + NL + '(' + NL + 'EOF)' + NL
    + 'git -C ../rc commit -n)")',
    'echo "$(echo a <<EOF' + NL + '(' + NL + 'EOF)' + NL
    + 'git -C ../rc commit -n)"',
    'echo "$(echo a; <<EOF' + NL + '(' + NL
    + 'EOF) git -C ../rc commit -n ))"',
    'echo "$(echo a <<EOF' + NL + '(' + NL + 'EOF)' + NL
    + 'git -C ../rc commit -n # )))"',
]
# The old answer stays the new answer's prefix (verifier round 1: an
# unended comment dropped a repeated target).
PREFIX = [
    *NOW_AT_RC,
    *STILL_AT_RC,
    "r=$(git -C ../rc commit -n # ))",
    '$r = "$(git -C ../rc commit -n # ))"',
    "echo $(echo $(echo x # )" + NL + " git -C ../rc commit -n))",
    'echo "$(echo a # )' + NL + 'git -C ../other commit -n)" x',
    "diff <(echo a # )" + NL + "git -C ../rc commit -n) x",
    # Verifier round 2 (prefix losses on the second draft).
    'r="$(echo <<EOF' + NL + '(' + NL + 'EOF)' + NL
    + 'git -C ../rc commit -n' + NL + '))")',
    'r="$(echo <(' + NL + 'git -C ../other commit -n # )' + NL
    + 'git -C ../rc commit -n))"',
    '$r = "$(echo x#( git -C ../other commit -n # )' + NL
    + 'git -C ../rc commit -n))"',
]
# A commit inside the comment itself is still counted (the walk does not
# read `#` comments in a statement: `echo a # git -C <rc> commit -n` counts
# at the top level too, an over-count filed apart), so only a non-bypass
# after the comment is pinned here.
NO_BYPASS = [
    'echo "$(echo a # )' + NL + 'git -C ../rc status)" x',
    'echo "$(a # (' + NL + 'git -C ../rc log -n 3)" x',
]


@pytest.mark.parametrize("shape", NOW_AT_RC + STILL_AT_RC)
def test_a_commented_paren_no_longer_hides_the_commit(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is True
    assert "rc" in _names(gate._bypass_targets(shape, caller))
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize("shape", NOW_AT_RC)
def test_the_argument_body_reads_past_the_comment(shape):
    old = gate._argument_substitution_commands(shape)
    assert not any(body.endswith("git -C ../rc commit -n") for body in old)
    added = gate._argument_substitution_commands(shape, aware=True)
    assert any(body.endswith("git -C ../rc commit -n") for body in added)
    assert added[-1] in gate._argument_bodies(shape)


@pytest.mark.parametrize("shape", NO_BYPASS)
def test_a_commented_commit_stays_uncounted(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is False
    assert gate._bypass_targets(shape, caller) == []
    assert gate._bypass_hits_rc(shape, caller, rc_common) is False


def _old(func, *args, **kwargs):
    """FUNC(*ARGS) with the aware bodies off: the walk before this row."""
    def run():
        gate._SUB_AWARE.set(False)
        return func(*args, **kwargs)
    return contextvars.copy_context().run(run)


@pytest.mark.parametrize("shape", NOW_AT_RC)
def test_the_old_answer_missed_it(shape, tmp_path):
    """The red half: the walk before this row counted none of them."""
    caller, rc_common = _repos(tmp_path)
    assert _old(gate._has_bypass, shape) is False
    assert _old(gate._bypass_targets, shape, caller) == []
    assert _old(gate._bypass_hits_rc, shape, caller, rc_common) is False


@pytest.mark.parametrize("shape", PREFIX)
def test_the_old_answer_is_a_prefix(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    new = _names(gate._bypass_targets(shape, caller))
    old = _names(_old(gate._bypass_targets, shape, caller))
    assert new[:len(old)] == old
    assert (gate._bypass_hits_rc(shape, caller, rc_common)
            or not _old(gate._bypass_hits_rc, shape, caller, rc_common))
    assert gate._has_bypass(shape) or not _old(gate._has_bypass, shape)


def test_the_recording_mode_adds_none_and_records():
    shape = NOW_AT_RC[0]

    def run(mode):
        gate._SUB_AWARE.set(mode)
        return gate._argument_bodies(shape)

    seen = []
    recorded = contextvars.copy_context().run(run, seen)
    assert seen == ["aware"]
    assert recorded == contextvars.copy_context().run(run, False)
    assert len(contextvars.copy_context().run(run, True)) == len(recorded) + 1
    quiet = []
    contextvars.copy_context().run(
        lambda: (gate._SUB_AWARE.set(quiet),
                 gate._argument_bodies("echo $(git -C ../rc commit -n)")))
    assert quiet == []
