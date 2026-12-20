"""Pull RANKED replays for every tracked player into a role-partitioned corpus.

    python tools/replay_roster_pull.py --dry-run
    python tools/replay_roster_pull.py --role JUNGLE
    python tools/replay_roster_pull.py --account OtherPlayer#NA1

Each account's 5-wide `/replays` window is listed, filtered to ranked queues via
Match-V5 `info.queueId`, then downloaded into
`<root>/players/<ROLE>/<Name-Tag>/` with a Layer-1 stats sidecar per file.

WHY THIS MUST RUN ON A CADENCE: the window holds only the 5 most recent
RETAINED files per account and rotates as that player keeps playing. Measured
2026-07-26 - of three requested `OtherPlayer#NA1` matches, two were still in the
window and the third had already rotated out, permanently. There is no
fetch-by-match-id route, so a game not pulled during its residency is lost.
"""
from __future__ import annotations

import argparse
import json
import logging
import sys
import time
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from core import log_rotation                                    # noqa: E402
from core import polled_json                                     # noqa: E402
from core import riot_api                                        # noqa: E402
from core import replay_roster as rr                             # noqa: E402
from core.jsonl_append import open_log_sink                      # noqa: E402
from core.riot_retry import fetch_unthrottled                    # noqa: E402
from core.rofl_archive import (download_replays, extract_archive,  # noqa: E402
                               record_pull_observation)

log = logging.getLogger("replay_roster_pull")


def _now_stamp() -> str:
    from datetime import datetime, timezone
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# SELF-PACING, load-bearing at roster scale.
#
# riot_api._call waits only rate_limit_timeout_s (default 5 s) for a bucket
# token, then returns None. Riot's app cap is 100 calls / 120 s. With a handful
# of accounts that never binds; across 100+ it binds almost immediately, and
# every later queue lookup returns None - which plan_pull reads as "queue
# unresolved" and REJECTS. The pull would then report ranked=0 for most of the
# roster and look like there was simply nothing to fetch. Fails closed, so no
# bad data, but it silently skips real ranked games.
#
# The scout hit the same bug at 302 accounts. Pace below the cap instead.
_MIN_INTERVAL_S = 1.35
_last_call_at = 0.0


def _pace():
    global _last_call_at
    gap = time.monotonic() - _last_call_at
    if gap < _MIN_INTERVAL_S:
        time.sleep(_MIN_INTERVAL_S - gap)
    _last_call_at = time.monotonic()


def _queue_lookup(match_id):
    """Match-V5 queue id for one match, or None when it cannot be resolved.

    None is a REJECT, not a maybe - plan_pull fails closed rather than spend a
    10 MB download on a guess.
    """
    _pace()
    try:
        # RM-484: retry a throttle - a rejected-on-429 replay can rotate out
        # of the 5-wide window before the next run and is then lost for good.
        blob, throttled = fetch_unthrottled(lambda: riot_api.get_match(match_id))
    except Exception as exc:                       # noqa: BLE001 - report, never abort the roster
        log.warning("queue lookup failed for %s: %s", match_id, exc)
        return None
    if throttled:
        log.warning("queue lookup for %s still rate limited - rejected", match_id)
    if not isinstance(blob, dict):
        return None
    return (blob.get("info") or {}).get("queueId")


_APP = Path(__file__).resolve().parent.parent
# Machine-readable verdict of the last real run (gitignored runtime state; no
# Riot ID is ever written here).
_STATUS_PATH = _APP / "ops" / "runtime" / "replay_roster_status.json"
# Gitignored acknowledgement of a KNOWN /replays 403: {"replays_forbidden_ack":
# {"<key fingerprint>": "<why>"}}. RM-905 ruling (adjudicator, MAIN FIX
# 2026-10-25 1930): a run blocked by that class exits 0 only while the ACTIVE
# key is acknowledged there (the filed operator ask names that key); a key
# that changed and still answers 403 is a new failure and exits 1.
_ACK_PATH = _APP / "ops" / "runtime" / "replay_roster_blocked_ack.json"


def _key_fingerprint() -> str:
    """Seam: the active Riot key's truncated, non-reversible sha256 tag."""
    return riot_api._key_fingerprint()


@dataclass
class _RunTally:
    """What one run saw beyond the per-account exit bits."""

    stale_ids: int = 0               # Account-V1 404: renamed or retagged ids
    replays_forbidden: bool = False  # /replays answered 403 for this key
    replays_blocked: int = 0         # accounts not listed because of that 403


def _pull_one(entry, root, queues, dry_run, extract, tally=None):
    tally = tally if tally is not None else _RunTally()
    pdir = rr.player_dir(root, entry.role, entry.name, entry.tag)
    _pace()
    with riot_api.track_outcomes() as scope:
        acct, throttled = fetch_unthrottled(
            lambda: riot_api.get_account_by_riot_id(entry.name, entry.tag))
    if not acct or not acct.get("puuid"):
        if not throttled and scope.last == "not_found":
            # RM-905: Riot is answering "nobody owns this Riot ID" (a renamed
            # or retagged player). Report it and move on; it is roster
            # upkeep, not a failed run.
            tally.stale_ids += 1
            print(f"{entry.role:7} {entry.riot_id:24} NOT FOUND - skipped "
                  f"(stale Riot ID: re-resolve or prune it from the roster)")
            return 0
        why = " (RATE LIMITED)" if throttled else ""
        print(f"{entry.role:7} {entry.riot_id:24} ACCOUNT LOOKUP FAILED{why}")
        return 1

    if tally.replays_forbidden:
        # The route answered 403 earlier in this run: it is an entitlement of
        # the KEY, so asking again per account only repeats the warning.
        tally.replays_blocked += 1
        return 0

    _pace()
    with riot_api.track_outcomes() as scope:
        urls, throttled = fetch_unthrottled(
            lambda: riot_api.get_replay_urls(acct["puuid"]))
    if throttled:
        # RM-484: the old `or []` recorded a throttled listing as an EMPTY
        # window in the rotation log, which reads as "every game rotated out".
        print(f"{entry.role:7} {entry.riot_id:24} /replays RATE LIMITED - "
              f"skipped, nothing recorded")
        return 1
    if urls is None and scope.last == "forbidden":
        # RM-905: same defect class as RM-484 - a 403 is not an empty window.
        tally.replays_forbidden = True
        tally.replays_blocked += 1
        print(f"{entry.role:7} {entry.riot_id:24} /replays 403 FORBIDDEN - the "
              f"route is not served to this key; not asked again this run, "
              f"nothing recorded")
        return 0
    urls = urls or []
    plan = rr.plan_pull(urls, _queue_lookup, queues=queues, archive_dir=pdir)

    head = (f"{entry.role:7} {entry.riot_id:24} listed={len(urls)} "
            f"ranked={len(plan.keep)} already={len(plan.already)} "
            f"rejected={len(plan.rejected)}")
    if plan.unparsed:
        head += f" unparsed={len(plan.unparsed)}"
    print(head)
    for match_id, queue in sorted(plan.rejected.items()):
        why = "queue unresolved" if queue is None else f"queue {queue}"
        print(f"          skip {match_id} ({why})")

    if dry_run:
        for url in plan.keep:
            print(f"          would pull {rr.match_id_of(url)} -> {pdir}")
        return 0

    pdir.mkdir(parents=True, exist_ok=True)
    # Record the whole listed window, not just what was kept: the rotation
    # verdict needs every observation, and a non-ranked game still proves the
    # window moved.
    record_pull_observation(pdir, entry.riot_id,
                           [rr.match_id_of(u) for u in urls if rr.match_id_of(u)])

    res = download_replays(plan.keep, pdir, index_path=pdir / "index.json")
    print(f"          downloaded={len(res.downloaded)} skipped={len(res.skipped)} "
          f"gone={len(res.gone)} expired={len(res.expired)} "
          f"failed={len(res.failed)}")
    for match_id in res.downloaded:
        print(f"          got  {match_id}")
    for match_id in res.gone:
        print(f"          gone {match_id} (listed, no longer retained)")

    if extract:
        ex = extract_archive(pdir, stats_dir=rr.stats_dir(pdir))
        print(f"          extract extracted={len(ex.extracted)} "
              f"skipped={len(ex.skipped)} failed={len(ex.failed)}")
    return 1 if res.failed else 0


# RM-718 (a). The hourly task appends ~40 KB a run to logs/replay_roster.log,
# and the plain append mode here grew it to 59.5 MB by 2026-10-24 - most of a
# 100 MiB logs/ cap that core/log_retention.py then enforced against RC's own
# dated daily logs. Rotate at open: at most (1 + backups) * max_bytes on disk.
_LOG_SINK_MAX_BYTES = log_rotation.DEFAULT_MAX_BYTES
_LOG_SINK_BACKUPS = log_rotation.DEFAULT_BACKUP_COUNT


def _open_log_sink(sink: Path):
    """Open the --log-file for append, rotating it first when oversize.

    A refused rotation (another process holds the file) changes nothing on
    disk; the run appends to the oversize file and says so in it.
    """
    sink.parent.mkdir(parents=True, exist_ok=True)
    # Open time is this one-shot writer's handler open: recover anything a run
    # that died mid-rotation left behind, even when no rotation is due.
    log_rotation.recover_orphans(sink, _LOG_SINK_BACKUPS)
    try:
        oversize = sink.stat().st_size >= _LOG_SINK_MAX_BYTES
    except OSError:
        oversize = False
    err = log_rotation.try_rotate(sink, _LOG_SINK_BACKUPS) if oversize else None
    stream = open_log_sink(sink)
    if err is not None:
        stream.write(log_rotation.refusal_note(sink, err))
    return stream


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(
        description="Pull ranked replays for tracked players into the corpus.")
    ap.add_argument("--roster", help="roster json (default data/replay_roster.json, "
                                     "else data/replay_roster.example.json)")
    ap.add_argument("--root", help="corpus root (default the RC_ROFL_Archive dir)")
    ap.add_argument("--role", action="append",
                    help="only this role; repeatable")
    ap.add_argument("--account", action="append", metavar="NAME#TAG",
                    help="only this Riot ID; repeatable")
    ap.add_argument("--queues", default=",".join(str(q) for q in rr.RANKED_QUEUES),
                    help="comma-separated queue ids to keep "
                         "(default 420,440 = ranked solo + flex)")
    ap.add_argument("--dry-run", action="store_true",
                    help="list and filter, download nothing")
    ap.add_argument("--no-extract", action="store_true",
                    help="skip the Layer-1 stats sidecar extraction")
    ap.add_argument("--log-file", metavar="PATH",
                    help="append stdout AND logging here. REQUIRED under the "
                         "scheduled task: it runs via pythonw.exe, which "
                         "discards stdout, so without this a failing run is "
                         "silent")
    ap.add_argument("--quiet", action="store_true")
    args = ap.parse_args(argv)

    level = logging.WARNING if args.quiet else logging.INFO
    if args.log_file:
        stream = _open_log_sink(Path(args.log_file))
        sys.stdout = stream
        sys.stderr = stream
        logging.basicConfig(level=level, stream=stream,
                            format="%(asctime)s %(levelname)s %(message)s")
        print(f"--- roster pull {_now_stamp()} ---")
    else:
        logging.basicConfig(level=level, format="%(levelname)s %(message)s")

    roster = Path(args.roster) if args.roster else rr.default_roster_path()
    try:
        entries = rr.load_roster(roster)
    except (OSError, ValueError) as exc:
        print(f"cannot read the roster {roster}: {exc}")
        return 1
    if args.role:
        wanted = {r.upper() for r in args.role}
        entries = [e for e in entries if e.role in wanted]
    if args.account:
        wanted_ids = {a.lower() for a in args.account}
        entries = [e for e in entries if e.riot_id.lower() in wanted_ids]
    if not entries:
        print("no roster entries matched the filters")
        return 2

    queues = tuple(int(q) for q in args.queues.split(",") if q.strip())
    root = Path(args.root) if args.root else rr.default_corpus_root()
    print(f"corpus: {rr.players_root(root)}")
    print(f"queues: {queues}")

    rc = 0
    tally = _RunTally()
    for entry in entries:
        rc |= _pull_one(entry, root, queues, args.dry_run, not args.no_extract,
                        tally)
    return _finish_run(rc, tally, len(entries), args.dry_run)


def _blocked_acknowledged(fingerprint: str) -> bool:
    try:
        # utf-8-sig: the operator edits this file by hand, and PowerShell 5.1
        # saves it with a BOM.
        blob = json.loads(_ACK_PATH.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError, RecursionError):
        return False
    acks = blob.get("replays_forbidden_ack") if isinstance(blob, dict) else None
    return isinstance(acks, dict) and fingerprint in acks


def _write_status(doc: dict) -> None:
    # RM-258: per-writer scratch, fsync, the WinError 5 retry and LF bytes are
    # polled_json's - the hourly RC-ReplayRosterPull run rewrites this file
    # unattended, and a manual run can overlap it.
    try:
        polled_json.atomic_write_text(
            _STATUS_PATH, json.dumps(doc, indent=2, sort_keys=True) + "\n")
    except OSError as exc:
        log.warning("could not write %s: %s", _STATUS_PATH, exc)


def _finish_run(rc: int, tally: _RunTally, accounts: int, dry_run: bool) -> int:
    """Print the one-line run summary, apply the 403 ruling, record the verdict."""
    acked = None
    if tally.replays_forbidden:
        acked = _blocked_acknowledged(_key_fingerprint())
        verdict = ("acknowledged for this key (filed operator ask) - not a run "
                   "failure" if acked else
                   "NOT acknowledged for this key - run fails")
        print(f"BLOCKED: /replays answered 403 for this key; {tally.replays_blocked} "
              f"of {accounts} accounts not listed, nothing downloaded. The route is "
              f"entitled to the production-app key only; {verdict}.")
        if not acked:
            rc |= 1
    print(f"summary: accounts={accounts} stale_ids={tally.stale_ids} "
          f"replays_blocked={tally.replays_blocked} exit={rc}")
    if not dry_run:
        _write_status({
            "updated": _now_stamp(),
            "accounts": accounts,
            "stale_ids": tally.stale_ids,
            "replays_blocked": tally.replays_forbidden,
            "replays_blocked_accounts": tally.replays_blocked,
            "blocked_acknowledged": bool(acked),
            "exit": rc,
        })
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
