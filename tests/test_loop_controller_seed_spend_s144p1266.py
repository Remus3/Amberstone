"""S144-P-1266: the loop controller restores and sums adjudicator spend through
the adjudicator's own vetted spend gate.

Measured 2026-12-17 at lane/repo HEAD 3e960fa3b4:

- ``seed_spend_from_budget`` read budget.json raw. A top-level list raised
  AttributeError and an integer past float range raised OverflowError (outside
  its TypeError / ValueError handler), and main() calls it with no try, so a
  resumed run died at startup. ``Infinity`` (which json.loads accepts) was
  restored as inf; ``true`` was restored as 1.0; a non-string adjudicator name
  became a str() key; a junk prior value in the state raised ValueError.
- main() summed ``float(v or 0.0)`` over the restored map into budget.json, so
  a restored inf was written back as a bare ``Infinity`` token (not JSON), which
  the next resume read back as inf again: the poison survived every restart.

The fix: the value goes through ``adjudicator._usd_ok`` (finite, 0..1e12, a
bool or a string is junk), the name must be a non-blank string, a non-mapping
record or spend map restores nothing, and a junk prior counts as 0.
``adjudicator_spend(state)`` sums only the entries ``adjudicator._clean_usd_map``
would keep (a str key, a usable value), and main() writes budget.json from it.
"""
from __future__ import annotations

import importlib.util
import json
import math
import sys
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parent.parent
_SRC = _ROOT / "ops" / "loop" / "loop_controller.py"


def _load():
    name = "loop_controller_uut_s144p1266"
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, _SRC)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def controller():
    return _load()


def _seed(controller, tmp_path: Path, raw: str, state: dict | None = None) -> dict:
    (tmp_path / "budget.json").write_bytes(raw.encode("ascii"))
    st = {"usd": {}} if state is None else state
    controller.seed_spend_from_budget(ctl=tmp_path, state=st)
    return st


def _rec(name: str, usd: str) -> str:
    return '{"adjudicator": ' + name + ', "adjudicator_usd": ' + usd + "}"


@pytest.mark.parametrize("usd", ["2", "2.5", "0.0001", "1000000000000"])
def test_a_usable_spend_is_restored(controller, tmp_path, usd):
    st = _seed(controller, tmp_path, _rec('"claude"', usd))
    assert st["usd"] == {"claude": pytest.approx(float(usd))}


@pytest.mark.parametrize("usd", [
    "Infinity", "-Infinity", "NaN", "true", "false", "null", '"2.5"', '"inf"',
    "[]", "{}", "-1", "1e13", "9" * 400,
])
def test_a_junk_spend_restores_nothing(controller, tmp_path, usd):
    st = _seed(controller, tmp_path, _rec('"claude"', usd))
    assert st["usd"] == {}


@pytest.mark.parametrize("name", ["5", "true", "null", "[]", "{}", '""', '"   "'])
def test_a_junk_name_restores_nothing(controller, tmp_path, name):
    st = _seed(controller, tmp_path, _rec(name, "2"))
    assert st["usd"] == {}


def test_a_name_is_stripped(controller, tmp_path):
    st = _seed(controller, tmp_path, _rec('" claude "', "2"))
    assert st["usd"] == {"claude": pytest.approx(2.0)}


@pytest.mark.parametrize("raw", ["[1, 2]", '"text"', "5", "null", "true"])
def test_a_non_mapping_record_restores_nothing(controller, tmp_path, raw):
    st = _seed(controller, tmp_path, raw)
    assert st["usd"] == {}


@pytest.mark.parametrize("prior", ["x", None, float("nan"), float("inf"), True, [1], -3.0])
def test_a_junk_prior_counts_as_zero(controller, tmp_path, prior):
    st = _seed(controller, tmp_path, _rec('"claude"', "2"), {"usd": {"claude": prior}})
    assert st["usd"]["claude"] == pytest.approx(2.0)


@pytest.mark.parametrize("usd_map", [None, [1, 2], "x", 5])
def test_a_non_mapping_spend_map_is_replaced(controller, tmp_path, usd_map):
    st = _seed(controller, tmp_path, _rec('"claude"', "2"), {"usd": usd_map})
    assert st["usd"] == {"claude": pytest.approx(2.0)}


def test_a_higher_prior_is_kept_and_other_names_untouched(controller, tmp_path):
    st = _seed(controller, tmp_path, _rec('"claude"', "2"),
               {"usd": {"claude": 9.0, "other": 1.5}})
    assert st["usd"] == {"claude": 9.0, "other": 1.5}


def test_the_default_state_is_the_module_state(controller, tmp_path, monkeypatch):
    monkeypatch.setattr(controller, "_ADJ_STATE", {"active": "", "usd": {}})
    (tmp_path / "budget.json").write_bytes(_rec('"claude"', "4").encode("ascii"))
    controller.seed_spend_from_budget(ctl=tmp_path)
    assert controller._ADJ_STATE["usd"] == {"claude": pytest.approx(4.0)}


@pytest.mark.parametrize(("usd_map", "want"), [
    ({"a": 1.0, "b": 2.5}, 3.5),
    ({}, 0.0),
    ({"a": 1.0, "b": float("inf"), "c": float("nan"), "d": "3", "e": None,
      "f": True, "g": -1.0, 5: 2.0, "h": 2.0}, 3.0),
])
def test_adjudicator_spend_sums_only_usable_entries(controller, usd_map, want):
    got = controller.adjudicator_spend({"usd": usd_map})
    assert math.isfinite(got)
    assert got == pytest.approx(want)


@pytest.mark.parametrize("state", [None, [], "x", {}, {"usd": None}, {"usd": [1]}])
def test_adjudicator_spend_of_a_junk_state_is_zero(controller, state):
    assert controller.adjudicator_spend(state) == 0.0


def test_adjudicator_spend_defaults_to_the_module_state(controller, monkeypatch):
    monkeypatch.setattr(controller, "_ADJ_STATE", {"usd": {"claude": 1.25}})
    assert controller.adjudicator_spend() == pytest.approx(1.25)


def test_a_restored_spend_round_trips_as_json(controller, tmp_path):
    """The written record is strict JSON (no bare Infinity / NaN token)."""
    st = _seed(controller, tmp_path, _rec('"claude"', "Infinity"),
               {"usd": {"claude": float("inf"), "x": 2.0}})
    text = json.dumps({"adjudicator_usd": round(controller.adjudicator_spend(st), 4)},
                      allow_nan=False)
    assert json.loads(text)["adjudicator_usd"] == pytest.approx(2.0)


_PARITY = [0, 0.0, 2, 2.5, 1e12, 1e12 + 1, 10**400, -1, -0.0, float("inf"), float("-inf"),
           float("nan"), True, False, None, "2.5", "", [], {}, (1,), object()]


@pytest.mark.parametrize("value", _PARITY)
def test_the_spend_gate_matches_the_adjudicator_gate(controller, value):
    """_spend_ok is a local copy of adjudicator._usd_ok; the two never drift."""
    assert controller._spend_ok(value) == controller.adjudicator._usd_ok(value)


def test_the_spend_sum_matches_the_adjudicator_clean_map(controller):
    usd_map = {f"k{i}": v for i, v in enumerate(_PARITY)} | {5: 2.0, ("t",): 1.0}
    want = sum(controller.adjudicator._clean_usd_map(usd_map).values())
    assert controller.adjudicator_spend({"usd": usd_map}) == pytest.approx(want)


def test_main_writes_budget_json_from_the_vetted_sum():
    """Pins the call site: the raw float(v or 0.0) sum is gone."""
    src = _SRC.read_text(encoding="utf-8")
    assert "brain_usd = adjudicator_spend()" in src
    assert "float(v or 0.0)" not in src
