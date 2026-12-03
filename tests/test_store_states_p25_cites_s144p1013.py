"""S144-P-1013: the two P2-5 store-state tests name their symbols, not a line snapshot.

Slice 11 of the S144-P-998 series (position cites in test files).

tests/test_store_states_json_p25.py and tests/test_store_states_sqlite_p25.py each carried
a "Symbols used (file:line at time of writing)" docstring block: 45 ``:NNN`` positions in
core/polled_json.py, core/cost_tracker.py, core/augment_external_source.py, core/match_db.py,
core/augment_recommender.py, core/draft_elo_db.py, core/patch_impact.py and
scripts/rewind_scraper.py. Every one had drifted, and one named a symbol that is gone
(``_lcu_row_count`` in core/augment_recommender.py, which nothing in the test used). The
block is now a symbol list, and the one inline ``(:148 doc)`` cite names the docstring.

This guard pins the repair:

  1. no ``name.ext:NNN`` and no space-led ``:NNN`` position cite in either file (a regex
     positive control proves the patterns still match the old shapes);
  2. the replacement prose is present, and the gone ``_lcu_row_count`` stays gone;
  3. every named symbol still resolves in its file, read from the AST of the real source
     (never a text search a comment could satisfy), with a positive control on the
     resolver; a dotted name (``CostTracker.record_call``) must sit in that class body;
  4. both files are ASCII and LF and still parse.

Tier-1, read-only.
"""
from __future__ import annotations

import ast
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
JSON_TEST = ROOT / "tests" / "test_store_states_json_p25.py"
SQLITE_TEST = ROOT / "tests" / "test_store_states_sqlite_p25.py"
TARGETS = (JSON_TEST, SQLITE_TEST)

_POSITION_CITE = re.compile(r"\b[\w./-]+\.(?:js|mjs|html|py|css|json|ps1):\d+")
_BARE_CITE = re.compile(r"\s:\d{2,4}(?:-\d+)?\b")

_REPLACEMENT_PROSE = {
    JSON_TEST: (
        "Symbols used (named by symbol; a line number rots, the name does not):",
        "(the read_json_dict docstring)",
    ),
    SQLITE_TEST: (
        "Symbols used (named by symbol; a line number rots, the name does not):",
    ),
}

# (file, name): name is a module-level def / class / binding, or ``Class.member`` for a
# method or a dataclass field that must sit inside that class body.
_SYMBOLS = (
    ("core/polled_json.py", "atomic_write_json"),
    ("core/polled_json.py", "read_json_dict"),
    ("core/cost_tracker.py", "_COACH_CFG"),
    ("core/cost_tracker.py", "_RC_CFG"),
    ("core/cost_tracker.py", "_today_str"),
    ("core/cost_tracker.py", "_empty_ledger"),
    ("core/cost_tracker.py", "_read_config"),
    ("core/cost_tracker.py", "CostTracker"),
    ("core/cost_tracker.py", "CostTracker.record_call"),
    ("core/cost_tracker.py", "CostTracker.daily_spend"),
    ("core/cost_tracker.py", "CostTracker.allow_call"),
    ("core/cost_tracker.py", "CostTracker.banner_state"),
    ("core/cost_tracker.py", "CostTracker.coach_disabled"),
    ("core/cost_tracker.py", "CostTracker.set_coach_disabled"),
    ("core/cost_tracker.py", "CostTracker.note_match_boundary"),
    ("core/cost_tracker.py", "CostTracker.recent_match_avg"),
    ("core/augment_external_source.py", "_DS_DATA_DIR"),
    ("core/augment_external_source.py", "AugmentPriorTable.has_data"),
    ("core/augment_external_source.py", "AugmentPriorTable.count"),
    ("core/augment_external_source.py", "AugmentMetaTable.count"),
    ("core/augment_external_source.py", "_current_patch"),
    ("core/augment_external_source.py", "_http_get"),
    ("core/augment_external_source.py", "_http_get_json"),
    ("core/augment_external_source.py", "_normalize"),
    ("core/augment_external_source.py", "refresh_cache"),
    ("core/augment_external_source.py", "_load_degraded"),
    ("core/augment_external_source.py", "_build_meta"),
    ("core/augment_external_source.py", "_load_degraded_meta"),
    ("core/augment_external_source.py", "refresh_meta_cache"),
    ("core/augment_external_source.py", "reset_cache"),
    ("core/match_db.py", "_SCHEMA"),
    ("core/match_db.py", "MatchDB"),
    ("core/match_db.py", "MatchDB.save_match"),
    ("core/match_db.py", "MatchDB.get_recent"),
    ("core/match_db.py", "MatchDB.get_tft_streak"),
    ("core/match_db.py", "MatchDB.get_mode_stats"),
    ("core/match_db.py", "MatchDB.close"),
    ("core/augment_recommender.py", "_scan_own_history_checked"),
    ("core/augment_recommender.py", "load_own_history"),
    ("core/augment_recommender.py", "OwnHistory"),
    ("core/augment_recommender.py", "OwnHistory.n_matches"),
    ("core/augment_recommender.py", "OwnHistory.games"),
    ("core/augment_recommender.py", "reset_cache"),
    ("core/draft_elo_db.py", "_resolve_db_path"),
    ("core/draft_elo_db.py", "open_ro"),
    ("core/draft_elo_db.py", "solo_winrate"),
    ("core/draft_elo_db.py", "pair_winrate"),
    ("core/patch_impact.py", "_REWIND_DB"),
    ("core/patch_impact.py", "_open_ro"),
    ("core/patch_impact.py", "_played_champions"),
    ("core/patch_impact.py", "compute_patch_impact"),
    ("core/patch_impact.py", "_empty"),
    ("scripts/rewind_scraper.py", "SCHEMA"),
)

_FUNCS = (ast.FunctionDef, ast.AsyncFunctionDef)


def _text(path: Path) -> str:
    return path.read_bytes().decode("ascii")


def _binds(node: ast.AST, name: str) -> bool:
    if isinstance(node, (*_FUNCS, ast.ClassDef)) and node.name == name:
        return True
    if isinstance(node, ast.AnnAssign):
        return isinstance(node.target, ast.Name) and node.target.id == name
    if isinstance(node, ast.Assign):
        return any(isinstance(t, ast.Name) and t.id == name for t in node.targets)
    if isinstance(node, (ast.Import, ast.ImportFrom)):
        return any((a.asname or a.name) == name for a in node.names)
    return False


def _resolves(rel: str, name: str, root: Path = ROOT) -> bool:
    """True when ``name`` is bound at module level, or in the named class body."""
    tree = ast.parse((root / rel).read_text(encoding="utf-8"))
    body = tree.body
    if "." in name:
        cls, member = name.split(".", 1)
        owner = next((n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == cls), None)
        if owner is None:
            return False
        body, name = owner.body, member
    return any(_binds(n, name) for n in body)


def test_targets_carry_no_position_cite():
    for path in TARGETS:
        text = _text(path)
        found = _POSITION_CITE.findall(text) + _BARE_CITE.findall(text)
        assert not found, f"position cites came back in {path.name}: {found}"


def test_position_cite_patterns_match_the_old_shapes():
    """Positive control: the patterns must have caught every shape that was there."""
    for old in (
        "  core/polled_json.py:113 atomic_write_json, :148 read_json_dict,",
        "    :187 _empty_ledger, :201 _read_config, :209 CostTracker, :241 record_call,",
        "    :91 solo_winrate, :122 pair_winrate",
        "  scripts/rewind_scraper.py:104 SCHEMA (the production rewind_history.db DDL)",
    ):
        assert _POSITION_CITE.search(old) or _BARE_CITE.search(old), old
    assert _BARE_CITE.search("a map of :148 doc")
    for fine in ("core/polled_json.py: atomic_write_json, read_json_dict",
                 "(the read_json_dict docstring)", "x.py::test", "02:54 to 20:44"):
        assert not _POSITION_CITE.search(fine), fine
        assert not _BARE_CITE.search(fine), fine


def test_replacement_prose_present_and_the_gone_symbol_stays_gone():
    for path, needles in _REPLACEMENT_PROSE.items():
        text = _text(path)
        missing = [s for s in needles if s not in text]
        assert not missing, f"replacement prose lost in {path.name}: {missing}"
    assert "_lcu_row_count" not in _text(SQLITE_TEST)
    assert not _resolves("core/augment_recommender.py", "_lcu_row_count")


def test_every_named_symbol_resolves_in_its_file():
    assert len(_SYMBOLS) == 53
    bad = [s for s in _SYMBOLS if not _resolves(*s)]
    assert not bad, f"symbols the docstrings name no longer resolve: {bad}"


def test_symbol_resolver_rejects_a_missing_name():
    """Positive control: the resolver is not vacuously true."""
    assert _resolves("core/cost_tracker.py", "CostTracker.record_call")
    assert not _resolves("core/cost_tracker.py", "record_call")  # a method is not module level
    assert not _resolves("core/cost_tracker.py", "CostTracker.no_such")
    assert not _resolves("core/cost_tracker.py", "NoSuch.record_call")
    assert not _resolves("core/cost_tracker.py", "_NO_SUCH")
    assert not _resolves("core/match_db.py", "CostTracker")


def test_targets_are_ascii_lf_and_parse():
    for path in TARGETS:
        raw = path.read_bytes()
        raw.decode("ascii")
        assert b"\r" not in raw
        ast.parse(raw.decode("ascii"))
