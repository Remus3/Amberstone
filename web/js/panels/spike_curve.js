// Spike Curve Sparkline panel (2026-05-20, UX win).
//
// Renders a 40px-tall power-vs-minute sparkline above the BUILD pane in
// the active_match view. Two lines plot ally vs enemy team combat
// strength across game minutes 0..40, with a dashed vertical "now"
// marker at the live game time and small triangle markers at each
// team's spike-online minute. Reference: aggregator C Power Curve graph.
//
// Backend wire: GET /api/spike-curve?ally=ID,ID,...&enemy=ID,ID,...&mode=SR
// (dashboard/routes_spike_curve.py). Response = 41-entry power arrays
// for each side + peak minutes. Fetched once per champ-lock + on major
// phase change (cache key = sorted ally+enemy ids + mode). Cache miss
// re-fetches; cache hit skips render via sig dedup.
//
// Design discipline: pure render module, no business logic - the
// scoring math lives in the backend. Fail-soft on null curve, empty
// arrays, missing peaks. ASCII only (no em / en dashes / smart quotes).
//
// Trust boundary (true-audit S144-T-864..873): the payload is server-authored
// but arrives over HTTP as JSON, so every field is shape-checked before it is
// drawn. A curve entry counts only when it is an object whose minute is a
// finite number in 0..40 and whose power is a finite number (a negative power
// clamps to 0); anything else is dropped, never drawn as NaN and never thrown
// on. Peaks are integer minutes 0..40 or unknown ("?", no triangle), so no
// payload text is ever interpolated into the markup. The fetch is
// single-flight per key, aborted after _FETCH_TIMEOUT_MS, backs off
// _FAIL_BACKOFF_MS after any failure, and the client cache is bounded and
// revalidated after _CURVE_TTL_MS.

import { releaseBody } from '../lib/helpers.js';

// cacheKey -> { data, ts }. A Map so eviction drops the oldest write first.
const _CURVE_CACHE = new Map();
const _CURVE_INFLIGHT = Object.create(null); // cacheKey -> true while fetching
const _CURVE_FAILED = Object.create(null); // cacheKey -> Date.now() of last failure
const _CURVE_SIG = Object.create(null); // mount-id -> last-rendered signature

// Cache TTL on the client side too - 5 min matches the backend response cache
// so a UI re-mount during a single champ-select session doesn't refetch. A
// stale entry is still served (no flash to the placeholder) and revalidated in
// the background by getCachedSpikeCurve.
const _CURVE_TTL_MS = 5 * 60 * 1000;
// One entry per distinct 10-champion lineup; a dashboard tab left open for
// days must not grow without bound.
const _CURVE_MAX_KEYS = 16;
// A cold backend computes 10 champion curves through the DS scorers; 20 s is
// well past that and short enough that a hung request cannot pin the key.
const _FETCH_TIMEOUT_MS = 20 * 1000;
// The caller asks on every state tick (about 1 Hz). After a failure (ok:false,
// HTTP error, network error, timeout) the same key waits this long.
const _FAIL_BACKOFF_MS = 30 * 1000;

// The X domain. The backend always emits minutes 0..40.
const _MAX_MINUTE = 40;

// Colors - the Y-07 data-viz tier (web/css/tokens.css --data-*): ally and
// enemy by PERSPECTIVE, never the good/bad status hues. These are CSS colour
// strings carrying var(), so every use below goes through a style="stroke:..."
// declaration, never stroke="...": var() inside an SVG presentation attribute
// is not something the spec promises (it happened to resolve in the Chromium
// read of 2026-10-04; style= is the path that does not depend on that).
const _ALLY_COLOR = "rgb(var(--data-ally))";
const _ENEMY_COLOR = "rgb(var(--data-enemy))";
const _NOW_COLOR = "rgba(180, 180, 180, 0.75)";
const _ITEM_TICK_COLOR = "rgba(120, 120, 120, 0.45)";

// SVG layout - 40px tall, full width, with a 2px top + 4px bottom pad
// so the lines + peak triangles don't clip. The X axis runs the full
// width of the SVG; the Y axis spans the inner-padded height.
const _SVG_HEIGHT = 40;
const _PAD_TOP = 3;
const _PAD_BOTTOM = 4;
// S144-U-1057: the curves plot in a box this many units wide that stretches to
// the pane (.spk-plot), so a resize needs no redraw.
// Guard: tests/snapshot_panels/test_sparkline_true_at_every_width_s144u1057.py.
const _PLOT_WIDTH = 1000;

function _isFiniteNumber(v) {
  return typeof v === "number" && Number.isFinite(v);
}

// A minute on the X domain (fractions allowed), else null.
function _minuteOrNull(v) {
  return _isFiniteNumber(v) && v >= 0 && v <= _MAX_MINUTE ? v : null;
}

// A peak is an integer minute 0..40, else null (drawn as "?", no triangle).
function _peakMinute(v) {
  if (!_isFiniteNumber(v)) return null;
  const m = Math.round(v);
  return m >= 0 && m <= _MAX_MINUTE ? m : null;
}

// Keep only drawable entries: an object with an in-domain minute and a finite
// power. A negative power clamps to 0 so the line stays inside the box.
function _cleanCurve(curve) {
  if (!Array.isArray(curve)) return [];
  const out = [];
  for (const entry of curve) {
    if (!entry || typeof entry !== "object") continue;
    const minute = _minuteOrNull(entry.minute);
    if (minute === null || !_isFiniteNumber(entry.power)) continue;
    out.push({ minute, power: Math.max(0, entry.power) });
  }
  return out;
}

function _cleanPeaks(peaks) {
  const src = peaks && typeof peaks === "object" ? peaks : {};
  return { ally: _peakMinute(src.ally), enemy: _peakMinute(src.enemy) };
}

function _cleanItemMinutes(itemMinutes) {
  if (!Array.isArray(itemMinutes)) return [];
  return itemMinutes.filter((m) => _minuteOrNull(m) !== null);
}

// A team is exactly five champion keys, each a positive integer (number or
// digit string). Anything else is a request the backend can only refuse.
function _validTeam(ids) {
  return Array.isArray(ids) && ids.length === 5
    && ids.every((id) => /^[1-9][0-9]{0,5}$/.test(String(id)));
}

function _cacheKey(allyIds, enemyIds, mode) {
  // Order-insensitive on team membership so 1,2,3,4,5 and 5,4,3,2,1
  // hit the same key (mirrors backend _response_cache_key).
  // Callers pass arrays: both public entry points check before calling.
  const a = (allyIds || []).slice().sort().join(",");
  const e = (enemyIds || []).slice().sort().join(",");
  return `${a}|${e}|${_modeLabel(mode)}`;
}

function _modeLabel(mode) {
  return String(mode || "SR").toUpperCase();
}

function _isFresh(key) {
  const hit = _CURVE_CACHE.get(key);
  return !!hit && (Date.now() - hit.ts) < _CURVE_TTL_MS;
}

function _inBackoff(key) {
  const at = _CURVE_FAILED[key];
  return typeof at === "number" && (Date.now() - at) < _FAIL_BACKOFF_MS;
}

function _store(key, data) {
  _CURVE_CACHE.delete(key);
  _CURVE_CACHE.set(key, { data, ts: Date.now() });
  while (_CURVE_CACHE.size > _CURVE_MAX_KEYS) {
    _CURVE_CACHE.delete(_CURVE_CACHE.keys().next().value);
  }
}

// Fetch + memoize. Returns nothing - caller re-renders on next tick
// when the cache lands. ``onLand`` optional re-render callback, called only
// when a usable reply was cached.
export function fetchSpikeCurve(allyIds, enemyIds, mode, onLand) {
  if (!_validTeam(allyIds) || !_validTeam(enemyIds)) return;
  const key = _cacheKey(allyIds, enemyIds, mode);
  if (_isFresh(key) || _CURVE_INFLIGHT[key] || _inBackoff(key)) return;
  _CURVE_INFLIGHT[key] = true;
  const ctrl = typeof AbortController === "function" ? new AbortController() : null;
  const timer = ctrl ? setTimeout(() => ctrl.abort(), _FETCH_TIMEOUT_MS) : null;
  let settled = false;
  const settle = (failed) => {
    if (settled) return;
    settled = true;
    if (timer !== null) clearTimeout(timer);
    delete _CURVE_INFLIGHT[key];
    if (failed) _CURVE_FAILED[key] = Date.now();
    else delete _CURVE_FAILED[key];
  };
  const qs = new URLSearchParams({
    ally: allyIds.join(","),
    enemy: enemyIds.join(","),
    mode: _modeLabel(mode),
  });
  const opts = { cache: "no-store" };
  if (ctrl) opts.signal = ctrl.signal;
  let pending;
  try {
    pending = Promise.resolve(fetch("/api/spike-curve?" + qs.toString(), opts));
  } catch (err) {
    pending = Promise.reject(err);
  }
  // The timer stays armed through the body read; it is cleared only once the
  // reply is fully parsed (or the request failed).
  pending
    .then((r) => (r && r.ok ? r.json() : releaseBody(r)))
    .then((data) => {
      const usable = !!data && typeof data === "object" && data.ok === true;
      settle(!usable);
      if (!usable) return;
      _store(key, data);
      if (typeof onLand === "function") onLand();
    })
    .catch(() => settle(true));
}

// The cached reply for this lineup, or null. A reply older than the TTL is
// still returned (so the sparkline does not flash to the placeholder) and a
// background revalidation is started. S144-U-614: ``onLand`` (optional) is
// handed to that revalidation, so the fresh reply repaints the moment it
// lands; it used to pass null and wait for a later render tick, which a
// quiet stream or the ui_mock page never sends.
export function getCachedSpikeCurve(allyIds, enemyIds, mode, onLand) {
  if (!Array.isArray(allyIds) || !Array.isArray(enemyIds)) return null;
  const key = _cacheKey(allyIds, enemyIds, mode);
  const hit = _CURVE_CACHE.get(key);
  if (!hit) return null;
  if (!_isFresh(key)) fetchSpikeCurve(allyIds, enemyIds, mode, onLand);
  return hit.data;
}

// Pure-function signature builder for the sig-dedup gate. Anything that
// changes the rendered markup should change the sig. Takes CLEANED inputs
// (see renderSpikeCurve); ``strip`` is the phase-strength strip markup (_phaseStrip).
function _signature(ally, enemy, peaks, nowMinute, itemMinutes, strip) {
  const pt = (e) => `${e.minute}:${Math.round(e.power * 100) / 100}`;
  const a = (ally || []).map(pt).join(",");
  const en = (enemy || []).map(pt).join(",");
  const pk = peaks ? `${peaks.ally === null ? "-" : peaks.ally}|${peaks.enemy === null ? "-" : peaks.enemy}` : "-|-";
  const im = (itemMinutes || []).join(",");
  const now = nowMinute === null || nowMinute === undefined ? "-" : nowMinute;
  return `${a}::${en}::${pk}::${now}::${im}::${strip || ""}`;
}

// Linear scale builder. Returns a function that maps a domain value into
// the pixel range. Defensive against zero-extent domain (collapses to
// midpoint).
function _scale(domainMin, domainMax, rangeMin, rangeMax) {
  const dExt = domainMax - domainMin;
  if (dExt <= 0 || !Number.isFinite(dExt)) {
    const mid = (rangeMin + rangeMax) / 2;
    return () => mid;
  }
  const rExt = rangeMax - rangeMin;
  return (v) => rangeMin + ((v - domainMin) / dExt) * rExt;
}

// Build a polyline 'points' attribute from a CLEANED power curve + scale fns.
function _polylinePoints(curve, xFn, yFn) {
  if (!Array.isArray(curve) || !curve.length) return "";
  const out = [];
  for (const entry of curve) {
    out.push(`${xFn(entry.minute).toFixed(1)},${yFn(entry.power).toFixed(1)}`);
  }
  return out.join(" ");
}

// Build a single team's peak triangle (small downward-pointing chevron
// at the curve's peak minute) from a CLEANED curve. Returns "" when peak
// data is missing.
function _peakTriangle(peakMinute, curve, xFn, yFn, color) {
  if (peakMinute === null || peakMinute === undefined) return "";
  if (!Array.isArray(curve) || !curve.length) return "";
  // Find the power value at peakMinute (entry may not exist if the
  // backend returned a degenerate peak); fall back to highest power.
  let powerAtPeak = null;
  let highest = 0;
  for (const entry of curve) {
    if (entry.power > highest) highest = entry.power;
    if (powerAtPeak === null && entry.minute === peakMinute) powerAtPeak = entry.power;
  }
  if (powerAtPeak === null) powerAtPeak = highest;
  const x = (xFn(peakMinute) / _PLOT_WIDTH * 100).toFixed(2);
  const y = yFn(powerAtPeak);
  // Downward triangle, 6px wide x 5px tall, sitting just above the data point.
  // S144-U-1057: in pixels around x = 0, placed at a percentage of the width,
  // so the plot's stretch never reaches its shape.
  const top = (y - 7).toFixed(1);
  const pts = `-3.0,${top} 3.0,${top} 0.0,${(y - 2).toFixed(1)}`;
  return `<svg class="spk-peak" x="${x}%"><polygon points="${pts}" style="fill:${color};stroke:${color}" stroke-width="0.5"></polygon></svg>`;
}

// Phase-strength strip (R81 F1, competitor lift). A compact early/mid/late
// GREEN/YELLOW/RED block beneath the sparkline, one row per team. Driven by
// the ctx.phases field the backend now returns on /api/spike-curve. Purely
// presentational + fail-soft: a missing / malformed ctx.phases returns "" so
// the sparkline paints byte-identical to before (no strip, no height change).
const _PHASE_ORDER = ["early", "mid", "late"];
const _PHASE_CELL_LABEL = { early: "E", mid: "M", late: "L" };
// Value -> {class suffix, hover word}. Anything outside this set = invalid.
const _PHASE_COLOR = {
  green: { cls: "spk-phase-green", word: "strong" },
  yellow: { cls: "spk-phase-yellow", word: "even" },
  red: { cls: "spk-phase-red", word: "weak" },
};

// Validate one side ({early,mid,late} of color strings). Returns true only
// when every phase key holds a recognized color literal.
function _validPhaseSide(side) {
  if (!side || typeof side !== "object") return false;
  for (const ph of _PHASE_ORDER) {
    if (!Object.prototype.hasOwnProperty.call(_PHASE_COLOR, side[ph])) {
      return false;
    }
  }
  return true;
}

// Build one team's row (label + 3 color cells). Assumes ``side`` already
// passed _validPhaseSide.
function _phaseRow(rowLabel, side) {
  let cells = "";
  for (const ph of _PHASE_ORDER) {
    const meta = _PHASE_COLOR[side[ph]];
    const title = `${ph}: ${meta.word}`;
    cells += `<span class="spk-phase ${meta.cls}" title="${title}">`
           + `${_PHASE_CELL_LABEL[ph]}</span>`;
  }
  return `<div class="spk-phase-row">`
       + `<span class="spk-phase-label">${rowLabel}</span>${cells}</div>`;
}

// Render the full 2-row strip. ``phases`` is ctx.phases (may be null /
// malformed). Returns "" (append nothing) unless BOTH sides validate, so a
// stale / old-schema payload leaves the sparkline untouched.
function _phaseStrip(phases) {
  if (!phases || typeof phases !== "object") return "";
  const ally = phases.ally;
  const enemy = phases.enemy;
  if (!_validPhaseSide(ally) || !_validPhaseSide(enemy)) return "";
  return `<div class="spk-phases">`
       + _phaseRow("You", ally)
       + _phaseRow("Enemy", enemy)
       + `</div>`;
}

// Pure render. ``parentEl`` is the mount node; everything else is data.
// ``itemMinutes`` (optional) renders thin gray vertical ticks at each
// planned item completion. ``nowMinute`` (optional) renders the dashed
// gray "you are here" marker. ``ctx.phases`` (optional) appends the
// early/mid/late strength strip beneath the sparkline (fail-soft when absent).
export function renderSpikeCurve(parentEl, ally_curve, enemy_curve, peaks, now_minute, ctx) {
  if (!parentEl) return;
  const opts = ctx && typeof ctx === "object" ? ctx : {};
  const phases = (ctx && ctx.phases) || null;
  const sigKey = parentEl.id || "_spk_default";
  const ally = Array.isArray(ally_curve) ? _cleanCurve(ally_curve) : [];
  const enemy = Array.isArray(enemy_curve) ? _cleanCurve(enemy_curve) : [];

  // Fail-soft: null / empty / all-junk curves render a 'no data' shell so the
  // 40px reserved space doesn't collapse and trigger layout jitter. The sig is
  // dropped so the next tick with data repaints even when it is identical to
  // the curve shown before the placeholder.
  if (!ally.length || !enemy.length) {
    delete _CURVE_SIG[sigKey];
    if (parentEl.dataset.spkState !== "empty" || parentEl.innerHTML === "") {
      parentEl.dataset.spkState = "empty";
      parentEl.innerHTML = `<div class="spk-empty">power curve unavailable</div>`;
    }
    return;
  }

  const itemMinutes = _cleanItemMinutes(opts.item_minutes);
  const nowMinute = _minuteOrNull(now_minute);
  const pk = _cleanPeaks(peaks);
  // The strip markup is part of the repaint gate (S144-T-868): a phase
  // verdict that arrives or changes on identical curves must repaint.
  const strip = _phaseStrip(phases);

  // Sig-dedup gate. Same input + same mount node -> skip the rebuild.
  const sig = _signature(ally, enemy, pk, nowMinute, itemMinutes, strip);
  // Dedup, but only if the DOM still reflects the stamped sig. The outer
  // active_match.js hide path clears parentEl.innerHTML behind our back, so a
  // re-show with identical data must repaint an externally-emptied mount
  // instead of early-returning into a blank (but visible) sparkline.
  if (_CURVE_SIG[sigKey] === sig && parentEl.innerHTML !== "") return;
  _CURVE_SIG[sigKey] = sig;

  // Domains. X always 0..40 (the backend always emits 41 entries).
  // Y = max-of-both-teams' max power, plus a hair of headroom so the
  // peak triangle doesn't clip the top.
  let maxPower = 0;
  for (const e of ally) if (e.power > maxPower) maxPower = e.power;
  for (const e of enemy) if (e.power > maxPower) maxPower = e.power;
  if (maxPower <= 0) maxPower = 1;

  const xFn = _scale(0, _MAX_MINUTE, 0, _PLOT_WIDTH);
  // Y axis flipped: power 0 -> bottom (height - PAD_BOTTOM), max -> top (PAD_TOP).
  const yFn = _scale(0, maxPower * 1.05, _SVG_HEIGHT - _PAD_BOTTOM, _PAD_TOP);

  // Polyline for each team.
  const allyPts = _polylinePoints(ally, xFn, yFn);
  const enemyPts = _polylinePoints(enemy, xFn, yFn);

  // Optional item-completion ticks - thin gray vertical lines at each
  // planned-item minute. Spans top to bottom of the inner padded area.
  const itemTicks = itemMinutes.map((m) => {
    const x = xFn(m).toFixed(1);
    return `<line x1="${x}" y1="${_PAD_TOP}" x2="${x}" y2="${_SVG_HEIGHT - _PAD_BOTTOM}" stroke="${_ITEM_TICK_COLOR}" stroke-width="1" stroke-dasharray="1,2"></line>`;
  }).join("");

  // Optional "now" marker - dashed 1px vertical line, gray.
  let nowMarker = "";
  if (nowMinute !== null) {
    const x = xFn(nowMinute).toFixed(1);
    nowMarker = `<line x1="${x}" y1="${_PAD_TOP}" x2="${x}" y2="${_SVG_HEIGHT - _PAD_BOTTOM}" stroke="${_NOW_COLOR}" stroke-width="1" stroke-dasharray="3,2"></line>`;
  }

  // Peak indicators (small triangles).
  const peakMarkers = _peakTriangle(pk.ally, ally, xFn, yFn, _ALLY_COLOR)
                    + _peakTriangle(pk.enemy, enemy, xFn, yFn, _ENEMY_COLOR);

  // Tooltip - one line summary so hovering the sparkline tells the operator
  // when each team comes online. Only integers or "?" reach it.
  const allyPeak = pk.ally === null ? "?" : pk.ally;
  const enemyPeak = pk.enemy === null ? "?" : pk.enemy;
  const tip = `Power curve: ally spike ~m${allyPeak}, enemy spike ~m${enemyPeak}`;

  const svg = `
    <svg class="spk-svg" xmlns="http://www.w3.org/2000/svg"
         width="100%" height="${_SVG_HEIGHT}"
         role="img" aria-label="${tip}">
      <title>${tip}</title>
      <svg class="spk-plot" viewBox="0 0 ${_PLOT_WIDTH} ${_SVG_HEIGHT}"
           preserveAspectRatio="none" width="100%" height="${_SVG_HEIGHT}">
        ${itemTicks}
        ${nowMarker}
        <polyline class="spk-enemy" points="${enemyPts}"
                  fill="none" style="stroke:${_ENEMY_COLOR}" stroke-width="1.5"
                  stroke-linejoin="round" stroke-linecap="round"></polyline>
        <polyline class="spk-ally" points="${allyPts}"
                  fill="none" style="stroke:${_ALLY_COLOR}" stroke-width="1.5"
                  stroke-linejoin="round" stroke-linecap="round"></polyline>
      </svg>
      ${peakMarkers}
    </svg>
  `;
  // Phase strip appended in the SAME innerHTML write so the sparkline + strip
  // paint atomically (one assignment). Fail-soft: _phaseStrip("") when phases
  // is null / malformed leaves the sparkline byte-identical to the pre-R81
  // render. _phaseStrip is pure, so this is the same markup the sig covers.
  parentEl.dataset.spkState = "ready";
  parentEl.innerHTML = svg + _phaseStrip(phases);
}

// Test / diagnostic helper - clear all caches + sig state.
export function _resetSpikeCurve() {
  _CURVE_CACHE.clear();
  for (const k of Object.keys(_CURVE_INFLIGHT)) delete _CURVE_INFLIGHT[k];
  for (const k of Object.keys(_CURVE_FAILED)) delete _CURVE_FAILED[k];
  for (const k of Object.keys(_CURVE_SIG)) delete _CURVE_SIG[k];
}

// Surface internals for unit testing without polluting the runtime
// surface. Mirrors the cd_ledger.js __test bundle pattern.
export const __test = {
  _cacheKey,
  _signature,
  _scale,
  _polylinePoints,
  _peakTriangle,
  _phaseStrip,
  _phaseRow,
  _validPhaseSide,
  _cleanCurve,
  _cleanPeaks,
  _validTeam,
  _cacheSize: () => _CURVE_CACHE.size,
  _ALLY_COLOR,
  _ENEMY_COLOR,
  _NOW_COLOR,
  _ITEM_TICK_COLOR,
  _SVG_HEIGHT,
  _CURVE_TTL_MS,
  _CURVE_MAX_KEYS,
  _FETCH_TIMEOUT_MS,
  _FAIL_BACKOFF_MS,
};
