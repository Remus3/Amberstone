"""W50-RC-2 (RM-2203) and W50-RC-3 (RM-2204): the hand-off's LANES line and CI-first next action.

MAIN ORDER 2026-12-13-1546 (Fleet Insights W50) items 2 and 3, with the MAIN
ruling 2026-12-13 W50 MF-5 (dated lane restart):

- W50-RC-2: the tracked hand-off `RC-NEXT-SESSION.txt` carries exactly one
  `LANES:` line saying on or off, since when, and who ordered it; an off line
  names the re-arm due date (2026-12-16 per MF-5) and, when that date moves,
  the slip reason.
- W50-RC-3: the hand-off's FIRST next action reads the last push's CI result
  and files each red as an RM row within one session.

`tools/done.md` section 10 is the writer's instructions, so it must carry both
rules; this module asserts on the two anchor phrases section 10 adds, never on
a whole paragraph. An absent or empty file fails (no vacuous pass).

Grammar (one line, ASCII):
    LANES: on since <YYYY-MM-DD> (s<n>) by <operator|MAIN|RC>[; <note>]
    LANES: off since <YYYY-MM-DD> (s<n>) by <operator|MAIN|RC>; <reason>;
        re-arm due ... no later than <YYYY-MM-DD> (<ruling>)[; slip: <reason>]
(the off form is ONE physical line; it is wrapped here only for width).

Reverses if: MAIN or the operator retires the LANES line or the CI-first
action (then retire this module with the rule).
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
HANDOFF = ROOT / "RC-NEXT-SESSION.txt"
DONE_MD = ROOT / "tools" / "done.md"

MF5_DUE = "2026-12-16"
LANES_ANCHOR = "LANES LINE (W50-RC-2, RM-2203)"
CI_FIRST_ANCHOR = "CI-FIRST NEXT ACTION (W50-RC-3, RM-2204)"

LANES_RE = re.compile(
    r"^LANES: (?P<state>on|off) since (?P<since>\d{4}-\d{2}-\d{2}) "
    r"\(s(?P<sess>\d+)\) by (?P<who>operator|MAIN|RC)(?P<rest>(;.*)?)$"
)
DUE_RE = re.compile(r"re-arm due .*?no later than (?P<due>\d{4}-\d{2}-\d{2})")
NEXT_ACTION_RE = re.compile(r"^(NEXT ACTION|Next action)\b", re.IGNORECASE)


def _lines(path: Path) -> list[str]:
    assert path.is_file(), f"{path.name} is missing"
    text = path.read_text(encoding="utf-8")
    assert text.strip(), f"{path.name} is empty"
    return text.splitlines()


def lanes_lines(lines: list[str]) -> list[str]:
    return [ln for ln in lines if ln.startswith("LANES:")]


def check_lanes_line(line: str) -> list[str]:
    """Return the grammar violations of one LANES line (empty = valid)."""
    problems = []
    if not line.isascii():
        problems.append("non-ASCII")
    m = LANES_RE.match(line)
    if not m:
        return [*problems, "does not match the LANES grammar"]
    if m.group("state") == "off":
        due = DUE_RE.search(m.group("rest"))
        if not due:
            problems.append("an off line names no 're-arm due ... no later than <date>'")
        elif due.group("due") != MF5_DUE and "slip:" not in m.group("rest"):
            problems.append("the re-arm date moved off 2026-12-16 with no 'slip: <reason>'")
    return problems


def first_next_action(lines: list[str]) -> str:
    for i, ln in enumerate(lines):
        if NEXT_ACTION_RE.match(ln):
            # Hand-off items wrap onto indented continuation lines.
            block = [ln]
            for cont in lines[i + 1 :]:
                if not cont.startswith(" "):
                    break
                block.append(cont.strip())
            return " ".join(block)
    return ""


def test_handoff_has_exactly_one_valid_lanes_line():
    found = lanes_lines(_lines(HANDOFF))
    assert len(found) == 1, f"expected exactly one LANES: line, found {len(found)}"
    assert check_lanes_line(found[0]) == [], found[0]


def test_handoff_lanes_line_sits_above_the_first_next_action():
    lines = _lines(HANDOFF)
    lanes_at = next(i for i, ln in enumerate(lines) if ln.startswith("LANES:"))
    action_at = next(i for i, ln in enumerate(lines) if NEXT_ACTION_RE.match(ln))
    assert lanes_at < action_at


def test_handoff_first_next_action_reads_push_ci_and_files_reds():
    action = first_next_action(_lines(HANDOFF))
    assert action, "the hand-off has no NEXT ACTION / Next action line"
    assert re.search(r"\bCI\b", action), action[:200]
    assert "gh run list --branch main" in action, action[:200]
    assert re.search(r"(?i)each red as an RM row", action), action[:200]


def test_done_md_instructs_both_rules():
    text = "\n".join(_lines(DONE_MD))
    assert LANES_ANCHOR in text
    assert CI_FIRST_ANCHOR in text
    sec10 = text.split("### 10. Next-session prompt", 1)
    assert len(sec10) == 2, "tools/done.md lost its section 10 heading"
    body = sec10[1]
    assert LANES_ANCHOR in body and CI_FIRST_ANCHOR in body, "anchors must live in section 10"
    assert "LANES: <on|off> since" in body, "the section 10 template lacks the LANES line"


@pytest.mark.parametrize(
    ("line", "ok"),
    [
        ("LANES: on since 2026-12-16 (s195) by RC; re-armed per MF-5", True),
        (
            "LANES: off since 2026-12-05 (s181) by RC; gated-suite hold; "
            "re-arm due first green push CI, no later than 2026-12-16 (MAIN ruling 2026-12-13 W50 MF-5)",
            True,
        ),
        (
            "LANES: off since 2026-12-05 (s181) by RC; hold; "
            "re-arm due first green push CI, no later than 2026-12-18 (MF-5)",
            False,
        ),
        (
            "LANES: off since 2026-12-05 (s181) by RC; hold; "
            "re-arm due first green push CI, no later than 2026-12-18 (MF-5); slip: red CI",
            True,
        ),
        ("LANES: off since 2026-12-05 (s181) by RC; hold", False),
        ("LANES: off since 2026-12-05 by RC; re-arm due x, no later than 2026-12-16", False),
        ("LANES: paused since 2026-12-05 (s181) by RC", False),
        ("LANES: on since 2026-12-16 (s195) by someone", False),
    ],
)
def test_grammar_controls(line, ok):
    assert (check_lanes_line(line) == []) is ok


def test_missing_or_empty_files_fail(tmp_path):
    with pytest.raises(AssertionError):
        _lines(tmp_path / "absent.txt")
    empty = tmp_path / "empty.txt"
    empty.write_text("", encoding="utf-8")
    with pytest.raises(AssertionError):
        _lines(empty)
    assert lanes_lines(["NEXT SESSION", "Next action: x"]) == []
    assert first_next_action(["NEXT SESSION", "SESSION: 1"]) == ""
