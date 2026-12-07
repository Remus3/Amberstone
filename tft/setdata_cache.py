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
# _complete, _content_version, _fetched.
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
}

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
_MSG_NO_VERSION = "no Data Dragon version"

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


def _finish(b: _Build) -> dict:
    # Assemble the extract: header, the four lists and the roster mirrors.
    units = sorted(b.units, key=_UNIT_KEY)
    traits = sorted(b.traits, key=_TRAIT_KEY)
    champions = sorted({u["name"] for u in units})
    unit_costs: dict = {}
    unit_traits: dict = {}
    for u in units:
        unit_costs.setdefault(u["name"], u["cost"])
        merged = unit_traits.setdefault(u["name"], [])
        merged.extend(t for t in u["traits"] if t not in merged)
    version = b.version if isinstance(b.version, str) and b.version else None
    fetched = b.fetched if isinstance(b.fetched, str) and b.fetched else _today()
    return {
        "_set": b.n,
        "_source": SOURCE_TEXT[b.origin],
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
    return _finish(_Build(
        n, "cdragon", _has_trait_data(units, traits), units, traits, items,
        augments, version=content_version, fetched=fetched,
    ))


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
    return {"apiName": api, "name": name, "cost": cost, "traits": names}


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


def _dd_units(doc: object, token: str) -> list:
    units: dict = {}
    for r in _dd_rows(doc):
        api, name = _str(r.get("id")), _str(r.get("name"))
        cost = _shop_cost(r.get("cost"))
        if cost is None:
            cost = _shop_cost(r.get("tier"))
        if api and name and cost is not None and re.search(token, api):
            units.setdefault(api, {"apiName": api, "name": name, "cost": cost,
                                   "traits": []})
    return list(units.values())


def from_ddragon(
    champions: object, traits: object, items: object, augments: object, n: int,
) -> dict:
    """Return the PARTIAL extract of the four Data Dragon TFT documents."""
    # `_complete` is false: units carry no traits, traits no breakpoints.
    # DDragon carries one set at a time and no set field, so champions and
    # traits are kept by the set number inside their id (DA_19_Ahri,
    # DA_Lillia19); items and augments are the whole catalogue. Descriptions
    # are never copied. The version comes from the champion document.
    token = rf"(?<!\d){int(n)}(?!\d)"
    version = champions.get("version") if isinstance(champions, dict) else None
    out_traits = [
        {"apiName": t["apiName"], "name": t["name"], "breakpoints": t["breakpoints"]}
        for t in _dd_named(traits, "breakpoints", token)
    ]
    return _finish(_Build(
        n=n, origin="ddragon", complete=False, units=_dd_units(champions, token),
        traits=out_traits, items=_dd_named(items, "composition", None),
        augments=_dd_named(augments, "associatedTraits", None), version=version,
    ))


# -- fetching ---------------------------------------------------------------------

def _http_get(url: str) -> bytes:
    if not url.startswith(HTTPS_PREFIX):
        msg = f"refusing a non-https url: {url[:40]!r}"
        raise OSError(msg)
    req = urllib.request.Request(
        f"https://{url[len(HTTPS_PREFIX):]}",
        headers={"User-Agent": USER_AGENT, "Accept": "*/*"}, method="GET",
    )
    with open_consented(req, timeout=HTTP_TIMEOUT_S) as resp:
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
    if not version:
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
    try:
        _atomic_write(path, _encode(best))
    except (OSError, ValueError) as exc:
        msg = f"write failed: {type(exc).__name__}: {exc}"
        return _result(sid, None, None, msg, complete=False)
    return _result(sid, best["_origin"], path, error, complete=best["_complete"])


def main(argv: list[str] | None = None) -> int:
    """Run the CLI: python -m tft.setdata_cache --set N."""
    ap = argparse.ArgumentParser(description="Fetch a TFT set extract into the cache.")
    ap.add_argument("--set", dest="set_number", type=int, required=True)
    ap.add_argument("--root", type=Path, default=None)
    ap.add_argument("--sources", default=",".join(SOURCES))
    args = ap.parse_args(argv)
    sources = tuple(s.strip() for s in args.sources.split(",") if s.strip())
    res = refresh(args.set_number, root=args.root, sources=sources)
    sys.stdout.write(json.dumps(res, ensure_ascii=True) + "\n")
    return 0 if res["path"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
