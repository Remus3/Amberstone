"""DS comprehensive cross-eval - deterministic per-champion data harness.

ONE analysis unit per champion (never grouped). Emits un-fakeable scorer +
rewind_history.db data so the per-champion judge agent anchors its verdict on
ground truth, not eyeballed rankings (the seed lesson:
ops/audit/DS_BRUISER_DAMAGE_TYPE_2026-06-16.md).

Gate (Gemini-locked 2026-06-16):
  D1 report-first (nominate retunes, no blind change).
  D2 anchor = rewind WIN outcomes; owned-side(operator) n>=8 -> outcome_self,
     elif all-player n>=8 -> outcome_all, else synthetic.
  D3 self-rune procs only (burst/assassin); enemy/ally runes OUT (no scorer surface).
  RISK = isolate ARAM modifiers from SR: mode-SEGREGATED anchor + mode-matched
     scorer call (scorer applies ARAM mods when mode=ARAM).

Read-only. No engine change. ASCII only.

Usage: python tools/ds_cross_eval/probe_champion.py <Champion> [--out DIR]
Writes <out>/data/<canon>.json. Prints the JSON path. Exit 1 with one stderr
line and NO record written (a prior record is kept) when the probe cannot
produce real data: a canonical id that is not ASCII letters and digits (it is
the record's file name), a missing or unreadable rewind DB (opened read-only,
never created), or any comp-grid cell the DS ranker did not answer (an outage
must not be recorded as a comp-blind scorer). Every numeric field written is
a finite number, so the record is strict JSON.
"""
from __future__ import annotations

import argparse
import json
import math
import re
import sqlite3
import sys
from contextlib import closing
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from core import ds_patch_resolver, polled_json  # noqa: E402
from core.archetype_picks import canonical_champion_id, get_archetype_for  # noqa: E402
from core.daemon_slayer_client import rank_for_primary_archetype  # noqa: E402

DB = ROOT / "data" / "rewind_history.db"
DS_PATCH_FILE = ROOT / "data" / "daemon_slayer" / "current.txt"
OPERATOR = "SamplePlayer"  # owned-side; taglines Vayne(old)+Trist(new)

# scorer mode -> DB game_mode
MODE_DB = {"ARAM": "ARAM", "SR": "CLASSIC"}

# comp grid: (label, ad_share, ap_share, armor, mr, max_hp)
SQUISHY = {"armor": 60.0, "mr": 50.0, "max_hp": 1800.0}
TANKY = {"armor": 180.0, "mr": 150.0, "max_hp": 3500.0}
GRID = [
    ("ad_squishy", 0.85, 0.10, SQUISHY),
    ("bal_squishy", 0.50, 0.50, SQUISHY),
    ("ap_squishy", 0.10, 0.85, SQUISHY),
    ("ad_tanky", 0.85, 0.10, TANKY),
    ("ap_tanky", 0.10, 0.85, TANKY),
]
LEVEL = 13

# A DDragon patch string ("16.12.1"); the DS patch text becomes a path
# component, so anything else ("../..", a separator) reads as no patch.
_PATCH_RE = re.compile(r"[0-9]+(?:\.[0-9]+){1,3}")
# A canonical DDragon champion id ("MonkeyKing", "Kaisa"); it is the record's
# file name, so a separator, a dot or a drive colon can never reach the path.
_CANON_RE = re.compile(r"[A-Za-z0-9]+")


class ProbeError(RuntimeError):
    """The probe cannot produce a real record; main prints it and exits 1."""


def _ds_patch() -> str:
    # utf-8-sig: a BOM'd pointer kept U+FEFF through strip(), so the DS
    # patch read as "" and the names fell back to the newest dir (S144-Q-489).
    try:
        text = DS_PATCH_FILE.read_text(encoding="utf-8-sig").strip()
    except (OSError, ValueError):
        return ""
    return text if _PATCH_RE.fullmatch(text) else ""


# The fallback when the DS patch's own item.json is missing or junk; the
# order comes from core.ds_patch_resolver, never from a patch literal.
def _ddragon_patches() -> list[str]:
    """DDragon patch dirs holding item.json, newest first (numeric order)."""
    base = ROOT / "data" / "meta_build" / "ddragon"
    try:
        names = [d.name for d in base.iterdir()]
    except OSError:
        return []
    found = [n for n in names if ds_patch_resolver.is_patch_name(n)
             and (base / n / "item.json").is_file()]
    return sorted(found, key=ds_patch_resolver.patch_key, reverse=True)


def _item_names() -> dict:
    patch = _ds_patch()
    patches = [p for p in (patch, *_ddragon_patches()) if p]
    for name in dict.fromkeys(patches):
        p = ROOT / "data" / "meta_build" / "ddragon" / name / "item.json"
        try:
            j = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError, RecursionError):
            continue
        data = j.get("data") if isinstance(j, dict) else None
        if not isinstance(data, dict):
            continue
        out = {}
        for k, v in data.items():
            nm = v.get("name") if isinstance(v, dict) else None
            out[k] = nm if isinstance(nm, str) else k
        return out
    return {}


def _finite(v) -> float | None:
    """v as a finite float, or None (bool, NaN, Infinity, a string, junk)."""
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    try:
        f = float(v)
    except OverflowError:
        return None
    return f if math.isfinite(f) else None


def _item_id(v) -> int | None:
    """A rewind item cell as a positive int, or None (empty, junk text)."""
    if isinstance(v, bool):
        return None
    if isinstance(v, int):
        return v if v > 0 else None
    if isinstance(v, float):
        return int(v) if math.isfinite(v) and v.is_integer() and v > 0 else None
    if isinstance(v, str) and v.isascii() and v.isdigit():
        return int(v) or None
    return None


def _resolve_db_name(canon: str, db_names: set) -> str:
    if canon in db_names:
        return canon
    low = {n.lower(): n for n in db_names}
    return low.get(canon.lower(), canon)  # FiddleSticks vs Fiddlesticks


def _score_field(row: dict) -> float:
    """The first of the score keys holding a finite number, else 0.0."""
    for k in ("hybrid_delta_pct", "delta", "delta_dps"):
        f = _finite(row.get(k))
        if f is not None:
            return f
    return 0.0


def _rank_cell(canon: str, archetype: str, mode: str, ad: float, ap: float,
               prof: dict) -> tuple[list, str | None]:
    """One comp-grid cell. Raises ProbeError when the DS ranker gives no
    ok answer (down, refused, junk), so an outage never reads as data."""
    r = rank_for_primary_archetype(
        canon, archetype, level=LEVEL, item_ids=[], mode=mode,
        target_armor=prof["armor"], target_mr=prof["mr"],
        target_max_hp=prof["max_hp"], target_bonus_hp=0.0,
        target_current_hp_pct=1.0,
        enemy_ad_share=ad, enemy_ap_share=ap, top=40,
    )
    if not isinstance(r, dict) or r.get("ok") is not True:
        raise ProbeError("no DS ranking")
    ranked = r.get("ranked")
    rows = [row for row in (ranked if isinstance(ranked, list) else [])
            if isinstance(row, dict)]
    out = []
    for i, row in enumerate(rows):
        gold = row.get("gold")
        if isinstance(gold, float):
            gold = _finite(gold)
        elif isinstance(gold, bool) or not isinstance(gold, int):
            gold = None
        out.append({
            "rank": i + 1,
            "id": row.get("item_id"),
            "name": row.get("item_name"),
            "score": round(_score_field(row), 4),
            "d_ehp": round(_finite(row.get("delta_ehp")) or 0.0, 1),
            "d_dps": round(_finite(row.get("delta_dps")) or 0.0, 1),
            "gold": gold,
        })
    scorer = r.get("scorer")
    return out, scorer if isinstance(scorer, str) else None


def _responsiveness(cell_ad: list, cell_ap: list) -> dict:
    """Data-driven comp responsiveness: per-item rank shift ad_heavy->ap_heavy.

    Positive shift = item rose as AP share rose (MR-like). If the top mover's
    shift is small the scorer is comp-blind for this champ (the seed concern).
    With no item ranked in both cells there is no evidence either way, so
    comp_blind is None, never True.
    """
    rank_ad = {c["name"]: c["rank"] for c in cell_ad}
    rank_ap = {c["name"]: c["rank"] for c in cell_ap}
    shifts = []
    for name in set(rank_ad) & set(rank_ap):
        shift = rank_ad[name] - rank_ap[name]  # +ve = rose when AP up
        shifts.append((shift, name))
    shifts.sort(reverse=True)
    risers = [{"name": n, "shift": s} for s, n in shifts[:5] if s > 0]
    fallers = [{"name": n, "shift": s} for s, n in shifts[-5:] if s < 0]
    max_shift = shifts[0][0] if shifts else 0
    return {
        "max_positive_shift": max_shift,
        "top_risers_when_ap": risers,
        "top_fallers_when_ap": list(reversed(fallers)),
        # heuristic flag for the judge; None = no common item, no evidence
        "comp_blind": (max_shift < 3) if shifts else None,
    }


def _empirical(db: sqlite3.Connection, db_name: str, names: dict) -> dict:
    c = db.cursor()
    out = {}
    for smode, gmode in MODE_DB.items():
        modeblk = {}
        for scope in ("self", "all"):
            # win is a nullable column: a row with no outcome is no evidence
            where = "p.champion_name=? AND m.game_mode=? AND p.win IS NOT NULL"
            params = [db_name, gmode]
            if scope == "self":
                where += " AND p.riot_id_game_name=?"
                params.append(OPERATOR)
            base = (
                "FROM participants p JOIN matches m ON m.match_id=p.match_id "
                "WHERE " + where
            )
            n, wsum = c.execute(
                "SELECT COUNT(*), COALESCE(SUM(p.win),0) " + base, params
            ).fetchone()
            n = int(n or 0)
            wr = round(100.0 * wsum / n, 1) if n else None
            # item winrate: each completed item slot, n>=5
            items = []
            if n >= 1:
                # item0..item5 (the SELECT below excludes trinket item6);
                # single pass via UNION-like python aggregation
                rows = c.execute(
                    "SELECT p.item0,p.item1,p.item2,p.item3,p.item4,p.item5,p.win "
                    + base, params
                ).fetchall()
                agg = {}
                for r in rows:
                    win = 1 if r[6] else 0
                    seen = set()
                    for cell in r[:6]:
                        it = _item_id(cell)
                        if it is not None and it not in seen:
                            seen.add(it)
                            a = agg.setdefault(str(it), [0, 0])
                            a[0] += 1
                            a[1] += win
                for iid, (cnt, won) in agg.items():
                    if cnt >= 5:
                        items.append({
                            "id": iid, "name": names.get(iid, iid),
                            "n": cnt, "wr": round(100.0 * won / cnt, 1),
                        })
                items.sort(key=lambda x: x["n"], reverse=True)
                items = items[:10]
            modeblk[scope] = {"n": n, "wr": wr, "items": items}
        out[smode] = modeblk
    return out


def _evidence_tier(emp: dict) -> dict:
    tiers = {}
    for smode in ("ARAM", "SR"):
        m = emp.get(smode, {})
        if m.get("self", {}).get("n", 0) >= 8:
            tiers[smode] = "outcome_self"
        elif m.get("all", {}).get("n", 0) >= 8:
            tiers[smode] = "outcome_all"
        else:
            tiers[smode] = "synthetic"
    return tiers


def _read_rewind(canon: str, names: dict) -> tuple[str, dict]:
    """(db_name, empirical) from the rewind DB, opened READ-ONLY: a missing
    DB is never created, and the handle is closed on every path."""
    uri = DB.resolve().as_uri() + "?mode=ro"
    try:
        with closing(sqlite3.connect(uri, uri=True)) as db:
            db_names = {r[0] for r in db.execute(
                "SELECT DISTINCT champion_name FROM participants")
                if isinstance(r[0], str)}
            db_name = _resolve_db_name(canon, db_names)
            return db_name, _empirical(db, db_name, names)
    except sqlite3.Error as exc:
        raise ProbeError(
            f"rewind DB {DB.name} unreadable ({type(exc).__name__}: {exc})"
        ) from exc


def probe(champion: str) -> dict:
    canon = canonical_champion_id(champion) or champion
    if not isinstance(canon, str) or not _CANON_RE.fullmatch(canon):
        raise ProbeError(
            f"champion {champion!a} is not a canonical id (ASCII letters and "
            "digits only)")
    arch = get_archetype_for(canon)
    if not isinstance(arch, dict):
        arch = {}
    primary = arch.get("primary") or "carry"
    secondary = arch.get("secondary")
    names = _item_names()
    db_name, emp = _read_rewind(canon, names)
    tiers = _evidence_tier(emp)

    # comp grid on PRIMARY archetype, mode-matched to the richer anchor mode
    anchor_mode = "ARAM" if tiers.get("ARAM") != "synthetic" else "SR"
    grid_full = {}
    grid = {}
    scorer_name = None
    failed = []
    for label, ad, ap, prof in GRID:
        try:
            cell, sc = _rank_cell(canon, primary, anchor_mode, ad, ap, prof)
        except ProbeError:
            failed.append(label)
            continue
        scorer_name = sc or scorer_name
        grid_full[label] = cell          # full 40-deep (seed: movement at 14-60)
        grid[label] = cell[:12]          # display payload
    if failed:
        raise ProbeError(
            f"{canon}: no DS ranking for grid cell(s) {', '.join(failed)} "
            f"(archetype {primary}, mode {anchor_mode}); is DS :8860 up?")

    # comp axis depends on the scorer. EHP-bearing scorers (tank=ehp,
    # bruiser=hybrid) SHOULD respond to enemy DAMAGE TYPE. DPS/burst scorers
    # respond to TARGET RESIST (squishy vs tanky target), not enemy mix.
    ehp_bearing = scorer_name in ("ehp", "hybrid")
    dmg_type_resp = _responsiveness(
        grid_full.get("ad_squishy", []), grid_full.get("ap_squishy", []))
    target_resist_resp = _responsiveness(
        grid_full.get("ad_squishy", []), grid_full.get("ad_tanky", []))
    primary_axis = "enemy_damage_type" if ehp_bearing else "target_resist"
    primary_resp = dmg_type_resp if ehp_bearing else target_resist_resp
    resp = {
        "primary_axis": primary_axis,
        "comp_blind": primary_resp["comp_blind"],
        "enemy_damage_type": dmg_type_resp,
        "target_resist": target_resist_resp,
    }

    rune_relevant = scorer_name == "burst" or primary == "assassin"

    return {
        "champion": canon,
        "db_name": db_name,
        "archetype": {"primary": primary, "secondary": secondary,
                      "source": arch.get("source")},
        "scorer": scorer_name,
        "anchor_mode": anchor_mode,
        "evidence_tier": tiers,
        "comp_grid": grid,
        "responsiveness": resp,
        "rune_relevant": rune_relevant,
        "empirical": emp,
        "level": LEVEL,
    }


def _write_probe(fp: Path, data: dict) -> None:
    """Write one per-champion record atomically (RM-258). Same text as before:
    json.dumps(indent=2), ASCII-escaped, no trailing newline; atomic_write_text
    encodes the UTF-8 bytes itself, so there is no CRLF on Windows.
    allow_nan=False: a NaN / Infinity raises ValueError before any byte is
    written, so a record is always strict JSON."""
    polled_json.atomic_write_text(fp, json.dumps(data, indent=2,
                                                 allow_nan=False))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("champion")
    ap.add_argument("--out", default=str(ROOT / "ops" / "audit" / "ds_cross_eval"))
    a = ap.parse_args()
    try:
        data = probe(a.champion)
    except ProbeError as exc:
        print(f"probe_champion: FAILED: {exc}", file=sys.stderr)
        return 1
    outdir = Path(a.out) / "data"
    fp = outdir / (data["champion"] + ".json")
    try:
        outdir.mkdir(parents=True, exist_ok=True)
        _write_probe(fp, data)
    except (OSError, ValueError) as exc:
        print(f"probe_champion: WRITE FAILED: {type(exc).__name__}: "
              f"{str(exc)!a}", file=sys.stderr)
        return 1
    print(str(fp))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
