// DS stat-sweep graph (competitor lift #3,
// docs/_archive/COMPETITOR_LIFT_2026-05-30.md). Plots the LOCKED champion's
// auto-attack DPS against a swept enemy-stat axis (default target armor
// 0..300) - the calc.gg "how does my damage scale vs their armor" read.
// A single labelled sparkline over the EXISTING DS DPS engine: pure
// presentation, no new compute.
//
// Backend wire:
//   GET /api/ds-sweep?champion=<slug>&axis=armor[&item_ids=ID,ID][&mode=SR]
//   Response: {
//     ok, champion, axis, mode, level, item_ids,
//     points:[{x, dps, phase}], count, elapsed_ms, cached
//   }
//   Failure: ok=false (reason "no_points") or non-200 -> the card hides.
//   A 400 / 503 / network failure / timeout backs off for _DSW_FAIL_TTL_MS
//   instead of re-requesting on every render (S144-U-441).
//
// The locked champion is read from the champ-select state (cs.my_champion,
// the operator's own numeric LCU id) and resolved to a DDragon slug via
// resolveChampNames (re-exported from cc_conditional_pressure.js). The
// route resolves the champion's canonical archetype build when item_ids is
// omitted, so the panel sends only the champion + axis.
//
// Discipline: pure ESM, ASCII only, sig-dedup gate, no DOM writes outside
// renderDsSweep(). Sparkline rendering mirrors spike_curve.js. Fail-soft on
// null / empty points.

import { resolveChampNames } from './cc_conditional_pressure.js';
import { champDisplayName } from '../lib/items_index.js';
import { releaseBody } from '../lib/helpers.js';
import { dsModeForQueue } from '../lib/ds_queue_mode.js';

const _DSW_CACHE = Object.create(null);     // cacheKey -> response JSON
const _DSW_INFLIGHT = Object.create(null);  // cacheKey -> the open request
const _DSW_TS = Object.create(null);
const _DSW_FAIL = Object.create(null);      // cacheKey -> ts of last failure
const _DSW_SIG = Object.create(null);       // mount-id -> last-rendered sig
const _DSW_TTL_MS = 5 * 60 * 1000;          // matches backend TTL
// S144-U-441: the fetch half. The route answers 400 (champion missing or
// unresolved, unsupported axis, unsupported mode) and 503 (DS engine
// unavailable / compute failed) with an error status, and none of those was
// remembered here: every render of the Active Match DS cluster re-requested
// the failing sweep. A 200 whose JSON was an array or text was cached as an
// answer. A request that never answered held the in-flight flag for good,
// so the sweep was never asked for again and the card stayed hidden even
// once the route recovered; a fetch that threw synchronously escaped the
// whole card render with the flag set. Now a failure (non-2xx, a body that
// is not JSON or not a JSON object, a network error, a synchronous throw,
// or no answer after _DSW_TIMEOUT_MS, aborted) is remembered per sweep for
// _DSW_FAIL_TTL_MS and keeps any last good answer of the same sweep, and
// only the request the in-flight slot still names may settle it. Same
// timings as the S144-U-436 / 437 / 439 / 440 DS cards.
// S144-T-2986: a JSON object that is not an answer (_isAnswer) is a failure
// too, and a stamp after now is not trusted (_within).
const _DSW_FAIL_TTL_MS = 30 * 1000;
const _DSW_TIMEOUT_MS = 15 * 1000;

// SVG layout - mirrors spike_curve.js (40px tall, full width, padded so
// the line + axis labels do not clip).
const _SVG_HEIGHT = 44;
const _PAD_TOP = 4;
const _PAD_BOTTOM = 5;
const _LINE_COLOR = "rgb(var(--data-ally))"; // Y-07 tier ally hue; style= only

function _cacheKey(champion, axis, mode) {
  return `${champion || ""}|${axis || "armor"}|${(mode || "SR").toUpperCase()}`;
}

// S144-T-2986: is a stamp less than ttl old? No stamp is not, and neither is
// one after now: the wall clock stepped back, and trusting it would hold the
// sweep until the clock caught up.
function _within(stamp, ttl) {
  const age = Date.now() - stamp;      // NaN when never stamped
  return age >= 0 && age < ttl;
}

// S144-T-2986: a body the route means (routes_ds_sweep.py _compute): a curve
// the card can paint, or the engine's no_points verdict. Any other 200 is a
// failure: cached, it would hide a good curve for _DSW_TTL_MS.
function _isAnswer(data) {
  return dsSweepView(data) !== null
    || (_isRow(data) && data.ok === false && data.reason === "no_points");
}

// Fetch + memoize. Returns nothing - caller re-renders on next tick when
// the cache lands. ``onLand`` is an optional re-render callback, fired only
// when an answer lands: a failed sweep paints exactly what a pending one
// paints (the card stays hidden), so a failure (which keeps whatever the
// cache already holds) changes nothing the card paints.
export function fetchDsSweep(champion, axis, mode, onLand) {
  if (!champion) return;
  const key = _cacheKey(champion, axis, mode);
  if (_within(_DSW_TS[key], _DSW_TTL_MS)
      || _within(_DSW_FAIL[key], _DSW_FAIL_TTL_MS)
      || _DSW_INFLIGHT[key]) return;
  const ctl = (typeof AbortController === "function")
    ? new AbortController() : null;
  const req = { timer: null };
  _DSW_INFLIGHT[key] = req;
  // Acts once, for the request the in-flight slot still names.
  const settle = (data) => {
    if (_DSW_INFLIGHT[key] !== req) return;
    delete _DSW_INFLIGHT[key];
    if (req.timer !== null) {
      clearTimeout(req.timer);
      req.timer = null;
    }
    if (_isAnswer(data)) {
      _DSW_CACHE[key] = data;
      _DSW_TS[key] = Date.now();
      delete _DSW_FAIL[key];
      if (typeof onLand === "function") onLand();
    } else {
      _DSW_FAIL[key] = Date.now();
    }
  };
  req.timer = setTimeout(() => {
    req.timer = null;
    if (_DSW_INFLIGHT[key] !== req) return;
    // Abort first: the rejection it causes lands after settle() below and
    // finds the slot already cleared.
    if (ctl) ctl.abort();
    settle(null);
  }, _DSW_TIMEOUT_MS);
  const qs = new URLSearchParams({
    champion: String(champion),
    axis: String(axis || "armor"),
    mode: String(mode || "SR").toUpperCase(),
  });
  const opts = { cache: "no-store" };
  if (ctl) opts.signal = ctl.signal;
  let sent;
  try {
    sent = fetch("/api/ds-sweep?" + qs.toString(), opts);
  } catch (_e) {
    sent = Promise.reject(_e);
  }
  Promise.resolve(sent)
    .then((r) => (r && r.ok ? r.json() : releaseBody(r)))
    .then((data) => settle(data), () => settle(null))
    .catch(() => {});
}

export function getCachedDsSweep(champion, axis, mode) {
  return _DSW_CACHE[_cacheKey(champion, axis, mode)] || null;
}

export function getDsSweepCacheCount() {
  return Object.keys(_DSW_CACHE).length;
}

// S144-U-430: every /api/ds-sweep value goes through this one reader. The
// prior card coerced with `+p.x || 0`, so a null point threw out of the
// render, a junk x / dps was plotted as a real point at 0, Infinity and a
// negative dps reached the SVG and the headline, a truthy non-true `ok`
// painted, a non-text champion painted "[object Object]", a rising curve
// read "down to" and unsorted points zigzagged.
function _finite(v) {
  if (typeof v === "number") return isFinite(v) ? v : null;
  if (typeof v === "string" && v.trim() !== "") {
    const x = Number(v);
    return isFinite(x) ? x : null;
  }
  return null;
}

function _isRow(r) {
  return !!r && typeof r === "object" && !Array.isArray(r);
}

// Route axis (canonical or alias) -> x-axis label, read by own key so an
// axis named "constructor" or a non-string never paints function source.
const _AXIS_LABELS = {
  target_armor: "enemy armor",
  armor: "enemy armor",
  target_mr: "enemy MR",
  mr: "enemy MR",
  level: "level",
};

function _axisLabel(axis) {
  return (typeof axis === "string"
          && Object.prototype.hasOwnProperty.call(_AXIS_LABELS, axis))
    ? _AXIS_LABELS[axis] : "enemy armor";
}

// The painted view of a payload, or null when there is nothing honest to
// draw: ok must be exactly true, a point is kept only when it is an object
// with a finite x and a finite dps >= 0, kept points are ordered by x, and
// fewer than two kept points hide the card.
export function dsSweepView(payload) {
  if (!_isRow(payload) || payload.ok !== true) return null;
  if (!Array.isArray(payload.points)) return null;
  const points = [];
  for (const p of payload.points) {
    if (!_isRow(p)) continue;
    const x = _finite(p.x);
    const dps = _finite(p.dps);
    if (x === null || dps === null || dps < 0) continue;
    points.push({ x, dps });
  }
  if (points.length < 2) return null;
  points.sort((a, b) => a.x - b.x);
  // A curve needs a finite, non-zero x span, and the y scale (max dps plus
  // 5% headroom) must stay finite: two finite extremes (-1e308 .. 1e308) can
  // still overflow to Infinity and put NaN into the SVG.
  const span = points[points.length - 1].x - points[0].x;
  if (!isFinite(span) || span <= 0) return null;
  let yTop = 0;
  for (const p of points) if (p.dps > yTop) yTop = p.dps;
  if (!isFinite(yTop * 1.05)) return null;
  const champ = (typeof payload.champion === "string")
    ? payload.champion.trim() : "";
  const firstDps = Math.round(points[0].dps);
  const lastDps = Math.round(points[points.length - 1].dps);
  const trend = lastDps < firstDps ? "down"
    : (lastDps > firstDps ? "up" : "flat");
  return {
    champ,
    axisName: _axisLabel(payload.axis),
    points,
    xMin: points[0].x,
    xMax: points[points.length - 1].x,
    firstDps,
    lastDps,
    trend,
  };
}

// Signature for the sig-dedup gate: the painted view itself, so a refetch
// that changes only values the card drops does not repaint and every
// change the card would show does.
function _signature(view) {
  return view ? JSON.stringify(view) : "_empty";
}

// Linear scale builder. Maps a domain value into the pixel range. Defensive
// against a zero-extent domain (collapses to midpoint). Mirrors
// spike_curve.js _scale.
function _scale(domainMin, domainMax, rangeMin, rangeMax) {
  const dExt = domainMax - domainMin;
  if (dExt <= 0) {
    const mid = (rangeMin + rangeMax) / 2;
    return () => mid;
  }
  const rExt = rangeMax - rangeMin;
  return (v) => rangeMin + ((v - domainMin) / dExt) * rExt;
}

// Build a polyline 'points' attribute from the view's kept points (finite
// x, finite dps >= 0) + scale fns.
function _polylinePoints(points, xFn, yFn) {
  if (!Array.isArray(points) || !points.length) return "";
  const out = [];
  for (const p of points) {
    const x = xFn(p.x);
    const y = yFn(p.dps);
    out.push(`${x.toFixed(1)},${y.toFixed(1)}`);
  }
  return out.join(" ");
}

// HTML-escape the champion display name before it lands in the SVG <title> /
// aria-label attribute. The slug is echoed back from the route and its
// display name comes from the champion index ("Nunu & Willump"); mirror the
// defensive escaping the sibling ds_profile.js applies to its champion name.
function _esc(s) {
  return String(s == null ? "" : s)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

// Render the stat-sweep card into the provided element. payload is the
// backend response (may be null on cold-load).
export function renderDsSweep(blockEl, payload) {
  if (!blockEl) return;
  const sigKey = blockEl.id || "_dsw_default";
  const view = dsSweepView(payload);
  // S144-U-431: the tooltip names the champion by its DDragon display name
  // ("MonkeyKing" -> "Wukong"), the way the champ-select cards do
  // (S144-U-318). The view keeps the slug (a key); the display name is read
  // here and keys the repaint too, so a champion index that lands after the
  // first paint replaces the slug.
  const champName = view && view.champ ? champDisplayName(view.champ) : "";
  const sig = `${_signature(view)}|${champName}`;
  // S144-U-427: renderDsSweepForChampSelect() and active_match.js
  // _amRenderDsCluster hide this card themselves, without a render() call.
  // Skip only when the card already shows what this payload paints, so the
  // same champion coming back with the same cached sweep brings it back.
  const hide = view === null;
  if (_DSW_SIG[sigKey] === sig && blockEl.hidden === hide) return;
  _DSW_SIG[sigKey] = sig;

  if (hide) {
    blockEl.hidden = true;
    return;
  }
  blockEl.hidden = false;

  const { points, axisName, xMin, xMax, firstDps, lastDps } = view;

  // Domains. X = swept-variable min..max from the kept points (ordered by
  // x). Y = 0..max DPS with a hair of headroom so the line does not clip the
  // top.
  let yMax = 0;
  for (const p of points) {
    if (p.dps > yMax) yMax = p.dps;
  }
  if (yMax <= 0) yMax = 1;

  const widthPx = Math.max(40, blockEl.clientWidth | 0 || 320);
  const xFn = _scale(xMin, xMax, 4, widthPx - 4);
  // Y flipped: dps 0 -> bottom, max -> top.
  const yFn = _scale(0, yMax * 1.05, _SVG_HEIGHT - _PAD_BOTTOM, _PAD_TOP);

  const linePts = _polylinePoints(points, xFn, yFn);

  // Headline read: DPS at the low end vs the high end of the swept axis,
  // worded by the direction the two painted ends move.
  const range = `${Math.round(xMin)}-${Math.round(xMax)}`;
  let move;
  if (view.trend === "down") move = `${firstDps} down to ${lastDps}`;
  else if (view.trend === "up") move = `${firstDps} up to ${lastDps}`;
  else move = `flat at ${firstDps}`;
  const who = champName ? `${_esc(champName)} DPS` : "DPS";
  const tip = `${who} vs ${axisName} ${range}: ${move}`;

  const svg = `
    <svg class="dsw-svg" xmlns="http://www.w3.org/2000/svg"
         viewBox="0 0 ${widthPx} ${_SVG_HEIGHT}"
         preserveAspectRatio="none"
         width="100%" height="${_SVG_HEIGHT}"
         role="img" aria-label="${tip}">
      <title>${tip}</title>
      <polyline class="dsw-line" points="${linePts}"
                fill="none" style="stroke:${_LINE_COLOR}" stroke-width="1.5"
                stroke-linejoin="round" stroke-linecap="round"></polyline>
    </svg>`;

  blockEl.innerHTML = (
    `<div class="dsw-head">`
    + `<span class="dsw-head-title">DPS scaling</span>`
    + `<span class="dsw-head-sub">vs ${axisName} ${range}</span>`
    + `</div>`
    + `<div class="dsw-chart">${svg}</div>`
    + `<div class="dsw-foot">`
    + `<span class="dsw-foot-lo">${firstDps}</span>`
    + `<span class="dsw-foot-axis">${axisName}</span>`
    + `<span class="dsw-foot-hi">${lastDps}</span>`
    + `</div>`
  );
}

// Champ-select entry point. Mirrors _csvRenderCooldownWatch(cs): read the
// LOCKED champion from the champ-select state, resolve its slug, fetch the
// armor-axis sweep, render the cached payload. ``blockId`` defaults to the
// Suggestions-card mount but is overridable for tests.
export function renderDsSweepForChampSelect(cs, blockId) {
  const block = document.getElementById(blockId || "csv-sugg-ds-sweep");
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
  const axis = "armor";
  // S144-U-677: the mode of the game cs describes (Active Match passes the
  // live game's queue_id), not a fixed SR.
  const mode = dsModeForQueue(cs.queue_id);
  fetchDsSweep(champ, axis, mode, _dswOnLand);
  const payload = getCachedDsSweep(champ, axis, mode);
  renderDsSweep(block, payload);
}

// Re-render hook fired when a fetch lands. The orchestrator wires the real
// champ-select scheduler in champ_select.js; this module-local default is a
// no-op so the panel is safe to import standalone (tests + cold mount).
let _dswScheduleRender = null;
function _dswOnLand() {
  if (typeof _dswScheduleRender === "function") _dswScheduleRender();
}
export function setDsSweepScheduler(fn) {
  _dswScheduleRender = (typeof fn === "function") ? fn : null;
}

// Reset helper for tests (clears in-memory cache, open request timers,
// failure back-offs + sig stamps).
export function _resetDsSweep() {
  for (const k of Object.keys(_DSW_CACHE))    delete _DSW_CACHE[k];
  for (const k of Object.keys(_DSW_INFLIGHT)) {
    const req = _DSW_INFLIGHT[k];
    if (req && req.timer !== null) clearTimeout(req.timer);
    delete _DSW_INFLIGHT[k];
  }
  for (const k of Object.keys(_DSW_TS))       delete _DSW_TS[k];
  for (const k of Object.keys(_DSW_FAIL))     delete _DSW_FAIL[k];
  for (const k of Object.keys(_DSW_SIG))      delete _DSW_SIG[k];
}

export const __test = {
  _cacheKey,
  _finite,
  _signature,
  _scale,
  _polylinePoints,
  _axisLabel,
  _LINE_COLOR,
  _SVG_HEIGHT,
  _DSW_TTL_MS,
  _DSW_FAIL_TTL_MS,
  _DSW_TIMEOUT_MS,
};
