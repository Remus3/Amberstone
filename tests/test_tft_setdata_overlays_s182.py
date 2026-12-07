"""s182 C4c: Set 19 data fill for the TFT Comp Book (gap fill on a partial extract).

Set 19 runtime data is DDragon-partial (ids, names, costs; no unit traits, no
breakpoints, no recipes), so the solver cannot build Set 19 comps. These tests
pin the three gap fills tft/setdata_cache.py applies to a PARTIAL extract, in
order, each filling ONLY empty fields and labelling every field it fills:

  1. Riot patch notes / set overview (overlay_patchnotes): unit traits and trait
     breakpoints by apiName, with name reconciliation; `_origin` gains
     "+riot-patch-notes"; `_complete` stays False (origins only - class traits
     are unknown, not absent);
  2. own-match inference (tft/setdata_infer.py, tested in its own file);
  3. recipes borrowed from the previous set's TRACKED extract by identical
     apiName (`composition_source: "borrowed-set18-recipe"`).

Plus the shop flag: DDragon cost-7 units (quest-unlocked, listed in the
December 2026 package's tft-unlockable.json; price 7, pool tier 5) are
`shop: false` with their true cost, not silently cost-5 shop units; Set 18's Lux
forms (not in the client team-planner roster) are `shop: false` at load time;
the solver skips `shop is False` and keeps every other unit (Riftbeast-type
monsters ARE shop units). FIXTURES ONLY, no network.
"""
from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from tests._module_view import bind_urlopen
from tft import setdata_cache, tft_set
from tft.engine import comps, solver

REPO_ROOT = Path(__file__).resolve().parent.parent
FIXTURES = REPO_ROOT / "tests" / "fixtures" / "tft_setdata"
TRACKED_18 = REPO_ROOT / "data" / "meta" / "tft_set18_cdragon.json"


@pytest.fixture(autouse=True)
def _isolated(monkeypatch, tmp_path):
    monkeypatch.delenv(tft_set.ENV_PIN, raising=False)
    monkeypatch.setenv(tft_set.SETDATA_DIR_ENV, str(tmp_path / "runtime_setdata"))
    tft_set.clear_live_set()

    def _no_net(*a, **k):
        raise AssertionError("network used in a fixture-only test")

    monkeypatch.setattr(setdata_cache, "_default_fetch", _no_net)
    bind_urlopen(monkeypatch, setdata_cache, _no_net)
    yield
    tft_set.clear_live_set()


def _fixture(name: str) -> dict:
    return json.loads((FIXTURES / name).read_text(encoding="ascii"))


def _dd_docs():
    fx = _fixture("ddragon_set19_c4c.json")
    return fx["champions"], fx["traits"], fx["items"], fx["augments"]


def _base() -> dict:
    fx = _fixture("ddragon_set19_c4c.json")
    return setdata_cache.from_ddragon(*_dd_docs(), 19, unlockable=fx["unlockable"])


def _notes() -> dict:
    return _fixture("patchnotes_set19_trimmed.json")


def _unit(doc, api):
    return next(u for u in doc["units"] if u["apiName"] == api)


def _trait(doc, api):
    return next(t for t in doc["traits"] if t["apiName"] == api)


# -- 1. shop flag ------------------------------------------------------------------

def test_ddragon_cost7_units_are_not_shop_units_and_keep_their_true_cost():
    out = _base()
    baron = _unit(out, "DA_BaronNashor19")
    assert baron["shop"] is False and baron["cost"] == 7 and baron["pool_tier"] == 5
    assert baron["unlockable"] is True
    ahri = _unit(out, "DA_19_Ahri")
    assert ahri["shop"] is True and ahri["cost"] == 4 and "pool_tier" not in ahri
    assert "unlockable" not in ahri
    # every unit carries the flag; only the cost-7 rows are off the shop
    assert all(isinstance(u["shop"], bool) for u in out["units"])
    assert {u["apiName"] for u in out["units"] if not u["shop"]} == {"DA_BaronNashor19"}
    assert out["unit_costs"]["Baron Nashor"] == 7


def test_an_unlockable_unit_at_a_shop_cost_stays_a_shop_unit():
    # tft-unlockable lists 32 Set 19 units; K/DA Akali and Evelynn are on it
    # and were bought and starred on the operator's own Set 19 boards
    out = _base()
    for api in ("DA_AkaliKDA19", "DA_Evelynn19"):
        row = _unit(out, api)
        assert row["unlockable"] is True and row["shop"] is True, api


def test_without_the_unlockable_doc_the_cost_check_still_holds():
    out = setdata_cache.from_ddragon(*_dd_docs(), 19)
    baron = _unit(out, "DA_BaronNashor19")
    assert baron["shop"] is False and baron["cost"] == 7 and "unlockable" not in baron
    assert setdata_cache.from_ddragon(*_dd_docs(), 19, unlockable="junk")["units"]


def test_unlockable_condition_text_is_never_copied():
    out = _base()
    text = json.dumps(out)
    assert "requiredValue" not in text and "conditions" not in text


def test_a_cost_tier_mismatch_inside_1_to_5_is_not_a_shop_unit():
    champs = {"version": "x", "data": {
        "DA_A19": {"id": "DA_A19", "name": "A", "cost": 3, "tier": 3},
        "DA_B19": {"id": "DA_B19", "name": "B", "cost": 3, "tier": 2},
        "DA_C19": {"id": "DA_C19", "name": "C", "cost": 2},
    }}
    out = setdata_cache.from_ddragon(champs, None, None, None, 19)
    shop = {u["apiName"]: u["shop"] for u in out["units"]}
    assert shop == {"DA_A19": True, "DA_B19": False, "DA_C19": True}


def test_lcu_planner_units_are_shop_units():
    lcu = _fixture("lcu_set18_trimmed.json")
    out = setdata_cache.from_lcu(lcu["planner"], lcu["champions"], lcu["traits"], lcu["items"], 18)
    assert out["units"] and all(u["shop"] is True for u in out["units"])


def test_planner_names_reads_the_tracked_set18_roster():
    names = tft_set.planner_names(18)
    assert names and "Lux" in names and "Krug" in names and "Lux (Coven)" not in names
    assert tft_set.planner_names(19) is None
    assert tft_set.planner_names("junk") is None


def test_set18_lux_forms_are_off_the_shop_and_riftbeasts_stay_on():
    sd = comps.load_set_data(18, root=REPO_ROOT)
    forms = [a for a, u in sd.units.items() if u.name.startswith("Lux (")]
    assert len(forms) == 9 and all(sd.units[a].shop is False for a in forms)
    lux = [a for a, u in sd.units.items() if u.name == "Lux"]
    assert lux and sd.units[lux[0]].shop is True
    for name in ("Krug", "Murkwolf", "Gromp", "Elder Dragon"):
        apis = sd.unit_names[name.lower()]
        assert all(sd.units[a].shop is True for a in apis), name


def test_solver_never_places_a_non_shop_unit():
    sd = comps.load_set_data(18, root=REPO_ROOT)
    solved = solver.solve(sd)
    assert len(solved) >= 5
    placed = {a for c in solved for a in c["units"]}
    assert not any(sd.units[a].shop is False for a in placed)
    # the roster keeps the monsters: they are eligible, the filter is shop only
    roster = {c.api for c in solver._roster(sd)}
    assert {a for a in sd.units if sd.units[a].name == "Krug"} <= roster
    assert not any(sd.units[a].name.startswith("Lux (") for a in roster)


def test_solver_skips_shop_false_but_keeps_shop_none():
    doc = {"_set": 97, "units": [
        {"apiName": "A", "name": "A", "cost": 1, "traits": ["T"]},
        {"apiName": "B", "name": "B", "cost": 1, "traits": ["T"], "shop": False},
        {"apiName": "C", "name": "C", "cost": 2, "traits": ["T"], "shop": True},
    ], "traits": [{"apiName": "T", "name": "T", "breakpoints": [2]}]}
    sd = comps.SetData.from_cdragon(doc)
    assert sd.units["A"].shop is None and sd.units["B"].shop is False
    assert [c.api for c in solver._roster(sd)] == ["A", "C"]


# -- 2. patch-notes overlay ------------------------------------------------------------

def test_overlay_fills_only_empty_unit_traits_and_breakpoints():
    base = _base()
    out = setdata_cache.overlay_patchnotes(base, _notes())
    ahri = _unit(out, "DA_19_Ahri")
    assert ahri["traits"] == ["K/DA"] and ahri["traits_source"] == "riot-patch-notes"
    kda = _trait(out, "DA_KDA19")
    assert kda["breakpoints"] == [3, 5, 7, 10, 13, 15]
    assert kda["breakpoints_source"] == "riot-patch-notes"
    # a class trait the notes leave empty stays empty, with no source label
    arc = _trait(out, "DA_Arcanist19")
    assert arc["breakpoints"] == [] and "breakpoints_source" not in arc
    assert base is not out and all(u["traits"] == [] for u in base["units"]), "input untouched"


def test_overlay_never_overwrites_a_filled_field():
    base = _base()
    _unit(base, "DA_19_Ahri")["traits"] = ["Arcanist"]
    _trait(base, "DA_KDA19")["breakpoints"] = [2, 4]
    out = setdata_cache.overlay_patchnotes(base, _notes())
    assert _unit(out, "DA_19_Ahri")["traits"] == ["Arcanist"]
    assert "traits_source" not in _unit(out, "DA_19_Ahri")
    assert _trait(out, "DA_KDA19")["breakpoints"] == [2, 4]
    assert "breakpoints_source" not in _trait(out, "DA_KDA19")


def test_overlay_header_origin_complete_and_roster_mirrors():
    out = setdata_cache.overlay_patchnotes(_base(), _notes())
    assert out["_origin"] == "ddragon+riot-patch-notes"
    assert out["_complete"] is False, "origins only: class traits unknown, never complete"
    assert "Data Dragon" in out["_source"] and "patch notes" in out["_source"]
    assert out["_trait_coverage"].startswith("origins")
    assert out["unit_traits"]["Ahri"] == ["K/DA"]
    assert out["_content_version"] == "16.23.1"
    assert "riot-patch-notes" in out["_overlays"]


def test_overlay_reconciles_trait_names_by_api_then_case():
    notes = _notes()
    # the notes spell a unit's trait in another case; the trait row's apiName
    # carries it to the DDragon spelling
    _unit(notes, "DA_19_Ahri")["traits"] = ["k/da"]
    out = setdata_cache.overlay_patchnotes(_base(), notes)
    assert _unit(out, "DA_19_Ahri")["traits"] == ["K/DA"]


def test_overlay_matches_a_unit_by_unique_name_when_the_api_differs():
    notes = _notes()
    row = _unit(notes, "DA_Lillia19")
    row["apiName"] = "DA_Lillia19_renamed"
    out = setdata_cache.overlay_patchnotes(_base(), notes)
    assert _unit(out, "DA_Lillia19")["traits"] == ["K/DA"]


def test_overlay_never_matches_an_ambiguous_name():
    # two Akali rows share the name: only the apiName may match them
    notes = _notes()
    for u in notes["units"]:
        if u["name"] == "Akali":
            u["apiName"] = u["apiName"] + "_x"
    out = setdata_cache.overlay_patchnotes(_base(), notes)
    assert _unit(out, "DA_AkaliKDA19")["traits"] == []


def test_overlay_reconciles_patch_change_names_radiant_and_case():
    out = setdata_cache.overlay_patchnotes(_base(), _notes())
    pn = out["_patch_notes"]
    assert "DA_CrownguardRadiant" in pn["changed_items"], "Radiant <-> Prismatic"
    assert "DA_BlueBuff" in pn["changed_items"]
    assert "DA_SpiritOfRedemption" in pn["changed_augments"], "case only"
    assert pn["unmatched"] == ["Imaginary Item"]


def test_overlay_refuses_a_foreign_or_unlabelled_notes_file():
    base = _base()
    for bad in ({**_notes(), "_set": 18}, {**_notes(), "_origin": "aggregator"}, None, [], "x"):
        out = setdata_cache.overlay_patchnotes(base, bad)
        assert out == base


def test_overlay_drops_a_unit_trait_the_extract_does_not_know():
    notes = _notes()
    _unit(notes, "DA_19_Ahri")["traits"] = ["K/DA", "Not A Trait"]
    out = setdata_cache.overlay_patchnotes(_base(), notes)
    assert _unit(out, "DA_19_Ahri")["traits"] == ["K/DA"]
    assert "Not A Trait" in out["_patch_notes"]["unmatched"]


def test_overlay_makes_the_solver_work_on_origins():
    out = setdata_cache.overlay_patchnotes(_base(), _notes())
    sd = comps.SetData.from_cdragon(out, 19)
    assert sd.trait_sources["K/DA"] == "riot-patch-notes"
    assert sd.units["DA_19_Ahri"].trait_source == "riot-patch-notes"
    got = solver.solve(sd)
    assert got and any(c["primary_trait"] == "K/DA" for c in got)
    assert not any("DA_BaronNashor19" in c["units"] for c in got)


def test_extract_sources_know_the_overlaid_origin(tmp_path):
    out = setdata_cache.overlay_patchnotes(_base(), _notes())
    p = tmp_path / "runtime_setdata" / "tft_set19_cdragon.json"
    p.parent.mkdir(parents=True)
    p.write_bytes(setdata_cache._encode(out))
    st = tft_set.setdata_status(19, root=tmp_path)
    assert st["source"] == "ddragon+riot-patch-notes" and st["complete"] is False


# -- 3. recipes borrowed from the previous set ------------------------------------------

def test_borrow_recipes_fills_empty_compositions_by_identical_api():
    base = _base()
    donor = json.loads(TRACKED_18.read_text(encoding="utf-8"))
    out = setdata_cache.borrow_recipes(base, donor, 18)
    bb = next(i for i in out["items"] if i["apiName"] == "DA_BlueBuff")
    assert len(bb["composition"]) == 2 and bb["composition_source"] == "borrowed-set18-recipe"
    # an item the donor lacks stays recipe-less and unlabelled
    new = next(i for i in out["items"] if i["apiName"] == "DA_CrownguardRadiant")
    assert new["composition"] == [] and "composition_source" not in new
    assert "borrowed-set18-recipe" in out["_overlays"]
    sd = comps.SetData.from_cdragon(out, 19)
    assert sd.recipe_sources["DA_BlueBuff"] == "borrowed-set18-recipe"
    assert sd.item_kind("DA_BlueBuff") == "crafted"


def test_borrow_recipes_never_overwrites_a_recipe():
    base = _base()
    item = next(i for i in base["items"] if i["apiName"] == "DA_BlueBuff")
    item["composition"] = ["DA_Component_X", "DA_Component_Y"]
    donor = json.loads(TRACKED_18.read_text(encoding="utf-8"))
    out = setdata_cache.borrow_recipes(base, donor, 18)
    bb = next(i for i in out["items"] if i["apiName"] == "DA_BlueBuff")
    assert bb["composition"] == ["DA_Component_X", "DA_Component_Y"]
    assert "composition_source" not in bb


# -- 4. refresh() applies the fills to a partial result only --------------------------------

class _DDragonOnly:
    def __init__(self):
        self.calls = []

    def __call__(self, kind, target):
        self.calls.append(kind)
        if kind != "ddragon":
            raise OSError(kind + " down")
        fx = _fixture("ddragon_set19_c4c.json")
        if target.endswith("versions.json"):
            return b'["16.23.1"]'
        for key, tail in (("champions", "tft-champion"), ("traits", "tft-trait"),
                          ("items", "tft-item"), ("augments", "tft-augments"),
                          ("unlockable", "tft-unlockable")):
            if tail in target:
                return json.dumps(fx[key]).encode()
        raise OSError("unexpected " + target)


def _plant(tmp_path, notes=None, donor=True):
    if notes is not None:
        p = tmp_path / "runtime_setdata" / "tft_set19_patchnotes.json"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(notes), encoding="ascii")
    if donor:
        d = tmp_path / "data" / "meta"
        d.mkdir(parents=True, exist_ok=True)
        # a donor that is the tracked Set 18 extract; its presence must not make
        # set 18 the answer for set 19
        (d / "tft_set18_cdragon.json").write_bytes(TRACKED_18.read_bytes())


def test_refresh_overlays_patchnotes_and_borrows_recipes_on_a_partial(tmp_path):
    _plant(tmp_path, _notes())
    res = setdata_cache.refresh(19, root=tmp_path, fetch=_DDragonOnly())
    assert res["origin"] == "ddragon+riot-patch-notes" and res["complete"] is False
    doc = json.loads(Path(res["path"]).read_text(encoding="ascii"))
    assert _unit(doc, "DA_19_Ahri")["traits"] == ["K/DA"]
    bb = next(i for i in doc["items"] if i["apiName"] == "DA_BlueBuff")
    assert bb["composition_source"] == "borrowed-set18-recipe"
    assert doc["_overlays"] == ["riot-patch-notes", "borrowed-set18-recipe"]
    assert tft_set.setdata_status(19, root=tmp_path)["source"] == "ddragon+riot-patch-notes"


def test_refresh_without_a_notes_file_stays_plain_ddragon(tmp_path):
    _plant(tmp_path, None, donor=False)
    res = setdata_cache.refresh(19, root=tmp_path, fetch=_DDragonOnly())
    assert res["origin"] == "ddragon"
    doc = json.loads(Path(res["path"]).read_text(encoding="ascii"))
    assert all(u["traits"] == [] for u in doc["units"])
    assert doc.get("_overlays", []) == []


def test_refresh_never_overlays_a_complete_source(tmp_path):
    notes = _notes()
    _plant(tmp_path, notes)
    raw = {"sets": {"19": {"name": "Set19", "champions": [
        {"apiName": "DA_19_Ahri", "name": "Ahri", "cost": 4, "traits": ["Arcanist"]}],
        "traits": [{"apiName": "DA_Arcanist19", "name": "Arcanist", "effects": [{"minUnits": 2}]}]}},
        "setData": [{"mutator": "TFTSet19", "number": 19, "items": [], "augments": []}], "items": []}

    def fetch(kind, target):
        if kind == "cdragon":
            return b"{}" if "content-metadata" in target else json.dumps(raw).encode()
        raise OSError("down")

    res = setdata_cache.refresh(19, root=tmp_path, fetch=fetch)
    assert res["origin"] == "cdragon" and res["complete"] is True
    doc = json.loads(Path(res["path"]).read_text(encoding="ascii"))
    assert doc["units"][0]["traits"] == ["Arcanist"] and "_overlays" not in doc


def test_a_bad_notes_file_is_ignored_not_fatal(tmp_path):
    p = tmp_path / "runtime_setdata" / "tft_set19_patchnotes.json"
    p.parent.mkdir(parents=True)
    p.write_text("{not json", encoding="ascii")
    res = setdata_cache.refresh(19, root=tmp_path, fetch=_DDragonOnly())
    assert res["origin"] == "ddragon" and res["path"]


def test_reapply_overlays_an_existing_runtime_file_without_network(tmp_path):
    _plant(tmp_path, None)
    setdata_cache.refresh(19, root=tmp_path, fetch=_DDragonOnly())
    _plant(tmp_path, _notes(), donor=False)
    res = setdata_cache.reapply(19, root=tmp_path)
    assert res["origin"] == "ddragon+riot-patch-notes" and res["error"] is None
    again = setdata_cache.reapply(19, root=tmp_path)
    assert again["origin"] == "ddragon+riot-patch-notes", "idempotent: no double suffix"
    doc = json.loads(Path(res["path"]).read_text(encoding="ascii"))
    assert doc["_overlays"].count("riot-patch-notes") == 1


def test_reapply_never_touches_a_tracked_or_absent_set(tmp_path):
    res = setdata_cache.reapply(19, root=tmp_path)
    assert res["path"] is None and res["error"]
    res18 = setdata_cache.reapply(18, root=REPO_ROOT)
    assert res18["origin"] == "tracked"


def test_written_overlaid_extract_has_no_prose_keys(tmp_path):
    _plant(tmp_path, _notes())
    res = setdata_cache.refresh(19, root=tmp_path, fetch=_DDragonOnly())
    raw = Path(res["path"]).read_bytes()
    raw.decode("ascii")
    doc = json.loads(raw)
    stack, keys = [doc], set()
    while stack:
        cur = stack.pop()
        if isinstance(cur, dict):
            keys.update(cur)
            stack.extend(cur.values())
        elif isinstance(cur, list):
            stack.extend(cur)
    assert not keys & {"desc", "description", "tooltip", "effect_tags", "changes"}


def test_notes_fixture_is_a_faithful_trim():
    notes = _notes()
    assert notes["_origin"] == "riot-patch-notes" and notes["_set"] == 19
    assert copy.deepcopy(notes) == notes and len(notes["units"]) >= 8
