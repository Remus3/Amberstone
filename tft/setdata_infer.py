"""Infer a TFT set's unit traits and trait breakpoints from the operator's own matches."""
# tft/setdata_infer.py - s182 C4c (design: S7 research slice, prototype s7_infer.py).
#
# WHY: a new set can go live before any complete game-data source carries it
# (Set 19: CommunityDragon has no TFTSet19, DDragon has ids / names / costs
# only, the Riot patch notes name origins and unique traits but no class
# traits). Finished-match records that list every participant's units AND
# traits carry the missing facts implicitly: on each board, the number of
# units holding trait T is the trait's num_units (minus emblem holders). This
# module solves those equalities.
#
# ORDER OF AUTHORITY (per field, first non-empty wins): tracked data/meta >
# CommunityDragon > League client game data > Riot patch notes > THIS
# (inferred-own-matches) > DDragon partial. fill() only ever fills an EMPTY
# field or adds a class trait to a unit whose trait list the patch notes left
# incomplete; it never removes or overrides a patch-notes value. A
# disagreement is REPORTED (cross_check), never resolved silently.
#
# INPUTS (own data only; nothing third-party):
#   - the League client's TFT match history kept raw in data/postgame_stats.db
#     raw_documents (kind "match"; full Riot shape, all 8 participants with
#     traits[{name, num_units, tier_current, tier_total}]), read-only;
#   - parsed data/tft_matches/<id>.history.json (traits name / units / tier);
#   - TFT-Match-V1 records pulled by `--pull` into data/tft/match_v1/ (reduced
#     to units + traits; no puuid, no riot id) once a TFT-entitled key exists.
# The standalone TFT client's end-of-game file (TFTEoGStats.json) has NO
# traits at all, so its records cannot feed this.
#
# METHOD (exact, bounded): 0/1 variables x[unit, trait]; per board and trait
# in the observed universe: sum over the board's distinct units of x =
# num_units - emblem holders (an absent trait = 0); an emblem holder is x = 0
# for that trait. A greedy maximum consistent subset drops and COUNTS the
# constraints that cannot hold (augment-granted +1, form changes), then
# propagation, then per-variable probing with a bounded exhaustive search: a
# value is "determined" only when the opposite value is proven infeasible.
# Breakpoints: per trait, intervals from (num_units, tier_current,
# tier_total); a breakpoint is filled only when every interval is a point.
# Validated on Set 18 own data (S7): 134 of 136 memberships right at 10 games.
#
# No clock, no randomness: same boards in, same output out. CLI:
#   python -m tft.setdata_infer --set 19 [--pull] [--root DIR]
from __future__ import annotations

import argparse
import gzip
import importlib
import json
import logging
import re
import sqlite3
import sys
import zlib
from collections import defaultdict
from pathlib import Path
from typing import Any

from core import polled_json
from tft import setdata_cache, tft_set

logger = logging.getLogger("rc.tft.setdata_infer")

ROOT = Path(__file__).resolve().parent.parent

SOURCE = "inferred-own-matches"
STATUS_OK = "ok"
STATUS_NO_BOARDS = "no-trait-bearing-boards"
PROBE_BUDGET = 20000
MAX_REPORT_ROWS = 200
PULL_COUNT = 20
INFERRED_NAME = "tft_set{n}_inferred.json"
MATCH_V1_DIR = ("data", "tft", "match_v1")
POSTGAME_DB = ("data", "postgame_stats.db")
HISTORY_DIR = ("data", "tft_matches")
# A trait has a handful of tiers (Riot's tier_total); an observation claiming
# more than MAX_TIERS, or a tier past it, is a corrupt record and not evidence
# (S144-T-2911: an absurd tier_total drove the O(tiers^2) solver for minutes).
MAX_TIERS = 16
# An unbounded breakpoint is tracked as this sentinel and reported as None; the
# strictly-increasing pass lowers it by at most MAX_TIERS, so it can never decay
# into a fabricated finite bound (S144-T-2912).
_UNBOUNDED = 1 << 30
_REGIONAL = {
    "NA1": "americas", "BR1": "americas", "LA1": "americas", "LA2": "americas",
    "EUW1": "europe", "EUN1": "europe", "TR1": "europe", "RU": "europe", "ME1": "europe",
    "KR": "asia", "JP1": "asia",
    "OC1": "sea", "PH2": "sea", "SG2": "sea", "TH2": "sea", "TW2": "sea", "VN2": "sea",
}
_MATCH_ID_RE = re.compile(r"^[A-Za-z0-9]{1,8}_\d{1,20}$")
NO_KEY_LINE = ("TFT key absent (API-Key-Riot-TFT.txt): --pull skipped, "
               "inferring from stored matches only")


class Infeasible(Exception):
    """A constraint set with no 0/1 solution."""


# -- boards --------------------------------------------------------------------------

def _int(value: object) -> int:
    # A count field as an int; anything else (bool, None, a container, a
    # non-finite float that json.loads reads from Infinity / NaN) is 0. int()
    # of an infinite float raises OverflowError, which no caller expects
    # (S144-T-2910).
    if isinstance(value, bool):
        return 0
    try:
        return int(value)
    except (TypeError, ValueError, OverflowError):
        return 0


def _str(value: object) -> str:
    return value.strip() if isinstance(value, str) else ""


def make_board(game: str, units: object, traits: object) -> dict | None:
    """Return one board {game, units {api: [items]}, traits {api: (n, tier, total)}}.

    units: rows with character_id and itemNames / items; traits: rows with
    name and num_units (or units) / tier_current (or tier) / tier_total.
    None when the board has no units or no traits (nothing to learn).
    """
    out_units: dict = {}
    for u in units if isinstance(units, list) else []:
        if not isinstance(u, dict):
            continue
        cid = _str(u.get("character_id"))
        if not cid:
            continue
        raw = u.get("itemNames") if isinstance(u.get("itemNames"), list) else u.get("items")
        items = []
        for i in raw if isinstance(raw, list) else []:
            name = _str(i.get("name_id")) if isinstance(i, dict) else _str(i)
            if name:
                items.append(name)
        out_units.setdefault(cid, []).extend(items)
    out_traits: dict = {}
    for t in traits if isinstance(traits, list) else []:
        if not isinstance(t, dict) or not _str(t.get("name")):
            continue
        n = _int(t.get("num_units", t.get("units")))
        tier = _int(t.get("tier_current", t.get("tier")))
        out_traits[_str(t["name"])] = (n, tier, _int(t.get("tier_total")))
    if not out_units or not out_traits:
        return None
    return {"game": str(game), "units": {k: sorted(v) for k, v in sorted(out_units.items())},
            "traits": dict(sorted(out_traits.items()))}


def _decode(body: object) -> object:
    raw = bytes(body) if isinstance(body, (bytes, bytearray, memoryview)) else None
    if raw is None:
        return None
    for fn in (gzip.decompress, zlib.decompress, lambda b: b):
        try:
            return json.loads(fn(raw))
        except (OSError, ValueError, zlib.error, EOFError, RecursionError):
            # RecursionError: a deeply nested body blows the decoder's stack;
            # that document is unreadable, not fatal to every board (S144-T-2914)
            continue
    return None


def _set_matches(doc: dict, n: int) -> bool:
    core = _str(doc.get("tft_set_core_name") or doc.get("set_core_name"))
    num = doc.get("tft_set_number", doc.get("set_number"))
    return core == f"TFTSet{n}" or (core == "" and _int(num) == n)


def _boards_raw_documents(root: Path, n: int) -> dict:
    db = root.joinpath(*POSTGAME_DB)
    if not db.is_file():
        return {}
    out: dict = {}
    # as_uri() percent-encodes the path: a raw '#' or '?' in the root would end
    # the URI early, dropping mode=ro and opening (creating) another file
    # read-write (S144-T-2913).
    con = sqlite3.connect(f"{db.resolve().as_uri()}?mode=ro", uri=True)
    try:
        rows = con.execute(
            "SELECT match_id, body FROM raw_documents WHERE kind = 'match' ORDER BY match_id",
        ).fetchall()
    finally:
        con.close()
    for mid, body in rows:
        doc = _decode(body)
        j = doc.get("json") if isinstance(doc, dict) else None
        if not isinstance(j, dict) or not _set_matches(j, n):
            continue
        boards = [make_board(str(mid), p.get("units"), p.get("traits"))
                  for p in j.get("participants") or [] if isinstance(p, dict)]
        out[str(mid)] = [b for b in boards if b]
    return out


def _boards_history(root: Path, n: int) -> dict:
    out: dict = {}
    folder = root.joinpath(*HISTORY_DIR)
    for path in sorted(folder.glob("*.history.json")) if folder.is_dir() else []:
        doc = tft_set.load_json_file(path)
        if not doc or not _set_matches(doc, n):
            continue
        gid = _str(str(doc.get("game_id") or path.name.split(".")[0]))
        boards = [make_board(gid, p.get("board"), p.get("traits"))
                  for p in doc.get("players") or [] if isinstance(p, dict)]
        out[gid] = [b for b in boards if b]
    return out


def match_v1_dir(root: str | Path | None = None) -> Path:
    """Return the gitignored store of reduced TFT-Match-V1 records."""
    return Path(root if root is not None else ROOT).joinpath(*MATCH_V1_DIR)


def _boards_match_v1(root: Path, n: int) -> dict:
    out: dict = {}
    folder = match_v1_dir(root)
    for path in sorted(folder.glob("*.json")) if folder.is_dir() else []:
        doc = tft_set.load_json_file(path)
        if not doc or not _set_matches(doc, n):
            continue
        mid = _str(doc.get("match_id")) or path.stem
        gid = mid.rsplit("_", 1)[-1]
        boards = [make_board(gid, p.get("units"), p.get("traits"))
                  for p in doc.get("participants") or [] if isinstance(p, dict)]
        out[gid] = [b for b in boards if b]
    return out


def trait_boards(n: int, *, root: str | Path | None = None) -> list:
    """Return every trait-bearing board of set n in the operator's own records.

    One game counts once: the raw LCU history wins, then the parsed history
    file, then a TFT-Match-V1 record of the same game id. Sorted by game id,
    then board order. Read-only.
    """
    base = Path(root if root is not None else ROOT)
    games: dict = {}
    for loader in (_boards_raw_documents, _boards_history, _boards_match_v1):
        for gid, boards in loader(base, int(n)).items():
            if boards and gid not in games:
                games[gid] = boards
    return [b for gid in sorted(games) for b in games[gid]]


# -- the solver (port of the S7 prototype) ------------------------------------------------

def _norm(api: str) -> str:
    s = re.sub(r"^DA_", "", api)
    s = re.sub(r"(Set)?\d+", "", s)
    return s.replace("Emblem", "").replace("_", "").lower()


def emblem_map(item_apis: Any, trait_apis: Any) -> dict:
    """Map emblem item apis to the trait api they grant (normalised api match)."""
    by = {_norm(t): t for t in trait_apis}
    out = {}
    for it in sorted(item_apis):
        if "Emblem" not in it or "Phantom" in it or "Augment" in it:
            continue
        t = by.get(_norm(it))
        if t:
            out[it] = t
    return out


class _System:
    def __init__(self, boards: list) -> None:
        self.units = sorted({u for b in boards for u in b["units"]})
        self.traits = sorted({t for b in boards for t in b["traits"]})
        items = {i for b in boards for its in b["units"].values() for i in its}
        self.emb = emblem_map(items, self.traits)
        self.cons: list = []
        self.fixed: dict = {}
        self.bad = 0
        for b in boards:
            holders: dict = defaultdict(set)
            for u, its in b["units"].items():
                for i in its:
                    t = self.emb.get(i)
                    if t:
                        holders[t].add(u)
                        self.fixed[(u, t)] = 0  # no unit equips its own trait's emblem
            for t in self.traits:
                n = b["traits"].get(t, (0, 0, 0))[0]
                target = n - len(holders.get(t, ()))
                vs = tuple((u, t) for u in sorted(b["units"]))
                if target < 0 or target > len(vs):
                    self.bad += 1
                    continue
                self.cons.append((vs, target))
        self.by_var: dict = defaultdict(list)
        self.dropped = 0
        self.conflicts = 0

    def propagate(self, assign: dict, queue: Any = None) -> dict:
        queue = list(range(len(self.cons))) if queue is None else list(queue)
        seen = set(queue)
        while queue:
            ci = queue.pop()
            seen.discard(ci)
            vs, target = self.cons[ci]
            s, unk = 0, []
            for v in vs:
                a = assign.get(v)
                if a is None:
                    unk.append(v)
                else:
                    s += a
            if s > target or s + len(unk) < target:
                raise Infeasible(ci)
            if not unk:
                continue
            val = 0 if s == target else (1 if s + len(unk) == target else None)
            if val is None:
                continue
            for v in unk:
                assign[v] = val
                for cj in self.by_var[v]:
                    if cj not in seen:
                        seen.add(cj)
                        queue.append(cj)
        return assign

    def _dfs(self, assign: dict, budget: list) -> bool | None:
        budget[0] -= 1
        if budget[0] < 0:
            return None
        best = None
        for vs, _target in self.cons:
            unk = [v for v in vs if v not in assign]
            if unk and (best is None or len(unk) < len(best)):
                best = unk
        if best is None:
            return True
        v = best[0]
        for val in (1, 0):
            a = dict(assign)
            a[v] = val
            try:
                self.propagate(a, self.by_var[v])
            except Infeasible:
                continue
            r = self._dfs(a, budget)
            if r or r is None:
                return r
        return False

    def consistent_subset(self) -> dict:
        order = sorted(range(len(self.cons)),
                       key=lambda i: (self.cons[i][1] != 0, len(self.cons[i][0]), i))
        full = self.cons
        self.cons = []
        self.by_var = defaultdict(list)
        assign = dict(self.fixed)
        for ci in order:
            vs, t = full[ci]
            idx = len(self.cons)
            self.cons.append((vs, t))
            for v in vs:
                self.by_var[v].append(idx)
            trial = dict(assign)
            try:
                self.propagate(trial, [idx])
            except Infeasible:
                self.cons.pop()
                for v in vs:
                    self.by_var[v].pop()
                self.dropped += 1
                continue
            assign = trial
        return assign

    def _probe(self, result: dict, v: tuple, budget: int) -> dict:
        feas: dict = {}
        for val in (0, 1):
            a = dict(result)
            a[v] = val
            try:
                self.propagate(a, self.by_var[v])
            except Infeasible:
                feas[val] = False
                continue
            feas[val] = self._dfs(a, [budget])
        return feas

    def solve(self, budget: int = PROBE_BUDGET) -> dict:
        result = self.propagate(self.consistent_subset())
        allvars = {v for vs, _ in self.cons for v in vs}
        for v in sorted(allvars - set(result)):
            if v in result:
                continue
            feas = self._probe(result, v, budget)
            if feas[0] is False and feas[1] is False:
                self.conflicts += 1
                continue
            if feas[0] is False:
                result[v] = 1
            elif feas[1] is False:
                result[v] = 0
            if v in result:
                self.propagate(result, self.by_var[v])
        return result


def _intervals(rows: list) -> list:
    # rows are in-range (breakpoint_intervals filters on MAX_TIERS), so tot is
    # bounded and the fixpoint below is cheap.
    totals = {tot for _, _, tot in rows if tot}
    tot = max(totals) if totals else max(k for _, k, _ in rows)
    lb = [1] * (tot + 1)
    ub = [_UNBOUNDED] * (tot + 1)
    for n, k, _ in rows:
        for i in range(1, tot + 1):
            if i <= k:
                ub[i] = min(ub[i], n)
            else:
                lb[i] = max(lb[i], n + 1)
    for _ in range(tot + 1):
        for i in range(2, tot + 1):
            lb[i] = max(lb[i], lb[i - 1] + 1)
        for i in range(tot - 1, 0, -1):
            ub[i] = min(ub[i], ub[i + 1] - 1)
    open_floor = _UNBOUNDED - MAX_TIERS - 1
    return [[lb[i], ub[i] if ub[i] < open_floor else None] for i in range(1, tot + 1)]


def _in_range(row: tuple) -> bool:
    n, tier, total = row
    return 0 <= n <= _UNBOUNDED // 2 and 0 <= tier <= MAX_TIERS and 0 <= total <= MAX_TIERS


def breakpoint_intervals(boards: list) -> dict:
    """Return trait api -> {intervals, determined, observations} from (n, tier, total)."""
    # An observation with a negative value, or a tier / tier_total past
    # MAX_TIERS, is dropped (not counted); a trait left with none is absent.
    obs: dict = defaultdict(list)
    for b in boards:
        for t, row in b["traits"].items():
            if _in_range(tuple(row)):
                obs[t].append(tuple(row))
    out = {}
    for t in sorted(obs):
        ivs = _intervals(obs[t])
        # without tier_total the number of tiers is only a lower bound (a top
        # tier never reached is invisible), so nothing is determined
        known = any(tot for _, _, tot in obs[t])
        out[t] = {"intervals": ivs, "observations": len(obs[t]), "tier_total_known": known,
                  "determined": known and bool(ivs) and all(lo == hi for lo, hi in ivs)}
    return out


def infer(boards: list, n: int | None = None) -> dict:
    """Return the inference over boards (PURE, deterministic).

    {"_set", "_source", "status", "boards", "games", "traits_seen", "units":
    {api: {"traits": [trait api], "ambiguous": [trait api], "determined"}},
    "breakpoints": {trait api: {...}}, "emblems", "dropped_constraints",
    "inconsistent_constraints", "conflicts"}. status "no-trait-bearing-boards"
    when there is nothing to learn from.
    """
    boards = [b for b in boards or [] if isinstance(b, dict) and b.get("units") and b.get("traits")]
    out: dict = {"_set": n, "_source": SOURCE, "boards": len(boards),
                 "games": sorted({str(b.get("game")) for b in boards})}
    if not boards:
        out.update(status=STATUS_NO_BOARDS, traits_seen=[], units={}, breakpoints={},
                   emblems={}, dropped_constraints=0, inconsistent_constraints=0, conflicts=0)
        return out
    sysm = _System(boards)
    res = sysm.solve()
    allvars = {v for vs, _ in sysm.cons for v in vs}
    units = {}
    for u in sysm.units:
        has = sorted(t for t in sysm.traits if res.get((u, t)) == 1)
        amb = sorted(t for t in sysm.traits if (u, t) in allvars and (u, t) not in res)
        units[u] = {"traits": has, "ambiguous": amb, "determined": not amb}
    out.update(status=STATUS_OK, traits_seen=sysm.traits, units=units,
               breakpoints=breakpoint_intervals(boards), emblems=sysm.emb,
               dropped_constraints=sysm.dropped, inconsistent_constraints=sysm.bad,
               conflicts=sysm.conflicts)
    return out


# -- against an extract ----------------------------------------------------------------------

def _trait_resolver(extract: dict) -> tuple:
    # (trait api -> extract trait row, extract trait name -> api)
    rows = [t for t in extract.get("traits") or [] if isinstance(t, dict) and t.get("apiName")]
    by_api = {t["apiName"]: t for t in rows}
    by_norm: dict = {}
    for t in rows:
        by_norm.setdefault(_norm(t["apiName"]), []).append(t)

    def row_of(api: str) -> dict | None:
        if api in by_api:
            return by_api[api]
        hits = by_norm.get(_norm(api)) or []
        return hits[0] if len(hits) == 1 else None

    return row_of, {t.get("name"): t["apiName"] for t in rows}


def _ok(inferred: object) -> bool:
    return isinstance(inferred, dict) and inferred.get("status") == STATUS_OK


def _check_units(extract: dict, inferred: dict, row_of: Any, name_to_api: dict) -> dict:
    rows = {u.get("apiName"): u for u in extract.get("units") or [] if isinstance(u, dict)}
    seen_api = {r["apiName"] for r in (row_of(t) for t in inferred["traits_seen"]) if r}
    agree = disagree = only = 0
    rows_out = []
    for api, inf in sorted(inferred["units"].items()):
        row = rows.get(api)
        if row is None:
            rows_out.append({"unit": api, "issue": "unit not in the extract"})
            continue
        mine = {name_to_api.get(t) for t in row.get("traits") or []} & seen_api
        has = {r["apiName"] for r in (row_of(t) for t in inf["traits"]) if r}
        amb = {r["apiName"] for r in (row_of(t) for t in inf["ambiguous"]) if r}
        for t in sorted(mine):
            if t in has:
                agree += 1
            elif t not in amb:
                disagree += 1
                rows_out.append({"unit": api, "trait": t, "source": row.get("traits_source"),
                                 "issue": "extract member, inferred NOT"})
        for t in sorted(has - mine):
            only += 1
            if extract.get("_complete"):
                disagree += 1
                rows_out.append({"unit": api, "trait": t, "issue": "inferred member, extract NOT"})
    return {"membership_agree": agree, "membership_disagree": disagree,
            "inferred_only": only, "rows": rows_out}


def _check_breakpoints(extract: dict, inferred: dict, row_of: Any) -> dict:
    agree = disagree = 0
    rows_out = []
    for api, bp in sorted(inferred["breakpoints"].items()):
        row = row_of(api)
        want = sorted(row.get("breakpoints") or []) if row else []
        if not want:
            continue
        ivs = bp["intervals"]
        ok = len(want) == len(ivs) and all(
            lo <= w and (hi is None or w <= hi) for w, (lo, hi) in zip(want, ivs))
        if ok:
            agree += 1
        else:
            disagree += 1
            rows_out.append({"trait": row["apiName"], "source": row.get("breakpoints_source"),
                             "issue": "breakpoints outside the inferred intervals",
                             "extract": want, "inferred": ivs})
    return {"bp_agree": agree, "bp_disagree": disagree, "rows": rows_out}


def cross_check(extract: object, inferred: object) -> dict:
    """Compare an extract with the inference; every disagreement is listed."""
    n = inferred.get("_set") if isinstance(inferred, dict) else None
    report: dict = {"_set": n, "_source": SOURCE, "status": None, "boards": 0,
                    "membership_agree": 0, "membership_disagree": 0, "inferred_only": 0,
                    "bp_agree": 0, "bp_disagree": 0, "disagreements": []}
    if not _ok(inferred) or not isinstance(extract, dict):
        report["status"] = inferred.get("status") if isinstance(inferred, dict) else None
        return report
    row_of, name_to_api = _trait_resolver(extract)
    units = _check_units(extract, inferred, row_of, name_to_api)
    bps = _check_breakpoints(extract, inferred, row_of)
    rows = units.pop("rows") + bps.pop("rows")
    report.update(units, **bps, status=STATUS_OK, boards=inferred["boards"],
                  disagreements=rows[:MAX_REPORT_ROWS])
    return report


def _fill_units(extract: dict, inferred: dict, row_of: Any) -> tuple:
    out, filled = [], 0
    for u in extract.get("units") or []:
        row = dict(u)
        inf = inferred["units"].get(row.get("apiName"))
        names = [r["name"] for r in (row_of(t) for t in (inf or {}).get("traits", [])) if r]
        mine = list(row.get("traits") or [])
        source = row.get("traits_source")
        add = [n for n in names if n not in mine]
        if add and not mine:
            row["traits"], row["traits_source"] = add, SOURCE
            filled += 1
        elif add and source == setdata_cache.PATCHNOTES_ORIGIN and row.get("traits_complete") is False:
            # the notes name origins only: a determined class trait is ADDED,
            # never in place of a patch-notes trait
            row["traits"] = mine + add
            row["traits_source"] = f"{source}+{SOURCE}"
            filled += 1
        out.append(row)
    return out, filled


def _fill_traits(extract: dict, inferred: dict) -> tuple:
    by_api = dict(inferred["breakpoints"])
    for api in list(by_api):
        by_api.setdefault(_norm(api), by_api[api])
    out, filled = [], 0
    for t in extract.get("traits") or []:
        row = dict(t)
        bp = by_api.get(row.get("apiName")) or by_api.get(_norm(_str(row.get("apiName"))))
        if not row.get("breakpoints") and bp and bp["determined"]:
            row["breakpoints"] = [lo for lo, _hi in bp["intervals"]]
            row["breakpoints_source"] = SOURCE
            filled += 1
        out.append(row)
    return out, filled


def fill(extract: object, inferred: object) -> object:
    """Gap-fill a PARTIAL extract from the inference; never overrides a value.

    Unit traits: an empty list gets the determined memberships; a patch-notes
    list marked incomplete gains determined traits it lacks (never loses one).
    Breakpoints: only an empty field, only when every interval is a point.
    Filled fields carry source "inferred-own-matches"; `_complete` is kept.
    """
    if not _ok(inferred) or not isinstance(extract, dict) or extract.get("_complete"):
        return extract
    row_of, _ = _trait_resolver(extract)
    units, n_units = _fill_units(extract, inferred, row_of)
    traits, n_traits = _fill_traits(extract, inferred)
    if not (n_units or n_traits):
        return extract
    filled = dict(extract, units=units, traits=traits)
    done = [x for x in extract.get("_overlays") or [] if isinstance(x, str)]
    extra = {"_overlays": done if SOURCE in done else [*done, SOURCE],
             "_inferred": {"boards": inferred["boards"], "units_filled": n_units,
                           "traits_filled": n_traits}}
    return setdata_cache._rebuild(filled, extra=extra)  # noqa: SLF001 - sibling module


# -- pulling TFT-Match-V1 records -------------------------------------------------------------

def reduce_match_v1(doc: object) -> dict | None:
    """Return a TFT-Match-V1 match as units + traits only (no puuid, no riot id)."""
    if not isinstance(doc, dict):
        return None
    meta = doc.get("metadata") if isinstance(doc.get("metadata"), dict) else {}
    info = doc.get("info") if isinstance(doc.get("info"), dict) else {}
    mid = _str(meta.get("match_id"))
    if not _MATCH_ID_RE.match(mid):
        return None
    parts = []
    for p in info.get("participants") or []:
        if not isinstance(p, dict):
            continue
        units = [{"character_id": _str(u.get("character_id")),
                  "itemNames": [i for i in u.get("itemNames") or [] if isinstance(i, str)]}
                 for u in p.get("units") or [] if isinstance(u, dict) and _str(u.get("character_id"))]
        # counts coerced to ints: a non-finite or non-scalar value would make
        # _write_json raise mid-pull and lose every later match (S144-T-2915)
        traits = [{"name": _str(t.get("name")),
                   **{k: _int(t.get(k)) for k in ("num_units", "tier_current", "tier_total",
                                                  "style")}}
                  for t in p.get("traits") or [] if isinstance(t, dict) and _str(t.get("name"))]
        parts.append({"placement": _int(p.get("placement")), "units": units, "traits": traits})
    return {"match_id": mid, "tft_set_number": _int(info.get("tft_set_number")),
            "tft_set_core_name": _str(info.get("tft_set_core_name")), "participants": parts}


def _write_json(path: Path, doc: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(doc, indent=1, sort_keys=True, ensure_ascii=True, allow_nan=False)
    polled_json.atomic_write_bytes(path, (text + "\n").encode("ascii"))


def regional_route(platform: object) -> str:
    """Return the Riot regional cluster that serves a platform ("NA1" -> "americas")."""
    return _REGIONAL.get(_str(platform).upper(), "americas")


def pull(*, root: str | Path | None = None, riot: Any = None, identity: Any = None,
         count: int = PULL_COUNT) -> dict:
    """Store the operator's recent TFT-Match-V1 matches (reduced) under data/tft/match_v1/.

    Runs only with a TFT-entitled key (API-Key-Riot-TFT.txt, read by
    core/riot_api.py; never logged here). Returns counts only:
    {"status", "fetched", "stored"}, status "ok", "no_key", "no_identity",
    "no_account", "refused" (Riot refused the key) or "error" (another failed call).
    """
    # One dynamic-load call site for both lazy deps (dynamic_load census: one call
    # per listed site); each module is imported only when the caller passes none.
    riot, identity = (
        mod or importlib.import_module(name)
        for mod, name in ((riot, "core.riot_api"), (identity, "core.operator_identity"))
    )
    out = {"status": "ok", "fetched": 0, "stored": 0}
    with riot.tft_key_scope() as has_key, riot.track_outcomes() as seen:
        if not has_key:
            return dict(out, status="no_key")
        if not identity.is_configured():
            return dict(out, status="no_identity")
        regional = regional_route(identity.platform())
        store = match_v1_dir(root)
        accounts = 0
        for name, tag in identity.accounts():
            acct = riot.get_account_by_riot_id(name, tag, region=regional)
            puuid = acct.get("puuid") if isinstance(acct, dict) else None
            if not puuid:
                continue
            accounts += 1
            for mid in riot.get_tft_match_ids(puuid, count=count, region=regional) or []:
                if not isinstance(mid, str) or not _MATCH_ID_RE.match(mid):
                    continue
                path = store / f"{mid}.json"
                if path.exists():
                    continue
                reduced = reduce_match_v1(riot.get_tft_match(mid, region=regional))
                out["fetched"] += 1
                if reduced is not None:
                    _write_json(path, reduced)
                    out["stored"] += 1
        out["status"] = seen.status("ok" if accounts else "no_account")
    return out


# -- CLI ---------------------------------------------------------------------------------------

def run(n: int, *, root: str | Path | None = None, do_pull: bool = False,
        out: Any = None) -> dict:
    """Pull (optional), infer, write the sidecars, re-apply the gap fills; counts only."""
    out = out or sys.stdout
    summary: dict = {"set": n}
    if do_pull:
        got = pull(root=root)
        if got["status"] == "no_key":
            out.write(NO_KEY_LINE + "\n")
        summary["pull"] = got
    inferred = infer(trait_boards(n, root=root), n)
    extract = tft_set.load_cdragon(n, root=root)
    report = cross_check(extract, inferred)
    folder = tft_set.setdata_dir(root)
    _write_json(folder / INFERRED_NAME.format(n=n), inferred)
    _write_json(folder / setdata_cache.VALIDATION_NAME.format(n=n), report)
    applied = setdata_cache.reapply(n, root=root)
    summary.update(status=inferred["status"], boards=inferred["boards"],
                   units_determined=sum(1 for u in inferred["units"].values() if u["determined"]),
                   traits_bp_determined=sum(1 for b in inferred["breakpoints"].values()
                                            if b["determined"]),
                   disagreements=report["membership_disagree"] + report["bp_disagree"],
                   extract_origin=applied.get("origin"), extract_error=applied.get("error"))
    return summary


def main(argv: list[str] | None = None) -> int:
    """Run the CLI: python -m tft.setdata_infer --set N [--pull]."""
    ap = argparse.ArgumentParser(description="Infer TFT set data from your own matches.")
    ap.add_argument("--set", dest="set_number", type=int, required=True)
    ap.add_argument("--pull", action="store_true",
                    help="first fetch recent TFT-Match-V1 matches (needs a TFT key)")
    ap.add_argument("--root", type=Path, default=None)
    args = ap.parse_args(argv)
    summary = run(args.set_number, root=args.root, do_pull=args.pull)
    sys.stdout.write(json.dumps(summary, ensure_ascii=True, sort_keys=True) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
