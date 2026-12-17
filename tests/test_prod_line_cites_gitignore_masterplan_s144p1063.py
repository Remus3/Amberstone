"""S144-P-1063 / S144-P-1065 - production code and tests name a .gitignore rule or a plan section, never a line.

Ten production files carried a line-number cite into a file that moves, and
every one had drifted (measured 2026-12-03 at lane/repo HEAD):

- six `.gitignore:<n>` cites: 32 and 40 are now comment lines one above their
  rule (`**/*.db` is at 33, `config/coach_settings.json` at 41); 77 is a
  comment about a salt, the `data/cs_archetype_picks.json` rule is at 155;
  116 is a benchmark-shadow data file, `.claude/` is at 169; 178 is
  `data/meta_build/scraped/`, the `ops/runtime/` rule is at 211. (A seventh,
  in ops/launcher/first_run.py, is main-session owned and baselined below.)
- four `docs/OVERLAY_BUILD_MASTER_PLAN.md` line cites (planner.py, replan.py,
  scoring.py, routes_build_plan.py): the plan was compacted and the WP-C2 /
  WP-C4 / WP-C5 rows are no longer in it at all (WP-C2 lives on in
  docs/specs/WP_C2_SPEC.md), so the cited lines are now a BACKLOG pointer
  list and the G.2 colour table.

The prose now names the rule (`the ops/runtime/ rule in .gitignore`) or the
work package and its spec. This pins that no tracked production .py spells
either cite again, that the baseline is exactly the one excluded file, and
that the regexes fire on the old spellings (positive control).

Scope: tracked .py outside ops/fleet_kit/. S144-P-1065 widened it from
production code to tests/ as well: six test files carried the same
`.gitignore:<n>` cite (agent relay audit, config validator x2, vision anchor
model, the DS archetype picker docs test, the concurrent-headless doc-claims
test) and now name the rule. This file and the stop-claim-gate fixture
(`.jsonl`, real captured git output) are not scanned.
"""
from __future__ import annotations

import re

from tests._repo_walk import REPO_ROOT, relative_posix, repo_files, self_check

_SELF = "tests/test_prod_line_cites_gitignore_masterplan_s144p1063.py"
_GITIGNORE_LINE = re.compile(r"\.gitignore(?::|\s+line\s+)\d+")
_PLAN_LINE = re.compile(
    r"(?:OVERLAY_BUILD_MASTER_PLAN\.md\s+(?:WP-\w+\s+)?\(?lines?\s+\d+"
    r"|master[- ]plan\s+\([^)]*\blines?\s+\d+)",
    re.IGNORECASE,
)

# Path -> why it still carries a cite. Set EQUALITY, so a fix must shrink it.
BASELINE = {
    "ops/launcher/first_run.py": "blocked: main session owns ops/launcher/** "
    "(lane exclusions, s144); re-point when the launcher lane releases it",
}


def _scoped() -> list[str]:
    out = []
    for path in repo_files():
        rel = relative_posix(path)
        if rel.startswith("ops/fleet_kit/") or rel == _SELF:
            continue
        if (rel.startswith("tests/") or "/tests/" in rel) and not rel.endswith(".py"):
            continue
        out.append(rel)
    return out


def _offenders() -> dict[str, list[str]]:
    found: dict[str, list[str]] = {}
    for rel in _scoped():
        text = (REPO_ROOT / rel).read_bytes().decode("utf-8", "replace")
        hits = [m.group(0) for m in _GITIGNORE_LINE.finditer(text)]
        hits += [" ".join(m.group(0).split()) for m in _PLAN_LINE.finditer(text)]
        if hits:
            found[rel] = hits
    return found


def test_walker_reaches_production_files():
    self_check()
    scoped = _scoped()
    assert len(scoped) > 300, len(scoped)
    assert "core/build_planner/planner.py" in scoped
    assert "tools/drift_guard.py" in scoped
    # S144-P-1065: tests/ are in scope, bar this file and non-.py fixtures.
    assert "tests/test_config_validator.py" in scoped
    assert _SELF not in scoped
    assert "tests/fixtures/stop_claim_gate_false_positives.jsonl" not in scoped


def test_no_gitignore_or_plan_line_cites_outside_baseline():
    found = _offenders()
    unexpected = {k: v for k, v in found.items() if k not in BASELINE}
    assert not unexpected, (
        "production code cites a .gitignore or master-plan LINE number (they "
        "drift); name the rule or the work package instead: " + repr(unexpected)
    )


def test_baseline_is_exactly_the_remaining_offenders():
    found = _offenders()
    stale = sorted(set(BASELINE) - set(found))
    assert not stale, f"fixed - drop from BASELINE: {stale}"
    assert all(BASELINE.values())


def test_plan_replacements_still_name_their_spec():
    for rel, needle in (
        ("core/build_planner/planner.py", "WP_C2_SPEC.md"),
        ("core/build_planner/scoring.py", "WP_C2_SPEC.md"),
    ):
        text = (REPO_ROOT / rel).read_bytes().decode("utf-8")
        assert needle in text, (rel, needle)
    assert (REPO_ROOT / "docs/specs/WP_C2_SPEC.md").is_file()


def test_regexes_fire_on_the_old_spellings():
    assert _GITIGNORE_LINE.search("ignored (.gitignore:178) and")
    assert _GITIGNORE_LINE.search("see .gitignore line 40")
    assert not _GITIGNORE_LINE.search("the ops/runtime/ rule in .gitignore")
    assert _PLAN_LINE.search("the master plan (WP-C2, line 183)")
    assert _PLAN_LINE.search("(docs/OVERLAY_BUILD_MASTER_PLAN.md\nlines 214-224)")
    assert _PLAN_LINE.search("OVERLAY_BUILD_MASTER_PLAN.md WP-C4 (lines 202-212)")
    assert _PLAN_LINE.search("the master plan (line 184) only")
    assert not _PLAN_LINE.search("the master plan WP-C2 row (docs/specs/WP_C2_SPEC.md)")


def test_this_file_is_ascii_and_lf():
    raw = (REPO_ROOT / _SELF).read_bytes()
    assert b"\r" not in raw
    raw.decode("ascii")
