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
//   ?ui_mock=1 -> /data/ui_mock/champ_benchmarks.json for SR and
//   champ_benchmarks_<mode>.json for ARAM / ARENA, each the route's measured
//   payload for that mode (S144-U-570).
//
// Discipline mirrors duration_winrate.js: pure ESM, ASCII only, per-mode cache +
// TTL, inflight guard, sig-dedup so an unchanged payload skips the rebuild, no
// DOM writes outside renderChampBenchmarks(), degraded-mode text on error (never
// a raw error string - repo Error-Handling rule).

import { CHAMPS, DDRAGON_FALLBACK_VERSION, champDisplayName } from '../lib/items_index.js';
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

// Column metric key -> short header label -> whole. Order is the column order;
// it mirrors the route's COLUMN_METRICS so the header set always matches the
// data. S144-U-570: a gold median or quartile arrives fractional (7200.5, the
// median of an even count; 4250.75, an interpolated quartile) and gold reads
// as whole gold, so the two gold columns round; the rest keep one decimal.
const _COLS = [
  ['cs_at_10', 'CS@10', false],
  ['gold_at_10', 'Gold@10', true],
  ['gold_at_15', 'Gold@15', true],
  ['kill_participation_pct', 'KP%', false],
  ['level_at_10', 'Lvl@10', false],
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

// S144-U-570: under ?ui_mock=1 each mode reads its own measured payload
// (SR keeps champ_benchmarks.json), never SR's rows captioned as ARAM's.
function _url(mode) {
  if (!_isMock()) return `/api/champ-benchmarks?mode=${encodeURIComponent(mode)}`;
  return (mode !== 'sr' && _MODES.includes(mode))
    ? `/data/ui_mock/champ_benchmarks_${mode}.json`
    : '/data/ui_mock/champ_benchmarks.json';
}

function _ddragonVersion() {
  return (CHAMPS && CHAMPS.version) || DDRAGON_FALLBACK_VERSION;
}

// Champ icon by slug, local DDragon mirror first then official CDN, then hide -
// copied onerror chain from build_insights.js _champImgTag. The benchmark rows
// already key on a DDragon champion id (e.g. "Vayne"), which IS the png slug, so
// no byId lookup is needed here (unlike build_insights, which starts from a
// numeric id). CHAMPS supplies the DDragon version for the mirror path.
// S144-U-421: a plain slug only (build_insights.js _SAFE_SPELL_SLUG), so a
// name holding a quote never breaks out of the src / onerror attributes.
const _SAFE_SLUG = /^[A-Za-z0-9_]+$/;

function _champImgTag(champ) {
  if (typeof champ !== 'string' || !_SAFE_SLUG.test(champ)) return '';
  const slug = champ;
  const ver = _ddragonVersion();
  const localUrl = `/data/ddragon/${ver}/img/champion/${slug}.png`;
  const cdnUrl = `https://ddragon.leagueoflegends.com/cdn/${ver}/img/champion/${slug}.png`;
  const onErr =
    `if(this.dataset.cdn){this.style.display='none';}` +
    `else{this.dataset.cdn='1';this.src='${cdnUrl}';}`;
  return `<img class="cb-champ-icon" src="${localUrl}" alt="" loading="lazy" onerror="${onErr}">`;
}

// S144-U-421: the route's numbers reach the page only through these
// readers (the duration_winrate.js S144-U-417 pattern), never through
// Number() coercion (true read 1, "" read 0) or `| 0` (1e10 wrapped to
// 1410065408). _finite: a finite number or a numeric string, else null (a
// junk string, an object, a JSON 1e400 read as Infinity). _count: a number
// >= 0 rounded down to a whole number, else null.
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

function _games(n) {
  return `${n} game${n === 1 ? '' : 's'}`;
}

const _NA = `<span aria-hidden="true">-</span><span class="cb-sr">not available</span>`;

function _fmt(v, whole) {
  const n = _finite(v);
  if (n === null) return '-';
  // A whole column (gold) rounds to the unit; elsewhere an integral value
  // reads without a trailing .0 and any other keeps one decimal.
  if (whole) return String(Math.round(n));
  return Number.isInteger(n) ? String(n) : n.toFixed(1);
}

// S144-U-397: a cell is spoken in words. The absent "-" is aria-hidden beside
// a visually hidden "not available" (.cb-sr); the painted spread "4-6" is
// aria-hidden beside a hidden "spread 4 to 6" (a bare "4-6" reads "4 minus
// 6"). The route serves a bad p25 / p75 as null beside a good p50, so a
// spread missing a bound paints no range (never "--6") and its tooltip says
// so. Guard: tests/snapshot_panels/test_champ_benchmarks_cell_spoken.py.
// S144-U-421: a median that is not a number is the "not available" cell,
// and a stat n that is not a count leaves the tooltip's n out.
function _statCell(stat, whole) {
  if (!stat || typeof stat !== 'object' || _finite(stat.p50) === null) {
    return `<td class="cb-stat cb-dim">${_NA}</td>`;
  }
  const p50 = _fmt(stat.p50, whole);
  const p25 = _fmt(stat.p25, whole);
  const p75 = _fmt(stat.p75, whole);
  const nn = _count(stat.n);
  const spread = p25 !== '-' && p75 !== '-';
  const nTxt = nn === null ? '' : `, n=${nn}`;
  const title = spread ? `p25 ${p25} - p75 ${p75}${nTxt}`
                       : `spread not available${nTxt}`;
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

// S144-U-421: a champion that is not a non-empty string paints "-" beside
// a hidden "champion not available" (never "[object Object]" or "null"),
// and a games count that is not a count paints the "not available" "-".
// S144-U-570: the row key is a DDragon id ("KSante"); the text a person
// reads is its display name ("K'Sante", champDisplayName, which falls back
// to the id before the index lands); the icon keeps the id.
function _row(r) {
  const stats = (r.stats && typeof r.stats === 'object') ? r.stats : {};
  const cells = _COLS.map(([key, , whole]) => _statCell(stats[key], whole)).join('');
  const champ = (typeof r.champion === 'string' && r.champion) ? r.champion : '';
  const name = champ
    ? _esc(champDisplayName(champ))
    : `<span aria-hidden="true">-</span><span class="cb-sr">champion not available</span>`;
  const games = _count(r.games);
  return (
    `<tr>` +
      `<td class="cb-c-champ"><span class="cb-champ">${_champImgTag(champ)}` +
        `<span class="cb-champ-name">${name}</span></span></td>` +
      cells +
      `<td class="cb-games">${games === null ? _NA : games}</td>` +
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
  // S144-U-421: a rows value that is not a list is no rows, a row that is
  // not an object is skipped, and an unreadable n defers to the rows (a
  // null n no longer hides a full table behind the empty state).
  const raw = data && data.rows;
  const rows = Array.isArray(raw) ? raw.filter((r) => r && typeof r === 'object') : [];
  const n = _count(data && data.n);
  if (n === 0 || !rows.length) {
    return _modeBar() +
      _panel(`<div class="cb-empty">No ${_esc(_mode.toUpperCase())} ` +
      `benchmark data yet.</div>`);
  }
  const head = _COLS.map(([, label]) =>
    `<th class="cb-h-stat">${_esc(label)}</th>`).join('');
  const body = rows.map(_row).join('');
  // dashboard/routes_champ_benchmarks.py MIN_GAMES is the route's default; a
  // real 0 hides no champion, so the "hidden" clause is left out, and the
  // value reaches the caption only as a count, never as payload text.
  const rawMin = _count(data && data.min_games);
  const minG = rawMin === null ? 3 : rawMin;
  const hidden = minG > 0 ? `; champions under ${_games(minG)} ` +
    `are hidden (too thin to trust).` : '.';
  // S144-U-570: the caption says how to read every cell, so it heads the
  // table: under the measured 104 SR rows it sat about 6300 px down, past
  // the fold of every viewport, after the rows it explains.
  return (
    _modeBar() +
    _panel(
    `<div class="cb-caption">Your own per-champion ` +
    `${_esc(_mode.toUpperCase())} baselines (median, with the p25-p75 spread). ` +
    `Descriptive personal-corpus - your own stat distribution, not a meta ` +
    `winrate. Each cell pairs with its Games sample${hidden}</div>` +
    `<div class="cb-table-wrap"><table class="cb-table">` +
      `<thead><tr>` +
        `<th class="cb-h-champ">Champion</th>` +
        head +
        `<th class="cb-h-games">Games</th>` +
      `</tr></thead>` +
      `<tbody>${body}</tbody>` +
    `</table></div>`)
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
  // min_games is painted in the caption, so it keys the repaint too
  // (S144-U-421); n by JSON text, so "5" and 5 are not one signature.
  const sig = _mode + '|' + JSON.stringify(data && data.rows) + '|' +
    JSON.stringify(data && data.n) + '|' + JSON.stringify(data && data.min_games);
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

// S144-U-570: CHAMPS hydrates async (items_index.js, "rc:champs-ready"); a
// table painted before the index landed named its rows by DDragon id. Repaint
// once the index lands - only when the mount already holds content, so the
// event never fetches a tab the user has not opened; _swap carries focus.
document.addEventListener('rc:champs-ready', () => {
  const mount = document.getElementById(_MOUNT);
  if (mount && mount.firstChild) { _sig = ''; renderChampBenchmarks(); }
});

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
