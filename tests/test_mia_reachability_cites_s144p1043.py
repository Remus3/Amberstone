"""S144-P-1043: tests/test_mia_reachability.py names its producers by symbol.

Slice 27 of the S144-P-998 series (position cites in test files).

The ZOI MIA reachability test located the code it pins by
``core/vision_tracker.py:376-388`` (twice), ``:55-61`` (and ``vision_tracker.py:60-61``),
``core/champion_movespeed.py:229-261``, ``core/laning_cv_overrides.py:50``,
``core/league_settings.py:137-146`` and ``config/minimap_grids/sr.json:4``. Measured
against HEAD the Python cites had drifted (the enemy row is built in
``VisionTracker._compute_enemies``, the missing floor is ``MISS_THRESHOLD_S``). Each
cite names its symbol.

This guard pins the repair:

  1. no ``name.ext:NNN`` or ``line N`` position cite in the file (a regex positive
     control proves the pattern still matches the old shapes and ignores ports);
  2. the replacement prose is present;
  3. every symbol the prose names still resolves, read from the AST of the real
     source (never a text search a comment could satisfy), and the one data fact the
     prose pins to ``sr.json`` (the ``blue_base`` poly sits in the bottom-left) is
     read from the JSON;
  4. the file is ASCII and LF and still parses.

Tier-1, read-only.
"""
from __future__ import annotations

import ast
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TARGET = ROOT / "tests" / "test_mia_reachability.py"

_POSITION_CITE = re.compile(r"\b[\w./-]+\.(?:js|mjs|html|py|css|json|ps1):\d+")
_BARE_CITE = re.compile(r"[\s()]:(?!(?:2999|8\d{3})\b)\d{2,4}(?:-\d+)?\b")
_LINE_CITE = re.compile(r"\bline[- ]\d+\b")

_REPLACEMENT_PROSE = (
    "enemy track row shape: ``VisionTracker._compute_enemies`` in core/vision_tracker.py",
    "SR map extent ~14800, origin at Blue base corner: ``_sr_zone`` in core/vision_tracker.py",
    "``_SR_MAP_EXTENT``",
    "est_ms / distance_frac_per_s: core/champion_movespeed.py",
    "missing floor precedent: ``MISS_THRESHOLD_S`` in core/laning_cv_overrides.py (3.0s)",
    "``minimap_rect_payload`` in core/league_settings.py",
    "(``blue_base`` poly in config/minimap_grids/sr.json",
)

# (file, qualname): a function, method or module-level name the prose names.
_SYMBOLS = (
    ("core/vision_tracker.py", "VisionTracker._compute_enemies"),
    ("core/vision_tracker.py", "_sr_zone"),
    ("core/champion_movespeed.py", "_SR_MAP_EXTENT"),
    ("core/champion_movespeed.py", "est_ms"),
    ("core/champion_movespeed.py", "distance_frac_per_s"),
    ("core/laning_cv_overrides.py", "MISS_THRESHOLD_S"),
    ("core/league_settings.py", "minimap_rect_payload"),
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


def _body_of(rel: str, qualname: str, root: Path = ROOT):
    """Return (the node list that binds the leaf, the leaf name) or (None, leaf)."""
    tree = ast.parse((root / rel).read_text(encoding="utf-8"))
    body = tree.body
    *owners, leaf = qualname.split(".")
    for owner in owners:
        scope = [n for n in body if isinstance(n, ast.ClassDef) and n.name == owner]
        if not scope:
            return None, leaf
        body = scope[0].body
    return body, leaf


def _resolves(rel: str, qualname: str, root: Path = ROOT) -> bool:
    body, leaf = _body_of(rel, qualname, root)
    return body is not None and any(_binds(n, leaf) for n in body)


def _flat(text: str) -> str:
    """Fold whitespace so prose may wrap across docstring lines."""
    return re.sub(r"\s+", " ", text)


def _cites(text: str) -> list[str]:
    return (_POSITION_CITE.findall(text) + _BARE_CITE.findall(text)
            + _LINE_CITE.findall(text))


def test_target_carries_no_position_cite():
    found = _cites(_text(TARGET))
    assert not found, f"position cites came back in {TARGET.name}: {found}"


def test_position_cite_patterns_match_the_old_shapes():
    """Positive control: the patterns must catch every shape that was there."""
    for old in (
        "  - enemy track row shape: core/vision_tracker.py:376-388",
        "origin at Blue base corner: core/vision_tracker.py:55-61",
        "  - missing floor precedent: core/laning_cv_overrides.py:50 (3.0s)",
        "    config/minimap_grids/sr.json:4 (blue_base poly y in [0.82, 1.0])",
        "bottom-LEFT of the minimap crop (sr.json:4) -> small cx",
        "LOW z in map units (vision_tracker.py:60-61) but",
    ):
        assert _cites(old), old
    for fine in ("the :8889 relay", "whenever :2999 is down",
                 "real GETs to :8889/latest-lcu", "x.py::test", "02:54 to 20:44",
                 "INTERVAL = 1.0s", "a :8860 restart"):
        assert not _cites(fine), fine


def test_replacement_prose_present():
    flat = _flat(_text(TARGET))
    missing = [s for s in _REPLACEMENT_PROSE if _flat(s) not in flat]
    assert not missing, f"replacement prose lost in {TARGET.name}: {missing}"


def test_every_named_symbol_resolves_in_its_file():
    bad = [(r, n) for r, n in _SYMBOLS if not _resolves(r, n)]
    assert not bad, f"symbols the target names no longer resolve: {bad}"


def test_every_symbol_is_actually_named_by_the_target():
    """The table must not list a name the target does not name (no dead rows)."""
    text = _text(TARGET)
    unnamed = [n for _r, n in _SYMBOLS if n.rsplit(".", 1)[-1] not in text]
    assert not unnamed, f"table rows the target never names: {unnamed}"


def test_sr_grid_blue_base_poly_is_bottom_left():
    """The prose pins 'blue base bottom-LEFT, y in [0.82, 1.0]' to sr.json."""
    grid = json.loads((ROOT / "config" / "minimap_grids" / "sr.json").read_text(
        encoding="utf-8"))
    base = next(d for d in grid["districts"] if d["id"] == "blue_base")
    xs = [p[0] for p in base["poly"]]
    ys = [p[1] for p in base["poly"]]
    assert min(xs) == 0.0 and max(xs) < 0.5
    assert min(ys) == 0.82 and max(ys) == 1.0


def test_minimap_rect_payload_carries_flip():
    """The prose says the minimap_rect payload carries "flip"; read the AST."""
    body, leaf = _body_of("core/league_settings.py", "minimap_rect_payload")
    fn = next(n for n in body if isinstance(n, _FUNCS) and n.name == leaf)
    keys = {k.value for n in ast.walk(fn) if isinstance(n, ast.Dict)
            for k in n.keys if isinstance(k, ast.Constant)}
    assert "flip" in keys


def test_symbol_resolver_rejects_a_missing_name():
    """Positive control: the resolver is not vacuously true."""
    assert _resolves("core/champion_movespeed.py", "est_ms")
    assert _resolves("core/vision_tracker.py", "VisionTracker._compute_enemies")
    assert not _resolves("core/champion_movespeed.py", "no_such_fn")
    assert not _resolves("core/vision_tracker.py", "NoSuchClass._compute_enemies")
    assert not _resolves("core/vision_tracker.py", "VisionTracker.no_such")


def test_target_is_ascii_lf_and_parses():
    raw = TARGET.read_bytes()
    raw.decode("ascii")
    assert b"\r" not in raw
    ast.parse(raw.decode("ascii"))
