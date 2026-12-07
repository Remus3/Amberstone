"""s182 S1: the TFT set-data runtime cache (rulings R5 / R6).

Set 19 is live and CommunityDragon has no TFTSet19 mutator (measured
2026-12-06), so a set's reduced extract can now be fetched at runtime into the
gitignored data/tft/setdata/ (tft/setdata_cache.py) and read through
tft/tft_set.py beside the tracked data/meta files. These tests pin the
resolver half (union discovery, tracked-wins, resolve_set_strict), the three
source parsers (CommunityDragon raw, LCU lol-game-data, DDragon partial) and
refresh() with an injected fetch - FIXTURES ONLY, no network.

Two shapes here are ASSUMPTIONS, not live measurements: the LCU
tftchampions / tfttraits / tftitems field spellings beyond the ones measured in
tft/assets/icon_cache.py (no client with Set 18/19 game data was reachable when
this was written). tests/fixtures/tft_setdata/lcu_set18_trimmed.json is
re-encoded from the TRACKED Set 18 extract into that assumed shape, so the test
proves the parser reproduces the extract, not that the client spells things so.
"""
from __future__ import annotations

import json
import logging
import os
import sys
from pathlib import Path

import pytest

from tests import _repo_walk
from tests._module_view import bind_urlopen
from tft import setdata_cache, tft_set
from tft.engine import comps

REPO_ROOT = Path(__file__).resolve().parent.parent
FIXTURES = REPO_ROOT / "tests" / "fixtures" / "tft_setdata"
TRACKED_18 = REPO_ROOT / "data" / "meta" / "tft_set18_cdragon.json"
FORBIDDEN_TEXT_KEYS = frozenset({"desc", "description", "tooltip", "tooltips"})


def _fixture(name: str) -> dict:
    return json.loads((FIXTURES / name).read_text(encoding="ascii"))


def _write(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(json.dumps(obj, indent=1).encode("ascii") + b"\n")


def _walk_keys(node):
    if isinstance(node, dict):
        for k, v in node.items():
            yield k
            yield from _walk_keys(v)
    elif isinstance(node, list):
        for v in node:
            yield from _walk_keys(v)


@pytest.fixture(autouse=True)
def _isolated(monkeypatch, tmp_path):
    """No noted live set / env pin; the runtime dir is a per-test tmp dir; no network."""
    monkeypatch.delenv(tft_set.ENV_PIN, raising=False)
    monkeypatch.setenv(tft_set.SETDATA_DIR_ENV, str(tmp_path / "runtime_setdata"))
    tft_set.clear_live_set()

    def _no_net(*a, **k):
        raise AssertionError("network used in a fixture-only test")

    monkeypatch.setattr(setdata_cache, "_default_fetch", _no_net)
    # RM-801: scope the urlopen fake to the module under test, never process-wide.
    bind_urlopen(monkeypatch, setdata_cache, _no_net)
    yield
    tft_set.clear_live_set()


def _runtime_file(tmp_path: Path, n: int, **extra) -> Path:
    doc = {"_set": n, "_origin": "lcu", "_complete": True, "_content_version": "v-test",
           "champions": [f"Unit{n}"], "all_traits": [f"Trait{n}"],
           "units": [{"apiName": f"U{n}", "name": f"Unit{n}", "cost": 1, "traits": [f"Trait{n}"]}],
           "traits": [{"apiName": f"T{n}", "name": f"Trait{n}", "breakpoints": [2, 4]}],
           "items": [], "augments": []}
    doc.update(extra)
    p = tmp_path / "runtime_setdata" / f"tft_set{n}_cdragon.json"
    _write(p, doc)
    return p


def _tracked(tmp_path: Path, n: int, **doc) -> Path:
    p = tmp_path / "data" / "meta" / f"tft_set{n}_cdragon.json"
    _write(p, {"_set": n, "champions": [f"Tracked{n}"], **doc})
    return p


# -- 1. resolver: union discovery, tracked wins --------------------------------

def test_setdata_dir_prefers_the_env_value_then_the_root(monkeypatch, tmp_path):
    assert tft_set.setdata_dir(root=tmp_path) == tmp_path / "runtime_setdata"
    monkeypatch.setenv(tft_set.SETDATA_DIR_ENV, "")
    assert tft_set.setdata_dir(root=tmp_path) == tmp_path / "data" / "tft" / "setdata"
    monkeypatch.delenv(tft_set.SETDATA_DIR_ENV)
    assert tft_set.setdata_dir(root=tmp_path) == tmp_path / "data" / "tft" / "setdata"
    assert tft_set.setdata_dir() == tft_set.ROOT / "data" / "tft" / "setdata"


def test_runtime_only_set_is_ingested_resolved_and_loadable(tmp_path):
    p = _runtime_file(tmp_path, 19)
    assert tft_set.ingested_sets(root=tmp_path) == [19]
    assert tft_set.resolve_set(19, root=tmp_path) == 19
    assert tft_set.resolve_set(root=tmp_path) == 19
    assert tft_set.cdragon_path(19, root=tmp_path) == p
    doc = tft_set.load_cdragon(19, root=tmp_path)
    assert doc["_set"] == 19 and doc["units"]
    assert tft_set.roster(19, root=tmp_path) == ["Unit19"]
    assert tft_set.trait_names(19, root=tmp_path) == ["Trait19"]


def test_discovery_is_the_union_of_meta_and_runtime(tmp_path):
    _write(tmp_path / "data" / "meta" / "tft_set17_meta.json", {"_set": 17})
    _tracked(tmp_path, 18)
    _runtime_file(tmp_path, 19)
    assert tft_set.ingested_sets(root=tmp_path) == [17, 18, 19]
    assert tft_set.default_set(root=tmp_path) == 19


def test_runtime_dir_only_counts_cdragon_extract_names(tmp_path):
    d = tmp_path / "runtime_setdata"
    _write(d / "tft_set19_meta.json", {"_set": 19})
    _write(d / "tft_set019_cdragon.json", {"_set": 19})
    _write(d / "tft_set0_cdragon.json", {"_set": 0})
    _write(d / "tft_set19_cdragon.json.tmp", {"_set": 19})
    (d / "tft_set20_cdragon.json").write_bytes(b"")
    assert tft_set.ingested_sets(root=tmp_path) == []
    assert tft_set.resolve_set(root=tmp_path) == tft_set.FALLBACK_SET


def test_tracked_file_wins_over_runtime_for_the_same_set(tmp_path):
    tracked = _tracked(tmp_path, 19)
    _runtime_file(tmp_path, 19)
    assert tft_set.cdragon_path(19, root=tmp_path) == tracked
    assert tft_set.load_cdragon(19, root=tmp_path)["champions"] == ["Tracked19"]
    assert tft_set.ingested_sets(root=tmp_path) == [19]


def test_cdragon_path_for_an_absent_set_stays_inside_data_meta(tmp_path):
    p = tft_set.cdragon_path(19, root=tmp_path)
    assert p.name == "tft_set19_cdragon.json" and not p.exists()
    assert tft_set.load_cdragon(19, root=tmp_path) == {}


def test_no_setdata_dir_changes_nothing(tmp_path):
    _tracked(tmp_path, 18)
    assert tft_set.ingested_sets(root=tmp_path) == [18]
    assert tft_set.resolve_set(root=tmp_path) == 18


# -- 2. resolve_set_strict (R6) and the a3 fact it documents -------------------

def test_strict_is_none_for_an_unknown_live_set_while_resolve_set_falls_back(tmp_path, caplog):
    _tracked(tmp_path, 18)
    assert tft_set.resolve_set_strict(19, root=tmp_path) is None
    with caplog.at_level(logging.WARNING, logger="rc.tft.set"):
        assert tft_set.resolve_set(19, root=tmp_path) == 18  # a3: unchanged, on purpose


def test_strict_serves_a_known_set_and_the_newest_when_no_candidate(tmp_path):
    _tracked(tmp_path, 17)
    _tracked(tmp_path, 18)
    assert tft_set.resolve_set_strict(17, root=tmp_path) == 17
    assert tft_set.resolve_set_strict(root=tmp_path) == 18
    assert tft_set.resolve_set_strict("TFTSet18", root=tmp_path) == 18


def test_strict_is_none_when_nothing_is_ingested(tmp_path):
    assert tft_set.resolve_set_strict(root=tmp_path) is None
    assert tft_set.resolve_set_strict(19, root=tmp_path) is None


def test_strict_sees_a_runtime_set(tmp_path):
    _tracked(tmp_path, 18)
    _runtime_file(tmp_path, 19)
    assert tft_set.resolve_set_strict(19, root=tmp_path) == 19


def test_strict_follows_the_candidate_order_with_no_fall_through(tmp_path, monkeypatch):
    _tracked(tmp_path, 18)
    # explicit live set beats the noted one and the env pin
    tft_set.note_live_set(18)
    monkeypatch.setenv(tft_set.ENV_PIN, "18")
    assert tft_set.resolve_set_strict(19, root=tmp_path) is None
    # noted live set (not ingested) -> None even though the env pin names an ingested set
    tft_set.clear_live_set()
    tft_set.note_live_set(19)
    assert tft_set.resolve_set_strict(root=tmp_path) is None
    # env pin alone
    tft_set.clear_live_set()
    assert tft_set.resolve_set_strict(root=tmp_path) == 18
    monkeypatch.setenv(tft_set.ENV_PIN, "19")
    assert tft_set.resolve_set_strict(root=tmp_path) is None


def test_strict_ignores_junk_candidates(tmp_path):
    _tracked(tmp_path, 18)
    for junk in ("../../x", True, 18.0, [18], "", 0, 1000):
        assert tft_set.resolve_set_strict(junk, root=tmp_path) == 18, junk


# -- 3. every existing resolve_set caller keeps its Set 18 behaviour -----------

def test_every_resolve_set_caller_still_gets_set_18_in_a_set_19_world():
    """RM-840 callers are NOT changed by S1 (R6 scope control): with a live Set 19
    noted and only 17 / 18 ingested they all still resolve 18 (documented a3)."""
    from dashboard import routes_tft
    from tft import tft_coach_engine, tft_data, tft_prompt, tft_state_reader
    from tft.cv import ocr_fields

    tft_set.note_live_set(19)
    assert tft_set.ingested_sets(root=REPO_ROOT)[-1] == 18, "repo must hold Set 18 as newest"
    assert tft_set.resolve_set(root=REPO_ROOT) == 18
    assert tft_coach_engine._resolved_set() == 18
    assert tft_data._set_id(None) == 18
    assert routes_tft._engine_set() == 18
    assert comps.load_set_data(None, root=REPO_ROOT).set_id == 18
    assert tft_prompt.set_profile(None, root=REPO_ROOT).set_number == 18
    assert ocr_fields.load_vocab() is not None
    assert tft_state_reader.round_schedule(root=REPO_ROOT) is not None


# -- 4. LCU parser: reproduces the tracked Set 18 extract ----------------------

def _lcu(n=18):
    fx = _fixture("lcu_set18_trimmed.json")
    return setdata_cache.from_lcu(fx["planner"], fx["champions"], fx["traits"], fx["items"], n)


def test_from_lcu_reproduces_tracked_costs_traits_and_breakpoints():
    out = _lcu()
    tracked = json.loads(TRACKED_18.read_text(encoding="utf-8"))
    t_units = {u["apiName"]: u for u in tracked["units"]}
    t_traits = {t["name"]: t for t in tracked["traits"]}
    fx_ids = [r["character_id"] for r in _fixture("lcu_set18_trimmed.json")["planner"]["TFTSet18"]]
    assert len(fx_ids) >= 10
    got = {u["apiName"]: u for u in out["units"]}
    assert sorted(got) == sorted(fx_ids)
    for api in fx_ids:
        assert got[api]["cost"] == t_units[api]["cost"], api
        assert got[api]["name"] == t_units[api]["name"], api
        assert got[api]["traits"] == t_units[api]["traits"], api
    assert {c for c in (u["cost"] for u in out["units"])} == {1, 2, 3, 4, 5}
    used = {t for u in out["units"] for t in u["traits"]}
    assert used and sorted(t["name"] for t in out["traits"]) == sorted(used)
    for t in out["traits"]:
        want = sorted({b for b in t_traits[t["name"]]["breakpoints"] if isinstance(b, int) and b > 0})
        assert t["breakpoints"] == want and want, t["name"]


def test_from_lcu_header_and_completeness():
    out = _lcu()
    assert out["_set"] == 18 and out["_origin"] == "lcu" and out["_complete"] is True
    assert "Riot" in out["_source"] and "League client" in out["_source"]
    assert isinstance(out["_fetched"], str) and len(out["_fetched"]) == 10
    assert not (set(_walk_keys(out)) & FORBIDDEN_TEXT_KEYS)


def test_from_lcu_never_mixes_in_another_set():
    out = _lcu()
    assert all(u["apiName"] != "TFT17_Decoy" for u in out["units"])
    assert all(t["apiName"] != "Decoy17" for t in out["traits"])
    assert setdata_cache.from_lcu(_fixture("lcu_set18_trimmed.json")["planner"], [], [], [], 19) is None


def test_from_lcu_items_recipes_augments_split():
    out = _lcu()
    assert out["items"], "fixture carries items"
    recipes = [i for i in out["items"] if i["composition"]]
    assert recipes and all(len(i["composition"]) == 2 for i in recipes)
    # a recipe given as integer ids resolves to item apis, one given as nameIds stays
    apis = {i["apiName"] for i in out["items"]}
    assert all(c in apis for i in recipes for c in i["composition"])
    assert out["augments"] and all("associatedTraits" in a for a in out["augments"])
    assert not ({a["apiName"] for a in out["augments"]} & apis)


def test_from_lcu_is_incomplete_without_trait_breakpoints():
    fx = _fixture("lcu_set18_trimmed.json")
    out = setdata_cache.from_lcu(fx["planner"], fx["champions"], [], fx["items"], 18)
    assert out is not None and out["_complete"] is False


def test_from_lcu_drops_units_without_a_shop_cost_and_survives_junk():
    planner = {"TFTSet18": [
        {"character_id": "A", "display_name": "A", "cost": 7, "traits": ["T"]},
        {"character_id": "B", "display_name": "B", "traits": ["T"]},
        {"character_id": "C", "display_name": "C", "cost": 2, "traits": ["T"]},
        "junk", None, {"no_id": 1},
    ]}
    traits = [{"trait_id": "T", "set": "TFTSet18", "display_name": "T",
               "conditional_trait_sets": [{"min_units": 2}]}]
    out = setdata_cache.from_lcu(planner, [], traits, [], 18)
    assert [u["apiName"] for u in out["units"]] == ["C"]
    for junk in (None, 5, "x", [], {}):
        assert setdata_cache.from_lcu(junk, junk, junk, junk, 18) is None


# -- 5. DDragon partial --------------------------------------------------------

def _dd(n=19):
    fx = _fixture("ddragon_set19_trimmed.json")
    return setdata_cache.from_ddragon(fx["champions"], fx["traits"], fx["items"], fx["augments"], n)


def test_from_ddragon_is_partial_ids_names_costs_only():
    out = _dd()
    assert out["_complete"] is False and out["_origin"] == "ddragon" and out["_set"] == 19
    assert "Data Dragon" in out["_source"]
    assert len(out["units"]) >= 10
    assert all(u["traits"] == [] for u in out["units"])
    assert all(1 <= u["cost"] <= 5 and u["name"] and u["apiName"] for u in out["units"])
    assert all(t["breakpoints"] == [] for t in out["traits"]) and out["traits"]
    assert out["_content_version"] == "16.23.1"
    assert out["items"] and out["augments"]


def test_from_ddragon_keeps_only_the_requested_sets_champions_and_traits():
    out = _dd()
    assert all(u["apiName"] != "DA_18_Decoy" for u in out["units"])
    assert {"DA_19_Ahri", "DA_Lillia19"} <= {u["apiName"] for u in out["units"]}
    assert _dd(18)["units"][0]["apiName"] == "DA_18_Decoy"
    assert _dd(7)["units"] == []


def test_from_ddragon_text_is_stripped():
    fx = _fixture("ddragon_set19_trimmed.json")
    assert any("description" in r for r in fx["augments"]["data"].values()), "fixture keeps the key shape"
    assert not (set(_walk_keys(_dd())) & FORBIDDEN_TEXT_KEYS)


def test_from_ddragon_survives_junk():
    out = setdata_cache.from_ddragon(None, [], "x", 5, 19)
    assert out["_complete"] is False and out["units"] == []


def test_ddragon_extract_reads_through_setdata():
    sd = comps.SetData.from_cdragon(_dd(), 19)
    assert sd.set_id == 19 and sd.unit_cost("DA_19_Ahri") == 4
    assert sd.unit_name("DA_19_Ahri") == "Ahri"
    assert sd.trait_breakpoints and all(v == () for v in sd.trait_breakpoints.values())


# -- 6. CommunityDragon raw ----------------------------------------------------

def _raw(n=19, with_mutator=True):
    return {
        "sets": {str(n): {
            "name": f"Set{n}",
            "champions": [
                {"apiName": "TFT_A", "name": "Alpha", "cost": 1, "traits": ["Fae"], "role": "x",
                 "stats": {"hp": 1}, "ability": {"desc": "text", "variables": []}},
                {"apiName": "TFT_B", "name": "Beta", "cost": 3, "traits": ["Fae", "Mage"]},
                {"apiName": "TFT_Monster", "name": "Monster", "cost": 9, "traits": ["Fae"]},
                {"apiName": "TFT_NoTrait", "name": "Plain", "cost": 2, "traits": []},
            ],
            "traits": [
                {"apiName": "TFT_Fae", "name": "Fae", "desc": "prose",
                 "effects": [{"minUnits": 2, "variables": {}}, {"minUnits": 4, "variables": {}}]},
                {"apiName": "TFT_Mage", "name": "Mage", "desc": "prose",
                 "effects": [{"minUnits": 3, "variables": {}}]},
            ],
        }},
        "setData": [{"mutator": f"TFTSet{n}" if with_mutator else "TFTSet18", "number": n,
                     "items": ["TFT_Item_X", "TFT_Item_C1", "TFT_Item_C2"],
                     "augments": ["TFT_Aug_1"]}],
        "items": [
            {"apiName": "TFT_Item_X", "name": "Crafted", "desc": "p", "composition": ["TFT_Item_C1", "TFT_Item_C2"]},
            {"apiName": "TFT_Item_C1", "name": "C1", "desc": "p", "composition": []},
            {"apiName": "TFT_Item_C2", "name": "C2", "desc": "p", "composition": []},
            {"apiName": "TFT_Aug_1", "name": "Aug", "desc": "p", "isAugment": True,
             "associatedTraits": ["Fae"]},
        ],
    }


def test_from_cdragon_raw_none_without_the_set_mutator():
    assert setdata_cache.from_cdragon_raw(_raw(19, with_mutator=False), 19) is None
    assert setdata_cache.from_cdragon_raw({}, 19) is None
    assert setdata_cache.from_cdragon_raw("junk", 19) is None


def test_from_cdragon_raw_reduces_to_the_contract_shape():
    out = setdata_cache.from_cdragon_raw(_raw(), 19, content_version="16.99.1", fetched="2026-12-06")
    assert out["_set"] == 19 and out["_origin"] == "cdragon" and out["_complete"] is True
    assert "CommunityDragon" in out["_source"]
    assert out["_content_version"] == "16.99.1" and out["_fetched"] == "2026-12-06"
    assert {u["apiName"] for u in out["units"]} == {"TFT_A", "TFT_B"}
    assert {t["name"]: t["breakpoints"] for t in out["traits"]} == {"Fae": [2, 4], "Mage": [3]}
    crafted = next(i for i in out["items"] if i["apiName"] == "TFT_Item_X")
    assert crafted["composition"] == ["TFT_Item_C1", "TFT_Item_C2"]
    assert out["augments"][0]["associatedTraits"] == ["Fae"]
    assert not (set(_walk_keys(out)) & (FORBIDDEN_TEXT_KEYS | {"ability", "stats", "effects"}))
    sd = comps.SetData.from_cdragon(out, 19)
    assert sd.trait_breakpoints["Fae"] == (2, 4) and sd.recipes["TFT_Item_X"]


# -- 7. refresh() with an injected fetch ---------------------------------------

LCU_PATHS = {
    "planner": "tftchampions-teamplanner.json", "champions": "tftchampions.json",
    "traits": "tfttraits.json", "items": "tftitems.json",
}


class FakeFetch:
    """kind, url_or_path -> bytes. Missing keys raise OSError (a dead source)."""

    def __init__(self, *, cdragon=None, lcu=None, ddragon=True, lcu_set="TFTSet18"):
        self.calls = []
        self.cdragon = cdragon
        self.lcu = lcu
        self.ddragon = ddragon
        self.lcu_set = lcu_set

    def __call__(self, kind, target):
        self.calls.append((kind, target))
        if kind == "cdragon":
            if self.cdragon is None:
                raise OSError("cdragon down")
            if "content-metadata" in target:
                return b'{"version": "16.99.1+branch.x"}'
            return json.dumps(self.cdragon).encode()
        if kind == "lcu":
            if self.lcu is None:
                raise OSError("no client")
            for key, tail in LCU_PATHS.items():
                if target.endswith(tail):
                    return json.dumps(self.lcu[key]).encode()
            raise OSError("unknown lcu path " + target)
        if kind == "ddragon":
            if not self.ddragon:
                raise OSError("ddragon down")
            fx = _fixture("ddragon_set19_trimmed.json")
            if target.endswith("versions.json"):
                return b'["16.23.1", "16.22.1"]'
            for key, tail in (("champions", "tft-champion"), ("traits", "tft-trait"),
                              ("items", "tft-item"), ("augments", "tft-augments")):
                if tail in target:
                    return json.dumps(fx[key]).encode()
        raise OSError("unexpected fetch " + kind + " " + target)

    def kinds(self):
        return [k for k, _ in self.calls]


def _lcu_payload():
    return _fixture("lcu_set18_trimmed.json")


def test_refresh_cdragon_complete_wins_and_stops(tmp_path):
    f = FakeFetch(cdragon=_raw(19), lcu=_lcu_payload())
    res = setdata_cache.refresh(19, root=tmp_path, fetch=f)
    assert res["origin"] == "cdragon" and res["complete"] is True and res["error"] is None
    assert res["set_id"] == 19
    assert "lcu" not in f.kinds() and "ddragon" not in f.kinds()
    assert Path(res["path"]) == tmp_path / "runtime_setdata" / "tft_set19_cdragon.json"
    doc = json.loads(Path(res["path"]).read_text(encoding="ascii"))
    assert doc["_content_version"] == "16.99.1+branch.x"
    assert tft_set.ingested_sets(root=tmp_path) == [19]


def test_refresh_falls_from_cdragon_to_lcu_when_the_mutator_is_missing(tmp_path):
    f = FakeFetch(cdragon=_raw(19, with_mutator=False), lcu=_lcu_payload())
    res = setdata_cache.refresh(18, root=tmp_path / "x", fetch=f)
    assert res["origin"] == "lcu" and res["complete"] is True
    assert f.kinds()[0] == "cdragon" and "lcu" in f.kinds() and "ddragon" not in f.kinds()


def test_refresh_falls_to_ddragon_partial_and_says_so(tmp_path):
    f = FakeFetch(cdragon=_raw(19, with_mutator=False), lcu=None)
    res = setdata_cache.refresh(19, root=tmp_path, fetch=f)
    assert res["origin"] == "ddragon" and res["complete"] is False
    assert f.kinds()[0] == "cdragon" and "lcu" in f.kinds() and "ddragon" in f.kinds()
    doc = json.loads(Path(res["path"]).read_text(encoding="ascii"))
    assert doc["_complete"] is False and doc["_origin"] == "ddragon"
    status = tft_set.setdata_status(19, root=tmp_path)
    assert status == {"set_id": 19, "origin": "runtime", "source": "ddragon", "complete": False,
                      "content_version": "16.23.1"}


def test_refresh_prefers_a_complete_lcu_over_a_partial_ddragon_even_when_listed_last(tmp_path):
    f = FakeFetch(cdragon=None, lcu=_lcu_payload())
    res = setdata_cache.refresh(18, root=tmp_path, fetch=f, sources=("ddragon", "lcu"))
    assert res["origin"] == "lcu" and res["complete"] is True


def test_refresh_sources_argument_limits_the_chain(tmp_path):
    f = FakeFetch(cdragon=_raw(19), lcu=_lcu_payload())
    res = setdata_cache.refresh(19, root=tmp_path, fetch=f, sources=("ddragon",))
    assert res["origin"] == "ddragon" and f.kinds() and set(f.kinds()) == {"ddragon"}


def test_refresh_all_sources_dead_writes_nothing_and_never_raises(tmp_path):
    f = FakeFetch(cdragon=None, lcu=None, ddragon=False)
    res = setdata_cache.refresh(19, root=tmp_path, fetch=f)
    assert res["origin"] is None and res["complete"] is False and res["path"] is None
    assert isinstance(res["error"], str) and res["error"]
    assert not (tmp_path / "runtime_setdata").exists()


def test_refresh_a_bad_set_number_is_an_error_row(tmp_path):
    for bad in ("../x", None, True, 0, 1000):
        res = setdata_cache.refresh(bad, root=tmp_path, fetch=FakeFetch())
        assert res["path"] is None and res["error"], bad


def test_refresh_never_replaces_a_tracked_set(tmp_path):
    _tracked(tmp_path, 19)
    f = FakeFetch(cdragon=_raw(19))
    res = setdata_cache.refresh(19, root=tmp_path, fetch=f)
    assert res["origin"] == "tracked" and res["path"] == str(tft_set.cdragon_path(19, root=tmp_path))
    assert f.calls == []
    assert not (tmp_path / "runtime_setdata").exists()


def test_refresh_never_downgrades_a_complete_runtime_file(tmp_path):
    p = _runtime_file(tmp_path, 19)
    before = p.read_bytes()
    f = FakeFetch(cdragon=None, lcu=None)
    res = setdata_cache.refresh(19, root=tmp_path, fetch=f)
    assert p.read_bytes() == before
    assert res["origin"] == "lcu" and res["complete"] is True and res["error"]


def test_refresh_replaces_a_partial_runtime_file_with_a_complete_one(tmp_path):
    setdata_cache.refresh(19, root=tmp_path, fetch=FakeFetch(cdragon=None, lcu=None))
    assert tft_set.setdata_status(19, root=tmp_path)["complete"] is False
    res = setdata_cache.refresh(19, root=tmp_path, fetch=FakeFetch(cdragon=_raw(19)))
    assert res["origin"] == "cdragon" and tft_set.setdata_status(19, root=tmp_path)["complete"] is True


def test_written_extract_is_ascii_lf_strict_json_without_prose(tmp_path):
    res = setdata_cache.refresh(19, root=tmp_path, fetch=FakeFetch(cdragon=_raw(19)))
    raw = Path(res["path"]).read_bytes()
    raw.decode("ascii")
    assert b"\r" not in raw and raw.endswith(b"\n")
    doc = json.loads(raw)
    assert not (set(_walk_keys(doc)) & FORBIDDEN_TEXT_KEYS)
    for key in ("_set", "_source", "_origin", "_complete", "_content_version", "_fetched",
                "units", "traits", "items", "augments"):
        assert key in doc, key
    assert doc["champions"] == ["Alpha", "Beta"] and doc["all_traits"] == ["Fae", "Mage"]
    assert doc["unit_costs"] == {"Alpha": 1, "Beta": 3}
    assert tft_set.roster(19, root=tmp_path) == ["Alpha", "Beta"]


def test_write_is_atomic_a_failed_replace_keeps_the_old_file(tmp_path, monkeypatch):
    p = _runtime_file(tmp_path, 19, _complete=False, _origin="ddragon")
    before = p.read_bytes()

    def boom(path, data):
        raise OSError("disk full")

    monkeypatch.setattr(setdata_cache, "_atomic_write", boom)
    res = setdata_cache.refresh(19, root=tmp_path, fetch=FakeFetch(cdragon=_raw(19)))
    assert p.read_bytes() == before
    assert res["error"] and "disk full" in res["error"]
    assert sorted(x.name for x in p.parent.iterdir()) == [p.name]


def test_atomic_write_leaves_no_scratch_file(tmp_path):
    setdata_cache.refresh(19, root=tmp_path, fetch=FakeFetch(cdragon=_raw(19)))
    names = [x.name for x in (tmp_path / "runtime_setdata").iterdir()]
    assert names == ["tft_set19_cdragon.json"]


def test_a_source_that_raises_a_non_oserror_is_a_skip_not_a_crash(tmp_path):
    class Odd(FakeFetch):
        def __call__(self, kind, target):
            if kind == "cdragon":
                return b"not json at all"
            return super().__call__(kind, target)

    res = setdata_cache.refresh(19, root=tmp_path, fetch=Odd(lcu=None))
    assert res["origin"] == "ddragon"


def test_refresh_output_loads_as_set_data(tmp_path):
    res = setdata_cache.refresh(19, root=tmp_path, fetch=FakeFetch(cdragon=_raw(19)))
    sd = comps.load_set_data(19, root=tmp_path)
    assert sd.set_id == 19 and set(sd.units) == {"TFT_A", "TFT_B"}
    assert res["complete"] is True


# -- 8. setdata_status ---------------------------------------------------------

def test_setdata_status_variants(tmp_path):
    assert tft_set.setdata_status(19, root=tmp_path) == {
        "set_id": 19, "origin": None, "source": None, "complete": False, "content_version": None}
    _runtime_file(tmp_path, 19)
    assert tft_set.setdata_status(19, root=tmp_path) == {
        "set_id": 19, "origin": "runtime", "source": "lcu", "complete": True,
        "content_version": "v-test"}
    _tracked(tmp_path, 19, _content_version="16.1.1")
    st = tft_set.setdata_status(19, root=tmp_path)
    assert st["origin"] == "tracked" and st["source"] == "cdragon" and st["complete"] is True
    assert st["content_version"] == "16.1.1"
    assert tft_set.setdata_status("junk", root=tmp_path)["set_id"] is None
    assert tft_set.setdata_status("junk", root=tmp_path)["origin"] is None


def test_setdata_status_of_the_tracked_set_18():
    st = tft_set.setdata_status(18, root=REPO_ROOT)
    assert st["origin"] == "tracked" and st["complete"] is True and st["set_id"] == 18
    assert st["content_version"]


# -- 9. hermetic suite pin, git guard ------------------------------------------

def test_conftest_pins_the_runtime_dir_away_from_the_checkout():
    assert tft_set.SETDATA_DIR_ENV == "RC_TFT_SETDATA_DIR"
    pinned = Path(os.environ[tft_set.SETDATA_DIR_ENV])  # the per-test env set above overrides
    assert pinned.name == "runtime_setdata"
    src = (REPO_ROOT / "tests" / "conftest.py").read_text(encoding="utf-8")
    assert 'os.environ["RC_TFT_SETDATA_DIR"]' in src


def test_conftest_pin_makes_a_planted_runtime_file_invisible(tmp_path):
    """The suite-level pin (before this module's per-test override): a file planted
    under the checkout's data/tft/setdata must not change ingested_sets()."""
    import subprocess

    code = (
        f"import sys; sys.path.insert(0, r'{REPO_ROOT}');"
        "import tests.conftest;"
        "from pathlib import Path; from tft import tft_set;"
        f"d = Path(r'{tmp_path}') / 'data' / 'tft' / 'setdata'; d.mkdir(parents=True);"
        "(d / 'tft_set19_cdragon.json').write_text('{\"_set\": 19, \"champions\": [\"X\"]}');"
        f"print(tft_set.ingested_sets(root=Path(r'{tmp_path}')))"
    )
    env = {k: v for k, v in os.environ.items() if k != tft_set.SETDATA_DIR_ENV}
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                         cwd=str(REPO_ROOT), env=env, timeout=120, check=False)
    assert out.returncode == 0, out.stderr[-600:]
    assert out.stdout.strip().splitlines()[-1] == "[]"


def test_no_tracked_set_19_extract_under_data_meta():
    _repo_walk.self_check()
    tracked = _repo_walk.repo_files(REPO_ROOT / "data" / "meta", ("tft_set*.json",))
    names = sorted(p.name for p in tracked)
    assert "tft_set18_cdragon.json" in names, "enumeration must be anchored"
    assert not [n for n in names if n.startswith("tft_set19_")], names
    index = _repo_walk.tracked_relpaths(str(REPO_ROOT))
    assert index and "data/meta/tft_set18_cdragon.json" in index, "index must be readable"
    assert not [p for p in index if p.startswith("data/tft/")]


def test_setdata_cache_module_has_no_import_time_network_or_text_keys():
    src = (REPO_ROOT / "tft" / "setdata_cache.py").read_text(encoding="ascii")  # 7-bit or it raises
    import ast

    tree = ast.parse(src)
    top_calls = [n for n in tree.body if isinstance(n, ast.Expr) and isinstance(n.value, ast.Call)]
    assert not top_calls
