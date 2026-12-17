"""Item Ability-Haste registry drift-check (DDragon truth vs engine pin).

The engine's `_item_ability_haste._ITEM_ABILITY_HASTE` is hand-pinned (221
items) and has no committed regen tool. This probe re-derives the AH dict
from the live DDragon item.json (the current patch, resolved from
current.txt) using the documented parse (`<attention>N</attention> Ability
Haste` inside the leading `<stats>` block) and diffs it against the engine
pin, so drift surfaces as a concrete add/remove/change list.

Coverage is classified, never silently skipped. Every AH line in a `<stats>`
block lands in exactly one bucket:

  * buyable        - `<attention>N</attention> Ability Haste` on a non-Ornn
                     item; this is the set diffed against the pin.
  * ornn_excluded  - an Ornn masterwork (any `<ornnBonus>` tag in its
                     description, the same marker as
                     agents/daemon_slayer/rank.py `_is_ornn_masterwork`),
                     whose AH usually sits in `<ornnBonus>N</ornnBonus>`.
                     Masterworks are never purchasable, are excluded from
                     recommendations, and must NOT gain registry rows; they
                     are reported as EXCLUDED BY DESIGN. (The pre-fix parse
                     matched `<attention>` only, so these were invisible and
                     the IN SYNC verdict was blind to them.)
  * unparsed       - an AH line neither arm understands (a new tag shape);
                     this FAILS the check so a future format cannot hide.

Read-only. Exit 0 = in sync, exit 1 = drift or unparsed AH lines (prints the
diff), exit 2 = the input could not be read (no current.txt or a patch string
that is not a dotted version, a missing / unreadable / non-UTF-8 / non-JSON
catalog, or a catalog without a `data` object). An input error never exits 1,
so a broken catalog cannot be read as a registry drift (s144 true-audit).

A malformed row (not an object, or a description that is not a string), a
malformed AH number, and a block whose AH lines are not exactly ONE line the
arm parses (a second or qualified "Ultimate Ability Haste" line) are all
UNPARSED, never a crash and never a silently dropped line.

    python ops/audit/item_ah_drift_check.py [<ddragon item.json path>]
"""

from __future__ import annotations

import json
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
_CURRENT_TXT = ROOT / "data" / "daemon_slayer" / "current.txt"
_PATCH_RE = re.compile(r"[0-9]+(?:\.[0-9]+)+")


class CatalogError(ValueError):
    """The DDragon input could not be read as a catalog (main exits 2)."""


def _default_item_json() -> Path:
    """The live-patch DDragon item.json, resolved from current.txt.

    Previously hardcoded to 16.12.1 - a blind default that false-reported
    IN SYNC because it never tracked the live patch, so the 226692 Eclipse
    Arena-mirror drift (introduced 16.13.1) went uncaught until the 16.14.1
    refresh audit. Resolving current.txt keeps the no-arg guard honest.

    The patch string must be a dotted version: an empty current.txt resolved
    to `ddragon/item.json` and a `..` segment walked out of the catalog tree,
    so anything else raises CatalogError (s144 true-audit). The read is
    utf-8-sig: a BOM'd pointer kept U+FEFF through strip() and a good patch
    exited 2 (S144-Q-489).
    """
    try:
        patch = _CURRENT_TXT.read_text(encoding="utf-8-sig").strip()
    except (OSError, UnicodeDecodeError) as exc:
        raise CatalogError(f"cannot read {_CURRENT_TXT.name}: {exc}") from exc
    if not _PATCH_RE.fullmatch(patch):
        raise CatalogError(f"{_CURRENT_TXT.name} holds no dotted patch version: {patch!r}")
    return ROOT / "data" / "meta_build" / "ddragon" / patch / "item.json"


_STATS_BLOCK = re.compile(r"<stats>(.*?)</stats>", re.DOTALL)
_NUM = r"([0-9]+(?:\.[0-9]+)?)"
_AH = re.compile(rf"<attention>{_NUM}</attention>\s*Ability Haste")
_AH_ORNN = re.compile(rf"<(?:ornnBonus|attention)>{_NUM}</(?:ornnBonus|attention)>\s*Ability Haste")
_AH_ANY = re.compile(r"Ability Haste")
_ORNN_MARKER = "<ornnBonus>"


@dataclass
class AhClassification:
    buyable: dict[str, float] = field(default_factory=dict)
    ornn_excluded: dict[str, float] = field(default_factory=dict)
    unparsed: list[str] = field(default_factory=list)


def _id_key(iid: str) -> tuple[int, int, str]:
    """Numeric ids in numeric order, then any non-numeric id by text (never a crash)."""
    return (0, int(iid), iid) if iid.isascii() and iid.isdigit() else (1, 0, iid)


def _read_catalog(item_json: Path) -> dict:
    """Read and parse the catalog ONCE; any unreadable shape is a CatalogError."""
    try:
        blob = json.loads(item_json.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise CatalogError(f"cannot read DDragon item.json {item_json}: {exc}") from exc
    if not isinstance(blob, dict) or not isinstance(blob.get("data"), dict):
        raise CatalogError(f"DDragon item.json {item_json} has no `data` object")
    return blob


def _classify_blob(blob: dict) -> AhClassification:
    out = AhClassification()
    for raw_iid, it in blob["data"].items():
        iid = str(raw_iid)
        if not isinstance(it, dict):
            out.unparsed.append(iid)
            continue
        desc = it.get("description")
        if desc is None:
            continue
        if not isinstance(desc, str):
            out.unparsed.append(iid)
            continue
        m = _STATS_BLOCK.search(desc)
        if not m:
            continue
        block = m.group(1)
        lines = len(_AH_ANY.findall(block))
        if not lines:
            continue
        is_ornn = _ORNN_MARKER in desc
        hits = (_AH_ORNN if is_ornn else _AH).findall(block)
        # One AH line in the block bounds the arm to at most one hit.
        if lines == 1 and hits:
            (out.ornn_excluded if is_ornn else out.buyable)[iid] = float(hits[0])
        else:
            out.unparsed.append(iid)
    out.unparsed.sort(key=_id_key)
    return out


def classify_ddragon(item_json: Path) -> AhClassification:
    """Bucket every AH-bearing <stats> block: buyable / ornn_excluded / unparsed.

    Raises CatalogError when the file is not a readable catalog.
    """
    return _classify_blob(_read_catalog(item_json))


def derive_from_ddragon(item_json: Path) -> dict[str, float]:
    """Flat AH of every BUYABLE (non-Ornn) item - the set the pin is diffed against."""
    return classify_ddragon(item_json).buyable


def _load_pin() -> dict[str, float]:
    engine_dir = str(ROOT / "agents" / "daemon_slayer")
    if engine_dir not in sys.path:
        sys.path.insert(0, engine_dir)
    from _item_ability_haste import _ITEM_ABILITY_HASTE  # type: ignore[import]

    return dict(_ITEM_ABILITY_HASTE)


def _name(row: object) -> str:
    name = row.get("name", "?") if isinstance(row, dict) else "?"
    return name if isinstance(name, str) else str(name)


def main() -> int:
    try:
        item_json = Path(sys.argv[1]) if len(sys.argv) > 1 else _default_item_json()
        if not item_json.exists():
            print(f"NO DDragon item.json at {item_json}", file=sys.stderr)
            return 2
        blob = _read_catalog(item_json)
    except CatalogError as exc:
        print(f"INPUT ERROR: {exc}", file=sys.stderr)
        return 2

    pinned = _load_pin()
    cls = _classify_blob(blob)
    derived = cls.buyable
    names = {str(k): _name(v) for k, v in blob["data"].items()}

    pinned_ids = set(pinned)
    derived_ids = set(derived)

    added = sorted(derived_ids - pinned_ids, key=_id_key)      # in DDragon, not in pin
    removed = sorted(pinned_ids - derived_ids, key=_id_key)     # in pin, not in DDragon
    changed = sorted(
        (i for i in pinned_ids & derived_ids if pinned[i] != derived[i]), key=_id_key
    )

    print(f"DDragon {blob.get('version')}: {len(derived)} buyable AH items "
          f"| engine pin: {len(pinned)} items "
          f"| Ornn masterwork AH items excluded by design: {len(cls.ornn_excluded)} "
          f"| unparsed AH lines: {len(cls.unparsed)}")
    print(f"added={len(added)} removed={len(removed)} changed={len(changed)}")

    if added:
        print("\n-- ADDED (DDragon has AH, engine pin missing) --")
        for i in added:
            print(f"  {i:>7} {names.get(i,'?'):32} DDragon={derived[i]}")
    if removed:
        print("\n-- REMOVED (engine pin has AH, DDragon dropped) --")
        for i in removed:
            print(f"  {i:>7} {names.get(i,'?'):32} pin={pinned[i]}")
    if changed:
        print("\n-- CHANGED (value drift) --")
        for i in changed:
            print(f"  {i:>7} {names.get(i,'?'):32} pin={pinned[i]} -> DDragon={derived[i]}")
    if cls.ornn_excluded:
        print("\n-- EXCLUDED BY DESIGN (Ornn masterwork, never purchasable; no registry row) --")
        for i in sorted(cls.ornn_excluded, key=_id_key):
            print(f"  {i:>7} {names.get(i,'?'):32} DDragon={cls.ornn_excluded[i]}")
    if cls.unparsed:
        print("\n-- UNPARSED (Ability Haste line neither arm understands) --")
        for i in cls.unparsed:
            print(f"  {i:>7} {names.get(i,'?')}")

    drift = bool(added or removed or changed or cls.unparsed)
    print("\nRESULT:", "DRIFT" if drift else "IN SYNC",
          f"({len(derived_ids & pinned_ids)}/{len(pinned)} buyable, "
          f"{len(cls.ornn_excluded)} Ornn excluded by design)")
    return 1 if drift else 0


if __name__ == "__main__":
    raise SystemExit(main())
