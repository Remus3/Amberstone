// Threat donut module (UX-2 frontend, 2026-05-20). Renders a small inline
// SVG donut showing the physical / magical / true / on-hit damage mix for
// one enemy's current itemization. Fetches /api/damage-mix (shipped at
// c7698d9) and caches by (champId, itemsHash) for 60s so a 1Hz state
// envelope doesn't hammer the engine.
//
// The donut is intentionally tiny (28x28) and standalone so it can be
// dropped next to any champion portrait. Empty items array -> grey "?"
// placeholder (the route 400s on empty items, and a "no inventory yet"
// signal is more useful than a fetch error).
//
// Public API:
//   renderThreatDonut(parentEl, champId, items, opts)
//     - parentEl: DOM node to append into (caller controls layout)
//     - champId:  Riot numeric champion key (preferred) OR snapshot
//                 string id (e.g. "Garen"). Required.
//     - items:    array of item ids (numbers or strings). Empty array
//                 renders the "?" placeholder.
//     - opts:     { level: number = 11, mode: string = "SR" }
//
//   The donut is appended synchronously (with a "..." placeholder) and
//   filled async once the fetch resolves. Re-rendering with the same
//   (champId, items) within 60s hits the cache instead of refetching.

import { releaseBody } from "../lib/helpers.js";
import { createGuardedFetch } from "../lib/guarded_fetch.js";
// Damage-type hues come from the Y-07 data-viz tier (web/css/tokens.css
// --data-dmg-*, re-pointed onto --ovx-dmg-* parts inside the overlay shell).
// They are applied through arc.style.stroke, never setAttribute("stroke"):
// var() inside an SVG presentation attribute is not spec-promised, while a
// style declaration always resolves it.
const _PALETTE = {
  physical: "rgb(var(--data-dmg-physical))",
  magical:  "rgb(var(--data-dmg-magic))",
  true:     "rgb(var(--data-dmg-true))",
  on_hit:   "rgb(var(--data-dmg-onhit))",
};

// Module-scoped cache. Key = `${champId}:${itemsHash}`, value =
// { mix, fetchedAt }. TTL 60s - same coarse refresh as other DS-derived
// surfaces in the dashboard. Cache is keyed by the SORTED item list so
// reordering doesn't bust it (the engine output is order-invariant).
const _threatDonutCache = new Map();
const _CACHE_TTL_MS = 60_000;

// S144-U-644: the fetch runs through lib/guarded_fetch.js, keyed by the
// cache key, so 5 enemies on the same tick still fire one fetch per
// (champId, items) combo. Before, one promise per key stayed in flight until
// the request answered, and a donut is drawn only when the build pane
// repaints, so a hung request kept the "." tile (and every later repaint
// of that key) for the page life, a failed answer drew "?" and was never
// asked again on a quiet pane, and a repaint right after a failure re-asked
// at once. Now a request settles as failed after 15 s (aborted), the key is
// held off for 15 s, then the module re-asks on its own for the tiles still
// on the page (at most 3 times in a row; after that the next repaint past
// the back-off asks again). A tile drawn while its key backs off reads
// "unavailable" until that re-ask lands.
const _guard = createGuardedFetch();
// key -> Set of tile wraps waiting on that key (drawn ".", or "?" after a
// failure). A wrap that left the page is dropped at the next settle.
const _waiting = new Map();
// key -> the newest ask (champId, sorted items, level, mode); a re-ask uses it.
const _asks = new Map();
// Keys whose last settle failed and that have not answered since.
const _failedKeys = new Set();

function _itemsHash(items) {
  // Normalize: drop falsy, stringify, sort. Empty array -> "" so
  // callers can detect the placeholder branch without re-checking.
  if (!Array.isArray(items)) return "";
  const norm = items.map((i) => String(i || "").trim()).filter(Boolean);
  norm.sort();
  return norm.join(",");
}

function _cacheKey(champId, itemsHash) {
  return `${champId}:${itemsHash}`;
}

function _readCache(key) {
  const hit = _threatDonutCache.get(key);
  if (!hit) return null;
  if ((Date.now() - hit.fetchedAt) > _CACHE_TTL_MS) {
    _threatDonutCache.delete(key);
    return null;
  }
  return hit.mix;
}

function _writeCache(key, mix) {
  _threatDonutCache.set(key, { mix, fetchedAt: Date.now() });
}

function _mixUrl(champId, items, level, mode) {
  return `/api/damage-mix?champ_id=${encodeURIComponent(champId)}`
       + `&items=${encodeURIComponent(items.join(","))}`
       + `&level=${level | 0}`
       + `&mode=${encodeURIComponent(mode)}`;
}

// A 200 body counts only with ok and a mix object; a 400 / 500, a network
// error or anything else settles as failed (the "?" tile).
function _isMix(j) {
  return !!(j && j.ok && j.mix && typeof j.mix === "object");
}

// The wraps still on the page that wait on key (the rest are dropped).
function _liveWaiting(key) {
  const set = _waiting.get(key);
  if (!set) return [];
  for (const w of Array.from(set)) {
    if (!w.isConnected) set.delete(w);
  }
  if (!set.size) {
    _waiting.delete(key);
    return [];
  }
  return Array.from(set);
}

// Ask for key unless it is in flight or backing off.
function _ask(key) {
  const a = _asks.get(key);
  if (!a) return false;
  return _guard.get(
    key,
    _mixUrl(a.champId, a.items, a.level, a.mode),
    _isMix,
    (j) => {
      _failedKeys.delete(key);
      _writeCache(key, j.mix);
      for (const w of _liveWaiting(key)) _renderInto(w, j.mix);
      _waiting.delete(key);
    },
    () => {
      // Re-ask only while a tile for the key is still on the page.
      if (_liveWaiting(key).length) _ask(key);
    },
    () => {
      _failedKeys.add(key);
      for (const w of _liveWaiting(key)) _paintFailed(w);
    },
  );
}

// S144-U-390: the donut wrap is ONE named image in every state, its name the
// same words as its tooltip. Before, the numbers lived in `title` only on a
// generic span around a bare <svg>, so the accessibility tree held an unnamed
// img per enemy (the "?" / "." sigil, when drawn, read as its text). An img's
// children are presentational by ARIA, but Chromium still exposes an <svg>
// child (an unnamed image, or the sigil as StaticText), so every svg built
// here is aria-hidden: painted, never read.
const _WORDS_NO_ITEMS = "Damage mix: no items yet";
const _WORDS_LOADING = "Damage mix: computing";
const _WORDS_FAILED = "Damage mix: unavailable";

function _name(wrap, words) {
  wrap.title = words;
  wrap.setAttribute("role", "img");
  wrap.setAttribute("aria-label", words);
}

function _placeholder(parentEl, label, words) {
  const wrap = document.createElement("span");
  wrap.className = "threat-donut threat-donut-empty";
  _name(wrap, words);
  wrap.appendChild(_sigilSvg(label));
  parentEl.appendChild(wrap);
  return wrap;
}

// The grey ring with a centred "?" (no damage mix) or "." (fetching) sigil.
function _sigilSvg(label) {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("width", "28");
  svg.setAttribute("height", "28");
  svg.setAttribute("viewBox", "0 0 28 28");
  svg.setAttribute("aria-hidden", "true"); // S144-U-390: the wrap is named
  const ring = document.createElementNS("http://www.w3.org/2000/svg", "circle");
  ring.setAttribute("cx", "14");
  ring.setAttribute("cy", "14");
  ring.setAttribute("r", "12");
  ring.setAttribute("fill", "none");
  ring.setAttribute("stroke", "#444");
  ring.setAttribute("stroke-width", "4");
  svg.appendChild(ring);
  const txt = document.createElementNS("http://www.w3.org/2000/svg", "text");
  txt.setAttribute("x", "14");
  txt.setAttribute("y", "18");
  txt.setAttribute("text-anchor", "middle");
  // operator-exception: geometry-constrained sigil glyph. This "?" / "."
  // placeholder is centered inside the fixed 28x28 donut viewBox (r=12
  // ring); the --fs-xs 16px floor would overflow the tile. It is a status
  // sigil, not body text. Documented per the R13 v2.1 fixture audit
  // (2026-06-22) - mirrors the cd_ledger.css density operator-exceptions.
  txt.setAttribute("font-size", "12");
  // S144-U-299: the sigil ink is CSS-owned (.threat-donut-sigil in
  // active_match.css, re-pointed onto --ovx-text in overlay.css). The old
  // literal #888 read 2.90:1 idle in the overlay build widget. currentColor
  // is the fallback: the row's own ink, never a colour literal.
  txt.setAttribute("class", "threat-donut-sigil");
  txt.setAttribute("fill", "currentColor");
  txt.setAttribute("font-weight", "700");
  txt.textContent = label || "?";
  svg.appendChild(txt);
  return svg;
}

// Build the 4-slice donut SVG from a mix object. Slices in stable
// order: physical, magical, true, on_hit (matches palette dict +
// the Y-07 tier order orange/violet/white/citron). Slices smaller than 0.5% are dropped so we don't render
// hairline arcs that anti-alias to invisible dust.
//
// The donut is drawn as 4 stroked arcs on a single circle (r=10,
// stroke-width=5) so the "hole" is the unstroked center. Using
// stroke-dasharray + stroke-dashoffset is cheaper than 4 path
// elements with explicit arc commands and keeps the slice math
// trivial (one offset per slice).
function _buildDonutSvg(mix) {
  const order = ["physical", "magical", "true", "on_hit"];
  const slices = order.map((k) => ({ key: k, frac: +mix[k] || 0 }))
                      .filter((s) => s.frac >= 0.005);
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("width", "28");
  svg.setAttribute("height", "28");
  svg.setAttribute("viewBox", "0 0 28 28");
  svg.setAttribute("aria-hidden", "true"); // S144-U-390: the wrap is named

  // Background ring (so a single-slice donut still reads as a donut
  // when the dominant slice doesn't quite total 100%).
  const bg = document.createElementNS("http://www.w3.org/2000/svg", "circle");
  bg.setAttribute("cx", "14");
  bg.setAttribute("cy", "14");
  bg.setAttribute("r", "10");
  bg.setAttribute("fill", "none");
  bg.setAttribute("stroke", "#222");
  bg.setAttribute("stroke-width", "5");
  svg.appendChild(bg);

  const C = 2 * Math.PI * 10; // circumference for r=10
  let offset = 0;
  for (const s of slices) {
    const len = C * s.frac;
    const arc = document.createElementNS("http://www.w3.org/2000/svg", "circle");
    arc.setAttribute("cx", "14");
    arc.setAttribute("cy", "14");
    arc.setAttribute("r", "10");
    arc.setAttribute("fill", "none");
    arc.style.stroke = _PALETTE[s.key] || "rgb(var(--data-neutral))";
    arc.setAttribute("stroke-width", "5");
    arc.setAttribute("stroke-dasharray", `${len} ${C - len}`);
    arc.setAttribute("stroke-dashoffset", String(-offset));
    // Rotate -90deg so the first slice starts at 12 o'clock (matches
    // operator reading order: physical is the visual anchor).
    arc.setAttribute("transform", "rotate(-90 14 14)");
    svg.appendChild(arc);
    offset += len;
  }
  return svg;
}

function _renderInto(wrap, mix) {
  // Clear existing children, then append the new donut + tooltip.
  while (wrap.firstChild) wrap.removeChild(wrap.firstChild);
  wrap.classList.remove("threat-donut-empty", "threat-donut-loading");
  const svg = _buildDonutSvg(mix);
  wrap.appendChild(svg);
  const pct = (k) => Math.round(100 * (+mix[k] || 0));
  _name(wrap, `Damage mix: AD ${pct("physical")}% / AP ${pct("magical")}%`
            + ` / true ${pct("true")}% / on-hit ${pct("on_hit")}%`);
}

// Fetch failed (400 unknown id / 500 / network / hung) -> degrade gracefully
// to a "?" tile so the row layout still reads.
function _paintFailed(wrap) {
  while (wrap.firstChild) wrap.removeChild(wrap.firstChild);
  wrap.classList.remove("threat-donut-loading");
  wrap.classList.add("threat-donut-empty");
  _name(wrap, _WORDS_FAILED);
  wrap.appendChild(_sigilSvg("?"));
}

// Public renderer. Synchronously appends a loading wrap to parentEl and
// returns it; the wrap is filled async once the fetch resolves (or
// stays as a "?" placeholder on empty items / fetch error).
export function renderThreatDonut(parentEl, champId, items, opts) {
  const level = (opts && +opts.level) || 11;
  const mode  = (opts && opts.mode) || "SR";

  if (!parentEl || !champId) return null;

  const itemsHash = _itemsHash(items);
  if (!itemsHash) {
    // Empty items -> grey "?" tile. Useful very early in a game when
    // an enemy has only boots / a long sword and we can't yet say
    // anything meaningful about their damage profile.
    return _placeholder(parentEl, "?", _WORDS_NO_ITEMS);
  }

  // Cache hit -> render synchronously, no fetch.
  const key = _cacheKey(champId, itemsHash);
  const cached = _readCache(key);
  if (cached) {
    const wrap = document.createElement("span");
    wrap.className = "threat-donut";
    parentEl.appendChild(wrap);
    _renderInto(wrap, cached);
    return wrap;
  }

  // Cache miss -> append a loading placeholder, fetch in background.
  const wrap = document.createElement("span");
  wrap.className = "threat-donut threat-donut-loading";
  _name(wrap, _WORDS_LOADING);
  // Loading visual: same shape as empty placeholder but with a "." label
  // so operators can distinguish "no items" (?) from "fetching" (.).
  // S144-U-390: the ring goes straight into this wrap. It used to sit in a
  // second .threat-donut span whose 4px margin made the fetching tile 32px
  // wide, so the row shifted 4px when the mix landed.
  wrap.appendChild(_sigilSvg("."));
  parentEl.appendChild(wrap);

  // S144-U-644: wait on the key; ask unless it is in flight or backing off.
  // A key whose last answer failed and that this call did not ask again
  // (backing off, or a re-ask already running) draws "?" like the tiles
  // before it, not a "." that claims this tile started a request; the
  // module's own re-ask fills it.
  _asks.set(key, {
    champId, items: String(itemsHash).split(","), level, mode,
  });
  let set = _waiting.get(key);
  if (!set) {
    set = new Set();
    _waiting.set(key, set);
  }
  set.add(wrap);
  if (!_ask(key) && _failedKeys.has(key)) _paintFailed(wrap);
  return wrap;
}

// Test-only exports. Not part of the public surface but useful for
// unit tests that want to bypass DOM-fetch coupling and verify the
// SVG geometry / cache behavior directly.
export const _internal = {
  itemsHash:     _itemsHash,
  cacheKey:      _cacheKey,
  readCache:     _readCache,
  writeCache:    _writeCache,
  buildDonutSvg: _buildDonutSvg,
  palette:       _PALETTE,
  cacheTtlMs:    _CACHE_TTL_MS,
};
