"""s182 C4c: own-match inference of TFT unit traits and breakpoints (tft/setdata_infer.py).

The inference is the VALIDATOR of the Riot patch-notes extract and the gap
filler for what the notes leave out (class traits). Pins:
  - synthetic boards generated from the TRACKED Set 18 extract (truth) recover
    membership at high precision, and every breakpoint interval contains the
    truth; output is identical across two runs; no boards -> the
    "no-trait-bearing-boards" status, never a guess;
  - an augment-style +1 count is dropped and counted, an emblem holder is
    never made a member of its emblem's trait, a missing tier_total never
    yields a "determined" breakpoint list;
  - fill() never overrides: a patch-notes trait is never removed, a filled
    breakpoint never replaced; it only ADDS a determined class trait to a
    unit the notes marked incomplete, with the "inferred-own-matches" source;
  - cross_check() lists a planted disagreement;
  - the board loaders read the operator's own stores (raw LCU history in
    postgame_stats.db, history.json, reduced TFT-Match-V1 records) for one
    set, one game once;
  - --pull runs only with a TFT key, stores units + traits only (no puuid,
    no riot id) and the CLI prints ONE line when the key is absent.
FIXTURES ONLY: no network, no live store.
"""
from __future__ import annotations

import contextlib
import gzip
import io
import json
import random
import sqlite3
from pathlib import Path

import pytest

from core import riot_api
from tft import setdata_cache, setdata_infer, tft_set

REPO_ROOT = Path(__file__).resolve().parent.parent
TRACKED_18 = REPO_ROOT / "data" / "meta" / "tft_set18_cdragon.json"
CODES_18 = REPO_ROOT / "data" / "meta" / "tft_set18_champion_codes.json"


@pytest.fixture(autouse=True)
def _isolated(monkeypatch, tmp_path):
    monkeypatch.setenv(tft_set.SETDATA_DIR_ENV, str(tmp_path / "runtime_setdata"))
    monkeypatch.delenv(tft_set.ENV_PIN, raising=False)


# -- synthetic boards from the tracked Set 18 extract -----------------------------------

def _truth():
    doc = json.loads(TRACKED_18.read_text(encoding="utf-8"))
    planner = set(json.loads(CODES_18.read_text(encoding="utf-8")))
    name_to_api = {t["name"]: t["apiName"] for t in doc["traits"]}
    # distinct: the tracked DA_18_Rival row reads [1, 1, 2] (malformed upstream)
    bps = {t["apiName"]: sorted({b for b in t["breakpoints"] if isinstance(b, int)})
           for t in doc["traits"]}
    units = {u["apiName"]: {name_to_api[t] for t in u["traits"] if t in name_to_api}
             for u in doc["units"] if u["name"] in planner and u["traits"]}
    return units, {k: v for k, v in bps.items() if v}


def _board(game, picks, units, bps, emblems=None, bump=None):
    counts = {}
    for u in picks:
        for t in units[u]:
            counts[t] = counts.get(t, 0) + 1
    items = {u: [] for u in picks}
    for u, t in (emblems or {}).items():
        items[u].append("DA_18_Emblem" + t.replace("DA_18_", ""))
        counts[t] = counts.get(t, 0) + 1
    if bump:
        counts[bump] = counts.get(bump, 0) + 1
    traits = []
    for t, n in sorted(counts.items()):
        if t not in bps:
            continue
        tiers = bps[t]
        traits.append({"name": t, "num_units": n, "tier_current": sum(1 for b in tiers if b <= n),
                       "tier_total": len(tiers)})
    return setdata_infer.make_board(
        game, [{"character_id": u, "itemNames": items[u]} for u in picks], traits)


def _boards(n_boards=48, seed=7):
    units, bps = _truth()
    rng = random.Random(seed)
    pool = sorted(units)
    out = []
    for i in range(n_boards):
        picks = sorted(rng.sample(pool, 8))
        out.append(_board(f"g{i // 8}", picks, units, bps))
    return out, units, bps


def _precision(inferred, units):
    right = wrong = 0
    for api, row in inferred["units"].items():
        for t in row["traits"]:
            if t in units[api]:
                right += 1
            else:
                wrong += 1
    return right, wrong


def test_synthetic_boards_recover_membership_and_bound_breakpoints():
    boards, units, bps = _boards()
    got = setdata_infer.infer(boards, 18)
    assert got["status"] == "ok" and got["boards"] == 48 and got["_set"] == 18
    right, wrong = _precision(got, units)
    assert right >= 120 and wrong / (right + wrong) <= 0.02, (right, wrong)
    determined = sum(1 for r in got["units"].values() if r["determined"])
    assert determined >= len(got["units"]) // 2
    # determined negatives agree with truth too: no seen trait is claimed absent
    # for a unit that holds it, unless the variable is ambiguous
    for api, row in got["units"].items():
        missing = (units[api] & set(got["traits_seen"])) - set(row["traits"]) - set(row["ambiguous"])
        assert not missing, (api, missing)
    for t, bp in got["breakpoints"].items():
        want, ivs = bps[t], bp["intervals"]
        assert len(ivs) == len(want), t
        assert all(lo <= w and (hi is None or w <= hi) for w, (lo, hi) in zip(want, ivs)), t
    assert any(bp["determined"] for bp in got["breakpoints"].values())


def test_inference_is_deterministic():
    boards, _, _ = _boards(24)
    a = json.dumps(setdata_infer.infer(boards, 18), sort_keys=True)
    b = json.dumps(setdata_infer.infer(json.loads(json.dumps(boards)), 18), sort_keys=True)
    assert a == b


def test_no_boards_is_a_status_not_a_guess():
    got = setdata_infer.infer([], 19)
    assert got["status"] == "no-trait-bearing-boards" and got["units"] == {}
    assert got["breakpoints"] == {} and got["boards"] == 0
    assert setdata_infer.infer([{"units": {}, "traits": {}}], 19)["status"] == "no-trait-bearing-boards"


def test_an_augment_style_plus_one_is_dropped_and_counted_not_misfixed():
    boards, units, bps = _boards()
    picks = sorted(boards[0]["units"])
    trait = min(units[picks[0]])
    noisy = [_board("g0", picks, units, bps, bump=trait), *boards[1:]]
    got = setdata_infer.infer(noisy, 18)
    assert got["dropped_constraints"] + got["inconsistent_constraints"] >= 1
    right, wrong = _precision(got, units)
    assert wrong / (right + wrong) <= 0.02


def test_an_emblem_holder_is_never_made_a_member_of_its_emblems_trait():
    units, bps = _truth()
    rng = random.Random(3)
    pool = sorted(units)
    boards = []
    holder, trait = None, None
    for i in range(40):
        picks = sorted(rng.sample(pool, 8))
        emblems = None
        if holder is None:
            for u in picks:
                cand = [t for t in ("DA_18_Brawler", "DA_18_Defender", "DA_18_Blackthorn")
                        if t not in units[u]]
                if cand:
                    holder, trait = u, cand[0]
                    break
        if holder in picks:
            emblems = {holder: trait}
        boards.append(_board(f"g{i}", picks, units, bps, emblems=emblems))
    got = setdata_infer.infer(boards, 18)
    assert any(trait == t for t in got["emblems"].values())
    assert trait not in got["units"][holder]["traits"]


def test_breakpoints_without_tier_total_are_never_determined():
    rows = [{"name": "T", "units": 3, "tier": 1}]
    b1 = setdata_infer.make_board("1", [{"character_id": "A"}, {"character_id": "B"},
                                        {"character_id": "C"}], rows)
    got = setdata_infer.breakpoint_intervals([b1])
    assert got["T"]["tier_total_known"] is False and got["T"]["determined"] is False


def test_make_board_reads_history_and_lcu_shapes():
    b = setdata_infer.make_board(
        "5", [{"character_id": "U1", "items": [{"name_id": "I1", "name": "x"}]},
              {"character_id": "U2", "itemNames": ["I2"]}],
        [{"name": "T1", "num_units": 2, "tier_current": 1, "tier_total": 3},
         {"name": "T2", "units": 1, "tier": 0}])
    assert b["units"] == {"U1": ["I1"], "U2": ["I2"]}
    assert b["traits"] == {"T1": (2, 1, 3), "T2": (1, 0, 0)}
    assert setdata_infer.make_board("5", [], [{"name": "T"}]) is None
    assert setdata_infer.make_board("5", [{"character_id": "A"}], None) is None


# -- fill / cross_check against a patch-notes extract -------------------------------------

def _extract():
    return {
        "_set": 19, "_origin": "ddragon+riot-patch-notes", "_complete": False,
        "_content_version": "v", "_fetched": "2026-12-06", "_overlays": ["riot-patch-notes"],
        "units": [
            {"apiName": "A", "name": "A", "cost": 1, "shop": True, "traits": ["Origin"],
             "traits_source": "riot-patch-notes", "traits_complete": False},
            {"apiName": "B", "name": "B", "cost": 2, "shop": True, "traits": []},
            {"apiName": "C", "name": "C", "cost": 3, "shop": True, "traits": ["Origin"],
             "traits_source": "riot-patch-notes", "traits_complete": False},
        ],
        "traits": [
            {"apiName": "DA_Origin19", "name": "Origin", "breakpoints": [2, 4],
             "breakpoints_source": "riot-patch-notes"},
            {"apiName": "DA_Class19", "name": "Class", "breakpoints": []},
            {"apiName": "DA_Other19", "name": "Other", "breakpoints": []},
        ],
        "items": [], "augments": [],
    }


def _inferred():
    return {
        "_set": 19, "status": "ok", "boards": 16, "games": ["1", "2"],
        "traits_seen": ["DA_Class19", "DA_Origin19", "DA_Other19"],
        "units": {
            "A": {"traits": ["DA_Class19", "DA_Origin19"], "ambiguous": [], "determined": True},
            "B": {"traits": ["DA_Class19"], "ambiguous": ["DA_Other19"], "determined": False},
            # C: the notes say Origin, the boards say NOT (planted disagreement)
            "C": {"traits": [], "ambiguous": [], "determined": True},
        },
        "breakpoints": {
            "DA_Class19": {"intervals": [[2, 2], [4, 4]], "determined": True},
            "DA_Origin19": {"intervals": [[3, 3], [5, None]], "determined": False},
            "DA_Other19": {"intervals": [[1, 2]], "determined": False},
        },
    }


def test_fill_adds_class_traits_never_removes_a_patch_notes_trait():
    out = setdata_infer.fill(_extract(), _inferred())
    a = next(u for u in out["units"] if u["apiName"] == "A")
    assert a["traits"] == ["Origin", "Class"]
    assert a["traits_source"] == "riot-patch-notes+inferred-own-matches"
    b = next(u for u in out["units"] if u["apiName"] == "B")
    assert b["traits"] == ["Class"] and b["traits_source"] == "inferred-own-matches"
    c = next(u for u in out["units"] if u["apiName"] == "C")
    assert c["traits"] == ["Origin"] and c["traits_source"] == "riot-patch-notes"


def test_fill_breakpoints_only_empty_and_determined():
    out = setdata_infer.fill(_extract(), _inferred())
    bp = {t["name"]: (t["breakpoints"], t.get("breakpoints_source")) for t in out["traits"]}
    assert bp["Class"] == ([2, 4], "inferred-own-matches")
    assert bp["Origin"] == ([2, 4], "riot-patch-notes"), "never overridden"
    assert bp["Other"] == ([], None), "bounded is not determined"
    assert out["_complete"] is False
    assert out["_overlays"] == ["riot-patch-notes", "inferred-own-matches"]
    assert out["_inferred"] == {"boards": 16, "units_filled": 2, "traits_filled": 1}
    assert out["unit_traits"]["A"] == ["Origin", "Class"]


def test_fill_leaves_a_complete_extract_and_a_failed_inference_alone():
    done = dict(_extract(), _complete=True)
    assert setdata_infer.fill(done, _inferred()) is done
    ex = _extract()
    assert setdata_infer.fill(ex, setdata_infer.infer([], 19)) is ex


def test_cross_check_lists_the_planted_disagreements():
    rep = setdata_infer.cross_check(_extract(), _inferred())
    assert rep["status"] == "ok" and rep["boards"] == 16
    assert rep["membership_agree"] == 1  # A: Origin
    assert rep["membership_disagree"] == 1
    assert rep["inferred_only"] == 2  # A: Class, B: Class
    assert any(d.get("unit") == "C" and d.get("trait") == "DA_Origin19"
               for d in rep["disagreements"])
    assert rep["bp_disagree"] == 1  # Origin [2, 4] outside [[3,3],[5,None]]
    assert any(d.get("trait") == "DA_Origin19" and d.get("source") == "riot-patch-notes"
               for d in rep["disagreements"])


# -- loaders -----------------------------------------------------------------------------

def _raw_db(root: Path, docs: dict) -> None:
    db = root / "data" / "postgame_stats.db"
    db.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE raw_documents (match_id TEXT, kind TEXT, fetched_at TEXT, body BLOB)")
    for mid, (kind, doc) in docs.items():
        con.execute("INSERT INTO raw_documents VALUES (?,?,?,?)",
                    (mid, kind, "x", gzip.compress(json.dumps(doc).encode())))
    con.commit()
    con.close()


def _lcu_game(set_name, unit):
    return {"json": {"tft_set_core_name": set_name, "participants": [
        {"units": [{"character_id": unit, "itemNames": []}],
         "traits": [{"name": "T", "num_units": 1, "tier_current": 1, "tier_total": 2}]}]}}


def test_trait_boards_reads_each_store_for_one_set_one_game_once(tmp_path):
    _raw_db(tmp_path, {"100": ("match", _lcu_game("TFTSet19", "RAW")),
                       "101": ("match", _lcu_game("TFTSet18", "OLD")),
                       "102": ("eog", _lcu_game("TFTSet19", "EOG"))})
    hist = tmp_path / "data" / "tft_matches"
    hist.mkdir(parents=True)
    for gid, unit in (("100", "DUP"), ("200", "HIST")):
        (hist / f"{gid}.history.json").write_text(json.dumps({
            "game_id": gid, "set_core_name": "TFTSet19", "set_number": 19,
            "players": [{"board": [{"character_id": unit, "items": []}],
                         "traits": [{"name": "T", "units": 1, "tier": 1}]}]}), encoding="ascii")
    v1 = setdata_infer.match_v1_dir(tmp_path)
    v1.mkdir(parents=True)
    (v1 / "NA1_300.json").write_text(json.dumps({
        "match_id": "NA1_300", "tft_set_core_name": "TFTSet19", "tft_set_number": 19,
        "participants": [{"units": [{"character_id": "V1", "itemNames": []}],
                          "traits": [{"name": "T", "num_units": 1, "tier_current": 1,
                                      "tier_total": 2}]}]}), encoding="ascii")
    boards = setdata_infer.trait_boards(19, root=tmp_path)
    assert [next(iter(b["units"])) for b in boards] == ["RAW", "HIST", "V1"]
    assert setdata_infer.trait_boards(17, root=tmp_path) == []


def test_trait_boards_of_an_empty_root_is_empty(tmp_path):
    assert setdata_infer.trait_boards(19, root=tmp_path) == []


def test_refresh_fills_from_own_boards_and_writes_the_validation_sidecar(tmp_path, monkeypatch):
    extract = _extract()
    monkeypatch.setattr(setdata_infer, "trait_boards", lambda n, root=None: ["x"])
    monkeypatch.setattr(setdata_infer, "infer", lambda boards, n=None: _inferred())
    got = setdata_cache.apply_gap_fills(extract, 19, root=tmp_path)
    assert next(u for u in got["units"] if u["apiName"] == "B")["traits"] == ["Class"]
    side = tmp_path / "runtime_setdata" / "tft_set19_validation.json"
    rep = json.loads(side.read_text(encoding="ascii"))
    assert rep["membership_disagree"] == 1


# -- pull / CLI -------------------------------------------------------------------------------

class _FakeRiot:
    def __init__(self, key=True):
        self.key = key
        self.calls = []

    @contextlib.contextmanager
    def tft_key_scope(self):
        yield self.key

    track_outcomes = staticmethod(riot_api.track_outcomes)

    def get_account_by_riot_id(self, name, tag, region="americas"):
        self.calls.append(("account", region))
        return {"puuid": "PUUID-SECRET"}

    def get_tft_match_ids(self, puuid, count=20, region="americas"):
        self.calls.append(("ids", count))
        return ["NA1_1", "NA1_2", "bad id"]

    def get_tft_match(self, mid, region="americas"):
        self.calls.append(("match", mid))
        return {"metadata": {"match_id": mid, "participants": ["PUUID-SECRET"]},
                "info": {"tft_set_number": 19, "tft_set_core_name": "TFTSet19", "participants": [
                    {"puuid": "PUUID-SECRET", "riotIdGameName": "Someone", "placement": 1,
                     "units": [{"character_id": "DA_19_Ahri", "itemNames": ["DA_BlueBuff"]}],
                     "traits": [{"name": "DA_KDA19", "num_units": 3, "tier_current": 1,
                                 "tier_total": 6, "style": 1}]}]}}


class _Ident:
    def is_configured(self):
        return True

    def platform(self):
        return "EUW1"

    def accounts(self):
        return [("Name", "TAG")]


def test_pull_without_a_tft_key_calls_nothing():
    riot = _FakeRiot(key=False)
    got = setdata_infer.pull(riot=riot, identity=_Ident())
    assert got["status"] == "no_key" and riot.calls == []


def test_pull_stores_reduced_records_without_identity(tmp_path):
    riot = _FakeRiot()
    got = setdata_infer.pull(root=tmp_path, riot=riot, identity=_Ident())
    assert got == {"status": "ok", "fetched": 2, "stored": 2}
    assert ("account", "europe") in riot.calls
    files = sorted(p.name for p in setdata_infer.match_v1_dir(tmp_path).iterdir())
    assert files == ["NA1_1.json", "NA1_2.json"]
    text = (setdata_infer.match_v1_dir(tmp_path) / "NA1_1.json").read_text(encoding="ascii")
    assert "PUUID" not in text and "Someone" not in text and "riotId" not in text
    again = setdata_infer.pull(root=tmp_path, riot=riot, identity=_Ident())
    assert again["fetched"] == 0, "a stored match is never fetched twice"
    boards = setdata_infer.trait_boards(19, root=tmp_path)
    assert len(boards) == 2 and boards[0]["traits"]["DA_KDA19"] == (3, 1, 6)


def test_run_without_a_key_prints_one_clear_line(tmp_path, monkeypatch):
    monkeypatch.setattr(setdata_infer, "pull", lambda root=None: {"status": "no_key",
                                                                   "fetched": 0, "stored": 0})
    buf = io.StringIO()
    got = setdata_infer.run(19, root=tmp_path, do_pull=True, out=buf)
    assert buf.getvalue() == setdata_infer.NO_KEY_LINE + "\n"
    assert got["status"] == "no-trait-bearing-boards" and got["boards"] == 0
    side = tmp_path / "runtime_setdata"
    assert sorted(p.name for p in side.iterdir()) == ["tft_set19_inferred.json",
                                                       "tft_set19_validation.json"]
    assert NO_KEY_ASCII(setdata_infer.NO_KEY_LINE)


def NO_KEY_ASCII(text):  # noqa: N802 - read as a predicate
    return text.isascii() and "API-Key-Riot-TFT.txt" in text and "RGAPI" not in text


def test_reduce_match_v1_refuses_junk():
    assert setdata_infer.reduce_match_v1(None) is None
    assert setdata_infer.reduce_match_v1({"metadata": {"match_id": "../x"}}) is None
