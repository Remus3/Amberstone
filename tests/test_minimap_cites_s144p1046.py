"""S144-P-1046: the district / minimap test files name their producers by symbol.

Slice 30 of the S144-P-998 series (position cites in test files).

``tests/test_district_fusion.py``, ``tests/test_minimap_identity.py`` and
``tests/test_minimap_presence.py`` located the code their fixtures mirror by
``dashboard/_liveclient.py:97``, ``:176-185``, ``:230-241``, ``:246-257`` and
``:265-301``, ``core/event_callouts.py:104`` and ``:441-454``,
``core/mode_capabilities.py:80-95``, ``core/minimap_blob_detect.py:109-115``,
``:155``, ``:173`` and ``:269``, ``core/liveclient_cache.py:224`` and ``:40-56``,
``core/vision_tracker.py:307``, ``core/zoi_influence.py:263`` and
``core/minimap_districts.py:155-194``, ``:225`` and ``:312``. Measured against HEAD
every one had drifted. Each cite now names its symbol.

This guard pins the repair:

  1. no ``name.ext:NNN`` position cite in any of the three files (a regex positive
     control proves the pattern still matches the old shapes and ignores ports and
     clock times);
  2. the replacement prose is present;
  3. every symbol the prose names still resolves, read from the AST of the real
     source (never a text search a comment could satisfy);
  4. each file is ASCII and LF and still parses.

Tier-1, read-only.
"""
from __future__ import annotations

import ast
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TARGETS = (
    ROOT / "tests" / "test_district_fusion.py",
    ROOT / "tests" / "test_minimap_identity.py",
    ROOT / "tests" / "test_minimap_presence.py",
)

_POSITION_CITE = re.compile(r"\b[\w./-]+\.(?:js|mjs|html|py|css|json|ps1):\d+")
_BARE_CITE = re.compile(r"[\s()]:(?!(?:2999|8\d{3})\b)\d{2,4}(?:-\d+)?\b")
_LINE_CITE = re.compile(r"\bline[- ]\d+\b")

# (target file name, prose that must be present once whitespace is folded).
_REPLACEMENT_PROSE = (
    ("test_district_fusion.py", 'lc["game_time_s"] in liveclient_summary (dashboard/_liveclient.py)'),
    ("test_district_fusion.py", 'lc["inhib_events"] [{down_at_s, name}] in liveclient_summary'),
    ("test_district_fusion.py", 'lc["turret_events"] [{down_at_s, name}] in liveclient_summary'),
    ("test_district_fusion.py", 'lc["objective_events"] in liveclient_summary'),
    ("test_district_fusion.py", "_INHIB_LANE_BY_TOKEN and _inhib_lane in core/event_callouts.py"),
    ("test_district_fusion.py", "read by _structure_lane in core/district_fusion.py"),
    ("test_district_fusion.py", "has_capability in core/mode_capabilities.py"),
    ("test_minimap_identity.py", "current_minimap_dots(minimap_rect, ttl_s) in core/minimap_blob_detect.py"),
    ("test_minimap_identity.py", "_dots_cache in core/minimap_blob_detect.py"),
    ("test_minimap_identity.py", "_scaled_size_bounds(crop_w) in core/minimap_blob_detect.py"),
    ("test_minimap_identity.py", "Snapshot(data=...) in core/liveclient_cache.py"),
    ("test_minimap_identity.py", "VisionTracker._compute_enemies in core/vision_tracker.py"),
    ("test_minimap_presence.py", "detect_team_dots in core/minimap_blob_detect.py"),
    ("test_minimap_presence.py", "compute_zoi in core/zoi_influence.py"),
    ("test_minimap_presence.py", "_cells_from_hint in core/minimap_districts.py"),
)

# (file, dotted qualname): a function, method or module-level name the prose names.
_SYMBOLS = (
    ("dashboard/_liveclient.py", "liveclient_summary"),
    ("core/event_callouts.py", "_INHIB_LANE_BY_TOKEN"),
    ("core/event_callouts.py", "_inhib_lane"),
    ("core/district_fusion.py", "_structure_lane"),
    ("core/mode_capabilities.py", "has_capability"),
    ("core/minimap_blob_detect.py", "current_minimap_dots"),
    ("core/minimap_blob_detect.py", "_dots_cache"),
    ("core/minimap_blob_detect.py", "_scaled_size_bounds"),
    ("core/minimap_blob_detect.py", "detect_team_dots"),
    ("core/liveclient_cache.py", "Snapshot"),
    ("core/liveclient_cache.py", "get"),
    ("core/vision_tracker.py", "VisionTracker._compute_enemies"),
    ("core/zoi_influence.py", "compute_zoi"),
    ("core/minimap_districts.py", "_cells_from_hint"),
    ("core/minimap_districts.py", "district_of"),
    ("core/minimap_districts.py", "load_grid"),
)

_FUNCS = (ast.FunctionDef, ast.AsyncFunctionDef)


def _text(path: Path) -> str:
    return path.read_bytes().decode("ascii")


def _binds(node: ast.AST, name: str) -> bool:
    if isinstance(node, (*_FUNCS, ast.ClassDef)):
        return node.name == name
    if isinstance(node, ast.AnnAssign):
        return isinstance(node.target, ast.Name) and node.target.id == name
    if isinstance(node, ast.Assign):
        return any(isinstance(t, ast.Name) and t.id == name for t in node.targets)
    return False


def _resolves(rel: str, qualname: str, root: Path = ROOT) -> bool:
    """Walk the dotted qualname down the AST bodies (class -> method)."""
    body = ast.parse((root / rel).read_text(encoding="utf-8")).body
    parts = qualname.split(".")
    for i, part in enumerate(parts):
        hit = next((n for n in body if _binds(n, part)), None)
        if hit is None:
            return False
        if i < len(parts) - 1:
            if not isinstance(hit, ast.ClassDef):
                return False
            body = hit.body
    return True


def _flat(text: str) -> str:
    """Fold whitespace so prose may wrap across docstring lines."""
    return re.sub(r"\s+", " ", text)


def _cites(text: str) -> list[str]:
    return (_POSITION_CITE.findall(text) + _BARE_CITE.findall(text)
            + _LINE_CITE.findall(text))


def test_targets_carry_no_position_cite():
    for target in TARGETS:
        found = _cites(_text(target))
        assert not found, f"position cites came back in {target.name}: {found}"


def test_position_cite_patterns_match_the_old_shapes():
    """Positive control: the patterns must catch every shape that was there."""
    for old in (
        "- dashboard/_liveclient.py:97 lc[\"game_time_s\"]",
        "- dashboard/_liveclient.py:176-185 lc[\"players\"] rows",
        "core/event_callouts.py:104 lane tokens L/C/R -> top/mid/bot; :441-454",
        "- core/mode_capabilities.py:80-95 has_capability fail-CLOSED",
        "  - core/minimap_blob_detect.py:269 current_minimap_dots(minimap_rect)",
        "  - core/liveclient_cache.py:224 get() -> Snapshot; :40-56 Snapshot(data=",
        "(core/vision_tracker.py:307) - all variants",
        "core/minimap_districts.py:155-194",
        "district_of TOTAL lookup: core/minimap_districts.py:312",
    ):
        assert _cites(old), old
    for fine in ("the :8889 relay", "whenever :2999 is down",
                 "real GETs to :8889/latest-lcu", "x.py::test", "02:54 to 20:44",
                 "INTERVAL = 1.0s", "a :8860 restart"):
        assert not _cites(fine), fine


def test_replacement_prose_present():
    flats = {t.name: _flat(_text(t)) for t in TARGETS}
    missing = [(n, s) for n, s in _REPLACEMENT_PROSE if _flat(s) not in flats[n]]
    assert not missing, f"replacement prose lost: {missing}"


def test_every_named_symbol_resolves_in_its_file():
    bad = [(r, n) for r, n in _SYMBOLS if not _resolves(r, n)]
    assert not bad, f"symbols the targets name no longer resolve: {bad}"


def test_every_symbol_is_actually_named_by_a_target():
    """The table must not list a name no target names (no dead rows). A method
    row is matched on the last qualname part."""
    text = "\n".join(_text(t) for t in TARGETS)
    unnamed = [q for _r, q in _SYMBOLS if q.rsplit(".", 1)[-1] not in text]
    assert not unnamed, f"table rows the targets never name: {unnamed}"


def test_symbol_resolver_rejects_a_missing_name():
    """Positive control: the resolver is not vacuously true, and a method is
    only found under its own class."""
    assert _resolves("core/vision_tracker.py", "VisionTracker._compute_enemies")
    assert not _resolves("core/vision_tracker.py", "VisionTracker.no_such_method")
    assert not _resolves("core/vision_tracker.py", "NoSuchClass._compute_enemies")
    assert not _resolves("core/vision_tracker.py", "_compute_enemies")
    assert not _resolves("core/minimap_districts.py", "no_such_fn")


def test_targets_are_ascii_lf_and_parse():
    for target in TARGETS:
        raw = target.read_bytes()
        raw.decode("ascii")
        assert b"\r" not in raw
        ast.parse(raw.decode("ascii"))
