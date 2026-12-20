// Per-minute performance-curve panel (Build Insights "Game Flow" tab). Plots
// the tracked player's average cumulative gold (or CS) at each game minute over
// the operator's OWN rewind corpus, split into the games WON (green) vs LOST
// (red) - the per-minute performance graph popularized by public player-
// analytics sites, here personal + descriptive (no global / Riot / Claude data).
// Read: a win line that pulls away early = "I snowball my leads"; a loss line
// that flattens = "my losses stall there".
//
// Backend wire:
//   GET /api/perf-curve?mode=<aram|sr|arena>&metric=<gold|cs>
//   Response: { ok, mode, metric, champion, n_games, min_games_n,
//     minutes: [{minute, win_avg|null, win_n, loss_avg|null, loss_n}, ...] }
//   A minute with a series below min_games_n returns that series null (too thin
//   to trust) and is dropped from that line.
//   ?ui_mock=1 -> the selected mode and metric's own fixture: ARAM gold is
//   /data/ui_mock/perf_curve.json, every other pair
//   /data/ui_mock/perf_curve_<mode>_<metric>.json, each the measured payload
//   (renders without a populated rewind DB; S144-U-566).
//   Only a body with ok: true that names no other mode or metric than the pair
//   asked for is an answer (S144-T-3035, S144-T-3037).
//
// Discipline mirrors duration_winrate.js: pure ESM, ASCII only, per-key cache +
// TTL, guarded fetch (S144-U-638), sig-dedup, no DOM writes outside
// renderPerfCurve(), degraded-mode text on error (never a raw error string).

import { escHtml } from '../lib/helpers.js';
import { createGuardedFetch } from '../lib/guarded_fetch.js';

const _MOUNT = 'bi-flow-mount';
const _PANE = 'bi-flow';             // S144-U-404 mode tab / tabpanel ids
const _MODES = ['aram', 'sr', 'arena'];
const _METRICS = [['gold', 'Gold'], ['cs', 'CS']];
const _CACHE = Object.create(null);     // key -> response JSON
// S144-U-638: the fetch runs through the shared guarded GET
// (web/js/lib/guarded_fetch.js), keyed by (mode, metric). Before, a per-key
// in-flight flag was cleared only when the request answered, and
// build_insights.js renders this tab only on activation or a mode / metric
// press: a request that never answered kept its key blank for the page life,
// a failed answer painted the degraded line and never asked again, a failed
// answer for a mode or metric the operator had already left painted over the
// curve on screen, and a failed refresh swapped a painted curve for the
// degraded line. Now a request settles as failed after 15 s, the key is held
// off 15 s, then the tab asks again on its own, at most 3 times in a row.
const _GUARD = createGuardedFetch();
// S144-U-694: a key whose last ask failed and has not answered since, so a
// press inside its back-off paints "unavailable", not a loading line.
const _FAILED = Object.create(null);
const _TS = Object.create(null);
const _TTL_MS = 5 * 60 * 1000;
let _sig = '';
let _mode = 'aram';
let _metric = 'gold';

// SVG geometry (unitless). The plot area stretches to its CSS box; the axis
// labels stand outside it, so nothing scales them (S144-U-1058).
const VB_W = 600;
const VB_H = 210;
const PAD_L = 46;
const PAD_R = 12;
const PAD_T = 12;
const PAD_B = 26;
const PLOT_W = VB_W - PAD_L - PAD_R;
const PLOT_H = VB_H - PAD_T - PAD_B;

function _isMock() {
  try { return new URLSearchParams(location.search).get('ui_mock') === '1'; }
  catch (_e) { return false; }
}

// Escape via the shared 5-char helper: the output lands in double-quoted
// aria-label= attributes as well as text, so quotes must be escaped too
// (CodeQL js/incomplete-html-attribute-sanitization).
function _esc(s) {
  return escHtml(s);
}

// s185 C31a (CodeQL js/xss-through-dom #114): a mode / metric reaches the
// panel state only as one of the _MODES / _METRICS constants, never as the
// clicked button's attribute text, so no DOM text is re-read into HTML.
function _pickMode(v) {
  for (const m of _MODES) if (m === v) return m;
  return null;
}

function _pickMetric(v) {
  for (const [k] of _METRICS) if (k === v) return k;
  return null;
}

function _key() { return _mode + '|' + _metric; }

// S144-U-566: under ?ui_mock=1 each mode and metric reads its own measured
// fixture; one ARAM-gold file for every pair painted ARAM's games under an
// SR caption and spoke ARAM gold as creep score.
function _url() {
  if (_isMock()) {
    return (_mode === 'aram' && _metric === 'gold')
      ? '/data/ui_mock/perf_curve.json'
      : `/data/ui_mock/perf_curve_${_mode}_${_metric}.json`;
  }
  return `/api/perf-curve?mode=${encodeURIComponent(_mode)}&metric=${encodeURIComponent(_metric)}`;
}

function _fmtMmSs(minute) {
  const m = Math.max(0, Math.floor(Number(minute) || 0));
  return `${m}:00`;
}

// S144-U-566: a value under 10 keeps one decimal. Arena's CS curve peaks at
// 0.9 (no minions), and whole numbers read its axis "1 / 0 / 0" and spoke a
// 0.4-to-0.1 gap as "0" and "0".
function _small(n) {
  return String(Math.round(n * 10) / 10);
}

function _fmtVal(v) {
  const n = Number(v) || 0;
  if (n >= 1000) return `${(n / 1000).toFixed(1)}k`;
  if (n < 10) return _small(n);
  return String(Math.round(n));
}

// S144-U-400: words a screen reader speaks beside a painted mark, never
// painted (.pf-sr is a 1px clipped absolute box).
function _sr(text) {
  return `<span class="pf-sr">${_esc(text)}</span>`;
}

function _unit() { return _metric === 'gold' ? 'gold' : 'creep score'; }

function _minutesWords(m) {
  return `${m} minute${m === 1 ? '' : 's'}`;
}

function _games(n) {
  return `${n} game${n === 1 ? '' : 's'}`;
}

// S144-U-418: the route's numbers reach the page only through these readers,
// never as the payload's own text. _finite is the build_insights.js /
// duration_winrate.js reader: a finite number or a numeric string, else null
// (a junk string, an object, a JSON 1e400 read as Infinity). A count is a
// number >= 0 rounded down to a whole number, else null.
function _finite(v) {
  if (typeof v === 'number') return isFinite(v) ? v : null;
  if (typeof v === 'string' && v.trim() !== '') {
    const x = Number(v);
    return isFinite(x) ? x : null;
  }
  return null;
}

function _count(v) {
  const x = _finite(v);
  return (x !== null && x >= 0) ? Math.floor(x) : null;
}

// Cumulative gold and CS never go negative, so an average below 0 is junk.
function _avg(v) {
  const x = _finite(v);
  return (x !== null && x >= 0) ? x : null;
}

// The route's minute rows as the chart reads them: a row whose minute is not
// a whole number >= 0 has no place on the axis and is dropped; a series
// average that is not a finite amount >= 0 is null - a gap in its line and
// "not available" in the hidden list, like a minute too thin to trust.
// Rows are kept in minute order, one per minute (the first sent; S144-T-3038),
// so the lines never double back.
function _rows(raw) {
  if (!Array.isArray(raw)) return [];
  const out = [];
  const seen = new Set();
  raw.forEach((r) => {
    if (!r || typeof r !== 'object') return;
    const m = _finite(r.minute);
    if (m === null || m < 0 || !Number.isInteger(m) || seen.has(m)) return;
    seen.add(m);
    out.push({ minute: m, win_avg: _avg(r.win_avg), loss_avg: _avg(r.loss_avg) });
  });
  return out.sort((a, b) => a.minute - b.minute);
}

// A spoken amount: rounded, grouped ("21,255"), never the painted "21.3k";
// under 10 it keeps one decimal, like the axis (S144-U-566).
function _amount(v) {
  const n = Number(v) || 0;
  if (n < 10) return _small(n);
  return Math.round(n).toLocaleString('en-US');
}

// The hidden list beside the chart: one row per checkpoint - every minute
// divisible by 5, plus the last minute that draws a point - saying both
// series in words. A series too thin at that minute (null) is "not
// available". Empty string when no minute draws a point.
function _srList(minutes) {
  const drawn = minutes.filter((r) =>
    (r.win_avg !== null && r.win_avg !== undefined) ||
    (r.loss_avg !== null && r.loss_avg !== undefined));
  if (!drawn.length) return '';
  const last = drawn[drawn.length - 1].minute;
  const unit = _unit();
  const side = (v) => ((v === null || v === undefined)
    ? 'not available' : `${_amount(v)} ${unit}`);
  const rows = drawn
    .filter((r) => (r.minute > 0 && r.minute % 5 === 0) || r.minute === last)
    .map((r) => `<li>${_esc(`${_minutesWords(r.minute)}: wins ` +
      `${side(r.win_avg)}, losses ${side(r.loss_avg)}`)}</li>`)
    .join('');
  return `<ul class="pf-sr pf-sr-list" role="list" ` +
    `aria-label="Average ${_esc(unit)} by game minute">${rows}</ul>`;
}

function _modeBar() {
  const modeBtns = _MODES.map((m) => {
    const on = m === _mode;
    return `<button type="button" class="pf-mode-btn${on ? ' is-active' : ''}" ` +
      `id="${_PANE}-tab-${_esc(m)}" aria-controls="${_PANE}-panel" ` +
      `tabindex="${on ? 0 : -1}" ` +
      `data-pf-mode="${_esc(m)}" role="tab" aria-selected="${on}">${_esc(m.toUpperCase())}</button>`;
  }).join('');
  const metricBtns = _METRICS.map(([k, lbl]) =>
    `<button type="button" class="pf-metric-btn${k === _metric ? ' is-active' : ''}" ` +
    `data-pf-metric="${_esc(k)}" aria-pressed="${k === _metric}">${_esc(lbl)}</button>`
  ).join('');
  return (
    `<div class="pf-controls">` +
    `<div class="pf-modes" role="tablist" aria-label="Mode">${modeBtns}</div>` +
    `<div class="pf-metrics" role="group" aria-label="Metric">${metricBtns}</div>` +
    `</div>`
  );
}

// S144-U-404: the chart under the mode tablist is the one tabpanel its tabs
// control, labelled by the selected tab (the tabs share it: a mode swaps the
// panel's content, it does not show another panel).
// S144-U-694: a panel whose answer is still out says so (aria-busy).
function _panel(inner, busy) {
  return `<div id="${_PANE}-panel" role="tabpanel" ` +
    `aria-labelledby="${_PANE}-tab-${_esc(_mode)}"` +
    `${busy ? ' aria-busy="true"' : ''}>${inner}</div>`;
}

// Build a polyline points string for one series over the shared scales,
// dropping null points (a thin-tail gap just shortens the line).
function _poly(minutes, sel, xMin, xSpan, yMax) {
  const pts = [];
  minutes.forEach((row) => {
    const v = sel(row);
    if (v === null || v === undefined) return;
    const fx = xSpan > 0 ? (row.minute - xMin) / xSpan : 0;
    const x = PAD_L + fx * PLOT_W;
    const fy = yMax > 0 ? Math.max(0, Math.min(1, Number(v) / yMax)) : 0;
    const y = PAD_T + (1 - fy) * PLOT_H;
    pts.push(`${x.toFixed(1)},${y.toFixed(1)}`);
  });
  return pts.join(' ');
}

function _svg(minutes) {
  const xs = minutes.map((r) => r.minute);
  const xMin = Math.min(...xs, 0);
  const xMax = Math.max(...xs, 1);
  const xSpan = xMax - xMin || 1;
  let yMax = 0;
  minutes.forEach((r) => {
    if (r.win_avg != null) yMax = Math.max(yMax, Number(r.win_avg));
    if (r.loss_avg != null) yMax = Math.max(yMax, Number(r.loss_avg));
  });
  if (yMax <= 0) return '';
  const winPts = _poly(minutes, (r) => r.win_avg, xMin, xSpan, yMax);
  const lossPts = _poly(minutes, (r) => r.loss_avg, xMin, xSpan, yMax);
  const yTop = PAD_T;
  const yBot = PAD_T + PLOT_H;
  const yMid = PAD_T + PLOT_H / 2;
  // The axis labels ("25.0k", "0:00") are painted only: the img's name
  // carries the range and the hidden list the values (S144-U-400).
  return (
    `<svg class="pf-svg" ` +
    `role="img" aria-label="Average ${_esc(_unit())} per minute, wins vs losses, ` +
    `from ${Math.max(0, Math.floor(xMin))} to ${_esc(_minutesWords(Math.floor(xMax)))}">` +
    `<svg class="pf-plot" viewBox="${PAD_L} ${PAD_T} ${PLOT_W} ${PLOT_H}" ` +
    `preserveAspectRatio="none" width="100%" height="100%" aria-hidden="true">` +
    `<line class="pf-axis" x1="${PAD_L}" y1="${yTop}" x2="${PAD_L}" y2="${yBot}"></line>` +
    `<line class="pf-axis" x1="${PAD_L}" y1="${yBot}" x2="${PAD_L + PLOT_W}" y2="${yBot}"></line>` +
    `<line class="pf-grid" x1="${PAD_L}" y1="${yMid.toFixed(1)}" x2="${(PAD_L + PLOT_W).toFixed(1)}" y2="${yMid.toFixed(1)}"></line>` +
    (lossPts ? `<polyline class="pf-line pf-line-loss" points="${lossPts}"></polyline>` : '') +
    (winPts ? `<polyline class="pf-line pf-line-win" points="${winPts}"></polyline>` : '') +
    `</svg>` +
    `<text class="pf-ylab" aria-hidden="true" x="-6" y="0%" dy="0.35em">${_esc(_fmtVal(yMax))}</text>` +
    `<text class="pf-ylab" aria-hidden="true" x="-6" y="50%" dy="0.35em">${_esc(_fmtVal(yMax / 2))}</text>` +
    `<text class="pf-ylab" aria-hidden="true" x="-6" y="100%" dy="0.35em">0</text>` +
    `<text class="pf-xlab" aria-hidden="true" x="0%" y="100%" dy="1.4em">0:00</text>` +
    `<text class="pf-xlab pf-xlab-end" aria-hidden="true" x="100%" y="100%" dy="1.4em">${_esc(_fmtMmSs(xMax))}</text>` +
    `</svg>`
  );
}

function _html(data) {
  const minutes = _rows(data && data.minutes);
  // An unreadable n_games drops the caption's count; the curve still draws
  // when a minute has a point. A real 0 keeps the empty state (S144-U-418).
  const n = _count(data && data.n_games);
  const anyPoint = minutes.some((r) => r.win_avg !== null || r.loss_avg !== null);
  if (n === 0 || (n === null && !anyPoint) || minutes.length < 2) {
    return _modeBar() +
      _panel(`<div class="pf-empty">Not enough ${_esc(_mode.toUpperCase())} ` +
      `games with timeline data tracked yet.</div>`);
  }
  const svg = _svg(minutes);
  if (!svg) {
    return _modeBar() + _panel(`<div class="pf-empty">No curve to draw yet.</div>`);
  }
  const unit = _unit();
  // core/perf_curve.py MIN_GAMES_N is the route's default; a real 0 drops
  // nothing, so the thin-minutes sentence is left out.
  const rawMin = _count(data && data.min_games_n);
  const minN = rawMin === null ? 5 : rawMin;
  const thin = minN > 0 ? ` Thin minutes (under ${_games(minN)}) are dropped.` : '';
  // The legend only maps colours to series; the hidden list names wins and
  // losses itself, so the legend is not read (S144-U-400).
  return (
    _modeBar() +
    _panel(
    `<div class="pf-chart">${svg}</div>` +
    _srList(minutes) +
    `<div class="pf-legend" aria-hidden="true">` +
    `<span class="pf-legend-item pf-win">Wins</span>` +
    `<span class="pf-legend-item pf-loss">Losses</span>` +
    `</div>` +
    `<div class="pf-caption">Average cumulative ${_esc(unit)} per minute over your own ` +
    `${_esc(_mode.toUpperCase())} games` +
    (n === null ? ', ' : ` <span aria-hidden="true">(n=${n}),</span>` +
      `${_sr(`(${_games(n)}),`)} `) +
    `split by result. A win line pulling ` +
    `away early reads as snowballing your leads; a flat loss line reads as stalling there.` +
    `${thin}</div>`)
  );
}

function _wire(mount) {
  const ctl = mount.querySelector('.pf-controls');
  if (!ctl || ctl._wired) return;
  ctl._wired = true;
  ctl.addEventListener('click', (e) => {
    const t = e.target;
    if (!t || !t.closest) return;
    const mb = t.closest('.pf-mode-btn');
    if (mb) {
      const m = _pickMode(mb.getAttribute('data-pf-mode'));
      if (m && m !== _mode) { _mode = m; _sig = ''; renderPerfCurve(); }
      return;
    }
    const xb = t.closest('.pf-metric-btn');
    if (xb) {
      const k = _pickMetric(xb.getAttribute('data-pf-metric'));
      if (k && k !== _metric) { _metric = k; _sig = ''; renderPerfCurve(); }
    }
  });
  const bar = ctl.querySelector('.pf-modes');
  if (bar) bar.addEventListener('keydown', _onModeKeydown);
}

// S144-U-404: the arrow-key half of the mode tablist's roving tabindex, the
// S144-U-403 pattern (WAI-ARIA APG tabs, horizontal, MANUAL activation):
// Left / Right move focus with wrap, Home / End jump to the ends, Enter or
// Space (the native button click) selects. Not automatic, because selecting
// a mode fetches its route. Modified keys and Up / Down go to the browser.
function _onModeKeydown(e) {
  const tabs = Array.from(e.currentTarget.querySelectorAll('.pf-mode-btn'));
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

// S144-U-404: every repaint swaps the mount with innerHTML, which destroys
// the focused control, so a keyboard user who selected a mode landed on
// <body>. Note which mount control held focus (by its stable data attribute)
// and focus its rebuilt twin after the swap.
function _focusSel(mount) {
  const ae = document.activeElement;
  if (!ae || ae === mount || !mount.contains(ae)) return '';
  // s185 C31a: selectors from constants only, never the attribute text.
  const m = _pickMode(ae.getAttribute('data-pf-mode'));
  if (m) return `[data-pf-mode="${m}"]`;
  const k = _pickMetric(ae.getAttribute('data-pf-metric'));
  if (k) return `[data-pf-metric="${k}"]`;
  return '';
}

function _swap(mount, html) {
  const sel = _focusSel(mount);
  mount.innerHTML = html;
  _wire(mount);
  const el = sel ? mount.querySelector(sel) : null;
  if (el) el.focus({ preventScroll: true });
}

function _paint(data) {
  const mount = document.getElementById(_MOUNT);
  if (!mount) return;
  // min_games_n is painted in the caption, so it keys the repaint too.
  const sig = _key() + '|' + JSON.stringify(data && data.minutes) + '|' +
    JSON.stringify(data && data.n_games) + '|' + JSON.stringify(data && data.min_games_n);
  if (sig === _sig) return;
  _sig = sig;
  _swap(mount, _html(data));
}

function _degraded() {
  const mount = document.getElementById(_MOUNT);
  if (mount) {
    // S144-U-638: the mount no longer holds the curve the signature names,
    // so the next good answer (same rows or not) must repaint.
    _sig = '';
    _swap(mount, _modeBar() +
      _panel(`<div class="pf-empty">Game-flow stats unavailable.</div>`));
  }
}

// S144-U-694: a key with no answer yet paints the controls (its mode button
// selected, its metric pressed) over a loading line while its request is
// out. Before, it painted nothing, so a pressed mode or metric kept the
// LEFT key's curve (and its caption) under the new selection for up to
// 15 s, and a first open was a blank mount. The signature is the loading
// line's own, so a repeat render skips the rebuild and the answer always
// replaces it.
function _loading() {
  const mount = document.getElementById(_MOUNT);
  if (!mount) return;
  const sig = 'loading|' + _key();
  if (sig === _sig) return;
  _sig = sig;
  const what = _metric === 'gold' ? 'gold' : 'CS';
  _swap(mount, _modeBar() +
    _panel(`<div class="pf-loading">Loading ${_esc(_mode.toUpperCase())} ` +
      `${what} game-flow stats...</div>`, true));
}

// S144-T-3037: the route echoes the mode and metric it computed for. A body
// naming another than its request asked for is a failed answer, asked again;
// before, its curve was captioned as the asked-for pair's and kept for 5
// minutes. A body that does not name one is taken as is.
function _forRequest(data, mode, metric) {
  const names = (k, want) =>
    !Object.prototype.hasOwnProperty.call(data, k) || data[k] === want;
  return names('mode', mode) && names('metric', metric);
}

/** Render the Game Flow tab. Idempotent - safe on every tab activation. */
export function renderPerfCurve() {
  const mount = document.getElementById(_MOUNT);
  if (!mount) return;
  const key = _key();
  const mode = _mode;
  const metric = _metric;
  const now = Date.now();
  const cached = _CACHE[key];
  // A stale answer still paints (the sig skips an unchanged rebuild) while
  // the refresh is out, so a mode or metric pressed back to never shows the
  // one it left under its own selected button.
  if (cached) _paint(cached);
  // S144-T-3036: an answer stamped in the future (the wall clock stepped
  // back) is stale, not fresh until the clock catches up.
  const age = now - _TS[key];
  if (cached && age >= 0 && age < _TTL_MS) return;
  // S144-U-694: the failed mark is restored when no ask starts (in flight,
  // or held off after a failure); a started ask clears it, and its own
  // failure sets it again.
  const wasFailed = !!_FAILED[key];
  _FAILED[key] = false;
  const started = _GUARD.get(key, _url(),
    // S144-T-3035: only ok: true is an answer. A body without it was kept
    // for 5 minutes and read "Not enough ARAM games ... tracked yet."
    (data) => data.ok === true && _forRequest(data, mode, metric),
    (data) => {
      _FAILED[key] = false;
      _CACHE[key] = data; _TS[key] = Date.now();
      // A painter error degrades the tab, as the old fetch catch did.
      if (_key() === key) {
        try { _paint(data); } catch (_e) { _degraded(); }
      }
    },
    _retry,
    () => {
      _FAILED[key] = true;
      // Only the key on screen says it failed, and a key with an answer
      // keeps it: a 5 min old personal-corpus curve beats the
      // "unavailable" line.
      if (_key() !== key) return;
      if (_CACHE[key]) _paint(_CACHE[key]);
      else _degraded();
    });
  if (!started) _FAILED[key] = wasFailed;
  // S144-U-694: a key with no answer paints now, not when (if) one lands:
  // "unavailable" while its failure is held off, else the loading line.
  if (cached || _key() !== key) return;
  if (_FAILED[key]) _degraded();
  else _loading();
}

// The back-off's nudge: re-render only a tab that already holds content,
// so a retry never fetches a tab the user has not opened.
function _retry() {
  const mount = document.getElementById(_MOUNT);
  if (mount && mount.firstChild) renderPerfCurve();
}

// --- test hooks -----------------------------------------------------
export const __test = {
  _svg, _html, _poly, _fmtVal, _fmtMmSs, _esc, _srList, _amount, _rows, _finite,
  _pickMode, _pickMetric, _focusSel, _modeBar,
  _setMode: (v) => { const m = _pickMode(v); if (m) _mode = m; return _mode; },
  _setMetric: (v) => { const k = _pickMetric(v); if (k) _metric = k; return _metric; },
  VB_W, VB_H,
};
