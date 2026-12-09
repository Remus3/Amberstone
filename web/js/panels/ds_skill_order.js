// DS-Skill-Order champion panel. Renders the LOCKED champion's ability MAX
// ORDER (e.g. "Q > E > W") plus the ult level-ups (6/11/16) as a small card -
// a one-glance read on how the operator's own pick maxes its abilities. Pure
// presentation over data the DS snapshot already ships; no compute lives here.
//
// Backend wire:
//   GET /api/ds-skill-order?champion=<slug-or-numeric>&mode=SR
//   Response: {
//     ok, champion, mode,
//     skill_order:[<18 strings>], max_order:["Q","E","W"],
//     max_order_str:"Q > E > W", ult_levels:[6,11,16],
//     elapsed_ms, cached
//   }
//   Failure: ok=false (reason "no_skill_order" for unknown champ) -> panel hides.
//   A 400 / 503 / network failure / timeout hides it too and backs off
//   (S144-U-439).
//   Every value is read through dsSkillOrderView() (S144-U-433).
//
// Priority is rendered with the ASCII '>' character - NO unicode arrows
// (repo ASCII hard rule). The locked champion is read from the champ-select
// state (cs.my_champion, the operator's own numeric LCU id) and resolved to a
// DDragon slug via resolveChampNames (re-exported from
// cc_conditional_pressure.js).
//
// Discipline: pure ESM, ASCII only, sig-dedup gate, inflight guard, no DOM
// writes outside renderDsSkillOrder(). Module shape mirrors ds_profile.js
// (per-key cache + TTL, sig stamp). Fail-soft on null / empty / not-ok
// payloads.

import { resolveChampNames } from './cc_conditional_pressure.js';
import { champDisplayName } from '../lib/items_index.js';
import { releaseBody } from '../lib/helpers.js';

const _DSSO_CACHE = Object.create(null);     // cacheKey -> response JSON
const _DSSO_INFLIGHT = Object.create(null);  // cacheKey -> the open request
const _DSSO_TS = Object.create(null);
const _DSSO_FAIL = Object.create(null);      // cacheKey -> ts of last failure
const _DSSO_SIG = Object.create(null);       // mount-id -> last-rendered sig
const _DSSO_TTL_MS = 5 * 60 * 1000;          // matches backend TTL
// S144-U-439: the fetch half. The route answers 400 (champion missing,
// unsupported mode) and 503 (DS engine unavailable / compute failed) with an
// error status, and none of those was remembered here: every champ-select
// render re-requested the failing route. A 200 whose JSON was an array or
// text was cached as an answer. A request that never answered held the
// in-flight flag for good, so the champion was never asked for again and the
// card stayed hidden even once the route recovered; a fetch that threw
// synchronously escaped with the flag set. Now a failure (non-2xx, a body
// that is not JSON or not a JSON object, a network error, a synchronous
// throw, or no answer after _DSSO_TIMEOUT_MS, aborted) is remembered for
// _DSSO_FAIL_TTL_MS and keeps any last good answer of the same key, and only
// the request the in-flight slot still names may settle it. Same timings as
// the S144-U-436 / 437 DS cards.
const _DSSO_FAIL_TTL_MS = 30 * 1000;
const _DSSO_TIMEOUT_MS = 15 * 1000;

function _cacheKey(champion, mode) {
  return `${champion || ""}|${(mode || "SR").toUpperCase()}`;
}

// Fetch + memoize. Returns nothing - caller re-renders on next tick when the
// cache lands. ``onLand`` is an optional re-render callback, fired only when
// an answer lands: the card hides on no answer, so a failure (which keeps
// whatever the cache already holds) changes nothing it paints.
export function fetchDsSkillOrder(champion, mode, onLand) {
  if (!champion) return;
  const key = _cacheKey(champion, mode);
  const now = Date.now();
  const fresh = _DSSO_CACHE[key] && _DSSO_TS[key]
                && (now - _DSSO_TS[key]) < _DSSO_TTL_MS;
  const failedAt = _DSSO_FAIL[key];
  const backingOff = typeof failedAt === "number"
                     && (now - failedAt) < _DSSO_FAIL_TTL_MS;
  if (fresh || backingOff || _DSSO_INFLIGHT[key]) return;
  const ctl = (typeof AbortController === "function")
    ? new AbortController() : null;
  const req = { timer: null };
  _DSSO_INFLIGHT[key] = req;
  // Acts once, for the request the in-flight slot still names.
  const settle = (data) => {
    if (_DSSO_INFLIGHT[key] !== req) return;
    delete _DSSO_INFLIGHT[key];
    if (req.timer !== null) {
      clearTimeout(req.timer);
      req.timer = null;
    }
    if (data && typeof data === "object" && !Array.isArray(data)) {
      _DSSO_CACHE[key] = data;
      _DSSO_TS[key] = Date.now();
      delete _DSSO_FAIL[key];
      if (typeof onLand === "function") onLand();
    } else {
      _DSSO_FAIL[key] = Date.now();
    }
  };
  req.timer = setTimeout(() => {
    req.timer = null;
    if (_DSSO_INFLIGHT[key] !== req) return;
    // Abort first: the rejection it causes lands after settle() below and
    // finds the slot already cleared.
    if (ctl) ctl.abort();
    settle(null);
  }, _DSSO_TIMEOUT_MS);
  const qs = new URLSearchParams({
    champion: String(champion),
    mode: String(mode || "SR").toUpperCase(),
  });
  const opts = { cache: "no-store" };
  if (ctl) opts.signal = ctl.signal;
  let sent;
  try {
    sent = fetch("/api/ds-skill-order?" + qs.toString(), opts);
  } catch (_e) {
    sent = Promise.reject(_e);
  }
  Promise.resolve(sent)
    .then((r) => (r && r.ok ? r.json() : releaseBody(r)))
    .then((data) => settle(data), () => settle(null))
    .catch(() => {});
}

export function getCachedDsSkillOrder(champion, mode) {
  return _DSSO_CACHE[_cacheKey(champion, mode)] || null;
}

export function getDsSkillOrderCacheCount() {
  return Object.keys(_DSSO_CACHE).length;
}

const _BASICS = new Set(["Q", "W", "E"]);

// S144-U-433: the one reader of a /api/ds-skill-order payload. Returns null
// (hide the card) or { champion, max, ult } holding only what the route
// honestly says. routes_ds_skill_order._collapse always sends max_order =
// the three basics Q / W / E, max_order_str = those three joined with " > ",
// and ult_levels = the 1-based levels (1..18) holding "R", ascending.
//   - only an object with ok === true paints (ok "false" is a truthy string);
//   - max is max_order's own entries that are text naming a basic letter
//     (trimmed, any case), each kept once at its first place; none kept
//     hides the card. max_order_str is a derived echo of max_order and is
//     NOT read: when the two disagree, the array is the route's own order;
//   - ult is ult_levels' own entries that are whole numbers in 1..18 (a
//     finite numeric string counts, as in the S144-U-424 / 425 / 430 / 432
//     readers), ascending, each once; none kept paints no Ult line;
//   - champion is non-empty text or "" (left out).
export function dsSkillOrderView(payload) {
  if (!payload || typeof payload !== "object" || Array.isArray(payload)
      || payload.ok !== true) {
    return null;
  }
  const max = [];
  if (Array.isArray(payload.max_order)) {
    for (const v of payload.max_order) {
      if (typeof v !== "string") continue;
      const k = v.trim().toUpperCase();
      if (_BASICS.has(k) && !max.includes(k)) max.push(k);
    }
  }
  if (max.length === 0) return null;
  const ult = [];
  if (Array.isArray(payload.ult_levels)) {
    for (const v of payload.ult_levels) {
      let n = NaN;
      if (typeof v === "number") n = v;
      else if (typeof v === "string" && v.trim() !== "") n = Number(v);
      if (Number.isInteger(n) && n >= 1 && n <= 18 && !ult.includes(n)) {
        ult.push(n);
      }
    }
  }
  ult.sort((a, b) => a - b);
  const c = payload.champion;
  const champion = typeof c === "string" ? c.trim() : "";
  return { champion, max, ult };
}

// Signature for the sig-dedup gate: the painted view, so a refetch that only
// changes keys the card does not paint (elapsed_ms, cached) skips the
// innerHTML rebuild, and any change in what paints repaints.
function _signature(view) {
  if (!view) return "_hidden";
  return `${view.champion}|${view.max.join(">")}|${view.ult.join("/")}`;
}

// HTML-escape the small free-form strings (champion display name, max-order
// string) the backend passes through. Mirrors the defensive escaping the
// sibling champ-select panels use before innerHTML.
function _esc(s) {
  return String(s == null ? "" : s)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

// Render the skill-order card into the provided element. payload is the backend
// response (may be null on cold-load). Hides when dsSkillOrderView() keeps no
// max letter (null / not-ok / junk payload).
export function renderDsSkillOrder(blockEl, payload) {
  if (!blockEl) return;
  const sigKey = blockEl.id || "_dsso_default";
  const view = dsSkillOrderView(payload);
  const sig = _signature(view);
  // S144-U-427: renderDsSkillOrderForChampSelect() hides this card itself
  // while no champion is locked, without a render() call. Skip only when the
  // card already shows what this payload paints, so the same champion
  // locking again with the same cached order brings it back.
  const hide = !view;
  if (_DSSO_SIG[sigKey] === sig && blockEl.hidden === hide) return;
  _DSSO_SIG[sigKey] = sig;

  if (hide) {
    blockEl.hidden = true;
    return;
  }
  blockEl.hidden = false;

  // S144-U-318 (c): payload.champion is the id the route echoes
  // (MonkeyKing); the subtitle names the display name (Wukong).
  const champ = view.champion ? _esc(champDisplayName(view.champion)) : "";
  const maxStr = _esc(view.max.join(" > "));
  const ultLine = view.ult.length
    ? `<div class="dsso-ult">Ult: ${_esc(view.ult.join("/"))}</div>` : "";

  blockEl.innerHTML = (
    `<div class="dsso-head">`
    + `<span class="dsso-head-title">Skill order</span>`
    + `<span class="dsso-head-sub">${champ}</span>`
    + `</div>`
    + `<div class="dsso-max">Max: ${maxStr}</div>`
    + ultLine
  );
}

// Champ-select entry point. Mirrors renderDsProfileForChampSelect(cs): read the
// LOCKED champion from the champ-select state, resolve its slug, fetch the SR
// skill order, render the cached payload. ``blockId`` defaults to the
// Suggestions-card mount but is overridable for tests.
export function renderDsSkillOrderForChampSelect(cs, blockId) {
  const block = document.getElementById(blockId || "csv-sugg-ds-skill-order");
  if (!block) return;
  const myId = (cs && (cs.my_champion | 0)) || 0;
  if (myId <= 0) {
    block.hidden = true;
    return;
  }
  const names = resolveChampNames([myId]);
  if (!names.length) {
    // CHAMPS index not yet loaded - keep hidden, resolves next tick.
    block.hidden = true;
    return;
  }
  const champ = names[0];
  const mode = "SR";
  fetchDsSkillOrder(champ, mode, _dssoOnLand);
  const payload = getCachedDsSkillOrder(champ, mode);
  renderDsSkillOrder(block, payload);
}

// Re-render hook fired when a fetch lands. The orchestrator wires the real
// champ-select scheduler in champ_select.js; this module-local default is a
// no-op so the panel is safe to import standalone (tests + cold mount).
let _dssoScheduleRender = null;
function _dssoOnLand() {
  if (typeof _dssoScheduleRender === "function") _dssoScheduleRender();
}
export function setDsSkillOrderScheduler(fn) {
  _dssoScheduleRender = (typeof fn === "function") ? fn : null;
}

// Reset helper for tests (clears in-memory cache, back-off, open request
// timers + sig stamps).
export function _resetDsSkillOrder() {
  for (const k of Object.keys(_DSSO_CACHE))    delete _DSSO_CACHE[k];
  for (const k of Object.keys(_DSSO_INFLIGHT)) {
    const req = _DSSO_INFLIGHT[k];
    if (req && req.timer !== null) clearTimeout(req.timer);
    delete _DSSO_INFLIGHT[k];
  }
  for (const k of Object.keys(_DSSO_TS))       delete _DSSO_TS[k];
  for (const k of Object.keys(_DSSO_FAIL))     delete _DSSO_FAIL[k];
  for (const k of Object.keys(_DSSO_SIG))      delete _DSSO_SIG[k];
}

export const __test = {
  _cacheKey,
  _signature,
  dsSkillOrderView,
  _esc,
  _DSSO_TTL_MS,
  _DSSO_FAIL_TTL_MS,
  _DSSO_TIMEOUT_MS,
};
