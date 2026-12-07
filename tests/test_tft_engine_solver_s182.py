"""s182 S2 - the trait-breakpoint solver (tft/engine/solver.py).

The solver turns set data alone (units with cost and traits, trait
breakpoints) into UNTESTED comps, so the Comp Book has a list on patch day
with zero own history. These tests pin its contract (rulings s182 section
3.2): deterministic (same input, any input order, same output), bounded
(a worst-case set solves inside a time bound), every comp a full board of
shop units with one api per unit name that reaches at least one breakpoint,
and the cold-start proof on the TRACKED Set 18 extract.

Logic tests use the hand-written fixture tests/fixtures/tft_compbook/
synthetic_set.json (invented names, no game text), so a re-fetch of real set
data never moves their expectations.
"""
from __future__ import annotations

import copy
import json
import time
from pathlib import Path

import pytest

from tests._timing_budget import fleet_test_guard
from tft.engine import comps, solver

REPO_ROOT = Path(__file__).resolve().parent.parent
FIXTURE = REPO_ROOT / "tests" / "fixtures" / "tft_compbook" / "synthetic_set.json"
SET18 = REPO_ROOT / "data" / "meta" / "tft_set18_cdragon.json"


def _doc() -> dict:
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def _sd(doc=None) -> comps.SetData:
    return comps.SetData.from_cdragon(doc if doc is not None else _doc())


def _family(sd: comps.SetData, api: str) -> str:
    return solver.unit_family(sd.unit_name(api))


@pytest.fixture(scope="module")
def synth_comps():
    out = solver.solve(_sd())
    assert len(out) >= 5, out  # anchor: an empty solve would pass every per-comp check below
    return out


def test_constants():
    assert solver.SOLVER_LIMIT == 8
    assert solver.BOARD_SIZE == 8


def test_fixture_is_the_documented_shape():
    doc = _doc()
    shop = [u for u in doc["units"] if isinstance(u.get("cost"), int) and 1 <= u["cost"] <= 5]
    assert len(shop) >= 24
    multi = [t for t in doc["traits"] if any(b >= 2 for b in t["breakpoints"])]
    assert len(multi) >= 8
    assert any(len(i["composition"]) == 2 for i in doc["items"])
    assert FIXTURE.read_bytes().isascii()


def test_solve_is_deterministic(synth_comps):
    assert solver.solve(_sd()) == synth_comps


def test_solve_ignores_input_order(synth_comps):
    doc = _doc()
    shuffled = copy.deepcopy(doc)
    shuffled["units"] = list(reversed(shuffled["units"]))
    shuffled["traits"] = shuffled["traits"][3:] + shuffled["traits"][:3]
    shuffled["items"] = list(reversed(shuffled["items"]))
    for row in shuffled["units"]:
        row["traits"] = list(reversed(row["traits"]))
    assert solver.solve(_sd(shuffled)) == synth_comps


def test_every_comp_is_a_full_board_of_shop_units(synth_comps):
    sd = _sd()
    for comp in synth_comps:
        units = comp["units"]
        assert len(units) == solver.BOARD_SIZE, comp
        families = [_family(sd, a) for a in units]
        assert len(set(families)) == len(families), comp  # one api per unit name
        for api in units:
            assert 1 <= (sd.unit_cost(api) or 0) <= 5, api
        assert "U_Wisp" not in units  # no cost = not a shop unit


def test_every_comp_reaches_a_breakpoint_and_names_its_targets(synth_comps):
    for comp in synth_comps:
        targets = comp["trait_targets"]
        assert targets, comp
        for t in targets:
            assert set(t) == {"trait", "count", "breakpoint"}
            assert t["count"] >= t["breakpoint"] >= 2, t
        assert targets[0]["trait"] == comp["primary_trait"]
        assert isinstance(comp["score"], float)


def test_carry_is_the_top_cost_unit_of_the_primary_trait(synth_comps):
    sd = _sd()
    for comp in synth_comps:
        holders = [a for a in comp["units"] if comp["primary_trait"] in sd.units[a].traits]
        best = min(holders, key=lambda a: (-(sd.unit_cost(a) or 0), a))
        assert comp["carry"] == best, comp


def test_output_is_sorted_and_deduped(synth_comps):
    keys = [(-c["score"], sorted(c["units"])) for c in synth_comps]
    assert keys == sorted(keys)
    for i, a in enumerate(synth_comps):
        for b in synth_comps[i + 1:]:
            assert comps.jaccard(a["units"], b["units"]) < 0.7, (a, b)


def test_limit_and_board_size_are_honoured():
    sd = _sd()
    assert len(solver.solve(sd, limit=3)) == 3
    small = solver.solve(sd, board_size=6)
    assert small
    assert all(len(c["units"]) == 6 for c in small)
    assert solver.solve(sd, limit=0) == []


def test_no_breakpoints_means_no_comps():
    doc = _doc()
    for t in doc["traits"]:
        t["breakpoints"] = []
    assert solver.solve(_sd(doc)) == []
    assert solver.solve(comps.SetData.from_cdragon({})) == []


def test_unique_only_traits_seed_nothing():
    doc = _doc()
    for t in doc["traits"]:
        t["breakpoints"] = [1]
    assert solver.solve(_sd(doc)) == []


def test_solver_holds_no_unit_twice_by_name():
    # U_Mirra and U_Mirra_Alt share the display name: never both on one board.
    for comp in solver.solve(_sd(), limit=50):
        assert not {"U_Mirra", "U_Mirra_Alt"} <= set(comp["units"]), comp


def test_unit_family_strips_a_variant_suffix():
    assert solver.unit_family("Lumen (Ember)") == "lumen"
    assert solver.unit_family("Lumen") == "lumen"
    assert solver.unit_family("") == ""


def _worst_case_doc(n_units=160, n_traits=64, per_unit=4) -> dict:
    # Arithmetic, not random: a dense set where every trait has six tiers and
    # every unit carries four traits, far past any real set's size.
    traits = [{"apiName": f"T_{i:03d}", "name": f"Tr{i:03d}", "breakpoints": [2, 3, 4, 5, 6, 8]}
              for i in range(n_traits)]
    units = []
    for i in range(n_units):
        names = sorted({f"Tr{(i * (k + 3) + k * 7) % n_traits:03d}" for k in range(per_unit)})
        units.append({"apiName": f"U_{i:03d}", "name": f"Unit{i:03d}", "cost": 1 + i % 5, "traits": names})
    return {"_set": 96, "units": units, "traits": traits, "items": []}


def test_worst_case_is_bounded_in_time():
    sd = comps.SetData.from_cdragon(_worst_case_doc())
    start = time.perf_counter()
    out = solver.solve(sd, board_size=10, limit=8)
    elapsed = time.perf_counter() - start
    assert out and len(out) <= 8
    assert elapsed < fleet_test_guard.budget(5.0), f"solver took {elapsed:.2f}s on the worst-case fixture"


def test_cold_start_on_the_tracked_set18_extract():
    doc = json.loads(SET18.read_text(encoding="utf-8"))
    sd = comps.SetData.from_cdragon(doc)
    out = solver.solve(sd)
    assert len(out) >= 5, out
    for comp in out:
        assert comp["carry"] in comp["units"]
        assert comp["trait_targets"]
        assert len(comp["units"]) == solver.BOARD_SIZE
