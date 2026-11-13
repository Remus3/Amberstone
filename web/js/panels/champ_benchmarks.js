// Per-champion Benchmarks panel (Build Insights "Benchmarks" tab). Renders the
// operator's per-champion early-game stat distribution as a Aggregator-B-style table
// over RC's OWN tracked corpus (core.benchmarks champion_benchmarks.json) - the
// per-champion stat breakdown public stats sites show, here DESCRIPTIVE
// personal-corpus (your own baselines), not a global / meta / Riot / Claude
// winrate. Each metric cell headlines the MEDIAN (p50) with the p25-p75 spread
// shown as a sub + in a hover title; the Games column is the trust column (a
// stat is only as good as its sample).
//
// Backend wire:
//   GET /api/champ-benchmarks?mode=<sr|aram|arena>
//   Response: { ok, mode, n, min_games, metrics:[...5 keys...],
//     rows:[{champion, games, stats:{<metric>:{p50,p25,p75,avg,n}}}, ...] }
//   A mode with no rows returns n:0 -> the same empty state as duration_winrate.
//   ?ui_mock=1 -> /data/ui_mock/champ_benchmarks.json fixture (renders without a
//   populated benchmark file; mirrors build_insights.js).
//
// Discipline mirrors duration_winrate.js: pure ESM, ASCII only, per-mode cache +
// TTL, inflight guard, sig-dedup so an unchanged payload skips the rebuild, no
// DOM writes outside renderChampBenchmarks(), degraded-mode text on error (never
// a raw error string - repo Error-Handling rule).

import { CHAMPS, DDRAGON_FALLBACK_VERSION } from '../lib/items_index.js';
import { escHtml } from '../lib/helpers.js';

const _MOUNT = 'bi-bench-mount';
const _PANE = 'bi-bench';            // S144-U-404 mode tab / tabpanel ids
const _MODES = ['sr', 'aram', 'arena'];
const _CACHE = Object.create(null);     // mode -> response JSON
const _INFLIGHT = Object.create(null);
const _TS = Object.create(null);
const _TTL_MS = 5 * 60 * 1000;
let _sig = '';
let _mode = 'sr';

// Column metric key -> short header label. Order is the column order; it mirrors
// the route's COLUMN_METRICS so the header set always matches the data.
const _COLS = [
  ['cs_at_10', 'CS@10'],
  ['gold_at_10', 'Gold@10'],
  ['gold_at_15', 'Gold@15'],
  ['kill_participation_pct', 'KP%'],
  ['level_at_10', 'Lvl@10'],
];

function _isMock() {
  try { return new URLSearchParams(location.search).get('ui_mock') === '1'; }
  catch (_e) { return false; }
}

// Escape via the shared 5-char helper: the output lands in double-quoted
// title= attributes as well as text, so quotes must be escaped too (CodeQL
// js/incomplete-html-attribute-sanitization). Renders identically for text
// without quotes; quotes now arrive as entities the browser decodes back.
function _esc(s) {
  return escHtml(s);
}

function _url(mode) {
  return _isMock() ? '/data/ui_mock/champ_benchmarks.json'
                   : `/api/champ-benchmarks?mode=${encodeURIComponent(mode)}`;
}

function _ddragonVersion() {
  return (CHAMPS && CHAMPS.version) || DDRAGON_FALLBACK_VERSION;
}

// Champ icon by slug, local DDragon mirror first then official CDN, then hide -
// copied onerror chain from build_insights.js _champImgTag. The benchmark rows
// already key on a DDragon champion id (e.g. "Vayne"), which IS the png slug, so
// no byId lookup is needed here (unlike build_insights, which starts from a
// numeric id). CHAMPS supplies the DDragon version for the mirror path.
function _champImgTag(champ) {
  const slug = String(champ || '');
  if (!slug) return '';
  const ver = _ddragonVersion();
  const localUrl = `/data/ddragon/${ver}/img/champion/${slug}.png`;
  const cdnUrl = `https://ddragon.leagueoflegends.com/cdn/${ver}/img/champion/${slug}.png`;
  const onErr =
    `if(this.dataset.cdn){this.style.display='none';}` +
    `else{this.dataset.cdn='1';this.src='${cdnUrl}';}`;
  return `<img class="cb-champ-icon" src="${localUrl}" alt="" loading="lazy" onerror="${onErr}">`;
}

function _fmt(v) {
  if (v === null || v === undefined) return '-';
  const n = Number(v);
  if (!isFinite(n)) return '-';
  // Whole-ish numbers (gold, level) read better without a trailing .0; sub-unit
  // metrics (CS@10, KP%) keep one decimal.
  return Number.isInteger(n) ? String(n) : n.toFixed(1);
}

// S144-U-397: a cell is spoken in words. The absent "-" is aria-hidden beside
// a visually hidden "not available" (.cb-sr); the painted spread "4-6" is
// aria-hidden beside a hidden "spread 4 to 6" (a bare "4-6" reads "4 minus
// 6"). The route serves a bad p25 / p75 as null beside a good p50, so a
// spread missing a bound paints no range (never "--6") and its tooltip says
// so. Guard: tests/snapshot_panels/test_champ_benchmarks_cell_spoken.py.
function _statCell(stat) {
  if (!stat || stat.p50 === null || stat.p50 === undefined) {
    return (
      `<td class="cb-stat cb-dim"><span aria-hidden="true">-</span>` +
      `<span class="cb-sr">not available</span></td>`
    );
  }
  const p50 = _fmt(stat.p50);
  const p25 = _fmt(stat.p25);
  const p75 = _fmt(stat.p75);
  const nn = stat.n | 0;
  const spread = p25 !== '-' && p75 !== '-';
  const title = spread ? `p25 ${p25} - p75 ${p75}, n=${nn}`
                       : `spread not available, n=${nn}`;
  const range = spread
    ? `<span class="cb-range" aria-hidden="true">${_esc(p25)}-${_esc(p75)}</span>` +
      `<span class="cb-sr">spread ${_esc(p25)} to ${_esc(p75)}</span>`
    : '';
  return (
    `<td class="cb-stat" title="${_esc(title)}">` +
      `<span class="cb-p50">${_esc(p50)}</span>` +
      range +
    `</td>`
  );
}

function _row(r) {
  const stats = (r && r.stats) || {};
  const cells = _COLS.map(([key]) => _statCell(stats[key])).join('');
  return (
    `<tr>` +
      `<td class="cb-c-champ"><span class="cb-champ">${_champImgTag(r.champion)}` +
        `<span class="cb-champ-name">${_esc(r.champion)}</span></span></td>` +
      cells +
      `<td class="cb-games">${r.games | 0}</td>` +
    `</tr>`
  );
}

function _modeBar() {
  const btns = _MODES.map((m) => {
    const on = m === _mode;
    return `<button type="button" class="cb-mode-btn${on ? ' is-active' : ''}" ` +
      `id="${_PANE}-tab-${m}" aria-controls="${_PANE}-panel" ` +
      `tabindex="${on ? 0 : -1}" ` +
      `data-cb-mode="${m}" role="tab" aria-selected="${on}">${m.toUpperCase()}</button>`;
  }).join('');
  return `<div class="cb-modes" role="tablist" aria-label="Mode">${btns}</div>`;
}

// S144-U-404: the chart under the mode tablist is the one tabpanel its tabs
// control, labelled by the selected tab (the tabs share it: a mode swaps the
// panel's content, it does not show another panel).
function _panel(inner) {
  return `<div id="${_PANE}-panel" role="tabpanel" ` +
    `aria-labelledby="${_PANE}-tab-${_mode}">${inner}</div>`;
}

function _html(data) {
  const rows = (data && data.rows) || [];
  const n = (data && data.n) ? data.n : 0;
  if (!n) {
    return _modeBar() +
      _panel(`<div class="cb-empty">No ${_esc(_mode.toUpperCase())} ` +
      `benchmark data yet.</div>`);
  }
  const head = _COLS.map(([, label]) =>
    `<th class="cb-h-stat">${_esc(label)}</th>`).join('');
  const body = rows.map(_row).join('');
  const minG = (data && data.min_games) || 3;
  return (
    _modeBar() +
    _panel(
    `<div class="cb-table-wrap"><table class="cb-table">` +
      `<thead><tr>` +
        `<th class="cb-h-champ">Champion</th>` +
        head +
        `<th class="cb-h-games">Games</th>` +
      `</tr></thead>` +
      `<tbody>${body}</tbody>` +
    `</table></div>` +
    `<div class="cb-caption">Your own per-champion ` +
    `${_esc(_mode.toUpperCase())} baselines (median, with the p25-p75 spread). ` +
    `Descriptive personal-corpus - your own stat distribution, not a meta ` +
    `winrate. Each cell pairs with its Games sample; champions under ${minG} ` +
    `games are hidden (too thin to trust).</div>`)
  );
}

function _wireModes(mount) {
  const bar = mount.querySelector('.cb-modes');
  if (!bar || bar._wired) return;
  bar._wired = true;
  bar.addEventListener('click', (e) => {
    const btn = e.target && e.target.closest ? e.target.closest('.cb-mode-btn') : null;
    if (!btn) return;
    const m = btn.getAttribute('data-cb-mode');
    if (m && m !== _mode) { _mode = m; _sig = ''; renderChampBenchmarks(); }
  });
  bar.addEventListener('keydown', _onModeKeydown);
}

// S144-U-404: the arrow-key half of the mode tablist's roving tabindex, the
// S144-U-403 pattern (WAI-ARIA APG tabs, horizontal, MANUAL activation):
// Left / Right move focus with wrap, Home / End jump to the ends, Enter or
// Space (the native button click) selects. Not automatic, because selecting
// a mode fetches its route. Modified keys and Up / Down go to the browser.
function _onModeKeydown(e) {
  const tabs = Array.from(e.currentTarget.querySelectorAll('.cb-mode-btn'));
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
  for (const a of ['data-cb-mode']) {
    const v = ae.getAttribute(a);
    if (v !== null) return `[${a}="${v}"]`;
  }
  return '';
}

function _swap(mount, html) {
  const sel = _focusSel(mount);
  mount.innerHTML = html;
  _wireModes(mount);
  const el = sel ? mount.querySelector(sel) : null;
  if (el) el.focus({ preventScroll: true });
}

function _paint(data) {
  const mount = document.getElementById(_MOUNT);
  if (!mount) return;
  const sig = _mode + '|' + JSON.stringify(data && data.rows) + '|' + (data && data.n);
  if (sig === _sig) return;
  _sig = sig;
  _swap(mount, _html(data));
}

function _degraded() {
  const mount = document.getElementById(_MOUNT);
  if (mount) {
    _swap(mount, _modeBar() +
      _panel(`<div class="cb-empty">Benchmark stats unavailable.</div>`));
  }
}

/** Render the Benchmarks tab. Idempotent - safe on every tab activation. */
export function renderChampBenchmarks() {
  const mount = document.getElementById(_MOUNT);
  if (!mount) return;
  const mode = _mode;
  const now = Date.now();
  const cached = _CACHE[mode];
  if (cached && _TS[mode] && (now - _TS[mode]) < _TTL_MS) { _paint(cached); return; }
  if (_INFLIGHT[mode]) return;
  _INFLIGHT[mode] = true;
  fetch(_url(mode), { headers: { 'Accept': 'application/json' } })
    .then((r) => (r.ok ? r.json() : Promise.reject(r.status)))
    .then((data) => {
      if (!data || data.ok === false) { _degraded(); return; }
      _CACHE[mode] = data; _TS[mode] = Date.now();
      if (_mode === mode) _paint(data);
    })
    .catch(() => { _degraded(); })
    .finally(() => { _INFLIGHT[mode] = false; });
}

// Test seam (web/js/panels/codeql_js_hardening.test.mjs).
export const __test = { _esc, _statCell };
