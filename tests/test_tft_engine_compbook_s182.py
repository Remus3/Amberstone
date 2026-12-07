"""s182 S2 - the Comp Book builder (tft/engine/compbook.py).

Pins the rulings' contract (s182 section 3.2, R2, R12, section 4): source
precedence operator > own > lobby > solver with the fixed labels PINNED /
OWN-HISTORY / CLUSTER / UNTESTED, late-board Jaccard dedupe with the dropped
origin recorded in `merged`, carry items from observed votes only (unit ->
trait -> global -> none, never invented), stage boards, the operator comp
validator (each section-4 violation named), fit, the book version, and the
cold start: a book built from the TRACKED Set 18 extract with no curated
file, no own history and no lobby history still lists >= 5 UNTESTED comps.
"""
from __future__ import annotations

import copy
import json
import re
from pathlib import Path

import pytest

from tests import test_tft_meta_provenance_rm846 as rm846
from tft import engine as tft_engine
from tft.engine import compbook, comps, solver

REPO_ROOT = Path(__file__).resolve().parent.parent
FIXTURE = REPO_ROOT / "tests" / "fixtures" / "tft_compbook" / "synthetic_set.json"
SET18 = REPO_ROOT / "data" / "meta" / "tft_set18_cdragon.json"
HEX10 = re.compile(r"^[0-9a-f]{10}$")
ROUTE_ID_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}")  # dashboard/routes_tft.py _ID_RE

BOOK_KEYS = {"engine", "schema", "compbook_schema", "set_id", "set_content_version", "set_complete",
             "built_at", "version", "selected_comp_id", "sources", "solver_status", "comps",
             "data_basis"}  # s182 C4c: data_basis (additive)
COMP_KEYS = {"comp_id", "origin", "source_label", "label", "carry", "boards", "units", "trait_targets",
             "three_star", "sample", "merged", "notes",
             "inferred", "data_basis"}  # s182 C4c (additive)
CARRY_KEYS = {"unit_api", "name", "cost", "items", "item_names", "items_source",
              "item_sources", "items_basis"}  # s182 C4c (additive)


def _sd() -> comps.SetData:
    return comps.SetData.from_cdragon(json.loads(FIXTURE.read_text(encoding="utf-8")))


def _unit(api, items=(), star=1):
    return {"champion_api": api, "star": star, "items": list(items)}


def _record(mid, placement, units, set_id=97):
    return {"match_id": mid, "set_id": set_id, "placement": placement, "final_board": units}


def _book(**kw):
    sd = kw.pop("setdata", None) or _sd()
    args = {"set_id": 97, "content_version": "test-1", "set_complete": True, "catalogue": None,
            "lobby_catalogue": None, "built_at": 1765000000.0}
    args.update(kw)
    return compbook.build_compbook(sd, **args)


# ------------------------------------------------------------------ constants

def test_constants():
    assert compbook.COMPBOOK_SCHEMA == 1
    assert compbook.COMPBOOK_LIMIT == 12
    assert compbook.DEDUPE_JACCARD == 0.7
    assert compbook.ORIGINS == ("operator", "own", "lobby", "solver")
    assert compbook.SOURCE_LABELS == {"operator": "PINNED", "own": "OWN-HISTORY", "lobby": "CLUSTER",
                                      "solver": "UNTESTED"}


def test_provenance_constants_equal_the_rm846_guard():
    assert compbook.RC_OWN == rm846.RC_OWN
    assert compbook.DESCRIPTOR_RE.pattern == rm846.DESCRIPTOR_RE.pattern
    assert compbook.DESCRIPTOR_RE.flags == rm846.DESCRIPTOR_RE.flags
    assert compbook.HOST_RE.pattern == rm846.HOST_RE.pattern
    assert compbook.HOST_RE.flags == rm846.HOST_RE.flags
    assert compbook.STAT_KEYS == rm846.STAT_KEYS
    assert set(compbook.CURATED_SOURCE_MARKERS) <= set(rm846.RC_OWN)


# ------------------------------------------------------------- item votes / R12

BOARDS = [
    [_unit("U_Sable", ["I_Edge", "I_Fury", "C_Blade"]), _unit("U_Wren", ["I_Staff"])],
    [_unit("U_Sable", ["I_Edge", "I_EmberEmblem", "I_Triad", "I_Relic"]), _unit("U_Nyx", ["I_Focus"])],
    [_unit("U_Hale", ["I_Rush", "I_Rush"]), _unit("U_Gil", ["I_Heart", "I_Aegis", "I_Heart"])],
]


def test_item_votes_count_completed_items_only():
    votes = compbook.item_votes(BOARDS, _sd())
    assert votes["U_Sable"] == {"I_Edge": 2, "I_Fury": 1}  # no component, emblem, 3-part or recipe-less
    assert votes["U_Wren"] == {"I_Staff": 1}
    assert votes["U_Hale"] == {"I_Rush": 2}
    assert votes["U_Gil"] == {"I_Aegis": 1, "I_Heart": 2}
    assert compbook.item_votes([], _sd()) == {}
    # RM-616 EoG unit rows (character_id, items of {name_id, name}) vote by item id
    eog = [[{"character_id": "U_Sable", "star": 2, "cost": 4,
             "items": [{"name_id": "I_Edge", "name": "Edge"}, {"name_id": "C_Bow", "name": "Bow"}]}]]
    assert compbook.item_votes(eog, _sd()) == {"U_Sable": {"I_Edge": 1}}
    assert compbook.item_votes([[{"junk": 1}], None, "x"], _sd()) == {}


def test_carry_items_from_the_unit_itself():
    sd = _sd()
    votes = {"U_Sable": {"I_Edge": 5, "I_Fury": 2, "I_Staff": 2, "I_Aegis": 1}}
    assert compbook.carry_items("U_Sable", votes, sd) == (["I_Edge", "I_Fury", "I_Staff"], "unit")


def test_carry_items_fill_from_trait_mates_then_globally():
    sd = _sd()
    # Sable is Ember + Shade. Wren (Ember) shares a trait; Gil (Frost/Bastion) shares none.
    votes = {"U_Sable": {"I_Edge": 1}, "U_Wren": {"I_Staff": 3}, "U_Gil": {"I_Heart": 9}}
    assert compbook.carry_items("U_Sable", votes, sd) == (["I_Edge", "I_Staff", "I_Heart"], "global")
    votes = {"U_Wren": {"I_Staff": 3, "I_Focus": 3, "I_Rush": 1}}
    assert compbook.carry_items("U_Sable", votes, sd) == (["I_Focus", "I_Staff", "I_Rush"], "trait")
    votes = {"U_Gil": {"I_Heart": 2, "I_Aegis": 2}}
    assert compbook.carry_items("U_Sable", votes, sd) == (["I_Aegis", "I_Heart"], "global")


def test_carry_items_never_invents():
    sd = _sd()
    assert compbook.carry_items("U_Sable", {}, sd) == ([], "none")
    assert compbook.carry_items("U_Sable", None, sd) == ([], "none")
    # a vote for a non-completed item is not evidence of a completed one
    assert compbook.carry_items("U_Sable", {"U_Sable": {"C_Blade": 4, "I_Unknown": 3}}, sd) == ([], "none")


# ------------------------------------------------------------------ stages

def test_stage_boards_shape_and_order():
    sd = _sd()
    late = ["U_Yew", "U_Wren", "U_Sable", "U_Moss", "U_Hale", "U_Fen", "U_Ash", "U_Tarn"]
    st = compbook.stage_boards(late, sd, primary_trait="Ember")
    assert st["late"] == late
    assert 1 <= len(st["early"]) <= 4 and 1 <= len(st["mid"]) <= 6
    assert all((sd.unit_cost(a) or 9) <= 2 for a in st["early"])
    assert all((sd.unit_cost(a) or 9) <= 3 for a in st["mid"])
    for stage in ("early", "mid"):
        rows = st[stage]
        assert rows == sorted(rows, key=lambda a: (sd.unit_cost(a), a))
        assert len({solver.unit_family(sd.unit_name(a)) for a in rows}) == len(rows)
    assert set(st["early"]) & set(late)  # early starts from the late board's cheap units
    assert compbook.stage_boards(list(late), sd, primary_trait="Ember") == st


def test_stage_boards_fill_early_from_the_primary_trait():
    sd = _sd()
    late = ["U_Yew", "U_Wren", "U_Sable", "U_Moss"]  # no unit of cost <= 2
    st = compbook.stage_boards(late, sd, primary_trait="Ember")
    assert st["early"] == ["U_Ash", "U_Fen", "U_Hale"]  # every cost <= 2 Ember unit, cost asc
    assert set(st["early"]) <= set(st["mid"])
    assert "U_Moss" in st["mid"]


# ------------------------------------------------------------------ curated

EXAMPLE = {
    "_source": "operator-measured: my own Set 19 games (RM-616 records), Riot set-data ids only",
    "schema": 1,
    "set_id": 19,
    "comps": [{
        "comp_id": "op-ahri-line",
        "label": "Ahri line (own games)",
        "carry": {"unit_api": "DA_19_Ahri",
                  "items": ["DA_RabadonsDeathcap", "DA_BlueBuff", "DA_JeweledGauntlet"]},
        "boards": {
            "early": ["DA_Lillia19", "DA_Neeko19", "DA_Gragas19", "DA_Annie19"],
            "mid": ["DA_Lillia19", "DA_Neeko19", "DA_Gragas19", "DA_Evelynn19", "DA_Kaisa19", "DA_19_Ahri"],
            "late": ["DA_Lillia19", "DA_Neeko19", "DA_Gragas19", "DA_Evelynn19", "DA_Kaisa19", "DA_19_Ahri",
                     "DA_Leona19", "DA_AkaliKDA19", "DA_DrMundo19"],
        },
        "three_star": ["DA_Lillia19"],
        "notes": "Line from my own Set 19 games, 2026-12-05",
    }],
}

_EX_UNITS = [("DA_Lillia19", 1, ["Alpha", "Beta"]), ("DA_Neeko19", 1, ["Alpha"]), ("DA_Gragas19", 2, ["Beta"]),
             ("DA_Annie19", 1, ["Gamma"]), ("DA_Evelynn19", 3, ["Alpha", "Gamma"]), ("DA_Kaisa19", 3, ["Beta"]),
             ("DA_19_Ahri", 4, ["Alpha"]), ("DA_Leona19", 2, ["Gamma"]), ("DA_AkaliKDA19", 4, ["Gamma"]),
             ("DA_DrMundo19", 2, ["Beta"])]
EX_DOC = {
    "_set": 19,
    "units": [{"apiName": a, "name": f"Name{i}", "cost": c, "traits": t} for i, (a, c, t) in enumerate(_EX_UNITS)],
    "traits": [{"apiName": "T_A", "name": "Alpha", "breakpoints": [2, 4]},
               {"apiName": "T_B", "name": "Beta", "breakpoints": [2, 4]},
               {"apiName": "T_G", "name": "Gamma", "breakpoints": [3]}],
    "items": [{"apiName": "C_X", "name": "X", "composition": []},
              {"apiName": "C_Y", "name": "Y", "composition": []},
              {"apiName": "DA_RabadonsDeathcap", "name": "Item One", "composition": ["C_X", "C_X"]},
              {"apiName": "DA_BlueBuff", "name": "Item Two", "composition": ["C_Y", "C_Y"]},
              {"apiName": "DA_JeweledGauntlet", "name": "Item Three", "composition": ["C_X", "C_Y"]}],
}


def _ex_sd():
    return comps.SetData.from_cdragon(EX_DOC)


def test_validate_curated_accepts_the_rulings_example():
    rows, problems = compbook.validate_curated(copy.deepcopy(EXAMPLE), _ex_sd())
    assert problems == []
    assert len(rows) == 1
    row = rows[0]
    assert set(row) == COMP_KEYS
    assert row["comp_id"] == "op-ahri-line"
    assert row["origin"] == "operator" and row["source_label"] == "PINNED"
    assert row["label"] == "Ahri line (own games)"
    assert row["carry"]["unit_api"] == "DA_19_Ahri"
    assert row["carry"]["items"] == ["DA_RabadonsDeathcap", "DA_BlueBuff", "DA_JeweledGauntlet"]
    assert row["carry"]["item_names"] == ["Item One", "Item Two", "Item Three"]
    assert row["carry"]["items_source"] == "operator"
    assert row["boards"]["late"] == EXAMPLE["comps"][0]["boards"]["late"]
    assert row["three_star"] == ["DA_Lillia19"]
    assert row["sample"] is None and row["merged"] == []
    assert row["notes"] == "Line from my own Set 19 games, 2026-12-05"
    every = set(row["boards"]["early"]) | set(row["boards"]["mid"]) | set(row["boards"]["late"])
    assert set(row["units"]) == every | {"DA_19_Ahri"}
    # trait targets are computed from the late board (Alpha 4 units: Lillia Neeko Evelynn Ahri)
    assert {"trait": "Alpha", "count": 4, "breakpoint": 4} in row["trait_targets"]


def _mutated(path, value):
    doc = copy.deepcopy(EXAMPLE)
    node = doc
    for key in path[:-1]:
        node = node[key]
    if value is _DELETE:
        del node[path[-1]]
    else:
        node[path[-1]] = value
    return doc


_DELETE = object()

DOC_LEVEL = [
    ((("_source",), _DELETE), "source_missing"),
    ((("_source",), "my comps"), "source_not_rc_own"),
    ((("_source",), "operator-measured from example.gg"), "source_names_host"),
    ((("_source",), "operator-measured, after guide site W"), "source_names_descriptor"),
    ((("_source",), "operator-measured from ://x"), "source_names_host"),
    ((("schema",), 2), "bad_schema"),
    ((("set_id",), 18), "set_id_mismatch"),
    ((("comps",), "nope"), "comps_not_a_list"),
    ((("top4_rate",), 0.8), "stat_key:top4_rate"),
]


@pytest.mark.parametrize(("change", "code"), DOC_LEVEL)
def test_validate_curated_rejects_a_bad_document(change, code):
    rows, problems = compbook.validate_curated(_mutated(*change), _ex_sd())
    assert rows == []
    assert any(code in p for p in problems), problems


def test_validate_curated_rejects_a_non_object():
    assert compbook.validate_curated(None, _ex_sd()) == ([], ["not_an_object"])
    assert compbook.validate_curated([1], _ex_sd()) == ([], ["not_an_object"])


COMP_LEVEL = [
    ((0, "comp_id"), "Op-Bad", "bad_comp_id"),
    ((0, "comp_id"), "op-" + "x" * 41, "bad_comp_id"),
    ((0, "label"), "x" * 41, "bad_label"),
    ((0, "label"), "caf" + chr(0xE9), "bad_label"),
    ((0, "carry"), {"unit_api": "DA_Nobody", "items": []}, "unknown_carry"),
    ((0, "carry"), {"unit_api": "DA_19_Ahri", "items": ["DA_BlueBuff"] * 4}, "bad_items"),
    ((0, "carry"), {"unit_api": "DA_19_Ahri", "items": ["DA_NoItem"]}, "unknown_item"),
    ((0, "boards", "early"), [], "bad_board:early"),
    ((0, "boards", "mid"), ["DA_Neeko19", "DA_Lillia19", "DA_Gragas19", "DA_Annie19", "DA_Evelynn19",
                            "DA_Kaisa19", "DA_19_Ahri", "DA_Leona19", "DA_AkaliKDA19"], "bad_board:mid"),
    ((0, "boards", "late"), ["DA_Nobody"], "unknown_unit"),
    ((0, "boards", "late"), ["DA_Lillia19", "DA_Lillia19"], "duplicate_unit:late"),
    ((0, "three_star"), ["DA_Annie19x"], "bad_three_star"),
    ((0, "notes"), "y" * 121, "bad_notes"),
    ((0, "notes"), "see example.gg", "bad_notes"),
    ((0, "avg_placement"), 3.1, "stat_key:avg_placement"),
    ((0, "boards", "games_played"), 3, "stat_key:games_played"),
]


@pytest.mark.parametrize(("path", "value", "code"), COMP_LEVEL)
def test_validate_curated_drops_a_bad_comp_and_names_it(path, value, code):
    doc = copy.deepcopy(EXAMPLE)
    good = copy.deepcopy(doc["comps"][0])
    good["comp_id"] = "op-second"
    doc["comps"].append(good)
    node = doc["comps"]
    for key in path[:-1]:
        node = node[key]
    node[path[-1]] = value
    rows, problems = compbook.validate_curated(doc, _ex_sd())
    assert [r["comp_id"] for r in rows] == ["op-second"], problems  # the rest of the file still loads
    assert any(code in p for p in problems), problems


def test_validate_curated_rejects_a_duplicate_id_and_caps_the_list():
    doc = copy.deepcopy(EXAMPLE)
    doc["comps"].append(copy.deepcopy(doc["comps"][0]))
    rows, problems = compbook.validate_curated(doc, _ex_sd())
    assert [r["comp_id"] for r in rows] == ["op-ahri-line"]
    assert any("duplicate_comp_id" in p for p in problems)
    doc = copy.deepcopy(EXAMPLE)
    base = doc["comps"][0]
    doc["comps"] = [dict(copy.deepcopy(base), comp_id=f"op-c{i}") for i in range(14)]
    rows, problems = compbook.validate_curated(doc, _ex_sd())
    assert len(rows) == compbook.COMPBOOK_LIMIT
    assert any("too_many_comps" in p for p in problems)


def test_validate_curated_default_label_and_no_traits_on_partial_data():
    doc = copy.deepcopy(EXAMPLE)
    del doc["comps"][0]["label"]
    rows, _ = compbook.validate_curated(doc, _ex_sd())
    assert rows[0]["label"] == "Alpha 4 + Beta 4"
    partial = copy.deepcopy(EX_DOC)
    for t in partial["traits"]:
        t["breakpoints"] = []
    rows, problems = compbook.validate_curated(copy.deepcopy(EXAMPLE), comps.SetData.from_cdragon(partial))
    assert problems == [] and rows[0]["trait_targets"] == []


# ------------------------------------------------------------------ fit / version

def test_fit_is_the_late_board_jaccard():
    comp = {"boards": {"late": ["A", "B", "C", "D"]}}
    assert compbook.fit(["A", "B", "C", "D"], comp) == 1.0
    assert compbook.fit(["A", "B"], comp) == 0.5
    assert compbook.fit([], comp) == 0.0
    assert compbook.fit(["A", 5, None], {"boards": None}) == 0.0
    assert compbook.fit(["E"], comp) == 0.0


def test_book_version_is_stable_and_moves_with_the_selection():
    book = _book()
    v1 = compbook.book_version(book, None)
    assert HEX10.match(v1)
    assert compbook.book_version(copy.deepcopy(book), None) == v1
    v2 = compbook.book_version(book, book["comps"][0]["comp_id"])
    assert HEX10.match(v2) and v2 != v1
    assert book["version"] == v1


# ------------------------------------------------------------------ the book

def _own_records(units, prefix, n=3, placements=(1, 2, 3)):
    return [_record(f"{prefix}{i}", placements[i % len(placements)], units) for i in range(n)]


def test_book_shape_and_labels_with_no_history():
    book = _book()
    assert set(book) == BOOK_KEYS
    assert book["engine"] == tft_engine.ENGINE_NAME and book["schema"] == tft_engine.ENGINE_SCHEMA
    assert book["compbook_schema"] == 1 and book["set_id"] == 97
    assert book["set_content_version"] == "test-1" and book["set_complete"] is True
    assert book["built_at"] == 1765000000.0 and book["selected_comp_id"] is None
    assert book["solver_status"] == "ok"
    rows = book["comps"]
    assert len(rows) >= 5
    assert book["sources"] == {"operator": 0, "own": 0, "lobby": 0, "solver": len(rows)}
    sd = _sd()
    for row in rows:
        assert set(row) == COMP_KEYS
        assert set(row["carry"]) == CARRY_KEYS
        assert row["origin"] == "solver" and row["source_label"] == "UNTESTED"
        assert row["sample"] is None and row["notes"] == ""
        assert row["comp_id"].startswith("s-") and HEX10.match(row["comp_id"][2:])
        assert set(row["boards"]) == {"early", "mid", "late"}
        assert all(row["boards"][s] for s in ("early", "mid", "late"))
        apis = set(row["boards"]["early"]) | set(row["boards"]["mid"]) | set(row["boards"]["late"])
        assert set(row["units"]) == apis | {row["carry"]["unit_api"]}
        for api, info in row["units"].items():
            assert info == {"name": sd.unit_name(api), "cost": sd.unit_cost(api)}
        tt = row["trait_targets"]
        assert row["label"] == " + ".join(f"{t['trait']} {t['count']}" for t in tt[:2])
        assert row["carry"]["items"] == [] and row["carry"]["items_source"] == "none"
    assert len({r["comp_id"] for r in rows}) == len(rows)


def test_book_is_deterministic():
    assert _book() == _book()


def test_precedence_dedupe_and_merged():
    sd = _sd()
    solved = solver.solve(sd)
    top = solved[0]["units"]
    own_boards = [_unit(a, ["I_Edge", "I_Fury", "I_Staff"] if a == solved[0]["carry"] else []) for a in top]
    own_cat = comps.build_catalogue(_own_records(own_boards, "own-"), sd)
    lobby_units = [_unit(a) for a in ("U_Ash", "U_Brin", "U_Cobb", "U_Dax", "U_Elm", "U_Fen", "U_Gil", "U_Ivo")]
    lobby_cat = comps.build_catalogue(_own_records(lobby_units, "lob-", placements=(5, 6, 7)), sd)
    curated = [{
        "comp_id": "op-mine", "origin": "operator", "source_label": "PINNED", "label": "Mine",
        "carry": {"unit_api": "U_Xan", "name": "Xan", "cost": 5, "items": [], "item_names": [],
                  "items_source": "operator"},
        "boards": {"early": ["U_Dax"], "mid": ["U_Dax", "U_Kip"], "late": ["U_Dax", "U_Kip", "U_Xan", "U_Vale"]},
        "units": {a: {"name": sd.unit_name(a), "cost": sd.unit_cost(a)} for a in ("U_Dax", "U_Kip", "U_Xan",
                                                                                 "U_Vale")},
        "trait_targets": [], "three_star": [], "sample": None, "merged": [], "notes": "mine"}]
    votes = compbook.item_votes([[*own_boards]], sd)
    book = _book(catalogue=own_cat, lobby_catalogue=lobby_cat, curated=curated, votes=votes)
    rows = book["comps"]
    origins = [r["origin"] for r in rows]
    assert origins == sorted(origins, key=compbook.ORIGINS.index)  # precedence order
    assert origins[:3] == ["operator", "own", "lobby"]
    assert [r["source_label"] for r in rows[:3]] == ["PINNED", "OWN-HISTORY", "CLUSTER"]
    own = rows[1]
    assert own["merged"] == ["solver"]  # the solver's identical board folded into the own comp
    assert own["sample"] == {"games": 3, "top4_games": 3, "avg_placement": 2.0, "top4_rate": 1.0,
                             "insufficient": False}
    assert own["comp_id"] == own_cat["comps"][0]["comp_id"]
    assert sorted(own["boards"]["late"]) == sorted(top)
    assert own["carry"]["unit_api"] == solved[0]["carry"]
    assert own["carry"]["items_source"] == "unit"
    assert own["carry"]["items"] == ["I_Edge", "I_Fury", "I_Staff"]
    lob = rows[2]
    assert lob["comp_id"].startswith("l-") and HEX10.match(lob["comp_id"][2:])
    assert lob["sample"]["games"] == 3
    assert all(comps.jaccard(r["boards"]["late"], top) < 0.7 for r in rows if r["origin"] == "solver")
    assert book["sources"] == {o: origins.count(o) for o in compbook.ORIGINS}
    assert len(rows) <= compbook.COMPBOOK_LIMIT
    for row in rows:
        assert ROUTE_ID_RE.fullmatch(row["comp_id"]), row["comp_id"]


def test_operator_comp_takes_the_matching_own_sample():
    sd = _sd()
    late = ["U_Sable", "U_Wren", "U_Yew", "U_Moss", "U_Hale", "U_Fen", "U_Ash", "U_Tarn"]
    own_cat = comps.build_catalogue(_own_records([_unit(a) for a in late], "own-"), sd)
    rows, problems = compbook.validate_curated({
        "_source": "rc-authored test comp", "schema": 1, "set_id": 97,
        "comps": [{"comp_id": "op-ember", "carry": {"unit_api": "U_Yew", "items": []},
                   "boards": {"early": ["U_Ash"], "mid": ["U_Ash", "U_Moss"], "late": late}}]}, sd)
    assert problems == []
    book = _book(catalogue=own_cat, curated=rows)
    first = book["comps"][0]
    assert first["comp_id"] == "op-ember" and first["merged"][0] == "own"  # a solver board may fold in too
    assert first["sample"]["games"] == 3
    assert book["sources"]["own"] == 0


def test_limit_cuts_the_lowest_precedence_first():
    book = _book(limit=3)
    assert len(book["comps"]) == 3
    assert _book(limit=0)["comps"] == []


def test_lobby_clusters_under_the_floor_are_left_out():
    sd = _sd()
    lobby_units = [_unit(a) for a in ("U_Ash", "U_Brin", "U_Cobb", "U_Dax", "U_Elm", "U_Fen", "U_Gil", "U_Ivo")]
    lobby_cat = comps.build_catalogue(_own_records(lobby_units, "lob-", n=1), sd)
    book = _book(lobby_catalogue=lobby_cat)
    assert book["sources"]["lobby"] == 0


def test_no_trait_data_still_serves_history():
    doc = json.loads(FIXTURE.read_text(encoding="utf-8"))
    for t in doc["traits"]:
        t["breakpoints"] = []
    sd = comps.SetData.from_cdragon(doc)
    own_cat = comps.build_catalogue(_own_records([_unit(a) for a in ("U_Sable", "U_Wren")], "own-"), sd)
    book = _book(setdata=sd, set_complete=False, catalogue=own_cat)
    assert book["solver_status"] == "no_trait_data"
    assert [r["origin"] for r in book["comps"]] == ["own"]
    assert book["comps"][0]["trait_targets"] == []
    assert book["comps"][0]["label"]  # carry name when no traits


def _strings(node):
    if isinstance(node, str):
        yield node
    elif isinstance(node, dict):
        for k, v in node.items():
            yield k
            yield from _strings(v)
    elif isinstance(node, (list, tuple)):
        for v in node:
            yield from _strings(v)


def test_cold_start_book_on_the_tracked_set18_extract():
    doc = json.loads(SET18.read_text(encoding="utf-8"))
    sd = comps.SetData.from_cdragon(doc)
    book = compbook.build_compbook(sd, set_id=18, content_version=doc.get("_content_version"), set_complete=True,
                                   catalogue=None, lobby_catalogue=None, curated=(), votes=None, built_at=1.0)
    rows = book["comps"]
    assert len(rows) >= 5
    assert all(r["source_label"] == "UNTESTED" for r in rows)
    for row in rows:
        assert row["carry"]["unit_api"] in row["boards"]["late"]
        assert all(row["boards"][s] for s in ("early", "mid", "late"))
        assert row["trait_targets"]
    name = tft_engine.ENGINE_NAME.lower()
    rest = {k: v for k, v in book.items() if k != "engine"}
    assert not [s for s in _strings(rest) if name in s.lower()]
