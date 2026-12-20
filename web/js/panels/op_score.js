// Per-interval OP-Score panel (Build Insights "OP Score" tab). Plots the tracked
// player's per-minute composite 0-100 PERFORMANCE score over the operator's OWN
// rewind corpus, split into the games WON (green) vs LOST (red) - an aggregator-A-style
// performance line, here personal + descriptive (no global / Riot / Claude data).
// DISTINCT from the Game Flow tab (perf_curve.js, one raw gold/CS stat): this
// folds normalized gold + xp + cs + damage pace into one transparent index.
// Read: a win line that sits above the loss line early = "I play measurably
// better in the games I win"; the two converging late = "late game looks the
// same win or lose".
//
// Backend wire:
//   GET /api/op-score-curve?mode=<aram|sr|arena>
//   Response: { ok, mode, metric, champion, n_games, min_games_n, weights,
//     minutes: [{minute, win_avg|null, win_n, loss_avg|null, loss_n}, ...],
//     arc: { win: {label, read, start, end, trend, volatility}|null,
//            loss: {...}|null } }
//   arc is a descriptive shape read of each line (core.op_score_shape); a
//   too-thin bucket is null and renders no chip.
//   win_avg/loss_avg are 0-100 composite scores. A minute with a series below
//   min_games_n returns that series null (too thin to trust) and is dropped.
//   ?ui_mock=1 -> /data/ui_mock/op_score.json fixture (renders without a
//   populated rewind DB; mirrors perf_curve.js).
//
// Discipline mirrors perf_curve.js: pure ESM, ASCII only, per-key cache + TTL,
// guarded fetch (S144-U-1072), sig-dedup, no DOM writes outside renderOpScore(), degraded-
// mode text on error (never a raw error string). The Y-axis is a fixed 0-100
// (the score is already normalized) - no dynamic yMax like perf_curve.
//
// Shape checks (s144 true-audit, S144-T-898..904). The payload is cleaned
// before anything is drawn, so junk is dropped instead of thrown or rendered:
// - a minutes entry counts only as a plain object with a number minute in
//   0.._MAX_MINUTE; rows are sorted by minute and a repeated minute is drawn
//   once (S144-T-898, -899);
// - a score is a finite number, clamped to 0..100; anything else (a string,
//   a bool, null, Infinity) is a gap, never a fabricated 0 or 1 (S144-T-899);
// - n_games and min_games_n are non-negative integer counts, else the empty
//   state / the default threshold - never markup or object text (S144-T-900);
// - an arc label is non-blank text and its read is text, else no chip and no
//   title (S144-T-901);
// - the body must carry ok === true to be cached (S144-T-898).
// The repaint gate is the rendered markup itself, and the degraded line sets
// it too, so a changed arc or threshold repaints and a good answer replaces
// "unavailable" (S144-T-902). A failure only paints over the mode it was
// fetched for (S144-T-903). A fetch, body read included, is aborted after
// _FETCH_TIMEOUT_MS, and a fetch that throws synchronously is a failure, so
// neither can pin its mode for the page lifetime (S144-T-904).
//
// Loading state (s144 uiux, S144-U-953, the S144-U-693 Game Length step).
// A mode with no answer yet paints the strip (its tab selected) over
// "Loading <MODE> OP-Score stats..." in an aria-busy tabpanel while its
// request is out, and a mode whose answer is past the TTL paints that answer
// while the refresh is out. Before, renderOpScore painted only a fresh
// answer, so a pressed mode kept the LEFT mode's chart, caption and n under
// the LEFT mode's selected tab until (if) the answer landed - up to the 20 s
// timeout - and the first open was a blank mount for the same wait.
//
// Failures (s144 uiux, S144-U-1072, the S144-U-638 Game Flow step). The fetch
// runs through the shared guarded GET (web/js/lib/guarded_fetch.js), keyed by
// mode. Before, a failed refresh of an answer past the TTL replaced the chart
// with "unavailable", and nothing asked again until the tab was reopened. Now
// a mode that has an answer keeps it, a failed mode is held off 15 s and then
// asked again on its own, at most 3 times in a row, and a mode shown inside
// its hold-off says "unavailable", not "Loading".

import { escHtml } from '../lib/helpers.js';
import { createGuardedFetch } from '../lib/guarded_fetch.js';

const _MOUNT = 'bi-opscore-mount';
const _PANE = 'bi-opscore';           // S144-U-952 mode tab / tabpanel ids
const _MODES = ['aram', 'sr', 'arena'];
const _CACHE = Object.create(null);     // key -> response JSON
const _FAILED = Object.create(null);    // key -> its last ask failed
const _TS = Object.create(null);
const _TTL_MS = 5 * 60 * 1000;
const _FETCH_TIMEOUT_MS = 20 * 1000;
const _GUARD = createGuardedFetch({ timeoutMs: _FETCH_TIMEOUT_MS });
const _MAX_MINUTE = 240;                 // no game runs 4 hours; past it is junk
const _DEFAULT_MIN_GAMES = 5;
let _sig = '';
let _mode = 'aram';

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
const Y_MAX = 100;                       // composite score is already 0-100

function _isMock() {
  try { return new URLSearchParams(location.search).get('ui_mock') === '1'; }
  catch (_e) { return false; }
}

// Escape via the shared 5-char helper: the output lands in double-quoted
// title= attributes as well as text, so quotes must be escaped too (CodeQL
// js/incomplete-html-attribute-sanitization).
function _esc(s) {
  return escHtml(s);
}

function _isObj(v) {
  return v !== null && typeof v === 'object' && !Array.isArray(v);
}

function _isFiniteNum(v) {
  return typeof v === 'number' && Number.isFinite(v);
}

// A 0-100 score, or null for anything that is not a finite number.
function _score(v) {
  return _isFiniteNum(v) ? Math.max(0, Math.min(Y_MAX, v)) : null;
}

// A non-negative integer count, or 0.
function _count(v) {
  return Number.isSafeInteger(v) && v >= 0 ? v : 0;
}

// Plain-object rows with a number minute in 0.._MAX_MINUTE, sorted by minute,
// the first of a repeated minute kept; each score cleaned by _score.
function _cleanMinutes(raw) {
  if (!Array.isArray(raw)) return [];
  const seen = new Set();
  const rows = [];
  for (const row of raw) {
    if (!_isObj(row)) continue;
    const m = row.minute;
    if (!_isFiniteNum(m) || m < 0 || m > _MAX_MINUTE || seen.has(m)) continue;
    seen.add(m);
    rows.push({ minute: m, win_avg: _score(row.win_avg), loss_avg: _score(row.loss_avg) });
  }
  rows.sort((a, b) => a.minute - b.minute);
  return rows;
}

function _key() { return _mode; }

function _url() {
  // S144-U-568: under ?ui_mock=1 each mode reads its own measured fixture
  // (ARAM op_score.json, SR / ARENA op_score_<mode>.json); one ARAM file for
  // every mode captioned ARAM's games as SR and ARENA ones.
  if (_isMock()) {
    return _mode === 'aram' ? '/data/ui_mock/op_score.json'
      : `/data/ui_mock/op_score_${_mode}.json`;
  }
  return `/api/op-score-curve?mode=${encodeURIComponent(_mode)}`;
}

function _fmtMmSs(minute) {
  const m = Math.max(0, Math.floor(Number(minute) || 0));
  return `${m}:00`;
}

// S144-U-952: the S144-U-404 mode tablist contract (the Game Length / Game
// Flow / Benchmarks strips): each tab names the one tabpanel it controls and
// only the selected tab is a Tab stop (roving tabindex).
function _modeBar() {
  const modeBtns = _MODES.map((m) => {
    const on = m === _mode;
    return `<button type="button" class="op-mode-btn${on ? ' is-active' : ''}" ` +
      `id="${_PANE}-tab-${m}" aria-controls="${_PANE}-panel" ` +
      `tabindex="${on ? 0 : -1}" ` +
      `data-op-mode="${m}" role="tab" aria-selected="${on}">${m.toUpperCase()}</button>`;
  }).join('');
  return (
    `<div class="op-controls">` +
    `<div class="op-modes" role="tablist" aria-label="Mode">${modeBtns}</div>` +
    `</div>`
  );
}

// S144-U-952: everything under the strip - the chart, legend, shape tags and
// caption, or the empty / unavailable line - is the one tabpanel the mode
// tabs control, labelled by the selected tab (a mode swaps the panel's
// content; it does not show another panel).
// S144-U-953: a panel whose answer is still out says so (aria-busy).
function _panel(inner, busy) {
  return `<div id="${_PANE}-panel" role="tabpanel" ` +
    `aria-labelledby="${_PANE}-tab-${_mode}"` +
    `${busy ? ' aria-busy="true"' : ''}>${inner}</div>`;
}

function _pickMode(v) {
  return _MODES.includes(v) ? v : null;
}

// Build a polyline points string for one series over the shared scales,
// dropping null points (a thin-tail gap just shortens the line). `minutes`
// is _cleanMinutes output, so every minute and non-null score is finite.
function _poly(minutes, sel, xMin, xSpan) {
  const pts = [];
  minutes.forEach((row) => {
    const v = sel(row);
    if (v === null || v === undefined) return;
    const fx = xSpan > 0 ? (row.minute - xMin) / xSpan : 0;
    const x = PAD_L + fx * PLOT_W;
    const fy = Math.max(0, Math.min(1, Number(v) / Y_MAX));
    const y = PAD_T + (1 - fy) * PLOT_H;
    pts.push(`${x.toFixed(1)},${y.toFixed(1)}`);
  });
  return pts.join(' ');
}

// `minutes` is _cleanMinutes output: sorted, every minute in 0.._MAX_MINUTE.
// The x axis always starts at 0:00 and spans at least one minute (a loop, not
// a spread, so no row count can overflow the argument list).
function _svg(minutes) {
  const xMin = 0;
  const xMax = minutes.reduce((mx, r) => (r.minute > mx ? r.minute : mx), 1);
  const xSpan = xMax - xMin || 1;
  const winPts = _poly(minutes, (r) => r.win_avg, xMin, xSpan);
  const lossPts = _poly(minutes, (r) => r.loss_avg, xMin, xSpan);
  if (!winPts && !lossPts) return '';
  const yTop = PAD_T;
  const yBot = PAD_T + PLOT_H;
  const yMid = PAD_T + PLOT_H / 2;
  return (
    `<svg class="op-svg" ` +
    `role="img" aria-label="composite OP-Score per minute, wins vs losses">` +
    `<svg class="op-plot" viewBox="${PAD_L} ${PAD_T} ${PLOT_W} ${PLOT_H}" ` +
    `preserveAspectRatio="none" width="100%" height="100%" aria-hidden="true">` +
    `<line class="op-axis" x1="${PAD_L}" y1="${yTop}" x2="${PAD_L}" y2="${yBot}"></line>` +
    `<line class="op-axis" x1="${PAD_L}" y1="${yBot}" x2="${PAD_L + PLOT_W}" y2="${yBot}"></line>` +
    `<line class="op-grid" x1="${PAD_L}" y1="${yMid.toFixed(1)}" x2="${(PAD_L + PLOT_W).toFixed(1)}" y2="${yMid.toFixed(1)}"></line>` +
    (lossPts ? `<polyline class="op-line op-line-loss" points="${lossPts}"></polyline>` : '') +
    (winPts ? `<polyline class="op-line op-line-win" points="${winPts}"></polyline>` : '') +
    `</svg>` +
    `<text class="op-ylab" x="-6" y="0%" dy="0.35em">100</text>` +
    `<text class="op-ylab" x="-6" y="50%" dy="0.35em">50</text>` +
    `<text class="op-ylab" x="-6" y="100%" dy="0.35em">0</text>` +
    `<text class="op-xlab" x="0%" y="100%" dy="1.4em">0:00</text>` +
    `<text class="op-xlab op-xlab-end" x="100%" y="100%" dy="1.4em">${_esc(_fmtMmSs(xMax))}</text>` +
    `</svg>`
  );
}

// One arc chip for a result bucket ("win" / "loss"); empty string when that
// bucket's arc is null (too-thin series). title carries the plain-language read.
// S144-U-396: each chip is a listitem of the named tag list (_arcHtml), so a
// screen reader hears one tag per line. A listitem takes no name from its
// content, so the title alone would become its name; the chip labels itself
// (aria-labelledby its own id: name = the visible "Wins Snowball") and the
// title is left as its description. One OP Score mount, so the ids are unique.
function _arcChip(side, arc) {
  if (!_isObj(arc) || typeof arc.label !== 'string' || !arc.label.trim()) return '';
  const read = typeof arc.read === 'string' ? arc.read : '';
  const cls = side === 'win' ? 'op-win' : 'op-loss';
  const sideLabel = side === 'win' ? 'Wins' : 'Losses';
  const id = `op-arc-${side}`;
  return (
    `<span class="op-arc-chip ${cls}" id="${id}" role="listitem" ` +
    `aria-labelledby="${id}" title="${_esc(read)}">` +
    `<span class="op-arc-side">${sideLabel}</span> ` +
    `<span class="op-arc-label">${_esc(arc.label)}</span></span>`
  );
}

// The arc readout row: a short shape tag per line. Returns '' when neither
// bucket has a readable arc (so the row is omitted entirely).
// S144-U-396: a named list. A bare div is generic, which ARIA does not let
// carry a name, so the old aria-label never reached a screen reader and the
// two tags ran together as loose words.
function _arcHtml(arc) {
  if (!arc) return '';
  const win = _arcChip('win', arc.win);
  const loss = _arcChip('loss', arc.loss);
  if (!win && !loss) return '';
  return `<div class="op-arc" role="list" aria-label="Line shape tags">${win}${loss}</div>`;
}

function _html(data) {
  const d = _isObj(data) ? data : {};
  const minutes = _cleanMinutes(d.minutes);
  const n = _count(d.n_games);
  const minN = _count(d.min_games_n) || _DEFAULT_MIN_GAMES;
  if (!n || minutes.length < 2) {
    return _modeBar() + _panel(
      `<div class="op-empty">Not enough ${_esc(_mode.toUpperCase())} ` +
      `games with timeline data tracked yet.</div>`);
  }
  const svg = _svg(minutes);
  if (!svg) {
    // S144-U-396: every minute of both series was too thin to plot. The
    // visible "-" is hidden from a screen reader, which hears the words.
    return _modeBar() + _panel(
      `<div class="op-empty"><span aria-hidden="true">-</span>` +
      `<span class="op-sr">not available</span></div>`);
  }
  return _modeBar() + _panel(
    `<div class="op-chart">${svg}</div>` +
    `<div class="op-legend">` +
    `<span class="op-legend-item op-win">Wins</span>` +
    `<span class="op-legend-item op-loss">Losses</span>` +
    `</div>` +
    _arcHtml(_isObj(data) ? data.arc : null) +
    `<div class="op-caption">Per-minute composite performance score (0-100) over your own ` +
    `${_esc(_mode.toUpperCase())} games (n=${n}), split by result. A transparent blend of ` +
    `normalized gold, xp, CS and damage pace - each scaled against your own best pace at ` +
    `that minute. A win line above the loss line early reads as playing better in games you ` +
    `win; converging late reads as a similar late game either way. The tags above name each ` +
    `line's overall shape (rise, fall, or flat). ` +
    `Thin minutes (under ${minN} games) are dropped.</div>`
  );
}

function _wire(mount) {
  const ctl = mount.querySelector('.op-controls');
  if (!ctl || ctl._wired) return;
  ctl._wired = true;
  ctl.addEventListener('click', (e) => {
    const t = e.target;
    if (!t || !t.closest) return;
    const mb = t.closest('.op-mode-btn');
    if (mb) {
      const m = _pickMode(mb.getAttribute('data-op-mode'));
      if (m && m !== _mode) { _mode = m; _sig = ''; renderOpScore(); }
    }
  });
  ctl.addEventListener('keydown', _onModeKeydown);
}

// S144-U-952: the arrow-key half of the roving tabindex, the S144-U-404
// pattern (WAI-ARIA APG tabs, horizontal, MANUAL activation): Left / Right
// move focus with wrap, Home / End jump to the ends, Enter or Space (the
// native button click) selects. Not automatic, because selecting a mode
// fetches its route. Modified keys and Up / Down go to the browser.
function _onModeKeydown(e) {
  const tabs = Array.from(e.currentTarget.querySelectorAll('.op-mode-btn'));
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

// S144-U-952: the repaint swaps the mount with innerHTML, which destroys the
// focused tab, so a keyboard (or mouse) user who selected a mode landed on
// <body> once the new mode's answer painted. Note which mode tab held focus
// (by its data attribute, checked against _MODES: the selector is built from
// constants only) and focus its rebuilt twin after the swap. Focus outside
// the mount is never taken.
function _focusSel(mount) {
  const ae = document.activeElement;
  if (!ae || ae === mount || !mount.contains(ae)) return '';
  const m = _pickMode(ae.getAttribute('data-op-mode'));
  return m ? `[data-op-mode="${m}"]` : '';
}

// The repaint gate is the rendered markup itself (mode bar included), so any
// change that shows - a curve, the arc chips, the threshold, the mode - paints.
function _show(html) {
  const mount = document.getElementById(_MOUNT);
  if (!mount || html === _sig) return;
  _sig = html;
  const sel = _focusSel(mount);
  mount.innerHTML = html;
  _wire(mount);
  const el = sel ? mount.querySelector(sel) : null;
  if (el) el.focus({ preventScroll: true });
}

function _paint(data) {
  _show(_html(data));
}

function _degraded() {
  _show(_modeBar() + _panel(`<div class="op-empty">OP-Score stats unavailable.</div>`));
}

// S144-U-953: the line a mode with no answer yet paints while its request is
// out. It shares the empty / unavailable lines' look (.op-empty) and is told
// apart by .op-loading. The repaint gate is its own markup, so a repeat
// render skips the rebuild and the answer (or the degraded line) replaces it.
function _loading() {
  _show(_modeBar() + _panel(
    `<div class="op-empty op-loading">Loading ${_esc(_mode.toUpperCase())} ` +
    `OP-Score stats...</div>`, true));
}

/** Render the OP Score tab. Idempotent - safe on every tab activation. */
export function renderOpScore() {
  const mount = document.getElementById(_MOUNT);
  if (!mount) return;
  const key = _key();
  const now = Date.now();
  const cached = _CACHE[key];
  // S144-U-953: an answer past the TTL still paints (the repaint gate skips
  // an unchanged rebuild) while its refresh is out, so a mode pressed back to
  // never shows the mode it left under its own selected tab.
  if (cached) _paint(cached);
  if (cached && _TS[key] && (now - _TS[key]) < _TTL_MS) return;
  // S144-U-1072: a started ask clears the failed mark and its own failure
  // sets it again; with no ask started (in flight, or held off) it stands.
  const wasFailed = !!_FAILED[key];
  _FAILED[key] = false;
  const started = _GUARD.get(key, _url(),
    (data) => data.ok === true,
    (data) => {
      _CACHE[key] = data; _TS[key] = Date.now();
      // A painter error degrades the tab, as the old fetch catch did.
      if (_key() === key) {
        try { _paint(data); } catch (_e) { _degraded(); }
      }
    },
    _retry,
    () => {
      _FAILED[key] = true;
      // Only the mode on screen says it failed, and one with an answer keeps
      // it: an old chart of your own games beats the "unavailable" line.
      if (_key() === key && !_CACHE[key]) _degraded();
    });
  if (!started) _FAILED[key] = wasFailed;
  // S144-U-953: a mode with no answer paints now, not when (if) one lands,
  // and a mode pressed back to while its answer is still out paints it too.
  if (cached) return;
  if (_FAILED[key]) _degraded();
  else _loading();
}

// The hold-off's nudge: re-render only a tab that already holds content, so a
// retry never fetches a tab the user has not opened.
function _retry() {
  const mount = document.getElementById(_MOUNT);
  if (mount && mount.innerHTML) renderOpScore();
}

// --- test hooks -----------------------------------------------------
export const __test = {
  _svg, _html, _poly, _fmtMmSs, _arcHtml, _arcChip, _esc, _cleanMinutes, _score, _count,
  VB_W, VB_H, Y_MAX, _FETCH_TIMEOUT_MS, _MAX_MINUTE,
};
