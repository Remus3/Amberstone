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

THREE SAFETY RULES, all enforced rather than assumed:

  CONTENT IS VERIFIED, NOT INFERRED. Files are linked only when their SHA-256
  matches. Two replays of the same match id downloaded from different accounts
  SHOULD be byte-identical, but "should" is not a reason to delete one of them.
  A size or name match alone is never sufficient.

  A FILE THAT CHANGED SINCE IT WAS HASHED IS NOT TOUCHED. Hashing takes a while
  and RC-RoflArchive writes the same folders every 15 minutes, so both files
  are checked again right before the swap. A changed pair waits for the next
  run.

  ALREADY-LINKED FILES ARE SKIPPED. Same inode means the work is done, so a
  re-run is a no-op and this is safe on a schedule.

The task runs under pythonw.exe, which has no console, so an --apply run on the
default archive also keeps its result in its size-sample row (append_sample). Exit codes: 0 done,
1 a replay could not be read or relinked (the others still were), 2 no archive.

Naming note: replays arrive as both `NA1_<id>.rofl` (RC's pull) and
`NA1-<id>.rofl` (the game client). Both spellings are one match.
"""
from __future__ import annotations

import argparse
import collections
import contextlib
import datetime
import hashlib
import io
import json
import os
import stat
import sys
from dataclasses import dataclass, field
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from core import jsonl_append, polled_json  # noqa: E402  (after sys.path insert)
from core.rofl_archive import default_archive_dir, match_id_from_name  # noqa: E402  (after sys.path insert)

# One resolver (RC_ROFL_ARCHIVE_DIR, else the core default): never a second
# hard-coded archive path here (MAIN FIX 2026-10-17-1709).
DEFAULT_ROOT = default_archive_dir()
_CHUNK = 1 << 20


_CAPS_GB = (200, 250)
_MIN_HISTORY_DAYS = 0.5


@dataclass(frozen=True)
class Replay:
    """One replay path and what it looked like before its bytes were read."""

    path: Path
    inode: tuple
    size: int
    mtime_ns: int
    links: int


@dataclass
class Plan:
    """What a run would do: every list is in match order."""

    sets: int = 0
    links: list = field(default_factory=list)        # (keeper, other) Replays
    mismatched: list = field(default_factory=list)   # (first, other, why)
    unreadable: list = field(default_factory=list)   # (path, error)
    already: int = 0                                 # bytes saved by earlier runs

    @property
    def reclaimable(self) -> int:
        """Bytes the links would free. Paths of one inode free them once."""
        return sum({other.inode: other.size for _, other in self.links}.values())


def match_key(path: Path) -> str:
    """Filename -> match id, collapsing the two naming conventions."""
    return match_id_from_name(path.name) or path.stem


def look(path: Path) -> Replay | None:
    """Return the file as it is now; None if it is gone or not a plain file."""
    try:
        st = path.lstat()
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(st.st_mode):
        return None
    return Replay(path, (st.st_dev, st.st_ino), st.st_size, st.st_mtime_ns, st.st_nlink)


def replays(root: Path) -> list[Replay]:
    """List every replay under *root*, in path order, without the quarantine."""
    paths = sorted(p for p in root.rglob("*.rofl")
                   if "_quarantine" not in p.relative_to(root).parts)
    return [r for r in map(look, paths) if r is not None]


def digest(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for block in iter(lambda: fh.read(_CHUNK), b""):
            h.update(block)
    return h.hexdigest()


def groups(root: Path) -> dict[str, list[Replay]]:
    """Map match id -> [replays], only for ids with more than one file."""
    by = collections.defaultdict(list)
    for replay in replays(root):
        by[match_key(replay.path)].append(replay)
    return {k: v for k, v in sorted(by.items()) if len(v) > 1}


def _digests(found: list[Replay], out: Plan) -> dict:
    """Map inode -> SHA-256 for the inodes whose size another inode shares."""
    # A file that cannot be read goes to out.unreadable and gets no entry.
    inodes = {r.inode: r for r in reversed(found)}
    sizes = collections.Counter(r.size for r in inodes.values())
    hashes = {}
    for inode, replay in inodes.items():
        if sizes[replay.size] > 1:
            try:
                hashes[inode] = digest(replay.path)
            except FileNotFoundError:
                continue
            except OSError as exc:
                out.unreadable.append((replay.path, exc))
    return hashes


def plan(root: Path) -> Plan:
    """Decide what to link. Reads files, changes nothing."""
    out = Plan()
    for found in groups(root).values():
        out.sets += 1
        hashes = _digests(found, out)
        # An inode with no hash is content of its own: nothing is linked to it.
        content = {r.inode: hashes.get(r.inode, r.inode) for r in found}
        by_content = collections.defaultdict(list)
        for replay in found:
            by_content[content[replay.inode]].append(replay)
        for same in by_content.values():
            # The copy with most links stays, so the fewest files are swapped.
            keeper = max(same, key=lambda r: r.links)
            out.links += [(keeper, r) for r in same if r.inode != keeper.inode]
            sizes = [r.size for r in same]
            out.already += sum(sizes) - sum({r.inode: r.size for r in same}.values())
        first = found[0]
        for other in found[1:]:
            if other.size != first.size:
                out.mismatched.append((first, other, "size"))
            elif (first.inode in hashes and other.inode in hashes
                    and hashes[first.inode] != hashes[other.inode]):
                out.mismatched.append((first, other, "content"))
    return out


def _unchanged(replay: Replay, path: Path) -> bool:
    """Check that *path* is still the file *replay* was hashed from."""
    now = look(path)
    return now is not None and (now.inode, now.size, now.mtime_ns) == (
        replay.inode, replay.size, replay.mtime_ns)


def relink(keeper: Replay, other: Replay) -> int | None:
    """Swap *other* for a link to *keeper*; return the bytes that freed."""
    # None means one of the two changed since it was hashed, and nothing was
    # done. Raises OSError when the link or the swap is refused.
    # Per-writer scratch + WinError 5 retry are polled_json's, the same
    # two helpers core/rofl_archive.py's _atomic_copy uses (RM-258).
    tmp = polled_json._scratch_path(other.path)
    try:
        # Link beside the target first, then swap. A crash mid-operation
        # leaves either the original or the link, never a missing replay.
        try:
            os.link(keeper.path, tmp)
        except FileNotFoundError:
            return None
        # The link is checked, not the keeper's path: it is what gets swapped in.
        now = look(other.path)
        if not _unchanged(keeper, tmp) or now is None or not _unchanged(other, other.path):
            return None
        polled_json._replace_with_retry(tmp, other.path)
    finally:
        with contextlib.suppress(OSError):
            tmp.unlink(missing_ok=True)
    return other.size if now.links == 1 else 0


def apply(found: Plan) -> dict[str, int]:
    """Make every planned link and return the counts of what happened."""
    done = dict.fromkeys(("relinked", "failed", "changed", "reclaimed_bytes"), 0)
    for keeper, other in found.links:
        try:
            freed = relink(keeper, other)
        except OSError as exc:
            done["failed"] += 1
            print(f"  FAILED {other.path}: {exc}")
            continue
        if freed is None:
            done["changed"] += 1
        else:
            done["relinked"] += 1
            done["reclaimed_bytes"] += freed
    return done


def sample_size(root: Path) -> dict:
    """Apparent vs actual bytes, counted by distinct inode.

    Growth CANNOT be recovered from mtimes: the roster pull wrote 406 of 418
    files on the seed day, so every timestamp reflects the bulk download rather
    than organic accrual, and the daily mean it produces is an artifact. The
    only honest measurement is forward sampling, which is why this runs on the
    same daily schedule as the dedupe.
    """
    files = replays(root)
    inodes = {r.inode: r.size for r in files}
    return {"files": len(files), "distinct": len(inodes),
            "apparent_bytes": sum(r.size for r in files),
            "actual_bytes": sum(inodes.values())}


def append_sample(root: Path, stamp: str, outcome: dict | None = None) -> Path:
    """Append one JSON line per run. Two lines a day apart give the growth rate."""
    # outcome is the counts of the run, kept in the same row.
    dest = Path(__file__).parent.parent / "data" / "rofl_archive_growth.jsonl"
    dest.parent.mkdir(parents=True, exist_ok=True)
    row = dict(sample_size(root), at=stamp, **(outcome or {}))
    # A run killed mid-append leaves half a row: append_lines starts a new line after it.
    jsonl_append.append_lines(dest, json.dumps(row) + "\n")
    return dest


def growth_rows(sample: Path) -> list[dict]:
    """Read the rows that carry a local time and a size; others are skipped."""
    rows = []
    for line in sample.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            row = json.loads(line)
            local = datetime.datetime.fromisoformat(row["at"]).tzinfo is None
            if local and isinstance(row["actual_bytes"], int):
                rows.append(row)
        except (ValueError, KeyError, TypeError):
            continue
    return rows


def growth_lines(rows: list[dict]) -> list[str]:
    """Describe the growth between the first and the last row."""
    if len(rows) < 2:
        return []
    first, last = rows[0], rows[-1]
    t0 = datetime.datetime.fromisoformat(first["at"])
    t1 = datetime.datetime.fromisoformat(last["at"])
    days = (t1 - t0).total_seconds() / 86400.0
    if days < _MIN_HISTORY_DAYS:
        return [f"only {days * 24:.1f} h of history - need a day for a rate"]
    per_day = (last["actual_bytes"] - first["actual_bytes"]) / days / 2**30
    lines = [f"measured growth {per_day:.2f} GB/day over {days:.1f} days"]
    here = last["actual_bytes"] / 2**30
    for cap in _CAPS_GB if per_day > 0 else ():
        when = ("already passed" if here >= cap
                else f"reached in {(cap - here) / per_day:.0f} days")
        lines.append(f"  cap {cap} GB {when} (now {here:.1f} GB)")
    return lines


def _report(root: Path, found: Plan) -> None:
    """Print what the plan holds."""
    lines = [f"archive        {root}",
             f"duplicate sets {found.sets}",
             f"relinkable     {len(found.links)} files, {found.reclaimable / 2**30:.2f} GB"]
    if found.already:
        lines.append(f"already linked {found.already / 2**30:.2f} GB (previous run)")
    lines += [f"  SKIP {other.path.name} in {other.path.parent.name}: {why} differs "
              f"from {first.path.parent.name}" for first, other, why in found.mismatched]
    lines += [f"  UNREADABLE {path}: {exc}" for path, exc in found.unreadable]
    print("\n".join(lines))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Hardlink duplicate .rofl files.")
    ap.add_argument("--root", default=str(DEFAULT_ROOT))
    ap.add_argument("--apply", action="store_true",
                    help="actually relink (default is report only)")
    args = ap.parse_args(argv)
    # A player folder can hold a name the console code page cannot print.
    if isinstance(sys.stdout, io.TextIOWrapper):
        sys.stdout.reconfigure(errors="backslashreplace")

    root = Path(args.root)
    if not root.is_dir():
        print(f"no such archive: {root}")
        return 2

    found = plan(root)
    _report(root, found)
    if not args.apply:
        print("\nreport only - pass --apply to relink")
        return 1 if found.unreadable else 0

    done = apply(found)
    print(f"\nrelinked {done['relinked']}, failed {done['failed']}, "
          f"changed {done['changed']} since hashed, "
          f"reclaimed about {done['reclaimed_bytes'] / 2**30:.2f} GB")

    if root.resolve() == DEFAULT_ROOT.resolve():
        sample = append_sample(
            root, datetime.datetime.now().isoformat(timespec="seconds"),
            dict(done, unreadable=len(found.unreadable)))
        rows = growth_rows(sample)
        print("\n".join([f"size sample appended to {sample.name} ({len(rows)} total)",
                         *growth_lines(rows)]))
    else:
        print("not the default archive - no size sample")
    return 1 if done["failed"] or found.unreadable else 0


if __name__ == "__main__":
    raise SystemExit(main())
