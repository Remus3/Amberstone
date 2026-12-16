/* Build Insights view (item 273 item-WPA + item 275 skill-WPA tab +
 * rune-WPA tab + summoner-spell-WPA tab, competitor-WPA lift).
 *
 * Four WPA table tabs share one render engine (_TABLE_KEYS); the five
 * chart tabs (Game Length, Snowball, Game Flow, OP Score, Benchmarks) are
 * self-contained panels in their own modules, dispatched by _renderActive.
 * The table tabs:
 *   Items  -> GET /api/item-wpa  (the shipped item table, default tab):
 *     Item (icon + name) | WPA (signed pp + confidence bar) | Buys (n) |
 *     Expected WP (%) | Win Rate (%)
 *   Skills -> GET /api/skill-wpa (the first-maxed basic, ult excluded):
 *     Champion (icon + name) | Skill (Q/W/E badge) | WPA (signed pp +
 *     confidence bar) | Games (n) | Expected WP (%) | Win Rate (%)
 *   Runes  -> GET /api/rune-wpa  (the per-rune pick, stat shards excluded):
 *     Rune (icon + name) | Slot (keystone/minor badge) | WPA (signed pp +
 *     confidence bar) | Picks (n) | Expected WP (%) | Win Rate (%)
 *   Spells -> GET /api/summspell-wpa (per spell; each participant row
 *     contributes its two picks):
 *     Spell (icon + name) | WPA (signed pp + confidence bar) | Picks (n) |
 *     Expected WP (%) | Win Rate (%)
 *
 * All are selection-bias-corrected residuals (Win Rate minus Expected WP)
 * over the operator's match history - DESCRIPTIVE personal-corpus lenses,
 * not meta winrates. Skills are a WEAKER signal than items: shrink + min_n
 * are load-bearing, trust rows by the sample bar. Each route is 5min
 * TTL-cached server-side; each tab fetches once per tab-switch (+ debounced
 * min_n re-fetch) and sorts the already-fetched array client-side (no
 * network on a column-header click).
 *
 * ?ui_mock=1 short-circuits each tab to its fixture under web/data/ui_mock/
 * (build_insights.json / build_insights_skill.json / rune_wpa.json /
 * summspell_wpa.json) so #build-insights renders without a populated
 * rewind DB (mirrors the last_match.js _lmMockLoad pattern).
 */
import { ITEMS, CHAMPS, DDRAGON_FALLBACK_VERSION } from '../lib/items_index.js';
import { htmlToText, releaseBody } from '../lib/helpers.js';
import { renderDurationWinrate } from './duration_winrate.js';
import { renderChampBenchmarks } from './champ_benchmarks.js';
import { renderPerfCurve } from './perf_curve.js';
import { renderOpScore } from './op_score.js';
import { renderSnowballElasticity } from './snowball_elasticity.js';

const ITEM_MOUNT_ID = 'bi-table-mount';
const SKILL_MOUNT_ID = 'bi-skill-table-mount';
const RUNE_MOUNT_ID = 'bi-rune-table-mount';
const SPELL_MOUNT_ID = 'bi-spell-table-mount';
const DEFAULT_MIN_N = 20;

function _ddragonVersion() {
  return (ITEMS && ITEMS.version) || DDRAGON_FALLBACK_VERSION;
}

// HTML-escape free-form strings (item / champ / rune / spell names, slot
// kind) before they go into innerHTML. The WPA rows carry names from the
// rewind DB + DDragon; escape defensively, mirroring the sibling panels'
// local _esc pattern (ds_matchup.js, last_match.js).
function _esc(s) {
  return String(s == null ? "" : s)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

// DDragon rune shortDesc is HTML (e.g. "<b>3</b> attacks" +
// <lol-uikit-tooltipped-keyword ...>adaptive damage</...>). For a plain-text
// title= tooltip we strip ALL tags + decode the handful of entities DDragon
// emits, then collapse whitespace. Null-safe. (This differs from
// lib/lol_descriptions._cleanLolHtml, which KEEPS <b>/<i>/<br> for an
// innerHTML tooltip surface - here we want plain text, which the caller
// _esc()s.) The shared lib/helpers.htmlToText does the work: it strips to a
// fixpoint and decodes &amp; last (CodeQL js/double-escaping,
// js/incomplete-multi-character-sanitization).
function _stripHtml(s) {
  return htmlToText(s);
}

// Compose a rune hover-title: "Name - stripped effect" (name-only when the
// description is missing/blank). The caller _esc()s the result before it goes
// into a template-string title="" attribute.
function _runeTitle(name, shortDesc) {
  const n = String(name == null ? "" : name);
  const d = _stripHtml(shortDesc);
  return d ? (n + " - " + d) : n;
}

// Rune-effect descriptions for the rune-WPA tab. The /api/rune-wpa rows carry
// {rune_id, name, icon} with NO description, so we lazy-load the DDragon rune
// catalog (/api/dictionary/runes - a list of 5 style trees) once and fold the
// leaf runes' shortDesc into {rune_id -> stripped-text}. When it lands we
// re-render the rune tab so the rows get their descriptive titles. Failure is
// silent: the tooltip falls back to the rune NAME only.
//
// S144-U-445 (c): only a GOOD catalog is kept (for the page's life) and sets
// ready. A failed one (non-2xx - the route answers 404 / 500 on a missing or
// unreadable file -, a network error or a synchronous fetch throw, a body
// that is not JSON or not a list holding at least one rune, or no answer
// after _RUNE_DESC_TIMEOUT_MS, aborted) is NOT kept: titles stay name-only
// and a visit to the Runes tab after _RUNE_DESC_FAIL_TTL_MS asks again
// (_ensureFetched). It used to be marked ready with an empty map until a
// page reload, a null tree / slot threw inside the fold and did the same,
// and a request that never answered held the loader open with no re-ask.
// A bad row is skipped. Only the request the slot still names may settle
// it, so a late answer does not land. Errors are served no-store
// (dashboard/_handler.py _send), so a force-cache retry still reaches the
// route.
const _RUNE_DESC_FAIL_TTL_MS = 30 * 1000;
const _RUNE_DESC_TIMEOUT_MS = 15 * 1000;
const _RUNE_DESC = { ready: false, req: null, failedAt: null, byId: {} };

// runesReforged trees -> {rune_id: stripped shortDesc}, or null when the
// body holds no rune with a readable id. Non-object trees, slots and runes
// and a rune whose id is not text or a finite number are skipped.
function _parseRuneDescs(trees) {
  if (!Array.isArray(trees)) return null;
  const isObj = (v) => !!v && typeof v === 'object' && !Array.isArray(v);
  const byId = {};
  let n = 0;
  for (const tree of trees) {
    if (!isObj(tree) || !Array.isArray(tree.slots)) continue;
    for (const slot of tree.slots) {
      if (!isObj(slot) || !Array.isArray(slot.runes)) continue;
      for (const rune of slot.runes) {
        if (!isObj(rune)) continue;
        const id = _text(rune.id);
        if (id === null) continue;
        byId[id] = typeof rune.shortDesc === 'string'
          ? _stripHtml(rune.shortDesc) : '';
        n += 1;
      }
    }
  }
  return n ? byId : null;
}

function _loadRuneDescs() {
  const c = _RUNE_DESC;
  if (c.ready) return Promise.resolve(c.byId);
  if (c.req) return c.req.promise;
  if (typeof c.failedAt === 'number'
      && (Date.now() - c.failedAt) < _RUNE_DESC_FAIL_TTL_MS) {
    return Promise.resolve(c.byId);
  }
  const ctl = (typeof AbortController === 'function')
    ? new AbortController() : null;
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
    if (!parsed) {
      c.failedAt = Date.now();
      done(c.byId);
      return;
    }
    c.byId = parsed;
    c.ready = true;
    c.failedAt = null;
    done(c.byId);
    // Re-stamp the rune-tab titles now that descriptions are available (only
    // if that tab has already loaded its rows; no-op otherwise).
    if (_ST.runes && _ST.runes.loaded) _render(_RUNES_TAB);
  };
  req.timer = setTimeout(() => {
    req.timer = null;
    if (c.req !== req) return;
    if (ctl) ctl.abort();
    settle(null);
  }, _RUNE_DESC_TIMEOUT_MS);
  const opts = { cache: 'force-cache', headers: { 'Accept': 'application/json' } };
  if (ctl) opts.signal = ctl.signal;
  let sent;
  try {
    sent = fetch('/api/dictionary/runes', opts);
  } catch (err) {
    sent = Promise.reject(err);
  }
  Promise.resolve(sent)
    .then((r) => (r && r.ok ? r.json() : releaseBody(r)))
    .then((j) => {
      let parsed = null;
      try { parsed = _parseRuneDescs(j); } catch (_) { parsed = null; }
      settle(parsed);
    }, () => settle(null))
    .catch(() => settle(null));
  return req.promise;
}

// S144-U-411: a payload identity value (a name, an id, a skill letter) as
// display text: a non-blank string (trimmed) or a finite number, else null.
// An object name painted "[object Object]"; a missing one a dangling
// "Rune " with nothing after it.
function _text(v) {
  if (typeof v === 'string') {
    const t = v.trim();
    return t ? t : null;
  }
  if (typeof v === 'number' && isFinite(v)) return String(v);
  return null;
}

// S144-U-411: a row's display name: its name, else "<Kind> <id>", else
// "Unknown <noun>" (the table's head says which kind of row it is).
function _rowName(name, id, kind, noun) {
  const n = _text(name);
  if (n !== null) return n;
  const i = _text(id);
  return i !== null ? kind + ' ' + i : 'Unknown ' + noun;
}

// S144-U-411: an OWN key of a lookup map, else undefined. A payload id
// such as "constructor" read the map's prototype (a function) as a value.
function _own(map, key) {
  return map && Object.prototype.hasOwnProperty.call(map, key)
    ? map[key] : undefined;
}

// S144-U-411: the icon slugs and ids that may reach an <img> src and its
// onerror JavaScript. Anything else draws no icon (the name stays the
// legible fallback): a quote in a payload icon broke out of the attribute
// and an object icon fetched ".../[object Object].png".
const _SAFE_ITEM_ID = /^\d+$/;
const _SAFE_SPELL_SLUG = /^[A-Za-z0-9_]+$/;
const _SAFE_RUNE_PATH = /^[A-Za-z0-9_]+(?:[/.-][A-Za-z0-9_]+)*$/;

// Item-icon URL: local DDragon mirror first (matches last_match.js +
// item_build.js); the onerror handler falls back to the official CDN
// at the same patch, then hides the broken <img> so the name text
// remains the legible fallback.
function _itemImgTag(id) {
  const iid = _text(id);
  if (iid === null || !_SAFE_ITEM_ID.test(iid)) return '';
  const ver = _ddragonVersion();
  const localUrl = `/data/ddragon/${ver}/img/item/${iid}.png`;
  const cdnUrl = `https://ddragon.leagueoflegends.com/cdn/${ver}/img/item/${iid}.png`;
  const onErr =
    `if(this.dataset.cdn){this.style.display='none';}` +
    `else{this.dataset.cdn='1';this.src='${cdnUrl}';}`;
  return `<img class="bi-item-icon" src="${localUrl}" alt="" loading="lazy" onerror="${onErr}">`;
}

// Champion-square URL: resolve championId -> DDragon slug via CHAMPS.byId
// (async-hydrated from /data/champions_index.json by items_index.js).
// Mirrors the CHAMPS.byId slug lookup in `_renderTcRow` of
// web/js/panels/last_match.js. When the index is not yet loaded the
// slug is empty -> name-only render (documented fallback). Same local-then
// -CDN onerror chain as the item icon.
function _champImgTag(cid) {
  const id = _text(cid);
  const slug = id === null ? undefined : _own(CHAMPS && CHAMPS.byId, id);
  // S144-U-411: own keys and a plain slug only (see _SAFE_SPELL_SLUG).
  if (typeof slug !== 'string' || !_SAFE_SPELL_SLUG.test(slug)) return '';
  const ver = (CHAMPS && CHAMPS.version) || _ddragonVersion();
  const localUrl = `/data/ddragon/${ver}/img/champion/${slug}.png`;
  const cdnUrl = `https://ddragon.leagueoflegends.com/cdn/${ver}/img/champion/${slug}.png`;
  const onErr =
    `if(this.dataset.cdn){this.style.display='none';}` +
    `else{this.dataset.cdn='1';this.src='${cdnUrl}';}`;
  return `<img class="bi-champ-icon" src="${localUrl}" alt="" loading="lazy" onerror="${onErr}">`;
}

// Rune-icon URL: the API row carries the DDragon perk-images relative path
// (e.g. perk-images/Styles/Domination/Electrocute/Electrocute.png). DDragon
// serves these at cdn/img/<icon>; try the local mirror first, then the
// official CDN, then hide the broken <img> so the name text remains the
// legible fallback. perk-images is patch-invariant (no version segment in
// the relative path itself).
function _runeImgTag(icon) {
  if (typeof icon !== 'string' || !_SAFE_RUNE_PATH.test(icon)) return '';
  const ver = _ddragonVersion();
  const localUrl = `/data/ddragon/${ver}/img/${icon}`;
  const cdnUrl = `https://ddragon.leagueoflegends.com/cdn/img/${icon}`;
  const onErr =
    `if(this.dataset.cdn){this.style.display='none';}` +
    `else{this.dataset.cdn='1';this.src='${cdnUrl}';}`;
  return `<img class="bi-rune-icon" src="${localUrl}" alt="" loading="lazy" onerror="${onErr}">`;
}

// Spell-icon URL: the API row carries the DDragon spell id slug (e.g.
// SummonerFlash). The local mirror serves it at /icons/spells/<slug>.png
// (routes_static); the onerror handler falls back to the official CDN
// img/spell/<slug>.png at the current patch, then hides the broken <img>
// so the name text remains the legible fallback.
function _spellImgTag(icon) {
  if (typeof icon !== 'string' || !_SAFE_SPELL_SLUG.test(icon)) return '';
  const ver = _ddragonVersion();
  const localUrl = `/icons/spells/${icon}.png`;
  const cdnUrl = `https://ddragon.leagueoflegends.com/cdn/${ver}/img/spell/${icon}.png`;
  const onErr =
    `if(this.dataset.cdn){this.style.display='none';}` +
    `else{this.dataset.cdn='1';this.src='${cdnUrl}';}`;
  return `<img class="bi-spell-icon" src="${localUrl}" alt="" loading="lazy" onerror="${onErr}">`;
}

// Confidence bar: how much of the raw wpa survives shrink, in 5 segments.
// shrink(n) = n / (n + 5); segments_filled = round(shrink(n) * 5),
// clamped 1..5. n=5 -> ~3, n=20 -> ~4, n>=45 -> 5.
function _confSegments(n) {
  const nn = Number(n) || 0;
  const shrink = nn / (nn + 5);
  let filled = Math.round(shrink * 5);
  if (filled < 1) filled = 1;
  if (filled > 5) filled = 5;
  return filled;
}

// S144-U-408: a payload value as a finite number, else null. A number or a
// numeric string reads as itself; null, a missing key, "", a non-numeric
// string, an object and a JSON 1e400 (Infinity) read as null, so no row
// value paints "NaN", "Infinity" or a false 0.
function _finite(v) {
  if (typeof v === 'number') return isFinite(v) ? v : null;
  if (typeof v === 'string' && v.trim() !== '') {
    const x = Number(v);
    return isFinite(x) ? x : null;
  }
  return null;
}

// S144-U-408: the "-" no-data sentinel, aria-hidden beside a hidden
// "not available" (a screen reader said "dash" for a bare "-").
function _naHtml() {
  return `<span aria-hidden="true">-</span>${_sr('not available')}`;
}

function _pct(frac) {
  // 0..1 fraction -> "NN.N%"
  return (Number(frac) * 100).toFixed(1) + '%';
}

// S144-U-408: a rate cell: "NN.N%", or the sentinel for a non-number (a
// missing rate painted "NaN%" and a null one a false "0.0%").
function _pctCellHtml(frac) {
  const v = _finite(frac);
  return v === null ? _naHtml() : _pct(v);
}

// S144-U-408: a sample count as a non-negative number, else null. The count
// cell paints this number, never the payload's own text (a string count
// was written into innerHTML raw and rendered as markup).
function _count(n) {
  const v = _finite(n);
  return v === null || v < 0 ? null : v;
}

function _signedPP(wpa) {
  // wpa is a 0..1 residual; display as signed percentage points.
  const pp = Number(wpa) * 100;
  const sign = pp >= 0 ? '+' : '';
  return sign + pp.toFixed(2);
}

// S144-U-406: a visually hidden run (the .bi-sr clip box). The painted
// figure beside it is aria-hidden, so a screen reader hears these words in
// its place and a sighted reader sees the figure only.
function _sr(words) {
  return `<span class="bi-sr">${_esc(words)}</span>`;
}

// S144-U-406: the signed residual in words, read from the painted figure
// itself so paint and speech never disagree: "+9.56" -> "plus 9.56
// percentage points", "-7.56" -> "minus ...", "+0.00" / "-0.00" -> "0.00
// percentage points", a non-number ("NaN") -> "not available".
function _spokenPP(wpa) {
  const shown = _signedPP(wpa);
  const mag = shown.replace(/^[+-]/, '');
  if (!isFinite(Number(mag))) return 'not available';
  if (Number(mag) === 0) return mag + ' percentage points';
  return (shown.charAt(0) === '-' ? 'minus ' : 'plus ') + mag +
    ' percentage points';
}

// S144-U-406: the painted figure (with its CSS triangle) and the 5-segment
// bar stay drawn but aria-hidden; ONE hidden run says the residual and the
// sample confidence ("plus 9.56 percentage points, high confidence"). The
// bar keeps its title for the mouse.
//
// S144-U-408: a residual that is not a finite number paints the "-"
// sentinel in the neutral bi-na class (no triangle, no good / bad hue) and
// says "not available"; it painted "NaN" in red, "+Infinity", or a green
// "+0.00" for a missing residual.
function _confCellHtml(it) {
  const wpa = _finite(it && it.wpa);
  const cls = wpa === null ? 'bi-na' : (wpa >= 0 ? 'bi-pos' : 'bi-neg');
  const count = _count(it && it.n);
  const n = count === null ? 0 : count;
  const filled = _confSegments(n);
  let segs = '';
  for (let i = 0; i < 5; i++) {
    const on = i < filled ? ' is-on' : '';
    segs += `<span class="bi-seg ${cls}${on}"></span>`;
  }
  return (
    `<span class="bi-wpa-val ${cls}" aria-hidden="true">` +
    `${wpa === null ? '-' : _signedPP(wpa)}</span>` +
    `<span class="bi-conf" aria-hidden="true" title="sample confidence ` +
    `(${count === null ? 'no count' : count})">${segs}</span>` +
    _sr(`${wpa === null ? 'not available' : _spokenPP(wpa)}, ` +
        `${_confWord(n)} confidence`)
  );
}

// --- per-tab state + config -----------------------------------------
function _mkState() {
  return {
    items: [],
    sortKey: 'wpa',
    sortDir: 'desc',
    loaded: false,
    inFlight: false,
    failed: false,
    // S144-U-950: request sequence; a reply whose seq is stale is dropped.
    seq: 0,
  };
}

const _ITEMS_TAB = {
  key: 'items',
  mountId: ITEM_MOUNT_ID,
  endpoint: '/api/item-wpa',
  mockUrl: '/data/ui_mock/build_insights.json',
  emptyMsg: 'No item data yet - play a few games',
  failMsg: 'Item stats unavailable.',
  emptyUnit: 'buys per item',
  tableName: 'Win probability added per item',
  headLabel: 'Item',
  nLabel: 'Buys',
  iconTag(it) { return _itemImgTag(it && it.item_id); },
  label(it) {
    return _rowName(it && it.name, it && it.item_id, 'Item', 'item');
  },
  rowCells(it) {
    const name = this.label(it);
    return (
      `<td class="bi-c-item"><span class="bi-item">${this.iconTag(it)}` +
      `<span class="bi-item-name">${_esc(name)}</span></span></td>`
    );
  },
};

const _SKILLS_TAB = {
  key: 'skills',
  mountId: SKILL_MOUNT_ID,
  endpoint: '/api/skill-wpa',
  mockUrl: '/data/ui_mock/build_insights_skill.json',
  emptyMsg: 'No skill data yet - play a few games',
  failMsg: 'Skill stats unavailable.',
  emptyUnit: 'games per champion skill-max',
  tableName: 'Win probability added per champion skill max',
  headLabel: 'Champion',
  extraHead: 'Skill',
  nLabel: 'Games',
  iconTag(it) { return _champImgTag(it && it.champion_id); },
  label(it) {
    return _rowName(it && it.champion, it && it.champion_id, 'Champ',
      'champion');
  },
  rowCells(it) {
    const name = this.label(it);
    // S144-U-411: a missing skill letter paints the "-" sentinel, not a
    // "?" chip (spoken "question mark"); an object one painted
    // "[object Object]".
    const skill = _text(it && it.skill);
    const badge = skill === null ? _naHtml()
      : `<span class="bi-skill-badge">${_esc(skill)}</span>`;
    return (
      `<td class="bi-c-champ"><span class="bi-champ">${this.iconTag(it)}` +
      `<span class="bi-champ-name">${_esc(name)}</span></span></td>` +
      `<td class="bi-c-skill">${badge}</td>`
    );
  },
  // S144-U-564: one champion can max different basics first in different
  // games (the measured /api/skill-wpa payload carries 56 such champions),
  // so a takeaway mover named by its champion alone ("Sona +16.09pp") did
  // not say which row it was. The rail draws the table's own skill badge
  // beside the name and says "maxed first" to a screen reader. A missing
  // letter adds nothing (the name stays, as before).
  railTag(it) {
    const skill = _text(it && it.skill);
    if (skill === null) return '';
    return `<span class="bi-skill-badge">${_esc(skill)}</span>` +
      _sr('maxed first');
  },
};

// Slot-kind badge for a rune row: KEY (keystone) vs MIN (minor).
// S144-U-406: the painted KEY / MIN is aria-hidden beside a hidden
// "keystone" / "minor" (a screen reader spelled "K E Y" and read "MIN" as
// "minute").
//
// S144-U-411: a slot kind other than keystone / minor (core/rune_wpa.py
// emits only those two) paints the "-" sentinel. A missing kind painted
// "MIN" and SAID "minor", a claim the payload never made, and an unknown
// kind became a CSS class.
function _slotBadgeHtml(it) {
  const kind = it && it.slot_kind;
  if (kind !== 'keystone' && kind !== 'minor') return _naHtml();
  const key = kind === 'keystone';
  const k = kind;
  return `<span class="bi-slot-badge bi-slot-${k}" title="${k}">` +
    `<span aria-hidden="true">${key ? 'KEY' : 'MIN'}</span>` +
    `${_sr(key ? 'keystone' : 'minor')}</span>`;
}

const _RUNES_TAB = {
  key: 'runes',
  mountId: RUNE_MOUNT_ID,
  endpoint: '/api/rune-wpa',
  mockUrl: '/data/ui_mock/rune_wpa.json',
  emptyMsg: 'No rune data yet - play a few games',
  failMsg: 'Rune stats unavailable.',
  emptyUnit: 'picks per rune',
  tableName: 'Win probability added per rune',
  headLabel: 'Rune',
  extraHead: 'Slot',
  nLabel: 'Picks',
  iconTag(it) { return _runeImgTag(it && it.icon); },
  label(it) {
    return _rowName(it && it.name, it && it.rune_id, 'Rune', 'rune');
  },
  rowCells(it) {
    const rid = _text(it && it.rune_id);
    const name = this.label(it);
    // Descriptive hover: "Name - effect". The desc comes from the lazy-loaded
    // DDragon catalog keyed by rune_id (empty until it lands -> name-only).
    // _esc() is mandatory: this value is interpolated into a title="" attr.
    // S144-U-411: own keys only (a "constructor" id read the prototype).
    const found = rid === null ? undefined : _own(_RUNE_DESC.byId, rid);
    const desc = typeof found === 'string' ? found : '';
    const title = _esc(_runeTitle(name, desc));
    return (
      `<td class="bi-c-rune"><span class="bi-rune" title="${title}">${this.iconTag(it)}` +
      `<span class="bi-rune-name">${_esc(name)}</span></span></td>` +
      `<td class="bi-c-slot">${_slotBadgeHtml(it)}</td>`
    );
  },
};

// S144-U-560: the Spells request sends no queue, so the table pools every
// recorded mode, and DDragon names a mode-only spell after the spell it
// mirrors: Arena's Flash (2202) is a second "Flash" beside id 4, and the
// Ultimate Spellbook's unpicked slots are "Placeholder". A spell DDragon
// summoner.json lists for exactly ONE of these modes carries that mode
// after its name. Pinned to DDragon by
// tests/snapshot_panels/test_build_insights_spell_mode_label.py.
const _SPELL_MODE_ONLY = {
  30: 'Poro King', 31: 'Poro King',
  54: 'Ultimate Spellbook', 55: 'Ultimate Spellbook',
  2201: 'Arena', 2202: 'Arena',
};

function _spellLabel(it) {
  const name = _rowName(it && it.name, it && it.spell_id, 'Spell', 'spell');
  const id = _text(it && it.spell_id);
  const mode = id === null ? undefined : _own(_SPELL_MODE_ONLY, id);
  return typeof mode === 'string' ? `${name} (${mode})` : name;
}

const _SPELLS_TAB = {
  key: 'spells',
  mountId: SPELL_MOUNT_ID,
  endpoint: '/api/summspell-wpa',
  mockUrl: '/data/ui_mock/summspell_wpa.json',
  emptyMsg: 'No spell data yet - play a few games',
  failMsg: 'Spell stats unavailable.',
  emptyUnit: 'picks per spell',
  tableName: 'Win probability added per summoner spell',
  headLabel: 'Spell',
  nLabel: 'Picks',
  iconTag(it) { return _spellImgTag(it && it.icon); },
  label(it) { return _spellLabel(it); },
  rowCells(it) {
    const name = this.label(it);
    return (
      `<td class="bi-c-spell"><span class="bi-spell">${this.iconTag(it)}` +
      `<span class="bi-spell-name">${_esc(name)}</span></span></td>`
    );
  },
};

const _ST = {
  items: _mkState(),
  skills: _mkState(),
  runes: _mkState(),
  spells: _mkState(),
  minN: DEFAULT_MIN_N,
  active: 'items',
  debounceTimer: null,
  wired: false,
};
// Mock promises are per-tab so a min_n change can null + re-fetch one.
const _MOCK = { items: null, skills: null, runes: null, spells: null };

function _isMock() {
  return !!(document.body && document.body.dataset.uiMock === '1');
}

function _mockLoad(tab) {
  if (_MOCK[tab.key]) return _MOCK[tab.key];
  _MOCK[tab.key] = fetch(tab.mockUrl, { cache: 'no-store' })
    .then((r) => (r && r.ok ? r.json() : releaseBody(r)))
    .catch(() => null);
  return _MOCK[tab.key];
}

// S144-U-408: a row whose sort key is not a number sorts LAST in both
// directions (a junk residual read as 0 outranked every negative row).
function _sortRows(st) {
  const key = st.sortKey;
  const dir = st.sortDir === 'asc' ? 1 : -1;
  st.items.sort((a, b) => {
    const av = _finite(a && a[key]);
    const bv = _finite(b && b[key]);
    if (av === null || bv === null) {
      return (av === null ? 1 : 0) - (bv === null ? 1 : 0);
    }
    if (av < bv) return -1 * dir;
    if (av > bv) return 1 * dir;
    return 0;
  });
}

function _arrow(st, col) {
  if (st.sortKey !== col) return '';
  return st.sortDir === 'asc' ? ' ^' : ' v';
}

// RM-1762: the APG sortable-table shape. The cell stays a column header
// (a role="button" override dropped it from that role, so aria-sort could not
// apply); a real <button> inside it is the tab stop and the click target, and
// aria-sort sits on the sorted column only. The visible arrow is aria-hidden,
// so the button is named by the column alone.
function _sortHeadHtml(st, cls, col, label) {
  // S144-U-407: label is a constant column word or an _abbrHtml() run.
  const sorted = st.sortKey === col;
  const aria = sorted
    ? ` aria-sort="${st.sortDir === 'asc' ? 'ascending' : 'descending'}"` : '';
  const arrow = sorted ? `<span aria-hidden="true">${_arrow(st, col)}</span>` : '';
  return `<th class="${cls} bi-sortable" data-sort="${col}"${aria}>` +
    `<button type="button" class="bi-sort-btn">${label}${arrow}</button></th>`;
}

function _rowHtml(tab, it) {
  const count = _count(it && it.n);
  return `<tr>${tab.rowCells(it)}` +
    `<td class="bi-c-wpa">${_confCellHtml(it)}</td>` +
    `<td class="bi-c-n">${count === null ? _naHtml() : count}</td>` +
    `<td class="bi-c-exp">${_pctCellHtml(it && it.expected_winrate)}</td>` +
    `<td class="bi-c-wr">${_pctCellHtml(it && it.observed_winrate)}</td>` +
    `</tr>`;
}

// S144-U-407: an acronym header. The acronym stays painted as an
// aria-hidden <abbr> whose title is the expansion (the mouse hover; the UA
// dotted underline marks it) beside one hidden run, so a screen reader
// hears words where it spelled "W P A" before every WPA cell. A sort
// button's run keeps its visible label inside its name (WCAG 2.5.3), so a
// speech user can still say "click WPA".
function _abbrHtml(painted, title, spoken) {
  return `<abbr title="${_esc(title)}" aria-hidden="true">${_esc(painted)}</abbr>` +
    _sr(spoken);
}

// S144-U-410: a visible key above every WPA table. The header abbr titles
// and the bar's title are mouse-hover only, so a keyboard or touch user saw
// "WPA", "Expected WP" and an unlabelled bar with nothing defining them.
// Plain visible text, drawn only with a table (the loading / empty / failed
// states have no WPA column).
const _WPA_LEGEND_HTML = '<p class="bi-legend">WPA = win probability ' +
  'added: Win Rate minus Expected WP (expected win probability), in ' +
  'percentage points. The bar beside each WPA value is its sample ' +
  'confidence.</p>';

function _tableHtml(tab, st) {
  _sortRows(st);
  const head =
    `<thead><tr>` +
    `<th class="bi-c-head">${tab.headLabel}</th>` +
    (tab.extraHead ? `<th class="bi-c-extra">${tab.extraHead}</th>` : '') +
    _sortHeadHtml(st, 'bi-c-wpa', 'wpa', _abbrHtml(
      'WPA', 'Win probability added', 'Win probability added (WPA)')) +
    _sortHeadHtml(st, 'bi-c-n', 'n', tab.nLabel) +
    `<th class="bi-c-exp">${_abbrHtml('Expected WP',
      'Expected win probability', 'Expected win probability')}</th>` +
    _sortHeadHtml(st, 'bi-c-wr', 'observed_winrate', 'Win Rate') +
    `</tr></thead>`;
  const body = '<tbody>' + st.items.map((it) => _rowHtml(tab, it)).join('') + '</tbody>';
  // S144-U-406: the table is named for its tab (it was an unnamed table).
  return _WPA_LEGEND_HTML +
    `<table class="bi-table" aria-label="${_esc(tab.tableName)}">` +
    `${head}${body}</table>`;
}

// --- takeaway rail (confidence-weighted best/worst mover) -----------
// The rail ranks by wpa_shrunk (the server's shrink-adjusted residual)
// rather than the raw wpa, so the most TRUSTWORTHY mover wins instead of
// the noisiest low-n row - exactly the "trust by the sample bar" caveat
// the table sort ignores. Falls back to wpa * n/(n+5) if the field is
// absent so the rail still ranks by confidence on any payload shape.
// S144-U-408: a row with no finite residual scores null and is never a
// mover (a junk row scored 0 and was crowned STRONGEST over negatives).
function _shrunkScore(it) {
  const wpa = _finite(it && it.wpa);
  if (wpa === null) return null;
  const shrunk = _finite(it && it.wpa_shrunk);
  if (shrunk !== null) return shrunk;
  const n = _count(it && it.n) || 0;
  return n > 0 ? wpa * (n / (n + 5)) : wpa;
}

function _bestWorst(items) {
  let best = null, worst = null;
  for (let i = 0; i < items.length; i++) {
    const it = items[i];
    const s = _shrunkScore(it);
    if (s === null) continue;
    if (best === null || s > _shrunkScore(best)) best = it;
    if (worst === null || s < _shrunkScore(worst)) worst = it;
  }
  return { best, worst };
}

// Map sample confidence to a word, reusing the 5-segment shrink bins.
function _confWord(n) {
  const f = _confSegments(n);
  return f >= 5 ? 'high' : (f >= 4 ? 'good' : 'low');
}

function _moverBlock(tab, it, kind) {
  if (!it) return '';
  const wpa = _finite(it && it.wpa) || 0;
  const cls = wpa >= 0 ? 'bi-pos' : 'bi-neg';
  const n = _count(it && it.n) || 0;
  const unit = tab.nLabel ? tab.nLabel.toLowerCase() : 'samples';
  return (
    '<div class="bi-sum-block">' +
    `<div class="bi-sum-kind">${kind}</div>` +
    `<div class="bi-sum-name">${tab.iconTag(it)}` +
    `<span>${_esc(tab.label(it))}</span>` +
    `${tab.railTag ? tab.railTag(it) : ''}</div>` +
    `<div class="bi-sum-stat ${cls}">` +
    `<span class="bi-sum-pp"><span aria-hidden="true">${_signedPP(wpa)}pp</span>` +
    `${_sr(_spokenPP(wpa))}</span>` +
    `<span class="bi-sum-n">${n} ${unit}, ${_confWord(n)} confidence</span>` +
    '</div></div>'
  );
}

function _summaryHtml(tab, st) {
  if (!st.items || st.items.length === 0) return '';
  const bw = _bestWorst(st.items);
  // S144-U-408: no row has a finite residual, so there is no mover to show.
  if (!bw.best) return '';
  let html = '<div class="bi-sum-head">TAKEAWAY</div>';
  html += _moverBlock(tab, bw.best, 'STRONGEST');
  if (bw.worst && bw.worst !== bw.best) {
    html += _moverBlock(tab, bw.worst, 'WEAKEST');
  }
  return html;
}

// S144-U-406: the rail is aria-live="polite", and _render runs on every
// sort, the loading pass and the rune-description re-stamp too. Rewriting
// unchanged markup replaced its nodes, so each sort click re-read the same
// takeaway. Write it only when its markup changes.
const _SUM_HTML = new WeakMap();

function _renderSummary(tab, st) {
  const sm = document.getElementById('bi-summary-' + tab.key);
  if (!sm) return;
  const html = _summaryHtml(tab, st);
  if (_SUM_HTML.get(sm) === html) return;
  _SUM_HTML.set(sm, html);
  sm.innerHTML = html;
}

function _render(tab) {
  const st = _ST[tab.key];
  const mount = document.getElementById(tab.mountId);
  if (!mount) return;
  // The takeaway rail tracks the table: cleared on loading/empty (the
  // ::empty CSS rule hides it so the table reclaims full width), populated
  // once the data lands.
  _renderSummary(tab, st);
  if (st.inFlight && !st.loaded) {
    mount.innerHTML = '<div class="bi-empty">loading...</div>';
    return;
  }
  // S144-U-209: a failed fetch is not an empty corpus. It used to fall
  // through to the "play a few games" line below, a false instruction; it
  // now says unavailable, the five chart tabs' wording.
  if (st.failed) {
    mount.innerHTML = '<div class="bi-empty">' + tab.failMsg + '</div>';
    return;
  }
  if (!st.items || st.items.length === 0) {
    mount.innerHTML =
      '<div class="bi-empty">' + tab.emptyMsg + ' (need at least ' +
      _ST.minN + ' ' + tab.emptyUnit + ').</div>';
    return;
  }
  // RM-1761: the rebuild destroys the focused sort header, so a keyboard
  // sort threw focus to <body>. Carry it across by the header's data-sort key
  // (the overlay_layout.js capture / restore pattern); null when focus was not
  // in the table, so a re-render never steals it.
  const focusKey = _captureSortFocus(mount);
  mount.innerHTML = _tableHtml(tab, st);
  _wireHeaders(tab, mount);
  _restoreSortFocus(mount, focusKey);
}

function _captureSortFocus(mount) {
  const a = document.activeElement;
  if (!a || !mount.contains(a)) return null;
  const th = a.closest('th.bi-sortable');
  return th ? th.getAttribute('data-sort') : null;
}

function _restoreSortFocus(mount, key) {
  if (!key) return;
  const btn = mount.querySelector(
    `th.bi-sortable[data-sort="${CSS.escape(key)}"] .bi-sort-btn`);
  if (btn) btn.focus();
}

// RM-1777: in a narrow window the table scrolls sideways inside its mount,
// and Chrome's focus scroll leaves a partly visible target where it is (the
// Win Rate button sat 5-56 px past the mount's edge after Tab or a re-sort).
// Scroll only the mount, only sideways, just far enough to show the whole
// focused button; the page never moves.
function _revealInMount(mount, el) {
  const mr = mount.getBoundingClientRect();
  const r = el.getBoundingClientRect();
  const left = mr.left + mount.clientLeft;
  const right = left + mount.clientWidth;
  if (r.left < left) mount.scrollLeft -= left - r.left;
  else if (r.right > right) mount.scrollLeft += r.right - right;
}

function _wireHeaders(tab, mount) {
  const st = _ST[tab.key];
  const ths = mount.querySelectorAll('th.bi-sortable');
  ths.forEach((th) => {
    const btn = th.querySelector('.bi-sort-btn');
    if (!btn) return;
    btn.addEventListener('focus', () => _revealInMount(mount, btn));
    const handler = () => {
      const key = th.getAttribute('data-sort');
      if (!key) return;
      if (st.sortKey === key) {
        st.sortDir = st.sortDir === 'desc' ? 'asc' : 'desc';
      } else {
        st.sortKey = key;
        st.sortDir = 'desc';
      }
      _render(tab);
    };
    btn.addEventListener('click', handler);
    btn.addEventListener('keydown', (e) => {
      if (e.key !== 'Enter' && e.key !== ' ') return;
      // preventDefault also stops the native button's own activation, so a
      // press is exactly one sort (the handler below), never two.
      e.preventDefault();
      // RM-1322: a held key is one press, or each autorepeat flips the order.
      if (!e.repeat) handler();
    });
  });
}

// S144-U-949: a table GET is aborted after this long (the guarded_fetch.js
// GUARDED_TIMEOUT_MS figure, as _RUNE_DESC_TIMEOUT_MS above), so a request
// that never answers rejects into finish(null): the tab paints its failMsg,
// its in-flight mark clears, and the next visit asks again, instead of
// holding "loading..." with the mark pinned for good.
// Guard: tests/snapshot_panels/test_build_insights_table_hung_fetch_s144u949.py.
const BI_FETCH_TIMEOUT_MS = 15 * 1000;
function _biGetJson(url) {
  const ctl = (typeof AbortController === 'function')
            ? new AbortController() : null;
  const timer = ctl ? setTimeout(() => ctl.abort(), BI_FETCH_TIMEOUT_MS) : null;
  const opts = { cache: 'no-store' };
  if (ctl) opts.signal = ctl.signal;
  return fetch(url, opts)
    .then((r) => (r && r.ok ? r.json() : releaseBody(r)))
    .finally(() => { if (timer) clearTimeout(timer); });
}

function _fetch(tab) {
  const st = _ST[tab.key];
  if (st.inFlight) return;
  st.inFlight = true;
  const seq = ++st.seq;
  // Warm the DDragon rune-effect catalog in parallel with the rune-WPA rows so
  // the descriptive hover titles are ready (or re-stamped) as soon as possible.
  if (tab.key === 'runes') _loadRuneDescs();
  _render(tab);
  // `data` is null on an HTTP error, a network error or an `ok: false`
  // reply. S144-U-209: a failure is not cached (loaded stays false and the
  // ui_mock promise is dropped), so the next visit to the tab fetches again.
  // S144-U-950: a reply superseded by a Min change (seq moved on) is
  // dropped: no paint, no state change; the newer request owns the tab.
  const finish = (data) => {
    if (seq !== st.seq) return;
    st.inFlight = false;
    st.failed = !data;
    st.loaded = !!data;
    if (!data && _isMock()) _MOCK[tab.key] = null;
    st.items = (data && Array.isArray(data.items)) ? data.items.slice() : [];
    _render(tab);
  };
  if (_isMock()) {
    _mockLoad(tab).then((d) => finish(d)).catch(() => finish(null));
    return;
  }
  const url = `${tab.endpoint}?min_n=${encodeURIComponent(_ST.minN)}`;
  _biGetJson(url)
    .then((d) => finish(d && d.ok ? d : null))
    .catch(() => finish(null));
}

function _tabByKey(key) {
  if (key === 'skills') return _SKILLS_TAB;
  if (key === 'runes') return _RUNES_TAB;
  if (key === 'spells') return _SPELLS_TAB;
  return _ITEMS_TAB;
}

const _TABLE_KEYS = ['items', 'skills', 'runes', 'spells'];

// The Min-N control only drives the four WPA tables; the five chart tabs
// (duration / snowball / flow / opscore / bench) never read min_n. Relabel
// it to the active tab's unit (Min buys / games / picks) and HIDE it on a
// chart tab so it never reads as an inert no-op control.
function _syncControls(key) {
  const controls = document.querySelector('.bi-controls');
  if (!controls) return;
  const isTable = _TABLE_KEYS.indexOf(key) !== -1;
  controls.hidden = !isTable;
  if (isTable) {
    const lbl = controls.querySelector('label');
    if (lbl) lbl.textContent = 'Min ' + _tabByKey(key).nLabel.toLowerCase();
  }
}

// Fetch-once-per-tab-switch: only fetch when this tab has not loaded.
function _ensureFetched(tab) {
  const st = _ST[tab.key];
  if (!st.loaded && !st.inFlight) _fetch(tab);
  else {
    // S144-U-445 (c): a visit to the Runes tab asks again for a rune
    // catalog that failed (inside the back-off this is a no-op); it
    // re-renders the tab on landing.
    if (tab.key === 'runes') _loadRuneDescs();
    _render(tab);
  }
}

// S144-U-412: CHAMPS hydrates async (items_index.js, "rc:champs-ready"), and
// the Skills rows and takeaway rail resolve their champion squares through
// CHAMPS.byId at paint time. A Skills table painted before the index landed
// stayed name-only until the user left the tab and came back. Repaint it once
// the index lands - only when the table already holds rows, so the event
// never fetches a tab the user has not opened; _render carries sort-header
// focus across the rebuild.
document.addEventListener('rc:champs-ready', () => {
  const st = _ST.skills;
  if (st.loaded && !st.inFlight && st.items && st.items.length) {
    _render(_SKILLS_TAB);
  }
});

// The five chart tabs (duration, snowball, bench, flow, opscore) are
// self-contained panels, not sortable WPA tables - dispatch each to its own
// module; the four table tabs flow through the shared table engine.
function _renderActive() {
  if (_ST.active === 'duration') { renderDurationWinrate(); return; }
  if (_ST.active === 'snowball') { renderSnowballElasticity(); return; }
  if (_ST.active === 'bench') { renderChampBenchmarks(); return; }
  if (_ST.active === 'flow') { renderPerfCurve(); return; }
  if (_ST.active === 'opscore') { renderOpScore(); return; }
  _ensureFetched(_tabByKey(_ST.active));
}

// Toggle tab-button active state + pane visibility. S144-U-403: roving
// tabindex too - only the selected tab is in the Tab sequence (tabIndex 0),
// the other eight are reached with the arrow keys (_onTabKeydown).
function _syncTabs(key) {
  const btns = document.querySelectorAll('#bi-tabs .bi-tab');
  btns.forEach((b) => {
    const on = b.getAttribute('data-bi-tab') === key;
    b.classList.toggle('is-active', on);
    b.setAttribute('aria-selected', on ? 'true' : 'false');
    b.tabIndex = on ? 0 : -1;
  });
  document.querySelectorAll('[data-bi-pane]').forEach((p) => {
    p.hidden = p.getAttribute('data-bi-pane') !== key;
  });
}

function _activateTab(key) {
  _ST.active = key;
  _syncTabs(key);
  _syncControls(key);
  _renderActive();
}

// S144-U-403: the arrow-key half of the roving tabindex. WAI-ARIA APG tabs,
// horizontal, MANUAL activation (the web/js/main.js rune-tree tabs choice):
// Left / Right move focus with wrap, Home / End jump to the ends, and Enter
// or Space (the native button click) selects. Not automatic, because
// selecting a tab fetches its route, so arrowing across the strip must not
// fire a fetch per tab it passes. Modified keys and Up / Down are left to
// the browser.
function _onTabKeydown(e) {
  const tabs = Array.from(e.currentTarget.querySelectorAll('.bi-tab'));
  const at = tabs.indexOf(e.target);
  if (at < 0 || e.altKey || e.ctrlKey || e.metaKey) return;
  let next = -1;
  if (e.key === 'ArrowRight') next = (at + 1) % tabs.length;
  else if (e.key === 'ArrowLeft') next = (at - 1 + tabs.length) % tabs.length;
  else if (e.key === 'Home') next = 0;
  else if (e.key === 'End') next = tabs.length - 1;
  if (next < 0) return;
  e.preventDefault();
  tabs[next].focus();
}

function _wireControlsOnce() {
  if (_ST.wired) return;
  const inp = document.getElementById('bi-min-n');
  const tabsEl = document.getElementById('bi-tabs');
  if (!inp || !tabsEl) return;
  _ST.wired = true;
  inp.value = String(_ST.minN);
  inp.addEventListener('input', () => {
    const v = parseInt(inp.value, 10);
    if (isNaN(v) || v < 1) return;
    _ST.minN = v;
    if (_ST.debounceTimer) clearTimeout(_ST.debounceTimer);
    _ST.debounceTimer = setTimeout(() => {
      // min_n changed: invalidate the four table caches + the loaded flags
      // so the active table re-fetches now + the others on their next switch.
      _MOCK.items = null;
      _MOCK.skills = null;
      _MOCK.runes = null;
      _MOCK.spells = null;
      // S144-U-950: a table request still in flight was asked with the old
      // min_n; supersede it (bump seq, clear the in-flight mark) so the
      // active tab asks again now with the new Min and the late reply is
      // dropped, instead of landing as the new Min's answer.
      // Guard: tests/snapshot_panels/test_build_insights_min_change_in_flight_s144u950.py.
      _TABLE_KEYS.forEach((k) => {
        const t = _ST[k];
        t.loaded = false;
        if (t.inFlight) {
          t.inFlight = false;
          t.seq += 1;
        }
      });
      _renderActive();
    }, 300);
  });
  tabsEl.addEventListener('click', (e) => {
    const btn = e.target && e.target.closest ? e.target.closest('.bi-tab') : null;
    if (!btn) return;
    const key = btn.getAttribute('data-bi-tab');
    if (key && key !== _ST.active) _activateTab(key);
  });
  tabsEl.addEventListener('keydown', _onTabKeydown);
  _syncTabs(_ST.active);
}

/** Render the Build Insights view. Idempotent - safe on every view switch. */
export function renderBuildInsights() {
  try {
    _wireControlsOnce();
    _syncControls(_ST.active);
    _renderActive();
  } catch (_e) {
    const mount = document.getElementById(ITEM_MOUNT_ID);
    if (mount) mount.innerHTML = '<div class="bi-empty">unavailable</div>';
  }
}

// --- test hooks -----------------------------------------------------
export const __test = {
  _confSegments,
  _signedPP,
  _spokenPP,
  _pct,
  _ST,
  _sortRows,
  _shrunkScore,
  _bestWorst,
  _summaryHtml,
  _syncControls,
  _ITEMS_TAB,
  _SKILLS_TAB,
  _RUNES_TAB,
  _SPELLS_TAB,
  _runeImgTag,
  _slotBadgeHtml,
  _spellImgTag,
  _stripHtml,
  _runeTitle,
  _parseRuneDescs,
};
