"""S144-P-1173 - data/item_exclusions.json ``_meta`` documents the table the way item_advisor reads it.

The table's ``_meta`` block is the only prose that says what the groups mean. Measured on HEAD before this fix, three
of its claims did not match the code:

- ``categories`` was keyed ``hard_riot_rules`` / ``functional_overlap``, while every group carries ``kind`` ``hard``
  or ``functional``: no group used a key the block defined.
- ``purpose`` said the groups are "Used by item_advisor.is_redundant() and the SR build renderer". No renderer reads
  the file: ``item_advisor._load_exclusions`` is its only reader and ``is_redundant`` its only consumer, called from
  ``item_advisor.resolve_build`` (the path cleaner) and ``dashboard._liveclient.liveclient_summary`` (the SR
  next-items view).
- ``purpose`` said "Owning any item in a group makes the others redundant", but ``is_redundant`` spares a candidate
  whose recipe (item_advisor's own ``ITEMS`` table) holds the owned item, and in an ``upgrade_chain`` group a
  candidate listed after the owned item; ``upgrade_chain`` itself (13 groups) was documented nowhere.

The guard reads the callers of ``is_redundant`` from the tracked tree with ``ast`` (anchored: two callers) and fails
when the block names a kind no group uses or misses one a group uses, leaves a group field undocumented, or omits a
caller. ``test_head_meta_is_flagged`` is the positive control (HEAD's block trips every check), and the semantic
tests pin each claim the new block makes against ``is_redundant`` itself.
"""
from __future__ import annotations

import ast
import json
from pathlib import Path

import pytest

import item_advisor as ia
from tests._repo_walk import REPO_ROOT, relative_posix, repo_files

_EXCLUSIONS = REPO_ROOT / "data" / "item_exclusions.json"

# The _meta block on HEAD before S144-P-1173, verbatim: the positive control.
_HEAD_META = {
    "purpose": (
        "Item exclusion / redundancy groups. Owning any item in a group makes the others redundant (or, in some "
        "cases, hard-blocked by Riot's inventory rules). Used by item_advisor.is_redundant() and the SR build "
        "renderer to prevent suggesting a 2nd item that adds zero functional value."
    ),
    "categories": {
        "hard_riot_rules": (
            "Riot's engine refuses to let you carry both (e.g. lifeline passives, multiple boots, multiple "
            "Tear-built items)"
        ),
        "functional_overlap": (
            "Allowed by engine but provides no gain (e.g. two armor-pen legendaries, two anti-heal sources)"
        ),
    },
}


@pytest.fixture(autouse=True)
def _fresh_cache():
    ia._EXCLUSIONS_CACHE = None
    yield
    ia._EXCLUSIONS_CACHE = None


def _raw() -> dict:
    return json.loads(_EXCLUSIONS.read_text(encoding="utf-8"))


def _groups(raw: dict) -> dict:
    return {k: v for k, v in raw.items() if not k.startswith("_") and isinstance(v, dict)}


def _callers() -> set[str]:
    """``module.function`` of every top-level production function that calls ``is_redundant``."""
    out: set[str] = set()
    for path in repo_files(REPO_ROOT, ("*.py",)):
        rel = relative_posix(path)
        if rel.startswith("tests/") or "/tests/" in rel:
            continue
        src = path.read_text(encoding="utf-8", errors="replace")
        if "is_redundant" not in src:
            continue
        module = rel[:-3].replace("/", ".")
        for top in ast.parse(src).body:
            if not isinstance(top, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            for node in ast.walk(top):
                if isinstance(node, ast.Call):
                    fn = node.func
                    name = fn.id if isinstance(fn, ast.Name) else fn.attr if isinstance(fn, ast.Attribute) else None
                    if name == "is_redundant":
                        out.add(f"{module}.{top.name}")
    return out


def check_meta(meta: dict, groups: dict, callers: set[str]) -> list[str]:
    problems: list[str] = []
    kinds = {g.get("kind") for g in groups.values()}
    cats = set(meta.get("categories", {}))
    if cats != kinds:
        problems.append(f"categories {sorted(cats)} != kinds the groups use {sorted(kinds)}")
    fields = set(meta.get("fields", {}))
    used = {f for g in groups.values() for f in g}
    if used - fields:
        problems.append(f"group fields not documented in _meta.fields: {sorted(used - fields)}")
    purpose = meta.get("purpose", "")
    missing = sorted(c for c in callers if c not in purpose)
    if missing:
        problems.append(f"is_redundant callers not named in _meta.purpose: {missing}")
    if "renderer" in purpose:
        problems.append("_meta.purpose names a renderer; no renderer reads the table")
    return problems


def test_callers_are_measured():
    # Anchor: an empty scan would make the caller check vacuous.
    assert _callers() >= {"item_advisor.resolve_build", "dashboard._liveclient.liveclient_summary"}


def test_meta_documents_the_table():
    raw = _raw()
    groups = _groups(raw)
    assert len(groups) >= 20, sorted(groups)
    assert check_meta(raw["_meta"], groups, _callers()) == []


def test_head_meta_is_flagged():
    """Positive control: HEAD's block trips the kind, field, caller and renderer checks."""
    problems = check_meta(_HEAD_META, _groups(_raw()), _callers())
    joined = "\n".join(problems)
    assert len(problems) == 4, problems
    assert "categories" in joined
    assert "upgrade_chain" in joined
    assert "item_advisor.resolve_build" in joined and "dashboard._liveclient.liveclient_summary" in joined
    assert "renderer" in joined


def test_every_documented_field_is_read_by_the_loader():
    """Each field _meta.fields documents is one _load_exclusions copies into its cache."""
    fields = set(_raw()["_meta"]["fields"])
    cached = {f for g in ia._load_exclusions().values() for f in g}
    assert fields == cached == {"kind", "rule", "items", "upgrade_chain"}


def _pairs():
    names = sorted({n for g in ia._load_exclusions().values() for n in g["items"]})
    assert len(names) >= 60, len(names)
    return [(a, b) for a in names for b in names if a != b]


def test_kind_is_never_read():
    """_meta.fields.kind says documentation only: flipping every kind changes no verdict or reason."""
    loaded = ia._load_exclusions()
    pairs = _pairs()
    before = [ia.is_redundant(c, [o]) for c, o in pairs]
    flipped = {k: dict(g, kind="functional" if g["kind"] == "hard" else "hard") for k, g in loaded.items()}
    ia._EXCLUSIONS_CACHE = flipped
    after = [ia.is_redundant(c, [o]) for c, o in pairs]
    assert sum(1 for r, _ in before if r) >= 400
    assert before == after


def test_rule_is_never_read():
    loaded = ia._load_exclusions()
    pairs = _pairs()
    before = [ia.is_redundant(c, [o]) for c, o in pairs]
    ia._EXCLUSIONS_CACHE = {k: dict(g, rule="") for k, g in loaded.items()}
    assert before == [ia.is_redundant(c, [o]) for c, o in pairs]


def test_items_match_case_insensitively():
    assert ia.is_redundant("MORTAL REMINDER", ["  morellonomicon "])[0]


def test_upgrade_chain_spares_a_later_item_only():
    assert ia.is_redundant("Thornmail", ["Bramble Vest"]) == (False, "")
    assert ia.is_redundant("Bramble Vest", ["Thornmail"])[0]


def test_recipe_part_spares_the_candidate_even_without_a_chain():
    part = ia.ITEMS["Kraken Slayer"]["from"][0]
    ia._EXCLUSIONS_CACHE = {"g": {"kind": "functional", "rule": "", "upgrade_chain": False,
                                  "items": [ia._norm(part), "kraken slayer"]}}
    assert ia.is_redundant("Kraken Slayer", [part]) == (False, "")
    assert ia.is_redundant(part, ["Kraken Slayer"])[0]
