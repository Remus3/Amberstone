"""True-audit (s144 cycle 406) of tools/ds_patch_diff.py - the cross-patch DS diff
that core/patch_impact.py (GET /api/patch-impact) runs on every uncached call.

S144-T-1391: a form's damage blocks were keyed by ``attribute`` alone, so when two
blocks share an attribute (25 forms in the shipped 16.22.1 snapshot, e.g. Akali E
"Magic Damage" twice) the later one shadowed the earlier and a patch to the first
block was invisible.
S144-T-1392: one unreadable / non-JSON / non-object section file aborted the whole
report (the panel showed "patch diff failed" and lost every other section); it is
now that section's error entry, like a missing file.
S144-T-1393: a non-dict registry entry, a non-dict build_orders, a non-list
damage_blocks, an unhashable attribute or a non-str name raised instead of being
read as absent.
S144-T-1394: ``min_pct`` NaN silently suppressed every numeric change; a NaN /
infinite / negative / non-number min_pct is now refused.
S144-T-1395: a huge int raised OverflowError in the percent maths; a non-finite
value is non-comparable (always kept).
S144-T-1396: ``--min-pct`` never filtered the per-rank numeric lists every ability
cooldown and ratio is stored as.
S144-T-1397: ``nan != nan``, so an unchanged NaN value (json.loads accepts NaN)
was reported as a change on every run.

All fixtures are synthetic under tmp_path.
"""

from __future__ import annotations

import json
import math

import pytest

from tools import ds_patch_diff as dpd


def _form(blocks, cooldown=(10.0,)):
    return {
        "key": "E", "name": "Shuriken", "form_index": 0,
        "cooldown": list(cooldown), "cost": [30.0], "damage_type": "MAGIC",
        "damage_blocks": blocks,
    }


def _abil(blocks, cooldown=(10.0,)):
    return {"version": "x", "data": {"Akali": {"E": [_form(blocks, cooldown)]}}}


def _block(base, ap=33.0, attr="Magic Damage"):
    return {"attribute": attr, "attribute_kind": "damage",
            "base": [base], "ap_pct": [ap]}


# -- S144-T-1391: duplicate attributes -------------------------------------

def test_change_in_the_first_of_two_same_attribute_blocks_is_reported():
    old = _abil([_block(21.0), _block(49.0, ap=77.0)])
    new = _abil([_block(25.0), _block(49.0, ap=77.0)])
    rep = dpd.diff_abilities(old, new)
    assert rep["changed"], "a move in the shadowed first block was invisible"
    fields = rep["changed"][0]["fields"]
    assert fields["Magic Damage.base"] == [[21.0], [25.0]]


def test_change_in_the_second_same_attribute_block_gets_its_own_label():
    old = _abil([_block(21.0), _block(49.0)])
    new = _abil([_block(21.0), _block(55.0)])
    fields = dpd.diff_abilities(old, new)["changed"][0]["fields"]
    assert fields == {"Magic Damage#2.base": [[49.0], [55.0]]}


def test_a_dropped_duplicate_block_is_reported_removed():
    old = _abil([_block(21.0), _block(49.0)])
    new = _abil([_block(21.0)])
    fields = dpd.diff_abilities(old, new)["changed"][0]["fields"]
    assert fields == {"Magic Damage#2": ["removed", None]}


def test_a_generated_label_never_collides_with_a_real_attribute():
    blocks = [{"attribute": "A", "base": [1]}, {"attribute": "A", "base": [2]},
              {"attribute": "A#2", "base": [3]}]
    labels = dpd._blocks_by_attribute({"damage_blocks": blocks})
    assert len(labels) == 3, "a block was shadowed"
    assert {b["base"][0] for b in labels.values()} == {1, 2, 3}
    moved = json.loads(json.dumps(blocks))
    moved[1]["base"] = [9]
    fields = dpd.diff_abilities(_abil(blocks), _abil(moved))["changed"][0]["fields"]
    assert fields == {"A#2.base": [[2], [9]]}


def test_single_attribute_labels_are_unchanged():
    old = _abil([_block(21.0)])
    new = _abil([_block(30.0)])
    fields = dpd.diff_abilities(old, new)["changed"][0]["fields"]
    assert fields == {"Magic Damage.base": [[21.0], [30.0]]}


# -- S144-T-1392: one bad section file never aborts the report -------------

def _snap(root, patch, files):
    d = root / patch
    d.mkdir(parents=True)
    for name, raw in files.items():
        (d / name).write_bytes(raw)
    return d


_ITEMS_OK = json.dumps({"data": {"1001": {"name": "Boots",
                                          "gold": {"total": 300}}}}).encode()
_ITEMS_NEW = json.dumps({"data": {"1001": {"name": "Boots",
                                           "gold": {"total": 350}}}}).encode()


@pytest.mark.parametrize("bad", [
    b"version https://git-lfs.github.com/spec/v1\noid sha256:00\n",
    b"\xff\xfe\x00junk",
    b"[1, 2, 3]",
    b"[" * 100000 + b"]" * 100000,
], ids=["lfs-pointer", "not-utf8", "not-object", "over-nested"])
def test_a_bad_section_file_is_that_sections_error_only(tmp_path, bad):
    old = _snap(tmp_path, "1.0", {"items.json": _ITEMS_OK,
                                  "champions.json": _ITEMS_OK})
    new = _snap(tmp_path, "2.0", {"items.json": _ITEMS_NEW,
                                  "champions.json": bad})
    rep = dpd.diff_snapshots(old, new, ["items", "champions"])
    assert rep["sections"]["items"]["changed"][0]["fields"]["gold.total"] == [300, 350]
    err = rep["sections"]["champions"]["error"]
    assert "champions.json" in err
    assert "champions" in dpd.render_text(rep)


def test_a_bad_build_file_is_that_modes_error_only(tmp_path):
    good = json.dumps({"build_orders": {"Aatrox": {"b": ["1"]}}}).encode()
    moved = json.dumps({"build_orders": {"Aatrox": {"b": ["2"]}}}).encode()
    files_old = {f"build_orders_{m}.json": good for m in ("sr", "aram", "arena")}
    files_new = dict(files_old, **{"build_orders_sr.json": moved,
                                   "build_orders_aram.json": b"{not json"})
    rep = dpd.diff_snapshots(_snap(tmp_path, "1.0", files_old),
                             _snap(tmp_path, "2.0", files_new), ["builds"])
    builds = rep["sections"]["builds"]
    assert builds["sr"]["changed"][0]["items"] == [["1"], ["2"]]
    assert "build_orders_aram.json" in builds["aram"]["error"]
    assert builds["arena"]["changed"] == []


def test_cli_unreadable_section_is_not_a_traceback(tmp_path, capsys):
    old = _snap(tmp_path, "1.0", {"items.json": _ITEMS_OK})
    new = _snap(tmp_path, "2.0", {"items.json": b"\x00\x01"})
    assert dpd.main([str(old), str(new), "--sections", "items"]) == 0
    assert "items.json" in capsys.readouterr().out


# -- S144-T-1393: junk entries read as absent ------------------------------

def test_non_dict_registry_entries_do_not_raise():
    old = {"data": {"1": "junk", "2": {"name": "A", "gold": {"total": 1}},
                    "3": [1, 2]}}
    new = {"data": {"1": {"name": "B"}, "2": 7, "4": "x", "5": {"name": None}}}
    rep = dpd.diff_items(old, new)
    assert [a["id"] for a in rep["added"]] == ["4", "5"]
    assert [r["id"] for r in rep["removed"]] == ["3"]
    assert {a["name"] for a in rep["added"]} == {"4", "5"}
    text = dpd.render_text({"old_patch": "a", "new_patch": "b", "min_pct": 0,
                            "sections": {"items": rep}})
    assert "added: 2" in text


def test_non_dict_stats_and_data_do_not_raise():
    assert dpd.diff_items({"data": [1]}, {"data": "x"})["changed"] == []
    old = {"data": {"1": {"name": "A", "stats": [1]}}}
    new = {"data": {"1": {"name": "A", "stats": {"hp": 1}}}}
    rep = dpd.diff_items(old, new)
    assert rep["changed"][0]["fields"] == {"stats.hp": [None, 1]}


def test_non_dict_build_orders_do_not_raise():
    assert dpd.diff_builds({"build_orders": [1, 2]},
                           {"build_orders": {"A": {}}})["changed"] == []
    rep = dpd.diff_builds({"build_orders": {"A": "x"}},
                          {"build_orders": {"A": {"b": ["1"]}}})
    assert rep["changed"] == [{"champion": "A", "archetype": "b",
                               "items": [None, ["1"]]}]


def test_junk_damage_blocks_do_not_raise():
    old = _abil(7)
    new = _abil([{"attribute": ["unhashable"], "base": [1]},
                 {"attribute": "Real", "base": [2]}, "junk", None])
    fields = dpd.diff_abilities(old, new)["changed"][0]["fields"]
    assert fields == {"Real": [None, "added"]}


def test_non_dict_blob_is_empty_not_a_crash():
    assert dpd.diff_items([], {})["counts"] == [0, 0]
    assert dpd.diff_abilities("x", {})["form_count"] == [0, 0]
    assert dpd.diff_builds(None, {})["changed"] == []


# -- S144-T-1394: min_pct is validated --------------------------------------

@pytest.mark.parametrize("bad", [math.nan, math.inf, -1.0, "5", True, None])
def test_bad_min_pct_is_refused(tmp_path, bad):
    old = _snap(tmp_path, "1.0", {"items.json": _ITEMS_OK})
    new = _snap(tmp_path, "2.0", {"items.json": _ITEMS_NEW})
    with pytest.raises(ValueError):
        dpd.diff_snapshots(old, new, ["items"], bad)


def test_huge_int_min_pct_is_a_value_error_not_overflow(tmp_path):
    old = _snap(tmp_path, "1.0", {"items.json": _ITEMS_OK})
    new = _snap(tmp_path, "2.0", {"items.json": _ITEMS_NEW})
    with pytest.raises(ValueError, match="min_pct"):
        dpd.diff_snapshots(old, new, ["items"], 10 ** 400)


@pytest.mark.parametrize("bad", [10 ** 5000, -(10 ** 5000), "x" * 5000],
                         ids=["huge-int", "huge-negative-int", "long-str"])
def test_min_pct_error_names_min_pct_for_any_size(tmp_path, bad):
    old = _snap(tmp_path, "1.0", {"items.json": _ITEMS_OK})
    new = _snap(tmp_path, "2.0", {"items.json": _ITEMS_NEW})
    with pytest.raises(ValueError, match="min_pct") as info:
        dpd.diff_snapshots(old, new, ["items"], bad)
    assert len(str(info.value)) < 200


def test_int_min_pct_stays_an_int_in_the_report(tmp_path):
    old = _snap(tmp_path, "1.0", {"items.json": _ITEMS_OK})
    new = _snap(tmp_path, "2.0", {"items.json": _ITEMS_NEW})
    rep = dpd.diff_snapshots(old, new, ["items"], 5)
    assert rep["min_pct"] == 5 and isinstance(rep["min_pct"], int)
    assert "below 5%" in dpd.render_text(rep)


def test_cli_nan_min_pct_exits_2(tmp_path, capsys):
    old = _snap(tmp_path, "1.0", {"items.json": _ITEMS_OK})
    new = _snap(tmp_path, "2.0", {"items.json": _ITEMS_NEW})
    assert dpd.main([str(old), str(new), "--min-pct", "nan"]) == 2
    assert "min_pct" in capsys.readouterr().err


def test_int_min_pct_is_accepted(tmp_path):
    old = _snap(tmp_path, "1.0", {"items.json": _ITEMS_OK})
    new = _snap(tmp_path, "2.0", {"items.json": _ITEMS_NEW})
    rep = dpd.diff_snapshots(old, new, ["items"], 5)
    assert rep["sections"]["items"]["changed"]


# -- S144-T-1395: percent maths never raises --------------------------------

def test_huge_int_move_does_not_overflow():
    assert dpd._pct_change(1, 10 ** 400) == math.inf
    assert dpd._keep(1, 10 ** 400, 5.0) is True


@pytest.mark.parametrize("pair", [(math.nan, 1.0), (1.0, math.inf),
                                  (math.inf, math.inf)])
def test_non_finite_values_are_not_comparable(pair):
    assert dpd._pct_change(*pair) is None
    assert dpd._keep(*pair, 50.0) is True


# -- S144-T-1397: an unchanged NaN is not a change -------------------------

def test_unchanged_nan_stat_is_not_reported():
    blob = json.loads('{"data": {"1": {"name": "A", "stats": {"x": NaN}}}}')
    again = json.loads('{"data": {"1": {"name": "A", "stats": {"x": NaN}}}}')
    assert dpd.diff_items(blob, again)["changed"] == []


def _abil_nan():
    # float("nan") per call: DISTINCT NaN objects, so list / dict equality
    # cannot shortcut on identity (json.loads reuses one NaN object).
    return {"data": {"Akali": {"E": [{
        "cooldown": [float("nan"), 1.0],
        "damage_blocks": [{"attribute": "M", "base": [float("nan")]}],
    }]}}}


def test_unchanged_nan_inside_ability_lists_is_not_reported():
    assert dpd.diff_abilities(_abil_nan(), _abil_nan())["changed"] == []


def test_unchanged_nan_inside_a_build_entry_is_not_reported():
    def blob():
        return {"build_orders": {"A": {"b": [{"w": float("nan")}]}}}
    assert dpd.diff_builds(blob(), blob())["changed"] == []


def _deep(depth, leaf):
    value = [leaf]
    for _ in range(depth):
        value = [value]
    return value


def test_unchanged_deep_nan_does_not_exhaust_the_stack():
    # Distinct NaN leaves force the walk all the way down 3000 levels.
    old = {"build_orders": {"A": {"b": _deep(3000, float("nan"))}}}
    new = {"build_orders": {"A": {"b": _deep(3000, float("nan"))}}}
    assert dpd.diff_builds(old, new)["changed"] == []


def test_nesting_past_the_c_compare_limit_falls_back_to_the_walk():
    # json.loads refuses this depth, but diff_builds / diff_items are public
    # and take Python values; == raises RecursionError at ~100k levels
    # (measured 3.14.4), and the explicit-stack walk still answers.
    old = {"build_orders": {"A": {"b": _deep(100000, 1)}}}
    new = {"build_orders": {"A": {"b": _deep(100000, 1)}}}
    assert dpd.diff_builds(old, new)["changed"] == []


def test_deep_unequal_value_is_a_change_not_a_crash():
    old = {"build_orders": {"A": {"b": _deep(3000, 1)}}}
    new = {"build_orders": {"A": {"b": _deep(3000, 2)}}}
    (row,) = dpd.diff_builds(old, new)["changed"]
    assert row["archetype"] == "b"


def test_an_unchanged_deeply_nested_build_file_is_not_a_crash(tmp_path):
    raw = (b'{"build_orders": {"A": {"b": ' + b"[" * 1500 + b"1" + b"]" * 1500
           + b"}}}")
    files = {f"build_orders_{m}.json": raw for m in ("sr", "aram", "arena")}
    rep = dpd.diff_snapshots(_snap(tmp_path, "1.0", files),
                             _snap(tmp_path, "2.0", files), ["builds"])
    assert {m: r["changed"] for m, r in rep["sections"]["builds"].items()} == {
        "sr": [], "aram": [], "arena": []}


def test_nan_to_number_is_still_a_change():
    old = json.loads('{"data": {"1": {"name": "A", "stats": {"x": NaN}}}}')
    new = {"data": {"1": {"name": "A", "stats": {"x": 1.0}}}}
    (row,) = dpd.diff_items(old, new)["changed"]
    assert row["fields"]["stats.x"][1] == 1.0
    assert dpd._same({"a": [1.0]}, {"a": [1.0]})
    assert not dpd._same({"a": 1}, {"b": 1})
    assert not dpd._same({"a": [1.0]}, {"a": [2.0]})
    assert not dpd._same([{"a": float("nan")}], [{"a": 1.0}])
    assert not dpd._same([1.0], [1.0, 2.0])


# -- S144-T-1396: --min-pct reaches per-rank numeric lists ------------------

def test_min_pct_filters_a_small_per_rank_list_move():
    old = _abil([_block(100.0)], cooldown=(10.0, 9.0))
    new = _abil([_block(101.0)], cooldown=(10.0, 9.0))
    assert dpd.diff_abilities(old, new, min_pct=5.0)["changed"] == []
    assert dpd.diff_abilities(old, new, min_pct=0.5)["changed"]


def test_min_pct_list_uses_the_largest_rank_move():
    assert dpd._pct_change([10.0, 10.0], [10.0, 12.0]) == pytest.approx(20.0)
    old = _abil([_block(1.0)], cooldown=(10.0, 10.0))
    new = _abil([_block(1.0)], cooldown=(10.0, 12.0))
    fields = dpd.diff_abilities(old, new, min_pct=15.0)["changed"][0]["fields"]
    assert fields == {"cooldown": [[10.0, 10.0], [10.0, 12.0]]}


@pytest.mark.parametrize("pair", [([1, 2], [1, 2, 3]), (["a"], ["b"]),
                                  ([1, True], [1, False]), ([], [])])
def test_unequal_or_non_numeric_lists_are_always_kept(pair):
    assert dpd._pct_change(*pair) is None
