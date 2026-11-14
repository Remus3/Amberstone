"""S144-P-932 - the Status section of ``docs/DEEP_AUDIT_CHARTER.md`` is pinned against the rules and files it cites.

The charter is the record of one 2026-06-11 overnight directive. Read against the tree (2026-11-14) five of its
sentences describe a state that no longer holds, and one of them reads as a STANDING grant to edit the frozen files and
rewrite history. It had no test at all. The original sections stay as written (they are the record); a Status section
now corrects them, and this file pins each correction to the thing it paraphrases, so the page cannot drift back into
reading as a live rule set:

  * no tracked ``ops/loop/config*.json`` names the charter, so "config.json directive_suffix points HERE" is false;
  * the loop's adjudicator is claude-only (the Gemini backend is gone) and ``docs/ADJUDICATOR_SWAP.md`` says so;
  * ``Share/`` is not tracked any more (the gist machinery went with it);
  * ``CLAUDE.md`` still carries the frozen-file approval rule, the one-push-per-hour tier, the MAIN-ORDER-only history
    rewrite and the RM-846 no-rewrite ruling the Status section cites;
  * ``ROADMAP.md`` still carries the RM-28 row the Status section points at;
  * "gamepc" / "2-PC" text still exists in tracked non-archive files, which is why the page says the sweep is not
    finished (when that stops being true the sentence must be cut, and this test says so);
  * every repo path the Status section names exists, and the original authorizations are still there unedited.
"""
from __future__ import annotations

import re
import subprocess

from tests._repo_walk import REPO_ROOT

_DOC = "docs/DEEP_AUDIT_CHARTER.md"
_TEXT = (REPO_ROOT / _DOC).read_text(encoding="utf-8")
_STATUS = _TEXT.split("## Status", 1)[1].split("\n## ", 1)[0]
_FLAT = " ".join(_STATUS.split())
_CLAUDE_MD = " ".join((REPO_ROOT / "CLAUDE.md").read_text(encoding="utf-8").split())


def _git(*args: str) -> list[str]:
    out = subprocess.run(["git", *args], cwd=REPO_ROOT, capture_output=True, text=True, check=False).stdout
    return [ln for ln in out.splitlines() if ln]


def test_the_status_section_sits_before_the_mission_and_the_record_is_kept():
    assert _TEXT.index("## Status") < _TEXT.index("## Mission") < _TEXT.index("## Authorizations")
    assert len(_STATUS.split()) > 150
    # the 2026-06-11 text is the record: the grants it corrects are still quoted below, unedited
    assert "FROZEN-FILE edits directly authorized" in _TEXT
    assert "Git HISTORY may be modified" in _TEXT
    assert "config.json directive_suffix points HERE" in _TEXT
    assert "`CLAUDE.md` wins" in _FLAT


def test_no_loop_config_names_the_charter():
    configs = _git("ls-files", "--", "ops/loop/config*.json")
    assert "ops/loop/config.json" in configs and len(configs) >= 8, configs
    named = [p for p in configs if "DEEP_AUDIT_CHARTER" in (REPO_ROOT / p).read_text(encoding="utf-8")]
    assert named == [], named
    assert "No loop config names it" in _FLAT


def test_the_adjudicator_is_claude_only_and_the_swap_page_says_so():
    swap = " ".join((REPO_ROOT / "docs" / "ADJUDICATOR_SWAP.md").read_text(encoding="utf-8").split())
    assert "claude-only since 2026-08-01" in swap
    code = (REPO_ROOT / "ops" / "loop" / "adjudicator.py").read_text(encoding="utf-8")
    assert "claude-only since 2026-08-01" in code
    assert "deleted 2026-08-01" in _FLAT and "docs/ADJUDICATOR_SWAP.md" in _STATUS


def test_the_share_package_is_not_tracked():
    assert _git("ls-files", "--", "Share") == []
    assert "Share/" in _STATUS and "removed 2026-09-07" in _FLAT


def test_the_rules_the_status_section_cites_are_still_in_claude_md():
    assert "Frozen files** (do not modify without explicit user approval)" in _CLAUDE_MD
    assert "push once at /done plus at most one mid-session push per hour" in _CLAUDE_MD
    assert "A history rewrite runs only on MAIN's ORDER, via `fleet_rewrite.py`" in _CLAUDE_MD
    assert "RM-846 TFT meta history is NOT rewritten" in _CLAUDE_MD
    for cited in ("`CLAUDE.md` \"Frozen files\"", "`fleet_rewrite.py`", "RM-846", "\"Push tier\""):
        assert cited in _FLAT, cited
    assert (REPO_ROOT / "ops" / "fleet_kit" / "fleet_rewrite.py").is_file()
    lane_doc = " ".join((REPO_ROOT / "tools" / "headless-repo.md").read_text(encoding="utf-8").split())
    assert "requires an ADJUDICATING AGENT THAT DID NOT AUTHOR THE CHANGE" in lane_doc
    assert "adjudicating agent that did not author the change" in _FLAT
    done = " ".join((REPO_ROOT / "tools" / "done.md").read_text(encoding="utf-8").split())
    assert "Lanes and sessions commit locally" in done and "a headless lane commits locally and never pushes" in _FLAT
    assert (REPO_ROOT / "docs" / "adr" / "ADR-011-one-pc-consolidation.md").is_file() and "ADR-011" in _STATUS


def test_the_roadmap_still_holds_the_rm28_row_the_status_section_points_at():
    rows = [ln for ln in (REPO_ROOT / "ROADMAP.md").read_text(encoding="utf-8").splitlines()
            if ln.startswith("- **RM-28**")]
    assert len(rows) == 1 and "docs/DEEP_AUDIT_CHARTER.md" in rows[0] and "[WIP]" in rows[0]
    assert "`RM-28` row in `ROADMAP.md`" in _FLAT


def test_gamepc_text_still_exists_outside_the_archives_so_the_sweep_is_not_finished():
    hits = _git("grep", "-l", "-i", "-e", "gamepc", "--", ".", ":!docs/_archive", ":!docs/LEDGER.md",
                ":!docs/history_notes.md", ":!" + _DOC)
    assert len(hits) >= 5, hits
    assert "not as a finished sweep" in _FLAT
    # a hit is stale text, never a second machine: the one-box rule is the topology rule
    assert "Legion is the ONLY box (1-PC, ADR-011)" in _CLAUDE_MD


def test_every_repo_path_the_status_section_names_exists():
    paths = re.findall(r"`((?:docs|ops|tools|tests)/[A-Za-z0-9_./-]+\.(?:md|py|json))`", _STATUS)
    assert len(set(paths)) >= 2, paths
    for p in paths:
        assert (REPO_ROOT / p).is_file(), p
    for p in ("ROADMAP.md", "CLAUDE.md"):
        assert (REPO_ROOT / p).is_file()


def test_the_page_is_ascii_and_lf():
    raw = (REPO_ROOT / _DOC).read_bytes()
    raw.decode("ascii")
    assert b"\r" not in raw
