"""S144-P-1340: a code-writing lane's doc names the command that finds the census tests an edit can turn red.

A census test names only files that already have a finding, so a file's FIRST finding of a rule trips a census a
search for the file name misses. Two repo lane cycles left the EM101 and TRY003 censuses red that way, while
``tools/census_pins_for.py`` (S144-Q-431) already named both: only the queue lane's doc mentioned it.

The check reads what ``tools/lane_doc_sections.py`` shows a worker, not the whole file, so the command cannot sit in a
section the worker is told to skip. The research lane writes no code, so its doc is not held.
"""
from __future__ import annotations

import re

import pytest

from tests._repo_walk import REPO_ROOT
from tools import census_pins_for, lane_doc_sections

# S144-P-1348: HEAD, not main. A lane branch holds earlier cycles' unlanded commits, so `--base main` names the census
# files of all of them (172 in one repo cycle) instead of the few the change in hand can move.
_COMMAND = re.compile(r"`python (tools/census_pins_for\.py) --base HEAD`")
_WHOLE_BRANCH = "census_pins_for.py --base main"
_NEW_FILE_STEP = re.compile(r"stage a NEW file first", re.IGNORECASE)


def _shown(lane: str) -> str:
    """Return the text that holds the lane's tier rules, as the section tool prints it."""
    if lane == "gated":  # its tier rules are on demand: "when classifying a change's tier"
        return lane_doc_sections.one_section(lane, "5", root=REPO_ROOT)
    return lane_doc_sections.must_read(lane, root=REPO_ROOT)


@pytest.mark.parametrize("lane", ["ds", "gated", "queue", "repo", "true-audit", "uiux"])
def test_the_lane_is_shown_the_census_command(lane: str) -> None:
    shown = _shown(lane)
    hit = _COMMAND.search(shown)
    assert hit, f"tools/headless-{lane}.md does not show a worker the census_pins_for command"
    assert (REPO_ROOT / hit.group(1)).is_file()
    assert _WHOLE_BRANCH not in shown, f"tools/headless-{lane}.md names the whole unlanded branch's census files"
    assert _NEW_FILE_STEP.search(shown), f"tools/headless-{lane}.md drops the stage-a-new-file-first step"


def test_a_first_finding_is_named_although_no_census_names_the_file() -> None:
    rel = "scripts/zz_probe_s144p1340.py"
    files = census_pins_for.pin_files(REPO_ROOT)
    assert not census_pins_for.named_pins(rel, files)
    before = '"""Probe."""\n\nmsg = "bad"\nraise ValueError(msg)\n'
    after = '"""Probe."""\n\nraise ValueError("a long literal message")\n'
    picked = census_pins_for.rule_pins(census_pins_for.rule_delta(before, after, rel), files)
    names = " ".join(path.name for path in picked)
    assert "test_em101_" in names
    assert "test_try003_" in names
