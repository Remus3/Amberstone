"""Fetch and cache a TFT set's reduced game-data extract at runtime."""
# tft/setdata_cache.py - s182 S1, rulings R5.
#
# WHY: RC reads a set's units, trait breakpoints and item recipes from the
# tracked data/meta/tft_set<N>_cdragon.json. Set 19 went live while
# CommunityDragon had no TFTSet19 mutator (measured 2026-12-06: latest 16.23,
# pbe 16.24), so there is no extract to commit - and committing Riot text is an
# open licence question (BACKLOG RM-925, route c = runtime fetch into
# gitignored state). This module fetches the extract at runtime into
# data/tft/setdata/tft_set<N>_cdragon.json (gitignored via data/tft/; read by
# tft/tft_set.py, which unions it with data/meta and lets a tracked file win
# for the same N).
#
# SOURCE CHAIN, first COMPLETE source wins, else the best partial:
#   1. cdragon: raw.communitydragon.org/latest/cdragon/tft/en_us.json, only
#      when it carries a TFTSet<N> mutator (today it does not for N = 19);
#   2. lcu: the running League client's lol-game-data (passive GET through the
#      existing tft/assets/icon_cache.py LcuSource: tftchampions-teamplanner,
#      tftchampions, tfttraits, tftitems). The standalone TFTClient exposes no
#      lockfile (measured 2026-12-06), so this needs the League client;
#   3. ddragon: ddragon.leagueoflegends.com tft-champion / tft-trait /
#      tft-item / tft-augments - ids, names and costs ONLY (`_complete` false:
#      units carry no traits and traits no breakpoints, so no trait comp can
#      be computed from it).
#
# THE EXTRACT keeps the key shape the tracked Set 18 file uses where RC reads
# it (units, traits, items, augments, plus champions / unit_costs /
# unit_traits / all_traits for tft_set.roster / trait_names) and drops every
# prose field (desc, tooltips, ability text): RM-925 hygiene, and nothing here
# needs the words. Header keys: _set, _source (names the party), _origin,
# _complete, _content_version, _fetched, and _names_carousel: true when a raw
# augment description names carousel rounds (the fact, never the text; the key
# is absent otherwise, and always absent from the lcu source). tft_prompt.py
# reads it (S144-R-242).
#
# LCU SHAPES: the field spellings measured in icon_cache.py (planner rows
# character_id, tfttraits trait_id / set / icon_path, tftitems nameId) are
# certain; the rest (planner cost / traits, record rarity / traits, tfttraits
# display_name / conditional_trait_sets[].min_units, tftitems from / id /
# isAugment) come from the rulings and are parsed tolerantly. The rarity ->
# cost map is an assumption tested only against a fixture re-encoded from the
# tracked Set 18 extract. Re-measure against a live client.
#
# No network at import. fetch is injectable (kind, url_or_path) -> bytes so
# tests never touch the network. CLI: python -m tft.setdata_cache --set N
from __future__ import annotations

import argparse
import functools
import http.client
import importlib.util
import json
import logging
import operator
import re
import sqlite3
import sys
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING

from core import polled_json
from lib.wiki_consent import WikiFetchRefused, open_consented
from tft import tft_set
from tft.assets import icon_cache

if TYPE_CHECKING:
    from collections.abc import Callable
    from types import ModuleType

logger = logging.getLogger("rc.tft.setdata")

ROOT = Path(__file__).resolve().parent.parent

SOURCES = ("cdragon", "lcu", "ddragon")
CDRAGON_TFT_URL = "https://raw.communitydragon.org/latest/cdragon/tft/en_us.json"
CDRAGON_META_URL = "https://raw.communitydragon.org/latest/content-metadata.json"
DDRAGON_VERSIONS_URL = "https://ddragon.leagueoflegends.com/api/versions.json"
DDRAGON_DOC_URL = (
    "https://ddragon.leagueoflegends.com/cdn/{version}/data/en_US/{doc}.json"
)
LCU_DOC_PATH = "/lol-game-data/assets/v1/{doc}"
USER_AGENT = "Amberstone/tft-setdata-cache/1.0"
MAX_DOC_BYTES = 40 * 1024 * 1024
HTTP_TIMEOUT_S = 60.0
HTTPS_PREFIX = "https://"
CDRAGON_BRANCH = "latest"

SOURCE_TEXT = {
    "cdragon": "CommunityDragon cdragon/tft/en_us.json (game data mirror; "
               "terms: CommunityDragon's, Riot's underneath - see NOTICE)",
    "lcu": "Riot (League client game data) lol-game-data assets, "
           "passive local GET",
    "ddragon": "Riot Data Dragon tft-champion / tft-trait / tft-item / "
               "tft-augments (ids, names and costs only)",
    "riot-patch-notes": "Riot TFT set overview and patch notes (facts only: "
                        "trait membership and breakpoints)",
}

# s182 C4c gap fills of a PARTIAL extract (see overlay_patchnotes,
# borrow_recipes and tft/setdata_infer.py). Each fills only EMPTY fields and
# labels every field it fills with a `<field>_source` key; `_overlays` lists
# the fills applied, in order.
PATCHNOTES_NAME = "tft_set{n}_patchnotes.json"
PATCHNOTES_ORIGIN = "riot-patch-notes"
VALIDATION_NAME = "tft_set{n}_validation.json"
PATCHNOTES_SUFFIX = "+" + PATCHNOTES_ORIGIN
BORROWED_RECIPE = "borrowed-set{m}-recipe"
_NAME_SWAPS = (("radiant ", "prismatic "), ("prismatic ", "radiant "))
NAMES_CAROUSEL = "_names_carousel"
_CARRY_HEADERS = (
    "_overlays", "_patch_notes", "_trait_coverage", "_inferred", NAMES_CAROUSEL,
)

# Assumed LCU rarity -> shop cost (UNMEASURED live; see the notes above).
RARITY_COST = {0: 1, 1: 2, 2: 3, 3: 4, 4: 5}
MIN_COST = 1
MAX_COST = 5

_HTTP_KINDS = frozenset({"cdragon", "ddragon"})
_SOURCE_ERRORS = (
    OSError, ValueError, TypeError, KeyError, AttributeError, ImportError,
    RecursionError, http.client.HTTPException, WikiFetchRefused,
)

_MSG_NO_CLIENT = "no League client lockfile"
_MSG_NO_DOC = "League client returned no document"
_MSG_NO_BYTES = "fetch returned no bytes"
_MSG_TOO_BIG = "response over the size cap"
_MSG_NO_FETCHER = "cannot load scripts/fetch_cdragon_tft.py"
_MSG_NO_VERSION = "no usable Data Dragon version"
_MSG_NOT_HTTPS = "refusing a non-https url"

# A Data Dragon release is dotted digits (16.23.1). versions.json is remote
# input and its first entry goes into every document url, so anything else
# ("16.23.1/../x", "16.23.1?q", the old "lolpatch_3.7") is refused (S144-T-2919).
_DDRAGON_VERSION_RE = re.compile(r"\d{1,4}(?:\.\d{1,4}){1,3}")

_UNIT_KEY = operator.itemgetter("cost", "name", "apiName")
_TRAIT_KEY = operator.itemgetter("name", "apiName")
_API_KEY = operator.itemgetter("apiName")


@dataclass
class _Build:
    n: int
    origin: str
    complete: bool
    units: list
    traits: list
    items: list
    augments: list
    version: object = None
    fetched: object = None


def _today() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def _int(value: object) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value


def _str(value: object) -> str:
    return value.strip() if isinstance(value, str) else ""


def _rows(value: object) -> list:
    if not isinstance(value, list):
        return []
    return [r for r in value if isinstance(r, dict)]


def _first_str(row: dict, *keys: str) -> str:
    for key in keys:
        s = _str(row.get(key))
        if s:
            return s
    return ""


def _strings(value: object) -> list:
    if not isinstance(value, list):
        return []
    return [s for s in (_str(v) for v in value) if s]


def _shop_cost(value: object) -> int | None:
    n = _int(value)
    return n if n is not None and MIN_COST <= n <= MAX_COST else None


def _breakpoints(values: object) -> list:
    if not isinstance(values, list):
        return []
    return sorted({b for b in map(_int, values) if b is not None and b > 0})


def _has_trait_data(units: list, traits: list) -> bool:
    return any(u["traits"] for u in units) and any(t["breakpoints"] for t in traits)


def _carousel_fact(rows: list, text_key: str) -> dict:
    # {NAMES_CAROUSEL: True} when an augment's text names carousel rounds, else
    # {}: no mention is not proof that the set has none, so false is never
    # written.
    if any("carousel" in _str(r.get(text_key)).lower() for r in rows):
        return {NAMES_CAROUSEL: True}
    return {}


def _source_text(origin: str) -> str:
    if origin in SOURCE_TEXT:
        return SOURCE_TEXT[origin]
    return " + ".join(SOURCE_TEXT.get(p, p) for p in origin.split("+"))


def _finish(b: _Build) -> dict:
    # Assemble the extract: header, the four lists and the roster mirrors.
    units = sorted(b.units, key=_UNIT_KEY)
    traits = sorted(b.traits, key=_TRAIT_KEY)
    champions = sorted({u["name"] for u in units})
    unit_costs: dict = {}
    unit_traits: dict = {}
    for u in units:
        unit_costs.setdefault(u["name"], u["cost"])
        # S144-R-79: a name two units share (Set 19 Akali) keeps only the traits
        # both have, so a reader with a name alone never credits one of them
        # with the other's trait.
        shared = unit_traits.get(u["name"], u["traits"])
        unit_traits[u["name"]] = [t for t in dict.fromkeys(shared) if t in u["traits"]]
    version = b.version if isinstance(b.version, str) and b.version else None
    fetched = b.fetched if isinstance(b.fetched, str) and b.fetched else _today()
    return {
        "_set": b.n,
        "_source": _source_text(b.origin),
        "_origin": b.origin,
        "_complete": bool(b.complete),
        "_content_version": version,
        "_fetched": fetched,
        "champions": champions,
        "unit_costs": {k: unit_costs[k] for k in champions},
        "unit_traits": {k: unit_traits[k] for k in champions},
        "all_traits": sorted({t["name"] for t in traits if t["name"]}),
        "units": units,
        "traits": traits,
        "items": sorted(b.items, key=_API_KEY),
        "augments": sorted(b.augments, key=_API_KEY),
    }


# -- source 1: CommunityDragon raw ------------------------------------------------

@functools.cache
def _fetcher_module() -> ModuleType:
    # scripts/fetch_cdragon_tft.py by path (scripts/ is not a package).
    path = ROOT / "scripts" / "fetch_cdragon_tft.py"
    spec = importlib.util.spec_from_file_location("rc_fetch_cdragon_tft", path)
    if spec is None or spec.loader is None:
        raise ImportError(_MSG_NO_FETCHER)
    mod = importlib.util.module_from_spec(spec)
    sys.modules.setdefault("rc_fetch_cdragon_tft", mod)
    spec.loader.exec_module(mod)
    return mod


def _has_set_block(raw: object, n: int) -> bool:
    if not isinstance(raw, dict):
        return False
    mutator = f"TFTSet{n}"
    if not any(r.get("mutator") == mutator for r in _rows(raw.get("setData"))):
        return False
    sets = raw.get("sets")
    return isinstance(sets, dict) and isinstance(sets.get(str(n)), dict)


def _cdragon_full(raw: dict, n: int, version: object, fetched: object) -> dict | None:
    try:
        full = _fetcher_module().build_extract(
            raw, n, branch=CDRAGON_BRANCH, content_version=version,
            fetched=fetched or _today(),
        )
    except _SOURCE_ERRORS as exc:
        logger.warning("CDragon set %s extract failed: %s", n, type(exc).__name__)
        return None
    return full


def from_cdragon_raw(
    raw: object, n: int, *, content_version: object = None, fetched: object = None,
) -> dict | None:
    """Return the reduced extract of a raw CDragon payload, or None."""
    # None when the payload has no TFTSet<n> mutator or sets[n] block. Prose
    # fields (desc, ability, stats, effects) are never copied.
    if not _has_set_block(raw, n):
        return None
    full = _cdragon_full(raw, n, content_version, fetched)
    if full is None:
        return None
    units = [
        {"apiName": u["apiName"], "name": u["name"], "cost": u["cost"],
         "traits": _strings(u.get("traits"))}
        for u in _rows(full.get("units"))
        if u.get("apiName") and _shop_cost(u.get("cost")) is not None
    ]
    traits = [
        {"apiName": t["apiName"], "name": t["name"],
         "breakpoints": _breakpoints(t.get("breakpoints"))}
        for t in _rows(full.get("traits")) if t.get("apiName") and t.get("name")
    ]
    items = [
        {"apiName": i["apiName"], "name": i["name"],
         "composition": _strings(i.get("composition"))}
        for i in _rows(full.get("items")) if i.get("apiName")
    ]
    augments = [
        {"apiName": a["apiName"], "name": a["name"],
         "associatedTraits": _strings(a.get("associatedTraits"))}
        for a in _rows(full.get("augments")) if a.get("apiName")
    ]
    out = _finish(_Build(
        n, "cdragon", _has_trait_data(units, traits), units, traits, items,
        augments, version=content_version, fetched=fetched,
    ))
    return {**out, **_carousel_fact(_rows(full.get("augments")), "desc")}


# -- source 2: the League client's lol-game-data -----------------------------------

def _trait_key(entry: object) -> str:
    if isinstance(entry, str):
        return entry.strip()
    if isinstance(entry, dict):
        return _first_str(entry, "id", "trait_id", "apiName", "name", "display_name")
    return ""


def _lcu_records(champions: object) -> dict:
    records: dict = {}
    for r in _rows(champions):
        rec = r.get("character_record")
        rec = rec if isinstance(rec, dict) else r
        cid = _str(rec.get("character_id"))
        if cid:
            records.setdefault(cid, rec)
    return records


def _lcu_traits(traits: object, set_name: str) -> tuple[dict, list]:
    # (trait id -> name, trait rows) for the set; breakpoints are the sorted
    # distinct conditional_trait_sets[].min_units.
    rows = [
        r for r in _rows(traits)
        if r.get("set") == set_name and _str(r.get("trait_id"))
    ]
    names = {
        _str(r["trait_id"]): _first_str(r, "display_name", "name", "trait_name",
                                        "trait_id")
        for r in rows
    }
    out = [
        {"apiName": _str(r["trait_id"]), "name": names[_str(r["trait_id"])],
         "breakpoints": _breakpoints(
             [c.get("min_units") for c in _rows(r.get("conditional_trait_sets"))])}
        for r in rows
    ]
    return names, out


def _lcu_cost(row: dict, rec: dict) -> int | None:
    for source in (row, rec):
        cost = _shop_cost(source.get("cost"))
        if cost is not None:
            return cost
    for source in (row, rec):
        rarity = _int(source.get("rarity"))
        if rarity in RARITY_COST:
            return RARITY_COST[rarity]
    return None


def _lcu_unit(row: dict, rec: dict, trait_name: dict) -> dict | None:
    api = _str(row.get("character_id"))
    cost = _lcu_cost(row, rec)
    if not api or cost is None:
        return None
    own = row.get("traits")
    raw = own if isinstance(own, list) else rec.get("traits")
    names: list = []
    for entry in raw if isinstance(raw, list) else []:
        key = _trait_key(entry)
        label = trait_name.get(key, key)
        if label and label not in names:
            names.append(label)
    name = _first_str(row, "display_name") or _first_str(rec, "display_name") or api
    # a team-planner row IS the shop roster (s182 C4c)
    return {"apiName": api, "name": name, "cost": cost, "traits": names, "shop": True}


def _lcu_units(planner_rows: list, records: dict, trait_name: dict) -> list:
    units: dict = {}
    for row in planner_rows:
        api = _str(row.get("character_id"))
        if api in units:
            continue
        unit = _lcu_unit(row, records.get(api, {}), trait_name)
        if unit is not None:
            units[api] = unit
    return list(units.values())


def _lcu_recipe(row: dict, id_to_api: dict) -> list:
    recipe = row.get("from") if isinstance(row.get("from"), list) else None
    if recipe is None:
        recipe = row.get("composition")
    out = []
    for c in recipe if isinstance(recipe, list) else []:
        ref = id_to_api.get(c) if _int(c) is not None else _str(c)
        if ref:
            out.append(ref)
    return out


def _is_augment(row: dict, api: str) -> bool:
    return row.get("isAugment") is True or "augment" in api.lower()


def _lcu_items(items: object) -> tuple[list, list]:
    # (items, augments) from tftitems.json; the file holds both.
    rows = _rows(items)
    id_to_api = {
        i: _str(r.get("nameId")) for r in rows
        if (i := _int(r.get("id"))) is not None and _str(r.get("nameId"))
    }
    out_items: dict = {}
    out_augments: dict = {}
    for r in rows:
        api = _str(r.get("nameId")) or _str(r.get("apiName"))
        if not api or api in out_items or api in out_augments:
            continue
        name = _first_str(r, "name", "display_name") or api
        if _is_augment(r, api):
            assoc = _strings(r.get("associatedTraits"))
            out_augments[api] = {"apiName": api, "name": name,
                                 "associatedTraits": assoc}
        else:
            out_items[api] = {"apiName": api, "name": name,
                              "composition": _lcu_recipe(r, id_to_api)}
    return list(out_items.values()), list(out_augments.values())


def from_lcu(
    planner: object, champions: object, traits: object, items: object, n: int,
) -> dict | None:
    """Return the extract of the client's lol-game-data documents, or None."""
    # planner: tftchampions-teamplanner.json {"TFTSet<n>": [rows]} = the set's
    # membership (cost / traits / display_name when the row has them);
    # champions: tftchampions.json (display_name, traits, rarity fallback);
    # traits: tfttraits.json (rows with set == TFTSet<n> only); items:
    # tftitems.json (recipe from `from` / `composition`, ids or nameIds). Units
    # without a shop cost 1-5 are dropped; None when no unit is usable.
    set_name = f"TFTSet{n}"
    planner_rows = _rows(planner.get(set_name)) if isinstance(planner, dict) else []
    trait_name, out_traits = _lcu_traits(traits, set_name)
    units = _lcu_units(planner_rows, _lcu_records(champions), trait_name)
    if not units:
        return None
    out_items, out_augments = _lcu_items(items)
    return _finish(_Build(
        n, "lcu", _has_trait_data(units, out_traits), units, out_traits,
        out_items, out_augments,
    ))


# -- source 3: Data Dragon (partial) ---------------------------------------------

def _dd_rows(doc: object) -> list:
    data = doc.get("data") if isinstance(doc, dict) else None
    if isinstance(data, dict):
        return [r for r in data.values() if isinstance(r, dict)]
    return _rows(data)


def _dd_named(doc: object, key: str, token: str | None) -> list:
    # (id, name) rows of a DDragon doc as extract rows; token (a regex) keeps
    # only ids that contain it.
    out = []
    for r in _dd_rows(doc):
        api, name = _str(r.get("id")), _str(r.get("name"))
        if api and name and (token is None or re.search(token, api)):
            out.append({"apiName": api, "name": name, key: []})
    return out


def _dd_unlockable(doc: object) -> frozenset:
    # tft-unlockable.json (new in the December 2026 Data Dragon package,
    # 16.23.1): {"data": {"<unit id>": {conditions...}}}. Ids only are kept;
    # the condition text is Riot prose (RM-925) and never copied.
    data = doc.get("data") if isinstance(doc, dict) else None
    if isinstance(data, dict):
        return frozenset(k for k in data if isinstance(k, str) and k.strip())
    return frozenset(_str(r.get("id")) for r in _rows(data) if _str(r.get("id")))


def _dd_unit(r: dict, unlockable: frozenset) -> dict | None:
    # DDragon gives a gold `cost` and a pool `tier`. A shop unit has a cost of
    # 1-5 equal to its tier. Set 19's Baron Nashor / Rakan / Smeech / Sona are
    # cost 7, tier 5 and listed in tft-unlockable.json (quest-unlocked; real
    # Set 19 shop 5-costs = 19, not 23): they keep their TRUE cost, carry the
    # pool tier as `pool_tier` and `shop: false`, so the solver never places
    # them (s182 C4c; the old fallback stored them as ordinary 5-costs).
    # `unlockable: true` marks every tft-unlockable unit; an unlockable unit
    # with a regular shop cost (K/DA Akali, Evelynn - bought and starred on
    # the operator's own Set 19 boards) stays a shop unit.
    raw_cost = _int(r.get("cost"))
    tier = _shop_cost(r.get("tier"))
    api = _str(r.get("id"))
    shop_cost = _shop_cost(raw_cost)
    shop = shop_cost is not None and (tier is None or tier == shop_cost)
    cost = raw_cost if raw_cost is not None and raw_cost > 0 else tier
    if cost is None:
        return None
    row = {"apiName": api, "name": _str(r.get("name")), "cost": cost, "traits": [],
           "shop": shop}
    if tier is not None and tier != cost:
        row["pool_tier"] = tier
    if api in unlockable:
        row["unlockable"] = True
    return row


def _dd_units(doc: object, token: str, unlockable: frozenset = frozenset()) -> list:
    units: dict = {}
    for r in _dd_rows(doc):
        api, name = _str(r.get("id")), _str(r.get("name"))
        if not (api and name and re.search(token, api)):
            continue
        row = _dd_unit(r, unlockable)
        if row is not None:
            units.setdefault(api, row)
    return list(units.values())


def from_ddragon(
    champions: object, traits: object, items: object, augments: object, n: int,
    unlockable: object = None,
) -> dict:
    """Return the PARTIAL extract of the Data Dragon TFT documents."""
    # `_complete` is false: units carry no traits, traits no breakpoints.
    # DDragon carries one set at a time and no set field, so champions and
    # traits are kept by the set number inside their id (DA_19_Ahri,
    # DA_Lillia19); items and augments are the whole catalogue. Descriptions
    # are never copied. The version comes from the champion document.
    # unlockable: tft-unlockable.json when the release has one (optional).
    token = rf"(?<!\d){int(n)}(?!\d)"
    version = champions.get("version") if isinstance(champions, dict) else None
    out_traits = [
        {"apiName": t["apiName"], "name": t["name"], "breakpoints": t["breakpoints"]}
        for t in _dd_named(traits, "breakpoints", token)
    ]
    units = _dd_units(champions, token, _dd_unlockable(unlockable))
    out = _finish(_Build(
        n=n, origin="ddragon", complete=False, units=units,
        traits=out_traits, items=_dd_named(items, "composition", None),
        augments=_dd_named(augments, "associatedTraits", None), version=version,
    ))
    return {**out, **_carousel_fact(_dd_rows(augments), "description")}


# -- gap fills of a partial extract (s182 C4c) --------------------------------------

def _rebuild(extract: dict, *, origin: str | None = None, extra: dict | None = None) -> dict:
    # Re-run _finish over an extract's lists (the roster mirrors rebuild) and
    # carry its gap-fill headers. `_complete` is copied, never recomputed: a
    # filled partial is still partial (class traits unknown, not absent).
    out = _finish(_Build(
        n=extract["_set"], origin=origin or extract["_origin"],
        complete=bool(extract.get("_complete")),
        units=list(extract.get("units") or []), traits=list(extract.get("traits") or []),
        items=list(extract.get("items") or []),
        augments=list(extract.get("augments") or []),
        version=extract.get("_content_version"), fetched=extract.get("_fetched"),
    ))
    for key in _CARRY_HEADERS:
        if key in extract:
            out[key] = extract[key]
    out.update(extra or {})
    return out


def _with_overlay(extract: dict, label: str) -> list:
    done = [x for x in extract.get("_overlays") or [] if isinstance(x, str)]
    return done if label in done else [*done, label]


def _name_keys(name: object) -> list:
    # Case-folded spellings a name may match under: itself, then the
    # Radiant <-> Prismatic swap (DDragon 16.23.1 labels DA_CrownguardRadiant
    # "Prismatic Crownguard" where the 19.1 notes say "Radiant Crownguard").
    key = _str(name).casefold()
    if not key:
        return []
    out = [key]
    out.extend(b + key[len(a):] for a, b in _NAME_SWAPS if key.startswith(a))
    return out


def _name_index(rows: list) -> dict:
    index: dict = {}
    for r in rows:
        key = _str(r.get("name")).casefold()
        if key:
            index.setdefault(key, []).append(r)
    return index


def _reconcile(name: object, index: dict) -> dict | None:
    # The one row a name means (exact case-folded, then the swap), or None
    # when no row or more than one row answers (Akali KDA / True Damage).
    for key in _name_keys(name):
        rows = index.get(key)
        if rows:
            return rows[0] if len(rows) == 1 else None
    return None


def _notes_ok(notes: object, extract: dict) -> bool:
    if not isinstance(notes, dict) or notes.get("_origin") != PATCHNOTES_ORIGIN:
        return False
    want = _int(notes.get("_set"))
    return want is not None and want == extract.get("_set")


def _trait_name_map(extract: dict, notes: dict) -> tuple:
    # notes trait name -> extract trait name: by the notes row's apiName, else
    # by reconciled name. Returns (resolver, notes traits by apiName).
    base_rows = _rows(extract.get("traits"))
    base_by_api = {t["apiName"]: t for t in base_rows if t.get("apiName")}
    base_index = _name_index(base_rows)
    note_rows = _rows(notes.get("traits"))
    note_index = _name_index(note_rows)

    def resolve(name: object) -> str | None:
        row = _reconcile(name, note_index)
        hit = base_by_api.get(_str(row.get("apiName"))) if row else None
        if hit is None:
            hit = _reconcile(name, base_index)
        return hit["name"] if hit else None

    return resolve, {_str(t.get("apiName")): t for t in note_rows if _str(t.get("apiName"))}


def _note_unit(base: dict, by_api: dict, note_index: dict, base_index: dict) -> dict | None:
    hit = by_api.get(base["apiName"])
    if hit is not None:
        return hit
    # by name only when the name means exactly one unit on BOTH sides
    if _reconcile(base["name"], base_index) is not base:
        return None
    return _reconcile(base["name"], note_index)


def _overlay_units(units: list, notes: dict, resolve: Callable, unmatched: set) -> list:
    note_rows = _rows(notes.get("units"))
    by_api = {_str(u.get("apiName")): u for u in note_rows if _str(u.get("apiName"))}
    note_index, base_index = _name_index(note_rows), _name_index(units)
    out = []
    for base in units:
        row = dict(base)
        hit = None if row["traits"] else _note_unit(base, by_api, note_index, base_index)
        names: list = []
        for t in _strings(hit.get("traits")) if hit else []:
            name = resolve(t)
            if name is None:
                unmatched.add(t)
            elif name not in names:
                names.append(name)
        if names:
            row["traits"] = names
            row["traits_source"] = PATCHNOTES_ORIGIN
            row["traits_complete"] = hit.get("traits_complete") is True
        out.append(row)
    return out


def _overlay_traits(traits: list, notes_by_api: dict, notes: dict) -> list:
    note_index = _name_index(_rows(notes.get("traits")))
    out = []
    for base in traits:
        row = dict(base)
        if not row["breakpoints"]:
            hit = notes_by_api.get(row["apiName"]) or _reconcile(row["name"], note_index)
            bps = _breakpoints(hit.get("breakpoints")) if hit else []
            if bps:
                row["breakpoints"] = bps
                row["breakpoints_source"] = PATCHNOTES_ORIGIN
        out.append(row)
    return out


def _changed(rows: object, index: dict, unmatched: set) -> list:
    out: set = set()
    for r in _rows(rows):
        hit = _reconcile(r.get("name"), index)
        if hit is None:
            if _str(r.get("name")):
                unmatched.add(_str(r.get("name")))
        else:
            out.add(hit["apiName"])
    return sorted(out)


def _patch_digest(extract: dict, notes: dict, unmatched: set) -> dict:
    # Ids of what the patch changed, matched to the extract (no Riot prose,
    # no numbers): the notes file keeps the detail.
    pc = notes.get("patch_changes") if isinstance(notes.get("patch_changes"), dict) else {}

    def changed(kind: str) -> list:
        return _changed(pc.get(kind), _name_index(_rows(extract.get(kind))), unmatched)

    return {
        "content_version": _str(notes.get("_content_version")) or None,
        "sources": sorted({_str(s.get("id")) for s in _rows(notes.get("_sources"))} - {""}),
        "changed_items": changed("items"),
        "changed_augments": changed("augments"),
        "changed_units": changed("units"),
        "changed_traits": changed("traits"),
    }


def overlay_patchnotes(best: dict, notes: object) -> dict:
    """Fill a partial extract's EMPTY unit traits and trait breakpoints from notes.

    notes = the Riot patch-notes extract (`_origin` "riot-patch-notes", same
    `_set`); anything else returns `best` unchanged. Units and traits match by
    apiName, else by a name that means exactly one row on both sides (case
    folded, Radiant <-> Prismatic). Never touches a filled field, a cost, an
    item or an augment. Filled fields carry `traits_source` /
    `breakpoints_source` "riot-patch-notes"; `_origin` gains
    "+riot-patch-notes"; `_complete` stays as it was (the notes name origins
    and unique traits only - class traits are unknown, not absent).
    """
    if not isinstance(best, dict) or not _notes_ok(notes, best):
        return best
    resolve, notes_by_api = _trait_name_map(best, notes)
    unmatched: set = set()
    filled = dict(best)
    filled["units"] = _overlay_units(_rows(best.get("units")), notes, resolve, unmatched)
    filled["traits"] = _overlay_traits(_rows(best.get("traits")), notes_by_api, notes)
    digest = _patch_digest(best, notes, unmatched)
    digest["unmatched"] = sorted(unmatched)
    origin = _str(best.get("_origin"))
    if not origin.endswith(PATCHNOTES_SUFFIX):
        origin += PATCHNOTES_SUFFIX
    extra = {"_overlays": _with_overlay(best, PATCHNOTES_ORIGIN), "_patch_notes": digest}
    coverage = _str(notes.get("_trait_coverage"))
    if coverage:
        extra["_trait_coverage"] = coverage
    return _rebuild(filled, origin=origin, extra=extra)


def borrow_recipes(extract: dict, donor: object, donor_set: int) -> dict:
    """Fill EMPTY item recipes from another set's extract by identical apiName.

    Riot keeps a completed item's apiName across sets (DA_BlueBuff), so the
    tracked Set 18 CommunityDragon extract supplies recipes the DDragon Set 19
    catalogue lacks. A filled row carries `composition_source`
    "borrowed-set<m>-recipe"; a recipe already present is never replaced.
    """
    if not isinstance(extract, dict) or not isinstance(donor, dict):
        return extract
    recipes = {
        _str(i.get("apiName")): _strings(i.get("composition"))
        for i in _rows(donor.get("items"))
        if _str(i.get("apiName")) and len(_strings(i.get("composition"))) >= 2
    }
    label = BORROWED_RECIPE.format(m=int(donor_set))
    items, borrowed = [], 0
    for i in _rows(extract.get("items")):
        row = dict(i)
        if not _strings(row.get("composition")) and row.get("apiName") in recipes:
            row["composition"] = list(recipes[row["apiName"]])
            row["composition_source"] = label
            borrowed += 1
        items.append(row)
    if not borrowed:
        return extract
    filled = dict(extract, items=items)
    return _rebuild(filled, extra={"_overlays": _with_overlay(extract, label)})


def load_patchnotes(n: int, root: str | Path | None = None) -> dict:
    """Return the gitignored runtime patch-notes extract of set n, or {}."""
    return tft_set.load_json_file(tft_set.setdata_dir(root) / PATCHNOTES_NAME.format(n=n))


def _donor(n: int, root: str | Path | None) -> tuple:
    # The newest TRACKED extract of an earlier set: (set, doc) or (None, None).
    for m in range(n - 1, 0, -1):
        doc = tft_set.load_json_file(tft_set.meta_dir(root) / f"tft_set{m}_cdragon.json")
        if doc:
            return m, doc
    return None, None


def _infer_fill(extract: dict, n: int, root: str | Path | None) -> dict:
    # Own-match inference AFTER the patch notes (never overriding them); the
    # validation report goes beside the extract when there were boards.
    from tft import setdata_infer  # noqa: PLC0415 - optional pass, lazy
    try:
        boards = setdata_infer.trait_boards(n, root=root)
        inferred = setdata_infer.infer(boards, n)
        report = setdata_infer.cross_check(extract, inferred)
        filled = setdata_infer.fill(extract, inferred)
    except (*_SOURCE_ERRORS, sqlite3.Error) as exc:
        logger.warning("set %s inference skipped: %s", n, type(exc).__name__)
        return extract
    if inferred.get("status") == setdata_infer.STATUS_OK:
        path = tft_set.setdata_dir(root) / VALIDATION_NAME.format(n=n)
        try:
            _atomic_write(path, _encode(report))
        except (OSError, ValueError) as exc:
            logger.warning("set %s validation report not written: %s", n, type(exc).__name__)
    return filled


def apply_gap_fills(extract: dict, n: int, root: str | Path | None = None) -> dict:
    """Patch notes, then own-match inference, then borrowed recipes; partial only."""
    if not isinstance(extract, dict) or extract.get("_complete"):
        return extract
    notes = load_patchnotes(n, root)
    if notes:
        extract = overlay_patchnotes(extract, notes)
    extract = _infer_fill(extract, n, root)
    m, donor = _donor(n, root)
    if donor:
        extract = borrow_recipes(extract, donor, m)
    return extract


# -- fetching ---------------------------------------------------------------------

def _http_get(url: str) -> bytes:
    if not url.startswith(HTTPS_PREFIX):
        msg = f"{_MSG_NOT_HTTPS}: {url[:40]!r}"
        raise OSError(msg)
    req = urllib.request.Request(
        f"https://{url[len(HTTPS_PREFIX):]}",
        headers={"User-Agent": USER_AGENT, "Accept": "*/*"}, method="GET",
    )
    with open_consented(req, timeout=HTTP_TIMEOUT_S) as resp:
        # The opener follows a 3xx, so a redirect to http:// would hand back
        # a body read in clear text. The url the body came from is checked
        # too, and a response that cannot say is refused (S144-T-2920).
        final = getattr(resp, "url", None)
        if not isinstance(final, str) or not final.startswith(HTTPS_PREFIX):
            msg = f"{_MSG_NOT_HTTPS} after a redirect: {str(final)[:40]!r}"
            raise OSError(msg)
        body = resp.read(MAX_DOC_BYTES + 1)
    if len(body) > MAX_DOC_BYTES:
        raise OSError(_MSG_TOO_BIG)
    return bytes(body)


def _lcu_get(target: str) -> bytes:
    # One passive GET through the running client's lockfile (LcuSource).
    src = icon_cache.LcuSource.discover()
    if src is None:
        raise OSError(_MSG_NO_CLIENT)
    doc = src.game_data(target.rsplit("/", 1)[-1])
    if doc is None:
        raise OSError(_MSG_NO_DOC)
    return json.dumps(doc).encode("utf-8")


def _default_fetch(kind: str, target: str) -> bytes:
    # cdragon / ddragon by url, lcu by path. Raises OSError on a failure.
    if kind == "lcu":
        return _lcu_get(target)
    if kind in _HTTP_KINDS:
        return _http_get(target)
    msg = f"unknown fetch kind {kind!r}"
    raise OSError(msg)


def _json(body: object) -> object:
    if not isinstance(body, (bytes, bytearray)):
        raise TypeError(_MSG_NO_BYTES)
    return json.loads(bytes(body).decode("utf-8-sig"))


def _optional(fetch: Callable[[str, str], bytes], kind: str, target: str) -> object:
    try:
        doc = _json(fetch(kind, target))
    except _SOURCE_ERRORS:
        return None
    return doc


def _try_cdragon(n: int, fetch: Callable[[str, str], bytes]) -> dict | None:
    raw = _json(fetch("cdragon", CDRAGON_TFT_URL))
    meta = _optional(fetch, "cdragon", CDRAGON_META_URL)
    version = _str(meta.get("version")) if isinstance(meta, dict) else ""
    return from_cdragon_raw(raw, n, content_version=version or None)


def _try_lcu(n: int, fetch: Callable[[str, str], bytes]) -> dict | None:
    def path(doc: str) -> str:
        return LCU_DOC_PATH.format(doc=doc)

    planner = _json(fetch("lcu", path(icon_cache.DOC_PLANNER)))
    return from_lcu(
        planner,
        _optional(fetch, "lcu", path(icon_cache.DOC_CHAMPIONS)),
        _optional(fetch, "lcu", path(icon_cache.DOC_TRAITS)),
        _optional(fetch, "lcu", path(icon_cache.DOC_ITEMS)),
        n,
    )


def _try_ddragon(n: int, fetch: Callable[[str, str], bytes]) -> dict | None:
    versions = _json(fetch("ddragon", DDRAGON_VERSIONS_URL))
    version = _str(versions[0]) if isinstance(versions, list) and versions else ""
    if not _DDRAGON_VERSION_RE.fullmatch(version):
        raise ValueError(_MSG_NO_VERSION)

    def doc(name: str) -> object:
        return _optional(
            fetch, "ddragon", DDRAGON_DOC_URL.format(version=version, doc=name),
        )

    champions = _json(fetch(
        "ddragon", DDRAGON_DOC_URL.format(version=version, doc="tft-champion"),
    ))
    out = from_ddragon(
        champions, doc("tft-trait"), doc("tft-item"), doc("tft-augments"), n,
        unlockable=doc("tft-unlockable"),
    )
    return out if out["units"] else None


_TRY = {"cdragon": _try_cdragon, "lcu": _try_lcu, "ddragon": _try_ddragon}


# -- writing / refresh ------------------------------------------------------------

def _atomic_write(path: Path, data: bytes) -> None:
    # Scratch file + fsync + replace through core.polled_json.
    path.parent.mkdir(parents=True, exist_ok=True)
    polled_json.atomic_write_bytes(path, data)


def _encode(extract: dict) -> bytes:
    text = json.dumps(extract, indent=1, ensure_ascii=True, allow_nan=False)
    return (text + "\n").encode("ascii")


def _rank(extract: dict) -> tuple:
    return (bool(extract.get("_complete")), len(extract.get("units") or []))


def _result(
    set_id: int | None, origin: str | None, path: Path | None, error: str | None,
    *, complete: bool,
) -> dict:
    return {"set_id": set_id, "origin": origin, "complete": bool(complete),
            "path": str(path) if path is not None else None, "error": error}


def _attempt(
    src: str, n: int, fetch: Callable[[str, str], bytes],
) -> tuple[dict | None, str | None]:
    # One source, never raising: (extract or None, error text or None).
    fn = _TRY.get(src)
    if fn is None:
        return None, f"{src}: unknown source"
    try:
        got = fn(n, fetch)
    except _SOURCE_ERRORS as exc:
        return None, f"{src}: {type(exc).__name__}: {exc}"
    if got is None:
        return None, f"{src}: no data for set {n}"
    return got, None


def _run_chain(
    n: int, fetch: Callable[[str, str], bytes], sources: tuple,
) -> tuple[dict | None, list]:
    best: dict | None = None
    errors: list = []
    for src in sources:
        got, err = _attempt(src, n, fetch)
        if err:
            errors.append(err)
        if got is None:
            continue
        if best is None or _rank(got) > _rank(best):
            best = got
        if got["_complete"]:
            break
    return best, errors


def refresh(
    n: int, *, root: str | Path | None = None,
    fetch: Callable[[str, str], bytes] | None = None, sources: tuple = SOURCES,
) -> dict:
    """Fetch set n's extract into the runtime cache; never raises."""
    # Tries `sources` in order, stops at the first _complete result, else keeps
    # the best partial. A set tracked under data/meta is never replaced (origin
    # "tracked", nothing fetched); a complete runtime file is never replaced by
    # a partial one. Returns {"set_id", "origin" (cdragon | lcu | ddragon |
    # tracked | None), "complete", "path", "error"}. fetch(kind, url_or_path)
    # -> bytes defaults to passive GETs; tests inject a fake.
    sid = tft_set.parse_set_id(n)
    if sid is None:
        return _result(None, None, None, f"bad set number: {n!r}", complete=False)
    tracked = tft_set.meta_dir(root) / f"tft_set{sid}_cdragon.json"
    if tracked.exists():
        done = tft_set.setdata_status(sid, root=root)["complete"]
        return _result(sid, "tracked", tracked, None, complete=done)
    best, errors = _run_chain(
        sid, fetch if fetch is not None else _default_fetch, sources,
    )
    path = tft_set.runtime_path(sid, root)
    existing = tft_set.setdata_status(sid, root=root) if path.exists() else None
    error = "; ".join(errors) or None
    if existing and existing["complete"] and (best is None or not best["_complete"]):
        kept = error or "kept the complete runtime file over a partial result"
        return _result(sid, existing["source"], path, kept, complete=True)
    if best is None:
        return _result(sid, None, None, error or "no source answered", complete=False)
    best = apply_gap_fills(best, sid, root)
    try:
        _atomic_write(path, _encode(best))
    except (OSError, ValueError) as exc:
        msg = f"write failed: {type(exc).__name__}: {exc}"
        return _result(sid, None, None, msg, complete=False)
    return _result(sid, best["_origin"], path, error, complete=best["_complete"])


def _row_fault(row: object, kind: str, list_key: str | None) -> str | None:
    # The first field of one extract row the gap fills cannot use, or None.
    if not isinstance(row, dict):
        return f"{kind} row is not an object"
    for key in ("apiName", "name"):
        if not isinstance(row.get(key), str):
            return f"{kind} row {key} is not a string"
    if kind == "units" and _int(row.get("cost")) is None:
        return "units row cost is not an integer"
    if list_key is None:
        return None
    values = row.get(list_key)
    want = int if list_key == "breakpoints" else str
    if not isinstance(values, list) or not all(
        isinstance(v, want) and not isinstance(v, bool) for v in values
    ):
        return f"{kind} row {list_key} is not a list of {want.__name__}"
    return None


_ROW_LISTS = (("units", "traits"), ("traits", "breakpoints"), ("items", None),
              ("augments", None))


def _malformed(doc: dict) -> str | None:
    """Return why a runtime extract cannot take the gap fills, or None."""
    # The fills and _finish index every row (unit traits / cost / name, trait
    # breakpoints, a hashable item apiName) and sort them, so a hand-damaged
    # file raised KeyError / TypeError out of reapply, and so out of
    # `python -m tft.setdata_infer` (S144-T-2917). Every row a builder here
    # writes passes.
    overlays = doc.get("_overlays")
    if overlays is not None and not isinstance(overlays, list):
        return "_overlays is not a list"
    for kind, list_key in _ROW_LISTS:
        rows = doc.get(kind)
        if rows is None:
            continue
        if not isinstance(rows, list):
            return f"{kind} is not a list"
        for row in rows:
            fault = _row_fault(row, kind, list_key)
            if fault:
                return fault
    return None


def reapply(n: int, *, root: str | Path | None = None) -> dict:
    """Re-run the gap fills over set n's existing PARTIAL runtime extract.

    No network: for a patch-notes file or own matches that arrived after the
    last refresh. Fills are idempotent (only empty fields). A tracked set is
    never touched; a complete runtime file is left as it is.
    """
    sid = tft_set.parse_set_id(n)
    if sid is None:
        return _result(None, None, None, f"bad set number: {n!r}", complete=False)
    tracked = tft_set.meta_dir(root) / f"tft_set{sid}_cdragon.json"
    if tracked.exists():
        done = tft_set.setdata_status(sid, root=root)["complete"]
        return _result(sid, "tracked", tracked, None, complete=done)
    path = tft_set.runtime_path(sid, root)
    doc = tft_set.load_json_file(path)
    # `_set` must be the int itself: 19.0 or True compared equal and the
    # float was written back (S144-T-2918).
    if not doc or _int(doc.get("_set")) != sid or not _str(doc.get("_origin")):
        return _result(sid, None, None, "no runtime extract to re-apply", complete=False)
    if doc.get("_complete"):
        return _result(sid, doc["_origin"], path, None, complete=True)
    fault = _malformed(doc)
    if fault:
        msg = f"runtime extract malformed ({fault}); run a refresh"
        return _result(sid, None, None, msg, complete=False)
    filled = apply_gap_fills(doc, sid, root)
    try:
        _atomic_write(path, _encode(filled))
    except (OSError, ValueError) as exc:
        msg = f"write failed: {type(exc).__name__}: {exc}"
        return _result(sid, None, None, msg, complete=False)
    return _result(sid, filled["_origin"], path, None, complete=False)


def main(argv: list[str] | None = None) -> int:
    """Run the CLI: python -m tft.setdata_cache --set N [--reapply]."""
    ap = argparse.ArgumentParser(description="Fetch a TFT set extract into the cache.")
    ap.add_argument("--set", dest="set_number", type=int, required=True)
    ap.add_argument("--root", type=Path, default=None)
    ap.add_argument("--sources", default=",".join(SOURCES))
    ap.add_argument("--reapply", action="store_true",
                    help="no fetch: re-run the gap fills over the runtime extract")
    args = ap.parse_args(argv)
    sources = tuple(s.strip() for s in args.sources.split(",") if s.strip())
    if args.reapply:
        res = reapply(args.set_number, root=args.root)
    else:
        res = refresh(args.set_number, root=args.root, sources=sources)
    sys.stdout.write(json.dumps(res, ensure_ascii=True) + "\n")
    return 0 if res["path"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
