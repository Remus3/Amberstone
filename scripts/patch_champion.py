"""Patch aram_champion_builds.json one champion at a time from modular patch files.

scripts/patch_champion.py - Modular champion data patcher for aram_champion_builds.json

Usage (subcommands, from the repo root; patch files live in data/meta_build/patches/):
    python scripts/patch_champion.py list                    # show all champions + tiers
    python scripts/patch_champion.py show Lucian             # show one champion's data
    python scripts/patch_champion.py apply <patch.json>      # apply a champion patch file
    python scripts/patch_champion.py validate                # check all builds for issues
    python scripts/patch_champion.py apply-all <patch dir>   # apply all patch files in dir
    (apply / apply-all take --force)

Exit codes: 0 success; 1 a refusal (unreadable or malformed builds or patch
file, a metadata-key champion, a validation failure without --force, an
absent champion for `show`, any issue found by `validate`, any patch file
skipped by `apply-all`, a value that is not strict JSON text - NaN / inf,
a lone surrogate - or a file nested too deeply to parse), always as one
log line, never a traceback; 2 no subcommand (help printed).

Patch file format (for example data/meta_build/patches/Lucian.json):
{
  "champion": "Lucian",
  "aram_tier": "A",
  "build_note": "...",
  "core_items": ["Trinity Force", "Galeforce", "Navori Flickerblades"],
  "full_build":  ["Berserker's Greaves", "Trinity Force", ...],
  "vs_tanks":   "...",
  "vs_healing": "...",
  "vs_burst":   "..."
}

A patch is MERGED into the existing entry (patch fields override) and the
merged entry is what gets validated, so a patch carrying only a build_note
is judged on the full_build it keeps. Keys starting with an underscore are
file metadata (`_note`, `_tiers`, `_refresh_metadata`, ...) and are never
patched. The champion name is stripped of surrounding whitespace.
"""
import argparse
import json
import logging
import sys
from pathlib import Path

ROOT = Path(__file__).parent.parent
# Run as `python scripts/patch_champion.py`, sys.path[0] is scripts/; the repo
# root makes `core` importable (same as data_pipeline.py and tft_patch_delta.py).
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.polled_json import atomic_write_bytes  # noqa: E402

BUILDS_FILE = ROOT / "data" / "meta_build" / "aram_champion_builds.json"

# No logging.basicConfig here: importing the module must not configure the
# root logger (S144-T-1512). The CLI entry point at the bottom does it.
log = logging.getLogger("patch_champion")

# Items that must never appear in full_build (components)
BANNED_COMPONENTS = {
    "Dagger", "Long Sword", "Pickaxe", "B.F. Sword", "Amp Tome",
    "Brawler's Gloves", "Cloak of Agility", "Blasting Wand",
    "Null-Magic Mantle", "Chain Vest", "Cloth Armor", "Ruby Crystal",
    "Sapphire Crystal", "Needlessly Large Rod", "Fiendish Codex",
    "Vampiric Scepter", "Aether Wisp", "Recurve Bow", "Noonquiver",
    "Caulfield's Warhammer",
}

# Items that are mutually exclusive
MUTEX_PAIRS = [
    ("Lord Dominik's Regards", "Mortal Reminder"),
    ("Kraken Slayer", "Lord Dominik's Regards"),  # soft conflict - both anti-tank
]

# Crit items (Season 16)
CRIT_ITEMS = {
    "Infinity Edge": 25, "Rapid Firecannon": 25, "The Collector": 25,
    "Immortal Shieldbow": 25, "Galeforce": 20, "Hexoptics C44": 25,
    "Navori Flickerblades": 25, "Navori Quickblades": 20,
    "Phantom Dancer": 25, "Stormrazor": 25, "Essence Reaver": 25,
    "Yun Tal Wildarrows": 0,  # Season 16: now AS-focused, 0% crit
}

IE_ACTIVATION_THRESHOLD = 60  # IE passive needs 60%+ crit (excluding IE itself)

# The tiers `list` prints first, in this order; an entry without a tier
# reads "?". Any other tier value is an issue for `validate` and is still
# listed by `list`, after these (S144-T-1503 / S144-T-1505).
VALID_TIERS = ("S", "A", "B", "C", "D")
_LIST_ORDER = (*VALID_TIERS, "?")


# Deepest array / object nesting a builds or patch file may hold (the
# top-level object is level 1; the real builds file measured 6 on
# 2026-11-14). json.loads parses far deeper than json.dumps / repr can
# re-encode, so a file read at depth ~10k-16k would raise RecursionError
# at the save or `show` instead of here; the cap refuses it at the read.
MAX_NESTING = 64


class RefusedError(Exception):
    """A one-line refusal: main() logs the message and returns 1."""


def _nesting_depth(value) -> int:
    """Return the array / object nesting depth of ``value``, iteratively."""
    deepest = 0
    stack = [(value, 1)]
    while stack:
        node, depth = stack.pop()
        if isinstance(node, dict):
            children = node.values()
        elif isinstance(node, list):
            children = node
        else:
            continue
        deepest = max(deepest, depth)
        if deepest > MAX_NESTING:
            return deepest
        stack.extend((child, depth + 1) for child in children)
    return deepest


def _read_json(path: Path, what: str):
    """Read ``path`` as UTF-8 JSON, or raise RefusedError with one line."""
    try:
        raw = path.read_bytes()
    except (OSError, ValueError) as exc:  # ValueError: a NUL in the path
        raise RefusedError(
            f"{what} not readable: {str(path)!r} ({getattr(exc, 'strerror', None) or exc})"
        ) from None
    try:
        data = json.loads(raw.decode("utf-8"))
    except ValueError as exc:  # JSONDecodeError and UnicodeDecodeError
        raise RefusedError(f"{what} is not valid UTF-8 JSON: {path.name} ({exc})") from None
    except RecursionError:  # a pathologically deep array / object nest
        raise RefusedError(f"{what} is nested too deeply to read: {path.name}") from None
    if _nesting_depth(data) > MAX_NESTING:
        raise RefusedError(
            f"{what} is nested deeper than {MAX_NESTING} levels: {path.name}")
    return data


def load_builds() -> dict:
    """Return the builds file as a dict, or raise RefusedError (S144-T-1510)."""
    data = _read_json(BUILDS_FILE, "Builds file")
    if not isinstance(data, dict):
        raise RefusedError(
            f"Builds file must hold a JSON object, got {type(data).__name__}: "
            f"{BUILDS_FILE.name}")
    return data


def save_builds(builds: dict) -> None:
    # Bytes, not write_text: on Windows write_text turns LF into CRLF and this
    # is a TRACKED file (RM-441). RM-1127: the coaches read it in-process
    # while RC is up, so the swap goes through core.polled_json (per-writer
    # scratch, fsync, WinError 5 retry, no scratch left on a failed rename).
    # allow_nan=False: a NaN / inf (a patch's NaN, -Infinity or 1e400) raises
    # ValueError here instead of writing a bare token strict JSON readers
    # reject; a lone surrogate raises UnicodeEncodeError (also a ValueError)
    # at the encode. Either way nothing is written.
    atomic_write_bytes(
        BUILDS_FILE,
        json.dumps(builds, indent=2, ensure_ascii=False,
                   allow_nan=False).encode("utf-8"))


def validate_build(champion: str, data) -> list[str]:
    """Return list of issues found in a champion's build data.

    Never raises on a malformed entry: a non-object entry, a non-list
    full_build and a non-string item are issues, not exceptions, and a str
    full_build is never read character by character (S144-T-1503). A
    repeated item is an issue and counts once toward crit (S144-T-1504).
    """
    if not isinstance(data, dict):
        return ["entry is not an object"]
    issues = []

    if data.get("aram_tier") is not None and not (
            isinstance(data["aram_tier"], str) and data["aram_tier"] in VALID_TIERS):
        issues.append(f"Unknown aram_tier: {data['aram_tier']!r}")

    fb = data.get("full_build", [])
    if not isinstance(fb, list):
        issues.append("full_build is not a list")
        return issues

    items: list[str] = []
    duplicates: list[str] = []
    for item in fb:
        if not isinstance(item, str):
            issues.append(f"Non-string item in full_build: {item!r}")
        elif item in items:
            if item not in duplicates:
                duplicates.append(item)
        else:
            items.append(item)
    issues.extend(f"Duplicate item in full_build: {item!r}" for item in duplicates)

    # Check for components
    for item in items:
        if item in BANNED_COMPONENTS:
            issues.append(f"Component in full_build: {item!r}")

    # Check mutex pairs
    for a, b in MUTEX_PAIRS:
        if any(a in i for i in items) and any(b in i for i in items):
            issues.append(f"Mutex conflict: {a!r} and {b!r} both in full_build")

    # Check IE crit threshold (each distinct item counted once)
    if any("Infinity Edge" in i for i in items):
        crit_without_ie = sum(
            CRIT_ITEMS.get(i, 0) for i in items if "Infinity Edge" not in i
        )
        if crit_without_ie < IE_ACTIVATION_THRESHOLD:
            issues.append(
                f"IE without sufficient crit: only {crit_without_ie}% "
                f"(need {IE_ACTIVATION_THRESHOLD}% excluding IE)"
            )

    # Warn about empty full_build
    if not fb:
        issues.append("full_build is empty")

    return issues


def _tier_key(value) -> str:
    """The `list` bucket for an aram_tier value: "?" when absent."""
    if value is None:
        return "?"
    return value if isinstance(value, str) else repr(value)


def cmd_list(args) -> int:
    builds = load_builds()
    tiers: dict[str, list[str]] = {}
    for k, v in builds.items():
        if k.startswith("_") or not isinstance(v, dict):
            continue
        tiers.setdefault(_tier_key(v.get("aram_tier")), []).append(k)
    # Known tiers first, then every other bucket so no champion vanishes.
    order = [t for t in _LIST_ORDER if t in tiers]
    order += sorted(t for t in tiers if t not in _LIST_ORDER)
    for tier in order:
        log.info("%s: %s", tier, ", ".join(sorted(tiers[tier])))
    return 0


def cmd_show(args) -> int:
    builds = load_builds()
    champ = args.champion
    if champ not in builds:
        log.error("Champion %r not found", champ)
        return 1
    data = builds[champ]
    log.info(json.dumps({champ: data}, indent=2, ensure_ascii=False))
    issues = validate_build(champ, data)
    if issues:
        log.warning("Issues found:")
        for issue in issues:
            log.warning("  - %s", issue)
    return 0


def cmd_validate(args) -> int:
    builds = load_builds()
    total_issues = 0
    for champ, data in builds.items():
        # Underscore keys are metadata; a non-object CHAMPION entry is
        # reported ("entry is not an object"), never skipped silently.
        if champ.startswith("_"):
            continue
        issues = validate_build(champ, data)
        if issues:
            log.warning("%s:", champ)
            for issue in issues:
                log.warning("  - %s", issue)
            total_issues += len(issues)
    if total_issues == 0:
        log.info("All builds validated - no issues found")
        return 0
    log.warning("Total issues: %d", total_issues)
    return 1


def _load_patch(path: Path) -> tuple[str, dict]:
    """Return (champion, fields to merge) from a patch file, or raise RefusedError.

    S144-T-1506 / S144-T-1507: the body must be a JSON object whose
    "champion" is a non-empty string; the name is stripped, and a name
    starting with an underscore (a metadata key) is refused.
    """
    patch = _read_json(path, "Patch file")
    if not isinstance(patch, dict):
        raise RefusedError(f"Patch file must hold a JSON object: {path.name}")
    champ = patch.get("champion")
    if not isinstance(champ, str) or not champ.strip():
        raise RefusedError(
            f"Patch file must have a non-empty string 'champion' field: {path.name}")
    champ = champ.strip()
    if champ.startswith("_"):
        raise RefusedError(f"Refusing to patch metadata key {champ!r}: {path.name}")
    try:
        champ.encode("utf-8")
    except UnicodeEncodeError:  # a lone surrogate from a \ud800 escape
        raise RefusedError(
            f"Patch file 'champion' is not encodable text: {path.name}") from None
    return champ, {k: v for k, v in patch.items() if k != "champion"}


def _apply_one(path: Path, force: bool) -> int:
    champ, patch_data = _load_patch(path)
    builds = load_builds()
    existing = builds.get(champ, {})
    if not isinstance(existing, dict):
        raise RefusedError(
            f"Existing entry for {champ!r} is not an object; fix it by hand first")

    # Merge patch into existing (patch fields override), then validate the
    # MERGED entry - the one that will be written (S144-T-1508).
    merged = {**existing, **patch_data}
    issues = validate_build(champ, merged)
    if issues and not force:
        log.error("Validation failed for %s - use --force to override:", champ)
        for issue in issues:
            log.error("  - %s", issue)
        return 1

    is_new = champ not in builds
    builds[champ] = merged
    # The patch's top level becomes level 2 of the builds file, so a patch
    # at the cap would leave a file this tool refuses to read back.
    if _nesting_depth(builds) > MAX_NESTING:
        raise RefusedError(
            f"Patch for {champ!r} would nest the builds file deeper than "
            f"{MAX_NESTING} levels")
    try:
        save_builds(builds)
    except OSError as exc:
        raise RefusedError(
            f"Could not write {BUILDS_FILE.name}: {exc.strerror or exc}") from None
    except ValueError as exc:  # NaN / inf or a lone surrogate (see save_builds)
        raise RefusedError(
            f"Refusing to write {BUILDS_FILE.name} for {champ!r}: a value is not "
            f"strict JSON text ({exc})") from None
    if is_new:
        log.info("Added new champion %r", champ)
    log.info("Applied patch for %s", champ)
    if issues:
        log.warning("Applied with warnings:")
        for issue in issues:
            log.warning("  - %s", issue)
    return 0


def cmd_apply(args) -> int:
    return _apply_one(Path(args.file), bool(getattr(args, "force", False)))


def cmd_apply_all(args) -> int:
    """Apply every *.json in the directory; one bad file never stops the rest.

    S144-T-1509: each file's refusal is logged and the run continues; the
    exit is 1 when any file was skipped.
    """
    patch_dir = Path(args.directory)
    if not patch_dir.is_dir():
        log.error("Not a directory: %s", patch_dir)
        return 1

    patch_files = sorted(patch_dir.glob("*.json"))
    if not patch_files:
        log.warning("No .json files found in %s", patch_dir)
        return 0

    force = bool(getattr(args, "force", False))
    skipped: list[str] = []
    for pf in patch_files:
        try:
            rc = _apply_one(pf, force)
        except RefusedError as exc:
            log.error("%s", exc)
            rc = 1
        if rc:
            log.error("Skipped %s due to errors", pf.name)
            skipped.append(pf.name)
    if skipped:
        log.error("%d of %d patch files skipped: %s",
                  len(skipped), len(patch_files), ", ".join(skipped))
        return 1
    return 0


_COMMANDS = {
    "list": cmd_list,
    "show": cmd_show,
    "validate": cmd_validate,
    "apply": cmd_apply,
    "apply-all": cmd_apply_all,
}


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Champion build patcher")
    sub = parser.add_subparsers(dest="cmd")

    sub.add_parser("list", help="List all champions by tier")

    p_show = sub.add_parser("show", help="Show one champion's data")
    p_show.add_argument("champion")

    sub.add_parser("validate", help="Validate all builds")

    p_apply = sub.add_parser("apply", help="Apply a champion patch file")
    p_apply.add_argument("file")
    p_apply.add_argument("--force", action="store_true")

    p_all = sub.add_parser("apply-all", help="Apply all patches in a directory")
    p_all.add_argument("directory")
    p_all.add_argument("--force", action="store_true")
    return parser


def main(argv=None) -> int:
    """Run one subcommand and return its exit code (see the module docstring)."""
    parser = _build_parser()
    args = parser.parse_args(argv)
    handler = _COMMANDS.get(args.cmd)
    if handler is None:
        parser.print_help()
        return 2
    try:
        return handler(args)
    except RefusedError as exc:
        log.error("%s", exc)
        return 1


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    sys.exit(main())
