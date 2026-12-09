// Ward Coverage Heat Strip panel (UX wave 1 ship, 2026-05-20).
//
// Renders a 22px horizontal band sitting inside the Active Match MAP
// pane head row, showing rolling-window ward placements per lane for
// both teams. Backend wire: GET /api/ward-heat?window_s=90
// (dashboard/routes_ward_heat.py).
//
// Layout per row: 4 lane cells (TOP / JG / MID / BOT) for one side.
// Each cell color-intensity-encodes the placement COUNT in the rolling
// window; a thin red bottom border highlights lanes with zero friendly
// wards in the last 60s (the "lanes_uncovered" set from the backend).
// Stacked: ally row above, enemy row below. Tiny side label on each row.
//
// Producer status: the backend was previously stubbed (route returned
// empty); the producer wire (core/ward_producer.tick_from_snapshot
// listening on core/liveclient_cache) ships in this same slice. The
// frontend is fail-soft when the buffer is empty (renders a faint
// "no wards yet" placeholder) so a fresh game with no events still
// reserves the strip's height instead of jumping the layout.
//
// Discipline: pure render module, sig-dedup gate, ASCII only.
//
// Hardening (s144 true-audit, S144-T-1847..1851):
// - A body is a ward-heat payload only when ok === true and counts.ally /
//   counts.enemy are objects (_isPayload); anything else is never cached and
//   renders the placeholder, never a confident all-zero strip.
// - A lane count is a finite number in 0..999, floored; anything else reads 0
//   (``| 0`` used to print 1e10 as 1410065408 wards). The uncovered lists keep
//   only known lanes, once each, in lane order; a non-array never raises out
//   of the render (which would end the whole Active Match tick). The repaint
//   signature is built from exactly those values, so it changes iff the
//   strip's markup does.
// - A fetch is aborted into a failure after _FETCH_TIMEOUT_MS; a late answer,
//   or one landing after _resetWardHeat, is dropped; a fetch that throws
//   synchronously never pins the in-flight flag or raises.
// - Any attempt, failed or not, holds the next one off for the poll interval,
//   and a payload older than _STALE_MS is no longer served, so a dead route
//   cannot freeze old (or the last game's) counts on the strip. Ages are read
//   off a monotonic clock.

import { releaseBody } from "../lib/helpers.js";

const _FETCH_INTERVAL_MS = 4000;   // server already caches 2s; client polls 4s
const _FETCH_TIMEOUT_MS = 8000;
const _STALE_MS = 15000;           // about three missed polls
const _WINDOW_S = 90;
const _MAX_COUNT = 999;

// Mutable so the node tests can shorten the waits; production never writes it.
const _WH_CFG = {
  intervalMs: _FETCH_INTERVAL_MS,
  timeoutMs: _FETCH_TIMEOUT_MS,
  staleMs: _STALE_MS,
};
const _clock = {
  now: () => (globalThis.performance && typeof globalThis.performance.now === "function"
    ? globalThis.performance.now()
    : Date.now()),
};

const _WH_CACHE = { ts: 0, payload: null };
const _WH_INFLIGHT = { busy: false, attempt: 0, attemptTs: null, ctrl: null, timer: null };
const _WH_SIG = Object.create(null);

// Color ramp - low count = faint, high count = bright. The bases are the
// Y-07 data-viz tier tokens (web/css/tokens.css --data-*, rgb parts), so the
// strip shares one team encoding with spike_curve / ds_sweep / map_state.
// The fill lands in an inline style="background:..." where var() resolves.
const _ALLY_BASE = "--data-ally";
const _ENEMY_BASE = "--data-enemy";
const _UNCOVERED = "#ff3030";

const _LANES = ["top", "jg", "mid", "bot"];

function _isObj(v) {
  return v !== null && typeof v === "object" && !Array.isArray(v);
}

function _isPayload(d) {
  return _isObj(d) && d.ok === true && _isObj(d.counts)
    && _isObj(d.counts.ally) && _isObj(d.counts.enemy);
}

// One lane's ward count: a finite number in 0.._MAX_COUNT, floored, read off
// an OWN key only; anything else (a string, a bool, NaN, a negative, 1e10)
// reads 0, the same as a missing lane.
function _laneCount(counts, lane) {
  if (!_isObj(counts) || !Object.prototype.hasOwnProperty.call(counts, lane)) return 0;
  const v = counts[lane];
  if (typeof v !== "number" || !Number.isFinite(v) || v < 0 || v > _MAX_COUNT) return 0;
  return Math.floor(v);
}

// The known lanes named in an uncovered list, once each, in lane order.
function _uncovered(list) {
  if (!Array.isArray(list)) return [];
  return _LANES.filter((lane) => list.includes(lane));
}

function _intensity(n) {
  // 0 wards -> 0.10 (faint), 1 -> 0.35, 2 -> 0.55, 3+ -> 0.85.
  if (!n || n <= 0) return 0.10;
  if (n === 1) return 0.35;
  if (n === 2) return 0.55;
  return 0.85;
}

function _rgba(token, alpha) {
  return `rgba(var(${token}), ${alpha.toFixed(2)})`;
}

// Build a single side row's HTML. ``uncoveredSet`` is a Set of lanes with
// zero recent wards on that side (rendered with a 2px red bottom rule).
// Every interpolated value is a constant or a bounded integer.
function _renderRow(sideKey, counts, uncoveredSet) {
  const base = sideKey === "ally" ? _ALLY_BASE : _ENEMY_BASE;
  const label = sideKey === "ally" ? "ally" : "enemy";
  const cells = _LANES.map((lane) => {
    const n = _laneCount(counts, lane);
    const fill = _rgba(base, _intensity(n));
    const uncov = !!(uncoveredSet && uncoveredSet.has(lane));
    const borderRule = uncov
      ? `border-bottom: 2px solid ${_UNCOVERED};`
      : "border-bottom: 1px solid rgba(255,255,255,0.06);";
    const tip = uncov
      ? `${label} ${lane}: ${n} wards (UNCOVERED 60s)`
      : `${label} ${lane}: ${n} wards in last ${_WINDOW_S}s`;
    const count = n > 0 ? n : "";
    return (
      `<span class="wh-cell" data-lane="${lane}" data-uncov="${uncov ? 1 : 0}" `
      + `style="background:${fill}; ${borderRule}" title="${tip}">`
      + `<span class="wh-lane">${lane}</span>`
      + `<span class="wh-count">${count}</span>`
      + `</span>`
    );
  }).join("");
  return (
    `<div class="wh-row wh-${sideKey}">`
    + `<span class="wh-side">${label}</span>`
    + cells
    + `</div>`
  );
}

// Repaint signature over exactly the values the strip paints (buffer_size is
// a debug field the strip never shows, so it no longer forces a repaint).
function _signature(payload) {
  if (!_isPayload(payload)) return "_empty";
  const { ally, enemy } = payload.counts;
  return [
    ..._LANES.map((lane) => _laneCount(ally, lane)),
    ..._LANES.map((lane) => _laneCount(enemy, lane)),
    _uncovered(payload.lanes_uncovered_ally).join(","),
    _uncovered(payload.lanes_uncovered_enemy).join(","),
  ].join("|");
}

function _freshPayload(now) {
  if (_WH_CACHE.payload === null) return null;
  const age = now - _WH_CACHE.ts;
  return age >= 0 && age < _WH_CFG.staleMs ? _WH_CACHE.payload : null;
}

// Background refresh. Returns immediately; the caller renders whatever
// getCachedWardHeat() holds. onLand runs with the payload when a fresh cached
// one is reused or a new valid one lands, never on a failure.
export function fetchWardHeat(onLand) {
  const now = _clock.now();
  if (_WH_INFLIGHT.busy) return;
  const fresh = _freshPayload(now);
  if (fresh && (now - _WH_CACHE.ts) < _WH_CFG.intervalMs) {
    if (typeof onLand === "function") onLand(fresh);
    return;
  }
  if (_WH_INFLIGHT.attemptTs !== null) {
    const since = now - _WH_INFLIGHT.attemptTs;
    if (since >= 0 && since < _WH_CFG.intervalMs) return;
  }
  const attempt = ++_WH_INFLIGHT.attempt;
  const ctrl = typeof AbortController === "function" ? new AbortController() : null;
  let timer = null;
  // Exactly one terminal branch per attempt: whichever of the answer, the
  // error and the timeout comes first; a superseded attempt is a no-op.
  const finish = () => {
    if (attempt !== _WH_INFLIGHT.attempt || !_WH_INFLIGHT.busy) return false;
    if (timer !== null) clearTimeout(timer);
    _WH_INFLIGHT.busy = false;
    _WH_INFLIGHT.ctrl = null;
    _WH_INFLIGHT.timer = null;
    return true;
  };
  _WH_INFLIGHT.busy = true;
  _WH_INFLIGHT.attemptTs = now;
  _WH_INFLIGHT.ctrl = ctrl;
  let req;
  try {
    req = fetch(`/api/ward-heat?window_s=${_WINDOW_S}`,
      ctrl ? { cache: "no-store", signal: ctrl.signal } : { cache: "no-store" });
  } catch (_e) {
    finish();
    return;
  }
  timer = setTimeout(() => {
    if (finish() && ctrl) ctrl.abort();
  }, _WH_CFG.timeoutMs);
  _WH_INFLIGHT.timer = timer;
  Promise.resolve(req)
    .then((r) => (r && r.ok ? r.json() : releaseBody(r)))
    .then((data) => {
      if (!finish()) return;
      if (_isPayload(data)) {
        _WH_CACHE.payload = data;
        _WH_CACHE.ts = now;
        if (typeof onLand === "function") onLand(data);
      }
    })
    .catch(() => { finish(); });
}

// The last valid payload, or null once it is older than the stale window.
export function getCachedWardHeat() {
  return _freshPayload(_clock.now());
}

export function renderWardHeat(parentEl, payload) {
  if (!parentEl) return;
  const sigKey = parentEl.id || "_wh_default";

  if (!_isPayload(payload)) {
    if (_WH_SIG[sigKey] !== "_empty") {
      _WH_SIG[sigKey] = "_empty";
      parentEl.dataset.whState = "empty";
      parentEl.innerHTML = `<div class="wh-empty">no wards yet</div>`;
    }
    return;
  }

  const sig = _signature(payload);
  if (_WH_SIG[sigKey] === sig) return;
  _WH_SIG[sigKey] = sig;

  const allyUncov = new Set(_uncovered(payload.lanes_uncovered_ally));
  const enemyUncov = new Set(_uncovered(payload.lanes_uncovered_enemy));

  parentEl.dataset.whState = "ready";
  parentEl.innerHTML =
    _renderRow("ally",  payload.counts.ally, allyUncov)
    + _renderRow("enemy", payload.counts.enemy, enemyUncov);
}

// Test / diagnostic helper - clear cache + sig state, and supersede (and
// abort) any fetch in flight so its late answer is dropped.
export function _resetWardHeat() {
  const ctrl = _WH_INFLIGHT.ctrl;
  if (_WH_INFLIGHT.timer !== null) clearTimeout(_WH_INFLIGHT.timer);
  _WH_INFLIGHT.timer = null;
  _WH_INFLIGHT.busy = false;
  _WH_INFLIGHT.attemptTs = null;
  _WH_INFLIGHT.ctrl = null;
  if (ctrl) ctrl.abort();
  _WH_CACHE.ts = 0;
  _WH_CACHE.payload = null;
  for (const k of Object.keys(_WH_SIG)) delete _WH_SIG[k];
}

// Surface internals for unit testing.
export const __test = {
  _intensity,
  _rgba,
  _signature,
  _renderRow,
  _isPayload,
  _laneCount,
  _uncovered,
  _ALLY_BASE,
  _ENEMY_BASE,
  _UNCOVERED,
  _LANES,
  _WINDOW_S,
  _FETCH_INTERVAL_MS,
  _FETCH_TIMEOUT_MS,
  _STALE_MS,
  _MAX_COUNT,
  _WH_CFG,
  _clock,
};
