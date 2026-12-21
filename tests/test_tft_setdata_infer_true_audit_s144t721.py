"""True-audit pass on tft/setdata_infer.py (S144-T-2910..2915).

Each test pins one measured weakness of the own-match TFT inference:
  - S144-T-2910: a non-finite count (json.loads accepts Infinity) raised
    OverflowError out of make_board, a class the setdata_cache caller does not
    catch, so one bad record aborted the whole refresh / reapply;
  - S144-T-2911: an absurd tier_total drove the breakpoint solver's O(tiers^2)
    loop (3000 tiers measured at ~1 s, 8000 at ~7 s) on the refresh path;
  - S144-T-2912: with 11+ tiers the open upper bound decayed below the
    "open" threshold and was reported as a FABRICATED number (89) instead of
    None;
  - S144-T-2913: the read-only SQLite URI was built from the raw path, so a
    '#' (or a '%' escape) in the data root cut or rewrote the URI and opened (CREATED) a
    different file read-write;
  - S144-T-2914: a deeply nested raw document raised RecursionError out of
    _decode, aborting every board instead of skipping that one document;
  - S144-T-2915: reduce_match_v1 copied trait counts verbatim, so a
    non-finite or non-scalar value made _write_json raise mid-pull and lose
    every remaining match.
FIXTURES ONLY: no network, no live store.
"""
from __future__ import annotations

import gzip
import json
import sqlite3
import time
from pathlib import Path

from core import riot_api
from tests._timing_budget import fleet_test_guard
from tft import setdata_infer


def _board(traits, units=("A",)):
    return setdata_infer.make_board("g", [{"character_id": u} for u in units], traits)


# -- S144-T-2910 --------------------------------------------------------------------------

def test_a_non_finite_count_is_zero_not_an_overflow():
    for bad in (float("inf"), float("-inf"), float("nan")):
        b = _board([{"name": "T", "num_units": bad, "tier_current": bad, "tier_total": bad}])
        assert b["traits"]["T"] == (0, 0, 0)


def test_a_record_with_infinity_does_not_abort_trait_boards(tmp_path):
    folder = setdata_infer.match_v1_dir(tmp_path)
    folder.mkdir(parents=True)
    (folder / "NA1_1.json").write_text(
        '{"match_id": "NA1_1", "tft_set_number": 19, "participants": [{"units": '
        '[{"character_id": "U"}], "traits": [{"name": "T", "num_units": Infinity, '
        '"tier_current": 1, "tier_total": 2}]}]}', encoding="ascii")
    boards = setdata_infer.trait_boards(19, root=tmp_path)
    assert [b["traits"]["T"] for b in boards] == [(0, 1, 2)]


# -- S144-T-2911 / S144-T-2912 --------------------------------------------------------------

def test_an_absurd_tier_total_is_ignored_quickly():
    b = _board([{"name": "T", "num_units": 1, "tier_current": 1, "tier_total": 8000}])
    t0 = time.perf_counter()
    out = setdata_infer.breakpoint_intervals([b])
    assert time.perf_counter() - t0 < fleet_test_guard.budget(2.0)
    assert "T" not in out, "an observation beyond MAX_TIERS is not evidence"


def test_an_absurd_tier_current_is_ignored():
    b = _board([{"name": "T", "num_units": 1, "tier_current": 8000}])
    assert setdata_infer.breakpoint_intervals([b]) == {}


def test_an_out_of_range_row_does_not_poison_the_good_rows():
    good = _board([{"name": "T", "num_units": 2, "tier_current": 1, "tier_total": 2}])
    bad = _board([{"name": "T", "num_units": 1, "tier_current": 1, "tier_total": 9999}])
    out = setdata_infer.breakpoint_intervals([good, bad])
    assert out["T"]["observations"] == 1
    assert out["T"]["intervals"] == [[1, 2], [3, None]]


def test_many_tiers_keep_an_open_upper_bound_open():
    b = _board([{"name": "T", "num_units": 1, "tier_current": 1,
                 "tier_total": setdata_infer.MAX_TIERS}])
    ivs = setdata_infer.breakpoint_intervals([b])["T"]["intervals"]
    assert ivs[0] == [1, 1]
    assert all(hi is None for _lo, hi in ivs[1:]), ivs


def test_twelve_tiers_report_no_fabricated_upper_bound():
    b = _board([{"name": "T", "num_units": 1, "tier_current": 1, "tier_total": 12}])
    ivs = setdata_infer.breakpoint_intervals([b])["T"]["intervals"]
    assert len(ivs) == 12
    assert [hi for _lo, hi in ivs[1:]] == [None] * 11


def test_a_closed_upper_bound_still_propagates_down():
    b = _board([{"name": "T", "num_units": 5, "tier_current": 2, "tier_total": 3}])
    ivs = setdata_infer.breakpoint_intervals([b])["T"]["intervals"]
    assert ivs == [[1, 4], [2, 5], [6, None]]


# -- S144-T-2913 --------------------------------------------------------------------------

def _raw_db(root: Path) -> Path:
    db = root / "data" / "postgame_stats.db"
    db.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE raw_documents (match_id TEXT, kind TEXT, fetched_at TEXT, body BLOB)")
    doc = {"json": {"tft_set_core_name": "TFTSet19", "participants": [
        {"units": [{"character_id": "RAW", "itemNames": []}],
         "traits": [{"name": "T", "num_units": 1, "tier_current": 1, "tier_total": 2}]}]}}
    con.execute("INSERT INTO raw_documents VALUES (?,?,?,?)",
                ("100", "match", "x", gzip.compress(json.dumps(doc).encode())))
    con.commit()
    con.close()
    return db


def test_a_hash_or_query_mark_in_the_root_reads_the_real_db_and_creates_nothing(tmp_path):
    for name in ("a#b", "a%20d", "a #b%3Fc"):
        root = tmp_path / name
        _raw_db(root)
        before = sorted(p.relative_to(tmp_path) for p in tmp_path.rglob("*"))
        boards = setdata_infer.trait_boards(19, root=root)
        after = sorted(p.relative_to(tmp_path) for p in tmp_path.rglob("*"))
        assert [next(iter(b["units"])) for b in boards] == ["RAW"], name
        assert after == before, f"{name}: the read created {set(after) - set(before)}"


def test_the_raw_db_is_opened_read_only(tmp_path, monkeypatch):
    _raw_db(tmp_path)
    seen = []
    real = sqlite3.connect

    def spy(target, *a, **k):
        seen.append((target, k))
        return real(target, *a, **k)

    monkeypatch.setattr(setdata_infer.sqlite3, "connect", spy)
    setdata_infer.trait_boards(19, root=tmp_path)
    assert len(seen) == 1
    target, kwargs = seen[0]
    assert kwargs.get("uri") is True
    assert target.startswith("file:") and target.endswith("?mode=ro")


# -- S144-T-2914 --------------------------------------------------------------------------

def test_a_deeply_nested_raw_document_is_skipped_not_fatal():
    deep = ("[" * 100000 + "]" * 100000).encode()
    assert setdata_infer._decode(deep) is None  # noqa: SLF001 - the decoder under test
    assert setdata_infer._decode(gzip.compress(deep)) is None  # noqa: SLF001


# -- S144-T-2915 --------------------------------------------------------------------------

def _v1(traits):
    return {"metadata": {"match_id": "NA1_7"}, "info": {
        "tft_set_number": 19, "participants": [
            {"placement": 1, "units": [{"character_id": "U", "itemNames": []}],
             "traits": traits}]}}


def test_reduce_match_v1_coerces_trait_counts_to_ints():
    red = setdata_infer.reduce_match_v1(_v1([
        {"name": "T", "num_units": float("nan"), "tier_current": {"x": 1},
         "tier_total": "3", "style": [1]}]))
    assert red["participants"][0]["traits"] == [
        {"name": "T", "num_units": 0, "tier_current": 0, "tier_total": 3, "style": 0}]


def test_a_non_finite_match_does_not_abort_the_pull(tmp_path):
    from contextlib import contextmanager

    class Riot:
        @contextmanager
        def tft_key_scope(self):
            yield True

        track_outcomes = staticmethod(riot_api.track_outcomes)

        def get_account_by_riot_id(self, name, tag, region=None):
            return {"puuid": "P"}

        def get_tft_match_ids(self, puuid, count=20, region=None):
            return ["NA1_7", "NA1_8"]

        def get_tft_match(self, mid, region=None):
            doc = _v1([{"name": "T", "num_units": float("inf"), "tier_current": 1,
                        "tier_total": 2}])
            doc["metadata"]["match_id"] = mid
            return doc

    class Ident:
        def is_configured(self):
            return True

        def platform(self):
            return "NA1"

        def accounts(self):
            return [("Someone", "TAG")]

    got = setdata_infer.pull(root=tmp_path, riot=Riot(), identity=Ident())
    assert got == {"status": "ok", "fetched": 2, "stored": 2}
    text = (setdata_infer.match_v1_dir(tmp_path) / "NA1_8.json").read_text(encoding="ascii")
    assert json.loads(text)["participants"][0]["traits"][0]["num_units"] == 0
