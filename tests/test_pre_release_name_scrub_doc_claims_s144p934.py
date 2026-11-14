"""S144-P-934 - the status of ``docs/PRE_RELEASE_NAME_SCRUB.md`` is pinned against the flip record and the tree.

The page was written as a plan, then re-labelled "HALF EXECUTED ... the repo is still PRIVATE" at the 2026-09-07 wrap.
The same day the history half was re-run from a fresh mirror, passed its acceptance sweep and was published, and
``docs/PUBLIC_FLIP_GO_NO_GO.md`` records VERDICT: DONE, PUBLIC. The scrub page kept the "half executed, repo private,
re-run it" status, which reads as pending history-rewrite work the CLAUDE.md rules forbid without a MAIN ORDER. It had
no test. Its top status block and Status section now say both halves ran; this file pins each claim to the thing it
paraphrases so the page cannot drift back:

  * the flip record still carries the DONE / PUBLIC verdict and the sections the scrub page points at;
  * the scrub page no longer says HALF EXECUTED or PRIVATE as its current state, but keeps the two earlier wrong
    statuses as a named record;
  * CLAUDE.md still carries the MAIN-ORDER-only rewrite rule and the RM-846 ruling the page cites;
  * the page names no sibling, vendor or machine name (it is "kept generic on purpose") and is ASCII + LF.
"""
from __future__ import annotations

import re

from tests._repo_walk import REPO_ROOT

_DOC = "docs/PRE_RELEASE_NAME_SCRUB.md"
_TEXT = (REPO_ROOT / _DOC).read_text(encoding="utf-8")
_FLAT = " ".join(_TEXT.split())
_HEAD = " ".join(_TEXT.split("\n## ", 1)[0].split())
_STATUS = " ".join(_TEXT.split("## Status", 1)[1].split("\n## ", 1)[0].split())
_FLIP = " ".join((REPO_ROOT / "docs" / "PUBLIC_FLIP_GO_NO_GO.md").read_text(encoding="utf-8").split())
_CLAUDE_MD = " ".join((REPO_ROOT / "CLAUDE.md").read_text(encoding="utf-8").split())


def test_the_flip_record_still_says_done_and_public_and_carries_the_cited_sections():
    assert "**VERDICT: DONE. The repository is PUBLIC.**" in _FLIP
    assert '{"visibility":"PUBLIC","isPrivate":false}' in _FLIP
    for heading in ("## What was published", "## Final sweep, fully accounted"):
        assert heading in (REPO_ROOT / "docs" / "PUBLIC_FLIP_GO_NO_GO.md").read_text(encoding="utf-8"), heading
    assert "docs/PUBLIC_FLIP_GO_NO_GO.md" in _HEAD
    assert "What was published" in _HEAD and "Final sweep, fully accounted" in _HEAD
    # the heading the old status pointed at is no longer the place to read the outcome
    assert "State at wrap" not in _HEAD


def test_the_page_says_both_halves_executed_and_public_not_half_and_private():
    first = _TEXT.splitlines()[0]
    assert "EXECUTED 2026-09-07 (both halves)" in first and "PUBLIC" in first
    assert "HALF EXECUTED" not in first
    assert "BOTH halves are executed and the repository is PUBLIC" in _HEAD
    assert "published to a recreated repository the same day" in _HEAD
    assert "is not pending work" in _HEAD
    assert "EXECUTED 2026-09-07, both halves" in _STATUS
    assert "reads PUBLIC" in _STATUS
    # the old status lines survive only as the quoted record of a wrong status, never as the current one
    assert "still PRIVATE" in _HEAD and "described a state that ended on 2026-09-07" in _HEAD
    assert "wrong twice, in opposite directions" in _STATUS
    assert '"HALF EXECUTED"' in _STATUS and '"EXECUTED ... Both halves ran"' in _STATUS


def test_the_rewrite_rules_the_page_cites_are_still_in_claude_md():
    assert "A history rewrite runs only on MAIN's ORDER, via `fleet_rewrite.py`" in _CLAUDE_MD
    assert "RM-846 TFT meta history is NOT rewritten" in _CLAUDE_MD
    assert "a MAIN ORDER" in _HEAD and "FLEET-COMMON item 17" in _HEAD
    assert "RM-846" in _HEAD and "TFT meta history" in _HEAD
    assert (REPO_ROOT / "ops" / "fleet_kit" / "fleet_rewrite.py").is_file()


def test_the_scrub_plan_body_is_kept_as_the_record():
    for heading in ("## Goal", "## Scope IN", "## Scope OUT", "## Deliberate NON-scrubs", "## Method (both halves)",
                    "## Verification at execution"):
        assert heading in _TEXT, heading
    assert _TEXT.index("## Status") < _TEXT.index("## Goal")
    assert "Operator ruling on cross-project references (2026-09-07)" in _TEXT


def test_the_page_stays_generic_and_ascii_lf():
    raw = (REPO_ROOT / _DOC).read_bytes()
    raw.decode("ascii")
    assert b"\r" not in raw
    # categories, not names: no drive-letter path and no tailnet address in the page. The ONE path it quotes is the
    # byte-pinned slots contract its "Deliberate NON-scrubs" section explains; any other drive path is new.
    slots = "C:" + chr(92) + "ProgramData" + chr(92) + "lw-loop" + chr(92) + "slots"
    assert slots in _TEXT
    assert not re.search(r"\b[A-Za-z]:[\\/]", _TEXT.replace(slots, ""))
    assert not re.search(r"\b100\.(?:6[4-9]|[7-9]\d|1[01]\d|12[0-7])\.\d+\.\d+\b", _TEXT)
