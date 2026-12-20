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
//   Only a body with ok: true that names no other mode than the one asked for
//   is an answer (S144-T-3031, S144-T-3033).
//
// Discipline mirrors duration_winrate.js: pure ESM, ASCII only, per-mode cache +
// TTL, guarded fetch (S144-U-636), sig-dedup so an unchanged payload skips the rebuild, no
// DOM writes outside renderChampBenchmarks(), degraded-mode text on error (never
// a raw error string - repo Error-Handling rule).

import { CHAMPS, DDRAGON_FALLBACK_VERSION, champDisplayName, _resolveChampId } from '../lib/items_index.js';
import { escHtml } from '../lib/helpers.js';
import { createGuardedFetch } from '../lib/guarded_fetch.js';

const _MOUNT = 'bi-bench-mount';
const _PANE = 'bi-bench';            // S144-U-404 mode tab / tabpanel ids
const _MODES = ['sr', 'aram', 'arena'];
const _CACHE = Object.create(null);     // mode -> response JSON
// S144-U-636: the fetch runs through the shared guarded GET
// (web/js/lib/guarded_fetch.js), keyed by mode. Before, a per-mode in-flight
// flag was cleared only when the request answered, and build_insights.js
// renders this tab only on activation or a mode press: a request that never
// answered kept its mode blank for the page life, a failed answer painted
// the degraded line and never asked again, and a failed answer for a mode
// the operator had already left painted over the mode on screen. Now a
// request settles as failed after 15 s, the mode is held off 15 s, then the
// tab asks again on its own, at most 3 times in a row.
const _GUARD = createGuardedFetch();
// S144-U-692: a mode whose last ask failed and has not answered since, so a
// press inside its back-off paints "unavailable", not a loading line.
const _FAILED = Object.create(null);
const _TS = Object.create(null);
const _TTL_MS = 5 * 60 * 1000;
let _sig = '';
let _mode = 'sr';

// Column metric key -> short header label -> whole. Order is the column order;
// it mirrors the route's COLUMN_METRICS so the header set always matches the
// data. S144-U-570: a gold median or quartile arrives fractional (7200.5, the
// median of an even count; 4250.75, an interpolated quartile) and gold reads
// as whole gold, so the two gold columns round; the rest keep one decimal.
// S144-T-3034: the last entry is the most a value can be (KP is a percent).
const _COLS = [
  ['cs_at_10', 'CS@10', false, Infinity],
  ['gold_at_10', 'Gold@10', true, Infinity],
  ['gold_at_15', 'Gold@15', true, Infinity],
  ['kill_participation_pct', 'KP%', false, 100],
  ['level_at_10', 'Lvl@10', false, Infinity],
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

// s185 C31a (CodeQL js/xss-through-dom #111): a mode reaches _mode only as
// one of the _MODES constants, never as the clicked button's attribute text,
// so no DOM text is ever re-read into the HTML string below.
function _pickMode(v) {
  for (const m of _MODES) if (m === v) return m;
  return null;
}

// s185 C31a: CHAMPS.version is network data (DDragon versions / the local
// mirror's index), so it reaches an image URL only as a dotted version.
const _SAFE_VER = /^[0-9]{1,4}\.[0-9]{1,4}\.[0-9]{1,4}$/;

function _ddragonVersion() {
  const v = CHAMPS && CHAMPS.version;
  return (typeof v === 'string' && _SAFE_VER.test(v)) ? v : DDRAGON_FALLBACK_VERSION;
}

// Champ icon by slug, local DDragon mirror first then official CDN, then hide
// (the build_insights.js _champImgTag chain). The benchmark rows already key
// on a DDragon champion id (e.g. "Vayne"), which IS the png slug, so no byId
// lookup is needed here. CHAMPS supplies the DDragon version for the path.
// S144-U-421: a plain slug only (build_insights.js _SAFE_SPELL_SLUG).
// s185 C31a: no inline onerror handler: the mount's capture-phase 'error'
// listener (_onImgError) swaps to the CDN, and every URL passes the
// _safeImgUrl allow-list (scheme + the exact DDragon path shape).
const _SAFE_SLUG = /^[A-Za-z0-9_]+$/;
const _LOCAL_IMG = /^\/data\/ddragon\/([0-9]{1,4}\.[0-9]{1,4}\.[0-9]{1,4})\/img\/champion\/([A-Za-z0-9_]+)\.png$/;
const _CDN_IMG = /^https:\/\/ddragon\.leagueoflegends\.com\/cdn\/[0-9]{1,4}\.[0-9]{1,4}\.[0-9]{1,4}\/img\/champion\/[A-Za-z0-9_]+\.png$/;

function _safeImgUrl(u) {
  return typeof u === 'string' && (_LOCAL_IMG.test(u) || _CDN_IMG.test(u));
}

function _cdnFor(localUrl) {
  const m = typeof localUrl === 'string' ? _LOCAL_IMG.exec(localUrl) : null;
  if (!m) return '';
  const u = `https://ddragon.leagueoflegends.com/cdn/${m[1]}/img/champion/${m[2]}.png`;
  return _safeImgUrl(u) ? u : '';
}

function _champImgTag(champ) {
  if (typeof champ !== 'string' || !_SAFE_SLUG.test(champ)) return '';
  const localUrl = `/data/ddragon/${_ddragonVersion()}/img/champion/${champ}.png`;
  if (!_safeImgUrl(localUrl)) return '';
  return `<img class="cb-champ-icon" src="${_esc(localUrl)}" alt="" loading="lazy">`;
}

// First failure: the official CDN twin of the mirror path; second failure
// (or a src that is not an allow-listed mirror path): hide the icon.
function _onImgError(e) {
  const img = e && e.target;
  if (!img || img.tagName !== 'IMG' || !img.classList ||
      !img.classList.contains('cb-champ-icon')) return;
  const cdn = img.dataset.cdn ? '' : _cdnFor(img.getAttribute('src'));
  if (cdn) { img.dataset.cdn = '1'; img.src = cdn; }
  else img.style.display = 'none';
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

// S144-T-3034: every column counts something, so a value below 0 or past the
// column's own ceiling is unreadable, not a stat.
function _stat(v, max) {
  const x = _finite(v);
  return (x !== null && x >= 0 && x <= max) ? x : null;
}

function _games(n) {
  return `${n} game${n === 1 ? '' : 's'}`;
}

const _NA = `<span aria-hidden="true">-</span><span class="cb-sr">not available</span>`;

function _fmt(n, whole) {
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
// S144-T-3034: a spread that runs backwards (p25 over p75) is no spread.
function _statCell(stat, whole, max = Infinity) {
  const mid = (stat && typeof stat === 'object') ? _stat(stat.p50, max) : null;
  if (mid === null) return `<td class="cb-stat cb-dim">${_NA}</td>`;
  const lo = _stat(stat.p25, max);
  const hi = _stat(stat.p75, max);
  const spread = lo !== null && hi !== null && lo <= hi;
  const p50 = _fmt(mid, whole);
  const p25 = spread ? _fmt(lo, whole) : '';
  const p75 = spread ? _fmt(hi, whole) : '';
  const nn = _count(stat.n);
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
// S144-U-624: the key is the store's Match-V5 championName, which is the
// DDragon id for every champion but one: "FiddleSticks" (id
// "Fiddlesticks"), whose name missed nameById and whose icon asked a file
// only a case-insensitive file system answers. The key resolves through
// the champion index (byName holds every id lowercased, so an id resolves
// to itself) and stays as it is when it does not resolve. Only a text
// answer counts: byName is a parsed JSON object, so a key such as
// "constructor" reads an Object.prototype member, never an id.
function _champId(raw) {
  if (!raw) return '';
  const hit = _resolveChampId(raw);
  return (typeof hit === 'string' && hit) ? hit : raw;
}

function _row(r) {
  const stats = (r.stats && typeof r.stats === 'object') ? r.stats : {};
  const cells = _COLS.map(([key, , whole, max]) =>
    _statCell(stats[key], whole, max)).join('');
  const champ = _champId((typeof r.champion === 'string' && r.champion) ? r.champion : '');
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
      `id="${_PANE}-tab-${_esc(m)}" aria-controls="${_PANE}-panel" ` +
      `tabindex="${on ? 0 : -1}" ` +
      `data-cb-mode="${_esc(m)}" role="tab" aria-selected="${on}">${_esc(m.toUpperCase())}</button>`;
  }).join('');
  return `<div class="cb-modes" role="tablist" aria-label="Mode">${btns}</div>`;
}

// S144-U-404: the chart under the mode tablist is the one tabpanel its tabs
// control, labelled by the selected tab (the tabs share it: a mode swaps the
// panel's content, it does not show another panel).
// S144-U-692: a panel whose answer is still out says so (aria-busy).
function _panel(inner, busy) {
  return `<div id="${_PANE}-panel" role="tabpanel" ` +
    `aria-labelledby="${_PANE}-tab-${_esc(_mode)}"` +
    `${busy ? ' aria-busy="true"' : ''}>${inner}</div>`;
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
    const m = _pickMode(btn.getAttribute('data-cb-mode'));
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
// and focus its rebuilt twin after the swap. s185 C31a: the selector is
// built only from an allow-listed mode constant, never the attribute text.
function _focusSel(mount) {
  const ae = document.activeElement;
  if (!ae || ae === mount || !mount.contains(ae)) return '';
  const m = _pickMode(ae.getAttribute('data-cb-mode'));
  return m ? `[data-cb-mode="${m}"]` : '';
}

function _swap(mount, html) {
  const sel = _focusSel(mount);
  mount.innerHTML = html;
  if (!mount._cbImgWired) {
    // 'error' does not bubble: listen in the capture phase, once per mount.
    mount._cbImgWired = true;
    mount.addEventListener('error', _onImgError, true);
  }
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
    // S144-U-636: the degraded line is not a table, so the next good
    // answer must repaint even when its rows equal the last ones painted.
    _sig = '';
    _swap(mount, _modeBar() +
      _panel(`<div class="cb-empty">Benchmark stats unavailable.</div>`));
  }
}

// S144-U-692: a mode with no answer yet paints its own mode bar (its button
// selected) over a loading line while its request is out. Before, it painted
// nothing, so a pressed mode kept the LEFT mode's table under the LEFT
// mode's selected button for up to 15 s, and a first open was a blank mount.
// The signature is the loading line's own, so a repeat render (a champion
// index landing) skips the rebuild and the answer always replaces it.
function _loading() {
  const mount = document.getElementById(_MOUNT);
  if (!mount) return;
  const sig = 'loading|' + _mode;
  if (sig === _sig) return;
  _sig = sig;
  _swap(mount, _modeBar() +
    _panel(`<div class="cb-loading">Loading ${_esc(_mode.toUpperCase())} ` +
      `benchmarks...</div>`, true));
}

// S144-U-570: CHAMPS hydrates async (items_index.js, "rc:champs-ready"); a
// table painted before the index landed named its rows by DDragon id. Repaint
// once the index lands - only when the mount already holds content, so the
// event never fetches a tab the user has not opened; _swap carries focus.
document.addEventListener('rc:champs-ready', () => {
  const mount = document.getElementById(_MOUNT);
  if (mount && mount.firstChild) { _sig = ''; renderChampBenchmarks(); }
});

// S144-T-3033: the route echoes the mode it computed for. A body naming
// another mode than its request asked for is a failed answer, asked again;
// before, its rows were captioned as the asked-for mode's and kept for 5
// minutes. A body that names no mode is taken as is.
function _forRequest(data, mode) {
  return !Object.prototype.hasOwnProperty.call(data, 'mode') ||
    data.mode === mode;
}

/** Render the Benchmarks tab. Idempotent - safe on every tab activation. */
export function renderChampBenchmarks() {
  const mount = document.getElementById(_MOUNT);
  if (!mount) return;
  const mode = _mode;
  const now = Date.now();
  const cached = _CACHE[mode];
  // A stale answer still paints (the sig skips an unchanged rebuild) while
  // the refresh is out, so a mode pressed back to never shows the mode it
  // left under its own selected button.
  if (cached) _paint(cached);
  // S144-T-3032: an answer stamped in the future (the wall clock stepped
  // back) is stale, not fresh until the clock catches up.
  const age = now - _TS[mode];
  if (cached && age >= 0 && age < _TTL_MS) return;
  // S144-U-692: the failed mark is restored when no ask starts (in flight,
  // or held off after a failure); a started ask clears it, and its own
  // failure sets it again.
  const wasFailed = !!_FAILED[mode];
  _FAILED[mode] = false;
  const started = _GUARD.get(mode, _url(mode),
    // S144-T-3031: only ok: true is an answer. A body without it was kept
    // for 5 minutes and read "No SR benchmark data yet."
    (data) => data.ok === true && _forRequest(data, mode),
    (data) => {
      _FAILED[mode] = false;
      _CACHE[mode] = data; _TS[mode] = Date.now();
      // A painter error degrades the tab, as the old fetch catch did.
      if (_mode === mode) {
        try { _paint(data); } catch (_e) { _degraded(); }
      }
    },
    _retry,
    () => {
      _FAILED[mode] = true;
      // Only the mode on screen says it failed, and a mode with an
      // answer keeps it: a 5 min old personal-corpus table beats the
      // "unavailable" line.
      if (_mode !== mode) return;
      if (_CACHE[mode]) _paint(_CACHE[mode]);
      else _degraded();
    });
  if (!started) _FAILED[mode] = wasFailed;
  // S144-U-692: a mode with no answer paints now, not when (if) one lands:
  // "unavailable" while its failure is held off, else the loading line.
  if (cached || _mode !== mode) return;
  if (_FAILED[mode]) _degraded();
  else _loading();
}

// The back-off's nudge: re-render only a tab that already holds content,
// so a retry never fetches a tab the user has not opened.
function _retry() {
  const mount = document.getElementById(_MOUNT);
  if (mount && mount.firstChild) renderChampBenchmarks();
}

// Test seam (web/js/panels/codeql_js_hardening.test.mjs).
export const __test = {
  _esc, _statCell, _row, _html, _pickMode, _champImgTag, _safeImgUrl, _cdnFor,
  _onImgError, _focusSel,
  _setMode: (v) => { const m = _pickMode(v); if (m) _mode = m; return _mode; },
};
