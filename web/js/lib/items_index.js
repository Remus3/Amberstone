// Async data-index loaders for items, champions, and summoner spells.
// Each exported object is mutable - loaders populate it in-place once ready.
// Callers that need to re-render after load should listen to the custom
// events: "rc:items-ready", "rc:champs-ready", "rc:spells-ready".

import { stripTags, releaseBody } from "./helpers.js";

// Pre-hydration DDragon patch fallback - unreachable in practice (the
// loaders below overwrite .version before consumers render, and a stale
// guess only 404s into the onerror CDN chain). Single source of truth:
// tests/test_ddragon_path_version_drift.py bans any other quoted semver
// literal in web/js, so bump only this line on a patch refresh.
export const DDRAGON_FALLBACK_VERSION = "16.24.1";

export const ITEMS = { ready: false, version: DDRAGON_FALLBACK_VERSION, byName: {}, byId: {} };
export const ITEM_COSTS = { ready: false, byId: {} };
// WP-B3: recipe `from`-graph (DDragon) for partial-component pips/rings.
export const ITEM_RECIPES = { ready: false, byId: {} };
// WP-D1: per-item tooltip source (name + raw DDragon `description`) for the
// build-module hover tip. Populated off the SAME /api/dictionary/items fetch
// as ITEM_RECIPES; parsed lazily on hover via parseItemTooltip below.
export const ITEM_DETAILS = { ready: false, byId: {} };
export const CHAMPS = { ready: false, version: DDRAGON_FALLBACK_VERSION, byName: {}, byId: {}, nameById: {} };
export const SPELLS = { ready: false, byName: {} };

export const _itemResolveCache = new Map();

// S144-U-625: the name resolvers below read OWN keys only, and only the
// value shape each map holds. The maps are plain objects (parsed JSON or a
// `{}` literal) and inherit Object.prototype; "constructor" is the one
// prototype member a lowercase-alphanumeric key can spell, and it used to
// read back the Object function, which callers turned into an icon URL or
// painted. Pinned by web/js/lib/items_index_own_key.test.mjs.
function _ownVal(map, key, ok) {
  if (!map || typeof map !== "object" || !Object.hasOwn(map, key)) return null;
  const v = map[key];
  return ok(v) ? v : null;
}
const _isText = (v) => typeof v === "string" && v !== "";
const _isItemId = (v) => _isText(v) || (typeof v === "number" && Number.isFinite(v));
const _isSpellRow = (v) => !!v && typeof v === "object" && !Array.isArray(v);

export function _normItemName(s) {
  return String(s || "").toLowerCase().replace(/[^a-z0-9]/g, "");
}

// Tiered resolver over normalised names, first tier with a hit wins:
// (1) exact; (2) a key the query is a prefix of, shortest wins - casual
// names like "Rabadon's" -> Rabadon's Deathcap; (3) a key ENDING with the
// query (query >= 5 chars), shortest wins - "Boots of Lucidity" -> Ionian
// Boots of Lucidity, "Deathcap"; (4) a key the query starts with, LONGEST
// wins - the most specific item the query names ("Boots of Swiftness x2"
// -> Boots of Swiftness, not Boots); (5) the 6-char stem (query >= 5
// chars), shortest wins. S144-U-551: tiers 3 and 4 used to be one
// shortest-wins pass with tier 2, so "Boots of Lucidity" drew plain Boots.
// Pinned by web/js/lib/items_resolve.test.mjs.
function _bestItemKey(pred, longest) {
  let best = null;
  for (const k in ITEMS.byName) {
    if (!pred(k)) continue;
    if (!best || (longest ? k.length > best.length : k.length < best.length)) best = k;
  }
  return best;
}

export function _resolveItemId(name) {
  const n = _normItemName(name);
  if (!n) return null;
  if (_itemResolveCache.has(n)) return _itemResolveCache.get(n);
  let id = _ownVal(ITEMS.byName, n, _isItemId);
  if (!id) {
    let best = _bestItemKey((k) => k.startsWith(n), false);
    if (!best && n.length >= 5) best = _bestItemKey((k) => k.endsWith(n), false);
    if (!best) best = _bestItemKey((k) => n.startsWith(k), true);
    if (!best && n.length >= 5) {
      const stem = n.slice(0, 6);
      best = _bestItemKey((k) => k.startsWith(stem), false);
    }
    if (best) id = _ownVal(ITEMS.byName, best, _isItemId);
  }
  _itemResolveCache.set(n, id);
  return id;
}

// Split a comma-separated or arrow-separated item list string.
export function _splitItemList(str, splitArrow) {
  if (!str) return [];
  const sep = splitArrow ? /\s*(?:,|\u2192|->)\s*/ : /\s*,\s*/;
  return String(str).split(sep).map(s => s.trim()).filter(Boolean);
}

// Build the set of item_ids that appear in some build variants but NOT
// all - the "differing" items that distinguish one build from another.
// Used by the in-game Build Chooser + champ-select renderers to mark
// items with .cs-build-item--diff so the eye lands on exactly what
// trades off between variants. Returns an empty Set when there's fewer
// than two variants (nothing to diff). Shared from here so item_build.js
// and champ_select.js don't cross-import each other.
export function diffVariantItemIds(variants) {
  const out = new Set();
  if (!variants || variants.length < 2) return out;
  const sets = variants.map((v) =>
    new Set((v.item_ids || []).slice(0, 6).map(String)));
  const union = new Set();
  sets.forEach((s) => s.forEach((id) => union.add(id)));
  union.forEach((id) => {
    if (!sets.every((s) => s.has(id))) out.add(id);
  });
  return out;
}

// DDragon name-rename overrides: champions whose live display name doesn't
// normalize cleanly to their DDragon file. The champions_index.json byName
// map handles apostrophes/spaces (Kai'Sa -> kaisa -> 'Kaisa'), but a handful
// of champs were renamed by Riot post-release and the display name no
// longer matches the on-disk filename. Keys are lowercase-alphanumeric of
// the display name; values are the DDragon canonical id.
//
// Source of truth is `/data/champion_aliases.json`; this map is hydrated
// by the async loader below and is shared with tools/daemon_slayer_extract.py
// (which reads the same file at build time with .lower() normalization).
// Until the fetch resolves the map is empty - _resolveChampId falls
// back to a null return for the aliased trio, same as for any unknown
// champion name.
const _CHAMP_RENAME_OVERRIDES = {};

// Resolve a champion display name to its CANONICAL DDragon id STRING -
// the name form ("Aatrox", "Kaisa", "MonkeyKing", "TahmKench"), NOT the
// numeric key. CHAMPS.byName maps normalized-name -> canonical name, and
// every caller uses the return directly as a DDragon file id (icon URLs
// like /img/champion/<cid>.png). The `Id` in the function name is
// historical; CHAMPS.byId is a SEPARATE map keyed by the numeric id, so
// indexing byId with this return value always misses.
export function _resolveChampId(name) {
  const n = String(name || "").toLowerCase().replace(/[^a-z0-9]/g, "");
  if (!n) return null;
  // Own text keys only (S144-U-625): "constructor" is not a champion.
  return _ownVal(CHAMPS.byName, n, _isText)
    || _ownVal(_CHAMP_RENAME_OVERRIDES, n, _isText);
}

// S144-U-318: the DDragon DISPLAY name of a DDragon id, for text a person
// reads ("MonkeyKing" -> "Wukong", "LeeSin" -> "Lee Sin", "Kaisa" ->
// "Kai'Sa"). CHAMPS.nameById is the champions_index.json map the data
// pipeline writes; an index without it (an older cached copy), an id it
// does not hold, or a non-text entry falls back to the id itself, so a name
// never goes blank. Own keys only: "constructor" is an id, not a lookup
// into Object.prototype. Never use the return as a key: icons, routes and
// lookups take the id.
export function champDisplayName(id) {
  const k = id == null ? "" : String(id);
  if (!k) return "";
  const m = CHAMPS.nameById;
  const v = m && typeof m === "object" && Object.hasOwn(m, k) ? m[k] : null;
  return typeof v === "string" && v ? v : k;
}

// Resolve a summoner spell name to its DDragon key.
export function _resolveSpell(name) {
  const k = String(name || "").toLowerCase().replace(/[^a-z0-9]/g, "");
  return _ownVal(SPELLS.byName, k, _isSpellRow);
}

// -- Async loaders ------------------------------------------------------------
// Populate in-place; dispatch custom events so consumers can re-render.

(async () => {
  try {
    const r = await fetch("/data/items_index.json");
    if (!r.ok) { releaseBody(r); return; }  // RM-2174
    const j = await r.json();
    ITEMS.version = j.version || ITEMS.version;
    ITEMS.byName = j.byName || {};
    ITEMS.byId = j.byId || {};
    ITEMS.ready = true;
    _itemResolveCache.clear();
    // Clear tile-sig caches so idempotency guards don't skip re-renders.
    ["ib-owned", "ib-recommended", "cs-ds-tiles"].forEach((id) => {
      const e = document.getElementById(id);
      if (e) delete e.dataset.tilesSig;
    });
    document.dispatchEvent(new CustomEvent("rc:items-ready"));
  } catch (_) {}
})();

(async () => {
  try {
    const r = await fetch("/data/items_costs.json");
    if (!r.ok) { releaseBody(r); return; }  // RM-2174
    const j = await r.json();
    ITEM_COSTS.byId = j.byId || {};
    ITEM_COSTS.ready = true;
    // Mirror of the rc:items-ready dispatch above: a consumer that renders a
    // GOLD figure (panels/next_buy.js) must be able to re-render once the
    // costs land, or its first tick is stuck on the "-" sentinel until the
    // next state envelope happens to change something else.
    document.dispatchEvent(new CustomEvent("rc:item-costs-ready"));
  } catch (_) {}
})();

// WP-B3: recipe from-graph loader. The raw DDragon items dictionary
// (/api/dictionary/items) carries `from` (the recipe components), which
// lol_descriptions.js strips. force-cache makes a 2nd hit a cache read, not a
// network round-trip. Fail-soft - no recipes -> componentProgress returns 0/0.
//
// S144-U-446: a GOOD dictionary is kept for the page's life. A failed one
// (non-2xx - the route answers 404 / 500 on a missing or unreadable file -,
// a network error or a synchronous fetch throw, a body that is not JSON or
// not the route's shape, a body that indexes no item, or no answer after
// _ITEM_DICT_TIMEOUT_MS, aborted) is NOT kept: readers (componentProgress,
// the overlay item card, next-buy) call ensureItemDict, which does not
// re-request inside _ITEM_DICT_FAIL_TTL_MS and asks again after it. The load
// used to run once at module load, so a failed one was never asked again
// until a page reload (no recipe pip, no hover-card stats), a wrong-shaped
// body was kept as an empty ready dictionary, and a request that never
// answered stayed open forever. Calls while a request is open share it; only
// the request the slot still names may settle it; rc:recipes-ready fires
// only when the dictionary lands. Same contract and figures as
// lol_descriptions.js (S144-U-445).
const _ITEM_DICT_URL = "/api/dictionary/items";
const _ITEM_DICT_FAIL_TTL_MS = 30 * 1000;
const _ITEM_DICT_TIMEOUT_MS = 15 * 1000;
const _itemDict = { req: null, failedAt: null };

function _isPlainObject(v) {
  return !!v && typeof v === "object" && !Array.isArray(v);
}

// DDragon item.json: {..., data: {id: item}}. A body with no "data" key is
// read as the table itself (the old reader did the same). Null when the body
// is not that shape or indexes no item; a row that is not an object is
// skipped.
function _parseItemDict(j) {
  if (!_isPlainObject(j)) return null;
  const data = Object.prototype.hasOwnProperty.call(j, "data") ? j.data : j;
  if (!_isPlainObject(data)) return null;
  const recipes = {};
  const details = {};
  let n = 0;
  for (const [id, it] of Object.entries(data)) {
    if (!_isPlainObject(it)) continue;
    recipes[String(id)] = {
      from: Array.isArray(it.from) ? it.from.map(String) : [],
      gold: (it.gold && it.gold.total) || 0,
    };
    // WP-D1: stash the name + raw description for the hover tooltip (parsed
    // lazily on hover by parseItemTooltip, so the upfront pass stays cheap).
    details[String(id)] = {
      name: it.name || "",
      description: it.description || "",
    };
    n += 1;
  }
  return n ? { recipes, details } : null;
}

// Load (or re-ask for) the items dictionary behind ITEM_RECIPES and
// ITEM_DETAILS. Resolves true once it has landed, false while it is failed or
// backing off. Never rejects.
export function ensureItemDict() {
  if (ITEM_RECIPES.ready && ITEM_DETAILS.ready) return Promise.resolve(true);
  if (_itemDict.req) return _itemDict.req.promise;
  if (typeof _itemDict.failedAt === "number"
      && (Date.now() - _itemDict.failedAt) < _ITEM_DICT_FAIL_TTL_MS) {
    return Promise.resolve(false);
  }
  const ctl = (typeof AbortController === "function") ? new AbortController() : null;
  let done = null;
  const req = { timer: null, promise: new Promise((r) => { done = r; }) };
  _itemDict.req = req;
  // Once, for the request the slot still names.
  const settle = (parsed) => {
    if (_itemDict.req !== req) return;
    _itemDict.req = null;
    if (req.timer !== null) {
      clearTimeout(req.timer);
      req.timer = null;
    }
    if (parsed) {
      ITEM_RECIPES.byId = parsed.recipes;
      ITEM_DETAILS.byId = parsed.details;
      ITEM_RECIPES.ready = true;
      ITEM_DETAILS.ready = true;
      _itemDict.failedAt = null;
    } else {
      _itemDict.failedAt = Date.now();
    }
    done(!!parsed);
    if (parsed && typeof document !== "undefined" && document
        && typeof document.dispatchEvent === "function"
        && typeof CustomEvent === "function") {
      document.dispatchEvent(new CustomEvent("rc:recipes-ready"));
    }
  };
  req.timer = setTimeout(() => {
    req.timer = null;
    if (_itemDict.req !== req) return;
    if (ctl) ctl.abort();
    settle(null);
  }, _ITEM_DICT_TIMEOUT_MS);
  // A pending timeout must not hold a node test process open.
  if (req.timer && typeof req.timer.unref === "function") req.timer.unref();
  // Errors are served no-store (dashboard/_handler.py _send), so a
  // force-cache retry still reaches the route.
  const opts = { cache: "force-cache" };
  if (ctl) opts.signal = ctl.signal;
  let sent;
  try {
    sent = fetch(_ITEM_DICT_URL, opts);
  } catch (err) {
    sent = Promise.reject(err);
  }
  Promise.resolve(sent)
    .then((r) => (r && r.ok ? r.json() : releaseBody(r)))  // RM-2174
    .then((j) => {
      let parsed = null;
      try { parsed = _parseItemDict(j); } catch (_) { parsed = null; }
      settle(parsed);
    }, () => settle(null))
    .catch(() => settle(null));
  return req.promise;
}

ensureItemDict();

// Test seam (web/js/lib/items_index_dict.test.mjs).
export const __itemDictTest = {
  FAIL_TTL_MS: _ITEM_DICT_FAIL_TTL_MS,
  TIMEOUT_MS: _ITEM_DICT_TIMEOUT_MS,
};

// Pure: how many of targetId's DIRECT recipe components are in ownedSet, and the
// total component count. Drives the partial-component pip (owned/total) + the
// fractional ring. Direct children only (mirrors the server `from` read in
// replan.component_ids_of). A base item with no recipe returns {owned:0,total:0}
// (no pip/ring). ownedSet carries id strings (+ lowercased names); recipe `from`
// are numeric id strings, so the id half matches.
export function componentProgress(targetId, ownedSet) {
  // S144-U-446: a failed dictionary is asked again (after its back-off).
  if (!ITEM_RECIPES.ready) ensureItemDict();
  const e = ITEM_RECIPES.byId[String(targetId)];
  const from = (e && e.from) || [];
  if (!from.length) return { owned: 0, total: 0 };
  let owned = 0;
  from.forEach((c) => { if (ownedSet && ownedSet.has(String(c))) owned += 1; });
  return { owned, total: from.length };
}

// WP-D1: parse a DDragon item detail ({name, description}) into the three
// tooltip channels {name, stats:[lines], passive}. The `description` is an HTML
// blob like `<mainText><stats>55 Attack Damage<br>...</stats><br><br>` +
// `<passive>Spellblade</passive><br>After using an Ability ...</mainText>`.
// Pure + fail-soft: a blank/odd description yields empty stats + passive, so a
// base item (or an id with no dict entry) still shows its name. The passive
// channel carries any active prose too - it is the item's effect text.
export function parseItemTooltip(detail) {
  const d = detail || {};
  const name = d.name || "";
  const desc = String(d.description || "");
  // Tags go via the shared fixpoint stripTags (CodeQL
  // js/incomplete-multi-character-sanitization); &amp; is decoded last. The
  // result is text - the overlay tip assigns it via textContent.
  const strip = (s) => stripTags(s.replace(/<br\s*\/?>/gi, "\n"))
    .replace(/&nbsp;/gi, " ")
    .replace(/&lt;/gi, "<")
    .replace(/&gt;/gi, ">")
    .replace(/&amp;/gi, "&");
  const lines = (s) => strip(s).split("\n").map((x) => x.trim()).filter(Boolean);
  let stats = [];
  const sm = desc.match(/<stats>([\s\S]*?)<\/stats>/i);
  if (sm) stats = lines(sm[1]);
  // Effect prose = the body with the stats span removed (or the whole body when
  // there is no stats span).
  const rest = sm ? desc.replace(sm[0], "") : desc;
  const passive = lines(rest).join("\n");
  return { name, stats, passive };
}

// Cache-bust query defeats aggressive PWA/SW caching (2026-04-26 rebuild;
// bumped 2026-11-11 when the index gained nameById, S144-U-318).
(async () => {
  try {
    const r = await fetch("/data/champions_index.json?v=2026-11-11");
    if (!r.ok) { releaseBody(r); return; }  // RM-2174
    const j = await r.json();
    CHAMPS.version = j.version || CHAMPS.version;
    CHAMPS.byName = j.byName || {};
    CHAMPS.byId = j.byId || {};
    CHAMPS.nameById = j.nameById || {};
    CHAMPS.ready = true;
    document.dispatchEvent(new CustomEvent("rc:champs-ready"));
  } catch (_) {}
})();

(async () => {
  try {
    const r = await fetch("/data/spells_index.json");
    if (!r.ok) { releaseBody(r); return; }  // RM-2174
    const j = await r.json();
    SPELLS.byName = j.byName || {};
    SPELLS.ready = true;
    document.dispatchEvent(new CustomEvent("rc:spells-ready"));
  } catch (_) {}
})();

(async () => {
  try {
    const r = await fetch("/data/champion_aliases.json");
    if (!r.ok) { releaseBody(r); return; }  // RM-2174
    const j = await r.json();
    for (const [k, v] of Object.entries(j)) _CHAMP_RENAME_OVERRIDES[k] = v;
    // S144-U-621: a view that resolved a renamed champion ("Wukong") before
    // this map landed re-draws on this event; it can land before or after
    // rc:champs-ready.
    document.dispatchEvent(new CustomEvent("rc:champ-aliases-ready"));
  } catch (_) {}
})();
