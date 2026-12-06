"""S144-P-938 - ``docs/RC2_REDESIGN_PLAN.md`` is pinned against the tree it describes.

The page is the record of one 2026-06-22 directive and had no test. Read against the tree (2026-11-14):

  * its "Gemini-directed" director no longer exists (the backend was deleted 2026-08-01);
  * the 12 page-commit abbreviations in "Priority order + status" were pre-rewrite shas and did not resolve at HEAD
    (the filter-repo commit map has no row for any of them), so each cited a commit nobody could open;
  * its palette hexes and 13/15/18 type floors are the directive, not the live tokens (``web/css/tokens.css`` carries
    16/18/22 now and ``web/css/themes.css`` re-tints the palette per theme).

The 2026-06-22 body is kept as the record; a Status section corrects it and the 12 shas are repaired in place (matched
by commit subject and date). This file pins each correction:

  * the Status section sits before the directive and the record below is unedited;
  * the repaired shas are exactly the pinned table and the dead abbreviations are gone; the six feature-lift shas, once
    pinned "unchanged", were pre-rewrite too (green only in a clone still holding the old objects, red on CI
    2026-12-04) and are repaired the same way (s181);
  * on a full clone every cited sha is an ancestor of HEAD and resolves to a commit whose subject says the page it is
    cited for and whose date is 2026-06-22 (a shallow clone - the docs-guards workflow checks out at depth 1 - checks
    the text half only);
  * the claims the Status section makes about ``tokens.css``, ``themes.css``, ``hextech.css``, the adjudicator and the
    ROADMAP row hold.
"""
from __future__ import annotations

import re
import subprocess

from tests._repo_walk import REPO_ROOT

_DOC = "docs/RC2_REDESIGN_PLAN.md"
_TEXT = (REPO_ROOT / _DOC).read_text(encoding="utf-8")
_STATUS = _TEXT.split("## Status", 1)[1].split("\n## ", 1)[0]
_FLAT = " ".join(_STATUS.split())

# cited sha -> (page line it sits on, words the commit subject must carry)
_PAGE_SHAS = {
    "6ed408273": ("0. FOUNDATION", ("Phase 1 Hextech foundation",)),
    "5d6524667": ("2. champ-select", ("champ-select Hextech reskin",)),
    "c17ea4597": ("3. post-game-review", ("post-game review Hextech reskin",)),
    "ba0c91682": ("(global) page titles", ("page titles",)),
    "fa4aea0cf": ("4. home", ("home page Hextech reskin",)),
    "fc25adb7a": ("5. lobby", ("lobby page Hextech reskin",)),
    "8bedcf40c": ("6. history", ("history page Hextech reskin",)),
    "fdad1249a": ("8. session", ("session page Hextech reskin",)),
    "298db30c8": ("9. user-builds", ("user-builds page Hextech reskin",)),
    "5a15efd65": ("10. build-insights", ("build-insights page Hextech reskin",)),
    "d3940b04c": ("11. replay", ("replay page Hextech reskin",)),
    "30204acde": ("12. settings", ("settings page Hextech reskin",)),
}
_DEAD = ("ce3149fc", "d33f40a0", "a5db9691", "f3ce6e40", "2b250b60", "8069d0b9",
         "711fa3d7", "4e29ac49", "591ff515", "247e8dff", "8ac8e8ff", "5719f823")
_LIFT_SHAS = {
    "5793c546": "counter-pick HERO card",
    "e2980d89": "ally AD/AP damage-lean meter",
    "0f49a314": "home last-20 W/L pip strip",
    "fc71b51d": "PGR score-decomposition 5-bar",
    "6bc8366b": "history season WR",
    "6452e837": "controllable ready-check auto-accept",
}
# the six pre-rewrite lift abbreviations the tail cited until s181 (not on HEAD's history)
_DEAD_LIFT = ("b3fa4a7f", "b686da59", "87240826", "cf1896ae", "4d5a9425", "8370fe7d")


def _git(*args: str) -> str:
    return subprocess.run(["git", *args], cwd=REPO_ROOT, capture_output=True, text=True, check=False).stdout.strip()


def _read(rel: str) -> str:
    return (REPO_ROOT / rel).read_text(encoding="utf-8")


def _is_shallow() -> bool:
    return _git("rev-parse", "--is-shallow-repository") == "true"


def _on_head(sha: str) -> bool:
    # A dev clone still holds pre-rewrite objects, so `git log <sha>` answering
    # proves only that the object exists here, not that a fresh clone has it
    # (the six lift shas resolved locally and failed on CI runs 47227470619 /
    # 47497669412). Ancestry of HEAD is what every clone shares.
    return subprocess.run(["git", "merge-base", "--is-ancestor", sha, "HEAD"], cwd=REPO_ROOT,
                          capture_output=True, check=False).returncode == 0


def test_the_status_section_sits_before_the_directive_and_the_record_is_kept():
    assert _TEXT.index("## Status") < _TEXT.index("## Directive") < _TEXT.index("## Design system")
    assert len(_STATUS.split()) > 150
    # the 2026-06-22 text is the record: what the Status section corrects is still quoted below
    assert "Director: `gemini-3-pro-preview`" in _TEXT
    assert "floors 13/15/18" in _TEXT
    assert "## REDESIGN COMPLETE 2026-06-22" in _TEXT
    assert "SUPERSEDED for overlay build detail" in _TEXT


def test_the_page_commit_abbreviations_are_the_repaired_table():
    body = _TEXT.split("## Priority order + status", 1)[1].split("## REDESIGN COMPLETE", 1)[0]
    for dead in _DEAD:
        assert dead not in _TEXT, dead
    for sha, (line_start, _words) in _PAGE_SHAS.items():
        row = [ln for ln in body.splitlines() if ln.startswith("- " + line_start)]
        assert len(row) == 1, line_start
        assert re.search(rf"DONE {sha}(?:\s|$)", row[0]), (line_start, row[0])
    cited = set(re.findall(r"\bDONE ([0-9a-f]{8,9})\b", body))
    assert cited == set(_PAGE_SHAS), cited ^ set(_PAGE_SHAS)


def test_the_lift_shas_are_unchanged_and_named_in_the_tail():
    tail = _TEXT.split("### FEATURE-LIFT TAIL COMPLETE", 1)[1].split("## Per-page moves", 1)[0]
    cited = set(re.findall(r"`([0-9a-f]{8})`", tail))
    assert cited == set(_LIFT_SHAS), cited ^ set(_LIFT_SHAS)
    for dead in _DEAD_LIFT:
        assert dead not in _TEXT, dead
    assert "The six feature-lift shas were pre-rewrite shas too" in _FLAT


def test_on_a_full_clone_every_cited_sha_is_a_2026_06_22_commit_for_its_page():
    if _is_shallow():
        # docs-guards checks out at depth 1: the text half above is all that can be read there
        assert _git("rev-parse", "HEAD")
        return
    for sha, (_line, words) in _PAGE_SHAS.items():
        assert _on_head(sha), sha
        subject = _git("log", "-1", "--format=%ad %s", "--date=short", sha)
        assert subject.startswith("2026-06-22 "), (sha, subject)
        for w in words:
            assert w in subject, (sha, subject)
    for sha, words in _LIFT_SHAS.items():
        assert _on_head(sha), sha
        subject = _git("log", "-1", "--format=%ad %s", "--date=short", sha)
        assert subject.startswith("2026-06-22 ") and words in subject, (sha, subject)
    for dead in _DEAD:
        assert _git("rev-parse", "--verify", "--quiet", f"{dead}^{{commit}}") == "", dead


def test_the_adjudicator_is_claude_only_and_the_handshake_name_is_all_that_is_left():
    swap = " ".join(_read("docs/ADJUDICATOR_SWAP.md").split())
    assert "claude-only since 2026-08-01" in swap
    assert "claude-only since 2026-08-01" in _read("ops/loop/adjudicator.py")
    assert "deleted 2026-08-01" in _FLAT and "`docs/ADJUDICATOR_SWAP.md`" in _STATUS
    ctl = _read("ops/loop/loop_controller.py")
    assert "The `gemini.ready` handshake file KEEPS its name after the vendor removal" in ctl
    assert "gemini.ready" in _FLAT and "nothing behind it is Gemini" in _FLAT


def test_the_token_and_primitive_claims_hold():
    tokens = _read("web/css/tokens.css")
    for name, px in (("--fs-xs", "16px"), ("--fs-sm", "18px"), ("--fs-md", "22px")):
        assert re.search(rf"{name}:\s*{px};", tokens), name
    assert "16/18/22" in _FLAT and "--fs-xs" in _STATUS
    assert re.search(r"8-?px spacing grid", tokens)
    assert "the 8px spacing grid is in `web/css/tokens.css`" in _FLAT
    themes = _read("web/css/themes.css")
    assert "--accent:" in themes and "--prim-teal:" in themes
    hextech = _read("web/css/hextech.css")
    for cls in (".hx-card", ".hx-chip", ".hx-bar", ".hx-empty"):
        assert re.search(rf"^{re.escape(cls)}\s*\{{", hextech, re.M), cls
    assert "`hx-card`," in _FLAT and "defined in `web/css/hextech.css`" in _FLAT


def test_the_roadmap_row_and_the_superseding_plan_the_page_points_at_exist():
    rows = [ln for ln in _read("ROADMAP.md").splitlines() if ln.startswith("- **RM-03 ")]
    assert len(rows) == 1 and "docs/RC2_PLAN.md" in rows[0]
    assert "`RM-03` in `ROADMAP.md`" in _FLAT
    assert (REPO_ROOT / "docs" / "OVERLAY_BUILD_MASTER_PLAN.md").is_file()
    assert "docs/OVERLAY_BUILD_MASTER_PLAN.md" in _STATUS and "docs/OVERLAY_BUILD_MASTER_PLAN.md" in _TEXT
    assert (REPO_ROOT / "docs" / "design" / "RC2_DESIGN.html").is_file()


def test_every_repo_path_the_status_section_names_exists():
    paths = re.findall(r"`((?:docs|ops|web|tests)/[A-Za-z0-9_./-]+\.(?:md|py|css|json))`", _STATUS)
    assert len(set(paths)) >= 6, paths
    for p in paths:
        assert (REPO_ROOT / p).is_file(), p
    assert (REPO_ROOT / "docs" / "SHA_CITATION_MAP.md").is_file() and "docs/SHA_CITATION_MAP.md" in _STATUS


def test_the_page_is_ascii_and_lf():
    raw = (REPO_ROOT / _DOC).read_bytes()
    raw.decode("ascii")
    assert b"\r" not in raw
