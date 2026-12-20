"""Build per-RANK, per-role cohort baselines across every tier.

    python tools/build_rank_baselines.py --wait-for-idle

The challenger baseline in `data/cohort_baselines.json` answers "vs the best".
It cannot answer "vs my peers", and comparing a Platinum player against
challenger returns p0 on everything - true, and useless as coaching. This
builds a baseline per tier so a finding can be scored against the right cohort.

CHEAPER THAN THE T0 BUILD: every metric exists on the Match-V5 participant, so
this needs ONE call per match - no timeline, no .rofl. That is what makes an
all-tiers sweep affordable at Riot's 100/120 s app cap.

COHORT GRANULARITY IS PER DIVISION. Iron I through Diamond IV are sampled and
reported separately, giving 28 divisional cohorts plus the three apex tiers
(MASTER / GRANDMASTER / CHALLENGER, which genuinely have no divisions) - 31
cohorts in total.

An earlier version merged divisions to save four-fifths of the calls. That was
the wrong call for coaching: Platinum IV and Platinum I are materially
different players, and a merged Platinum median flatters the bottom of the
tier and understates the top. The cost is real - roughly 4x the calls - and it
is paid deliberately.

Apex tiers are paged from their own league-v4 endpoints; every other cohort
comes from league-exp-v4 for that exact tier and division.

A run MERGES into the existing --out file: only the cohorts this run actually
sampled are rewritten, so backfilling a single cohort cannot destroy the other
30. A cohort that resolves no accounts, or whose games give no player row, is
listed under `skipped`, leaves any stored cohort alone and makes the process
exit non-zero - the file is still written, because a partial result is worth
keeping and a silent skip is how MASTER stayed missing for weeks. The same holds
for a cohort that lost more games to failed calls than it kept, when the stored
one has more games. An existing --out file that cannot be read stops the run
before the first Riot call (one line names it, exit 1): fix it, restore it or
move it away.

DO NOT RUN IN THE FIRST WEEKS AFTER A RANKED RESET. Accounts are picked by the
rank they show on the day of the run, and their last games are read whatever
their date, so shortly after a reset a cohort mixes skill levels. Riot names no
day on which ranks are settled, so nothing here enforces it: each cohort stores
the day it was sampled and the patches of its games, and a run prints one line
per stored cohort it replaces.

DO NOT RUN CONCURRENTLY with another RC ingest; --wait-for-idle blocks until
the others are done.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from core import cohort_baseline as cb                        # noqa: E402
from core import corpus_hygiene as ch                         # noqa: E402
from core import event_patterns as ep                         # noqa: E402
from core import riot_api                                     # noqa: E402
from core.ds_patch_resolver import patch_key                  # noqa: E402
from core.meta_crawl import patch_label                       # noqa: E402
from core.jsonl_append import open_log_sink                   # noqa: E402
from core.polled_json import atomic_write_text                # noqa: E402
from core.riot_retry import fetch_unthrottled                 # noqa: E402

PLATFORM = "na1"
REGION = "americas"
QUEUE = "RANKED_SOLO_5x5"

TIERS = ["IRON", "BRONZE", "SILVER", "GOLD", "PLATINUM", "EMERALD",
         "DIAMOND", "MASTER", "GRANDMASTER", "CHALLENGER"]
DIVISIONS = ["I", "II", "III", "IV"]
APEX = {"MASTER": "masterleagues", "GRANDMASTER": "grandmasterleagues",
        "CHALLENGER": "challengerleagues"}

_MIN_INTERVAL_S = 1.35
_last = 0.0


def _pace():
    global _last
    gap = time.monotonic() - _last
    if gap < _MIN_INTERVAL_S:
        time.sleep(_MIN_INTERVAL_S - gap)
    _last = time.monotonic()


# RM-484: calls that stayed rate limited after every retry. main() reads the
# delta per cohort so a throttled cohort is never written as a thin (or empty)
# sample over a good stored one.
_throttled = {"n": 0}


def _call(label, url, timeout=30.0):
    _pace()
    blob, throttled = fetch_unthrottled(
        lambda: riot_api._call(label, url, rate_limit_timeout_s=timeout))
    if throttled:
        _throttled["n"] += 1
    return blob


def cohorts(tiers) -> list:
    """(cohort_name, tier, division) for every cohort to sample.

    Apex tiers have no divisions, so their cohort name is the bare tier.
    """
    out = []
    for tier in tiers:
        if tier in APEX:
            out.append((tier, tier, None))
        else:
            for div in DIVISIONS:
                out.append((f"{tier}_{div}", tier, div))
    return out


def accounts_for_cohort(tier: str, division, want: int) -> list:
    """PUUIDs sampled from ONE cohort - a single tier+division, or an apex tier."""
    if tier in APEX:
        blob = _call("league_v4", f"https://{PLATFORM}.api.riotgames.com/lol/"
                                  f"league/v4/{APEX[tier]}/by-queue/{QUEUE}")
        entries = (blob or {}).get("entries") or []
        return [e["puuid"] for e in entries[:want] if e.get("puuid")]
    page = _call("league_exp_v4",
                 f"https://{PLATFORM}.api.riotgames.com/lol/league-exp/v4/"
                 f"entries/{QUEUE}/{tier}/{division}?page=1")
    return [e["puuid"] for e in (page or [])[:want] if e.get("puuid")]


# None means the call failed; an empty list is an account without ranked games.
def match_ids(puuid: str, count: int) -> list | None:
    return _call("match_v5_ids",
                 f"https://{REGION}.api.riotgames.com/lol/match/v5/matches/"
                 f"by-puuid/{puuid}/ids?queue=420&start=0&count={count}")


def _wanted_matches(puuids: list, count: int) -> tuple[list, int]:
    """Distinct match ids of the accounts, and the games lost to failed calls."""
    wanted: dict = {}
    failed = 0
    for puuid in puuids:
        ids = match_ids(puuid, count)
        if ids is None:
            # How many games the account has is unknown: count those asked for.
            failed += count
        else:
            wanted.update(dict.fromkeys(ids))
    return list(wanted), failed


def _existing_cohorts(dest: Path) -> dict:
    """Cohorts already on disk, so a targeted rerun adds instead of replaces.

    A rerun narrowed to one cohort (--tiers MASTER, to backfill the one the
    apex endpoint missed) used to rebuild the payload from its own one-cohort
    plan and replace the whole file, silently destroying the other 30.

    Only a missing file holds no cohorts. One that cannot be read raises: read
    as empty, it would be replaced and its cohorts lost (S144-P-1327). A UTF-8
    BOM is accepted. A file that is there but cannot be opened stays an
    OSError.

    Raises:
        ValueError: it is not UTF-8 JSON, is nested too deep to parse or has
            no `tiers` object.

    """
    try:
        blob = json.loads(dest.read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        return {}
    except RecursionError as exc:
        msg = "nested too deep to read"
        raise ValueError(msg) from exc
    tiers = blob.get("tiers") if isinstance(blob, dict) else None
    if isinstance(tiers, dict):
        return dict(tiers)
    msg = "needs a JSON object with a 'tiers' object"
    raise ValueError(msg)


def utc_today() -> str:
    """Return the current UTC date as YYYY-MM-DD."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def _report_replaced(tiers: dict, name: str, today: str) -> None:
    """Print one line if this run is about to replace a stored cohort."""
    if name not in tiers:
        return
    # A cohort written before S144-R-239 carries no date.
    stored = tiers[name]
    day = stored.get("sampled_on") if isinstance(stored, dict) else None
    print(f"  {name}: REPLACED the stored cohort (sampled {day or 'undated'}) "
          f"with one sampled {today}", flush=True)


# An empty table says nothing, whatever emptied it: a rate limit (RM-484),
# failed calls, no match ids or only games judged out (S144-Q-547). A sample
# that mostly failed to arrive is no better than a larger stored one
# (S144-Q-548); a small sample that did arrive still replaces it.
def _skip_reason(stored: object, rows: list, kept: int, failed: int) -> str:
    """Why this sample must not be stored, or an empty string."""
    if not rows:
        return "no player rows"
    had = stored.get("matches") if isinstance(stored, dict) else None
    if failed > kept and isinstance(had, int) and had > kept:
        return f"most games failed and the stored cohort has {had}"
    return ""


def _others_running() -> bool:
    try:
        out = subprocess.run(
            ["powershell", "-NoProfile", "-Command",
             "(Get-CimInstance Win32_Process -Filter "
             "\"Name='python.exe' OR Name='pythonw.exe'\" | "
             "Where-Object { $_.CommandLine -like '*timeline_ingest*' -or "
             "$_.CommandLine -like '*replay_roster_pull*' -or "
             "$_.CommandLine -like '*ladder_role_scout*' } | "
             "Measure-Object).Count"],
            capture_output=True, text=True, errors="replace", timeout=30, check=False)
        return int((out.stdout or "0").strip() or 0) > 0
    except Exception:  # noqa: BLE001
        return False


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Per-rank cohort baselines.")
    ap.add_argument("--accounts-per-cohort", type=int, default=14)
    ap.add_argument("--matches-per-account", type=int, default=8)
    ap.add_argument("--tiers", default=",".join(TIERS))
    ap.add_argument("--out", default="data/rank_baselines.json")
    ap.add_argument("--wait-for-idle", action="store_true")
    ap.add_argument("--log-file")
    args = ap.parse_args(argv)

    if args.log_file:
        stream = open_log_sink(Path(args.log_file))
        sys.stdout = stream
        sys.stderr = stream

    while args.wait_for_idle and _others_running():
        print("waiting: another RC ingest holds the rate budget", flush=True)
        time.sleep(60)

    tiers = [t.strip().upper() for t in args.tiers.split(",") if t.strip()]
    t0 = time.time()
    dest = Path(args.out)
    try:
        stored = _existing_cohorts(dest)
    except (OSError, ValueError) as exc:
        print(f"nothing sampled, cannot read {dest}: {exc}", flush=True)
        return 1
    out = {"source": "match_v5", "tier": "T0", "queue": QUEUE,
           "accounts_per_cohort": args.accounts_per_cohort,
           "matches_per_account": args.matches_per_account,
           "divisions_merged": False,
           "undetectable_afk_rate": ch.UNDETECTABLE_AFK_RATE,
           "tiers": stored, "skipped": []}

    plan = cohorts(tiers)
    print(f"{len(plan)} cohorts to sample", flush=True)
    for name, tier, division in plan:
        puuids = accounts_for_cohort(tier, division, args.accounts_per_cohort)
        if not puuids:
            print(f"  {name}: no accounts resolved - SKIPPED", flush=True)
            out["skipped"].append(name)
            continue
        throttled_before = _throttled["n"]
        wanted, failed = _wanted_matches(puuids, args.matches_per_account)
        rows, kept, dropped = [], 0, 0
        patches = set()
        for mid in wanted:
            _pace()
            match, throttled = fetch_unthrottled(
                lambda m=mid: riot_api.get_match(m))
            if throttled:
                _throttled["n"] += 1
            if not match:
                failed += 1
                continue
            if not ch.judge(match).include:
                dropped += 1
                continue
            kept += 1
            patches.add(patch_label(match["info"].get("gameVersion")))
            for p in match["info"]["participants"]:
                role = ep.POSITION_TO_ROLE.get(p.get("teamPosition") or "", "")
                metrics = cb.participant_metrics(p)
                if role and metrics:
                    rows.append((role, metrics))
        throttled = _throttled["n"] - throttled_before
        reason = _skip_reason(out["tiers"].get(name), rows, kept, failed)
        if reason:
            # Keep whatever is stored and fail loud.
            print(f"  {name}: {reason} (matches={kept} dropped={dropped} "
                  f"failed={failed} rate_limited={throttled}) - SKIPPED, any "
                  f"stored cohort left untouched", flush=True)
            out["skipped"].append(name)
            continue
        today = utc_today()
        _report_replaced(out["tiers"], name, today)
        # Params live per-cohort because a merged file can hold cohorts from
        # runs sampled at different depths; the top-level pair only ever
        # describes the run that wrote it.
        out["tiers"][name] = {
            "tier": tier, "division": division,
            "sampled_on": today,
            "patches": sorted(patches - {None}, key=patch_key),
            "accounts_per_cohort": args.accounts_per_cohort,
            "matches_per_account": args.matches_per_account,
            "matches": kept, "dropped": dropped, "failed": failed,
            "rate_limited_calls": throttled,
            "player_rows": len(rows), "roles": cb.build(rows)}
        print(f"  {name}: matches={kept} dropped={dropped} failed={failed} "
              f"rate_limited={throttled} rows={len(rows)} "
              f"elapsed={time.time() - t0:.0f}s", flush=True)

    # TRACKED output: atomic LF bytes, never write_text (RM-441).
    atomic_write_text(dest, json.dumps(out, indent=2))
    print(f"\nwrote {dest} elapsed={time.time() - t0:.0f}s", flush=True)

    print(f"\n{'tier':14} {'rows':>6} " + " ".join(
        f"{r:>9}" for r in ("TOP", "JUNGLE", "MID", "BOT", "SUPPORT")))
    for cohort, _tier, _division in plan:
        t = out["tiers"].get(cohort)
        if not t:
            continue
        med = []
        for role in ("TOP", "JUNGLE", "MID", "BOT", "SUPPORT"):
            tbl = (t["roles"].get(role) or {}).get("cs_per_min")
            med.append(f"{tbl['p50']:>9.2f}" if tbl else f"{'-':>9}")
        print(f"{cohort:14} {t['player_rows']:>6} " + " ".join(med), flush=True)
    print("(median cs_per_min by role)", flush=True)

    if out["skipped"]:
        print(f"SKIPPED {len(out['skipped'])} cohorts: "
              f"{', '.join(out['skipped'])}", flush=True)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
