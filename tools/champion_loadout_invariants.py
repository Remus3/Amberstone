"""Shared invariants for the champion-loadout data pipeline.

tools/champion_loadout_invariants.py

Item s8 (2026-06-10) - shared invariants for the champion-loadout data
pipeline. Single source for two operator-set rules that every producer
(tools/champion_loadout_autogen.py, tools/champion_loadout_align.py,
tools/champion_loadout_cleanup_pollution_item213.py, the item-s8 sweep)
and the guard test (tests/test_loadout_sweep_guard_item_s8.py) must
agree on:

1. LENGTH RULE (operator directive, verbatim intent): "it should always
   be 7 items in the builds for SR and 6 items in the builds for aram &
   arena". The canonical count lives in the build_paths[].items display
   name lists of data/champion_loadouts.json (the variant-level items
   field mirrors the primary path); item_ids are derived at serve time
   by coaches.loadout_resolver._resolve_item_ids. SR's 7 = 6 legendaries
   + boots at index 1; ARAM's 6 = 5 legendaries + boots at index 1;
   Arena's 6 = 6 legendaries, no boots (Arena has no shop boots).

2. AXIS RULES - per-archetype off-class pollution, driven by item CLASS
   facts read from data/daemon_slayer/<patch>/items.json (stats + tags +
   the "Heal and Shield Power" description stat), never by hand item
   lists where avoidable. A row is STRIPPED only when the off-class call
   is unambiguous; ambiguous candidates are REPORTED untouched, because
   the variant-key token mapping ("poke"/"burst" -> mage) routinely
   labels coherent AD builds as "mage" (Ashe lethal-poke, Riven burst) -
   stripping those would destroy legitimate builds.

Calibrated against the live data 2026-06-10:
  - carry axis: the item-208 range gate (>= 350) over the now-5-item
    CARRY_RANGED_OFFCLASS_ITEM_NAMES set (Divine Sunderer joined the
    original four - 7 arena rows: Jhin / Jinx / Nami / Seraphine /
    Twisted Fate / Ziggs / Zilean).
  - mage/enchanter axis: pure marksman-class offense (any crit chance,
    or flat AD with no AP and no HP) is stripped only from AP-MAJORITY
    rows (>= 2 pure-AP items and strictly more pure-AP than pure-AD
    items) - that is what separates Miss Fortune's real AP row carrying
    a stray Lord Dominik's from Ashe's mislabeled lethality row.
    Marksman-tagged champions are exempt on ENCHANTER rows (fasting
    Senna legitimately mixes heal-shield + crit).
  - tank axis: crit-chance items with no HP/armor/MR (Arena's Force Of
    Entropy is crit + 900 HP by design and stays).
  - assassin axis: heal/shield-power items (fact = the "Heal and Shield
    Power" stat line) never belong on assassin rows.
  - enchanter axis: pure stat-stick tank items (HP/armor/MR with no AP,
    no AD, no heal-shield power, no Aura/Active utility) never belong on
    enchanter rows - Knight's Vow / Locket carry Aura+Active and are
    exempt by fact, not by name.
"""
from __future__ import annotations

import json
import math
from pathlib import Path
from typing import NamedTuple

from core.ds_patch_resolver import fallback_patch, is_patch_name

_ROOT = Path(__file__).resolve().parent.parent
_DS_DATA_DIR = _ROOT / "data" / "daemon_slayer"

# Operator-set per-mode build length (see module docstring for why SR
# differs). Producers enforce this at generation time; the sweep + guard
# enforce it on the data at rest.
TARGET_LEN: dict[str, int] = {"sr": 7, "aram": 6, "arena": 6}

_AXES = ("carry", "tank", "bruiser", "mage", "assassin", "enchanter")


class ItemFacts(NamedTuple):
    """Class facts for one normalized item name (OR-merged across ids)."""

    ad: bool
    ap: bool
    crit: bool
    onhit: bool
    heal_shield: bool
    hp: bool
    armor: bool
    mr: bool
    aura: bool
    active: bool
    boots: bool
    mana: bool


class Violation(NamedTuple):
    """One axis-rule hit; ``action`` is "strip" or "report"."""

    item: str
    axis: str
    action: str  # "strip" | "report"
    reason: str


def _norm(s: object) -> str:
    """Fold case and surrounding space; any non-text value folds to ""."""
    return s.strip().lower() if isinstance(s, str) else ""


def _current_patch() -> str:
    """Return the active DS patch named by current.txt.

    The file must hold one patch name (core.ds_patch_resolver.is_patch_name;
    a UTF-8 BOM and surrounding whitespace are allowed). A missing, empty,
    unreadable or non-UTF-8 file, or any other content (a path, ``..``, two
    lines), falls back to the newest patch directory, so the snapshot read
    never leaves the DS root (true-audit s144t593, S144-T-2400).
    """
    try:
        txt = (_DS_DATA_DIR / "current.txt").read_text(
            encoding="utf-8-sig",
        ).strip()
    except (OSError, UnicodeDecodeError):
        txt = ""
    return txt if is_patch_name(txt) else fallback_patch(_DS_DATA_DIR)


# Each cache is (source file, value): a read for a different DS root or
# patch re-reads instead of serving the first file for the process life
# (S144-T-2401). A failed read is never cached.
_facts_cache: tuple[Path, dict[str, ItemFacts]] | None = None
_marksman_cache: tuple[Path, set[str]] | None = None


# Raises ValueError (JSONDecodeError and UnicodeDecodeError are both
# ValueError) when the file is not JSON, not a mapping, or has no non-empty
# ``data`` mapping: an empty snapshot must never read as "no facts", or every
# fact axis passes on nothing (S144-T-2402). A missing or unreadable file
# raises OSError.
def _snapshot_records(path: Path) -> dict:
    """Return the ``data`` mapping of one DDragon-shaped snapshot file.

    Raises:
        ValueError: the file has no ``data`` mapping.

    """
    doc = json.loads(path.read_bytes().decode("utf-8-sig"))
    data = doc.get("data") if isinstance(doc, dict) else None
    if not isinstance(data, dict):
        msg = f"{path.name}: no non-empty 'data' mapping in {path.parent.name}"
        raise ValueError(msg)
    return data


# Bool, text, None and NaN count as absent (S144-T-2403).
def _pos(stats: dict, key: str) -> bool:
    """Return whether ``stats[key]`` is a real number above zero."""
    v = stats.get(key)
    return (isinstance(v, (int, float)) and not isinstance(v, bool)
            and v > 0)


def _tag_set(rec: dict) -> set[str]:
    """Return the text tags of one record (a non-list tags field is none)."""
    tags = rec.get("tags")
    if not isinstance(tags, (list, tuple)):
        return set()
    return {t for t in tags if isinstance(t, str)}


def load_item_facts() -> dict[str, ItemFacts]:
    """Return normalized item name -> class facts for the active patch.

    Facts are OR-merged across every id sharing the name (the 22/44-prefixed
    arena aliases carry the same identity with arena-tuned stats). A
    malformed record or field is skipped.

    Raises:
        ValueError: the snapshot has no named item (``_snapshot_records``).

    """
    global _facts_cache
    path = _DS_DATA_DIR / _current_patch() / "items.json"
    if _facts_cache is not None and _facts_cache[0] == path:
        return _facts_cache[1]
    acc: dict[str, dict[str, bool]] = {}
    for it in _snapshot_records(path).values():
        if not isinstance(it, dict):
            continue
        n = _norm(it.get("name"))
        if not n:
            continue
        st = it.get("stats")
        if not isinstance(st, dict):
            st = {}
        tg = _tag_set(it)
        desc = it.get("description")
        f = acc.setdefault(n, dict.fromkeys(ItemFacts._fields, False))
        f["ad"] |= _pos(st, "FlatPhysicalDamageMod")
        f["ap"] |= _pos(st, "FlatMagicDamageMod")
        f["crit"] |= _pos(st, "FlatCritChanceMod")
        f["onhit"] |= "OnHit" in tg
        f["heal_shield"] |= (
            isinstance(desc, str) and "Heal and Shield Power" in desc
        )
        f["hp"] |= _pos(st, "FlatHPPoolMod")
        f["armor"] |= _pos(st, "FlatArmorMod")
        f["mr"] |= _pos(st, "FlatSpellBlockMod")
        f["aura"] |= "Aura" in tg
        f["active"] |= "Active" in tg
        f["boots"] |= "Boots" in tg
        f["mana"] |= _pos(st, "FlatMPPoolMod")
    if not acc:
        msg = f"items.json: no named item record in {path.parent.name}"
        raise ValueError(msg)
    facts = {n: ItemFacts(**f) for n, f in acc.items()}
    _facts_cache = (path, facts)
    return facts


def marksman_champions() -> set[str]:
    """Return normalized champion keys carrying the DDragon Marksman tag.

    Keys are the DDragon id and the display name - the fact behind the
    enchanter-row exemption. A malformed record is skipped; a snapshot
    with no champion record raises ValueError, because an empty set
    silently drops the exemption and the sweep strips the rows it exists
    to keep (S144-T-2402). Zero Marksman champions among real records is
    legal.

    Raises:
        ValueError: the snapshot has no champion record.

    """
    global _marksman_cache
    path = _DS_DATA_DIR / _current_patch() / "champions.json"
    if _marksman_cache is not None and _marksman_cache[0] == path:
        return _marksman_cache[1]
    out: set[str] = set()
    seen = 0
    for cid, rec in _snapshot_records(path).items():
        if not isinstance(rec, dict):
            continue
        seen += 1
        if "Marksman" in _tag_set(rec):
            out.add(_norm(cid))
            out.add(_norm(rec.get("name")))
    out.discard("")
    if not seen:
        msg = f"champions.json: no champion record in {path.parent.name}"
        raise ValueError(msg)
    _marksman_cache = (path, out)
    return out


# The fail-soft of core.daemon_slayer_client.champion_attackrange: a value
# the gate cannot trust never fires the ranged carry strip (S144-T-2406).
def _real_range(attackrange: object) -> float:
    """Return a finite real attackrange, else 0.0 (melee)."""
    if not isinstance(attackrange, (int, float)):
        return 0.0
    return float(attackrange) if math.isfinite(attackrange) else 0.0


def _is_pure_marksman_offense(f: ItemFacts) -> bool:
    # Crit chance is THE marksman-only stat; flat AD with neither AP nor
    # HP covers the lethality/BT class without touching hybrid (Gunblade)
    # or utility-stat items (Innervating Locket, Edge of Night carry HP).
    # Mana-pool batteries (Manamune/Muramana) are champion-kit items
    # (AP Ezreal still wants Tear) - downgraded to the report path by
    # exclusion here. Boots never participate in axis rules.
    if f.boots:
        return False
    return f.crit or (f.ad and not f.ap and not f.hp and not f.mana)


def _is_tank_stat_stick(f: ItemFacts) -> bool:
    # Boots are exempt by fact - Mercury's Treads (MR + tenacity) is the
    # archetype-DEFAULT boots for enchanters, not a tank stat stick.
    if f.boots:
        return False
    return (
        (f.hp or f.armor or f.mr)
        and not f.ad and not f.ap and not f.heal_shield
        and not f.aura and not f.active
    )


# A bare string is refused with TypeError: iterating it would classify its
# characters and report a row nobody looked at as clean (S144-T-2405). A
# non-text entry folds to "" under _norm and matches no axis (S144-T-2404).
def _row_names(items: object) -> list:
    """Return one row's item list, refusing anything but a list or tuple.

    Raises:
        TypeError: ``items`` is not a list or tuple.

    """
    if not isinstance(items, (list, tuple)):
        msg = f"classify_row: items must be a list of names, got {type(items).__name__}"
        raise TypeError(msg)
    return list(items)


def classify_row(
    champion: str,
    mode: str,
    archetype: str,
    items: list[str],
    *,
    attackrange: float,
    pinned: bool = False,
) -> list[Violation]:
    """Return the axis-rule violations for one row.

    ``action`` says what the sweep does: "strip" only where the call is
    unambiguous, "report" where a human should look (mislabeled-key rows
    stay untouched). Operator-pinned rows always downgrade to report.
    ``items`` must be a list or tuple of display names (a bare string is
    refused with TypeError, S144-T-2405); a non-text entry is skipped.
    Item names match case- and space-folded on every axis (S144-T-2404).
    ``mode`` is accepted for the callers' row identity and not read.
    """
    from core.daemon_slayer_client import (
        CARRY_RANGED_ATTACKRANGE_FLOOR,
        CARRY_RANGED_OFFCLASS_ITEM_NAMES,
    )
    items = _row_names(items)
    facts = load_item_facts()
    out: list[Violation] = []
    arch = _norm(archetype)
    if arch not in _AXES:
        return out
    carry_names = {_norm(n) for n in CARRY_RANGED_OFFCLASS_ITEM_NAMES}
    ranged = _real_range(attackrange) >= CARRY_RANGED_ATTACKRANGE_FLOOR

    # Row identity for the mage/enchanter axis: pure-AP core vs pure-AD
    # core. Hybrids (AD+AP) and heal-shield items count for neither side
    # of the majority test.
    ap_core = sum(
        1 for it in items
        if (f := facts.get(_norm(it))) and f.ap and not f.ad
    )
    ad_core = sum(
        1 for it in items
        if (f := facts.get(_norm(it))) and f.ad and not f.ap
    )
    ap_majority = ap_core >= 2 and ap_core > ad_core
    is_mm = _norm(champion) in marksman_champions()

    for it in items:
        f = facts.get(_norm(it))
        if arch == "carry":
            if ranged and _norm(it) in carry_names:
                out.append(Violation(
                    it, "carry",
                    "report" if pinned else "strip",
                    "melee/tank item on ranged carry row (item-208 set)",
                ))
            continue
        if f is None:
            continue
        if arch in ("mage", "enchanter"):
            if _is_pure_marksman_offense(f):
                if pinned or (arch == "enchanter" and is_mm):
                    out.append(Violation(
                        it, arch, "report",
                        "marksman-class item (pinned/Marksman-tag exempt)",
                    ))
                elif ap_majority:
                    out.append(Violation(
                        it, arch, "strip",
                        "marksman-class item on AP-majority row",
                    ))
                else:
                    out.append(Violation(
                        it, arch, "report",
                        "marksman-class item on non-AP-majority row "
                        "(likely mislabeled key, not pollution)",
                    ))
            if arch == "enchanter" and _is_tank_stat_stick(f):
                out.append(Violation(
                    it, "enchanter",
                    "report" if pinned else "strip",
                    "stat-stick tank item with no support utility",
                ))
        elif arch == "tank":
            if f.crit and not (f.hp or f.armor or f.mr):
                out.append(Violation(
                    it, "tank",
                    "report" if pinned else "strip",
                    "pure-offense crit item on tank row",
                ))
        elif arch == "assassin":
            if f.heal_shield:
                out.append(Violation(
                    it, "assassin",
                    "report" if pinned else "strip",
                    "heal/shield-power item on assassin row",
                ))
        elif arch == "bruiser" and f.heal_shield:
            # Not in the operator's minimum rule set - report only.
            out.append(Violation(
                it, "bruiser", "report",
                "heal/shield-power item on bruiser row",
            ))
    return out
