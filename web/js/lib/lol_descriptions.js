// s213: DDragon-driven tooltips for items + runes.
//
// Loads /data/meta/ddragon_items.json + /data/meta/ddragon_runes.json
// once on demand, builds lookup maps, exposes:
//   itemTooltipHtml(itemId)   -> cleaned HTML for the app-wide tooltip
//   keystoneTooltipHtml(name) -> cleaned HTML for keystone rune
//
// Cleaning rules:
//   - Strip <mainText> / <rarityMythic> / <rarityLegendary> / <attention>
//     / <maintext> / </maintext> outer wrappers - keep their text.
//   - Replace LoL's <lol-uikit-tooltipped-keyword key='...'>X</...>
//     with just X (drop the keyword link).
//   - Preserve <br>, <passive>, <active>, <unique>, <stats>, <ornnBonus>,
//     <flavorText>, <consumable> - render as line breaks or styled spans.
//   - Strip <stats>...</stats> wrapper but keep its content (one stat
//     per line).
//   - <attention>X</attention> -> bold "X" so numbers pop.
//   - <li> starts its own line with "- ", <hr> is a line break, and an
//     <active> / <passive> name written straight after a full stop starts a
//     line (S144-T-2995: DDragon 16.24.1 does all three).
//   - Riot's unfilled {{ Name }} / @Name@ placeholders are dropped, and so
//     are blank lines at either end.
//   - Output safety (CodeQL js/incomplete-multi-character-sanitization):
//     unknown tags are stripped to a fixpoint, the surviving b / i / br tags
//     keep NO attributes, and any other "<" is escaped as text. The DDragon
//     name / plaintext / tree fields go through the same cleaner (they can
//     carry LoL markup too). The result feeds the app tooltip's data-tt-html.

import { escHtml, releaseBody } from "./helpers.js";

// S144-U-445: a GOOD dictionary is kept for the page's life. A failed one
// (non-2xx - the routes answer 404 / 500 on a missing or unreadable file -,
// a network error or a synchronous fetch throw, a body that is not JSON or
// not the route's shape, a body that indexes no entry, or no answer after
// _DICT_TIMEOUT_MS, aborted) is NOT kept: tooltips fall back to their title
// text, calls inside _DICT_FAIL_TTL_MS do not re-request it, and the first
// lookup or preload after that asks again. It used to leave its settled
// promise in .loading for good, so a failed load was never asked again until
// a page reload (champ select, Post Game Review and historical Post Game
// Review item / keystone tooltips stayed plain), a null tree, slot, rune or
// item row threw out of the loader into that same stuck state, and a request
// that never answered held .loading forever. Calls while a request is open
// share it; only the request its slot still names may settle it; the
// rc:lol-descriptions-ready event fires only when a dictionary lands.
const _DICT_FAIL_TTL_MS = 30 * 1000;
const _DICT_TIMEOUT_MS = 15 * 1000;

// The lookup maps have no prototype: a name such as "constructor" is not an
// item or a rune.
const _ITEMS_CACHE = { ready: false, req: null, failedAt: null, byId: Object.create(null) };
const _RUNES_CACHE = { ready: false, req: null, failedAt: null,
  byKey: Object.create(null), byId: Object.create(null) };

function _isPlainObject(v) {
  return !!v && typeof v === "object" && !Array.isArray(v);
}

function _str(v) {
  return typeof v === "string" ? v : "";
}

function _normKey(s) {
  return _str(s).toLowerCase().replace(/[^a-z0-9]/g, "");
}

// An unfilled Riot placeholder: {{ Item_Melee_Ranged_Split }}, @HealAmount@,
// @Effect1*100@%. The space before one goes with it when punctuation follows.
const _PLACEHOLDER = "(?:\\{\\{[^{}]*\\}\\}|@[A-Za-z0-9_.*:+-]+@)%?";
const _PLACEHOLDER_STOP_RE = new RegExp(`\\s*${_PLACEHOLDER}(?=[.,;:)])`, "g");
const _PLACEHOLDER_RE = new RegExp(_PLACEHOLDER, "g");

// The line and placeholder rules above, shared with the overlay item card
// (items_index.js parseItemTooltip). The result is still raw LoL HTML: the
// caller cleans, strips or escapes the tags.
export function normalizeLolMarkup(raw) {
  let s = _str(raw);
  // A source newline is a space in HTML; "." below must match across it.
  s = s.replace(/\s+/g, " ");
  s = s.replace(_PLACEHOLDER_STOP_RE, "").replace(_PLACEHOLDER_RE, "");
  // List lines and rules are breaks (a break already there is not doubled).
  s = s.replace(/(?:<br\s*\/?>\s*)?<li(?:\s[^>]*)?>\s*/gi, "<br>- ");
  s = s.replace(/<hr\s*\/?>/gi, "<br>");
  // "to champions.<active>Pledge</active>" - the name starts a line.
  return s.replace(/([.!?](?:<\/[^<>]+>)*)(?=<(?:active|passive)>)/gi, "$1<br>");
}

// LoL HTML -> safe-ish HTML for our tooltip surface. The app-tooltip
// system renders innerHTML so we want the cleaned output to be
// pre-styled by our own CSS classes, not LoL's.
function _cleanLolHtml(raw) {
  let s = normalizeLolMarkup(raw);
  if (!s) return "";
  // Strip outer wrappers we don't need.
  s = s.replace(/<\/?maintext>/gi, "");
  s = s.replace(/<\/?mainText>/g, "");
  s = s.replace(/<\/?stats>/gi, "");
  // Strip the keyword-tooltip wrapper but keep its inner text.
  s = s.replace(/<lol-uikit-tooltipped-keyword[^>]*>([^<]*)<\/lol-uikit-tooltipped-keyword>/gi, "$1");
  // <font color='#X'>...</font> - drop the font tag but keep text.
  s = s.replace(/<\/?font[^>]*>/gi, "");
  // <attention>N</attention> -> bold "N".
  s = s.replace(/<attention>(.*?)<\/attention>/gi, "<b>$1</b>");
  // <passive>NAME</passive> -> bold "NAME".
  s = s.replace(/<passive>(.*?)<\/passive>/gi, "<b>$1</b>");
  s = s.replace(/<active>(.*?)<\/active>/gi, "<b>$1</b>");
  s = s.replace(/<unique>(.*?)<\/unique>/gi, "<b>$1</b>");
  s = s.replace(/<ornnBonus>(.*?)<\/ornnBonus>/gi, "<b>$1</b>");
  s = s.replace(/<status>(.*?)<\/status>/gi, "$1");
  s = s.replace(/<healing>(.*?)<\/healing>/gi, "$1");
  s = s.replace(/<flavorText>(.*?)<\/flavorText>/gi, "<i>$1</i>");
  s = s.replace(/<rules>(.*?)<\/rules>/gi, "<i>$1</i>");
  // Strip any remaining unknown tags (defensive). Repeat to a fixpoint:
  // removing one tag can splice another together ("<i<x> on...>" -> "<i on...>").
  let prev;
  do {
    prev = s;
    s = s.replace(/<(?!\/?(b|i|br)\b)[^>]+>/gi, "");
  } while (s !== prev);
  // The surviving b / i / br tags keep NO attributes (an event handler could
  // ride on an allowed tag), and every "<" that does not open one of those
  // bare tags is text, so it is escaped.
  s = s.replace(/<(\/?)(br|b|i)\b[^>]*>/gi, (_m, slash, tag) => `<${slash}${tag.toLowerCase()}>`);
  s = s.replace(/<(?!\/?(?:br|b|i)>)/g, "&lt;");
  // Spacing last, once every dropped tag is gone: no empty bold / italic, at
  // most one blank line in a row, none at either end.
  s = s.replace(/<([bi])>\s*<\/\1>/g, "");
  s = s.replace(/<br>(?:\s*<br>)+/g, "<br><br>").replace(/ {2,}/g, " ");
  return s.replace(/^(?:\s|<br>)+/, "").replace(/(?:\s|<br>)+$/, "");
}

function _price(gold) {
  const t = _isPlainObject(gold) ? gold.total : 0;
  return Number.isFinite(t) && t > 0 ? t : 0;
}

// /api/dictionary/items is DDragon item.json: {..., data: {id: item}}. A
// body with no "data" key is read as the table itself (the old reader did
// the same). Null when the body is not that shape or indexes no item.
function _parseItems(j) {
  if (!_isPlainObject(j)) return null;
  const data = Object.prototype.hasOwnProperty.call(j, "data") ? j.data : j;
  if (!_isPlainObject(data)) return null;
  const byId = Object.create(null);
  let n = 0;
  for (const [id, item] of Object.entries(data)) {
    if (!_isPlainObject(item)) continue;
    byId[String(id)] = {
      name:        _str(item.name),
      plaintext:   _cleanLolHtml(item.plaintext),
      description: _cleanLolHtml(item.description),
      gold:        _price(item.gold),
    };
    n += 1;
  }
  return n ? { byId } : null;
}

// /api/dictionary/runes is runesReforged.json: a list of tree objects, each
// with .slots[].runes[]. Null when the body is not a list or indexes no rune;
// a tree, slot or rune that is not an object is skipped.
function _parseRunes(trees) {
  if (!Array.isArray(trees)) return null;
  const byKey = Object.create(null);
  const byId = Object.create(null);
  let n = 0;
  for (const tree of trees) {
    if (!_isPlainObject(tree) || !Array.isArray(tree.slots)) continue;
    for (const slot of tree.slots) {
      if (!_isPlainObject(slot) || !Array.isArray(slot.runes)) continue;
      for (const rune of slot.runes) {
        if (!_isPlainObject(rune)) continue;
        const entry = {
          name:      _str(rune.name),
          tree:      _str(tree.name),
          shortDesc: _cleanLolHtml(rune.shortDesc),
          longDesc:  _cleanLolHtml(rune.longDesc),
        };
        const key = _normKey(rune.name);
        if (key) byKey[key] = entry;
        if (rune.id != null && rune.id !== "") byId[String(rune.id)] = entry;
        n += 1;
      }
    }
  }
  return n ? { byKey, byId } : null;
}

function _dispatchReady(kind) {
  if (typeof document === "undefined" || !document
      || typeof document.dispatchEvent !== "function"
      || typeof CustomEvent !== "function") return;
  document.dispatchEvent(new CustomEvent("rc:lol-descriptions-ready", { detail: { kind } }));
}

// Resolves to the cache's main map (empty while failed / backing off).
// Never rejects.
function _loadDict(c, url, parse, apply, kind, result) {
  if (c.ready) return Promise.resolve(result());
  if (c.req) return c.req.promise;
  if (typeof c.failedAt === "number"
      && (Date.now() - c.failedAt) < _DICT_FAIL_TTL_MS) {
    return Promise.resolve(result());
  }
  const ctl = (typeof AbortController === "function") ? new AbortController() : null;
  let done = null;
  const req = { timer: null, promise: new Promise((r) => { done = r; }) };
  c.req = req;
  // Once, for the request the slot still names.
  const settle = (parsed) => {
    if (c.req !== req) return;
    c.req = null;
    if (req.timer !== null) {
      clearTimeout(req.timer);
      req.timer = null;
    }
    if (parsed) {
      apply(parsed);
      c.ready = true;
      c.failedAt = null;
    } else {
      c.failedAt = Date.now();
    }
    done(result());
    // s213: cache landed - let listeners (e.g. champ_select view) schedule
    // a re-render so the next paint stamps data-tt-html on icons.
    if (parsed) _dispatchReady(kind);
  };
  req.timer = setTimeout(() => {
    req.timer = null;
    if (c.req !== req) return;
    if (ctl) ctl.abort();
    settle(null);
  }, _DICT_TIMEOUT_MS);
  // "default" honours the route's max-age (one day); "force-cache" serves a
  // stored copy however old, so a new patch's text could stay unseen. Errors
  // are served no-store (dashboard/_handler.py _send), so a retry always
  // reaches the route.
  const opts = { cache: "default" };
  if (ctl) opts.signal = ctl.signal;
  let sent;
  try {
    sent = fetch(url, opts);
  } catch (err) {
    sent = Promise.reject(err);
  }
  Promise.resolve(sent)
    .then((r) => (r && r.ok ? r.json() : releaseBody(r)))  // RM-2174
    .then((j) => {
      let parsed = null;
      try { parsed = parse(j); } catch (_) { parsed = null; }
      settle(parsed);
    }, () => settle(null))
    .catch(() => settle(null));
  return req.promise;
}

function _loadItems() {
  return _loadDict(_ITEMS_CACHE, "/api/dictionary/items", _parseItems,
    (p) => { _ITEMS_CACHE.byId = p.byId; }, "items", () => _ITEMS_CACHE.byId);
}

function _loadRunes() {
  return _loadDict(_RUNES_CACHE, "/api/dictionary/runes", _parseRunes,
    (p) => { _RUNES_CACHE.byKey = p.byKey; _RUNES_CACHE.byId = p.byId; },
    "runes", () => _RUNES_CACHE.byKey);
}

// Title-row HTML for a DDragon name. Names are LoL HTML too: the Gangplank
// upgrade items (3901-3903) carry
// "<rarityLegendary>Fire at Will</rarityLegendary><br><subtitleLeft>
// <silver>500 Silver Serpents</silver></subtitleLeft>". The old innerHTML
// tooltip kept those unknown wrappers, so the flex .lol-tt-title (base.css)
// had three flex items - name, br, subtitle - and rendered ONE row with the
// subtitle at the right. Cleaning drops the wrappers, which would merge the
// text and the br into one anonymous flex item and stack it on two lines, so
// each <br>-separated part is wrapped in its own <span> to keep the old flex
// items. A name without <br> (every other item / rune) is returned as cleaned.
function _titleHtml(raw) {
  const clean = _cleanLolHtml(raw);
  if (!clean.includes("<br>")) return clean;
  return clean.split("<br>").map((part) => (part ? `<span>${part}</span>` : "")).join("<br>");
}

// Public - synchronous lookups. Kick off the lazy load on first call
// (and again after a failed load's back-off) so subsequent renders see the
// cache. Returns "" until data lands;
// the caller's `data-tt-html` attr will be missing on the first paint
// and present on the next render after the cache resolves.
export function itemTooltipHtml(itemId) {
  if (!_ITEMS_CACHE.ready) { _loadItems(); }
  const item = _ITEMS_CACHE.byId[String(itemId)];
  if (!item) return "";
  // name / plaintext are LoL HTML too, so they go through the same cleaner as
  // the description: text and <br> are kept, every other tag is dropped or
  // escaped (the name via _titleHtml, which keeps the title row's flex items).
  const goldLine = item.gold ? `<div class="lol-tt-gold">${escHtml(item.gold)}g</div>` : "";
  const body = item.description || (item.plaintext ? `<i>${item.plaintext}</i>` : "");
  const title = _titleHtml(item.name);
  if (!title && !body) return "";
  return `<div class="lol-tt-title">${title}${goldLine}</div>${body}`;
}

export function keystoneTooltipHtml(keystoneName) {
  if (!_RUNES_CACHE.ready) { _loadRunes(); }
  const rune = _RUNES_CACHE.byKey[_normKey(keystoneName)];
  if (!rune) return "";
  const tree = rune.tree ? `<div class="lol-tt-tree">${_cleanLolHtml(rune.tree)}</div>` : "";
  const body = rune.shortDesc || rune.longDesc || "";
  return `<div class="lol-tt-title">${_titleHtml(rune.name)}${tree}</div>${body}`;
}

// Bulk loaders - call once on view mount to warm the caches so the
// first render after has tooltips ready.
export function preloadLolDescriptions() {
  _loadItems();
  _loadRunes();
}

// Test seam (web/js/panels/codeql_js_hardening.test.mjs).
export const __test = { _cleanLolHtml, _titleHtml, _DICT_FAIL_TTL_MS, _DICT_TIMEOUT_MS };
