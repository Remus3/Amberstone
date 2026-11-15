"""True-audit of tools/ds_cross_eval/probe_champion.py (s144 cycle 519, S144-T-2014..2020).

The probe writes one per-champion cross-eval record (default
ops/audit/ds_cross_eval/data/<canon>.json, TRACKED, read by the judge agents).
Each test below pins one finding of the audit:

- S144-T-2014: an absent rewind DB was CREATED empty by sqlite3.connect (mode
  rwc) and the probe then died with a "no such table" traceback; the connection
  was never closed on that path. Now the DB opens read-only and a missing or
  unreadable DB is a ProbeError (main: one stderr line, exit 1, no record).
- S144-T-2015: an unresolved champion name passes canonical_champion_id
  unchanged and became the record's file name, so "../x" wrote outside --out.
  Now a canonical id must be ASCII letters and digits.
- S144-T-2016: a DS outage (rank_for_primary_archetype -> None or ok False)
  produced an all-empty grid recorded as scorer None, comp_blind True, exit 0,
  overwriting the tracked record. Now any failed grid cell is a ProbeError and
  the prior record is kept.
- S144-T-2017: a NaN / Infinity DS row field was written as a bare NaN token
  (strict JSON readers refuse it) and a string field raised ValueError. Now a
  numeric field must be a finite real number; the writer refuses NaN.
- S144-T-2018: a NULL win (the column is nullable) raised TypeError in the item
  pass and counted as a loss in n; a non-numeric item cell raised ValueError.
- S144-T-2019: _ds_patch / _item_names caught Exception (hiding programming
  errors) and the DS patch text became a path component unchecked; a wrong-
  typed item entry dropped the whole item-name table.
- S144-T-2020: comp_blind read True with NO common ranked item (no evidence).

Everything is hermetic: the DB, the DS ranker and the canonical-id resolver
are monkeypatched; every path lives under tmp_path.
"""
from __future__ import annotations

import json
import math
import sqlite3
import sys
import types
from pathlib import Path

import pytest

from tools.ds_cross_eval import probe_champion as pc


def _strict_loads(text: str):
    def _refuse(tok):
        raise ValueError(f"non-strict token {tok}")
    return json.loads(text, parse_constant=_refuse)


def _make_db(path: Path, rows: list[tuple]) -> Path:
    con = sqlite3.connect(str(path))
    try:
        con.execute("CREATE TABLE matches (match_id TEXT, game_mode TEXT)")
        con.execute(
            "CREATE TABLE participants (match_id TEXT, champion_name TEXT, "
            "riot_id_game_name TEXT, win INTEGER, item0 INTEGER, item1 INTEGER, "
            "item2 INTEGER, item3 INTEGER, item4 INTEGER, item5 INTEGER)")
        for i, (champ, mode, who, win, items) in enumerate(rows):
            mid = f"SYN_{i}"
            con.execute("INSERT INTO matches VALUES (?, ?)", (mid, mode))
            cells = list(items) + [0] * (6 - len(items))
            con.execute("INSERT INTO participants VALUES (?,?,?,?,?,?,?,?,?,?)",
                        (mid, champ, who, win, *cells))
        con.commit()
    finally:
        con.close()
    return path


def _ranked(n: int = 4, **over) -> dict:
    rows = []
    for i in range(n):
        row = {"item_id": str(3000 + i), "item_name": f"Item{i}",
               "hybrid_delta_pct": float(n - i), "delta_ehp": 1.0,
               "delta_dps": 2.0, "gold": 3000}
        rows.append(row)
    out = {"ok": True, "scorer": "dps", "ranked": rows}
    out.update(over)
    return out


@pytest.fixture
def env(tmp_path, monkeypatch):
    db = _make_db(tmp_path / "rewind.db", [
        ("Annie", "CLASSIC", "Synthetic", 1, [3001, 3002]),
        ("Annie", "ARAM", "Synthetic", 0, [3001]),
    ])
    monkeypatch.setattr(pc, "DB", db)
    monkeypatch.setattr(pc, "canonical_champion_id", lambda n: n)
    monkeypatch.setattr(pc, "get_archetype_for",
                        lambda c: {"primary": "carry", "source": "test"})
    monkeypatch.setattr(pc, "_item_names", dict)
    calls = []

    def _rank(canon, archetype, **kw):
        calls.append(kw)
        return _ranked()

    monkeypatch.setattr(pc, "rank_for_primary_archetype", _rank)
    return types.SimpleNamespace(db=db, calls=calls, tmp=tmp_path)


# ---------------------------------------------------------------- characterization

def test_happy_path_record_shape_and_strict_json(env):
    rec = pc.probe("Annie")
    assert rec["champion"] == "Annie"
    assert rec["scorer"] == "dps"
    assert set(rec["comp_grid"]) == {g[0] for g in pc.GRID}
    assert len(env.calls) == len(pc.GRID)
    assert rec["empirical"]["SR"]["all"]["n"] == 1
    assert rec["empirical"]["ARAM"]["all"]["wr"] == 0.0
    assert rec["evidence_tier"] == {"ARAM": "synthetic", "SR": "synthetic"}
    _strict_loads(json.dumps(rec, indent=2))


def test_responsiveness_characterization():
    ad = [{"name": "A", "rank": 1}, {"name": "B", "rank": 2},
          {"name": "C", "rank": 9}]
    ap = [{"name": "A", "rank": 5}, {"name": "B", "rank": 2},
          {"name": "C", "rank": 1}]
    r = pc._responsiveness(ad, ap)
    assert r["max_positive_shift"] == 8
    assert r["top_risers_when_ap"] == [{"name": "C", "shift": 8}]
    assert r["top_fallers_when_ap"] == [{"name": "A", "shift": -4}]
    assert r["comp_blind"] is False


def test_evidence_tier_thresholds():
    emp = {"ARAM": {"self": {"n": 8}, "all": {"n": 99}},
           "SR": {"self": {"n": 7}, "all": {"n": 8}}}
    assert pc._evidence_tier(emp) == {"ARAM": "outcome_self",
                                      "SR": "outcome_all"}


# ---------------------------------------------------------------- S144-T-2014

def test_absent_db_is_not_created_and_is_a_probe_error(env, monkeypatch):
    missing = env.tmp / "absent" / "rewind.db"
    missing.parent.mkdir()
    monkeypatch.setattr(pc, "DB", missing)
    with pytest.raises(pc.ProbeError, match="rewind"):
        pc.probe("Annie")
    assert not missing.exists()


def test_db_without_tables_is_a_probe_error_and_the_handle_is_closed(
        env, monkeypatch):
    bare = env.tmp / "bare.db"
    sqlite3.connect(str(bare)).close()
    monkeypatch.setattr(pc, "DB", bare)
    with pytest.raises(pc.ProbeError):
        pc.probe("Annie")
    bare.unlink()  # an unclosed handle blocks this on Windows
    assert not bare.exists()


def test_main_absent_db_exits_1_with_one_line_and_no_record(
        env, monkeypatch, capsys):
    monkeypatch.setattr(pc, "DB", env.tmp / "nope.db")
    out = env.tmp / "out"
    monkeypatch.setattr(sys, "argv", ["probe_champion.py", "Annie",
                                      "--out", str(out)])
    assert pc.main() == 1
    err = capsys.readouterr().err
    assert len(err.strip().splitlines()) == 1
    assert "Traceback" not in err
    assert not (out / "data" / "Annie.json").exists()


# ---------------------------------------------------------------- S144-T-2015

@pytest.mark.parametrize("name", ["../evil", "..\\evil", "a/b", "", "C:x",
                                  "Annie.json", "Kai Sa", "Ann" + chr(0xE9)])
def test_unsafe_champion_name_is_refused(env, name):
    with pytest.raises(pc.ProbeError, match="champion"):
        pc.probe(name)
    assert env.calls == []


def test_main_traversal_name_writes_nothing(env, monkeypatch):
    out = env.tmp / "o"
    monkeypatch.setattr(sys, "argv", ["probe_champion.py", "../../escaped",
                                      "--out", str(out)])
    assert pc.main() == 1
    assert sorted(p.name for p in env.tmp.rglob("*.json")) == []


# ---------------------------------------------------------------- S144-T-2016

@pytest.mark.parametrize("bad", [None, {"ok": False}, {}, "junk"])
def test_failed_grid_cell_is_a_probe_error(env, monkeypatch, bad):
    def _rank(canon, archetype, **kw):
        if kw["target_armor"] == pc.TANKY["armor"] and kw["enemy_ap_share"] > 0.5:
            return bad
        return _ranked()

    monkeypatch.setattr(pc, "rank_for_primary_archetype", _rank)
    with pytest.raises(pc.ProbeError, match="ap_tanky"):
        pc.probe("Annie")


def test_main_ds_outage_keeps_the_prior_record(env, monkeypatch):
    monkeypatch.setattr(pc, "rank_for_primary_archetype",
                        lambda c, a, **kw: None)
    out = env.tmp / "out"
    rec = out / "data" / "Annie.json"
    rec.parent.mkdir(parents=True)
    rec.write_bytes(b'{"prior": true}')
    monkeypatch.setattr(sys, "argv", ["probe_champion.py", "Annie",
                                      "--out", str(out)])
    assert pc.main() == 1
    assert rec.read_bytes() == b'{"prior": true}'


def test_ok_ranking_with_no_rows_is_kept_and_not_called_comp_blind(
        env, monkeypatch):
    monkeypatch.setattr(pc, "rank_for_primary_archetype",
                        lambda c, a, **kw: {"ok": True, "scorer": "dps",
                                            "ranked": []})
    rec = pc.probe("Annie")
    assert rec["scorer"] == "dps"
    assert rec["responsiveness"]["comp_blind"] is None


# ---------------------------------------------------------------- S144-T-2017

def test_non_finite_and_wrong_typed_row_fields(env, monkeypatch):
    row = {"item_id": "3001", "item_name": "A",
           "hybrid_delta_pct": float("nan"), "delta": 2.5,
           "delta_ehp": "abc", "delta_dps": float("inf"), "gold": float("nan")}
    row2 = {"item_id": "3002", "item_name": "B", "hybrid_delta_pct": True,
            "delta_ehp": -float("inf"), "delta_dps": 4, "gold": 1100}
    monkeypatch.setattr(pc, "rank_for_primary_archetype",
                        lambda c, a, **kw: {"ok": True, "scorer": "dps",
                                            "ranked": [row, row2, "junk"]})
    rec = pc.probe("Annie")
    cells = rec["comp_grid"]["ad_squishy"]
    assert [c["id"] for c in cells] == ["3001", "3002"]
    assert cells[0]["score"] == 2.5
    assert cells[0]["d_ehp"] == 0.0
    assert cells[0]["d_dps"] == 0.0
    assert cells[0]["gold"] is None
    # a bool hybrid_delta_pct is not a number: the chain falls to delta_dps
    assert cells[1]["score"] == 4.0
    assert cells[1]["d_ehp"] == 0.0
    assert cells[1]["d_dps"] == 4.0
    assert cells[1]["gold"] == 1100
    _strict_loads(json.dumps(rec, indent=2))


def test_write_probe_refuses_nan_and_writes_nothing(tmp_path):
    fp = tmp_path / "Annie.json"
    with pytest.raises(ValueError):
        pc._write_probe(fp, {"x": math.nan})
    assert not fp.exists()


# ---------------------------------------------------------------- S144-T-2018

def test_null_win_row_is_excluded_not_a_type_error(env, monkeypatch):
    rows = [("Annie", "CLASSIC", "Synthetic", 1, [3001])] * 6
    rows.append(("Annie", "CLASSIC", "Synthetic", None, [3001]))
    monkeypatch.setattr(pc, "DB", _make_db(env.tmp / "nullwin.db", rows))
    rec = pc.probe("Annie")
    blk = rec["empirical"]["SR"]["all"]
    assert blk["n"] == 6
    assert blk["wr"] == 100.0
    assert blk["items"] == [{"id": "3001", "name": "3001", "n": 6,
                             "wr": 100.0}]


def test_non_numeric_item_cell_is_skipped(env, monkeypatch):
    rows = [("Annie", "CLASSIC", "Synthetic", 1, ["abc", "3031", 3031])] * 5
    monkeypatch.setattr(pc, "DB", _make_db(env.tmp / "items.db", rows))
    rec = pc.probe("Annie")
    assert rec["empirical"]["SR"]["all"]["items"] == [
        {"id": "3031", "name": "3031", "n": 5, "wr": 100.0}]


# ---------------------------------------------------------------- S144-T-2019

@pytest.mark.parametrize("text,want", [
    ("16.12.1\n", "16.12.1"), ("../../etc", ""), ("16.12.1/../x", ""),
    ("", ""), ("16", ""), ("v16.1", ""),
])
def test_ds_patch_text_is_validated(tmp_path, monkeypatch, text, want):
    f = tmp_path / "current.txt"
    f.write_bytes(text.encode("ascii"))
    monkeypatch.setattr(pc, "DS_PATCH_FILE", f)
    assert pc._ds_patch() == want


def test_ds_patch_unreadable_reads_empty(tmp_path, monkeypatch):
    f = tmp_path / "current.txt"
    f.write_bytes(b"\xff\xfe16")
    monkeypatch.setattr(pc, "DS_PATCH_FILE", f)
    assert pc._ds_patch() == ""
    monkeypatch.setattr(pc, "DS_PATCH_FILE", tmp_path / "absent.txt")
    assert pc._ds_patch() == ""


def _item_tree(root: Path, patch: str, payload) -> None:
    d = root / "data" / "meta_build" / "ddragon" / patch
    d.mkdir(parents=True)
    (d / "item.json").write_text(json.dumps(payload), encoding="utf-8")


def test_item_names_tolerates_wrong_typed_entries(tmp_path, monkeypatch):
    monkeypatch.setattr(pc, "ROOT", tmp_path)
    monkeypatch.setattr(pc, "_ds_patch", lambda: "16.12.1")
    _item_tree(tmp_path, "16.12.1", {"data": {
        "1001": "str", "1002": {"name": 5}, "1003": {"name": "Boots"}}})
    assert pc._item_names() == {"1001": "1001", "1002": "1002",
                                "1003": "Boots"}


def test_item_names_falls_back_when_data_is_not_an_object(tmp_path,
                                                         monkeypatch):
    monkeypatch.setattr(pc, "ROOT", tmp_path)
    monkeypatch.setattr(pc, "_ds_patch", lambda: "25.1.1")
    _item_tree(tmp_path, "25.1.1", {"data": ["not", "an", "object"]})
    _item_tree(tmp_path, "16.12.1", {"data": {"1": {"name": "One"}}})
    assert pc._item_names() == {"1": "One"}


def test_item_names_programming_error_is_not_swallowed(tmp_path,
                                                       monkeypatch):
    monkeypatch.setattr(pc, "ROOT", tmp_path)
    monkeypatch.setattr(pc, "_ds_patch", lambda: "16.12.1")
    _item_tree(tmp_path, "16.12.1", {"data": {}})

    def _boom(_text):
        raise KeyError("bug")

    monkeypatch.setattr(pc, "json", types.SimpleNamespace(loads=_boom,
                                                          dumps=json.dumps))
    with pytest.raises(KeyError):
        pc._item_names()


# ---------------------------------------------------------------- S144-T-2020

def test_comp_blind_is_none_without_common_items():
    r = pc._responsiveness([], [{"name": "A", "rank": 1}])
    assert r["comp_blind"] is None
    assert r["max_positive_shift"] == 0
