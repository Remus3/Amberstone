#!/usr/bin/env python
# arch: RM-158 data half - patch-pinned ARENA laning-table regen runner | section=tools | frozen=no
"""RM-158 DATA HALF - regenerate ``laning_scenarios_arena.json`` for a PINNED patch.

THE GENERATOR IS core/laning_scenario_precompute.py - identified by what WRITES
the path, not by filename: ``atomic_write`` in ``core/laning_scenario_precompute.py``,
the output path built per mode in ``main`` (``laning_scenarios_<mode>.json``), which drives it.
(``core/build_order_precompute.py`` writes the BUILD-ORDER artifact and is the
name-alike decoy; it never touches ``laning_scenarios_*.json``.)

WHY A RUNNER AND NOT JUST THE CLI
    ``python -m core.laning_scenario_precompute --mode arena`` is the shipped
    invocation, but it is pinned to the CURRENT patch in three places at once:
    ``DataSnapshot.load()`` with no argument reads ``data/daemon_slayer/current.txt``,
    ``resolve_patch()`` stamps ``payload["version"]`` from the same pointer, and
    ``out_dir_for`` targets ``.../laning_scenarios/<current>/``. The two arena
    tables that actually shipped are 16.13.1 and 16.12.1, and the live patch is
    16.15.1 - so the CLI physically cannot rebuild them. It would compute
    16.15.1 champion stats and file them under a 16.13.1 label.

    Both historical DS data sets are still on disk
    (``data/daemon_slayer/16.13.1/``, ``data/daemon_slayer/16.12.1/``) and
    ``DataSnapshot.load`` takes an explicit ``patch``, so a FAITHFUL rebuild is
    possible: load that patch's snapshot, generate with mode=ARENA, restamp
    ``version`` to the pinned patch, write.

WHAT CHANGES vs THE SHIPPED FILE
    * The economy block is finally ARENA's: income 600/min (was SR's 450), which
      moves ``gold_at_band`` / ``next_spike`` / ``recall`` at every band.
    * SCHEMA MOVES v3 -> v4. The generator advanced (item-state axis +
      kill_threshold_met + cooldown_window + spike_timing) after those tables
      shipped, and it has no v3 emit path. The rebuilt arena table is therefore
      NOT a like-for-like replacement: it is ~5x the leaf bytes and its sibling
      sr / aram tables in the same patch dir stay v3. Measure ``--dry-run``
      before landing one - see RM-155, which defers the full v4 regen.
    * The itemless (``item_state == "none"``) combat scalars still equal SR's:
      ``burst.py`` has no ARENA branch. Documented residual, not fixed here.

NEVER OVERWRITE A GOOD TABLE WITH A WORSE ONE (S144-T-1383..1389)
    ``generate_table`` fail-softs PER PAIR: a (champion, enemy) pair the engine
    cannot model is dropped whole and logged, and the sweep carries on. So an
    engine that fails on EVERY pair returns a payload with every champion and
    zero leaves, and the pre-hardening runner wrote it - over a 66 MB shipped
    table when ``--in-place`` was given - and exited 0. It now refuses:
    * a table with ZERO leaf cells (EXIT_EMPTY_TABLE), checked BEFORE the SR
      comparison, because an empty payload also fingerprints equal to an empty
      SR control and used to be reported as an "SR copy";
    * a table covering FEWER (champion, enemy) pairs than the table at the
      destination (EXIT_SHRINK; ``--allow-shrink`` for a deliberate drop). A
      skipped pair or ``--limit`` with ``--in-place`` used to shrink the shipped
      173-champion table silently. Pairs, not leaves, are compared because the
      v3 -> v4 schema move multiplies leaves per pair. Only an ABSENT
      destination has no baseline: one that is there but cannot be counted (a
      git-LFS pointer stub, which stands for the full table, or a corrupt file)
      is refused the same way, before the sweep (S144-P-1329). ``--dry-run``
      runs the same check against the table a real run would replace, so the
      refusal is seen before it bites.
    * ``--patch`` must be ``<int>.<int>.<int>``: it is joined into both the
      snapshot path and the ``--in-place`` destination, so ``16.13.1/../x``
      read one patch's data and wrote it under another directory and label.
    * a snapshot that is missing or corrupt (EXIT_NO_SNAPSHOT) and a roster
      naming a champion the snapshot does not carry (EXIT_BAD_ROSTER) exit with
      a message instead of a traceback or a silently empty row.
    * a shipped sr / arena table that exists but cannot be parsed (a git-LFS
      pointer stub in CI or a fresh worktree, a truncated file) is REPORTED -
      the SR comparison is marked NOT DECISIVE, the roster fallback is named -
      instead of raising a traceback or falling back in silence.
    * a write that fails (EXIT_WRITE_FAILED) is reported; the atomic writer
      leaves the destination as it was.

USAGE
    python tools/regen_arena_laning_table.py --patch 16.13.1 --dry-run
    python tools/regen_arena_laning_table.py --patch 16.13.1 --out <dir>
    python tools/regen_arena_laning_table.py --patch 16.13.1 --in-place [--allow-shrink]

``--out`` is mandatory for a real write unless ``--in-place`` is given, so a
measurement run cannot silently overwrite a shipped artifact; the two are
mutually exclusive.

EXIT CODES
    0 ok; 1 refused an SR copy under an arena header (RM-158); 2 usage / a
    write target was not named / a mode gate refused; 3 snapshot unavailable;
    4 roster names a champion the snapshot lacks; 5 zero leaf cells; 6 fewer
    covered pairs than the destination, or a destination that cannot be
    counted; 7 the write failed.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import time
from pathlib import Path
from typing import Optional

_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from core import laning_scenario_precompute as gen  # noqa: E402

MODE = "arena"
DS_MODE = "ARENA"

EXIT_OK = 0
EXIT_SR_COPY = 1
EXIT_USAGE = 2
EXIT_NO_SNAPSHOT = 3
EXIT_BAD_ROSTER = 4
EXIT_EMPTY_TABLE = 5
EXIT_SHRINK = 6
EXIT_WRITE_FAILED = 7

# A DS patch label: digits only, three dot-separated parts (16.13.1). Anything
# else is refused before it is joined into a filesystem path.
_PATCH_RE = re.compile(r"[0-9]{1,4}\.[0-9]{1,4}\.[0-9]{1,4}")

# Status of a table read from disk.
ABSENT = "absent"
UNREADABLE = "unreadable"
OK = "ok"


def table_path(patch: str, mode: str = MODE) -> Path:
    """Where the shipped ``mode`` table for ``patch`` lives."""
    return gen.out_dir_for(patch) / f"laning_scenarios_{mode}.json"


def read_table(path: Path) -> tuple:
    """(status, payload) for a laning table on disk.

    ``ABSENT`` when no file is there, ``UNREADABLE`` when one is there but is
    not a JSON object carrying a ``scenarios`` object (a git-LFS pointer stub,
    a truncated write, non-UTF-8 bytes), else ``OK`` with the parsed payload.
    A UTF-8 BOM is accepted.
    """
    path = Path(path)
    if not path.is_file():
        return ABSENT, None
    try:
        payload = json.loads(path.read_bytes().decode("utf-8-sig"))
    except (OSError, UnicodeDecodeError, ValueError, RecursionError):
        return UNREADABLE, None
    if not isinstance(payload, dict) or not isinstance(payload.get("scenarios"), dict):
        return UNREADABLE, None
    return OK, payload


def covered_pairs(payload: object) -> int:
    """(champion, enemy) pairs carrying a non-empty band block.

    ``generate_table`` drops a pair it cannot model WHOLE, so this is the
    count a partial sweep lowers; it is schema-independent (v3 and v4 share
    the champion -> enemy -> band nesting) where a leaf count is not.
    """
    if not isinstance(payload, dict):
        return 0
    scenarios = payload.get("scenarios")
    if not isinstance(scenarios, dict):
        return 0
    total = 0
    for per_enemy in scenarios.values():
        if not isinstance(per_enemy, dict):
            continue
        for per_band in per_enemy.values():
            if isinstance(per_band, dict) and per_band:
                total += 1
    return total


def sha_and_size(path: Path) -> tuple:
    """(sha256[:16], bytes) read in BINARY - never round-trip text on Windows."""
    data = path.read_bytes()
    return hashlib.sha256(data).hexdigest()[:16], len(data)


def payload_fingerprint(payload: dict) -> str:
    """Hash of the ``scenarios`` block alone - the mode-content identity.

    The header (``mode`` / ``generated_at``) always differs between two tables,
    so a whole-file hash cannot answer "is this the SR table again". This can.
    """
    blob = json.dumps(payload.get("scenarios") or {}, sort_keys=True,
                      separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(blob.encode("ascii")).hexdigest()[:16]


def _patch_arg(value: str) -> str:
    if not _PATCH_RE.fullmatch(value or ""):
        raise argparse.ArgumentTypeError(
            f"invalid patch {value!r}: expected <int>.<int>.<int>, e.g. 16.13.1")
    return value


def _non_negative_int(value: str) -> int:
    try:
        number = int(value)
    except ValueError:
        raise argparse.ArgumentTypeError(f"invalid count {value!r}") from None
    if number < 0:
        raise argparse.ArgumentTypeError(f"count must be >= 0, got {number}")
    return number


def _build_arg_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--patch", required=True, type=_patch_arg,
                    help="Patch to pin (e.g. 16.13.1).")
    target = ap.add_mutually_exclusive_group()
    target.add_argument("--out", default="", help="Output DIRECTORY for the rebuilt table.")
    target.add_argument("--in-place", action="store_true",
                        help="Overwrite the shipped table in its own patch dir.")
    ap.add_argument("--dry-run", action="store_true", help="Generate but do not write.")
    ap.add_argument("--allow-shrink", action="store_true",
                    help="Write even when the new table covers fewer (champion, "
                         "enemy) pairs than the table it replaces, or that "
                         "table cannot be counted.")
    ap.add_argument("--champions", default="",
                    help="CSV roster override (default: the shipped table's roster).")
    ap.add_argument("--limit", type=_non_negative_int, default=0,
                    help="Use only the first N champions (cost measurement).")
    ap.add_argument("--sr-control", action="store_true",
                    help="Also generate the SR table at the SAME schema, so the "
                         "'is it still an SR copy' check is like-for-like. "
                         "Without it a shipped-v3 comparison is NOT decisive.")
    return ap


def _destination(args: argparse.Namespace) -> Path:
    """The file a real run writes (and a dry run measures against)."""
    out_dir = Path(args.out) if args.out else gen.out_dir_for(args.patch)
    return out_dir / f"laning_scenarios_{MODE}.json"


def _baseline(path: Path, *, allow_shrink: bool) -> tuple[bool, int | None]:
    """Return (refused, pairs the table at ``path`` covers or None)."""
    # Read before the sweep, so an uncountable table is refused without paying
    # for one. The parsed table (~260 MB) is dropped here, not held through it.
    status, payload = read_table(path)
    if status == OK:
        return False, covered_pairs(payload)
    if status == UNREADABLE and not allow_shrink:
        print(f"REFUSING: {path.name} is there but cannot be counted "
              "(LFS pointer stub or corrupt), so a partial sweep would go "
              "unseen; run git lfs pull or restore it from git, or pass "
              "--allow-shrink to replace it unchecked")
        return True, None
    if status == UNREADABLE:
        print(f"destination {path.name} is unreadable - no shrink baseline")
    return False, None


def main(argv: Optional[list] = None) -> int:
    args = _build_arg_parser().parse_args(argv)

    if not args.dry_run and not args.out and not args.in_place:
        print("refusing to write: pass --out <dir> or --in-place")
        return EXIT_USAGE

    if not gen._lead.gold_income_is_registered(DS_MODE):
        print(f"refusing: no gross-income row for {DS_MODE} in core.lead_projection")
        return EXIT_USAGE

    # RM-158 residual: the band MINUTE is as mode-dependent as the income rate.
    if not gen._lead.level_curve_is_registered(DS_MODE):
        print(f"refusing: no levelling curve for {DS_MODE} in core.lead_projection")
        return EXIT_USAGE

    started = time.time()
    try:
        snapshot = gen.DataSnapshot.load(patch=args.patch)
    except (OSError, ValueError, RecursionError) as exc:
        # SnapshotNotFound is a FileNotFoundError; a corrupt vendored file
        # raises a JSON / Unicode ValueError from the loader.
        print(f"refusing: DS snapshot for patch {args.patch} unavailable "
              f"({type(exc).__name__}: {exc})")
        return EXIT_NO_SNAPSHOT
    load_s = time.time() - started
    print(f"snapshot patch={args.patch} loaded in {load_s:.1f}s "
          f"champions={len(snapshot.champions)}")

    roster = [c.strip() for c in args.champions.split(",") if c.strip()]
    # Rebuilding with the generator's 10-champion SEED sample would silently
    # shrink a 173-champion artifact, so the default roster is the one the
    # shipped table being replaced covered, sorted; the snapshot roster only
    # when no readable table shipped (an unreadable one is named, an absent
    # one is not).
    if not roster:
        shipped_status, shipped_table = read_table(table_path(args.patch))
        if shipped_status == OK:
            roster = sorted(str(name) for name in shipped_table["scenarios"])
        # A parsed full table is ~260 MB; never hold it through the sweep.
        shipped_table = None
        if not roster:
            if shipped_status == UNREADABLE:
                print(f"shipped {MODE} table for {args.patch} is unreadable "
                      "(LFS pointer stub or corrupt) - roster falls back to "
                      "the snapshot roster")
            roster = sorted(snapshot.champions.keys())
    unknown = sorted(set(roster) - set(snapshot.champions))
    if unknown:
        shown = ", ".join(unknown[:10]) + (" ..." if len(unknown) > 10 else "")
        print(f"refusing: {len(unknown)} roster champion(s) not in the "
              f"{args.patch} snapshot: {shown}")
        return EXIT_BAD_ROSTER
    if args.limit > 0:
        roster = roster[:args.limit]
    print(f"roster={len(roster)} bands={list(gen.GEN_BANDS)} "
          f"income_per_min={gen._lead.gold_income_per_min(DS_MODE)}")

    out_path = _destination(args)
    refused, old_pairs = _baseline(out_path, allow_shrink=args.allow_shrink)
    if refused:
        return EXIT_SHRINK

    t0 = time.time()
    payload = gen.generate_table(snapshot, roster, roster, mode=DS_MODE,
                                 bands=list(gen.GEN_BANDS))
    gen_s = time.time() - t0
    # generate_table stamps version from current.txt; this run is pinned.
    payload["version"] = args.patch
    leaves = gen._count_leaves(payload)
    pairs = covered_pairs(payload)
    print(f"generated {leaves} leaf cells over {pairs} covered pairs in "
          f"{gen_s:.1f}s ({leaves / max(gen_s, 1e-9):.0f} leaves/s)")
    if leaves == 0:
        print("REFUSING: the generated table has zero leaf cells - every pair "
              "was skipped (see the 'laning gen: skipped pair' warnings); "
              "nothing written")
        return EXIT_EMPTY_TABLE
    print(f"scenarios fingerprint {payload_fingerprint(payload)}")
    print(f"economy {payload['dimensions']['economy']}")

    # SR comparison. A fingerprint taken against the SHIPPED sr table is only
    # decisive when both are the SAME SCHEMA: the generator emits v4 while the
    # shipped tables are v3, and cooldown_window / kill_threshold_met /
    # spike_timing exist only in v4, so a cross-schema "DISTINCT" is a schema
    # artifact and proves nothing about mode-correctness. --sr-control generates
    # the SR table with THIS generator over the SAME roster for a like-for-like
    # answer (it costs a second full sweep).
    sr_path = table_path(args.patch, "sr")
    decisive = False
    same = None
    if args.sr_control:
        t1 = time.time()
        control = gen.generate_table(snapshot, roster, roster, mode="SR",
                                     bands=list(gen.GEN_BANDS))
        same = payload_fingerprint(control) == payload_fingerprint(payload)
        decisive = True
        print(f"sr v4 control fingerprint {payload_fingerprint(control)} "
              f"(generated in {time.time() - t1:.1f}s) -> "
              f"{'STILL AN SR COPY' if same else 'DISTINCT from SR, same schema'}")
    else:
        sr_status, shipped = read_table(sr_path)
        if sr_status == OK:
            sr_fp = payload_fingerprint(shipped)
            same = sr_fp == payload_fingerprint(payload)
            decisive = shipped.get("schema") == payload.get("schema")
            caveat = "" if decisive else (
                "  [NOT DECISIVE: cross-schema comparison - pass --sr-control "
                "for a like-for-like answer]")
            print(f"shipped sr fingerprint {sr_fp} (schema {shipped.get('schema')} "
                  f"vs generated {payload.get('schema')}) -> "
                  f"{'STILL AN SR COPY' if same else 'differs'}{caveat}")
            shipped = None
        elif sr_status == UNREADABLE:
            print("shipped sr table is unreadable (LFS pointer stub or corrupt) "
                  "- SR comparison skipped [NOT DECISIVE: pass --sr-control]")
    if same and decisive:
        print("REFUSING to write an SR copy under an arena header (RM-158).")
        return EXIT_SR_COPY

    if old_pairs is not None:
        print(f"destination covers {old_pairs} pairs, generated {pairs}")
        if pairs < old_pairs and not args.allow_shrink:
            print(f"REFUSING: the generated table covers {pairs} pairs, fewer "
                  f"than the {old_pairs} in {out_path.name} it would replace "
                  "(skipped pairs or --limit?); pass --allow-shrink if the "
                  "drop is intended")
            return EXIT_SHRINK

    if args.dry_run:
        blob = json.dumps(payload, ensure_ascii=True, separators=(",", ":"),
                          sort_keys=True).encode("ascii")
        print(f"[dry-run] would write {len(blob)} bytes (not written)")
        return EXIT_OK

    if out_path.is_file():
        before = sha_and_size(out_path)
        print(f"before sha/size {before[0]} {before[1]}")
    try:
        gen.atomic_write(payload, out_path)
    except OSError as exc:
        print(f"write FAILED for {out_path} ({type(exc).__name__}: {exc}); "
              "the destination is unchanged")
        return EXIT_WRITE_FAILED
    after = sha_and_size(out_path)
    print(f"wrote {out_path}")
    print(f"after  sha/size {after[0]} {after[1]}")
    print(f"total {time.time() - started:.1f}s")
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
