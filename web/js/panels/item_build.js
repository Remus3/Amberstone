// Item Build panel - owned/recommended tiles, DS picks, in-game build switcher.
//
// Every field read here is untrusted: the coach payload arrives over the
// WebSocket and the build variants come from /api/loadout/list (variant
// files on disk). main.js calls renderItemBuild(p) on every state envelope,
// BEFORE renderAugmentReco / renderMinimap / the Active Match feed, so a throw
// out of this module aborts the rest of that tick. Junk degrades to "not
// shown", never to a throw, NaN, [object Object] or a markup string.
// 7-bit ASCII source: rendered glyphs are \u escapes (S144-T-1880).
import { el, releaseBody } from '../lib/helpers.js';
import { state } from '../lib/state.js';
import {
  ITEMS, ITEM_COSTS, DDRAGON_FALLBACK_VERSION,
  _resolveItemId, _splitItemList, diffVariantItemIds,
} from '../lib/items_index.js';
import { formatDsDelta } from '../lib/scorer_units.js';
import { dedupFetch } from '../lib/dedup_fetch.js';

const IB = {
  root: el("item-build"),
  owned: el("ib-owned"),
  recommended: el("ib-recommended"),
  dsBlock: el("ib-ds-block"),
  dsPicks: el("ib-ds-picks"),
  // (2026-07-04) The header #augments-pill + #ds-pill glance surfaces were
  // removed with header row 2; #ib-aug-reco-block and #ib-ds-picks are the
  // remaining in-panel surfaces for augments + DS picks.
  staleness: document.querySelector('.staleness[data-for="item-build"]'),
};

const MID_DOT = "\u00b7";
const ARROW = "\u2192";
const CHECK = "\u2713";

// /api/loadout/list answers (header label + build chooser) and the
// /api/loadout/apply push are given up after these, so a hung request can
// never pin "pushing..." or an in-flight cache entry for the session. A
// failed list fetch is retried after LIST_RETRY_MS, never on every tick.
const LIST_TIMEOUT_MS = 8000;
const LIST_RETRY_MS = 30000;
const IB_PUSH_TIMEOUT_MS = 15000;
const MAX_LABEL = 64;
const MAX_DS_PICKS = 12;

const _hasOwn = (o, k) => Object.prototype.hasOwnProperty.call(o, k);
const _isObj = (v) => !!v && typeof v === "object" && !Array.isArray(v);

// A short display string, or "" for anything that is not one.
function _str(v, max = MAX_LABEL) {
  if (typeof v !== "string") return "";
  const s = v.trim();
  return s.length <= max ? s : "";
}

// The DDragon version segment of an icon URL. ITEMS.version comes from a
// JSON file, so anything that is not a dotted version reads as the fallback.
function _ddVer() {
  const v = String(ITEMS.version || "");
  return /^\d{1,3}(?:\.\d{1,3}){1,3}$/.test(v) ? v : DDRAGON_FALLBACK_VERSION;
}

// A DDragon item id is digits only; anything else gets no image URL at all.
function _itemId(v) {
  if (typeof v === "number") return Number.isInteger(v) && v > 0 && v < 1e7 ? String(v) : "";
  return typeof v === "string" && /^\d{1,7}$/.test(v.trim()) ? v.trim() : "";
}

// Gold cost of a resolved item id: a finite positive number, else null.
function _costOf(iid) {
  const byId = ITEM_COSTS.byId;
  const raw = iid && _isObj(byId) && _hasOwn(byId, iid) ? byId[iid] : null;
  return (typeof raw === "number" && Number.isFinite(raw) && raw > 0) ? raw : null;
}

// Item-name list from a payload field: a string, or an array of strings
// (non-strings dropped before the join, so an object never reads as
// "[object Object]").
function _nameList(raw, splitArrow) {
  let src = raw;
  if (Array.isArray(raw)) src = raw.filter((s) => typeof s === "string").join(", ");
  else if (typeof raw !== "string") return [];
  return _splitItemList(src, splitArrow).filter((s) => s.length <= MAX_LABEL);
}

// Promise that rejects after ms; the late answer of the wrapped promise is
// dropped. Used where the request cannot carry an AbortSignal (dedupFetch
// passes a signalled init straight through, losing its coalescing).
function _withTimeout(promise, ms) {
  return new Promise((resolve, reject) => {
    const t = setTimeout(() => reject(new Error("timeout")), ms);
    promise.then(
      (v) => { clearTimeout(t); resolve(v); },
      (e) => { clearTimeout(t); reject(e); });
  });
}

function _listFetch(champion, mode) {
  // item 186: dedupFetch coalesces the header label, the build chooser and
  // champ_select.js's parallel POST for the same (champion, mode) tuple.
  return _withTimeout(dedupFetch("/api/loadout/list", {
    method: "POST", cache: "no-store",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ champion: champion, mode: mode }),
  }), LIST_TIMEOUT_MS).then((r) => (r && r.ok ? r.json() : releaseBody(r)));
}

// ITEMS, ITEM_COSTS, CHAMPS, SPELLS + all resolvers imported from lib/items_index.js.
// HTML-escape free-form strings (item names) before they go into innerHTML.
// Mirrors the local _esc defensive-escape pattern in ds_matchup.js /
// ds_profile.js / last_match.js. helpers.safe() trims only, it does NOT
// escape, so it is not a substitute here.
function _esc(s) {
  return String(s == null ? "" : s)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}
// Re-drive item-build render after async index load (avoids circular dep).
let _lastItemBuildState = null;
document.addEventListener("rc:items-ready", () => {
  if (_lastItemBuildState) { try { renderItemBuild(_lastItemBuildState); } catch (_) {} }
});

// The cue contract's thin/missing-cell sentinel (core.aram_item_interaction
// _context.CUE_SENTINEL). A cue equal to this is "no data" - it never lands in
// a tooltip, but it IS what the reserved next-up cue line renders when thin.
// A cue is a string (or a finite number); anything else is no cue, so an
// object never reads as "[object Object]" (S144-T-1879).
const CUE_SENTINEL = "-";
function _cueFor(cues, name) {
  const raw = _isObj(cues) && typeof name === "string" && _hasOwn(cues, name)
    ? cues[name] : "";
  const txt = typeof raw === "string" ? raw.trim()
    : (typeof raw === "number" && Number.isFinite(raw)) ? String(raw) : "";
  return (!txt || txt === CUE_SENTINEL) ? "" : txt;
}

// (2026-04-26) Per-item display overrides for names that wrap awkwardly
// in the 70px tile. Use `\n` to force a clean break at a syllable
// boundary; CSS `white-space: pre-line` on .item-name honors it while
// -webkit-line-clamp still caps total lines. Own-key lookup only: a name
// like "constructor" must not read Object.prototype (S144-T-1878).
const _ITEM_DISPLAY = { "Morellonomicon": "Morello\nnomicon" };

function renderItemTiles(container, names, opts) {
  if (!container) return;
  opts = _isObj(opts) ? opts : {};
  names = Array.isArray(names)
    ? names.filter((n) => typeof n === "string" && n.trim()) : [];
  // A gold count is a finite, non-negative number or absent: NaN printed
  // "need NaN" and Infinity printed "ready" for every item (S144-T-1878).
  const gold = (typeof opts.currentGold === "number"
    && Number.isFinite(opts.currentGold) && opts.currentGold >= 0)
    ? opts.currentGold : null;
  const reasons = _isObj(opts.reasons) ? opts.reasons : null;
  const cap = (Number.isInteger(opts.cap) && opts.cap > 0) ? opts.cap : 6;
  // Idempotency: every coach state push hits this path, even when the
  // item list is unchanged. Without this guard the IMG nodes get torn
  // down and recreated each tick, which flashes the panel (especially
  // visible when an item id 404s and the broken-image icon flickers).
  // opts.cues MUST be part of the signature - a cue-only change (same item
  // list, new comp-conditioned text) would otherwise be swallowed by the
  // early-return below and the strip would never repaint.
  // The resolved id and cost of each shown tile are in it too: the items
  // index and items_costs.json load AFTER the first render, and the costs
  // loader clears no signature, so a late cost never showed its gold caption
  // until the item list itself changed (S144-T-1878).
  const cues = _isObj(opts.cues) ? opts.cues : null;
  const shown = names.slice(0, cap);
  const sig = JSON.stringify([
    names, cap, !!opts.withArrows, gold,
    shown.map((n) => (reasons && _hasOwn(reasons, n) ? _str(reasons[n], 400) : "")),
    shown.map((n) => _cueFor(cues, n)),
    _ddVer(), shown.map((n) => [_itemId(_resolveItemId(n)), _costOf(_itemId(_resolveItemId(n)))]),
  ]);
  if (container.dataset.tilesSig === sig) return;
  container.dataset.tilesSig = sig;
  container.innerHTML = "";
  if (!names.length) {
    container.textContent = "-";
    return;
  }
  // Cues ride the TOOLTIP only here - the visible surface is the single
  // full-width next-up cue line rendered below the strip (_updateNextUpCue).
  // A per-tile caption was measured at 115-119px of text against a 68-70px
  // tile, i.e. truncated to "62% n=..." on every real sample, so it was removed.
  const extra = names.length - shown.length;
  const ver = _ddVer();
  shown.forEach((name, i) => {
    const tile = document.createElement("div");
    tile.className = "item-tile";
    const iid = _itemId(_resolveItemId(name));
    const itemCost = _costOf(iid);
    // Tooltip: item name + cost + (if provided) coach's reason for the
    // build choice. Reasons are looked up from opts.reasons[name] - the
    // coach populates this via p.item_build_reasons (or equivalent)
    // when available; otherwise the tooltip just shows name + cost.
    const reason = reasons && _hasOwn(reasons, name) ? _str(reasons[name], 400) : "";
    const cue = _cueFor(cues, name);
    const parts = [name];
    if (itemCost) parts.push(`${itemCost}g`);
    if (reason) parts.push(reason);
    // Sentinel cues ("-") carry no information - keep them out of the tooltip.
    // Every tile keeps its cue here: zero layout cost, full per-item detail.
    if (cue) parts.push(cue);
    tile.title = parts.join(" - ");
    const iconWrap = document.createElement("div");
    iconWrap.className = "item-icon";
    if (iid) {
      const img = document.createElement("img");
      // Local-first: use cached asset under /data/ddragon/<ver>/img/item;
      // fall back to the CDN if the cache miss. Keeps us match-proof
      // against ISP/CDN hiccups.
      img.src = `/data/ddragon/${ver}/img/item/${iid}.png`;
      img.alt = name;
      img.loading = "lazy";
      img.onerror = () => {
        if (!img.dataset.cdnRetry) {
          img.dataset.cdnRetry = "1";
          img.src = `https://ddragon.leagueoflegends.com/cdn/${ver}/img/item/${iid}.png`;
        } else {
          iconWrap.classList.add("no-icon");
          img.remove();
        }
      };
      iconWrap.appendChild(img);
    } else {
      iconWrap.classList.add("no-icon");
    }
    const label = document.createElement("div");
    label.className = "item-name";
    label.textContent = _hasOwn(_ITEM_DISPLAY, name) ? _ITEM_DISPLAY[name] : name;
    // Highlight the first tile in a path as "next to buy", and attach a
    // gold/cost caption if we have both numbers.
    if (opts.withArrows && i === 0) {
      tile.classList.add("next-up");
      if (itemCost && gold != null) {
        const pct = Math.max(0, Math.min(1, gold / itemCost));
        tile.style.setProperty("--buy-pct", (pct * 100).toFixed(0) + "%");
        if (pct >= 1) tile.classList.add("can-afford");
        // Gold caption: "need N" = remaining gold to complete the buy.
        // TODO(WP-B3): subtract owned sub-item values once items_recipes.json is
        // generated - for now N = cost - currentGold, clamped to 0 for
        // the can-afford case.
        const need = Math.max(0, Math.round(itemCost - gold));
        const capEl = document.createElement("div");
        capEl.className = "item-cost";
        capEl.textContent = need === 0 ? "ready" : ("need " + need);
        tile.appendChild(capEl);
      }
    }
    tile.appendChild(iconWrap);
    tile.appendChild(label);
    container.appendChild(tile);
    if (opts.withArrows && i < shown.length - 1) {
      const arrow = document.createElement("div");
      arrow.className = "item-arrow";
      arrow.textContent = ARROW;
      container.appendChild(arrow);
    }
  });
  if (extra > 0) {
    const more = document.createElement("div");
    more.className = "item-tile item-more";
    more.title = names.slice(cap).join(", ");
    more.innerHTML = `<div class="item-icon no-icon">+${extra}</div><div class="item-name">more</div>`;
    container.appendChild(more);
  }
}

// 2026-04-26: Track the active loadout label per (champion+mode) so the
// ITEM BUILD header can show "<Champion> - <Variant Label>" instead of
// the static "Recommended - next to buy". Cache + lazy-fetch from
// /api/loadout/list so we don't hammer the endpoint on every render.
// Entry: {label, state: "inflight" | "ok" | "failed", at}. Only the answer
// for the LATEST requested key paints (a slow answer for the previous
// champion never overwrites the current one), a failed or timed-out fetch
// is retried after LIST_RETRY_MS, and a label that is not a string reads
// "Build" (S144-T-1877).
const _itemBuildLabelCache = new Map();
let _headerKey = "";
function _paintHeader(labelEl, champion, label) {
  labelEl.textContent = `${champion} ${MID_DOT} ${label || "Build"}`;
}
function _updateItemBuildHeader(champion, mode) {
  const labelEl = document.getElementById("ib-build-label");
  if (!labelEl) return;
  const champ = _str(champion);
  const modeKey = typeof mode === "string" ? mode : "";
  if (!champ) {
    _headerKey = "";
    labelEl.textContent = `Recommended ${MID_DOT} next to buy`;
    return;
  }
  const cacheKey = champ + "|" + modeKey;
  _headerKey = cacheKey;
  const cached = _itemBuildLabelCache.get(cacheKey);
  if (cached && (cached.state !== "failed" || Date.now() - cached.at < LIST_RETRY_MS)) {
    _paintHeader(labelEl, champ, cached.label);
    return;
  }
  _itemBuildLabelCache.set(cacheKey, { label: "", state: "inflight", at: Date.now() });
  _paintHeader(labelEl, champ, "");
  _listFetch(champ, modeKey || "aram")
    .then((data) => {
      let activeLabel = "";
      const variants = _isObj(data) && Array.isArray(data.variants)
        ? data.variants.filter(_isObj) : [];
      if (variants.length) {
        const defaultKey = _str(data.default, 256);
        const matchKey = defaultKey || variants[0].key;
        const found = variants.find((v) => v.key === matchKey);
        activeLabel = found ? _str(found.label) : "";
      }
      _itemBuildLabelCache.set(cacheKey,
        { label: activeLabel, state: data ? "ok" : "failed", at: Date.now() });
      if (_headerKey === cacheKey) _paintHeader(labelEl, champ, activeLabel);
    })
    .catch(() => {
      _itemBuildLabelCache.set(cacheKey, { label: "", state: "failed", at: Date.now() });
      if (_headerKey === cacheKey) _paintHeader(labelEl, champ, "");
    });
}

// Single full-width item-interaction cue line, rendered directly BELOW the
// recommended strip. It describes the NEXT-UP item only (index 0 of the
// recommended path), which is the one decision the strip is actually asking
// the operator to make - six equal-weight per-tile captions flattened that
// hierarchy, and at 70px per tile every one of them truncated. Full panel
// width means nothing ellipsises. Per-item cues survive in each tile tooltip.
//
// Provenance rides this line (faintest tier) instead of the old #ib-cue-src
// badge: as a sibling of the display:block #ib-build-label that badge landed
// on its own line and cost +33px of section height for a tag nobody scans.
//
// RESERVED SLOT (no-reflow rule): while cues are active this line ALWAYS
// renders at a fixed height, showing the "-" sentinel when the next-up cue is
// thin or missing. When cues are INACTIVE no node is created at all, so
// non-ARAM modes render byte-identical to the pre-cue DOM.
function _updateNextUpCue(name, cues, provenance) {
  const strip = IB.recommended;
  if (!strip || !strip.parentNode) return;
  let line = document.getElementById("ib-next-cue");
  const active = _isObj(cues) && Object.keys(cues).length > 0;
  if (!active) { if (line) line.remove(); return; }
  if (!line) {
    line = document.createElement("div");
    line.id = "ib-next-cue";
    line.className = "ib-next-cue";
    strip.parentNode.insertBefore(line, strip.nextSibling);
  }
  const item = (typeof name === "string" ? name.trim() : "") || CUE_SENTINEL;
  const cue = _cueFor(cues, name) || CUE_SENTINEL;
  const src = _str(provenance);
  line.innerHTML = "";
  const mk = (cls, txt) => {
    const s = document.createElement("span");
    s.className = cls;
    s.textContent = txt;
    return s;
  };
  // End-of-build (nothing left to buy) collapses item AND cue to the sentinel.
  // Stamping a data-source tag on a row that carries no data reads as broken,
  // so the provenance is suppressed there - the slot still renders at its fixed
  // height, it just stops claiming a source for nothing.
  const hasItem = item !== CUE_SENTINEL;
  line.appendChild(mk("ib-next-cue__item", item));
  line.appendChild(mk("ib-next-cue__sep", "|"));
  line.appendChild(mk("ib-next-cue__val", cue));
  if (src && hasItem) {
    line.appendChild(mk("ib-next-cue__sep", "|"));
    line.appendChild(mk("ib-next-cue__src", src));
  }
  // The " - " joiner collides with the "-" sentinel ("next to buy: - - -"),
  // so the tooltip degrades to a plain statement when there is no next item.
  line.title = hasItem
    ? ("next to buy: " + item + " - " + cue
       + (src ? " - item-interaction cue source: " + src : ""))
    : "next to buy: nothing - build complete";
}

// DS Engine picks - daemon_slayer_picks: [{id, name, delta_dps, gold, scorer?}, ...]
// scorer (s182+) flips the unit suffix per archetype (dps/ehp/%/adps/burst/hps).
// A row that is not an object with a string name is skipped (a null row threw
// a TypeError out of the whole tick), a gold that is not a finite
// non-negative number is left out instead of printing "Infinityg", and the
// strip repaints only when its markup changes (S144-T-1879).
function _renderDsPicks(raw) {
  if (!IB.dsBlock) return;
  const rows = (Array.isArray(raw) ? raw : [])
    .filter((r) => _isObj(r) && _str(r.name))
    .slice(0, MAX_DS_PICKS);
  if (!rows.length || !IB.dsPicks) {
    IB.dsBlock.hidden = true;
    return;
  }
  const html = rows.map((r) => {
    const delta = formatDsDelta(r);  // numeric + fixed-suffix, injection-safe
    const nm = _esc(_str(r.name));
    const g = typeof r.gold === "number" ? r.gold
      : (typeof r.gold === "string" && r.gold.trim()) ? Number(r.gold) : NaN;
    const goldTxt = (Number.isFinite(g) && g >= 0) ? ` ${MID_DOT} ${Math.round(g)}g` : "";
    return `<span class="ds-chip" title="${nm} ${MID_DOT} ${delta}${goldTxt}">`
         + `${nm}<em>${delta}</em></span>`;
  }).join('');
  if (IB.dsPicks.dataset.dsSig !== html) {
    IB.dsPicks.dataset.dsSig = html;
    IB.dsPicks.innerHTML = html;
  }
  IB.dsBlock.hidden = false;
}

function renderItemBuild(p) {
  if (!_isObj(p)) p = {};
  // S144-U-660: TFT has no League item build. A TFT coach's `items` is an
  // advice sentence ("BF Sword+Guinsoos on Yunara (AP carry), Bramble on
  // Diana (tank), ..."), which the owned strip split into League tiles - a
  // live-game imperative (B4) in the DOM, one tile captioned as Bramble
  // Vest 800g. A TFT payload is read as empty, so every strip clears.
  if (p.mode === "tft") p = {};
  _lastItemBuildState = p;
  // Update header label with champion + active variant.
  _updateItemBuildHeader(p.champion, state.mode);
  // In-game multi-build picker (2026-04-26 user request) - mirrors the
  // cs-build-list inside ITEM BUILD, lets the user hot-swap the item
  // set mid-game. Runes + summoners are locked at game start so we
  // only push items; the LCU agent updates the recommended shop order.
  _ibMaybeRenderBuilds(p);
  const owned = _nameList(p.items_display || p.items || p.owned_items, false);
  // SR coach doesn't emit item_build - fall back to sr_items (liveclient-derived
  // build path overlaid by _state_builder) when available. Only string names.
  const _srItemPath = Array.isArray(p.sr_items)
    ? p.sr_items.filter((i) => _isObj(i) && i.next && _str(i.name)).map((i) => _str(i.name))
    : [];
  // The coach path is a string or an array of strings; anything else in it is
  // dropped before _splitItemList(p.item_build, true) joins and splits it.
  const fromBuild = _nameList(p.item_build, true);
  const path = fromBuild.length ? fromBuild : _srItemPath;
  // Defensive dedup: a coach payload occasionally leaves an already-owned
  // item at the front of the build-path array (e.g. Zhonya's appears in
  // both Owned and Recommended -> "next to buy" highlights a completed
  // item). Strip anything already owned from the Recommended path so the
  // UI can never surface that logic error.
  // Matching is substring-both-ways because the coach uses short forms
  // in build-path ("Zhonya's") and long forms in items_display
  // ("Zhonya's Hourglass"). Exact-match would let the dupe through.
  const _norm = s => String(s || "").toLowerCase().replace(/[^a-z0-9]/g, "");
  const ownedNorm = owned.map(_norm).filter(s => s.length >= 3);
  const pathDedup = path.filter(n => {
    const pn = _norm(n);
    if (pn.length < 3) return true;
    return !ownedNorm.some(o => o.includes(pn) || pn.includes(o));
  });
  // Coach can emit per-item reasons via p.item_build_reasons (a map from
  // item name -> short one-liner). Passed to the Recommended tiles so
  // hover shows the "why this next" coaching note. Owned tiles just
  // show name + cost (no reason - it's already bought).
  const itemReasons = _isObj(p.item_build_reasons) ? p.item_build_reasons : {};
  // Comp-conditioned item-interaction cues ride the RECOMMENDED strip only -
  // owned tiles are already bought, so a "what this does vs their comp" cue
  // has nothing to inform. IB.owned deliberately gets no cues.
  const itemCues = _isObj(p.item_interaction_cues) ? p.item_interaction_cues : null;
  renderItemTiles(IB.owned, owned, { withArrows: false });
  renderItemTiles(IB.recommended, pathDedup, {
    withArrows: true, currentGold: p.gold, reasons: itemReasons,
    cues: itemCues,
  });
  // Full-width next-up cue line under the recommended strip. Rendered after
  // the strip so the node ordering is strip-then-line on first paint.
  _updateNextUpCue(pathDedup[0], itemCues, p.item_interaction_provenance);
  _renderDsPicks(p.daemon_slayer_picks);
  state.lastTouch.item_build = Date.now() / 1000;
}

// In-game build chooser state. Lives inside #item-build (NOT the
// champ-select overlay). Pre-game variant selection persists in
// localStorage so this chooser highlights the same row by default.
// Mid-game pushes items only (runes + summoners are locked at game
// start). Declared here so the helpers below can reach it - moved out
// of panels/champ_select.js where the const was orphaned post-split
// (referenced only from this module, throwing ReferenceError on every
// SR/ARAM/Brawl state push).
//
// fetchKey / failed / retryAt (S144-T-1876): the (champion, mode) the list
// was fetched for, so a champion with fewer than two builds or a failed
// fetch is asked once (then once per LIST_RETRY_MS on failure), not on every
// state tick. gen drops a list answer that lands after the champion moved on.
// pending (S144-T-1877): the latest row clicked while a push was in flight;
// it is pushed when that push settles instead of being dropped.
const _ibBuilds = {
  lastChamp:  "",
  lastMode:   "",
  variants:   [],
  chosen:     "",
  inflight:   false,
  lastAppliedKey: "",
  fetchKey:   "",
  failed:     false,
  retryAt:    0,
  gen:        0,
  pending:    null,
};

function _ibSetStatus(text, cls) {
  const el = document.getElementById("ib-builds-status");
  if (!el) return;
  el.className = "ib-builds-status" + (cls ? " " + cls : "");
  el.textContent = text || "";
}
function _ibStorageKey(champion) { return "rc-ingame-build-" + (champion || ""); }
function _ibSavedChoice(champion) {
  try { return localStorage.getItem(_ibStorageKey(champion)) || ""; }
  catch (_) { return ""; }
}
function _ibSaveChoice(champion, variant) {
  try { localStorage.setItem(_ibStorageKey(champion), variant); }
  catch (_) {}
}
// Rows are built through the DOM, never through innerHTML: an item id from a
// variant file is interpolated nowhere, and only an all-digit id gets an
// image (an id carrying a quote used to close the src attribute and add an
// onerror handler). The icon version is ITEMS.version - CHAMPS was never
// imported here, so every render threw a ReferenceError that the fetch
// .catch swallowed and the chooser never showed a row (S144-T-1875).
function _ibRenderRows(variants, chosen) {
  const wrap = document.getElementById("ib-build-list");
  if (!wrap) return;
  wrap.innerHTML = "";
  const rows = (Array.isArray(variants) ? variants : [])
    .filter((v) => _isObj(v) && typeof v.key === "string" && v.key);
  if (!rows.length) return;
  const ver = _ddVer();
  const diffIds = diffVariantItemIds(rows.map((v) => ({
    item_ids: (Array.isArray(v.item_ids) ? v.item_ids : []).map(_itemId).filter(Boolean),
  })));
  rows.forEach((v) => {
    const row = document.createElement("div");
    const isExp = v.key === "experimental";
    row.className = "cs-build-row" + (v.key === chosen ? " selected" : "")
      + (isExp ? " experimental" : "");
    row.dataset.variant = v.key;
    const cb = document.createElement("div");
    cb.className = "cs-build-checkbox"; row.appendChild(cb);
    const meta = document.createElement("div");
    meta.className = "cs-build-meta";
    const label = document.createElement("div");
    label.className = "cs-build-label";
    label.textContent = _str(v.label) || v.key;
    meta.appendChild(label);
    const runes = document.createElement("div");
    runes.className = "cs-build-runes";
    runes.textContent = _str(v.keystone) || "-";
    meta.appendChild(runes);
    row.appendChild(meta);
    const items = document.createElement("div");
    items.className = "cs-build-items";
    const ids = Array.isArray(v.item_ids) ? v.item_ids : [];
    const names = Array.isArray(v.item_names) ? v.item_names : [];
    ids.slice(0, 4).forEach((raw, idx) => {
      const iid = _itemId(raw);
      if (!iid) return;
      const cell = document.createElement("div");
      const isDiff = diffIds.has(iid);
      cell.className = "cs-build-item" + (isDiff ? " cs-build-item--diff" : "");
      const nm = _str(names[idx]) || ("item " + iid);
      cell.title = isDiff ? `${nm} (differs across variants)` : nm;
      const img = document.createElement("img");
      img.src = `/data/ddragon/${ver}/img/item/${iid}.png`;
      img.alt = "";
      img.onerror = () => { img.style.display = "none"; };
      cell.appendChild(img);
      items.appendChild(cell);
    });
    row.appendChild(items);
    row.addEventListener("click", () => _ibOnRowClick(v.key));
    wrap.appendChild(row);
  });
}
function _ibMarkSelectedRow(variantKey) {
  const wrap = document.getElementById("ib-build-list");
  if (!wrap) return;
  wrap.querySelectorAll(".cs-build-row").forEach((r) => {
    if (r.dataset.variant === variantKey) r.classList.add("selected");
    else r.classList.remove("selected");
  });
}
// One push at a time. A row clicked while a push is in flight is remembered
// and pushed when it settles (it used to be dropped, and the earlier push's
// success then re-highlighted the earlier row). A push that does not answer
// within IB_PUSH_TIMEOUT_MS is aborted and reads "push failed", so the
// chooser is never pinned at "pushing..." (S144-T-1877). Success needs
// ok === true.
function _ibPushItems(champion, variant, mode) {
  if (!champion || !variant) return;
  const key = champion + "|" + mode + "|" + variant;
  if (key === _ibBuilds.lastAppliedKey) return;
  if (_ibBuilds.inflight) {
    _ibBuilds.pending = { champion, variant, mode };
    return;
  }
  _ibBuilds.inflight = true;
  _ibSetStatus("pushing...", "busy");
  const ctl = typeof AbortController === "function" ? new AbortController() : null;
  const timer = setTimeout(() => { if (ctl) ctl.abort(); }, IB_PUSH_TIMEOUT_MS);
  const settle = (data) => {
    clearTimeout(timer);
    _ibBuilds.inflight = false;
    const ok = _isObj(data) && data.ok === true;
    if (ok) {
      _ibBuilds.lastAppliedKey = key;
      _ibSaveChoice(champion, variant);
    }
    const next = _ibBuilds.pending;
    _ibBuilds.pending = null;
    if (next && (next.champion + "|" + next.mode + "|" + next.variant) !== key) {
      _ibPushItems(next.champion, next.variant, next.mode);
      return;
    }
    if (!ok) { _ibSetStatus("push failed", "err"); return; }
    _ibSetStatus(CHECK + " " + (_str(data.label) || variant), "ok");
    if (champion === _ibBuilds.lastChamp && mode === _ibBuilds.lastMode) {
      _ibMarkSelectedRow(variant);
    }
  };
  fetch("/api/loadout/apply", {
    method: "POST", cache: "no-store",
    headers: { "Content-Type": "application/json" },
    signal: ctl ? ctl.signal : undefined,
    body: JSON.stringify({
      champion: champion, variant: variant, mode: mode,
      push_runes: false, push_summoners: false, push_items: true,
    }),
  })
    .then((r) => (r && r.ok ? r.json() : releaseBody(r)))
    .then(settle, () => settle(null));
}
function _ibOnRowClick(variant) {
  if (!variant) return;
  _ibBuilds.chosen = variant;
  _ibBuilds.lastAppliedKey = "";
  _ibMarkSelectedRow(variant);
  if (_ibBuilds.lastChamp && _ibBuilds.lastMode) {
    _ibPushItems(_ibBuilds.lastChamp, variant, _ibBuilds.lastMode);
  }
}
// Items 178/179 collapsed every SR/ARAM/Arena champion into a SINGLE
// "<mode>-collapsed" variant carrying build_paths[] (one per archetype:
// Crit/On-Hit/Lethality...). Flatten those into selectable rows keyed
// "<variant>:<path>" - the same colon form champ_select.js uses and the
// /api/loadout/apply resolver overlays. Falls back to the variant itself
// for any legacy non-collapsed variant. Without this the chooser saw a
// single variant and the < 2 guard hid it for every champion.
// Every field is shape-checked: a row needs a string key (a duplicate key is
// dropped - two rows sharing one would highlight together), labels and the
// keystone are strings, item ids are digit-only strings and item names are
// strings (S144-T-1876).
function _ibRow(key, label, keystone, ids, names) {
  // Ids and names are filtered as PAIRS so a dropped junk id never shifts
  // the next item's name onto the wrong icon.
  const nameArr = Array.isArray(names) ? names : [];
  const pairs = (Array.isArray(ids) ? ids : [])
    .map((id, i) => [_itemId(id), _str(nameArr[i])])
    .filter((pair) => pair[0]);
  return {
    key,
    label:      _str(label) || key,
    keystone:   _str(keystone) || "-",
    item_ids:   pairs.map((pair) => pair[0]),
    item_names: pairs.map((pair) => pair[1]),
  };
}
function _ibFlattenRows(variants) {
  const rows = [];
  const seen = new Set();
  const add = (row) => {
    if (!row.key || seen.has(row.key)) return;
    seen.add(row.key);
    rows.push(row);
  };
  (Array.isArray(variants) ? variants : []).forEach((v) => {
    if (!_isObj(v)) return;
    const vkey = _str(v.key, 128);
    if (!vkey) return;
    const paths = (Array.isArray(v.build_paths) ? v.build_paths : [])
      .filter((p) => _isObj(p) && _str(p.key, 128));
    if (paths.length) {
      paths.forEach((p) => {
        add(_ibRow(vkey + ":" + _str(p.key, 128), p.label,
          p.keystone || v.keystone, p.item_ids, p.items || p.item_names));
      });
    } else {
      add(_ibRow(vkey, v.label, v.keystone, v.item_ids, v.item_names));
    }
  });
  return rows;
}
function _ibHideBuilds() {
  const block = document.getElementById("ib-builds-block");
  if (block) block.hidden = true;
}
function _ibFetchAndRender(champion, mode) {
  const gen = ++_ibBuilds.gen;
  const fail = () => {
    if (gen !== _ibBuilds.gen) return;
    _ibBuilds.failed = true;
    _ibBuilds.retryAt = Date.now() + LIST_RETRY_MS;
    _ibHideBuilds();
  };
  _listFetch(champion, mode)
    .then((data) => {
      // A late answer for a champion / mode the panel has moved off.
      if (gen !== _ibBuilds.gen) return;
      if (!_isObj(data)) { fail(); return; }
      const rows = _ibFlattenRows(data.variants);
      _ibBuilds.variants = rows;
      if (rows.length < 2) {
        // <2 selectable builds is uninteresting - hide rather than
        // clutter the small panel.
        _ibHideBuilds();
        return;
      }
      const block = document.getElementById("ib-builds-block");
      if (block) block.hidden = false;
      // Default highlight: persisted pre-game choice if it's still a valid
      // row for this champion+mode; otherwise the primary path (rows[0],
      // ordered primary-first by the collapse tool).
      const saved = _ibSavedChoice(champion);
      const valid = rows.some((v) => v.key === saved);
      _ibBuilds.chosen = (saved && valid) ? saved : rows[0].key;
      _ibRenderRows(rows, _ibBuilds.chosen);
      _ibSetStatus("ready - " + rows.length + (rows.length === 1 ? " build" : " builds"), "");
    })
    .catch(fail);
}
function _ibMaybeRenderBuilds(p) {
  // Only show in modes where loadout variants make sense + the live
  // champion is known. Skip Arena/TFT (no fixed builds) and client mode.
  const mode = state.mode;
  const champion = _isObj(p) ? _str(p.champion) : "";
  if (!champion || !["sr","aram","brawl"].includes(mode)) {
    _ibHideBuilds();
    return;
  }
  const fetchKey = champion + "|" + mode;
  if (fetchKey === _ibBuilds.fetchKey
      && (!_ibBuilds.failed || Date.now() < _ibBuilds.retryAt)) {
    // Already fetched (or fetching, or backing off) for this champion+mode.
    // A tick in another mode hid the block; rows already rendered for this
    // champion+mode come back without a refetch.
    if (_ibBuilds.variants.length >= 2) {
      const block = document.getElementById("ib-builds-block");
      if (block) block.hidden = false;
    }
    return;
  }
  if (fetchKey !== _ibBuilds.fetchKey) {
    _ibBuilds.lastChamp = champion;
    _ibBuilds.lastMode  = mode;
    _ibBuilds.variants = [];
    _ibBuilds.chosen = "";
    _ibBuilds.lastAppliedKey = "";
    _ibBuilds.pending = null;
    _ibHideBuilds();
  }
  _ibBuilds.fetchKey = fetchKey;
  _ibBuilds.failed = false;
  _ibFetchAndRender(champion, mode);
}

export {
  IB, IB_PUSH_TIMEOUT_MS,
  renderItemBuild, renderItemTiles, _updateItemBuildHeader,
  _ibPushItems, _ibMaybeRenderBuilds, _ibFetchAndRender,
  _ibSetStatus, _ibRenderRows, _ibMarkSelectedRow, _ibSaveChoice,
};
