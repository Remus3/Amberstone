"""Guard (S144-P-903): the commit-msg hook runs its steps in one fixed order and only the strips may fail open.

`.githooks/commit-msg` does five jobs and the order is the contract (its own
header comments say so, and four files pin one adjacent pair each):
tests/test_fleet_kit_v13_identity.py pins "RC strip < kit strip < --message-file",
tests/test_lane_trailer_hook_rm1271.py pins "RC strip < kit strip < lane check"
and nothing pins the middle: that the glyph gate runs before the Conventional
Commits check, that BOTH run before the lane-trailer check, or that the two
refusing steps still refuse. The failure this closes: someone edits the hook,
appends `|| true` to the gate line (a banned glyph then commits clean while the
hook looks healthy - the exact 2026-07-26 incident the hook header records), or
moves the lane check above the strips (a stripped AI trailer below `Lane:`
then fails a correct commit).

Pinned, read from the tracked blob (the index, not the working tree):
- the code lines (comments and blanks dropped) contain, in this order, `set -e`,
  the RC Co-Authored-By strip, its `mv`, the kit strip, the glyph gate, the
  Conventional Commits check and the lane-trailer block, each exactly once;
- `set -e` comes before every other command, so an unguarded failure aborts;
- the two refusing steps (glyph gate, subject check) end `|| exit 1` and carry no
  `|| true`; the only code lines that fail open are the RC strip (grep exits 1
  when it filters every line), the kit strip (it never rejects) and the
  `symbolic-ref` lookup (a detached HEAD is not an error);
- the lane block refuses with `exit 1`.

Blind spots, stated: this reads text. A step that keeps its line and is made a
no-op some other way (an `if false` wrapper, a `PY` pointed at a stub) passes;
tests/test_git_hook_gate_e2e.py and tests/test_lane_trailer_hook_rm1271.py run
the real hook for behaviour. The lane block is matched by its first line only:
its `case` pattern (`refs/heads/lane/?*`) and the `!=` comparison are NOT pinned here, so
inverting the condition passes this file and is caught only by the RM-1271 e2e.
"""
from __future__ import annotations

import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HOOK = ".githooks/commit-msg"

SEQUENCE = (
    "set -e",
    """grep -v -i '^Co-Authored-By: Claude' "$1" > "$tmp" || true""",
    'mv "$tmp" "$1"',
    'python "ops/fleet_kit/fleet_identity.py" commit-msg "$1" || true',
    '"$PY" "$ROOT/tools/precommit_gate.py" --message-file "$1" || exit 1',
    '"$PY" "$ROOT/scripts/precommit_msg_check.py" "$1" || exit 1',
    """lane_branch="$(git symbolic-ref -q HEAD || true)\"""",
)
REFUSING = (SEQUENCE[4], SEQUENCE[5])
FAIL_OPEN = (SEQUENCE[1], SEQUENCE[3], SEQUENCE[6])


def _tracked_blob(rel: str) -> str:
    """The committed bytes of `rel` as text."""
    return subprocess.run(
        ["git", "show", f":{rel}"], cwd=ROOT, capture_output=True,
        text=True, check=True, encoding="utf-8",
    ).stdout


def _code_lines(text: str) -> list[str]:
    """Non-blank, non-comment lines, stripped."""
    return [ln.strip() for ln in text.splitlines()
            if ln.strip() and not ln.strip().startswith("#")]


def hook_problems(text: str) -> list[str]:
    """Every way `text` fails to be a correctly ordered commit-msg hook."""
    problems: list[str] = []
    code = _code_lines(text)
    at: list[int] = []
    for step in SEQUENCE:
        hits = [i for i, ln in enumerate(code) if ln == step]
        if len(hits) != 1:
            problems.append(f"{len(hits)} code lines equal {step!r}, want exactly 1")
        else:
            at.append(hits[0])
    if len(at) == len(SEQUENCE) and at != sorted(at):
        problems.append(f"steps are out of order (line indexes {at})")
    if at and at[0] != 0:
        problems.append("`set -e` is not the first command")
    open_lines = [ln for ln in code if "|| true" in ln]
    extra = [ln for ln in open_lines if ln not in FAIL_OPEN]
    if extra:
        problems.append(f"unexpected fail-open line(s): {extra!r}")
    for step in REFUSING:
        if "|| true" in step or not step.endswith("|| exit 1"):
            problems.append(f"refusing step does not end '|| exit 1': {step!r}")
    lane = [ln for ln in code if ln.startswith('printf ') and "RM-1271" in ln]
    if len(lane) != 1:
        problems.append(f"{len(lane)} RM-1271 refusal printf lines, want 1")
    elif code[code.index(lane[0]) + 1:code.index(lane[0]) + 2] != ["exit 1"]:
        problems.append("the lane-trailer refusal is not followed by `exit 1`")
    return problems


def test_hook_is_tracked_and_nonempty() -> None:
    """A walk that finds nothing would pass every check below; anchor it."""
    text = _tracked_blob(HOOK)
    assert text.startswith("#!/bin/sh\n")
    assert len(_code_lines(text)) >= 20


def test_commit_msg_hook_steps_are_in_order_and_refuse_where_they_must() -> None:
    assert hook_problems(_tracked_blob(HOOK)) == []


def test_probe_detects_each_mutation() -> None:
    """Positive control: the checker must flag the failures it exists for."""
    good = _tracked_blob(HOOK)
    assert hook_problems(good) == []
    gate, check = REFUSING
    cases = {
        "gate fails open": good.replace(gate, gate.replace("|| exit 1", "|| true")),
        "subject check fails open": good.replace(check, check.replace("|| exit 1", "|| true")),
        "gate and check swapped": good.replace(gate, "@@").replace(check, gate).replace("@@", check),
        "kit strip moved below the gate": good.replace(SEQUENCE[3] + "\n", "").replace(
            gate + "\n", gate + "\n" + SEQUENCE[3] + "\n"),
        "set -e dropped": good.replace("\nset -e\n", "\n"),
        "an extra fail-open line": good + "\ntrue_step || true\n",
        "gate removed": good.replace(gate + "\n", ""),
    }
    for label, mutated in cases.items():
        assert mutated != good, f"{label}: the mutation changed nothing"
        assert hook_problems(mutated), f"{label}: not detected"


def test_probe_ignores_comment_text() -> None:
    """A commented-out step is not a step: the code-line view must skip it."""
    good = _tracked_blob(HOOK)
    gate = REFUSING[0]
    commented = good.replace(gate, "# " + gate)
    assert any("code lines equal" in p for p in hook_problems(commented))


def test_this_file_is_ascii_and_lf() -> None:
    raw = Path(__file__).read_bytes()
    assert raw.isascii()
    assert b"\r" not in raw
