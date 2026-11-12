"""S144-Q-234 (S144-R-34 (e)): one shared DS patch fallback resolver.

Before this slice, nine sites fell back to a hard-coded patch literal
(``"16.11.1"`` / ``"16.12.1"``) when ``data/daemon_slayer/current.txt`` was
missing or empty, six to eleven patches behind the live one, and RM-716
(prune old DS patch folders) would turn each of those fallbacks into a read of
a deleted directory. ``core/ds_patch_resolver.py`` now answers the fallback
once: the newest numeric patch directory under the DS data root (the
``core/pickban_targets._newest_table_patch`` pattern), and only a checkout
with NO numeric patch directory reaches its one last-resort constant.

What this file pins:

* the resolver itself (numeric order, non-patch names and files skipped, the
  ``require=`` file filter, an unreadable root, the last resort);
* each migrated site, driven with ``current.txt`` missing (or empty) against a
  temp DS root, answers the newest patch directory, not a literal;
* a guard over every tracked non-test ``*.py`` (``tests/_repo_walk``) that no
  patch-shaped string literal sits in a fallback position outside the
  resolver, with a named allowlist that is itself checked for staleness, and a
  positive control proving the scan's predicate fires on each shape.

Out of scope, as the filed row says: the hard-pinned DATA PATHS in
``core/item_wpa.py``, ``core/rune_wpa.py``, ``core/summoner_spell_wpa.py`` and
``core/vision_region_atlas.py`` (a ``Path / "16.11.1" / ...`` operand is not a
fallback position, so the scan does not read it).
"""
from __future__ import annotations

import ast
import importlib
import re
from pathlib import Path
from unittest import mock

import pytest

from tests import _repo_walk

_ROOT = Path(__file__).resolve().parent.parent

_RESOLVER_REL = "core/ds_patch_resolver.py"

# The migrated sites (repo-relative), each of which must import the resolver.
_SITES = (
    "core/build_order_precompute.py",
    "core/laning_scenario_precompute.py",
    "core/pickban_targets.py",
    "tools/daemon_slayer_build_orders_generate.py",
    "tools/daemon_slayer_pickban_targets_generate.py",
    "tools/champion_loadout_cleanup_pollution_item213.py",
    "tools/champion_loadout_invariants.py",
)

# Fallback-position patch literals that are NOT this row's class, by
# (path, shape, literal). Each entry must still be found (stale check below).
_ALLOWED = {
    # The lolmath DS sweep was measured at 16.12.1; these audit probes default
    # to that patch on purpose so a re-run reproduces the recorded measurement
    # (an argv / parameter override exists). A pinned measurement, not a
    # current.txt fallback.
    ("ops/audit/lolmath_ds_sweep/g2_remeasure_probe.py", "IFEXP", "16.12.1"): 1,
    ("ops/audit/lolmath_ds_sweep/g7_comp_harness.py", "DEFAULT", "16.12.1"): 1,
    ("ops/audit/lolmath_ds_sweep/g7_comp_harness.py", "IFEXP", "16.12.1"): 1,
    # BLOCKED, not accepted: the ninth filed site. lane/repo holds an unlanded
    # edit of this exact line (S144-P-757, the N812 import rename), so the
    # queue lane leaves it for the merger: after lane/repo lands, replace the
    # `or "16.12.1"` with `or fallback_patch()` (from core.ds_patch_resolver)
    # and delete this entry. The stale check fails until the entry goes.
    ("tools/ds_cross_eval/run_all.py", "OR", "16.12.1"): 1,
}

_PATCH_LITERAL = re.compile(r"\d{1,3}\.\d{1,3}\.\d{1,3}")

# The temp tree's newest patch: a value the real data/daemon_slayer cannot
# hold, so a site that ignored its own (patched) DS root and read the real one
# answers something else and fails.
_NEWEST = "99.98.1"


def _resolver():
    """Import the resolver inside each test, so a missing module reds the
    test that needs it rather than erroring the whole file at collection."""
    return importlib.import_module("core.ds_patch_resolver")


def _make_ds_root(tmp_path: Path, *, current: str | None = None) -> Path:
    """A temp DS root: numeric patch dirs out of lexicographic order, plus
    names that must never win (a non-patch dir, a patch-named FILE, a
    four-part name)."""
    root = tmp_path / "daemon_slayer"
    for name in ("16.9.1", "16.10.1", _NEWEST, "16.3.1"):
        (root / name).mkdir(parents=True)
    (root / "build_orders").mkdir()
    (root / "laning_scenarios").mkdir()
    (root / "99.99.1").write_text("not a directory", encoding="utf-8")
    (root / "99.99.1.7").mkdir()
    if current is not None:
        (root / "current.txt").write_text(current, encoding="utf-8")
    return root


# --------------------------------------------------------------------------- #
# The resolver
# --------------------------------------------------------------------------- #
def test_newest_patch_is_numeric_order_and_skips_non_patch_names(tmp_path):
    root = _make_ds_root(tmp_path)
    assert _resolver().newest_patch(root) == _NEWEST


def test_newest_patch_require_filters_on_a_file_in_the_patch_dir(tmp_path):
    root = _make_ds_root(tmp_path)
    (root / "16.10.1" / "pickban_targets.json").write_text("{}", encoding="utf-8")
    (root / "16.9.1" / "pickban_targets.json").write_text("{}", encoding="utf-8")
    assert _resolver().newest_patch(root, require="pickban_targets.json") == "16.10.1"


def test_newest_patch_is_none_for_a_missing_or_patchless_root(tmp_path):
    r = _resolver()
    assert r.newest_patch(tmp_path / "absent") is None
    empty = tmp_path / "empty"
    (empty / "build_orders").mkdir(parents=True)
    assert r.newest_patch(empty) is None


def test_fallback_patch_is_newest_dir_then_the_one_last_resort(tmp_path):
    r = _resolver()
    assert r.fallback_patch(_make_ds_root(tmp_path)) == _NEWEST
    assert r.fallback_patch(tmp_path / "absent") == r.LAST_RESORT_PATCH
    assert _PATCH_LITERAL.fullmatch(r.LAST_RESORT_PATCH)


def test_default_root_is_the_repo_ds_data_dir():
    r = _resolver()
    assert r.DS_DATA_DIR == _ROOT / "data" / "daemon_slayer"
    with mock.patch.object(r, "DS_DATA_DIR", Path("/no/such/ds/root")):
        assert r.newest_patch() is None


# --------------------------------------------------------------------------- #
# Each migrated site answers the newest patch dir when current.txt is unusable
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("modname", [
    "core.build_order_precompute",
    "core.laning_scenario_precompute",
    "tools.daemon_slayer_build_orders_generate",
    "tools.daemon_slayer_pickban_targets_generate",
])
@pytest.mark.parametrize("current", [None, "", "  \n"])
def test_resolve_patch_falls_back_to_the_newest_patch_dir(tmp_path, modname, current):
    mod = importlib.import_module(modname)
    root = _make_ds_root(tmp_path, current=current)
    with mock.patch.object(mod, "_DS_DIR", root), \
            mock.patch.object(mod, "_CURRENT_TXT", root / "current.txt"):
        assert mod.resolve_patch() == _NEWEST


@pytest.mark.parametrize("modname", [
    "core.build_order_precompute",
    "core.laning_scenario_precompute",
    "tools.daemon_slayer_build_orders_generate",
    "tools.daemon_slayer_pickban_targets_generate",
])
def test_resolve_patch_still_prefers_current_txt(tmp_path, modname):
    mod = importlib.import_module(modname)
    root = _make_ds_root(tmp_path, current="16.10.1\n")
    with mock.patch.object(mod, "_DS_DIR", root), \
            mock.patch.object(mod, "_CURRENT_TXT", root / "current.txt"):
        assert mod.resolve_patch() == "16.10.1"


def test_pickban_targets_falls_back_to_newest_dir_when_no_table_exists(tmp_path):
    mod = importlib.import_module("core.pickban_targets")
    root = _make_ds_root(tmp_path)
    with mock.patch.object(mod, "_DS_DIR", root), \
            mock.patch.object(mod, "_CURRENT_TXT", root / "current.txt"):
        assert mod._resolve_patch() == _NEWEST
        (root / "16.10.1" / mod._DB_NAME).write_text("{}", encoding="utf-8")
        assert mod._resolve_patch() == "16.10.1"


@pytest.mark.parametrize("current", [None, ""])
def test_loadout_invariants_current_patch_falls_back(tmp_path, current):
    mod = importlib.import_module("tools.champion_loadout_invariants")
    root = _make_ds_root(tmp_path, current=current)
    with mock.patch.object(mod, "_DS_DATA_DIR", root):
        assert mod._current_patch() == _NEWEST


@pytest.mark.parametrize("current", [None, "", "16.10.1\n"])
def test_item213_cleanup_reads_its_patch_through_the_resolver(tmp_path, current):
    mod = importlib.import_module("tools.champion_loadout_cleanup_pollution_item213")
    root = _make_ds_root(tmp_path, current=current)
    expected = "16.10.1" if current and current.strip() else _NEWEST
    assert mod._read_current_patch(root) == expected


@pytest.mark.parametrize("rel", _SITES)
def test_every_migrated_site_imports_the_resolver(rel):
    tree = ast.parse((_ROOT / rel).read_text(encoding="utf-8"))
    imported = False
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            if node.module == "core.ds_patch_resolver":
                imported = True
            if node.module == "core" and any(
                a.name == "ds_patch_resolver" for a in node.names
            ):
                imported = True
    assert imported, f"{rel} does not import core.ds_patch_resolver"


# --------------------------------------------------------------------------- #
# Guard: no patch literal in a fallback position outside the resolver
# --------------------------------------------------------------------------- #
def _is_patch_literal(node: ast.AST) -> bool:
    return (
        isinstance(node, ast.Constant)
        and isinstance(node.value, str)
        and _PATCH_LITERAL.fullmatch(node.value) is not None
    )


def _fallback_literals(source: str) -> list[tuple[str, str, int]]:
    """(shape, literal, line) for every patch literal in a fallback position.

    Shapes: ASSIGN (the value bound to a name containing "fallback"), OR (any
    operand after the first of an ``or``), RET (a returned value), IFEXP
    (either branch of a conditional expression) and DEFAULT (a parameter
    default). A ``Path / "16.11.1"`` operand, a dict value, a docstring and a
    comment are not fallback positions.
    """
    out: list[tuple[str, str, int]] = []
    for node in ast.walk(ast.parse(source)):
        shape = None
        values: list[ast.AST] = []
        if isinstance(node, (ast.Assign, ast.AnnAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            names = [t.id for t in targets if isinstance(t, ast.Name)]
            names += [t.attr for t in targets if isinstance(t, ast.Attribute)]
            if node.value is not None and any("fallback" in n.lower() for n in names):
                shape, values = "ASSIGN", [node.value]
        elif isinstance(node, ast.BoolOp) and isinstance(node.op, ast.Or):
            shape, values = "OR", list(node.values[1:])
        elif isinstance(node, ast.Return) and node.value is not None:
            shape, values = "RET", [node.value]
        elif isinstance(node, ast.IfExp):
            shape, values = "IFEXP", [node.body, node.orelse]
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
            shape = "DEFAULT"
            values = list(node.args.defaults) + [
                d for d in node.args.kw_defaults if d is not None
            ]
        for value in values:
            if _is_patch_literal(value):
                out.append((shape, value.value, value.lineno))
    return out


def _is_test_path(rel: str) -> bool:
    parts = rel.split("/")
    name = parts[-1]
    return (
        "tests" in parts
        or name.startswith("test_")
        or name == "conftest.py"
    )


def _scan_tree() -> dict[tuple[str, str, str], list[int]]:
    found: dict[tuple[str, str, str], list[int]] = {}
    for path in _repo_walk.iter_repo_files(_repo_walk.REPO_ROOT, ("*.py",)):
        rel = _repo_walk.relative_posix(path)
        if _is_test_path(rel) or rel == _RESOLVER_REL:
            continue
        for shape, literal, line in _fallback_literals(path.read_text(encoding="utf-8")):
            found.setdefault((rel, shape, literal), []).append(line)
    return found


def test_scan_predicate_fires_on_every_fallback_shape():
    src = (
        '_FALLBACK_PATCH = "16.11.1"\n'
        'x = read() or "16.12.1"\n'
        'def f():\n    return "16.13.1"\n'
        'y = a if b else "16.14.1"\n'
        'def g(p="16.15.1"):\n    pass\n'
    )
    shapes = sorted(s for s, _, _ in _fallback_literals(src))
    assert shapes == ["ASSIGN", "DEFAULT", "IFEXP", "OR", "RET"]


def test_scan_predicate_ignores_data_paths_docs_and_maps():
    src = (
        '"""Doc naming 16.11.1 and "16.12.1"."""\n'
        '# _FALLBACK_PATCH = "16.11.1"\n'
        'P = ROOT / "16.11.1" / "items.json"\n'
        'M = {"16.21.1": 1}\n'
        'PATCH = "16.13.1"\n'
        'v = read() or "default"\n'
    )
    assert _fallback_literals(src) == []


def test_no_patch_fallback_literal_outside_the_resolver():
    _repo_walk.self_check()
    found = _scan_tree()
    offenders = {
        key: lines for key, lines in found.items()
        if len(lines) > _ALLOWED.get(key, 0)
    }
    assert not offenders, (
        "patch-shaped literal in a fallback position outside "
        f"{_RESOLVER_REL}; fall back through core.ds_patch_resolver."
        f"fallback_patch(...) instead: {offenders}"
    )


def test_allowlist_has_no_stale_entry():
    found = _scan_tree()
    stale = {
        key: count for key, count in _ALLOWED.items()
        if len(found.get(key, [])) != count
    }
    assert not stale, (
        f"allowlist entries no longer match the tree, delete or re-count them: {stale}"
    )


def test_the_resolver_holds_the_only_last_resort_literal():
    src = (_ROOT / _RESOLVER_REL).read_text(encoding="utf-8")
    literals = [
        n.value for n in ast.walk(ast.parse(src))
        if _is_patch_literal(n)
    ]
    assert len(literals) == 1, literals
