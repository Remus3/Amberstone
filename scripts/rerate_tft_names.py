"""Rewrite the stored TFT ratings that hold names guessed from ids."""
# S144-R-244 (RM-2240) backfill. Ratings of games captured without display names
# were stored with names spelled from ids ("Alune Unique Trait 1") or, before the
# set file existed, as a unit list ("Dr Mundo 2-star + ..."). The writer is fixed;
# this rates each such game again from its stored record, in place by game id.
#
#   * The dry run is the default and opens no live file: it reads a byte copy.
#   * A game whose grade or placement would change is reported and left alone;
#     this tool only corrects names.
#   * --apply refuses while a TFT game runs, refuses while RC runs, and first
#     copies match_history.db, last_tft.json and the heatmap to
#     ops/runtime/backups/. It ends with a read-back of every row it planned.
#   * A second --apply finds nothing to do and writes nothing.
#
# Run `python -m tft.setdata_cache --set 19 --reapply` first (S144-R-79), then:
#
#     python -m scripts.rerate_tft_names --root <checkout>
#     python -m scripts.rerate_tft_names --root <checkout> --apply
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import performance_tracker as pt
import tft.placement_aggregator as pa
from scripts.repair_tft_match_rows import (
    backup,
    heatmap_under,
    live_game_reason,
    rc_running_reason,
    same_cells,
    snapshot,
)

_NAMES = ("tft_comp", "tft_traits", "tft_units", "tft_items", "champion")
_FIXED = ("grade", "tft_placement")


def plan(root: Path) -> dict:
    """Return {"change": [...], "held": [...], "same": n}; reads a copy only."""
    store = root / "data" / "tft_matches"
    out = {"change": [], "held": [], "same": 0}
    with snapshot(root / "data" / "match_history.db") as conn:
        rows = conn.execute("SELECT * FROM matches WHERE mode = 'TFT' AND game_id > 0"
                            " ORDER BY id").fetchall()
    for row in rows:
        rated = pt.plan_tft_rating(root, row["game_id"], store_dir=store)
        if rated is None or same_cells(row, rated["row"], _NAMES):
            out["same"] += 1
            continue
        item = {"id": row["id"], "game_id": row["game_id"], "comp": row["tft_comp"],
                "new_comp": rated["row"]["tft_comp"], "grade": row["grade"]}
        out["change" if same_cells(row, rated["row"], _FIXED) else "held"].append(item)
    return out


def _refusal(root: Path) -> str:
    return live_game_reason(root) or rc_running_reason(root)


def _stop(message: str) -> None:
    raise SystemExit(message)


def run(root: Path, *, apply: bool = False) -> dict:
    """Plan, and with `apply` back up, re-rate and read back; return the report."""
    root = Path(root)
    report = plan(root)
    if not apply or not report["change"]:
        return report
    why = _refusal(root)
    if why:
        _stop(f"refused: {why}")
    report["backup"] = str(backup(root, "names-" + time.strftime("%Y%m%d-%H%M%S")))
    real_update, pa.update_heatmap = pa.update_heatmap, heatmap_under(root)
    try:
        for item in report["change"]:
            pt.rate_tft_game(root, item["game_id"], store_dir=root / "data" / "tft_matches")
    finally:
        pa.update_heatmap = real_update
    left = plan(root)["change"]
    if left:
        _stop(f"read-back FAILED: {len(left)} rows still differ (backup {report['backup']})")
    return report


def main(argv: list[str] | None = None) -> int:
    """Run the command line."""
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--root", type=Path, required=True, help="checkout whose data/ is corrected")
    ap.add_argument("--apply", action="store_true", help="write (the default only plans)")
    args = ap.parse_args(argv)
    report = run(args.root, apply=args.apply)
    done = ("applied, read back" if "backup" in report
            else "DRY RUN - nothing written" if report["change"] else "nothing to do")
    sys.stdout.write(f"{json.dumps(report, indent=1)}\n{done}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
