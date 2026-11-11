"""Deduplicate identical .rofl containers with hardlinks.

    python tools/rofl_dedupe.py                # report only
    python tools/rofl_dedupe.py --apply

The roster pull downloads a replay once per TRACKED PLAYER who was in it, so a
challenger game with four tracked participants lands on disk four times.
Measured 2026-07-26: 424 files covering 341 matches - 83 redundant copies,
1.07 GB, 20 percent of the archive. The tracked accounts queue into each other
constantly, so the share grows rather than plateaus.

Hardlinks keep every per-player path exactly where it is - nothing that walks
`players/<ROLE>/<player>/` sees any change - while the bytes exist once.

TWO SAFETY RULES, both enforced rather than assumed:

  CONTENT IS VERIFIED, NOT INFERRED. Files are linked only when their SHA-256
  matches. Two replays of the same match id downloaded from different accounts
  SHOULD be byte-identical, but "should" is not a reason to delete one of them.
  A size or name match alone is never sufficient.

  ALREADY-LINKED FILES ARE SKIPPED. Same inode means the work is done, so a
  re-run is a no-op and this is safe on a schedule.

Naming note: replays arrive as both `NA1_<id>.rofl` (RC's pull) and
`NA1-<id>.rofl` (the game client). Both spellings are one match.
"""
from __future__ import annotations

import argparse
import collections
import datetime
import hashlib
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from core import polled_json  # noqa: E402  (after sys.path insert)
from core.rofl_archive import default_archive_dir  # noqa: E402  (after sys.path insert)

# One resolver (RC_ROFL_ARCHIVE_DIR, else the core default): never a second
# hard-coded archive path here (MAIN FIX 2026-10-17-1709).
DEFAULT_ROOT = default_archive_dir()
_CHUNK = 1 << 20


def match_key(path: Path) -> str:
    """Filename -> match id, collapsing the two naming conventions."""
    return path.stem.replace("NA1-", "NA1_")


def digest(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for block in iter(lambda: fh.read(_CHUNK), b""):
            h.update(block)
    return h.hexdigest()


def groups(root: Path) -> dict:
    """Map match id -> [paths], only for ids with more than one file."""
    by = collections.defaultdict(list)
    for p in root.rglob("*.rofl"):
        if "_quarantine" in p.parts:
            continue
        by[match_key(p)].append(p)
    return {k: sorted(v) for k, v in by.items() if len(v) > 1}


def plan(root: Path):
    """(links_to_make, skipped_mismatches, already_linked_bytes)."""
    links, mismatched, already = [], [], 0
    for _mid, paths in sorted(groups(root).items()):
        keeper = paths[0]
        keeper_stat = keeper.stat()
        keeper_hash = None
        for other in paths[1:]:
            st = other.stat()
            if st.st_ino and st.st_ino == keeper_stat.st_ino:
                already += st.st_size
                continue
            if st.st_size != keeper_stat.st_size:
                mismatched.append((keeper, other, "size"))
                continue
            if keeper_hash is None:
                keeper_hash = digest(keeper)
            if digest(other) != keeper_hash:
                mismatched.append((keeper, other, "content"))
                continue
            links.append((keeper, other, st.st_size))
    return links, mismatched, already


def sample_size(root: Path) -> dict:
    """Apparent vs actual bytes, counted by distinct inode.

    Growth CANNOT be recovered from mtimes: the roster pull wrote 406 of 418
    files on the seed day, so every timestamp reflects the bulk download rather
    than organic accrual, and the daily mean it produces is an artifact. The
    only honest measurement is forward sampling, which is why this runs on the
    same daily schedule as the dedupe.
    """
    files = [p for p in root.rglob("*.rofl") if "_quarantine" not in p.parts]
    inodes = {}
    apparent = 0
    for p in files:
        st = p.stat()
        apparent += st.st_size
        inodes.setdefault(st.st_ino, st.st_size)
    return {"files": len(files), "distinct": len(inodes),
            "apparent_bytes": apparent, "actual_bytes": sum(inodes.values())}


def append_sample(root: Path, stamp: str) -> Path:
    """One JSON line per run. Two lines a day apart give the growth rate."""
    dest = Path(__file__).parent.parent / "data" / "rofl_archive_growth.jsonl"
    dest.parent.mkdir(parents=True, exist_ok=True)
    row = dict(sample_size(root), at=stamp)
    with dest.open("a", encoding="utf-8", newline="\n") as fh:
        fh.write(json.dumps(row) + "\n")
    return dest


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Hardlink duplicate .rofl files.")
    ap.add_argument("--root", default=str(DEFAULT_ROOT))
    ap.add_argument("--apply", action="store_true",
                    help="actually relink (default is report only)")
    args = ap.parse_args(argv)

    root = Path(args.root)
    if not root.exists():
        print(f"no such archive: {root}")
        return 2

    links, mismatched, already = plan(root)
    reclaim = sum(sz for _, _, sz in links)
    print(f"archive        {root}")
    print(f"duplicate sets {len(groups(root))}")
    print(f"relinkable     {len(links)} files, {reclaim / 2**30:.2f} GB")
    if already:
        print(f"already linked {already / 2**30:.2f} GB (previous run)")
    for keeper, other, why in mismatched:
        print(f"  SKIP {other.name} in {other.parent.name}: {why} differs "
              f"from {keeper.parent.name}")

    if not args.apply:
        print("\nreport only - pass --apply to relink")
        return 0

    done = failed = 0
    for keeper, other, _sz in links:
        # Per-writer scratch + WinError 5 retry are polled_json's, the same
        # two helpers core/rofl_archive.py's _atomic_copy uses (RM-258).
        tmp = polled_json._scratch_path(other)
        try:
            # Link beside the target first, then swap. A crash mid-operation
            # leaves either the original or the link, never a missing replay.
            os.link(keeper, tmp)
            polled_json._replace_with_retry(tmp, other)
            done += 1
        except OSError as exc:
            failed += 1
            print(f"  FAILED {other}: {exc}")
            if tmp.exists():
                try:
                    tmp.unlink()
                except OSError:
                    pass
    print(f"\nrelinked {done}, failed {failed}, "
          f"reclaimed about {reclaim / 2**30:.2f} GB")

    sample = append_sample(root, datetime.datetime.now().isoformat(
        timespec="seconds"))
    rows = [json.loads(ln) for ln in
            sample.read_text(encoding="utf-8").splitlines() if ln.strip()]
    print(f"size sample appended to {sample.name} ({len(rows)} total)")
    if len(rows) >= 2:
        first, last = rows[0], rows[-1]
        t0 = datetime.datetime.fromisoformat(first["at"])
        t1 = datetime.datetime.fromisoformat(last["at"])
        days = (t1 - t0).total_seconds() / 86400.0
        grew = last["actual_bytes"] - first["actual_bytes"]
        if days >= 0.5:
            per_day = grew / days / 2**30
            print(f"measured growth {per_day:.2f} GB/day over {days:.1f} days")
            if per_day > 0:
                here = last["actual_bytes"] / 2**30
                for cap in (200, 250):
                    print(f"  cap {cap} GB reached in "
                          f"{(cap - here) / per_day:.0f} days "
                          f"(now {here:.1f} GB)")
        else:
            print(f"only {days * 24:.1f} h of history - need a day for a rate")
    return 0 if not failed else 1


if __name__ == "__main__":
    raise SystemExit(main())
