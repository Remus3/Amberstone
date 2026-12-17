"""item_advisor's hand ITEMS / COMPONENTS tables are checked against the patch catalog (S144-P-1174).

item_advisor.get_purchase_advice (called every tick by the frozen
app/_game_lifecycle.py) prices the next buy and the affordable parts from the
hand tables: _component_cost_remaining reads "cost", "combine" and "from",
_get_buyable_parts walks "from", and is_redundant spares an owned item that is
in the candidate's "from". The module docstring says the costs were "updated
for Season 16", yet nothing compared a row with the DS catalog.

Measured on the 16.24.1 catalog (SR, map 11): most rows diverge, and
``_BASELINE`` names each with the checks it fails. "B.F. Sword" and "Blade
of the Ruined King" match no SR item (the catalog spells them "B. F. Sword"
and "Blade of The Ruined King"), so an owned part with the catalog's name is
never subtracted. Recipes name retired parts (Statikk Shiv "Zeal + Dagger +
Dagger", catalog "Scout's Slingshot + Aether Wisp + Pickaxe"), and totals
drift (Infinity Edge 3600, catalog 3500; Statikk Shiv 2650, catalog 3000).

item_advisor.py carries unlanded lane/true-audit commits, so this lane does
not edit it: ``_BASELINE`` only shrinks. A new or edited row must match the
catalog, and a fixed row fails test_baseline_is_exact until it is dropped
here. ``_CLEAN`` names rows that already match, so the scan is anchored.

Checks per row, against every SR catalog row with that exact name:
  name     - no SR catalog row has the name (the other checks are skipped)
  from     - the "from" multiset is not a catalog row's recipe, by part name
  cost     - "cost" is not a catalog row's gold.total
  combine  - the row has "combine" and it is not a catalog row's gold.base
"""
from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

import pytest

import item_advisor as ia
from tests._census_doc_counts import beyond_kept, local_counts, running_counts, stale_counts

ROOT = Path(__file__).resolve().parents[1]

# table:name -> checks it fails on the 16.24.1 catalog. Only shrinks.
_BASELINE = {
    "COMPONENTS:B.F. Sword": {"name"},
    "COMPONENTS:Berserker's Greaves": {"from", "combine"},
    "COMPONENTS:Dagger": {"cost"},
    "COMPONENTS:Noonquiver": {"from", "cost", "combine"},
    "COMPONENTS:Quicksilver Sash": {"from", "combine"},
    "COMPONENTS:Recurve Bow": {"from", "cost"},
    "COMPONENTS:Vampiric Scepter": {"from"},
    "COMPONENTS:Zeal": {"from", "cost", "combine"},
    "ITEMS:Banshee's Veil": {"from", "cost", "combine"},
    "ITEMS:Berserker's Greaves": {"from", "combine"},
    "ITEMS:Blade of the Ruined King": {"name"},
    "ITEMS:Bloodthirster": {"from", "combine"},
    "ITEMS:Guardian Angel": {"from", "combine"},
    "ITEMS:Hexoptics C44": {"cost", "combine"},
    "ITEMS:Immortal Shieldbow": {"from", "cost", "combine"},
    "ITEMS:Infinity Edge": {"from", "cost", "combine"},
    "ITEMS:Kraken Slayer": {"from", "combine"},
    "ITEMS:Lord Dominik's Regards": {"from", "cost", "combine"},
    "ITEMS:Mercurial Scimitar": {"from", "combine"},
    "ITEMS:Mortal Reminder": {"from", "cost", "combine"},
    "ITEMS:Phantom Dancer": {"combine"},
    "ITEMS:Rapid Firecannon": {"from", "combine"},
    "ITEMS:Runaan's Hurricane": {"from", "combine"},
    "ITEMS:Statikk Shiv": {"from", "cost", "combine"},
    "ITEMS:Stormrazor": {"from", "cost", "combine"},
    "ITEMS:Yun Tal Wildarrows": {"from", "combine"},
}

# Rows that match the catalog on every check: the anchor that the scan can
# say "clean", so an empty divergence report is not a scan that read nothing.
_CLEAN = {"COMPONENTS:Long Sword", "COMPONENTS:Pickaxe",
          "COMPONENTS:Cloak of Agility", "COMPONENTS:Last Whisper",
          "COMPONENTS:Executioner's Calling", "COMPONENTS:Boots"}


_DOC_QUALIFIERS = ("hand", "divergent", "SR", "catalog")


def _patch() -> str:
    return (ROOT / "data/daemon_slayer/current.txt").read_text(
        encoding="utf-8").strip()


def _sr_by_name() -> dict:
    """SR (map 11) catalog name -> list of rows with that name."""
    path = ROOT / f"data/daemon_slayer/{_patch()}/items.json"
    if not path.exists():
        pytest.skip(f"no items.json for {_patch()}")
    data = json.loads(path.read_text(encoding="utf-8"))
    rows = {k: v for k, v in data.get("data", data).items()
            if isinstance(v, dict) and (v.get("maps") or {}).get("11")}
    out: dict = {}
    for v in rows.values():
        parts = Counter(rows[p]["name"] if p in rows else f"?{p}"
                        for p in v.get("from") or [])
        out.setdefault(v["name"], []).append(
            {"parts": parts, "total": v["gold"]["total"],
             "base": v["gold"]["base"]})
    return out


def _checks(row: dict, cat_rows: list) -> set:
    """Return the checks a hand-table row fails against its catalog rows."""
    if not cat_rows:
        return {"name"}
    failed = set()
    if not any(c["parts"] == Counter(row.get("from", [])) for c in cat_rows):
        failed.add("from")
    if not any(c["total"] == row.get("cost") for c in cat_rows):
        failed.add("cost")
    if "combine" in row and not any(c["base"] == row["combine"]
                                    for c in cat_rows):
        failed.add("combine")
    return failed


def _divergence(tables: dict, catalog: dict) -> dict:
    out = {}
    for tname, table in tables.items():
        for name, row in table.items():
            failed = _checks(row, catalog.get(name, []))
            if failed:
                out[f"{tname}:{name}"] = failed
    return out


def _live_tables() -> dict:
    return {"COMPONENTS": ia.COMPONENTS, "ITEMS": ia.ITEMS}


def test_scan_is_anchored():
    catalog = _sr_by_name()
    assert len(catalog) >= 150, len(catalog)
    rows = [f"{t}:{n}" for t, tbl in _live_tables().items() for n in tbl]
    assert len(rows) >= 30, len(rows)
    div = _divergence(_live_tables(), catalog)
    assert set(rows) >= _CLEAN
    assert not _CLEAN & set(div), sorted(_CLEAN & set(div))
    assert len(div) >= 1


def test_no_row_diverges_beyond_the_baseline():
    div = _divergence(_live_tables(), _sr_by_name())
    worse = {k: sorted(v - _BASELINE.get(k, set()))
             for k, v in div.items() if v - _BASELINE.get(k, set())}
    assert worse == {}, (
        "a hand ITEMS / COMPONENTS row disagrees with the DS catalog "
        f"(patch {_patch()}) on checks the baseline does not hold - copy the "
        "row's name, recipe part names, gold.total and gold.base from the "
        f"catalog:\n  {worse}")


def test_baseline_is_exact():
    div = _divergence(_live_tables(), _sr_by_name())
    stale = {k: (sorted(v), sorted(div.get(k, set())))
             for k, v in _BASELINE.items() if div.get(k, set()) != v}
    assert stale == {}, (
        "these baseline rows now fail fewer checks (or the row is gone) - "
        f"shrink _BASELINE to match: (baseline, now)\n  {stale}")


def test_positive_control():
    """A row the catalog agrees with is quiet; each check fires alone."""
    catalog = {
        "Part": [{"parts": Counter(), "total": 300, "base": 300}],
        "Whole": [{"parts": Counter({"Part": 2}), "total": 1000,
                   "base": 400}],
    }
    good = {"T": {"Part": {"cost": 300, "from": []},
                  "Whole": {"cost": 1000, "from": ["Part", "Part"],
                            "combine": 400}}}
    assert _divergence(good, catalog) == {}
    cases = {
        "name": {"Other": {"cost": 300, "from": []}},
        "from": {"Whole": {"cost": 1000, "from": ["Part"], "combine": 400}},
        "cost": {"Whole": {"cost": 999, "from": ["Part", "Part"],
                           "combine": 400}},
        "combine": {"Whole": {"cost": 1000, "from": ["Part", "Part"],
                              "combine": 1}},
    }
    for check, table in cases.items():
        name = next(iter(table))
        assert _divergence({"T": table}, catalog) == {f"T:{name}": {check}}
    # HEAD's Infinity Edge row against its 16.24.1 catalog row.
    ie = {"T": {"Infinity Edge": {"cost": 3600, "combine": 825, "from": [
        "B.F. Sword", "Pickaxe", "Cloak of Agility"]}}}
    cat_ie = {"Infinity Edge": [{"parts": Counter(
        {"B. F. Sword": 1, "Pickaxe": 1, "Cloak of Agility": 1}),
        "total": 3500, "base": 725}]}
    assert _divergence(ie, cat_ie) == {
        "T:Infinity Edge": {"from", "cost", "combine"}}


def test_the_docstring_restates_no_count_of_the_baseline() -> None:
    """Pin that the docstring names ``_BASELINE`` and restates no count of it.

    Read through the shared detector, and through ``local_counts`` for this
    guard's own nouns (rows, names, items, checks), so any count fails.
    """
    doc = __doc__ or ""
    assert "``_BASELINE``" in doc, "the docstring must point at the dict that holds the baseline"
    stale = beyond_kept(stale_counts(doc, qualifiers=_DOC_QUALIFIERS), ())
    assert not stale, f"the docstring restates a count (drop it, name the dict): {stale}"
    running = running_counts(doc)
    assert not running, f"the docstring carries a running count parenthetical: {running}"
    local = beyond_kept(
        local_counts(doc, ("rows?", "names?", "items?", "checks?"), _DOC_QUALIFIERS), ())
    assert not local, f"the docstring restates a count of rows, names, items or checks: {local}"
