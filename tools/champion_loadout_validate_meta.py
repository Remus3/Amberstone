"""Validate + fix item builds in data/champion_loadouts.json per meta conventions.

Item-200 Slice A migration tool. Sister to ``tools/champion_loadout_align.py``
(item 167) which regenerates SR via the DS engine, and to
``tools/migrate_carry_summoners_flash_barrier.py`` (item 169, quarantined in
RC2 P7.3 and no longer tracked) which flipped SR carry [4,7] -> [4,21].

Invariants enforced (one per ``build_path``):

  SR + ARAM (non-bootsless):
    * exactly ONE boots item present
    * boots at ``items[1]`` (after the first core item, mirrors the DS engine
      injector at ``core.build_order._select_boots`` post-engine_call_i==1)

  Arena (all champions):
    * NO boots (Cherry mode has no boot shop)

  Bootsless champions (Yuumi, Cassiopeia, per
  ``core.build_order._BOOTSLESS_CHAMPS``):
    * NO boots in any mode

Drift action: every boots token after the leftmost is removed, then the
leftmost is moved to ``items[1]`` by index swap; for Arena and bootsless drift,
every boots token is removed. A fix is applied to the build path at the index
it was found at, and only while that path still holds the items it was scanned
with (two paths sharing a ``key``, or a path with none, are each fixed in
place).

Operator-action drift is reported and never written: ``NO_BOOTS`` (a boots
token cannot be invented), ``BOOTS_ONLY`` (a path holding nothing but boots
has no ``items[1]`` to move it to) and ``MALFORMED`` (a champion, variant,
build path or items node of the wrong JSON type). A run with no auto-fixable
drift writes neither the backup nor the file.

Atomic write: ``core.polled_json.atomic_write_bytes`` (per-writer scratch,
fsync, bounded WinError 5 retry; the running app reads this file); backup at
``data/champion_loadouts.json.bak-slice-a-<UTC-stamp>`` BEFORE edit, holding the
file's own bytes and never replacing an earlier backup (a same-second run gets
a ``-<n>`` suffix).

Exit codes: 0 conformant, fixed, dry run, or operator-action drift only;
2 (``EXIT_RESIDUAL``) auto-fixable drift survived the write; 3
(``EXIT_BAD_INPUT``) the file is missing, unreadable, not UTF-8 JSON, or not an
object holding a ``champions`` object (one line on stderr, nothing written).

Re-running on already-conformant data is a no-op (return code 0, "0 fixes").
"""
from __future__ import annotations

import argparse
import datetime as _dt
import json
import re
import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

_LOADOUTS = _ROOT / "data" / "champion_loadouts.json"

# Display names of every tier-2 boot in ``core.build_order._BOOTS_NAMES``
# (the ids in ``_BOOTS_IDS`` built directly from 1001: Berserker's, Swiftness,
# Gluttonous, Ghostcrawlers, Sorcerer's, Steelcaps, Mercury's, Ionian,
# Mobility, Symbiotic). S144-Q-229 added Gluttonous Greaves and Ghostcrawlers;
# tests/test_boots_lists_complete_s144q229.py checks the set against the patch.
# Kept as display-name strings because ``data/champion_loadouts.json``
# build_paths use display names (per items 178/179 collapse). The list also
# includes a few mythic-tier boot upgrades (Symbiotic Soles / Synchronized
# Souls / Slightly Magical Footwear) that resolve via the same loadout_resolver
# normalizer; harmless if absent.
_BOOTS_DISPLAY_NAMES: frozenset[str] = frozenset({
    "Berserker's Greaves",
    "Boots of Swiftness",
    "Gluttonous Greaves",
    "Ghostcrawlers",
    "Plated Steelcaps",
    "Mercury's Treads",
    "Sorcerer's Shoes",
    "Ionian Boots of Lucidity",
    "Mobility Boots",
    "Symbiotic Soles",
    "Synchronized Souls",
    "Slightly Magical Footwear",
})

# Champions that never buy boots (Yuumi rides her bonded ally; Cassiopeia
# passive gains MS in lieu of boots). Pinned in
# ``core.build_order._BOOTSLESS_CHAMPS``.
_BOOTSLESS_CHAMPS: frozenset[str] = frozenset({"Yuumi", "Cassiopeia"})

_MODE_VARIANT_KEYS: tuple[str, ...] = (
    "sr-collapsed",
    "aram-collapsed",
    "arena-collapsed",
)

# Drift the tool reports but never writes (see the module docstring).
_OPERATOR_ACTION_KINDS: frozenset[str] = frozenset(
    {"NO_BOOTS", "BOOTS_ONLY", "MALFORMED"},
)

EXIT_RESIDUAL = 2
EXIT_BAD_INPUT = 3


# The loadouts file is not a readable JSON object with a champions object.
class _BadInputError(Exception):
    ...


def _norm(name: str) -> str:
    """Strip to lowercase alphanumeric. Mirrors
    ``coaches.loadout_resolver._norm`` so name comparisons match the same
    fuzzy contract the resolver uses to map display names to ddragon IDs."""
    return re.sub(r"[^a-z0-9]+", "", str(name or "").lower())


_BOOTS_NORM: frozenset[str] = frozenset(_norm(n) for n in _BOOTS_DISPLAY_NAMES)


# ``(kind, items_after)`` for one build path, or None when it conforms.
def _proposed_fix(
        items: list, *, mode: str, bootsless: bool) -> tuple[str, list] | None:
    boots = [i for i, it in enumerate(items) if _norm(it) in _BOOTS_NORM]
    if mode == "arena-collapsed" or bootsless:
        kind = "BOOTSLESS_HAS_BOOTS"
        if mode == "arena-collapsed":
            kind = "ARENA_HAS_BOOTS"
        fix = kind, [it for i, it in enumerate(items) if i not in boots]
        return fix if boots else None
    # SR / ARAM non-bootsless: exactly one boots token, at items[1].
    if not boots:
        return "NO_BOOTS", list(items)  # cannot auto-add
    first = boots[0]
    # Keep only the leftmost boots; its index is unchanged by the drop.
    kept = [it for i, it in enumerate(items) if i == first or i not in boots]
    if len(kept) == 1:
        return "BOOTS_ONLY", list(items)  # no items[1] to move it to
    kind = "MULTIPLE_BOOTS" if len(boots) > 1 else None
    if first != 1:
        kept[1], kept[first] = kept[first], kept[1]
        kind = f"BOOTS_AT_INDEX_{first}"
    return None if kind is None else (kind, kept)


# ``node`` if it is a ``kind``, ``kind()`` if it is falsy, else None.
def _shaped(node: object, kind: type) -> object:
    if isinstance(node, kind):
        return node
    return None if node else kind()


# The operator-action record for a node of the wrong JSON type.
def _malformed(cname: str, mode: str, index: int | None, key: object) -> dict:
    return {
        "champion": cname, "mode": mode, "path_index": index,
        "path_key": key, "kind": "MALFORMED", "boots_positions": [],
        "items_before": None, "items_after": None,
    }


def _scan_drift(loadouts: dict) -> list[dict]:
    """Walk every champion x mode_variant x build_path. Return list of drift
    records with shape ``{champion, mode, path_index, path_key, kind,
    boots_positions, items_before, items_after}``. ``items_after`` is the
    proposed fix; ``path_index`` is the path's index in ``build_paths``.

    Drift kinds:
      ``BOOTS_AT_INDEX_N``  - boots present but NOT at items[1] (only for
                              SR/ARAM non-bootsless paths)
      ``NO_BOOTS``          - SR/ARAM non-bootsless path missing boots
      ``MULTIPLE_BOOTS``    - more than one boots token in the same path
      ``BOOTS_ONLY``        - SR/ARAM path holding nothing but boots
      ``BOOTSLESS_HAS_BOOTS`` - Yuumi/Cassiopeia path carrying boots
      ``ARENA_HAS_BOOTS``   - Arena path carrying boots (Cherry has no shop)
      ``MALFORMED``         - a champion, variants, variant, build_paths,
                              path or items node of the wrong JSON type
    """
    drift: list[dict] = []
    champs = _shaped(loadouts, dict)
    champs = _shaped(champs.get("champions"), dict) if champs else None
    for cname, node in sorted((champs or {}).items()):
        cdef = _shaped(node, dict)
        variants = None if cdef is None else _shaped(cdef.get("variants"), dict)
        if variants is None:
            drift.append(_malformed(cname, "?", None, "?"))
            continue
        for mode_var in _MODE_VARIANT_KEYS:
            v = _shaped(variants.get(mode_var), dict)
            paths = None if v is None else _shaped(v.get("build_paths"), list)
            if paths is None:
                drift.append(_malformed(cname, mode_var, None, "?"))
                continue
            for index, p in enumerate(paths):
                if not isinstance(p, dict):
                    drift.append(_malformed(cname, mode_var, index, "?"))
                    continue
                key = p.get("key", "?")
                items = _shaped(p.get("items"), list)
                if items is None:
                    drift.append(_malformed(cname, mode_var, index, key))
                    continue
                items = list(items)
                fix = _proposed_fix(
                    items, mode=mode_var, bootsless=cname in _BOOTSLESS_CHAMPS)
                if fix is None:
                    continue
                drift.append({
                    "champion": cname,
                    "mode": mode_var,
                    "path_index": index,
                    "path_key": key,
                    "kind": fix[0],
                    "boots_positions": [
                        i for i, it in enumerate(items)
                        if _norm(it) in _BOOTS_NORM
                    ],
                    "items_before": items,
                    "items_after": fix[1],
                })
    return drift


def _apply_fixes(loadouts: dict, drift: list[dict]) -> int:
    """Apply each drift record's ``items_after`` into the in-place loadouts
    dict at the record's ``path_index``, only while that path still holds
    ``items_before``. Returns count of paths mutated."""
    n = 0
    champs = loadouts["champions"]
    for rec in drift:
        if rec["kind"] in _OPERATOR_ACTION_KINDS:
            # Cannot auto-fix: do not mutate. The drift guard surfaces it for
            # operator action.
            continue
        p = champs[rec["champion"]]["variants"][rec["mode"]]["build_paths"][
            rec["path_index"]]
        if p.get("items") != rec["items_before"]:
            continue  # stale record: the path changed after the scan
        p["items"] = list(rec["items_after"])
        n += 1
    return n


# The file's bytes and parsed document; _BadInputError when it cannot be used.
def _load(path: Path) -> tuple[bytes, dict]:
    try:
        raw = path.read_bytes()
    except OSError as exc:
        msg = f"unreadable ({type(exc).__name__})"
        raise _BadInputError(msg) from exc
    try:
        doc = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError, RecursionError) as exc:
        msg = f"not UTF-8 JSON ({type(exc).__name__})"
        raise _BadInputError(msg) from exc
    if not isinstance(doc, dict) or not isinstance(doc.get("champions"), dict):
        msg = "not a JSON object holding a 'champions' object"
        raise _BadInputError(msg)
    return raw, doc


# Write ``raw`` beside ``target`` under a backup name no earlier run holds.
def _write_backup(target: Path, raw: bytes) -> Path:
    stamp = _dt.datetime.now(_dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    for n in range(1000):
        suffix = f"-{n}" if n else ""
        bak = target.with_name(f"{target.name}.bak-slice-a-{stamp}{suffix}")
        try:
            fh = bak.open("xb")
        except FileExistsError:
            continue
        try:
            with fh:
                fh.write(raw)
        except BaseException:
            bak.unlink(missing_ok=True)
            raise
        return bak
    msg = f"no free backup name for {target.name} at {stamp}"
    raise FileExistsError(msg)


def _atomic_write(target: Path, payload: dict) -> None:
    # Lazy: _ROOT is on sys.path above, so the bare CLI resolves core/ too.
    from core import polled_json

    txt = json.dumps(payload, indent=2, ensure_ascii=True)
    polled_json.atomic_write_bytes(target, (txt + "\n").encode("ascii"))


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument(
        "--dry-run", action="store_true",
        help="Scan + report; do not write the JSON or backup.",
    )
    ap.add_argument(
        "--no-backup", action="store_true",
        help="Skip the .bak-slice-a-<stamp> backup before atomic write.",
    )
    args = ap.parse_args()

    try:
        raw, loadouts = _load(_LOADOUTS)
    except _BadInputError as exc:
        sys.stderr.write(f"cannot read {_LOADOUTS.name}: {exc}\n")
        return EXIT_BAD_INPUT

    drift = _scan_drift(loadouts)
    if not drift:
        print("0 drift sites; no fixes needed.")
        return 0

    _print_summary(drift)
    if args.dry_run:
        print("dry-run: not writing.")
        return 0

    residual = drift
    if any(r["kind"] not in _OPERATOR_ACTION_KINDS for r in drift):
        if not args.no_backup:
            print(f"Backup: {_write_backup(_LOADOUTS, raw).name}")

        n = _apply_fixes(loadouts, drift)
        _atomic_write(_LOADOUTS, loadouts)
        print(f"Applied {n} fixes. Wrote {_LOADOUTS.name}.")

        # Re-scan what is on disk to confirm
        residual = _scan_drift(_load(_LOADOUTS)[1])
    if residual:
        # Surface any auto-fixable residual (the rest is operator-action drift)
        fixable = [r for r in residual if r["kind"] not in _OPERATOR_ACTION_KINDS]
        if fixable:
            print(f"WARNING: {len(fixable)} residual drift sites post-fix:")
            for r in fixable[:3]:
                print(f"  {r['champion']} {r['mode']}/{r['path_key']} {r['kind']}")
            return EXIT_RESIDUAL
        print(
            f"Residual (operator-action): {len(residual)} NO_BOOTS / BOOTS_ONLY"
            " / MALFORMED sites (cannot auto-fix; left as found)."
        )
    return 0


# Print the drift counts by mode and kind, then the first five records.
def _print_summary(drift: list[dict]) -> None:
    from collections import Counter
    by_mode = Counter(r["mode"] for r in drift)
    by_kind = Counter(r["kind"] for r in drift)
    print(f"Drift sites: {len(drift)}")
    print(f"  by mode:  {dict(by_mode)}")
    print(f"  by kind:  {dict(by_kind)}")
    print()
    # First 5 examples
    for r in drift[:5]:
        print(
            f"  {r['champion']} {r['mode']}/{r['path_key']} {r['kind']}"
        )
        print(f"    OLD: {r['items_before']}")
        print(f"    NEW: {r['items_after']}")
    if len(drift) > 5:
        print(f"  ... {len(drift) - 5} more")
    print()


if __name__ == "__main__":
    raise SystemExit(main())
