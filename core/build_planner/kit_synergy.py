"""core.build_planner.kit_synergy - champion-kit vs item synergy scoring (WP-C1).

Scores how well an item fits a champion's kit:

    synergy_score(item, champ) = dot(item_vector(item), kit_weights(champ))
                                 + effect_synergy(item, champ)
                                 - anti_synergy_penalty(item, champ)

item_vector projects an item onto a canonical 10-axis offense space
(AD / bonusAD / AP / AS / crit / on-hit / AH / HP-scaling / %maxHP / true).
kit_weights projects a champion's kit onto the SAME axes as per-axis
multipliers, so the dot product is a stat-linear fit score. Four hard gates
(double-crit, AS-cap, spellblade cadence, %maxHP-on-hit) plus an anti-synergy
penalty (crit on a 0-crit champ, AH overstack, lifesteal on a no-auto champ)
correct the stat-linear baseline for non-linear kit interactions.

Data is loaded by MIRRORING ``_resolve_ds_patch`` / ``_load_damage_axes`` in
core/archetype_picks.py - the active patch from
data/daemon_slayer/current.txt, then that patch's items.json. We NEVER
import the DS engine (agents/daemon_slayer/*) - the in-process split-brain guard
(``test_routes_state_has_no_in_process_engine_import`` in
tests/test_ds_preview_e2e_p1l21.py) forbids it. DS effect files were read
REFERENCE-ONLY to pick the curated item-id tables below; nothing is imported.

Patch flips (S144-Q-236): the item catalog records the patch it was built from
and rebuilds when current.txt names another one (core/ds_snapshot_cache.py),
and the alias index derived from it is rebuilt with it, so a DS extract is
seen without a restart. An unreadable pointer, or a failed rebuild for the new
patch, keeps serving the catalog already loaded.

The kit_weights BASE is PER-CHAMPION: core.build_planner.champ_kit_data derives a
distinct weight vector for each of the 173 champions from champions.json ground
truth (damage_distribution + roles/tags + attackrange + attackspeedperlevel +
healing/shielding), so the scorer discriminates every champion - not just an
archetype. The flat _ARCHETYPE_WEIGHTS vector below is now only the FALLBACK for a
blank / unknown champ; the ~6 _KIT_TRAITS overrides still fine-tune the curated
champs on top of the derived base.

ASCII only - use " - " for a clause break (repo hard rule).
"""
from __future__ import annotations

import json
import logging
import threading
from pathlib import Path
from typing import Optional

from core.archetype_picks import get_archetype_for, kit_damage_axis
from core.build_planner.champ_kit_data import derive_kit_weights
from core.ds_snapshot_cache import Built, still_current
from core.failed_load_gate import FailedLoadGate

_log = logging.getLogger("rc.build_planner.kit_synergy")

_DS_DIR = Path(__file__).resolve().parent.parent.parent / "data" / "daemon_slayer"

# --------------------------------------------------------------------------- #
# Canonical axis set - order is load-bearing for dot().
# --------------------------------------------------------------------------- #
AXES: tuple[str, ...] = (
    "AD", "bonusAD", "AP", "AS", "crit",
    "on-hit", "AH", "HP-scaling", "%maxHP", "true",
)

# --------------------------------------------------------------------------- #
# items.json stat field -> axis, with a normalization divisor so the axes are
# commensurate (~0..1.5 scale). Verified present in 16.13.1 items.json.
# --------------------------------------------------------------------------- #
_STAT_AXIS_DIVISOR: dict[str, tuple[str, float]] = {
    "FlatPhysicalDamageMod": ("AD", 70.0),
    "FlatMagicDamageMod": ("AP", 100.0),
    "PercentAttackSpeedMod": ("AS", 0.40),
    "FlatCritChanceMod": ("crit", 0.25),
    "FlatHPPoolMod": ("HP-scaling", 400.0),
}

# --------------------------------------------------------------------------- #
# Curated effect-flag id tables (canonical SHORT ids from the live items.json
# data map - NOT the 22xxxx / 44xxxx duplicate variants). DS effect parsers
# (agents/daemon_slayer/_effects_data.py et al) were read REFERENCE-ONLY to
# choose these ids; nothing is imported from them.
# --------------------------------------------------------------------------- #
# on-hit / AH are tag-driven (verified the tags exist on the cited ids).
# %maxHP / true / bonusAD / spellblade have no clean tag -> curated sets.
_MAXHP_DAMAGE_IDS: frozenset[str] = frozenset({
    "6653",  # Liandry's - %maxHP burn
    "4637",  # Demonic Embrace - %maxHP burn
    "6632",  # Divine Sunderer - %maxHP on spellblade
    "3153",  # BoRK - on-hit %curHP, counted in the %maxHP family
})
_TRUE_DAMAGE_IDS: frozenset[str] = frozenset()  # no mainline 16.13.1 carrier
_BONUS_AD_SCALING_IDS: frozenset[str] = frozenset({
    "3142",  # Youmuu's Ghostblade
    "6692",  # Eclipse
    "3071",  # Black Cleaver
    "3508",  # Essence Reaver
})
_SPELLBLADE_IDS: frozenset[str] = frozenset({
    "3057",  # Sheen
    "3078",  # Trinity Force
    "3508",  # Essence Reaver
    "6632",  # Divine Sunderer
})

# --------------------------------------------------------------------------- #
# Base archetype weight vectors (per-axis multiplier). Keyed by the
# get_archetype_for(champ)["primary"] archetype. Tuned so the named-champ
# orderings in the WP-C1 spec hold with the divisors above.
# --------------------------------------------------------------------------- #
_ARCHETYPE_WEIGHTS: dict[str, dict[str, float]] = {
    "carry":     {"AD": 1.0, "bonusAD": 0.3, "AP": 0.0, "AS": 1.0, "crit": 1.0,
                  "on-hit": 0.6, "AH": 0.1, "HP-scaling": 0.0, "%maxHP": 0.4, "true": 0.6},
    "bruiser":   {"AD": 1.0, "bonusAD": 0.6, "AP": 0.0, "AS": 0.6, "crit": 0.3,
                  "on-hit": 0.6, "AH": 0.5, "HP-scaling": 0.3, "%maxHP": 0.6, "true": 0.5},
    "tank":      {"AD": 0.2, "bonusAD": 0.1, "AP": 0.1, "AS": 0.3, "crit": 0.0,
                  "on-hit": 0.4, "AH": 0.4, "HP-scaling": 1.0, "%maxHP": 0.7, "true": 0.3},
    "mage":      {"AD": 0.0, "bonusAD": 0.0, "AP": 1.0, "AS": 0.2, "crit": 0.0,
                  "on-hit": 0.2, "AH": 0.9, "HP-scaling": 0.0, "%maxHP": 0.5, "true": 0.3},
    "assassin":  {"AD": 1.0, "bonusAD": 0.8, "AP": 0.0, "AS": 0.3, "crit": 0.2,
                  "on-hit": 0.2, "AH": 0.6, "HP-scaling": 0.0, "%maxHP": 0.2, "true": 0.7},
    "enchanter": {"AD": 0.0, "bonusAD": 0.0, "AP": 0.6, "AS": 0.1, "crit": 0.0,
                  "on-hit": 0.1, "AH": 0.9, "HP-scaling": 0.2, "%maxHP": 0.2, "true": 0.1},
}

# --------------------------------------------------------------------------- #
# Per-champ kit-trait overrides, applied AFTER base + axis refinement. Keyed by
# normalized champ key (display name + apostrophe/space-stripped variants). Each
# entry is (weight_overrides, trait_flags). The weight overrides are absolute
# per-axis replacements; missing axes keep the post-axis value.
# --------------------------------------------------------------------------- #
_KIT_TRAITS: dict[str, tuple[dict[str, float], dict[str, object]]] = {
    "Miss Fortune": (
        {"AD": 1.0, "AS": 1.0, "crit": 1.1, "on-hit": 0.5, "AH": 0.05,
         "%maxHP": 0.3, "true": 0.6},
        {"crit_scaling": True, "no_autos": False},
    ),
    "Yasuo": (
        {"AD": 1.0, "AS": 0.9, "crit": 1.0, "on-hit": 0.4, "AH": 0.2},
        {"double_crit": True, "crit_scaling": True},
    ),
    "Yone": (
        {"AD": 1.0, "AS": 0.9, "crit": 1.0, "on-hit": 0.4, "AH": 0.2},
        {"double_crit": True, "crit_scaling": True},
    ),
    "Kog'Maw": (
        {"AS": 1.8, "on-hit": 1.0, "%maxHP": 0.8, "AP": 0.5, "crit": 0.3,
         "AD": 0.6},
        {"as_cap": True, "crit_scaling": True},
    ),
    "Ornn": (
        {"HP-scaling": 1.4, "%maxHP": 0.8, "AD": 0.3, "AP": 0.5, "crit": 0.0,
         "AH": 0.4},
        {"hp_offense": True, "crit_scaling": False},
    ),
    "Sion": (
        {"HP-scaling": 1.5, "%maxHP": 0.7, "AD": 0.4, "crit": 0.0, "AH": 0.3},
        {"hp_offense": True, "crit_scaling": False},
    ),
}

# Gate / penalty / bonus constants.
_AS_CAP = 2.5
_SPELLBLADE_CADENCE_BONUS = 0.8
_SPELLBLADE_NONUSER_BONUS = 0.2
_MAXHP_ONHIT_BONUS = 0.7
_BONUS_AD_MATCH_BONUS = 0.4
_TRUE_MATCH_BONUS = 0.3
_CRIT_ON_ZERO_PENALTY = 2.5
_AH_NOSCALE_PENALTY = 0.5
_AH_OVERSTACK_PENALTY = 0.8
_AH_SOFT_CAP = 60.0
_LIFESTEAL_NOAUTO_PENALTY = 3.0
# Sheen-line spellblade proc on a non-spellblade-user (the carry-coherence
# artifact). Penalty-units, in-family with the crit-on-0 / lifesteal-noauto docks.
_SPELLBLADE_NONUSER_PENALTY = 2.0
_HIGH_AS_WEIGHT = 0.6  # threshold above which a champ is "high-AS"

# --------------------------------------------------------------------------- #
# Item data loader - mirrors ``_resolve_ds_patch`` / ``_load_damage_axes`` in
# core/archetype_picks.py.
# --------------------------------------------------------------------------- #
_ITEM_CACHE: Optional[dict[str, dict]] = None
# (patch, object) the catalog was built from; set with it under _ITEM_LOCK.
_ITEM_BUILT: Built = None
_ITEM_LOCK = threading.Lock()
# RM-439: a failed items.json load is NOT cached - retried after the gate's
# backoff, warned once per failure streak (core/failed_load_gate.py). The
# backoff matters here: canonical_item_id calls _load_items per mirror id and a
# parse of the 845 KB 16.15.1 items.json measured ~3.5 ms.
_ITEM_GATE = FailedLoadGate()


# A patch token is joined onto _DS_DIR, so a separator, a drive colon or a
# parent reference would point the read elsewhere; it is refused (same set as
# core/archetype_picks.py and core/build_planner/champ_kit_data.py, RM-2017).
# The pointer is read utf-8-sig: a PowerShell 5.1 -Encoding UTF8 write leaves
# a BOM that a plain utf-8 read keeps inside the token, so items.json went
# "missing".
_PATCH_FORBIDDEN = ("/", "\\", ":", "..")


def _resolve_ds_patch() -> Optional[str]:
    """Active DS patch from data/daemon_slayer/current.txt (blank / refused -> None)."""
    try:
        txt = (_DS_DIR / "current.txt").read_text(encoding="utf-8-sig").strip()
    # UnicodeDecodeError is a ValueError, not an OSError (RM-291A).
    except (OSError, ValueError):
        return None
    if not txt or any(bad in txt for bad in _PATCH_FORBIDDEN):
        return None
    return txt


def _load_items() -> dict[str, dict]:
    """Load the active patch's items.json 'data' map, keyed by str(id).

    Fail-soft to {} on any read/parse error, same as archetype_picks.

    A cached catalog built from another patch than current.txt names now is
    rebuilt; while that rebuild fails, the old catalog is served
    (S144-Q-236).
    """
    global _ITEM_CACHE, _ITEM_BUILT
    with _ITEM_LOCK:
        loaded = _ITEM_CACHE
        if still_current(loaded, _ITEM_BUILT, _resolve_ds_patch):
            return loaded
        fallback = loaded if loaded is not None else {}
        if not _ITEM_GATE.should_attempt():
            return fallback
        out: dict[str, dict] = {}
        patch = _resolve_ds_patch()
        if not patch:
            if _ITEM_GATE.record_failure():
                _log.warning("kit_synergy: %s unreadable - no item data",
                             _DS_DIR / "current.txt")
            return fallback
        path = _DS_DIR / patch / "items.json"
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            data = raw.get("data", raw)
            if isinstance(data, dict):
                for k, v in data.items():
                    if isinstance(v, dict):
                        out[str(k)] = v
        except FileNotFoundError:
            if _ITEM_GATE.record_failure():
                _log.warning("kit_synergy: %s missing - no item data", path)
            return fallback
        except Exception as exc:  # noqa: BLE001 - fail-soft to the fallback
            if _ITEM_GATE.record_failure():
                _log.warning("kit_synergy: item load failed: %s", exc)
            return fallback
        _ITEM_GATE.record_success()
        _ITEM_CACHE = out
        _ITEM_BUILT = (patch, out)
        return out


def _invalidate_item_cache() -> None:
    """Drop the item cache so the next read re-pulls (the test seam; a patch
    flip needs no call - the catalog rebuilds when current.txt names another
    patch, S144-Q-236).

    Also drops the catalog-derived alias index below - it is a projection of the
    same items.json, so a stale index would outlive the data it came from.
    """
    global _ITEM_CACHE, _ITEM_BUILT
    with _ITEM_LOCK:
        _ITEM_CACHE = None
        _ITEM_BUILT = None
        _ITEM_GATE.reset()
    _invalidate_alias_index()


# --------------------------------------------------------------------------- #
# Resolution helpers.
# --------------------------------------------------------------------------- #
def _resolve_item(item) -> dict:
    """Return the items.json entry dict for ``item``.

    ``item`` may be an id (str/int) looked up by str(id), or an entry dict
    already in hand (a DS preview row) - used as-is. Unknown id -> {}.
    """
    if isinstance(item, dict):
        return item
    return _load_items().get(str(item), {})


def _item_id(item) -> Optional[str]:
    """Best-effort canonical id string for ``item`` (None if not derivable)."""
    if isinstance(item, dict):
        for k in ("id", "itemId", "item_id"):
            v = item.get(k)
            if v is not None:
                return str(v)
        return None
    return str(item)


# Mode-mirror id widths, DERIVED from the live 706-item catalog (16.14.1) rather
# than assumed. Measured facts behind the normalizer below:
#   * every catalog id is a pure numeric of width 4 (429 ids) or 6 (277 ids);
#   * NO id is a suffix of another id of the SAME width, so width alone decides;
#   * every suffix relation in the catalog (200 pairs) is exactly a 2-digit
#     prefix on a 4-digit canonical id - observed prefixes 12 / 22 / 32 / 44 /
#     55 / 66 / 99, of which 22 (175 ids, 143 on map 30) is the Arena mirror.
# So "6 digits -> take the last 4" is unambiguous and collision-free over the
# real catalog. A naive endswith() would NOT be: it would also fold long ids into
# short ones in the wrong direction. tests/test_kit_synergy_mirror_ids.py asserts
# every one of these structural facts against the live items.json, so a Riot
# id-space change fails loudly instead of silently re-opening the gap.
_MIRROR_ID_WIDTH = 6
_CANONICAL_ID_WIDTH = 4

# --------------------------------------------------------------------------- #
# Residual alias index (2026-07-25, W3).
#
# The structural rule above answers for 197 of the 277 six-digit ids in the
# 16.14.1 catalog (200 trailing-4 hits, 3 of them rejected as cross-item by
# ``_same_item``). It does NOT cover an alias form whose trailing 4 digits are
# not a catalog id at all - measured residue:
#
#     667666 The Collector       trailing 4 = "7666"  <- absent from the catalog
#     447111 Overlord's Bloodmail            "7111"   <- absent
#     220000 Stat Bonus                      "0000"   <- absent
#     220013 Poro-Snax                       "0013"   <- absent
#
# 667666 is the id that shipped the Samira five-item build
# (6676 The Collector AND 667666 The Collector in the same order), so the gap is
# not theoretical. These are resolved against the LIVE catalog, never guessed:
# an id folds onto a 4-digit id only when exactly one 4-digit entry carries the
# same normalized name AND the same tag list. ``tags`` is the structural
# identity signal the mirror-id tests already use - gold is NOT usable (Arena
# forms are repriced: 3190 costs 2200, 323190 costs 2600).
#
# The index is consulted ONLY when the structural rule declines to answer, so it
# can never override a fold that already works.
# --------------------------------------------------------------------------- #
_ALIAS_INDEX: Optional[dict[str, str]] = None
# (catalog object, index object) the index was derived from; set with it under
# _ALIAS_LOCK. A catalog rebuilt for a new patch is a new object, so the index
# derived from the old one is rebuilt (S144-Q-236).
_ALIAS_BUILT: Optional[tuple[dict, dict]] = None
_ALIAS_LOCK = threading.Lock()


def _norm_name(entry: dict) -> str:
    return str((entry or {}).get("name") or "").strip().lower()


def _norm_tags(entry: dict) -> tuple[str, ...]:
    return tuple(sorted(str(t) for t in ((entry or {}).get("tags") or [])))


def _same_item(a: dict, b: dict) -> bool:
    """True iff two catalog entries denote the SAME underlying item.

    Neither signal alone is sufficient, MEASURED over the 200 structural pairs
    in the 16.14.1 catalog:
      * name alone rejects 8 real mirrors that Riot renamed, re-cased or shipped
        blank (226653 Liandry's Anguish / 6653 Liandry's Torment, 226660 blank /
        6660 Bami's Cinder, 226675 Navori Flickerblades / 6675 Navori
        Flickerblade, 994403 Golden Spatula / 4403 The Golden Spatula, ...);
      * tags alone rejects 28 real mirrors whose tag list drifted between the
        SR and Arena entries (226630 Goredrinker, 223084 Heartsteel, ...).
    Their UNION accepts every real mirror and still rejects the genuinely
    different pairs: 3172 Gunmetal Greaves vs 223172 / 663172 Zephyr, and 3095
    "Deprecated item" vs 223095 Stormrazor.
    """
    return _norm_name(a) == _norm_name(b) or _norm_tags(a) == _norm_tags(b)


def _structural_canonical(sid: str, items: dict) -> Optional[str]:
    """The VALIDATED structural fold for ``sid``, or None when it has none.

    None means "the 2-digit-prefix rule cannot answer for this id" - either the
    trailing 4 digits are not a catalog id (667666), or they are a genuinely
    DIFFERENT item (223172 Zephyr vs 3172 Gunmetal Greaves).
    """
    if len(sid) != _MIRROR_ID_WIDTH or not sid.isdigit():
        return None
    struct = sid[_MIRROR_ID_WIDTH - _CANONICAL_ID_WIDTH:]
    mirror = items.get(sid)
    if mirror is None:
        return struct  # id not in the catalog - historic rule, no evidence
    base = items.get(struct)
    if base is None:
        return None
    return struct if _same_item(mirror, base) else None


def _build_alias_index(items: Optional[dict] = None) -> dict[str, str]:
    """Derive {alias_id -> canonical_id} for ids the structural rule cannot fold.

    Same-item grouping is STRICT here (identical normalized name AND identical
    tags) because there is no structural evidence to lean on. Two shapes:

      * the group holds exactly one 4-digit id -> that id is the canonical.
        667666 -> 6676 (The Collector), 447111 -> 2501 (Overlord's Bloodmail).
      * the group holds no 4-digit id at all -> elect the lowest member as the
        representative, so the two Arena prismatic forms of one item still
        compare equal. 663059 -> 443059 (Cloak of Starry Night), 667112 ->
        447112 (Flesheater), 663172 -> 223172 (Zephyr).

    An id with no same-item partner is left alone - 223069 Void Immolation and
    443069 Hamstringer are singletons and must NOT be collapsed onto each other.

    ``items`` is the catalog to derive from (default: the loaded catalog).
    """
    if items is None:
        items = _load_items()
    groups: dict[tuple[str, tuple[str, ...]], list[str]] = {}
    for iid, entry in items.items():
        name = _norm_name(entry)
        if not name:
            continue
        groups.setdefault((name, _norm_tags(entry)), []).append(iid)
    out: dict[str, str] = {}
    for ids in groups.values():
        unresolved = [i for i in ids
                      if len(i) == _MIRROR_ID_WIDTH and i.isdigit()
                      and _structural_canonical(i, items) is None]
        if not unresolved:
            continue
        four = sorted(i for i in ids
                      if len(i) == _CANONICAL_ID_WIDTH and i.isdigit())
        if len(four) == 1:
            target = four[0]
        elif not four and len(ids) > 1:
            target = min(ids)
        else:
            continue  # ambiguous - leave every member as its own identity
        for i in unresolved:
            out[i] = target
    return out


def _alias_index(items: Optional[dict] = None) -> dict[str, str]:
    """The alias index derived from ``items`` (default: the loaded catalog).

    Served from cache while it was derived from that same catalog object; a
    catalog rebuilt for a new patch rebuilds it (S144-Q-236). An index
    assigned from outside this function (the test seam) is served as set.
    """
    global _ALIAS_INDEX, _ALIAS_BUILT
    with _ALIAS_LOCK:
        if items is None:
            items = _load_items()
        index = _ALIAS_INDEX
        built = _ALIAS_BUILT
        if index is not None and (
                built is None or built[1] is not index or built[0] is items):
            return index
        try:
            index = _build_alias_index(items)
        except Exception as exc:  # noqa: BLE001 - fail-soft to structural
            # RM-439 reviewed, deliberately cached: the index is a pure
            # projection of the items catalog it is recorded against
            # (canonical_item_id only reaches here when that catalog is
            # non-empty), so a retry would rebuild from identical input and
            # fail identically. Its lifetime is bound to the catalog's - a
            # rebuilt catalog rebuilds it, _invalidate_item_cache drops both.
            _log.warning("kit_synergy: alias index build failed: %s", exc)
            index = {}
        _ALIAS_INDEX = index
        _ALIAS_BUILT = (items, index)
        return index


def _invalidate_alias_index() -> None:
    """Drop the alias index (patch refresh / tests)."""
    global _ALIAS_INDEX, _ALIAS_BUILT
    with _ALIAS_LOCK:
        _ALIAS_INDEX = None
        _ALIAS_BUILT = None


def canonical_item_id(item_id) -> Optional[str]:
    """Return the CANONICAL (Summoner's Rift) id string for ``item_id``.

    A mode-mirror id (Arena / map 30 ``22xxxx``, and the sibling 12 / 32 / 44 /
    55 / 66 / 99 families) is a 2-digit prefix on the canonical 4-digit id, so the
    canonical form is the trailing 4 digits. Anything that is not a 6-digit pure
    numeric is returned unchanged, which makes the function the IDENTITY on the
    whole 4-digit keyspace - it can never merge two canonical items.

    Three refinements over the raw structural rule, all catalog-DRIVEN
    (2026-07-25, W3 - the rule became an item-identity key, so a wrong fold now
    suppresses a legal purchase instead of just missing a curated flag):

      * the fold is VALIDATED. ``223172`` / ``663172`` Zephyr must not become
        ``3172`` Gunmetal Greaves, and ``223095`` Stormrazor must not become
        ``3095`` "Deprecated item" - see ``_same_item``.
      * a 6-digit id whose trailing 4 digits are NOT a catalog id gets no
        structural answer at all (``667666`` The Collector), so the alias index
        above answers - name + tags matched, exactly one hit. Without it Samira
        shipped ``6676`` AND ``667666`` in the same six-item build.
      * an unresolvable 6-digit id keeps its own id rather than inventing a
        canonical. ``223069`` Void Immolation and ``443069`` Hamstringer are two
        DIFFERENT items and ``3069`` does not exist - the old rule collapsed
        both onto it, which would have made the dedup below reject Hamstringer
        in 84 shipped Arena / legacy-SR cells.

    Fail-soft: with no catalog on disk the historic structural rule is used
    verbatim, so nothing regresses when the DS data dir is absent.

    Used to normalize membership tests against this module's curated SR-literal
    id tables, and (2026-07-25) as the item-IDENTITY key for build-order
    duplicate rejection in core/build_order.py. It deliberately does NOT redirect
    the items.json stat lookup: an Arena mirror credits its OWN DDragon stat line
    (R161 doctrine B).
    """
    if item_id is None:
        return None
    sid = str(item_id)
    if len(sid) == _MIRROR_ID_WIDTH and sid.isdigit():
        items = _load_items()
        if not items:  # no catalog (fail-soft) - keep the historic rule
            return sid[_MIRROR_ID_WIDTH - _CANONICAL_ID_WIDTH:]
        struct = _structural_canonical(sid, items)
        if struct is not None:
            return struct
        return _alias_index(items).get(sid, sid)
    return sid


# --------------------------------------------------------------------------- #
# item_vector + item_effect_flags
# --------------------------------------------------------------------------- #
def item_effect_flags(item) -> frozenset[str]:
    """Return the set of passive effect flags for ``item``.

    Flags: on-hit, AH (tag-driven), %maxHP, true, bonusAD, spellblade (curated).
    """
    entry = _resolve_item(item)
    flags: set[str] = set()
    tags = entry.get("tags") or []
    if "OnHit" in tags:
        flags.add("on-hit")
    if "AbilityHaste" in tags:
        flags.add("AH")
    # Every curated table below holds CANONICAL 4-digit SR ids, so the incoming id
    # is normalized by SUFFIX first - otherwise a mode-mirror id (Arena 22xxxx and
    # the 12 / 32 / 44 / 55 / 66 / 99 families) misses every membership test and
    # silently loses its curated flags. That gap made the carry coherence dock
    # INERT IN ARENA: item_effect_flags("223508") returned only the tag-driven
    # {AH, on-hit} while item_effect_flags("3508") returned the full
    # {AH, bonusAD, on-hit, spellblade}, so anti_synergy_penalty / stat_fit never
    # docked Essence Reaver's Arena mirror and it held slot 1 for Caitlyn / Jinx /
    # Twitch in build_orders_arena.json. Suffix normalization (not name matching)
    # is the repo rule - memory feedback_deny_sweep_by_id_suffix_not_name; 5 of the
    # 175 Arena pairs carry a renamed or blank mirror name, so a name join drops
    # them. The tag-driven flags above still read the MIRROR's own entry.
    iid = canonical_item_id(_item_id(item))
    if iid is not None:
        if iid in _MAXHP_DAMAGE_IDS:
            flags.add("%maxHP")
        if iid in _TRUE_DAMAGE_IDS:
            flags.add("true")
        if iid in _BONUS_AD_SCALING_IDS:
            flags.add("bonusAD")
        if iid in _SPELLBLADE_IDS:
            flags.add("spellblade")
    return frozenset(flags)


def item_vector(item) -> dict[str, float]:
    """Project ``item`` onto the canonical 10-axis offense space.

    Returns a dense dict keyed by every name in AXES (missing axes -> 0.0).
    Stat axes come from normalized items.json stats; passive axes (on-hit / AH /
    %maxHP / true / bonusAD) each contribute a fixed unit magnitude (1.0) when
    the corresponding effect flag is present. Lifesteal is not a vector axis and
    is not written anywhere: ``anti_synergy_penalty`` reads it from the entry
    through ``_item_lifesteal``. The entry itself is never mutated.
    """
    entry = _resolve_item(item)
    vec: dict[str, float] = dict.fromkeys(AXES, 0.0)
    stats = entry.get("stats") or {}
    for field, (axis, divisor) in _STAT_AXIS_DIVISOR.items():
        try:
            raw = float(stats.get(field) or 0.0)
        except (TypeError, ValueError):
            raw = 0.0
        if raw:
            vec[axis] += raw / divisor

    flags = item_effect_flags(item)
    for flag in ("on-hit", "AH", "%maxHP", "true", "bonusAD"):
        if flag in flags:
            vec[flag] += 1.0

    return vec


def _item_lifesteal(item) -> float:
    """Lifesteal fraction (PercentLifeStealMod) - 0.0 when absent."""
    entry = _resolve_item(item)
    stats = entry.get("stats") or {}
    try:
        return float(stats.get("PercentLifeStealMod") or 0.0)
    except (TypeError, ValueError):
        return 0.0


# --------------------------------------------------------------------------- #
# champ resolution + kit traits
# --------------------------------------------------------------------------- #
def _champ_key_variants(champ: str):
    """Yield the stripped-key variants archetype_picks uses for a champ name."""
    if not champ:
        return
    yield champ
    yield champ.replace("'", "")
    yield champ.replace(" ", "")
    yield champ.replace("'", "").replace(" ", "")


def _lookup_kit_traits(champ: str):
    """Return the (overrides, flags) _KIT_TRAITS entry for ``champ`` or None."""
    # Direct match on display name first.
    if champ in _KIT_TRAITS:
        return _KIT_TRAITS[champ]
    # Build a normalized lookup once (cheap - 6 entries).
    norm = {}
    for name, payload in _KIT_TRAITS.items():
        for v in _champ_key_variants(name):
            norm[v] = payload
    for v in _champ_key_variants(champ):
        if v in norm:
            return norm[v]
    return None


def champ_kit_traits(champ) -> dict:
    """Return the kit-trait dict for ``champ``.

    Shape: {archetype, damage_axis, crit_scaling, hp_offense, spellblade_user,
    no_autos, double_crit, as_cap}.
    """
    name = str(champ) if champ is not None else ""
    arch = (get_archetype_for(name) or {}).get("primary", "carry")
    axis = kit_damage_axis(name)
    flags = {
        "archetype": arch,
        "damage_axis": axis,
        "crit_scaling": False,
        "hp_offense": False,
        "spellblade_user": False,
        "no_autos": False,
        "double_crit": False,
        "as_cap": False,
    }
    override = _lookup_kit_traits(name)
    if override is not None:
        _, ov_flags = override
        flags.update(ov_flags)
    # Default crit_scaling heuristic when not explicitly overridden: an AD carry
    # / assassin kit scales with crit; everything else does not.
    if override is None or "crit_scaling" not in override[1]:
        flags["crit_scaling"] = arch in {"carry", "assassin"} and axis != "ap"
    # spellblade_user heuristic (cadence-driven ability spammers). An explicit
    # override may set it; otherwise the archetype + AH heuristic decides.
    if not flags["spellblade_user"]:
        ah_w = _base_axis_weights(name).get("AH", 0.0)
        flags["spellblade_user"] = (
            arch in {"bruiser", "assassin", "mage"}
            or (axis is not None and ah_w >= 0.4)
        )
    return flags


# --------------------------------------------------------------------------- #
# kit_weights
# --------------------------------------------------------------------------- #
def _base_axis_weights(champ: str) -> dict[str, float]:
    """Per-champion base weight vector (pre-override).

    Prefers the PER-CHAMPION derived vector (champ_kit_data.derive_kit_weights,
    from champions.json ground truth) so each of the 173 champions gets a
    distinct base - the WP-C1 model only distinguished ~6 curated champs and fell
    back to a flat per-archetype vector for the rest. Falls back to that flat
    archetype vector + AD/AP axis refinement only when the champ is blank or
    absent from champions.json (the derivation returns None). Separated so the
    spellblade-user heuristic can read the AH weight without recursing through
    the per-champ override.
    """
    derived = derive_kit_weights(champ)
    if derived is not None:
        # The derivation already encodes the damage axis (via the champ's
        # damage_distribution), so no extra AD/AP refinement is applied here.
        return dict(derived)
    arch = (get_archetype_for(champ) or {}).get("primary", "carry")
    base = dict(_ARCHETYPE_WEIGHTS.get(arch, _ARCHETYPE_WEIGHTS["carry"]))
    axis = kit_damage_axis(champ)
    if axis == "ap":
        base["AD"] = 0.0
        base["bonusAD"] = 0.0
        base["crit"] = 0.0
        base["AP"] = max(base["AP"], 0.9)
    elif axis == "ad":
        base["AP"] = 0.0
    return base


def kit_weights(champ, *, current_as: Optional[float] = None) -> dict[str, float]:
    """Return the dense per-axis weight vector for ``champ``.

    Order: base archetype vector -> AD/AP axis refinement -> per-champ override
    -> hard gates (double-crit, AS-cap). current_as feeds the AS-cap gate.
    """
    name = str(champ) if champ is not None else ""
    weights = _base_axis_weights(name)

    override = _lookup_kit_traits(name)
    if override is not None:
        ov_weights, _ = override
        for axis, val in ov_weights.items():
            weights[axis] = val

    # Ensure dense + clamp >= 0 (AH ~0.05 stays positive-tiny).
    weights = {axis: max(0.0, float(weights.get(axis, 0.0))) for axis in AXES}

    traits = champ_kit_traits(name)
    # Gate 1: double-crit - Yasuo / Yone value crit ~2x.
    if traits.get("double_crit"):
        weights["crit"] = weights["crit"] * 2.0
    # Gate 2: AS-cap - marginal AS worthless past the 2.5 attack-speed cap.
    if traits.get("as_cap") and current_as is not None and current_as >= _AS_CAP:
        weights["AS"] = 0.0

    return weights


# --------------------------------------------------------------------------- #
# effect_synergy + anti_synergy_penalty
# --------------------------------------------------------------------------- #
def effect_synergy(item, champ) -> float:
    """Non-linear, cadence-driven synergy bonuses (gates 3 + 4 plus matches)."""
    flags = item_effect_flags(item)
    traits = champ_kit_traits(champ)
    weights = kit_weights(champ)
    arch = traits.get("archetype")
    axis = traits.get("damage_axis")
    total = 0.0

    # Gate 3: spellblade cadence (NOT stat-linear).
    if "spellblade" in flags:
        total += (_SPELLBLADE_CADENCE_BONUS if traits.get("spellblade_user")
                  else _SPELLBLADE_NONUSER_BONUS)

    high_as = weights.get("AS", 0.0) >= _HIGH_AS_WEIGHT
    # Gate 4: %maxHP-on-hit scales multiplicatively with attack speed.
    if "%maxHP" in flags and "on-hit" in flags and high_as:
        total += _MAXHP_ONHIT_BONUS

    # bonusAD-scaling match.
    if ("bonusAD" in flags and axis == "ad"
            and arch in {"assassin", "bruiser", "carry"}):
        total += _BONUS_AD_MATCH_BONUS

    # true-damage match.
    if "true" in flags and arch in {"carry", "assassin", "bruiser"}:
        total += _TRUE_MATCH_BONUS

    return total


def anti_synergy_penalty(item, champ, has_autos: Optional[bool] = None,
                         *, owned_ah: float = 0.0) -> float:
    """Sum of anti-synergy penalties (all subtracted in synergy_score)."""
    vec = item_vector(item)
    flags = item_effect_flags(item)
    traits = champ_kit_traits(champ)
    weights = kit_weights(champ)
    total = 0.0

    # crit on a 0-crit-scaling champ.
    if vec["crit"] > 0 and not traits.get("crit_scaling"):
        total += _CRIT_ON_ZERO_PENALTY * vec["crit"]

    # AH overstack / no-AH-scaling waste.
    if "AH" in flags:
        if weights.get("AH", 0.0) <= 0.1:
            total += _AH_NOSCALE_PENALTY
        if owned_ah >= _AH_SOFT_CAP:
            total += _AH_OVERSTACK_PENALTY

    # lifesteal on a no-auto / ability-only champ.
    lifesteal = _item_lifesteal(item)
    if lifesteal > 0:
        no_autos = traits.get("no_autos") or (has_autos is False)
        if no_autos:
            total += _LIFESTEAL_NOAUTO_PENALTY * lifesteal

    # Spellblade proc on a non-spellblade-user (the carry-coherence artifact).
    # An ability-charged Sheen-line item (Essence Reaver / Trinity / Divine
    # Sunderer / Sheen) has its proc DPS modeled on an ability-cast tempo a pure
    # auto-attacker (crit / on-hit marksman) never sustains, so the engine
    # over-credits its delta_dps. Dock the pairing so the coherence re-rank sinks
    # it below the flag-less crit core (Infinity Edge). A genuine spellblade user
    # (spellblade_user True - bruisers, Yasuo, casters) is NOT penalized.
    if "spellblade" in flags and not traits.get("spellblade_user"):
        total += _SPELLBLADE_NONUSER_PENALTY

    return total


# --------------------------------------------------------------------------- #
# stat_fit - champ-aware stat-linear fit (the coherence re-rank lever)
# --------------------------------------------------------------------------- #
def stat_fit(item, champ, *, current_as: Optional[float] = None) -> float:
    """Champ-aware ``dot(item_vector, kit_weights)`` with the spellblade per-auto
    credit corrected - the metric lever the carry coherence re-rank consumes.

    An ability-charged Spellblade item (``_SPELLBLADE_IDS``) does NOT deliver its
    per-auto on-hit / bonusAD value to a kit that does not use spellblade procs
    (``champ_kit_traits(champ)["spellblade_user"]`` is False) - a pure crit / auto
    marksman never charges the Sheen proc on the ability-cast tempo the DPS model
    assumes, so those two flag axes are artifact credit. They are dropped from the
    projected vector for that pairing ONLY; the flat stat axes (AD / crit / AS /
    AP / HP) are untouched, as is a genuine spellblade user (Yasuo, bruisers).

    This is the load-bearing correction that stops Essence Reaver (3508) and
    Eclipse (6692) out-fitting Infinity Edge (3031) for a crit ADC. It does NOT
    mutate the champ-agnostic ``item_vector`` (a private copy is projected), so
    ``synergy_score`` + every existing caller stay byte-identical.
    """
    vec = dict(item_vector(item))
    flags = item_effect_flags(item)
    if "spellblade" in flags and not champ_kit_traits(champ).get("spellblade_user"):
        vec["on-hit"] = 0.0
        vec["bonusAD"] = 0.0
    weights = kit_weights(champ, current_as=current_as)
    return sum(vec[axis] * weights[axis] for axis in AXES)


# --------------------------------------------------------------------------- #
# synergy_score
# --------------------------------------------------------------------------- #
def synergy_score(item, champ, *, current_as: Optional[float] = None,
                  has_autos: Optional[bool] = None) -> float:
    """Total kit-fit score for ``item`` on ``champ``.

    dot(item_vector, kit_weights) + effect_synergy - anti_synergy_penalty.
    """
    vec = item_vector(item)
    weights = kit_weights(champ, current_as=current_as)
    dot = sum(vec[axis] * weights[axis] for axis in AXES)
    return dot + effect_synergy(item, champ) - anti_synergy_penalty(
        item, champ, has_autos=has_autos)
