"""RM-1400 - source comments name the symbol, not a line, and a ratchet holds it.

RM-1396 fixed seven modules that cited a doc or script by LINE. Measured
2026-11-04 over every tracked non-test .py outside ops/launcher (main session)
and agents/daemon_slayer (own symbol-cite guards): that left six modules whose
comments still pointed at a line that moved or was only ever a snapshot (the
last one was found by the ratchet itself):

- game_reader/mode_router.py said snapshot_normalizer imports it "at its own
  line 22"; the import is on line 23 now. It names the import statement.
- dashboard/routes_diag.py cited "line 20" and "ruff.toml:27"; it names the
  `diagnostics_cached` import and the F401 entry.
- tools/rm_id_registry.py cited ROADMAP.md:55 and ROADMAP.md:28; it names the
  bullet and the header note.
- tools/drift_guard.py cited docs/OVERLAY_COMPLIANCE_PLAN.md:35; it names the
  doc and quotes the sentence (the quote is the anchor).
- ops/loop/executor.py cited control/directive.md:3; it names the
  PREMISE-CHECK line.
- ops/loop/queue_loop.py cited .github/workflows/ci.yml:38-40; it names the
  concurrency block.
- dashboard/routes_build_plan.py (added S144-P-987, the last _BASELINE entry that
  was neither frozen nor a quoted pattern) cited
  tests/test_target_state_caller_p1l4.py:178; the test it means is at :182 and
  the cite had drifted, so it names ``test_live_items_path_only_wired_to_ds_preview``.

This pins (a) none of the six cites by line again, (b) each still names its
replacement, (c) a tree-wide ratchet: any other tracked non-test .py outside
the two owned areas that cites `<file>.<ext>:<n>` fails unless it is in the
shrinking ``_BASELINE`` with a reason, and a baseline entry that stops citing
fails until it is dropped.
"""
from __future__ import annotations

import re

import pytest

from tests._census_doc_counts import beyond_kept, local_counts, running_counts, stale_counts
from tests._repo_walk import REPO_ROOT, relative_posix, repo_files

FIXED = (
    "game_reader/mode_router.py",
    "dashboard/routes_diag.py",
    "tools/rm_id_registry.py",
    "tools/drift_guard.py",
    "ops/loop/executor.py",
    "ops/loop/queue_loop.py",
    "dashboard/routes_build_plan.py",
)

# (module, prose it must still carry)
NEW_PROSE = (
    ("game_reader/mode_router.py", "at module level (its"),
    ("game_reader/mode_router.py", "`from .mode_router import is_tft_mode, ...`"),
    ("dashboard/routes_diag.py", "module-level `diagnostics_cached` import"),
    ("dashboard/routes_diag.py", "F401 entry in ruff.toml"),
    ("tools/rm_id_registry.py", "One ROADMAP.md bullet carried"),
    ("tools/rm_id_registry.py", "The ROADMAP.md header note"),
    ("tools/drift_guard.py", "reported a line of ``docs/OVERLAY_COMPLIANCE_PLAN.md``"),
    ("ops/loop/executor.py", "off the PREMISE-CHECK line of control/directive.md"),
    ("ops/loop/queue_loop.py", "`concurrency:` block of `.github/workflows/ci.yml`"),
    ("dashboard/routes_build_plan.py", "``test_live_items_path_only_wired_to_ds_preview``"),
)

# (file the anchor must be IN, anchor text) - the replacement still resolves.
ANCHORS = (
    ("game_reader/snapshot_normalizer.py", "from .mode_router import is_tft_mode"),
    ("dashboard/routes_diag.py", "from dashboard._diagnostics import diagnostics_cached"),
    ("ruff.toml", '"F401"'),
    ("ROADMAP.md", "relocate verbatim to"),
    ("tools/drift_guard.py", "as of <YYYY-MM-DD>"),
    ("ops/loop/executor.py", "PREMISE-CHECK: [from-digest] LAST AUDIT"),
    (".github/workflows/ci.yml", "cancel-in-progress: true"),
    ("tests/test_target_state_caller_p1l4.py", "def test_live_items_path_only_wired_to_ds_preview"),
)

# A file cited by position: "x.py:12", "x.md:12-15", "x.js:7506+", "x.toml:27".
_LINE_CITE = re.compile(r"[\w./\\-]+\.(?:py|md|js|css|ps1|html|toml|ya?ml|json|txt):\d+")

# Out of the ratchet by scope: the main session owns the packaged app, the DS
# engine carries its own symbol-cite guards, the kit is vendored byte-for-byte.
_SCOPE_SKIP = ("ops/launcher/", "ops/fleet_kit/", "agents/daemon_slayer/")

# rel path -> why it may keep a line cite. Only shrinks.
_BASELINE = {
    "app/_game_lifecycle.py": "frozen",
    "tools/citation_audit.py": "cites are the tool's subject",
    "tools/stop_claim_gate.py": "quotes a cite as the pattern it detects",
}


def _in_scope(rel: str) -> bool:
    name = rel.rsplit("/", 1)[-1]
    if rel.startswith("tests/") or "/tests/" in rel:
        return False
    if name.startswith("test_") or name == "conftest.py":
        return False
    return not rel.startswith(_SCOPE_SKIP)


def _read(rel: str) -> str:
    return (REPO_ROOT / rel).read_bytes().decode("utf-8")


def _citers() -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for path in repo_files(REPO_ROOT, ("*.py",)):
        rel = relative_posix(path)
        if not _in_scope(rel):
            continue
        hits = _LINE_CITE.findall(path.read_text(encoding="utf-8"))
        if hits:
            out[rel] = hits
    return out


@pytest.mark.parametrize("rel", FIXED)
def test_fixed_module_cites_nothing_by_line(rel):
    hits = _LINE_CITE.findall(_read(rel))
    assert not hits, f"{rel} cites by line again: {hits} (RM-1400)"


@pytest.mark.parametrize("rel", FIXED)
def test_fixed_module_is_ascii_and_lf(rel):
    raw = (REPO_ROOT / rel).read_bytes()
    raw.decode("ascii")
    assert b"\r" not in raw


@pytest.mark.parametrize(("rel", "prose"), NEW_PROSE)
def test_module_still_names_its_replacement(rel, prose):
    assert prose in _read(rel), f"{rel} lost {prose!r}"


@pytest.mark.parametrize(("rel", "anchor"), ANCHORS)
def test_anchor_still_exists_in_its_target(rel, anchor):
    assert anchor in _read(rel), f"{rel} no longer carries {anchor!r}; re-point"


def test_walk_is_not_vacuous():
    rels = {relative_posix(p) for p in repo_files(REPO_ROOT, ("*.py",))}
    assert {"tools/drift_guard.py", "ops/loop/executor.py"} <= rels
    assert len([r for r in rels if _in_scope(r)]) > 400


def test_no_unclassified_line_cite_in_source():
    new = {r: h for r, h in _citers().items() if r not in _BASELINE}
    assert not new, (
        f"source cites a file by line: {new}. Name the symbol, heading or "
        "quoted sentence instead; a quoted pattern joins _BASELINE with a reason.")


def test_baseline_is_exact():
    citers = _citers()
    stale = sorted(r for r in _BASELINE if r not in citers)
    assert not stale, f"no longer cite by line - drop from _BASELINE: {stale}"
    missing = [r for r in _BASELINE if not (REPO_ROOT / r).is_file()]
    assert not missing, f"not tracked files: {missing}"
    assert not [r for r in _BASELINE if not _in_scope(r)]


def test_pattern_catches_the_old_forms_and_spares_the_new():
    for probe in ("ROADMAP.md:55", "ruff.toml:27", "control/directive.md:3",
                  "docs/OVERLAY_COMPLIANCE_PLAN.md:35", "main.js:7506+",
                  "routes_coach.py:214"):
        assert _LINE_CITE.search(probe), probe
    for probe in ("control/directive.md:", "the F401 entry in ruff.toml",
                  "ROADMAP.md header note", "version 1.2.3:4"):
        assert not _LINE_CITE.search(probe), probe


def test_the_docstring_restates_no_count_of_the_baseline() -> None:
    """S144-Q-194 slice 4: the docstring names ``_BASELINE`` and restates no count of it.

    The counts it keeps are dated: RM-1396's "seven modules" and the 2026-11-04 measurement's "six modules", all
    fixed (``FIXED`` lists the six) and so held by no row.
    Read through the shared detector, and through ``local_counts`` for the ratchet's own nouns (findings, hits,
    modules, rows), so any other count fails.
    """
    doc = __doc__ or ""
    assert "``_BASELINE``" in doc, "the docstring must point at the dict that holds the baseline"
    stale = beyond_kept(stale_counts(doc, qualifiers=("production", "test")), ())
    assert not stale, f"the docstring restates a count (drop it, name the dict): {stale}"
    running = running_counts(doc)
    assert not running, f"the docstring carries a running count parenthetical (drop it, name the dict): {running}"
    local = beyond_kept(
        local_counts(doc, ("findings?", "hits?", "modules?", "rows?"), ("production", "test")),
        ("seven modules", "six modules"),
    )
    assert not local, f"the docstring restates a count of findings, hits, modules or rows: {local}"
