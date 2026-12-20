"""Report champion builds that name an item their mode does not sell.

Reads a build JSON file, either a refresh file ({"_meta", "champions"}) or a
canonical one (champions at the top level), and checks every entry against the
DDragon item table in data/meta/ddragon_items.json.

Usage:
    python scripts/validate_build_data.py <path_to_json> [--mode sr|aram|arena|mayhem]

Without --mode the mode is read from the file's _meta.scope, then from the file
name.

Exit codes:
  0  every champion entry was checked and is clean
  1  at least one entry names an item from another mode
  2  no verdict: bad arguments, an unreadable file or item table, an unknown
     mode, or an entry with no build to check
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Iterator

ROOT = Path(__file__).resolve().parent.parent
ITEMS = ROOT / "data" / "meta" / "ddragon_items.json"

# DDragon map id of each mode's shop. One item name can have several ids, one
# per shop (Sundered Sky is 6610 on 11 / 12 and 226610 on 30), so a name
# belongs to a mode when ANY of its ids is on that map.
MODE_MAP = {"sr": "11", "aram": "12", "mayhem": "12", "arena": "30"}

# DDragon flags these Arena mirror ids (663193 Gargoyle Stoneplate) as map 11,
# but the SR shop does not sell them.
MISLABELLED_IDS = re.compile(r"66\d{4}")

# Items that Arena sells under another name; either name is right in any mode
# that sells one of them.
ARENA_NAMES = (
    ("Liandry's Torment", "Liandry's Anguish"),
    ("Navori Flickerblade", "Navori Flickerblades"),
)

# What the map flags alone do not say, as {label: (modes, names)}.
EXTRA_RULES = {
    # Augments, not items, so DDragon does not list them.
    "ARENA-AUGMENT": (("sr", "aram", "mayhem"), ("Mystic Punch",)),
    "ARENA/MAYHEM-AUGMENT": (("sr", "aram"), ("Goliath",)),
    # Sold on map 12, but only in Mayhem.
    "MAYHEM-ONLY": (("aram",), ("Rite of Ruin",)),
    # Out of the SR / ARAM shop since 26.9. The flags still list 6701 and 3002
    # there, and nothing marks them as gone.
    "SR-REMOVED": (("sr", "aram"), ("Opportunity", "Trailblazer", "Trailblade", "Galeforce")),
}

# An entry counts as checked only when one of these lists names an item.
BUILD_FIELDS = ("core_items", "full_build", "ideal_core_priority")

# Provenance and commentary, which may name an item in order to rule it out, and
# the augment list, whose names overlap items (The Brutalizer is both). Fields
# that start with "_" are skipped as well.
SKIP_FIELDS = frozenset({
    "build_note", "kit_notes", "aram_specific", "arena_meta", "build_changing_augments"})


class NoVerdictError(Exception):
    """The input cannot be judged; the message says why."""


def _fold(text: str) -> str:
    return text.replace("\u2019", "'").strip().casefold()


# json.loads keeps only the last of two equal keys, which would hide an entry.
def _unique_keys(pairs: list[tuple[str, object]]) -> dict:
    out = dict(pairs)
    if len(out) != len(pairs):
        twice = sorted({key for i, (key, _) in enumerate(pairs) if key in dict(pairs[:i])})
        raise ValueError(f"duplicate keys {twice}")
    return out


def _read_object(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=_unique_keys)
    except (OSError, ValueError, RecursionError) as exc:
        raise NoVerdictError(f"cannot read {path}: {exc}") from exc
    if not isinstance(data, dict):
        raise NoVerdictError(f"cannot read {path}: not a JSON object")
    return data


def _mode_in(text: str) -> str | None:
    """Return the one mode that `text` names as a word, if there is exactly one."""
    words = re.sub(r"[\W_]+", " ", text.lower())
    words = set(re.sub(r"\bnot \w+", " ", words).split())
    if "mayhem" in words:
        words.discard("aram")  # "ARAM Mayhem" is one mode
    if words & {"summoner", "summoners"}:
        words.add("sr")
    found = words & MODE_MAP.keys()
    return found.pop() if len(found) == 1 else None


def detect_mode(data: dict, path: Path) -> str | None:
    """Return the mode named by _meta.scope, else by the file name, else None."""
    meta = data.get("_meta")
    scope = meta.get("scope") if isinstance(meta, dict) else None
    return (_mode_in(scope) if isinstance(scope, str) else None) or _mode_in(path.stem)


def load_item_maps(path: Path) -> dict[str, tuple[str, set[str]]]:
    """Return {folded name: (name, map ids)} over every id that has a map."""
    table = _read_object(path).get("data")
    out: dict[str, tuple[str, set[str]]] = {}
    for item_id, row in table.items() if isinstance(table, dict) else ():
        name = row.get("name") if isinstance(row, dict) else None
        maps = row.get("maps") if isinstance(row, dict) else None
        if not isinstance(name, str) or not name.strip() or "<" in name or MISLABELLED_IDS.fullmatch(item_id):
            continue
        on = {m for m, sold in maps.items() if sold} if isinstance(maps, dict) else set()
        if on:
            out.setdefault(_fold(name), (name.strip(), set()))[1].update(on)
    for pair in ARENA_NAMES:
        rows = [out[_fold(name)][1] for name in pair if _fold(name) in out]
        for maps in rows:
            maps.update(*rows)
    missing = set(MODE_MAP.values()) - {m for _, maps in out.values() for m in maps}
    if missing:
        raise NoVerdictError(f"{path} lists no item for map {', '.join(sorted(missing))}")
    return out


def forbidden_items(mode: str, item_maps: dict[str, tuple[str, set[str]]]) -> dict[str, tuple[str, str]]:
    """Return {folded name: (name, label)} for the items `mode` does not sell."""
    out = {
        key: (name, "WRONG-SHOP")
        for key, (name, maps) in item_maps.items()
        if MODE_MAP[mode] not in maps
    }
    for label, (modes, names) in EXTRA_RULES.items():
        if mode in modes:
            out.update({_fold(name): (name, label) for name in names})
    return out


# (field path, text) for every checked string under `value`.
def _strings(value: object, where: str = "") -> Iterator[tuple[str, str]]:
    if isinstance(value, str):
        yield where, value
    elif isinstance(value, list):
        for i, item in enumerate(value):
            yield from _strings(item, f"{where}[{i}]")
    elif isinstance(value, dict):
        for key, item in value.items():
            if key not in SKIP_FIELDS and not key.startswith("_"):
                yield from _strings(item, f"{where}.{key}" if where else key)


def _prose_patterns(forbid: dict[str, tuple[str, str]]) -> list[re.Pattern[str]]:
    """Return patterns that find a forbidden name inside a sentence.

    A one-word name is too common a word to trust there ("Ionian Boots of
    Lucidity" is not Boots), so only those of EXTRA_RULES are looked for, and
    with their capital: "an opportunity" is not Opportunity.
    """
    groups = (
        (sorted(name for name, _ in forbid.values() if " " in name), re.IGNORECASE),
        (sorted(name for name, label in forbid.values()
                if " " not in name and label in EXTRA_RULES), 0),
    )
    return [
        re.compile(rf"(?<!\w)(?:{'|'.join(map(re.escape, group))})(?!\w)", flags)
        for group, flags in groups
        if group
    ]


def find_in_entry(entry: dict, forbid: dict[str, tuple[str, str]],
                  patterns: list[re.Pattern[str]]) -> dict[str, list[str]]:
    """Return {folded item name: field paths} for the forbidden items in `entry`."""
    hits: dict[str, list[str]] = {}
    for where, raw in _strings(entry):
        text = raw.replace("\u2019", "'")
        found = {_fold(match) for pattern in patterns for match in pattern.findall(text)}
        whole = _fold(text.split(" (")[0])  # "Goliath (9.6% pick)"
        if whole in forbid:
            found.add(whole)
        for key in found:
            hits.setdefault(key, []).append(where)
    return hits


def _has_build(entry: object) -> bool:
    return isinstance(entry, dict) and any(
        isinstance(entry.get(field), list)
        and any(isinstance(item, str) and item.strip() for item in entry[field])
        for field in BUILD_FIELDS
    )


def validate(path: Path, mode: str | None) -> int:
    """Print the findings for one build file and return the exit code."""
    data = _read_object(path)
    mode = mode or detect_mode(data, path)
    if mode is None:
        raise NoVerdictError("could not detect mode; specify --mode")
    champs = data["champions"] if "champions" in data else {
        name: entry for name, entry in data.items() if not name.startswith("_")}
    if not isinstance(champs, dict) or not champs:
        raise NoVerdictError(f"{path} holds no champion entries")
    forbid = forbidden_items(mode, load_item_maps(ITEMS))
    patterns = _prose_patterns(forbid)

    print(f"== validating {ascii(path.name)[1:-1]} (mode={mode}, {len(champs)} champs) ==")
    violations = unchecked = 0
    for champ, entry in champs.items():
        if not _has_build(entry):
            print(f"  [NO-BUILD] {champ!a}: not checked, no item list")
            unchecked += 1
        if not isinstance(entry, dict):
            continue
        for key, where in sorted(find_in_entry(entry, forbid, patterns).items()):
            name, label = forbid[key]
            print(f"  [{label}] {champ!a}: {name!r} in {where!a}")
            violations += 1

    if unchecked:
        print(f"\n{unchecked} of {len(champs)} entries not checked")
    if violations:
        print(f"\n{violations} violation(s) - fix before merging into canonical build files")
        return 1
    if unchecked:
        return 2
    print("  OK - clean - no cross-mode contamination")
    return 0


def main(argv: list[str] | None = None) -> int:
    """Run the command line and return the exit code."""
    parser = argparse.ArgumentParser(description="Find items from the wrong mode in a build file.")
    parser.add_argument("path", type=Path, help="the build JSON file")
    parser.add_argument("--mode", type=str.lower, choices=sorted(MODE_MAP),
                        help="default: from _meta.scope, then the file name")
    args = parser.parse_args(argv)
    try:
        return validate(args.path, args.mode)
    except NoVerdictError as exc:
        print(f"no verdict: {ascii(str(exc))[1:-1]}")
        return 2


if __name__ == "__main__":
    sys.exit(main())
