"""Build per-role cohort baselines from the archived .rofl stats sidecars.

    python tools/build_cohort_baseline.py

Reads `<corpus>/players/<ROLE>/<player>/stats/*.json` plus the cached Match-V5
match blob for each (role and duration are not in the sidecar), applies
`core.corpus_hygiene`, and writes `data/cohort_baselines.json`.

Entirely off disk - no API calls, no client - so it is safe to run alongside an
ingest that owns the rate budget.

JOIN NOTE: sidecar players join to Match-V5 on participant ORDER, index+1 ==
participantId. NOT on puuid: the sidecar PUUID is the raw game uuid while the
Match-V5 one is API-key-encrypted, and joining on it matches zero rows.
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from core import cohort_baseline as cb                        # noqa: E402
from core import corpus_hygiene as ch                         # noqa: E402
from core import event_patterns as ep                         # noqa: E402
from core import replay_roster as rr                          # noqa: E402
from core import riot_api                                     # noqa: E402
from core.polled_json import atomic_write_text                # noqa: E402


def _sidecar_players(path: Path) -> list | None:
    """Return the `players` list of one sidecar, or None when it holds none.

    None covers a file that cannot be opened, is not UTF-8 JSON, is nested
    too deep to parse or has another shape, so one damaged sidecar costs its
    own game and not the build (S144-P-1351). A UTF-8 BOM is accepted, as
    core.corpus_hygiene does for the same file.
    """
    try:
        blob = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError, RecursionError):
        return None
    players = blob.get("players") if isinstance(blob, dict) else None
    return players if isinstance(players, list) else None


def _player_rows(match: dict, players: list) -> tuple[list, int]:
    """Return one game's (role, metrics) rows and its count of short players."""
    rows, short = [], 0
    # Participant ORDER is the join key - index+1 == participantId.
    for idx, player in enumerate(players, 1):
        role = ep.role_of(match, idx)
        if not role:
            continue
        metrics = cb.row_metrics(player)
        if metrics:
            rows.append((role, metrics))
        else:
            short += 1
    return rows, short


def _collect(sidecars: list, *, hygiene: bool) -> tuple[list, Counter]:
    """Return every usable (role, metrics) row and the count of each outcome."""
    rows, counts = [], Counter()
    for sc in sidecars:
        match = riot_api.get_cache().get_immutable(f"match:v5:{sc.stem}")
        if not match:
            counts["no_match"] += 1
            continue
        if hygiene and not ch.judge(match, sc).include:
            counts["dropped"] += 1
            continue
        players = _sidecar_players(sc)
        if players is None:
            counts["unreadable"] += 1
            continue
        counts["kept"] += 1
        game_rows, short = _player_rows(match, players)
        rows.extend(game_rows)
        counts["short"] += short
    return rows, counts


def _print_tables(baselines: dict) -> None:
    """Print one percentile table per role."""
    for role in sorted(baselines):
        print(f"\n== {role} ==")
        print(f"  {'metric':28} {'n':>5} {'p10':>9} {'p25':>9} {'p50':>9} "
              f"{'p75':>9} {'p90':>9}")
        for name, t in sorted(baselines[role].items()):
            print(f"  {name:28} {t['n']:>5} {t['p10']:>9.2f} {t['p25']:>9.2f} "
                  f"{t['p50']:>9.2f} {t['p75']:>9.2f} {t['p90']:>9.2f}")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Build per-role cohort baselines.")
    ap.add_argument("--root", help="corpus root")
    ap.add_argument("--out", default="data/cohort_baselines.json")
    ap.add_argument("--no-hygiene", action="store_true",
                    help="skip the AFK/remake filter (for comparison only)")
    args = ap.parse_args(argv)

    root = Path(args.root) if args.root else None
    sidecars = sorted(rr.players_root(root).rglob("stats/*.json"))
    print(f"sidecars: {len(sidecars)}")

    rows, counts = _collect(sidecars, hygiene=not args.no_hygiene)
    print(f"matches kept={counts['kept']} dropped={counts['dropped']} "
          f"not_in_cache={counts['no_match']} unreadable={counts['unreadable']}")
    print(f"player-rows usable={len(rows)} skipped_short={counts['short']}")

    baselines = cb.build(rows)
    payload = {"source": "rofl_stats_sidecar", "tier": "T0",
               "matches": counts["kept"], "player_rows": len(rows),
               "min_time_played_s": cb.MIN_TIME_PLAYED_S,
               "undetectable_afk_rate": ch.UNDETECTABLE_AFK_RATE,
               "roles": baselines}
    dest = Path(args.out)
    if not any(baselines.values()):
        # A missing corpus or match cache must not empty the tracked file.
        print(f"nothing written, no role has enough rows: {dest} left as it is")
        return 1
    # TRACKED output: atomic LF bytes, never write_text (RM-441).
    atomic_write_text(dest, json.dumps(payload, indent=2))

    _print_tables(baselines)
    print(f"\nwrote {dest}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
