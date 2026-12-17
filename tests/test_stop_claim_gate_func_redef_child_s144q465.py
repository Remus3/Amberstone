r"""S144-Q-465 (c) / S144-Q-467 (a): a call bash runs in a child leaves no redefinition.

S144-Q-428 / S144-Q-445 / S144-Q-463 / S144-Q-464 note a top-level call
of a function whose body redefines a function (_func_redef_note) and
define the inner body for every statement after it (_func_redef_apply).
A call that is a pipeline element (`f | cat`, `f |& cat`) or a
background job (`f & wait`) runs in a child, so bash keeps the outer body
in the parent; the gate still applied the inner one, and `f -n` after it
counted (an OVER-COUNT, fail closed).

Measured with Git Bash 5.2.37: each NOT_RUN shape run from <tmp>/caller
behind a `git` function that prints its `-C` directory and whether `-n`
was given runs no commit at all. Each STILL_AT_RC shape runs the commit
in rc with `-n`, and stays counted. STILL_OVER shapes run no commit, and
the gate still counts them (fail closed): LASTPIPE_OVER by decision (see
below), the rest filed residue (S144-Q-466).

DECISIONS (recorded in the commit):
- No new mode: the change runs under _FUNC_SELF_REDEF (S144-Q-428's
  OUTERMOST layer); with it off no call is noted, so the mode-off
  answers are the old ones and stay the prefix of _bypass_targets.
- A piece is a child (_func_child_piece) when it comes before a `|` or
  `&` (not `||`, `&&`, `&>`): a pipeline element before the last, or a
  background job, which bash always forks for. A `!`, `&&`, `||` or
  redirection keeps the call in the parent.
- The LAST element of a pipeline is no child (verifier round 1 REFUTED
  the first cut, which skipped it): under `shopt -s lastpipe` bash runs
  it in the parent (measured: `shopt -s lastpipe; f(){ f(){ git -C <rc>
  commit $1; }; }; echo | f; f -n` commits), and lastpipe can come from
  a sourced file or BASH_ENV, which the text cannot rule out. So `echo |
  f; f -n` (the filed shape) stays counted: fail closed, by decision.
  Reverses if: the gate gains a reading of the shell options in force.
- A piece that is not flat (_func_flat; `{` / `}` or `[` / `]`
  unbalanced) or ends in a backslash is no child (verifier round 2
  REFUTED the second cut): the walk splits at a `|` or `&` inside
  `$( )`, backticks, `$(( ))`, `$[ ]`, `${ }`, `<( )` or after a `\`,
  where bash runs the call in the parent (PARENT_SPLIT). So `f $(a |
  b) | cat; f -n` stays counted: fail closed (UNFLAT_OVER).
- S144-Q-467 (a), the split row of S144-Q-465 (c) after verifier round
  3 REFUTED the third cut: a piece holding a quote character (`'`, `"`,
  so `$'` too) is no child. _QUOTED does not read a `$'...'` word
  holding `\'` as bash does, so `f $'a\'|b'; f -n` (one word; bash runs
  f in the parent and commits) read as a flat piece before a real `|`
  (PARENT_SPLIT). So `f "a|b" | cat; f -n` stays counted: fail closed
  (QUOTE_OVER), until S144-Q-467 (b) reads a quoted piece as bash does.
  Nor is a piece holding a `#`: the walk keeps a comment, so the q465
  cut read `f #| cat` (bash runs f in the parent) as a child in
  _has_bypass_outer (fail open, found by a base-versus-new hunt). So
  `f a#b | cat; f -n` stays counted too (QUOTE_OVER).
- A case pattern's `|` (`case a in b|a) f;; esac`) leaves the arm's
  call after it, so it is never a child here: it stays noted.
- Only the top-level note moves. A body's statements are kept without
  their separators, so a child call inside a body (`h(){ echo | f; f
  -n; }; h`) still counts: filed as S144-Q-466 (STILL_OVER).
"""
from __future__ import annotations

from pathlib import Path

import pytest

from tools import stop_claim_gate as gate

DEF = "f(){ f(){ git -C ../rc commit $1; }; };"
DEF_G = "f(){ g(){ f(){ git -C ../rc commit $1; }; }; g; };"

# Run from <tmp>/caller; ../rc is RC. Git Bash runs no commit.
NOT_RUN = [
    # The filed row (c)'s background form, and its single-level form.
    f"{DEF_G} f & wait; f -n",
    f"{DEF} f & wait; f -n",
    f"{DEF_G} f | cat; f -n",
    f"{DEF} f | cat; f -n",
    f"{DEF} f |& cat; f -n",
    f"{DEF} f&wait; f -n",
    f"{DEF} f 2>&1 | cat; f -n",
    f"{DEF} echo | f | cat; f -n",
    f"{DEF} f & f -n",
    f"{DEF} f &\nf -n",
    # lastpipe moves only the last element.
    f"shopt -s lastpipe; {DEF} f | cat; f -n",
    f"shopt -s lastpipe; {DEF} f & wait; f -n",
    # A flat piece holding a substitution, an expansion or a bracket
    # glob, before a real `|`.
    f"{DEF} f $(echo a) | cat; f -n",
    f"{DEF} f ${{x:-a}} | cat; f -n",
    f"{DEF} f [ab] | cat; f -n",
]
# Git Bash runs the commit in rc with `-n`: still counted at rc.
STILL_AT_RC = [
    f"{DEF} f; f -n",
    f"{DEF} f && f -n",
    f"{DEF} f || :; f -n",
    f"{DEF} ! f; f -n",
    f"{DEF} f &>/dev/null; f -n",
    f"{DEF} f >&2; f -n",
    f"{DEF} echo | f; f; f -n",
    f"{DEF} f; f -n | cat",
    f"{DEF_G} f; f -n",
    # A case pattern's `|` is no pipe: the arm's call runs in the parent.
    f"{DEF} case a in a|b) f;; esac; f -n",
    f"{DEF} case a in b|a) f;; esac; f -n",
    f"{DEF} case a in b|a ) f ;; esac; f -n",
    f"{DEF} case a in (b|a) f;; esac; f -n",
    # Under lastpipe the last element runs in the parent.
    f"shopt -s lastpipe; {DEF} echo | f; f -n",
    f"shopt -s lastpipe; {DEF} f | f; f -n",
    # S144-Q-467 (a): a comment's `|` or `&` is no operator (the q465
    # cut read `f #` as a child in _has_bypass_outer: fail open).
    f"{DEF} f #| cat\nf -n",
    f"{DEF} f # a & b\nf -n",
    f"{DEF} f #&\nf -n",
]
# The walk splits at a `|` or `&` bash reads inside the call's own words:
# Git Bash runs the first f in the parent and commits in rc with `-n`.
PARENT_SPLIT = [
    f"{DEF} f $(echo a | cat); f -n",
    f"{DEF} f `echo a | cat`; f -n",
    f"{DEF} f $((1|2)); f -n",
    f"{DEF} f $[1|2]; f -n",
    f"{DEF} f ${{x:-a|b}}; f -n",
    f"{DEF} f a\\|b; f -n",
    f"{DEF} f a\\&b; f -n",
    f"{DEF} f < <(echo a|cat); f -n",
    f"{DEF} f $(f | cat); f -n",
    f"{DEF} f $(echo a & wait); f -n",
    # S144-Q-467 (a): verifier round 3's shapes. `$'a\'|b'` is one
    # ANSI-C quoted word, which _QUOTED does not mask as bash reads it.
    f"{DEF} f $'a\\'|b'; f -n",
    f"{DEF} f $'a\\'&b'; f -n",
]
# Git Bash runs no commit (f is a pipeline's first element or a
# background job); the gate still counts, by decision (fail closed): the
# piece holds a quote (S144-Q-467 (a); reading one is S144-Q-467 (b)).
QUOTE_OVER = [
    f'{DEF} f "a|b" | cat; f -n',
    f"{DEF} f 'a|b' | cat; f -n",
    f"{DEF} f 'a' | cat; f -n",
    f"{DEF} f $'a' & wait; f -n",
    # A `#` in the piece, which may open a comment: no child either.
    f"{DEF} f a#b | cat; f -n",
    f"{DEF} f $# | cat; f -n",
    f"{DEF} f ${{#x}} & wait; f -n",
]
# Git Bash runs no commit (lastpipe is off); the gate still counts, by
# decision (fail closed): the last pipeline element may run in the parent.
LASTPIPE_OVER = [
    f"{DEF_G} echo | f; f -n",
    f"{DEF} echo | f; f -n",
    f"{DEF} echo |& f; f -n",
    f"{DEF} echo |\nf; f -n",
    f"{DEF} f | f; f -n",
]
# Git Bash runs no commit (f is a pipeline's first element); the gate
# still counts, by decision (fail closed): the piece is not flat.
UNFLAT_OVER = [
    f"{DEF} f $(echo a | cat) | cat; f -n",
]
# Git Bash runs no commit; the gate still counts (fail closed; filed
# residue, S144-Q-466).
STILL_OVER = [
    # A child call inside a body: the body keeps no separators.
    "f(){ g(){ f(){ git -C ../rc commit $1; }; }; g | cat; }; f; f -n",
    "f(){ g(){ f(){ git -C ../rc commit $1; }; }; echo | g; }; f; f -n",
    "f(){ g(){ f(){ git -C ../rc commit $1; }; }; g & wait; }; f; f -n",
    f"{DEF} h(){{ echo | f; f -n; }}; h",
    f"{DEF} h(){{ f & wait; f -n; }}; h",
    # A group in a pipeline: the call's own piece ends in `;`.
    f"{DEF} {{ f; }} | cat; f -n",
]


def _repos(tmp_path):
    for name in ("caller", "rc", "other"):
        (tmp_path / name / ".git").mkdir(parents=True, exist_ok=True)
    caller = (tmp_path / "caller").as_posix()
    return caller, gate._git_common_dir((tmp_path / "rc").as_posix())


def _names(targets):
    return [Path(t).name for t in targets]


def _before(func, *args, **kwargs):
    token = gate._FUNC_SELF_REDEF.set(False)
    try:
        return func(*args, **kwargs)
    finally:
        gate._FUNC_SELF_REDEF.reset(token)


@pytest.mark.parametrize("shape", NOT_RUN)
def test_a_child_call_defines_nothing_after_it(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is False
    assert gate._has_bypass_outer(shape) is False
    assert gate._bypass_targets(shape, caller) == []
    assert gate._bypass_hits_rc(shape, caller, rc_common) is False


@pytest.mark.parametrize("shape", NOT_RUN)
def test_the_mode_off_answer_is_unchanged(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert _before(gate._has_bypass, shape) is False
    assert _before(gate._bypass_targets, shape, caller) == []
    assert _before(gate._bypass_hits_rc, shape, caller, rc_common) is False


@pytest.mark.parametrize("shape", STILL_AT_RC + PARENT_SPLIT)
def test_a_parent_call_still_counts_at_rc(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is True
    assert gate._has_bypass_outer(shape) is True
    assert _names(gate._bypass_targets(shape, caller)) == ["rc"]
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize(
    "shape", LASTPIPE_OVER + UNFLAT_OVER + QUOTE_OVER + STILL_OVER)
def test_the_filed_residue_still_over_counts(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is True
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


def _piece(raw, text):
    begin = raw.index(text)
    return gate._func_child_piece(raw, begin, begin + len(text))


@pytest.mark.parametrize(("raw", "text", "child"), [
    ("f | cat", "f ", True),
    ("f |& cat", "f ", True),
    ("echo | f | cat", "f ", True),
    ("f & wait", "f ", True),
    ("f&wait", "f", True),
    ("f &\nx", "f ", True),
    # The last pipeline element: lastpipe may keep it in the parent.
    ("echo | f; x", "f", False),
    ("echo |& f; x", "f", False),
    ("echo |\nf", "f", False),
    ("echo | f", "f", False),
    # The split sits inside the piece's own words: no child.
    ("f $(a | b)", "f $(a ", False),
    ("f `a | b`", "f `a ", False),
    ("f $((1|2))", "f $((1", False),
    ("f $[1|2]", "f $[1", False),
    ("f ${x:-a|b}", "f ${x:-a", False),
    ("f a\\|b", "f a\\", False),
    ("f a\\&b", "f a\\", False),
    ("f < <(a|b)", "f < <(a", False),
    ("while :; do f | cat", "while :; do f ", False),
    # S144-Q-467 (a): a piece holding a quote character is no child.
    ('f "a|b" | cat', 'f "a|b" ', False),
    ("f 'a' | cat", "f 'a' ", False),
    ("f $'a\\'|b'", "f $'a\\'", False),
    ("f $'a\\'&b'", "f $'a\\'", False),
    ("f $'a' & wait", "f $'a' ", False),
    ("f #| cat", "f #", False),
    ("f # a & b", "f # a ", False),
    ("f a#b | cat", "f a#b ", False),
    ("f $(a) | cat", "f $(a) ", True),
    ("f ${x} | cat", "f ${x} ", True),
    ("a || f", "f", False),
    ("a && f", "f", False),
    ("f || a", "f ", False),
    ("f && a", "f ", False),
    ("f; a", "f", False),
    ("f &>/dev/null", "f ", False),
    ("! f; a", "! f", False),
    # A case pattern's arm: the `)` it leaves unmatched.
    ("case a in b|a) f;; esac", "a) f", False),
    ("case a in (b|a) f;; esac", "a) f", False),
])
def test_the_child_piece_predicate(raw, text, child):
    assert _piece(raw, text) is child


def test_the_note_skips_a_child_call():
    state = gate._func_call_state()
    for statement in ("f(){ f(){ git -C ../rc commit $1", " }", " }"):
        gate._func_calls(state, statement)
    gate._func_redef_note(state, "f", child=True)
    assert "redefnext" not in state
    gate._func_redef_note(state, "f")
    assert state["redefnext"] == "f"
