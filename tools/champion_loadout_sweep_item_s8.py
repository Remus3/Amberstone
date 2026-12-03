"""Sweep data/champion_loadouts.json for pollution and length across all six axes.

tools/champion_loadout_sweep_item_s8.py

Item s8 (2026-06-10) - 6-axis full-roster loadout pollution + length
sweep over data/champion_loadouts.json.

Operator directive (verbatim intent): "run a 6 axis / all champion
loadout pollution sweep, where it should also always be 7 items in the
builds for SR and 6 items in the builds for aram & arena. there are many
champion loadouts that are truncated or wrong."

Two passes per build_path row (every champion x sr/aram/arena x every
path), then the variant-level ``items`` mirror is resynced to the
primary path:

1. AXIS PASS - strip unambiguous off-class items per the conservative
   per-archetype rules in tools/champion_loadout_invariants.classify_row
   (carry range gate incl. Divine Sunderer; marksman-class items on
   AP-majority mage/enchanter rows; pure-offense crit on tank rows;
   heal/shield-power on assassin rows; stat-stick tank items on
   enchanter rows). Ambiguous candidates (e.g. coherent AD builds whose
   key token-maps to "mage" - Ashe lethal-poke) are REPORTED, never
   touched. Operator pins (Corki SR "ad" Trinity Force) are exempt.

2. LENGTH PASS - every row is shaped to the exact per-mode build length
   (TARGET_LEN: SR 7 / ARAM 6 / Arena 6) via the shared item-213
   Cleaner: boots reseated at index 1 on SR/ARAM (none on Arena /
   bootsless champs), short rows refilled from the deepened per-
   archetype pools (offline, unique-family-clash aware, carry-gate skip
   names honored), overlong rows tail-trimmed. If a refill converges on
   a sibling path's item set, the tail is diversified with the next
   eligible pool entry (the item-213 no-duplicate-paths pin).

Root-cause companions (same change set): the producers were patched so
a regen keeps both rules - champion_loadout_autogen.build_variant shapes
through the same Cleaner.enforce_length, champion_loadout_align plans
SR at 7 slots and length-enforces ARAM/Arena dedup output, and the
item-213 cleanup itself now refills to TARGET_LEN instead of 4.

Usage::

    $env:LOCALAPPDATA/Programs/Python/Python314/python.exe tools/champion_loadout_sweep_item_s8.py [--dry-run] [--no-backup]

Atomic write (core.polled_json.atomic_write_bytes; ensure_ascii=True, LF)
with a timestamped .bak of the bytes it read (never overwriting an earlier
backup). Idempotent: a run that changes nothing writes nothing, backup
included.

A row whose ``items`` is not a list of names (a string, a number in the
list), a non-object primary path or ``variants`` is left exactly as it is
and reported MALFORMED - never split into characters or reshaped. Every
printed line is ASCII (non-ASCII and control characters escaped).

Exit codes: 0 every row on target; 1 a FAILED-TARGET or MALFORMED row (the
rest are still written); 2 the loadouts file is absent, unreadable or not a
JSON object with a ``champions`` object (or a usage error) - nothing
written; 3 the backup or the loadouts write failed - the prior file kept.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))
_LOADOUTS_PATH = _ROOT / "data" / "champion_loadouts.json"

from core import polled_json  # noqa: E402
from core.daemon_slayer_client import (  # noqa: E402
    CARRY_RANGED_ATTACKRANGE_FLOOR,
    CARRY_RANGED_OFFCLASS_ITEM_NAMES,
    champion_attackrange,
)
from tools.champion_loadout_align import _detect_archetype  # noqa: E402
from tools.champion_loadout_cleanup_pollution_item213 import (  # noqa: E402
    _BACKFILL_ARAM,
    _BACKFILL_ARENA,
    _BACKFILL_SR,
    _norm,
    _on_map,
    Cleaner,
    ITEM208_OPERATOR_PINNED_CARRY_ROWS,
)
from tools.champion_loadout_invariants import (  # noqa: E402
    TARGET_LEN,
    classify_row,
)

_MODE_POOLS = {
    "sr": _BACKFILL_SR, "aram": _BACKFILL_ARAM, "arena": _BACKFILL_ARENA,
}

EXIT_OK = 0
EXIT_FAILED_ROWS = 1
EXIT_BAD_INPUT = 2
EXIT_WRITE = 3

# Bound on the strip + shape fixpoint per row (a row still carrying a strip
# violation after it is a FAILED row, never a silent write).
_MAX_ROUNDS = 5
# Same-second backups get a -<n> suffix; past this many, the run refuses.
_MAX_BACKUP_SUFFIX = 100


class _InputError(Exception):
    """The loadouts file cannot be swept; the message is one ASCII line."""


def _ascii(text: str) -> str:
    """Printable ASCII byte for byte; anything else backslash-escaped."""
    return "".join(
        c if " " <= c <= "~" else c.encode("unicode_escape").decode("ascii")
        for c in text
    )


def _out(line: str) -> None:
    print(_ascii(line))


def _err(line: str) -> None:
    print(_ascii(f"error: {line}"), file=sys.stderr)


def _is_name_list(value: object) -> bool:
    return isinstance(value, list) and all(isinstance(i, str) for i in value)


def _load_payload(path: Path) -> tuple[dict, bytes]:
    """Read and parse the loadouts file, or raise _InputError."""
    try:
        raw = path.read_bytes()
    except OSError as exc:
        raise _InputError(
            f"cannot read {path.name} ({type(exc).__name__})"
        ) from exc
    try:
        payload = json.loads(raw.decode("utf-8"))
    except (ValueError, RecursionError) as exc:
        # UnicodeDecodeError and JSONDecodeError are both ValueError.
        raise _InputError(
            f"{path.name} is not UTF-8 JSON ({type(exc).__name__})"
        ) from exc
    if not isinstance(payload, dict) or not isinstance(
            payload.get("champions"), dict):
        raise _InputError(
            f"{path.name} is not a JSON object with a champions object"
        )
    return payload, raw


def _create_exclusive(path: Path, data: bytes) -> None:
    """Create ``path`` holding ``data``; FileExistsError if it exists.

    A write that fails after the create removes the torn file again.
    """
    try:
        with open(path, "xb") as fh:  # noqa: PTH123 - the torn-write test fakes this module's builtin open
            fh.write(data)
    except FileExistsError:
        raise  # an earlier file under this name: never touch it
    except OSError:
        path.unlink(missing_ok=True)
        raise


def _write_backup(path: Path, raw: bytes) -> Path:
    """Write ``raw`` beside ``path`` under a name no earlier backup holds."""
    ts = time.strftime("%Y%m%d-%H%M%S")
    for n in range(_MAX_BACKUP_SUFFIX):
        suffix = f"-{n}" if n else ""
        bak = path.with_name(f"{path.name}.bak-items8-{ts}{suffix}")
        try:
            _create_exclusive(bak, raw)
        except FileExistsError:
            continue
        return bak
    raise FileExistsError(f"{_MAX_BACKUP_SUFFIX} backups named for {ts}")


def _mode_of(variant_key: str) -> str:
    for m in ("sr", "aram", "arena"):
        if m in variant_key:
            return m
    return ""


class Sweep:
    def __init__(self) -> None:
        self.cleaner = Cleaner()
        self.rows_scanned = 0
        self.refilled = 0
        self.trimmed = 0
        self.stripped_by_axis: dict[str, int] = {}
        self.skipped_pinned = 0
        self.ambiguous: list[str] = []
        self.diversified = 0
        self.mirrors_resynced = 0
        self.failed_target: list[str] = []
        self.malformed: list[str] = []

    def _diversify(
        self, items: list[str], mode: str, archetype: str,
        sibling_sets: set[frozenset], skip_names: frozenset,
    ) -> list[str]:
        """Swap the tail item for the next eligible pool entry while the
        shaped row duplicates a sibling path (item-213 test_b pin)."""
        if not items:
            return items  # no tail to swap; never grow an empty row
        pool = (
            _MODE_POOLS[mode].get(archetype)
            or _MODE_POOLS[mode].get("carry") or []
        )
        for cand in pool:
            if frozenset(_norm(i) for i in items) not in sibling_sets:
                break
            if cand in skip_names:
                continue
            cn = _norm(cand)
            if cn in {_norm(i) for i in items}:
                continue
            if not _on_map(self.cleaner.item_idx, cand, mode):
                continue
            fam = self.cleaner.fam.get(
                cn.replace(" ", "").replace("'", "").replace("-", "")
            )
            if fam and fam in self.cleaner._families_in(items[:-1]):
                continue
            items = [*items[:-1], cand]
            self.diversified += 1
        return items

    def sweep_variant(self, champ: str, vk: str, v: dict) -> None:
        mode = _mode_of(vk)
        if mode not in TARGET_LEN:
            return
        target = TARGET_LEN[mode]
        rng = champion_attackrange(champ)
        raw_paths = v.get("build_paths")
        if raw_paths is None:
            raw_paths = []
        if not isinstance(raw_paths, list):
            self.malformed.append(f"{champ}|{mode}: build_paths is not a list")
            return
        paths = [p for p in raw_paths if isinstance(p, dict)]
        seen_sets: set[frozenset] = set()
        for p in paths:
            pk = str(p.get("key") or "")
            raw_items = p.get("items")
            if raw_items is None:
                raw_items = []
            if not _is_name_list(raw_items):
                # A string would split into one "item" per character and a
                # number would become its str(): leave the row as it is.
                self.malformed.append(
                    f"{champ}|{mode}|{pk}: items is not a list of names"
                )
                continue
            arch = _detect_archetype(pk, p)
            pinned = (champ, vk, pk) in ITEM208_OPERATOR_PINNED_CARRY_ROWS
            items = list(raw_items)
            self.rows_scanned += 1
            before_len = len(items)

            gate_carry = (
                arch == "carry"
                and rng >= CARRY_RANGED_ATTACKRANGE_FLOOR
            )
            skip = (
                CARRY_RANGED_OFFCLASS_ITEM_NAMES if gate_carry
                else frozenset()
            )

            # Strip + shape to FIXPOINT inside one run: a refill can tip
            # a mage row into AP-majority, making a stray that was
            # ambiguous before the refill unambiguous after it. Without
            # the loop those strays would only fall on a SECOND sweep
            # run (non-idempotent) and the guard would fail post-sweep.
            n_stripped = 0
            for _ in range(_MAX_ROUNDS):
                violations = classify_row(
                    champ, mode, arch, items,
                    attackrange=rng, pinned=pinned,
                )
                strip_names = {
                    x.item for x in violations if x.action == "strip"
                }
                if strip_names:
                    items = [i for i in items if i not in strip_names]
                    for x in violations:
                        if x.action == "strip":
                            self.stripped_by_axis[x.axis] = (
                                self.stripped_by_axis.get(x.axis, 0) + 1
                            )
                            n_stripped += 1
                shaped = self.cleaner.enforce_length(
                    champ, mode, arch, items, skip,
                )
                if shaped == items and not strip_names:
                    break
                items = shaped

            shaped = self._diversify(items, mode, arch, seen_sets, skip)
            shaped_set = frozenset(_norm(i) for i in shaped)
            if shaped_set in seen_sets:
                self.failed_target.append(
                    f"{champ}|{mode}|{pk}: duplicates a sibling path"
                )
            seen_sets.add(shaped_set)

            # Classify the row as it will be WRITTEN (after the tail
            # swap): ambiguous candidates are reported; a strip violation
            # still present after the bounded fixpoint is a FAILED row.
            final_violations = classify_row(
                champ, mode, arch, shaped, attackrange=rng, pinned=pinned,
            )
            for x in final_violations:
                if x.action == "report":
                    self.ambiguous.append(
                        f"{champ}|{mode}|{pk}|{x.item} [{x.axis}] {x.reason}"
                    )
            leftover = sorted({
                x.item for x in final_violations if x.action == "strip"
            })
            if leftover:
                self.failed_target.append(
                    f"{champ}|{mode}|{pk}: strip violation left after "
                    f"{_MAX_ROUNDS} rounds: {', '.join(leftover)}"
                )
            if pinned and any(
                x.action == "report" for x in final_violations
            ):
                self.skipped_pinned += 1

            if len(shaped) > max(before_len - n_stripped, 0):
                self.refilled += 1
            elif len(shaped) < before_len - n_stripped:
                self.trimmed += 1
            if len(shaped) != target:
                self.failed_target.append(
                    f"{champ}|{mode}|{pk}: {len(shaped)} != {target}"
                )
            if shaped != p.get("items"):
                p["items"] = shaped

        # The collapsed entry's own items mirror the PRIMARY path, which is
        # build_paths[0] itself - never the first object after a junk entry.
        if not raw_paths:
            return
        primary = raw_paths[0]
        if not isinstance(primary, dict):
            self.malformed.append(
                f"{champ}|{mode}: primary build path is not an object"
            )
            return
        prim = primary.get("items")
        if prim is None:
            prim = []
        if not _is_name_list(prim):
            return  # already reported MALFORMED above; mirror left as is
        if (v.get("items") or []) != prim:
            v["items"] = list(prim)
            self.mirrors_resynced += 1

    def run(self, payload: dict) -> dict:
        champions = payload.get("champions")
        if not isinstance(champions, dict):
            self.malformed.append("champions is not an object")
            return payload
        for champ, entry in champions.items():
            if not isinstance(entry, dict):
                self.malformed.append(f"{champ}: entry is not an object")
                continue
            variants = entry.get("variants")
            if variants is None:
                continue
            if not isinstance(variants, dict):
                self.malformed.append(f"{champ}: variants is not an object")
                continue
            for vk, v in variants.items():
                if isinstance(v, dict) and v.get("_collapsed"):
                    self.sweep_variant(champ, vk, v)
        return payload


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--no-backup", action="store_true")
    args = ap.parse_args(argv)

    try:
        payload, raw = _load_payload(_LOADOUTS_PATH)
    except _InputError as exc:
        _err(f"{exc}; nothing written")
        return EXIT_BAD_INPUT
    sweep = Sweep()
    payload = sweep.run(payload)

    _out(f"rows scanned:            {sweep.rows_scanned}")
    _out(f"truncated-refilled:      {sweep.refilled}")
    _out(f"overlong-trimmed:        {sweep.trimmed}")
    _out(f"pollution-stripped/axis: {sweep.stripped_by_axis or '{}'}")
    _out(f"skipped-pinned:          {sweep.skipped_pinned}")
    _out(f"diversified-tails:       {sweep.diversified}")
    _out(f"mirrors-resynced:        {sweep.mirrors_resynced}")
    _out(f"ambiguous-reported:      {len(sweep.ambiguous)}")
    for a in sweep.ambiguous:
        _out(f"    {a}")
    if sweep.failed_target:
        _out(f"FAILED-TARGET rows ({len(sweep.failed_target)}):")
        for f in sweep.failed_target:
            _out(f"    {f}")
    if sweep.malformed:
        _out(f"MALFORMED rows left unchanged ({len(sweep.malformed)}):")
        for m in sweep.malformed:
            _out(f"    {m}")
    code = (
        EXIT_FAILED_ROWS if sweep.failed_target or sweep.malformed
        else EXIT_OK
    )

    if args.dry_run:
        _out("[dry-run] no write")
        return code

    text = json.dumps(payload, indent=2, ensure_ascii=True, sort_keys=False)
    data = (text + "\n").encode("ascii")
    if data == raw:
        _out("unchanged: no write, no backup")
        return code

    if not args.no_backup:
        try:
            bak = _write_backup(_LOADOUTS_PATH, raw)
        except OSError as exc:
            _err(f"backup of {_LOADOUTS_PATH.name} failed "
                 f"({type(exc).__name__}); nothing written")
            return EXIT_WRITE
        _out(f"backup: {bak.name}")

    # Atomic write per the repo hard rule - overlays poll mid-write.
    # RM-258: the shared writer (per-writer scratch name, fsync, WinError 5
    # retry, no scratch left behind). Bytes, so the LF stays LF on Windows.
    try:
        polled_json.atomic_write_bytes(_LOADOUTS_PATH, data)
    except OSError as exc:
        _err(f"write of {_LOADOUTS_PATH.name} failed "
             f"({type(exc).__name__}); the prior file is kept")
        return EXIT_WRITE
    _out(f"wrote: {_LOADOUTS_PATH}")
    return code


if __name__ == "__main__":
    raise SystemExit(main())
