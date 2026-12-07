"""s182 C4c - per-item sources, computed carry items and the INFERRED flag in the Comp Book.

Pins (tft/engine/compbook.py, additive keys only):
  - every carry item names where it came from, in `carry.item_sources`
    (parallel to `items`): "observed" (seen on boards, recipe from the set's
    own data), "borrowed-recipe" (seen on boards, but only counted as a
    completed item through a recipe borrowed from the previous set),
    "operator" (the operator's comp file), "computed" (no observation);
  - a COMPUTED pick happens only when no completed item was observed at all
    (R12 tiers empty) and component evidence exists: a component profile of
    the carry, then its trait-mates, then same-cost units, then any unit,
    matched against recipe-known completed items; never an emblem or a
    component; deterministic; `items_source` "computed" + `items_basis`;
  - a comp whose trait targets or units rest on patch-notes or inferred trait
    data carries `inferred: true` and `data_basis` (sorted source names); the
    book lists the set's non-game-data trait sources in `data_basis`.
"""
from __future__ import annotations

import copy
import json
from pathlib import Path

from tft.engine import compbook, comps

REPO_ROOT = Path(__file__).resolve().parent.parent
FIXTURE = REPO_ROOT / "tests" / "fixtures" / "tft_compbook" / "synthetic_set.json"


def _doc() -> dict:
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def _sd(doc=None) -> comps.SetData:
    return comps.SetData.from_cdragon(doc or _doc())


def _unit(api, items=()):
    return {"champion_api": api, "star": 1, "items": list(items)}


def _book(sd, **kw):
    args = {"set_id": 97, "content_version": "t", "set_complete": False, "catalogue": None,
            "lobby_catalogue": None, "built_at": 1.0}
    args.update(kw)
    return compbook.build_compbook(sd, **args)


# -- item sources --------------------------------------------------------------------

def test_observed_and_borrowed_recipe_item_sources():
    doc = _doc()
    for row in doc["items"]:
        if row["apiName"] == "I_Staff":
            row["composition_source"] = "borrowed-set96-recipe"
    sd = _sd(doc)
    assert sd.recipe_sources == {"I_Staff": "borrowed-set96-recipe"}
    votes = compbook.item_votes([[_unit("U_Sable", ["I_Staff", "I_Edge", "I_Font"])]], sd)
    items, source = compbook.carry_items("U_Sable", votes, sd)
    assert source == "unit"
    assert compbook.item_sources(items, source, sd) == [
        "borrowed-recipe" if i == "I_Staff" else "observed" for i in items]


def test_book_rows_carry_item_sources_parallel_to_items():
    sd = _sd()
    votes = compbook.item_votes([[_unit(a, ["I_Edge", "I_Fury"]) for a in sorted(sd.units)]], sd)
    book = _book(sd, votes=votes)
    assert book["comps"]
    for row in book["comps"]:
        carry = row["carry"]
        assert len(carry["item_sources"]) == len(carry["items"])
        assert set(carry["item_sources"]) <= {"observed", "borrowed-recipe", "operator", "computed"}
        assert carry["items_basis"] is None


def test_operator_items_are_labelled_operator():
    assert compbook.item_sources(["I_Edge"], "operator", _sd()) == ["operator"]
    assert compbook.item_sources([], "none", _sd()) == []


# -- computed items -----------------------------------------------------------------------

def test_component_votes_count_components_only():
    sd = _sd()
    got = compbook.component_votes(
        [[_unit("U_Sable", ["C_Rod", "C_Rod", "I_Edge", "I_Relic"]), _unit("U_Ash", ["C_Bow"])]], sd)
    assert got == {"U_Ash": {"C_Bow": 1}, "U_Sable": {"C_Rod": 2}}


def test_computed_only_when_nothing_completed_was_observed():
    sd = _sd()
    comp_votes = {"U_Sable": {"C_Rod": 3, "C_Tear": 1}}
    items, basis = compbook.computed_items("U_Sable", comp_votes, sd)
    assert items[:2] == ["I_Staff", "I_Focus"] and basis == "unit"
    assert "I_EmberEmblem" not in items and not any(i.startswith("C_") for i in items)
    # with an observed completed item anywhere the R12 tiers win, nothing computed
    votes = compbook.item_votes([[_unit("U_Ash", ["I_Edge"])]], sd)
    book = _book(sd, votes=votes, component_votes=comp_votes)
    assert all(r["carry"]["items_source"] != "computed" for r in book["comps"])


def test_computed_falls_back_unit_trait_cost_then_global():
    sd = _sd()
    # U_Sable is Ember + Shade; U_Ash (Ember) holds the only evidence
    items, basis = compbook.computed_items("U_Sable", {"U_Ash": {"C_Blade": 2}}, sd)
    assert basis == "trait" and items[0] == "I_Edge" and "I_EmberEmblem" not in items
    items, basis = compbook.computed_items("U_Sable", {"U_Umber": {"C_Bow": 2}}, sd)
    assert basis == "cost" and items[0] == "I_Rush"  # U_Umber: cost 4, no shared trait
    items, basis = compbook.computed_items("U_Sable", {"U_Brin": {"C_Belt": 1}}, sd)
    assert basis == "global" and items == ["I_Heart"]
    assert compbook.computed_items("U_Sable", {}, sd) == ([], None)
    assert compbook.computed_items("U_Sable", None, sd) == ([], None)


def test_computed_rows_are_marked_and_deterministic():
    sd = _sd()
    comp_votes = {a: {"C_Rod": 1} for a in sorted(sd.units)}
    a = _book(sd, votes={}, component_votes=comp_votes)
    b = _book(sd, votes={}, component_votes=copy.deepcopy(comp_votes))
    assert a == b
    rows = [r for r in a["comps"] if r["carry"]["items"]]
    assert rows
    for r in rows:
        assert r["carry"]["items_source"] == "computed"
        assert r["carry"]["items_basis"] in {"unit", "trait", "cost", "global"}
        assert r["carry"]["item_sources"] == ["computed"] * len(r["carry"]["items"])


def test_no_evidence_at_all_stays_none():
    sd = _sd()
    book = _book(sd, votes={}, component_votes={})
    for r in book["comps"]:
        assert r["carry"]["items"] == [] and r["carry"]["items_source"] == "none"
        assert r["carry"]["item_sources"] == [] and r["carry"]["items_basis"] is None


# -- inferred flag -----------------------------------------------------------------------

def _inferred_doc():
    doc = _doc()
    for t in doc["traits"]:
        if t["name"] == "Ember":
            t["breakpoints_source"] = "riot-patch-notes"
    for u in doc["units"]:
        if u["apiName"] == "U_Tarn":
            u["traits_source"] = "inferred-own-matches"
    return doc


def test_comps_on_patch_notes_or_inferred_data_are_flagged():
    sd = _sd(_inferred_doc())
    book = _book(sd)
    assert book["data_basis"] == ["inferred-own-matches", "riot-patch-notes"]
    flagged = [r for r in book["comps"] if r["inferred"]]
    plain = [r for r in book["comps"] if not r["inferred"]]
    assert flagged and plain
    for r in flagged:
        traits = {t["trait"] for t in r["trait_targets"]}
        units = set(r["boards"]["late"]) | {r["carry"]["unit_api"]}
        assert ("Ember" in traits) or ("U_Tarn" in units)
        assert r["data_basis"] and set(r["data_basis"]) <= {"inferred-own-matches",
                                                            "riot-patch-notes"}
    for r in plain:
        assert r["data_basis"] == []
        assert "Ember" not in {t["trait"] for t in r["trait_targets"]}


def test_game_data_sets_are_never_flagged():
    book = _book(_sd(), set_complete=True)
    assert book["data_basis"] == []
    assert book["comps"] and not any(r["inferred"] for r in book["comps"])


def test_new_keys_are_additive_and_ascii():
    book = _book(_sd(_inferred_doc()))
    text = json.dumps(book)
    assert text.isascii()
    row = book["comps"][0]
    assert {"inferred", "data_basis"} <= set(row)
    assert {"item_sources", "items_basis"} <= set(row["carry"])
