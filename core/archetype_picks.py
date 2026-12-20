# arch: cs archetype pick storage + DDragon-tag default resolver | section=core | frozen=no
"""Phase 3 (s176, 2026-05-12) - champ-select scorer-picker storage layer.

The Daemon Slayer engine ships six scorer archetypes per
``NEXT_SESSION_PLAN_2026-05-12_ARCHETYPE_EXPANSION.md``:

* ``carry``     - auto-attack DPS         (ds.dps, shipped)
* ``bruiser``   - combined DPS + EHP      (ds.hybrid, s175)
* ``tank``      - Effective HP            (ds.ehp, s174)
* ``mage``      - ability DPS             (ds.ability, Phase 4 future)
* ``assassin``  - single-combo burst      (ds.burst, Phase 5 future)
* ``enchanter`` - heal/shield throughput  (ds.hps, Phase 6 future)

Each champion has a *primary* archetype (the scorer the coach reads each
tick) and a *secondary* archetype (the alt-view in the CS panel, frozen
between item-complete events). The dispatcher
(``core.daemon_slayer_client``) routes to the right scorer. The CS picker
UI that let the operator override the primary was removed in LEDGER 824
(2026-07-09): its POSTs wrote into the shared picks file the committed
build-order precompute reads. Champ-select now only GETs the resolved pick.

This module owns three things:

1. **DDragon-tag -> archetype mapping** so a hovered champion produces a
   sensible default before the operator touches anything. Lulu tags
   ``["Support", "Mage"]`` -> primary=enchanter, secondary=mage. Yasuo
   tags ``["Fighter", "Assassin"]`` -> primary=bruiser, secondary=assassin.

2. **Per-champion pick persistence** in
   ``data/cs_archetype_picks.json`` (gitignored runtime state). Server-side
   single source of truth; the dashboard keeps no localStorage copy since
   LEDGER 824 dropped it.

3. **Resolve helper** ``get_archetype_for(champion)`` that returns the
   merged view: explicit pick if set, otherwise DDragon-tag default,
   with ``source`` field telling the caller which one fired.

Coach integration shipped: ``core.daemon_slayer_client``
``rank_for_primary_archetype`` routes the resolved ``primary`` to its scorer,
and the REST surface is ``dashboard/routes_archetype.py``.

Store contract (s144 true-audit cycle 78):

* ``save_archetype_pick`` takes a champion that is a string, already
  stripped, 1..``MAX_CHAMPION_LEN`` characters, every one printable, and a
  ``source`` from ``SAVEABLE_SOURCES`` (``default`` is resolver output, never
  operator intent). At most ``MAX_PICKS`` distinct champions are stored; the
  cap is checked under ``_PICKS_LOCK`` against the re-read file, and a new
  champion past it raises ``PicksFullError`` (a ``ValueError``).
* ``get_archetype_for`` never trusts the file's entry shape: a non-dict
  entry or an unknown primary resolves to the DDragon default, a bad
  secondary is re-derived, a bad source reads as ``default``; each bad key
  warns once.
* RC is the single writer process for the picks file. The in-process cache
  is refreshed by this process's own writes only; a write by another
  process is not seen until this one writes (each write re-reads the file
  first, so it is merged, not lost).
"""
from __future__ import annotations

import json
import logging
import threading
import time
from pathlib import Path
from typing import Optional, TypeVar

from core.ds_onhit_ap_roster import load_onhit_ap_roster
from core.ds_snapshot_cache import Built, still_current
from core.failed_load_gate import FailedLoadGate
from core.polled_json import atomic_write_text
from core.ds_support_route_overrides import load_support_route_overrides

_Row = TypeVar("_Row")

_log = logging.getLogger("rc.archetype_picks")

# Canonical archetype names. Order matters: UI renders left->right in
# this order. Keep stable - the persisted JSON file keys off these strings.
ARCHETYPES: tuple[str, ...] = (
    "carry", "bruiser", "tank", "mage", "assassin", "enchanter",
)
ARCHETYPE_SET = frozenset(ARCHETYPES)

# Archetypes with a real scorer wired today. s209 flipped to all 6 after
# verifying Phases 4-6 shipped (s179 mage->ds.ability, s180 assassin->ds.burst,
# s181 enchanter->ds.hps per CLAUDE.md priorities 34-36). The dispatcher
# routes each archetype to its dedicated scorer; only a kit-less champion
# (all-zero mage / assassin / enchanter ranking) falls back to ds.dps, and a
# kit-less bruiser keeps ds.hybrid but is flagged fell_back.
IMPLEMENTED_SCORERS: frozenset[str] = frozenset({
    "carry", "bruiser", "tank", "mage", "assassin", "enchanter",
})

# DDragon tag -> archetype mapping. Lowercase comparison; unknown tags
# fall through to carry as the safest default (still gives operator
# something to look at).
_TAG_TO_ARCHETYPE: dict[str, str] = {
    "fighter":   "bruiser",
    "mage":      "mage",
    "assassin":  "assassin",
    "marksman":  "carry",
    "tank":      "tank",
    "support":   "enchanter",
}

# Source enum for tracking how a pick was set. Stable strings; UI may
# style differently per source.
SOURCE_DEFAULT     = "default"      # DDragon-tag derived
SOURCE_USER_CS     = "user_cs"      # operator picked in champ-select
SOURCE_USER_INGAME = "user_ingame"  # operator switched mid-match
SOURCE_NUDGE       = "nudge"        # accepted first-purchase-mismatch toast
# DSP3 Cluster-A: resolver-only label for an ARAM win-axis override. NOT a
# saveable operator pick, so deliberately ABSENT from VALID_SOURCES (you cannot
# save_archetype_pick(source="aram_win"); it is only ever returned by the
# default-OFF get_archetype_for(prefer_aram_win_axis=True) seam).
SOURCE_ARAM_WIN    = "aram_win"

VALID_SOURCES: frozenset[str] = frozenset({
    SOURCE_DEFAULT, SOURCE_USER_CS, SOURCE_USER_INGAME, SOURCE_NUDGE,
})
# Sources save_archetype_pick accepts. SOURCE_DEFAULT stays a valid RESOLVER
# label but is not saveable: a persisted override labelled "default" is
# skipped by the nudge evaluator (core/archetype_mismatch.py) as
# not-operator-intent while it still overrides the DDragon default. Use
# clear_archetype_pick to go back to the default.
SAVEABLE_SOURCES: frozenset[str] = VALID_SOURCES - {SOURCE_DEFAULT}

# Archetypes a persisted entry may name for get_archetype_for to return it.
# "onhit" is a dispatcher archetype (ds.onhit) the default path already
# returns for the on-hit-AP roster, so a persisted one is routable too.
_ROUTABLE_ARCHETYPES: frozenset[str] = ARCHETYPE_SET | {"onhit"}

# Store-side champion key rule; mirrors dashboard/routes_archetype.py
# _champion (which strips first; the store refuses an unstripped key).
MAX_CHAMPION_LEN = 64
# Distinct champions the store keeps. The roster is ~170, so this leaves room
# for display-name and id spellings of every champion while bounding the file.
MAX_PICKS = 512

_DATA_DIR = Path(__file__).resolve().parent.parent / "data"
_PICKS_PATH = _DATA_DIR / "cs_archetype_picks.json"
_CHAMPS_PATH = _DATA_DIR / "meta" / "ddragon_champions.json"

# Per-process cache for the DDragon tag lookup. Loaded once; the file
# rotates per patch but `cs_archetype_picks.json` is patch-independent.
_TAGS_CACHE: dict[str, list[str]] | None = None
_KEY_NAME_CACHE: dict[str, str] | None = None
_ID_CACHE: dict[str, str] | None = None
_TAGS_LOCK = threading.Lock()

# RM-439: every cached loader in this module returns its empty value WITHOUT
# caching it when the load fails, retries after the gate's backoff, and warns
# once per failure streak (core/failed_load_gate.py). One gate per cache.
_TAGS_GATE = FailedLoadGate()
_KEY_NAME_GATE = FailedLoadGate()
_ID_GATE = FailedLoadGate()
_PICKS_GATE = FailedLoadGate()
_AXIS_GATE = FailedLoadGate()
_ARAM_OVERRIDE_GATE = FailedLoadGate()

# Per-process cache for the persisted picks. Replaced by this process's own
# writes only: RC is the single writer process, and another process's write
# is not observed until this process writes (each write re-reads the file).
_PICKS_CACHE: dict[str, dict] | None = None
_PICKS_LOCK = threading.Lock()

# Champion keys whose persisted entry was unusable and has already been
# warned about (get_archetype_for runs per tick; warn once, not per read).
# Bounded so a large hand-written file cannot grow it without limit.
_WARNED_BAD_KEYS: set[str] = set()
_MAX_WARNED_KEYS = 512


# --------------------------------------------------------------------------- #
# Damage-axis correction (P6 lolmath build-engine parity)
# --------------------------------------------------------------------------- #
# DDragon class tags encode a champion's ROLE, not the AD-vs-AP axis its kit
# actually scales on, so ``tag_to_archetype`` sent AP-scaling kits to an AD
# scorer: a "Fighter" tag -> bruiser (AD items) on Gwen (0.70 magical), a
# "Marksman" tag -> carry (crit AD) on Teemo (0.81 magical), a "Support" tag ->
# enchanter (AP heal/shield) on Pyke (0.76 physical). The DS build engine then
# built the wrong damage axis. We re-base the DEFAULT archetype against the
# kit's measured split (champions.json ``lolmath.damage_distribution``, the
# ground-truth axis). Operator picks (source != default) are never touched -
# this corrects only the DDragon-tag default, below an explicit pick.
#
# Each damage archetype itemizes one axis; ``tank`` is axis-neutral (resist/HP)
# and is never corrected - a tank kit that deals magic damage still wants
# durability, not a glass-cannon AP pivot (a role decision, not an axis bug).
_ARCHETYPE_AXIS: dict[str, Optional[str]] = {
    "carry": "ad", "bruiser": "ad", "assassin": "ad",
    "mage": "ap", "enchanter": "ap", "tank": None,
}
# The canonical damage archetype to correct an AP kit into. For an AD kit we
# prefer the champion's own secondary class tag when it is already AD (e.g.
# Pyke Support+Assassin -> assassin), else fall back to carry.
_AP_AXIS_ARCHETYPE = "mage"
_AD_AXIS_FALLBACK = "carry"
# A kit axis is only decisive when the dominant share clears both gates; a
# genuine hybrid (~0.50/0.45) stays None so we never flip it on noise.
_AXIS_DOMINANT_MIN = 0.55
_AXIS_MARGIN_MIN = 0.20

# AP burst-assassin override (2026-07-16 AP-axis sweep, Slice A). DDragon tags +
# axis_correct_archetype collapse these AP-kit assassins to `mage` (their tag
# primary is AD-axis - assassin for 6, bruiser for Fighter-tagged Diana - and
# _AP_AXIS_ARCHETYPE == "mage"), landing them on the sustained
# ds.ability scorer (Liandry's-DoT). They are short-window burst assassins; the
# ds.burst scorer already flows the full AP amp pipeline (see burst.py), so route
# them there. Canonical DDragon ids. Only the tag DEFAULT is touched - an operator
# pick (source != default) still wins via get_archetype_for's early return.
# EXCLUDED and why: Kassadin (scaling mana-assassin - his default already leads
# Rabadon's not Liandry's, and neither scorer models his mana core); Sylas (AP
# bruiser - wants sustained Riftmaker, not burst); Vex (ranged control mage).
_AP_ASSASSIN_IDS: frozenset[str] = frozenset({
    "Akali", "Ekko", "Evelynn", "Fizz", "Katarina", "Leblanc", "Diana",
})

_DS_DIR = _DATA_DIR / "daemon_slayer"
# champion-key (+ stripped variants) -> "ad" | "ap"; built from the active
# patch's champions.json. None until first load. Rebuilt when current.txt
# names another patch than the one it was built from (S144-Q-236).
_DAMAGE_AXIS_CACHE: Optional[dict[str, str]] = None
# (patch, map) the axis cache was built from; set with it under _AXIS_LOCK.
_AXIS_BUILT: Built = None
_AXIS_LOCK = threading.Lock()

# DSP3 Cluster-A ARAM archetype-override table (built by
# ops/audit/ds_perm_swarm/build_aram_archetype_override.py from the cross-eval
# rewind-WIN data). champion -> override archetype string. Powers the DEFAULT-OFF
# seam get_archetype_for(prefer_aram_win_axis=True). Cached per process.
_ARAM_OVERRIDE_PATH = Path(__file__).resolve().parent / "aram_archetype_override.json"
_ARAM_OVERRIDE_CACHE: Optional[dict[str, str]] = None
_ARAM_OVERRIDE_LOCK = threading.Lock()


def _axis_from_distribution(dd: dict) -> Optional[str]:
    """Return ``"ad"`` / ``"ap"`` for a decisive damage split, else ``None``."""
    try:
        mag = float(dd.get("magical") or 0.0)
        phys = float(dd.get("physical") or 0.0)
    except (TypeError, ValueError):
        return None
    dom, oth, label = (mag, phys, "ap") if mag >= phys else (phys, mag, "ad")
    if dom >= _AXIS_DOMINANT_MIN and (dom - oth) >= _AXIS_MARGIN_MIN:
        return label
    return None


# A patch token is joined onto _DS_DIR, so a separator, a drive colon or a
# parent reference would point the read elsewhere; it is refused (same set as
# core/build_planner/champ_kit_data.py and core/aram_item_interaction.py,
# RM-2017). The pointer is read utf-8-sig: a PowerShell 5.1 -Encoding UTF8
# write leaves a BOM that a plain utf-8 read keeps inside the token, so
# champions.json went "missing".
_PATCH_FORBIDDEN = ("/", "\\", ":", "..")


def _resolve_ds_patch() -> Optional[str]:
    """Active DS patch from ``data/daemon_slayer/current.txt`` (blank / refused -> ``None``)."""
    try:
        txt = (_DS_DIR / "current.txt").read_text(encoding="utf-8-sig").strip()
    # UnicodeDecodeError is a ValueError, not an OSError (RM-291A).
    except (OSError, ValueError):
        return None
    if not txt or any(bad in txt for bad in _PATCH_FORBIDDEN):
        return None
    return txt


def _load_damage_axes() -> dict[str, str]:
    """Build champion-key -> kit damage axis from the patch champions.json.

    Keys mirror ``_load_champion_tags`` (display name, DDragon id, apostrophe /
    space stripped variants) so a caller passing either form resolves.
    Fail-soft to ``{}`` (no correction) on any read/parse error.

    A map built from another patch than current.txt names now is rebuilt
    with no reset call; while that rebuild fails or backs off, and while the
    pointer is unreadable, the map already loaded is served (S144-Q-236).
    """
    global _DAMAGE_AXIS_CACHE, _AXIS_BUILT
    with _AXIS_LOCK:
        loaded = _DAMAGE_AXIS_CACHE
        if still_current(loaded, _AXIS_BUILT, _resolve_ds_patch):
            return loaded
        fallback = loaded if loaded is not None else {}
        if not _AXIS_GATE.should_attempt():
            return fallback
        out: dict[str, str] = {}
        patch = _resolve_ds_patch()
        if not patch:
            if _AXIS_GATE.record_failure():
                _log.warning(
                    "archetype_picks: %s unreadable - no axis correction",
                    _DS_DIR / "current.txt",
                )
            return fallback
        path = _DS_DIR / patch / "champions.json"
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            data = raw.get("data", raw)
            for entry in data.values():
                if not isinstance(entry, dict):
                    continue
                dd = (entry.get("lolmath") or {}).get("damage_distribution") or {}
                axis = _axis_from_distribution(dd)
                if not axis:
                    continue
                for key in (entry.get("name"), entry.get("id")):
                    if not key:
                        continue
                    out[key] = axis
                    out[key.replace("'", "")] = axis
                    out[key.replace(" ", "")] = axis
                    out[key.replace("'", "").replace(" ", "")] = axis
        except FileNotFoundError:
            if _AXIS_GATE.record_failure():
                _log.warning("archetype_picks: %s missing - no axis correction", path)
            return fallback
        except Exception as exc:  # noqa: BLE001 - fail-soft, defaults stay tag-based
            if _AXIS_GATE.record_failure():
                _log.warning("archetype_picks: damage-axis load failed: %s", exc)
            return fallback
        _AXIS_GATE.record_success()
        _DAMAGE_AXIS_CACHE = out
        _AXIS_BUILT = (patch, out)
        return out


def kit_damage_axis(champion: str) -> Optional[str]:
    """Return the champion's decisive kit damage axis (``"ad"`` / ``"ap"``) or
    ``None`` when unknown / a genuine hybrid. Public for tests + diagnostics."""
    if not champion:
        return None
    return _by_champion(_load_damage_axes(), champion)


def _invalidate_axis_cache() -> None:
    """Drop the axis cache so the next read re-pulls (test seam; a flip needs no call)."""
    global _DAMAGE_AXIS_CACHE, _AXIS_BUILT
    with _AXIS_LOCK:
        _DAMAGE_AXIS_CACHE = None
        _AXIS_BUILT = None
        _AXIS_GATE.reset()


def _load_aram_overrides() -> dict[str, str]:
    """Map champion -> ARAM win-axis override archetype. Fail-soft ``{}`` on any
    missing/parse error (no override -> the kit default stands)."""
    global _ARAM_OVERRIDE_CACHE
    with _ARAM_OVERRIDE_LOCK:
        if _ARAM_OVERRIDE_CACHE is not None:
            return _ARAM_OVERRIDE_CACHE
        if not _ARAM_OVERRIDE_GATE.should_attempt():
            return {}
        out: dict[str, str] = {}
        try:
            raw = json.loads(_ARAM_OVERRIDE_PATH.read_text(encoding="utf-8"))
            for champ, entry in (raw.get("champions") or {}).items():
                ov = (entry or {}).get("override")
                if champ and ov in ARCHETYPE_SET:
                    out[champ] = ov
        except FileNotFoundError:
            if _ARAM_OVERRIDE_GATE.record_failure():
                _log.warning(
                    "archetype_picks: %s missing - no ARAM overrides",
                    _ARAM_OVERRIDE_PATH,
                )
            return {}
        except Exception as exc:  # noqa: BLE001 - fail-soft, kit default stands
            if _ARAM_OVERRIDE_GATE.record_failure():
                _log.warning("archetype_picks: ARAM override load failed: %s", exc)
            return {}
        _ARAM_OVERRIDE_GATE.record_success()
        _ARAM_OVERRIDE_CACHE = out
        return out


def _invalidate_aram_overrides_cache() -> None:
    """Drop the ARAM-override cache so the next read re-pulls. Used by tests."""
    global _ARAM_OVERRIDE_CACHE
    with _ARAM_OVERRIDE_LOCK:
        _ARAM_OVERRIDE_CACHE = None
        _ARAM_OVERRIDE_GATE.reset()


def aram_archetype_override(champion: str) -> Optional[str]:
    """Return the WIN-anchored ARAM override archetype for ``champion`` or None.

    Public for tests + the (live-gated) consumer. None when the champ has no
    Cluster-A override or the table is unavailable. See
    ``ops/audit/ds_perm_swarm/build_aram_archetype_override.py``.
    """
    if not champion:
        return None
    return _by_champion(_load_aram_overrides(), champion)


def axis_correct_archetype(champion: str, primary: str, tags: list[str]) -> str:
    """Return ``primary`` re-based onto the kit damage axis, or unchanged.

    Only a damage archetype on the OPPOSITE axis to a decisive kit is
    corrected; tank (axis-neutral), unknown kits, and already-aligned
    archetypes pass through untouched.
    """
    kit = kit_damage_axis(champion)
    cur = _ARCHETYPE_AXIS.get(primary)
    if not kit or cur is None or cur == kit:
        return primary
    if kit == "ap":
        return _AP_AXIS_ARCHETYPE
    # kit == "ad": prefer an already-AD secondary class tag, else carry.
    if len(tags) >= 2:
        sec = tag_to_archetype(tags[1])
        if _ARCHETYPE_AXIS.get(sec) == "ad":
            return sec
    return _AD_AXIS_FALLBACK


def tag_to_archetype(tag: str) -> str:
    """Map a single DDragon tag to the canonical archetype name.

    Returns "carry" for unknown tags - safest fallback (auto-attack DPS
    is the most-tested scorer). Callers that want strict behavior should
    check ``tag.lower() in _TAG_TO_ARCHETYPE`` first.
    """
    return _TAG_TO_ARCHETYPE.get((tag or "").strip().lower(), "carry")


def _load_champion_tags() -> dict[str, list[str]]:
    """Build champion-id -> tags map from ``ddragon_champions.json``.

    Keys are DDragon IDs (``"Aatrox"``, ``"MonkeyKing"``) plus display
    names (``"Wukong"``) plus stripped variants (``"Kai'Sa"`` -> also
    ``"KaiSa"``). Mirror of ``core.defensive_picks._load_champ_info`` so
    callers passing a display name from coaching_data.json resolve cleanly.
    """
    global _TAGS_CACHE
    with _TAGS_LOCK:
        if _TAGS_CACHE is not None:
            return _TAGS_CACHE
        if not _TAGS_GATE.should_attempt():
            return {}
        out: dict[str, list[str]] = {}
        try:
            raw = json.loads(_CHAMPS_PATH.read_text(encoding="utf-8"))
            data = raw.get("data", raw)
            for entry in data.values():
                if not isinstance(entry, dict):
                    continue
                tags = list(entry.get("tags") or [])
                for key in (entry.get("name"), entry.get("id")):
                    if not key:
                        continue
                    out[key] = tags
                    out[key.replace("'", "")] = tags
                    out[key.replace(" ", "")] = tags
                    out[key.replace("'", "").replace(" ", "")] = tags
        except FileNotFoundError:
            if _TAGS_GATE.record_failure():
                _log.warning("archetype_picks: %s missing - defaults will use carry", _CHAMPS_PATH)
            return {}
        except Exception as exc:  # noqa: BLE001
            if _TAGS_GATE.record_failure():
                _log.warning("archetype_picks: tags load failed: %s", exc)
            return {}
        _TAGS_GATE.record_success()
        _TAGS_CACHE = out
        return out


def champion_name_by_key(key) -> str:
    """Resolve a numeric DDragon champion key (51 / "51") to its display
    name ("Caitlyn"). Returns "" on no-pick (0 / None / "") or load
    failure. Used by the state-builder to turn the champ-select
    ``my_champion`` (a numeric championId) into a name for archetype
    lookup (item 244 - the SR/draft payload carries no local_pick name).
    """
    global _KEY_NAME_CACHE
    if key in (None, "", 0, "0"):
        return ""
    with _TAGS_LOCK:
        if _KEY_NAME_CACHE is None:
            if not _KEY_NAME_GATE.should_attempt():
                return ""
            m: dict[str, str] = {}
            try:
                raw = json.loads(_CHAMPS_PATH.read_text(encoding="utf-8"))
                data = raw.get("data", raw)
                for entry in data.values():
                    if not isinstance(entry, dict):
                        continue
                    k = entry.get("key")
                    nm = entry.get("name") or entry.get("id")
                    if k is not None and nm:
                        m[str(k)] = str(nm)
            except FileNotFoundError:
                if _KEY_NAME_GATE.record_failure():
                    _log.warning(
                        "archetype_picks: %s missing - champion_name_by_key empty",
                        _CHAMPS_PATH,
                    )
                return ""
            except Exception as exc:  # noqa: BLE001 - fail-soft resolver
                if _KEY_NAME_GATE.record_failure():
                    _log.warning("archetype_picks: key->name load failed: %s", exc)
                return ""
            _KEY_NAME_GATE.record_success()
            _KEY_NAME_CACHE = m
        return _KEY_NAME_CACHE.get(str(key), "")


def _with_casefold_keys(ids: dict[str, str]) -> dict[str, str]:
    """Add each key casefolded: Match-V5 and the LCU serve "FiddleSticks"."""
    # The exact forms go last, so none of them is ever remapped.
    return {key.casefold(): cid for key, cid in ids.items()} | ids


def canonical_champion_id(name: str) -> str:
    """Resolve any champion name-form to its canonical DDragon id.

    Accepts a Live Client display name ("Tahm Kench", "Nunu & Willump",
    "Wukong"), a canonical DDragon id ("TahmKench", "MonkeyKing"), or an
    apostrophe / space stripped variant ("KaiSa"), or any of those in
    another casing (the Match-V5 "FiddleSticks"); returns the canonical
    DDragon id ("TahmKench", "MonkeyKing", "Kaisa"). Returns the input
    unchanged when unknown, so a canonical id passes through and an
    unresolved name fail-softs to a 0.0 downstream score. Built from
    ``ddragon_champions.json`` (same loader pattern as
    ``_load_champion_tags``), cached per process. Used by the live
    ally-amplification peel consumer (routes_peel_priority) to bridge
    Live Client display names to the DS engine's canonical-id registries.
    """
    if not name:
        return ""
    global _ID_CACHE
    with _TAGS_LOCK:
        if _ID_CACHE is None:
            if not _ID_GATE.should_attempt():
                return name
            m: dict[str, str] = {}
            try:
                raw = json.loads(_CHAMPS_PATH.read_text(encoding="utf-8"))
                data = raw.get("data", raw)
                for entry in data.values():
                    if not isinstance(entry, dict):
                        continue
                    cid = entry.get("id")
                    if not cid:
                        continue
                    for key in (entry.get("name"), entry.get("id")):
                        if not key:
                            continue
                        m[key] = cid
                        m[key.replace("'", "")] = cid
                        m[key.replace(" ", "")] = cid
                        m[key.replace("'", "").replace(" ", "")] = cid
            except FileNotFoundError:
                if _ID_GATE.record_failure():
                    _log.warning(
                        "archetype_picks: %s missing - canonical_champion_id "
                        "passthrough", _CHAMPS_PATH,
                    )
                return name
            except Exception as exc:  # noqa: BLE001 - fail-soft resolver
                if _ID_GATE.record_failure():
                    _log.warning("archetype_picks: id map load failed: %s", exc)
                return name
            _ID_GATE.record_success()
            _ID_CACHE = _with_casefold_keys(m)
        return _ID_CACHE.get(name) or _ID_CACHE.get(str(name).casefold(), name)


def _by_champion(table: dict[str, _Row], champion: str) -> _Row | None:
    """Return the row for ``champion`` as written, else under its DDragon id."""
    row = table.get(champion)
    return table.get(canonical_champion_id(champion)) if row is None else row


def default_for_champion(champion: str) -> tuple[str, str]:
    """Return ``(primary, secondary)`` from DDragon tags.

    ``primary`` comes from ``tags[0]``; ``secondary`` from ``tags[1]``
    if present and distinct, else from the next-most-likely archetype
    by simple heuristic (Fighter -> Tank, Mage -> Assassin, etc.).
    Unknown champion -> ``("carry", "bruiser")``.
    """
    if not champion:
        return ("carry", "bruiser")
    tags = _by_champion(_load_champion_tags(), champion) or []
    if not tags:
        return ("carry", "bruiser")
    primary = tag_to_archetype(tags[0])
    secondary: str
    if len(tags) >= 2:
        secondary = tag_to_archetype(tags[1])
        if secondary == primary:
            secondary = _fallback_secondary(primary)
    else:
        secondary = _fallback_secondary(primary)
    # P6: re-base the tag default onto the kit damage axis when they conflict
    # (e.g. Fighter-tagged Gwen scales AP). Surface the role-based archetype as
    # the alt-view so the operator can flip back in one tap.
    corrected = axis_correct_archetype(champion, primary, tags)
    if corrected != primary:
        secondary = primary
        primary = corrected
    # Slice C (RM-84): Support-tag champions whose real build is NOT heal/shield
    # throughput. tag_to_archetype("Support") == "enchanter" routes all 18 of
    # them to ds.hps, and the axis correction above cannot see an AP-vs-AP
    # (Morgana) or axis-neutral (Thresh/Rakan/Taric/Bard) misroute - it only
    # resolves AD-vs-AP, which is why Pyke and Senna are already correct and are
    # deliberately NOT in the roster. Applied after the axis correction so it can
    # never undo it. Fail-soft: empty roster -> byte-identical.
    _support_route = load_support_route_overrides().get(canonical_champion_id(champion))
    if _support_route is None:
        _support_route = load_support_route_overrides().get(champion)
    if _support_route is not None:
        return _support_route
    # Slice A: curated AP burst-assassins are collapsed to mage by the tag path +
    # axis correction; force them onto the assassin (ds.burst) scorer. Surface the
    # would-be mage archetype as the alt-view so the operator can flip back.
    if canonical_champion_id(champion) in _AP_ASSASSIN_IDS:
        return ("assassin", "mage")
    # Slice B: on-hit-AP champs (Gwen / Kayle / Kog'Maw-AP) route to the ds.onhit
    # scorer by default; surface the role-based archetype as the alt-view so the
    # operator can flip back in one tap. Roster is live-calibrated (Task 9) and
    # disjoint from _AP_ASSASSIN_IDS. Fail-soft: empty roster -> byte-identical.
    if canonical_champion_id(champion) in load_onhit_ap_roster():
        return ("onhit", primary if primary != "onhit" else secondary)
    return (primary, secondary)


def _fallback_secondary(primary: str) -> str:
    """When DDragon gives only one tag, pick a sensible alt-view.

    Heuristic mappings - not load-bearing; operator overrides via UI.
    """
    return {
        "carry":     "bruiser",
        "bruiser":   "tank",
        "tank":      "bruiser",
        "mage":      "assassin",
        "assassin":  "mage",
        "enchanter": "mage",
    }.get(primary, "bruiser")


def _load_picks() -> dict[str, dict]:
    """Load the persisted per-champion pick map. ``{}`` on missing/error."""
    global _PICKS_CACHE
    with _PICKS_LOCK:
        if _PICKS_CACHE is not None:
            return _PICKS_CACHE
        if not _PICKS_GATE.should_attempt():
            return {}
        try:
            if not _PICKS_PATH.exists():
                # Gitignored and absent in a fresh clone: NO picks is the
                # normal state, a legitimate cacheable empty - not a failure.
                _PICKS_GATE.record_success()
                _PICKS_CACHE = {}
                return _PICKS_CACHE
            data = json.loads(_PICKS_PATH.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                if _PICKS_GATE.record_failure():
                    _log.warning(
                        "archetype_picks: %s not a dict (%s) - ignoring",
                        _PICKS_PATH, type(data).__name__,
                    )
                return {}
        except Exception as exc:  # noqa: BLE001
            if _PICKS_GATE.record_failure():
                _log.warning("archetype_picks: load failed: %s", exc)
            return {}
        _PICKS_GATE.record_success()
        _PICKS_CACHE = data
        return _PICKS_CACHE


def _invalidate_picks_cache() -> None:
    """Drop the cache so the next read re-pulls from disk. Used by tests."""
    global _PICKS_CACHE
    with _PICKS_LOCK:
        _PICKS_CACHE = None
        _PICKS_GATE.reset()
        _WARNED_BAD_KEYS.clear()


def _champion_problem(champion) -> Optional[str]:
    """Why ``champion`` cannot be a stored pick key, or None when it can.

    The text never contains the value (it can be caller-chosen bytes)."""
    if not isinstance(champion, str):
        return f"champion must be a string, got {type(champion).__name__}"
    if not champion.strip():
        return "champion must be a non-empty string"
    if champion != champion.strip():
        return "champion must not carry leading or trailing whitespace"
    if len(champion) > MAX_CHAMPION_LEN:
        return f"champion must be at most {MAX_CHAMPION_LEN} characters"
    if not champion.isprintable():
        return "champion must contain printable characters only"
    return None


def _atomic_write_picks(picks: dict[str, dict]) -> None:
    """Atomic replace via the shared ``core.polled_json`` writer."""
    atomic_write_text(
        _PICKS_PATH,
        json.dumps(picks, ensure_ascii=False, indent=2, sort_keys=True),
    )


def save_archetype_pick(
    champion: str,
    primary: str,
    secondary: Optional[str] = None,
    source: str = SOURCE_USER_CS,
) -> dict:
    """Persist an operator-chosen pick. Returns the stored entry.

    Raises ``ValueError`` (nothing written) on an unusable champion key
    (``_champion_problem``), an invalid archetype, or a source outside
    ``SAVEABLE_SOURCES``. Raises ``PicksFullError`` (a ``ValueError``,
    nothing written) when ``champion`` is new and ``MAX_PICKS`` are already
    stored - checked under ``_PICKS_LOCK`` against the re-read file, so
    concurrent saves cannot overshoot it. Raises ``PicksReadError`` (nothing
    written) when the existing picks file cannot be read - RM-444.
    """
    problem = _champion_problem(champion)
    if problem is not None:
        raise ValueError(problem)
    if not isinstance(primary, str) or primary not in ARCHETYPE_SET:
        raise ValueError(
            f"primary must be one of {sorted(ARCHETYPE_SET)}, got {primary!r}"
        )
    if secondary is not None and (
            not isinstance(secondary, str) or secondary not in ARCHETYPE_SET):
        raise ValueError(
            f"secondary must be one of {sorted(ARCHETYPE_SET)} or None, got {secondary!r}"
        )
    if not isinstance(source, str) or source not in SAVEABLE_SOURCES:
        raise ValueError(
            f"source must be one of {sorted(SAVEABLE_SOURCES)}, got {source!r}"
        )

    # Resolve secondary if not provided - keep the default semantics.
    if secondary is None:
        _, default_secondary = default_for_champion(champion)
        secondary = default_secondary if default_secondary != primary else _fallback_secondary(primary)

    entry = {
        "champion":  champion,
        "primary":   primary,
        "secondary": secondary,
        "source":    source,
        "set_at":    _now_iso(),
    }

    with _PICKS_LOCK:
        # Reload to merge with any out-of-process updates.
        picks = _read_picks_locked()
        if champion not in picks and len(picks) >= MAX_PICKS:
            _log.warning(
                "archetype_picks: %d picks stored (cap %d), new champion "
                "refused", len(picks), MAX_PICKS)
            raise PicksFullError(
                f"{len(picks)} picks stored (cap {MAX_PICKS}); clear one first")
        picks[champion] = entry
        _atomic_write_picks(picks)
        global _PICKS_CACHE
        _PICKS_CACHE = picks
    return entry


class PicksFullError(ValueError):
    """A NEW champion was refused because ``MAX_PICKS`` are stored.

    A ``ValueError`` so a caller that maps ValueError to a client error
    still answers 4xx; ``dashboard/routes_archetype.py`` maps it to 409.
    Re-saving or clearing an existing champion is never refused.
    """


class PicksReadError(RuntimeError):
    """The picks file exists but could not be read as a map (RM-444).

    Raised by the WRITE paths (``save_archetype_pick`` /
    ``clear_archetype_pick``) instead of writing over a file whose current
    contents are unknown. The read path (``_load_picks``) stays fail-soft.
    """


def _read_picks_locked() -> dict[str, dict]:
    """Pull picks from disk while holding ``_PICKS_LOCK``. Helper for the
    write paths - we can't call ``_load_picks`` recursively because it
    acquires the same lock.

    RM-444: ``{}`` ONLY when the file is absent (fresh clone, or it vanished
    between check and read). A file that exists but fails to read or parse,
    or parses to a non-dict, raises ``PicksReadError`` - pre-fix it returned
    ``{}`` and the caller wrote that empty map plus one pick over the file,
    destroying every prior pick. The unreadable file is left untouched so it
    can be recovered by hand."""
    try:
        raw = _PICKS_PATH.read_text(encoding="utf-8")
    except FileNotFoundError:
        return {}
    except Exception as exc:
        _log.warning(
            "archetype_picks: re-read failed, refusing to write: %s", exc)
        raise PicksReadError(f"picks file unreadable: {exc}") from exc
    try:
        data = json.loads(raw)
    except Exception as exc:
        _log.warning(
            "archetype_picks: re-read undecodable, refusing to write: %s", exc)
        raise PicksReadError(f"picks file undecodable: {exc}") from exc
    if not isinstance(data, dict):
        _log.warning(
            "archetype_picks: re-read not a dict (%s), refusing to write",
            type(data).__name__)
        raise PicksReadError(
            f"picks file is {type(data).__name__}, not a map")
    return data


def _now_iso() -> str:
    """UTC timestamp in ISO-8601, trimmed to seconds. Used in the
    ``set_at`` field so the dashboard can age out stale picks if needed."""
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def get_archetype_for(champion: str, prefer_aram_win_axis: bool = False) -> dict:
    """Return the merged pick for ``champion``.

    Shape:
        {
            "champion":  "Aatrox",
            "primary":   "bruiser",
            "secondary": "tank",
            "source":    "default" | "user_cs" | "user_ingame" | "nudge" | "aram_win",
            "set_at":    "2026-05-12T14:30:00Z"  # only when source != default
        }

    Blank ``champion`` returns the safe fallback (carry/bruiser, default).

    DSP3 Cluster-A seam (DEFAULT-OFF): when ``prefer_aram_win_axis`` is True and
    the champ has a rewind-WIN-anchored ARAM override that diverges from the kit
    default, the override is surfaced as primary (kit default drops to secondary,
    source=``aram_win``). Byte-identical when False. An operator pick is NEVER
    re-based - only the kit-tag default. The live default-ON flip is EXCLUDED
    (docs/LIVE_GAME_GATED_SYNC.md); do not flip blind.
    """
    if not champion or not isinstance(champion, str):
        return {
            "champion":  "",
            "primary":   "carry",
            "secondary": "bruiser",
            "source":    SOURCE_DEFAULT,
        }
    picks = _load_picks()
    if champion in picks:
        entry = _usable_entry(champion, picks[champion])
        if entry is not None:
            return entry
    primary, secondary = default_for_champion(champion)
    source = SOURCE_DEFAULT
    if prefer_aram_win_axis:
        override = aram_archetype_override(champion)
        if override and override in ARCHETYPE_SET and override != primary:
            secondary = primary
            primary = override
            source = SOURCE_ARAM_WIN
    return {
        "champion":  champion,
        "primary":   primary,
        "secondary": secondary,
        "source":    source,
    }


def _warn_bad_entry(champion: str, why: str) -> None:
    """Warn once per champion key about an unusable persisted entry."""
    if champion in _WARNED_BAD_KEYS:
        return
    if len(_WARNED_BAD_KEYS) >= _MAX_WARNED_KEYS:
        # Full: stay quiet rather than warn per read for every further key.
        return
    _WARNED_BAD_KEYS.add(champion)
    _log.warning("archetype_picks: unusable persisted pick for %r: %s",
                 champion[:MAX_CHAMPION_LEN], why)


def _usable_entry(champion: str, raw) -> Optional[dict]:
    """Return a copy of the persisted ``raw`` entry fit to hand to a
    consumer, or None when it cannot stand as an override.

    None (the caller resolves the DDragon default) when ``raw`` is not a
    dict or its primary is not a routable archetype. A bad or missing
    secondary is re-derived the way ``save_archetype_pick`` derives it; a
    bad source reads as ``default``; a missing champion is filled in. A
    well-formed entry comes back equal to what is on disk."""
    if not isinstance(raw, dict):
        _warn_bad_entry(champion,
                        f"entry is {type(raw).__name__} - using the default")
        return None
    primary = raw.get("primary")
    if not isinstance(primary, str) or primary not in _ROUTABLE_ARCHETYPES:
        _warn_bad_entry(champion, "primary is not an archetype - using the default")
        return None
    entry = dict(raw)
    entry.setdefault("champion", champion)
    secondary = entry.get("secondary")
    if not isinstance(secondary, str) or secondary not in _ROUTABLE_ARCHETYPES:
        _warn_bad_entry(champion, "secondary is not an archetype - re-derived")
        _, default_secondary = default_for_champion(champion)
        entry["secondary"] = (default_secondary if default_secondary != primary
                              else _fallback_secondary(primary))
    if "source" not in entry:
        entry["source"] = SOURCE_DEFAULT
    elif not isinstance(entry["source"], str) or entry["source"] not in VALID_SOURCES:
        _warn_bad_entry(champion, "source is not a known source - read as default")
        entry["source"] = SOURCE_DEFAULT
    return entry


def list_archetype_picks() -> dict[str, dict]:
    """Return a copy of the full persisted map, entries copied too (as on
    disk, unvalidated - ``get_archetype_for`` is the validating reader).
    Read-only - mutating the result changes neither the file nor the cache
    the resolver reads (we re-read on save)."""
    return {k: (dict(v) if isinstance(v, dict) else v)
            for k, v in _load_picks().items()}


def clear_archetype_pick(champion: str) -> bool:
    """Delete the persisted pick for ``champion`` so the next read falls
    back to the DDragon-tag default. Returns True if a pick was removed;
    False for a blank or non-string champion or one with no pick.
    Useful for the UI's "reset to default" button + tests. Raises
    ``PicksReadError`` (nothing written) when the file cannot be read."""
    if not champion or not isinstance(champion, str):
        return False
    with _PICKS_LOCK:
        picks = _read_picks_locked()
        if champion not in picks:
            return False
        del picks[champion]
        _atomic_write_picks(picks)
        global _PICKS_CACHE
        _PICKS_CACHE = picks
    return True
