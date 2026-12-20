"""S144-T-1492..1500 - true audit of the RF1 / RF2 / RF3 survivability builders.

``ops/audit/ds_perm_swarm/build_survivability_item_credit.py`` (RF1) and its two
siblings (RF2 ``_enchanter``, RF3 ``_tank``) shared one row-selection body
byte for byte, so every finding below was measured on all three
(2026-11-14, probe against synthetic report rows):

* S144-T-1492: a NaN ``lift_over_baseline`` passed the ``<= 0.0`` filter
  (every comparison with NaN is False), so the item was tabled with
  ``"lift": NaN``; a NaN ``wr`` was tabled the same way. ``render`` then wrote
  a bare ``NaN`` token, which is not JSON.
* S144-T-1493: ONE malformed entry (``n`` = "abc" / inf / NaN, a non-dict row
  or buried winner) raised out of ``build`` and the builder wrote no table.
* S144-T-1494: a champion on two rows of the scorer lane kept only the LAST
  row's picks.
* S144-T-1495: an item repeated in the WIN data was tabled twice.
* S144-T-1496: " Zilean" / "zilean" bypassed the operator-gated Cluster A
  exclusion and wrote an untrimmed key.
* S144-T-1497: the survivability-axis gate read the REPORT's ``name`` while
  the table recorded the catalog's name for the id, so an off-axis item under
  a mislabelled name was tabled (synthetic probe: id 3742 Dead Man's Plate
  entered RF1 under the label "Randuin's Omen"; the real report labels 3742
  correctly, so no committed table was affected).
* S144-T-1498: an integral float id (3065.0) was silently dropped; a bool or
  non-integral ``n`` was coerced by ``int()``.
* S144-T-1499: write mode wrote the tracked table in place (``write_bytes``)
  although the DS process reads it.
* S144-T-1500: a missing / malformed report or catalog raised a raw
  traceback, and a report WITHOUT ``worst`` built an empty table that write
  mode would publish over the committed one.

ALREADY-BAD STATE: none. The three committed tables were re-read 2026-11-14:
no non-finite number, no untrimmed or Cluster A key, no repeated id, every
tabled name equal to the catalog name of its id; and ``--check`` still passes
on each (tests/test_item_credit_builders_s144d236.py).
"""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path

import pytest

from core import polled_json
from ops.audit.ds_perm_swarm import (
    build_survivability_item_credit as rf1_b,
)
from ops.audit.ds_perm_swarm import (
    build_survivability_item_credit_enchanter as rf2_b,
)
from ops.audit.ds_perm_swarm import (
    build_survivability_item_credit_tank as rf3_b,
)
from ops.audit.ds_perm_swarm.credit_table_check import render

_MODS = {"rf1": rf1_b, "rf2": rf2_b, "rf3": rf3_b}
_LABELS = sorted(_MODS)

_ON_A = "9001"
_ON_B = "9002"
_OFF = "9003"


def _catalog(mod) -> dict:
    """A synthetic item catalog: two on-axis terminal items, one off-axis."""
    names = sorted(mod._SURVIVABILITY_NAMES)
    return {
        _ON_A: {"name": names[0], "into": [], "tags": []},
        _ON_B: {"name": names[1], "into": [], "tags": []},
        _OFF: {"name": "Infinity Edge", "into": [], "tags": []},
    }


def _bw(mod, iid=_ON_A, **kw) -> dict:
    entry = {
        "id": iid,
        "name": _catalog(mod).get(str(iid), {}).get("name", "x"),
        "n": 9,
        "wr": 60.0,
        "lift_over_baseline": 5.0,
    }
    entry.update(kw)
    return entry


def _row(mod, champ="Garen", bws=None) -> dict:
    return {
        "champion": champ,
        "scorer": mod._SCORER,
        "buried_winners": [_bw(mod)] if bws is None else bws,
    }


def _build(mod, monkeypatch, rows) -> dict:
    monkeypatch.setattr(mod, "_items_index", lambda *_a: _catalog(mod))
    monkeypatch.setattr(mod, "_report_rows", lambda: rows)
    return mod.build()["champions"]


def _ids(champs, champ) -> list[str]:
    return [i["id"] for i in champs[champ]["items"]]


# ---------------------------------------------------------------- S144-T-1492


@pytest.mark.parametrize("label", _LABELS)
@pytest.mark.parametrize("bad", [float("nan"), float("inf"), float("-inf")])
def test_non_finite_lift_is_never_credited(label, bad, monkeypatch):
    mod = _MODS[label]
    champs = _build(mod, monkeypatch, [_row(mod, bws=[_bw(mod, lift_over_baseline=bad)])])
    assert champs == {}


@pytest.mark.parametrize("label", _LABELS)
@pytest.mark.parametrize("bad", [float("nan"), float("inf")])
def test_non_finite_wr_never_reaches_the_table(label, bad, monkeypatch):
    mod = _MODS[label]
    rows = [_row(mod, bws=[_bw(mod, wr=bad), _bw(mod, _ON_B)])]
    champs = _build(mod, monkeypatch, rows)
    assert _ids(champs, "Garen") == [_ON_B]


def _reject_constant(name):
    raise ValueError(f"non-JSON constant {name}")


@pytest.mark.parametrize("label", _LABELS)
def test_a_built_table_is_strict_json(label, monkeypatch):
    mod = _MODS[label]
    rows = [
        _row(mod, bws=[
            _bw(mod, lift_over_baseline=float("nan")),
            _bw(mod, _ON_B, wr=float("nan")),
        ]),
        _row(mod, "Darius"),
    ]
    monkeypatch.setattr(mod, "_items_index", lambda *_a: _catalog(mod))
    monkeypatch.setattr(mod, "_report_rows", lambda: rows)
    text = render(mod.build())
    parsed = json.loads(text, parse_constant=_reject_constant)
    for entry in parsed["champions"].values():
        for item in entry["items"]:
            for value in (item["rewind_wr"], item["lift"]):
                assert math.isfinite(value)


# ---------------------------------------------------------------- S144-T-1493


@pytest.mark.parametrize("label", _LABELS)
def test_one_malformed_entry_never_aborts_the_build(label, monkeypatch):
    mod = _MODS[label]
    rows = [
        "not a row",
        None,
        _row(mod, "Garen", bws=[
            "not an entry",
            None,
            _bw(mod, n="abc"),
            _bw(mod, n=float("inf")),
            _bw(mod, n=float("nan")),
            _bw(mod, lift_over_baseline="abc"),
            _bw(mod, wr="abc"),
        ]),
        {"champion": "Sett", "scorer": mod._SCORER, "buried_winners": "abc"},
        _row(mod, "Darius"),
    ]
    champs = _build(mod, monkeypatch, rows)
    assert champs == {"Darius": champs["Darius"]}
    assert _ids(champs, "Darius") == [_ON_A]


# ---------------------------------------------------------------- S144-T-1494


@pytest.mark.parametrize("label", _LABELS)
def test_repeated_champion_rows_merge_instead_of_overwriting(label, monkeypatch):
    mod = _MODS[label]
    rows = [
        _row(mod, "Garen", bws=[_bw(mod, _ON_A, n=7)]),
        _row(mod, "Garen", bws=[_bw(mod, _ON_B, n=12)]),
    ]
    champs = _build(mod, monkeypatch, rows)
    # Sorted by rewind_n, highest first, as a single row would be.
    assert _ids(champs, "Garen") == [_ON_B, _ON_A]


# ---------------------------------------------------------------- S144-T-1495


@pytest.mark.parametrize("label", _LABELS)
def test_a_repeated_item_is_tabled_once_with_its_largest_sample(label, monkeypatch):
    mod = _MODS[label]
    rows = [
        _row(mod, "Garen", bws=[_bw(mod, n=7), _bw(mod, n=11)]),
        _row(mod, "Garen", bws=[_bw(mod, n=9)]),
    ]
    champs = _build(mod, monkeypatch, rows)
    items = champs["Garen"]["items"]
    assert [i["id"] for i in items] == [_ON_A]
    assert items[0]["rewind_n"] == 11


# ---------------------------------------------------------------- S144-T-1496


@pytest.mark.parametrize("label", _LABELS)
@pytest.mark.parametrize("variant", [" Zilean", "zilean", "SHACO ", " kayle ", "Seraphine\t"])
def test_cluster_a_exclusion_survives_case_and_whitespace(label, variant, monkeypatch):
    mod = _MODS[label]
    champs = _build(mod, monkeypatch, [_row(mod, variant), _row(mod, "Darius")])
    assert sorted(champs) == ["Darius"]


@pytest.mark.parametrize("label", _LABELS)
def test_champion_key_is_trimmed(label, monkeypatch):
    mod = _MODS[label]
    champs = _build(mod, monkeypatch, [_row(mod, "  Garen \n")])
    assert sorted(champs) == ["Garen"]


@pytest.mark.parametrize("label", _LABELS)
def test_scorer_lane_match_is_trimmed_and_case_blind(label, monkeypatch):
    mod = _MODS[label]
    row = _row(mod)
    row["scorer"] = f" {mod._SCORER.upper()} "
    other = _row(mod, "Darius")
    other["scorer"] = "not-this-lane"
    champs = _build(mod, monkeypatch, [row, other])
    assert sorted(champs) == ["Garen"]


# ---------------------------------------------------------------- S144-T-1497


@pytest.mark.parametrize("label", _LABELS)
def test_axis_gate_reads_the_catalog_name_not_the_report_label(label, monkeypatch):
    mod = _MODS[label]
    on_axis_label = min(mod._SURVIVABILITY_NAMES)
    rows = [
        # Off-axis id under an on-axis label: NOT tabled.
        _row(mod, "Garen", bws=[_bw(mod, _OFF, name=on_axis_label)]),
        # On-axis id under a wrong or missing label: tabled by its catalog name.
        _row(mod, "Darius", bws=[_bw(mod, _ON_B, name="Infinity Edge")]),
        _row(mod, "Sett", bws=[{k: v for k, v in _bw(mod, _ON_B).items() if k != "name"}]),
    ]
    champs = _build(mod, monkeypatch, rows)
    assert sorted(champs) == ["Darius", "Sett"]
    assert champs["Darius"]["items"][0]["name"] == _catalog(mod)[_ON_B]["name"]


# ---------------------------------------------------------------- S144-T-1498


@pytest.mark.parametrize("label", _LABELS)
@pytest.mark.parametrize("iid", [9001, 9001.0, " 9001 ", "9001"])
def test_an_integral_id_in_any_shape_resolves(label, iid, monkeypatch):
    mod = _MODS[label]
    champs = _build(mod, monkeypatch, [_row(mod, bws=[_bw(mod, iid)])])
    assert _ids(champs, "Garen") == [_ON_A]


@pytest.mark.parametrize("label", _LABELS)
@pytest.mark.parametrize("iid", [9001.5, True, None, "", float("nan")])
def test_a_non_id_never_resolves(label, iid, monkeypatch):
    mod = _MODS[label]
    champs = _build(mod, monkeypatch, [_row(mod, bws=[_bw(mod, iid)])])
    assert champs == {}


@pytest.mark.parametrize("label", _LABELS)
@pytest.mark.parametrize("n", [True, 9.5, "9.5", -9])
def test_a_non_count_sample_size_is_rejected(label, n, monkeypatch):
    mod = _MODS[label]
    champs = _build(mod, monkeypatch, [_row(mod, bws=[_bw(mod, n=n)])])
    assert champs == {}


@pytest.mark.parametrize("label", _LABELS)
@pytest.mark.parametrize("n", [9, 9.0, "9", " 9 "])
def test_an_integral_sample_size_is_read_as_an_int(label, n, monkeypatch):
    mod = _MODS[label]
    champs = _build(mod, monkeypatch, [_row(mod, bws=[_bw(mod, n=n)])])
    item = champs["Garen"]["items"][0]
    assert item["rewind_n"] == 9
    assert type(item["rewind_n"]) is int


@pytest.mark.parametrize("label", _LABELS)
def test_min_n_and_min_lift_bounds_are_unchanged(label, monkeypatch):
    mod = _MODS[label]
    rows = [
        _row(mod, "Garen", bws=[_bw(mod, n=mod._MIN_N)]),
        _row(mod, "Darius", bws=[_bw(mod, n=mod._MIN_N - 1)]),
        _row(mod, "Sett", bws=[_bw(mod, lift_over_baseline=mod._MIN_LIFT)]),
        _row(mod, "Riven", bws=[_bw(mod, lift_over_baseline=mod._MIN_LIFT + 0.04)]),
    ]
    champs = _build(mod, monkeypatch, rows)
    assert sorted(champs) == ["Garen", "Riven"]
    # A missing wr keeps its old reading (0.0), it does not drop the item.
    champs = _build(mod, monkeypatch, [_row(mod, bws=[_bw(mod, wr=None)])])
    assert champs["Garen"]["items"][0]["rewind_wr"] == 0.0


# ---------------------------------------------------------------- S144-T-1499


@pytest.mark.parametrize("label", _LABELS)
def test_write_mode_never_leaves_a_partial_table(label, tmp_path, monkeypatch, capsys):
    mod = _MODS[label]
    out = tmp_path / "table.json"
    old = b'{"champions": {}}\n'
    out.write_bytes(old)
    monkeypatch.setattr(mod, "_OUT", out)
    monkeypatch.setattr(mod, "build", lambda: {"_meta": {"ds_patch": "0.0.0"}, "champions": {}})
    monkeypatch.setattr(sys, "argv", [mod.__name__])

    def refuse(src, dst):
        raise PermissionError("simulated: a reader holds the table open")

    monkeypatch.setattr(polled_json.os, "replace", refuse)
    monkeypatch.setattr(polled_json, "_REPLACE_RETRY_DELAYS_S", ())
    with pytest.raises(PermissionError):
        mod.main()
    # The published table is the OLD one, whole; no scratch file is left.
    assert out.read_bytes() == old
    assert sorted(p.name for p in tmp_path.iterdir()) == ["table.json"]


@pytest.mark.parametrize("label", _LABELS)
def test_write_mode_publishes_lf_render_bytes(label, tmp_path, monkeypatch, capsys):
    mod = _MODS[label]
    out = tmp_path / "table.json"
    built = {"_meta": {"ds_patch": "0.0.0"}, "champions": {}}
    monkeypatch.setattr(mod, "_OUT", out)
    monkeypatch.setattr(mod, "build", lambda: built)
    monkeypatch.setattr(sys, "argv", [mod.__name__])
    assert mod.main() == 0
    assert out.read_bytes() == render(built).encode("utf-8")


# ---------------------------------------------------------------- S144-T-1500


def _run(mod, monkeypatch, argv) -> int:
    monkeypatch.setattr(sys, "argv", [mod.__name__, *argv])
    return mod.main()


@pytest.mark.parametrize("label", _LABELS)
@pytest.mark.parametrize("check", [False, True])
@pytest.mark.parametrize(
    "report",
    [None, b"not json", b"[]", b'{"config": {}}', b'{"worst": null}', b'{"worst": {}}'],
)
def test_a_missing_or_malformed_report_exits_3_and_writes_nothing(
    label, check, report, tmp_path, monkeypatch, capsys
):
    mod = _MODS[label]
    rep = tmp_path / "report.json"
    if report is not None:
        rep.write_bytes(report)
    out = tmp_path / "table.json"
    old = b'{"champions": {"Garen": {}}}\n'
    out.write_bytes(old)
    monkeypatch.setattr(mod, "_REPORT", rep)
    monkeypatch.setattr(mod, "_OUT", out)
    rc = _run(mod, monkeypatch, ["--check"] if check else [])
    err = capsys.readouterr().err
    assert rc == 3
    assert len(err.strip().splitlines()) == 1
    assert "Traceback" not in err
    assert out.read_bytes() == old


@pytest.mark.parametrize("label", _LABELS)
@pytest.mark.parametrize("catalog", [None, b"not json", b"[]", b'{"data": []}'])
def test_a_missing_or_malformed_catalog_exits_3(label, catalog, tmp_path, monkeypatch, capsys):
    mod = _MODS[label]
    ds = tmp_path / "ds"
    (ds / "9.9.9").mkdir(parents=True)
    (ds / "current.txt").write_bytes(b"9.9.9\n")
    if catalog is not None:
        (ds / "9.9.9" / "items.json").write_bytes(catalog)
    out = tmp_path / "table.json"
    old = b"{}\n"
    out.write_bytes(old)
    monkeypatch.setattr(mod, "_DS_DIR", ds)
    monkeypatch.setattr(mod, "_OUT", out)
    rc = _run(mod, monkeypatch, [])
    err = capsys.readouterr().err
    assert rc == 3
    assert len(err.strip().splitlines()) == 1
    assert out.read_bytes() == old


@pytest.mark.parametrize("label", _LABELS)
def test_an_empty_worst_list_still_builds_an_empty_table(label, tmp_path, monkeypatch, capsys):
    mod = _MODS[label]
    rep = tmp_path / "report.json"
    rep.write_bytes(b'{"worst": []}')
    monkeypatch.setattr(mod, "_REPORT", rep)
    assert mod.build()["champions"] == {}


def test_the_three_builders_share_one_selection_rule():
    # One body, three lanes: a fix to the rule cannot reach one lane only.
    for mod in _MODS.values():
        assert mod.build.__module__ == mod.__name__
        assert "select_survivability_credit" in mod.build.__code__.co_names


def test_selection_reads_only_the_real_committed_report_shape():
    # The real report still yields exactly the committed tables (no drift from
    # the hardening); --check on the committed files is pinned in
    # tests/test_item_credit_builders_s144d236.py, this pins the build itself.
    for mod in _MODS.values():
        committed = json.loads(Path(mod._OUT).read_text(encoding="utf-8"))
        assert mod.build()["champions"] == committed["champions"]
