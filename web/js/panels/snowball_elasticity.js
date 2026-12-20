// Snowball-elasticity panel (Build Insights "Snowball" tab). Renders the
// tracked player's win % bucketed by their TEAM gold lead at the 10 min and
// 20 min checkpoints as horizontal bars over the operator's OWN rewind corpus
// - a descriptive personal-corpus lens on how a gold lead (or deficit) at a
// fixed clock converts to a win, NOT a global / Riot / Claude win probability.
// ORUN2 slice 2: pure frontend mirror of the shipped snowball-elasticity
// backend (core/snowball_elasticity.py). SR-only: no mode bar, no champion
// picker (unlike duration_winrate).
//
// Backend wire:
//   GET /api/snowball-elasticity
//   Response: { ok, mode:"sr", min_bucket_n,
//     checkpoints: [{key, target_ms, n, buckets: [
//       {label, lo|null, hi|null, wins, games, winrate|null, winrate_smoothed}
//     ]}, ...] }  (two checkpoints: 10min, 20min; five buckets behind->ahead)
//   A bucket with games < min_bucket_n returns winrate null -> a muted read
//   (the Laplace-smoothed winrate_smoothed is still shown as ~xx% when games
//   > 0, else "-"). ?ui_mock=1 -> /data/ui_mock/snowball_elasticity.json
//   fixture (renders without a populated rewind DB; mirrors build_insights.js).
//
// Elasticity chip: games-weighted mean of the smoothed win% over the two
// ahead buckets minus the two behind buckets. snowball-prone / comeback-prone
// / elastic is a DESCRIPTIVE lean label, never a win-probability claim. Either
// side with fewer games than min_bucket_n (or none) -> no chip.
//
// Discipline mirrors duration_winrate.js: pure ESM, ASCII only, single-slot
// cache + TTL, guarded fetch (S144-U-641), sig-dedup so an unchanged payload
// skips the rebuild, no DOM writes outside renderSnowballElasticity(), degraded-mode
// text on error (never a raw error string - repo Error-Handling rule), and
// _degraded() resets _sig so a matching refetch still repaints.

import { createGuardedFetch } from '../lib/guarded_fetch.js';
const _MOUNT = 'bi-snowball-mount';
const _KEY = 'sr';
const _CACHE = Object.create(null);
// S144-U-641: the fetch runs through the shared guarded GET
// (web/js/lib/guarded_fetch.js). Before, an in-flight flag was cleared only
// when the request answered, and build_insights.js renders this tab only on
// activation: a request that never answered kept the tab blank for the page
// life, a failed answer painted the degraded line and never asked again,
// and a failed refresh swapped a painted chart for the degraded line. Now a
// request settles as failed after 15 s, the key is held off 15 s, then the
// tab asks again on its own, at most 3 times in a row.
const _GUARD = createGuardedFetch();
const _TS = Object.create(null);
const _TTL_MS = 5 * 60 * 1000;
// Elasticity thresholds in winrate percentage points (ahead - behind).
const _SNOWBALL_HI = 20;
const _SNOWBALL_LO = 8;
const _CP_TITLE = { '10min': '10 min', '20min': '20 min' };
const _CP_SPOKEN = { '10min': '10 minutes', '20min': '20 minutes' };
const _BKT_LABEL = {
  behind_big: 'Behind 2.5k+',
  behind: 'Behind',
  even: 'Even',
  ahead: 'Ahead',
  ahead_big: 'Ahead 2.5k+',
};
let _sig = '';

function _isMock() {
  try { return new URLSearchParams(location.search).get('ui_mock') === '1'; }
  catch (_e) { return false; }
}

function _esc(s) {
  return String(s == null ? '' : s)
    .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;');
}

function _url() {
  return _isMock() ? '/data/ui_mock/snowball_elasticity.json'
    : '/api/snowball-elasticity';
}

// S144-U-405: words a screen reader speaks beside a painted mark, never
// painted (.se-sr is a 1px clipped absolute box).
function _sr(text) {
  return `<span class="se-sr">${_esc(text)}</span>`;
}

function _games(g) {
  return `${g} game${g === 1 ? '' : 's'}`;
}

// S144-U-420: the route's numbers reach the page only through these readers,
// never as the payload's own text (the duration_winrate.js S144-U-417
// pattern). _finite: a finite number or a numeric string, else null (a junk
// string, an object, a boolean, a JSON 1e400 read as Infinity). _count: a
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

// S144-T-3019: a win rate is a percent, so one outside 0..100 is unreadable.
function _pct(v) {
  const x = _finite(v);
  return (x !== null && x >= 0 && x <= 100) ? x : null;
}

function _list(v) {
  return Array.isArray(v) ? v : [];
}

// S144-T-3022: a label or key as its own entry in a word table, else as the
// text it is, else empty (an inherited member name like "constructor" is not
// an entry, and an object is not text).
function _word(table, v) {
  if (typeof v !== 'string') return '';
  return Object.hasOwn(table, v) ? table[v] : v;
}

// The gold range a bucket covers, read from its own bounds (lo inclusive,
// hi exclusive, null = open-ended; core/snowball_elasticity.py
// DEFAULT_BUCKETS). null when the bounds do not make a range, so the
// painted label is spoken as is.
function _rangeWords(b) {
  const num = (v) => (typeof v === 'number' && Number.isFinite(v));
  const lo = b && b.lo;
  const hi = b && b.hi;
  const loN = num(lo);
  const hiN = num(hi);
  if (!loN && lo !== null) return null;
  if (!hiN && hi !== null) return null;
  if (!loN && hiN) return hi <= 0 ? `behind by more than ${-hi} gold` : null;
  if (loN && !hiN) return lo >= 0 ? `ahead by ${lo} gold or more` : null;
  if (!loN || lo >= hi) return null;
  if (lo < 0 && hi > 0 && lo === -hi) return `within ${hi} gold`;
  if (lo >= 0) return `ahead by ${lo} to ${hi} gold`;
  if (hi <= 0) return `behind by ${-hi} to ${-lo} gold`;
  return null;
}

function _barRow(b) {
  // S144-U-420: a raw winrate that is not a number reads as the route's
  // null (the smoothed "~xx%"); a smoothed one that is not a number is
  // "-" / "not available"; a games count that is not one paints "n=-",
  // never "n=0" or "n=-3". The bar falls back to a readable raw winrate
  // when the smoothed one is junk, so it never gets "width:NaN%".
  const raw = _pct(b && b.winrate);
  const sm = _pct(b && b.winrate_smoothed);
  const g = _count(b && b.games);
  const hasSm = sm !== null;
  const bar = hasSm ? sm : raw;
  const pct = bar !== null ? bar : 0;
  let cls;
  let val;
  let said;
  if (raw !== null) {
    cls = (raw >= 50) ? 'se-good' : 'se-bad';
    val = `${raw.toFixed(1)}%`;
    said = val;
  } else if (hasSm && g !== 0) {
    cls = 'se-dim';
    val = `~${Math.round(sm)}%`;
    said = `about ${Math.round(sm)}%`;
  } else {
    cls = 'se-dim';
    val = '-';
    said = 'not available';
  }
  const label = _word(_BKT_LABEL, b && b.label);
  // S144-U-405: the label ("Behind 2.5k+"), the value ("41.4%", "~40%",
  // "-") and its "n=<games>" stay painted but aria-hidden. The label's
  // gold range and ONE run for the value and count are spoken instead
  // ("41.4%, 133 games"): one run, because Chromium reads an absolute
  // box as a block and pads a split value with spaces.
  const words = _rangeWords(b);
  const lab = words
    ? `<span aria-hidden="true">${_esc(label)}</span>${_sr(words)}`
    : _esc(label);
  return (
    `<div class="se-row" role="listitem">` +
      `<div class="se-label">${lab}</div>` +
      `<div class="se-track" aria-hidden="true"><div class="se-fill ${cls}" style="width:${pct}%"></div></div>` +
      `<div class="se-val ${cls}"><span aria-hidden="true">${val}</span>` +
        `<span class="se-n" aria-hidden="true">n=${g === null ? '-' : g}</span>` +
        `${_sr(`${said}, ${g === null ? 'game count not available' : _games(g)}`)}</div>` +
    `</div>`
  );
}

// Games-weighted smoothed win% over a set of bucket labels; null when no
// games land in any of them (so the chip is suppressed rather than divide
// by zero).
function _weightedMean(buckets, labels) {
  const want = new Set(labels);
  let w = 0;
  let s = 0;
  // Only rows with a readable smoothed winrate and games count lean the
  // chip: a junk value averaged in made the lean NaN, read as "elastic"
  // (S144-U-420).
  _list(buckets).forEach((b) => {
    if (!b || !want.has(b.label)) return;
    const g = _count(b.games);
    const sm = _pct(b.winrate_smoothed);
    if (g !== null && g > 0 && sm !== null) {
      w += g;
      s += g * sm;
    }
  });
  return w > 0 ? { mean: s / w, games: w } : { mean: null, games: 0 };
}

// Ahead-bucket smoothed win% minus behind-bucket smoothed win%. Returns a
// {label, cls} chip descriptor or null (no chip) when either side is thin.
// S144-T-3017: a side needs minN games (at least one) before it leans the
// chip. One game each way read "snowball-prone, you win far more of the games
// you lead" while the caption calls a bucket that small too thin to trust.
function _elasticity(buckets, minN) {
  const ahead = _weightedMean(buckets, ['ahead', 'ahead_big']);
  const behind = _weightedMean(buckets, ['behind_big', 'behind']);
  const need = Math.max(1, minN);
  if (ahead.games < need || behind.games < need) return null;
  const spread = ahead.mean - behind.mean;
  if (spread >= _SNOWBALL_HI) {
    return { label: 'snowball-prone', cls: 'se-good',
      means: 'you win far more of the games you lead than the games you trail' };
  }
  // S144-T-3018: a clear lean the other way is not "nearly as often".
  if (spread <= -_SNOWBALL_LO) {
    return { label: 'comeback-prone', cls: 'se-dim',
      means: 'you win more of the games you trail than the games you lead' };
  }
  if (spread <= _SNOWBALL_LO) {
    return { label: 'comeback-prone', cls: 'se-dim',
      means: 'you win the games you trail nearly as often as the games you lead' };
  }
  return { label: 'elastic', cls: 'se-dim',
    means: 'you win more of the games you lead than the games you trail, ' +
      'and a deficit stays winnable' };
}

// S144-U-405: the painted word alone reached the tree as a bare
// "snowball-prone" with its meaning only in title=. It stays painted,
// aria-hidden, beside ONE hidden run that names the chip and says what
// the word means; the title stays for the mouse.
function _chip(buckets, minN) {
  const e = _elasticity(buckets, minN);
  if (!e) return '';
  return `<span class="se-chip ${e.cls}" title="gold-lead elasticity: ` +
    `ahead-bucket win% minus behind-bucket win% (smoothed) - a descriptive ` +
    `lean, not a win probability"><span aria-hidden="true">${e.label}</span>` +
    `${_sr(`Gold lead elasticity: ${e.label}, ${e.means}`)}</span>`;
}

function _checkpointBlock(cp, minN) {
  const title = _word(_CP_TITLE, cp && cp.key);
  const spoken = _word(_CP_SPOKEN, cp && cp.key);
  // An unreadable n drops the head's count instead of painting "n=0".
  const n = _count(cp && cp.n);
  const buckets = _list(cp && cp.buckets);
  const rows = buckets.map(_barRow).join('');
  return (
    `<div class="se-cp">` +
      `<div class="se-cp-head">` +
        `<div class="se-cp-title">${_esc(title)}</div>` +
        `${_chip(buckets, minN)}` +
        (n === null ? '' :
          `<span class="se-n"><span aria-hidden="true">n=${n}</span>` +
          `${_sr(_games(n))}</span>`) +
      `</div>` +
      `<div class="se-chart" role="list" ` +
        `aria-label="Win % by team gold lead at ${_esc(spoken)}">${rows}</div>` +
    `</div>`
  );
}

function _html(data) {
  const checkpoints = _list(data && data.checkpoints);
  // A checkpoint counts as having games from its n, or (n unreadable) from
  // any bucket's games, so an unreadable n never hides a populated chart.
  const anyGames = checkpoints.some((cp) => {
    const n = _count(cp && cp.n);
    if (n !== null) return n > 0;
    return _list(cp && cp.buckets).some((b) => (_count(b && b.games) || 0) > 0);
  });
  if (checkpoints.length === 0 || !anyGames) {
    return `<div class="se-empty">Not enough SR games tracked yet.</div>`;
  }
  // core/snowball_elasticity.py MIN_BUCKET_N is the route's default; a real
  // 0 makes no bucket too thin, so the thin-bucket sentence is left out
  // (S144-U-420, the duration_winrate.js U-419 pattern).
  const rawMin = _count(data && data.min_bucket_n);
  const minN = rawMin === null ? 5 : rawMin;
  const empty = `bucket shows <span aria-hidden="true">"-".</span>` +
    `${_sr('not available.')} `;
  const thin = minN > 0
    ? `Buckets under ${_games(minN)} are too ` +
      `thin to trust: their win % is shrunk (Laplace) and shown as ` +
      `<span aria-hidden="true">~xx%;</span>${_sr('about xx%;')} an empty ` +
      empty
    : `An empty ${empty}`;
  const blocks = checkpoints.map((cp) => _checkpointBlock(cp, minN)).join('');
  return (
    blocks +
    `<div class="se-caption">Win % bucketed by your TEAM gold lead at 10 ` +
    `and 20 min over your own SR games. ${thin}` +
    `The snowball chip is the ahead-vs-behind lean (ahead-bucket ` +
    `win% minus behind-bucket win%) - a descriptive read of how your leads ` +
    `convert, not a win probability.</div>`
  );
}

function _paint(data) {
  const mount = document.getElementById(_MOUNT);
  if (!mount) return;
  // min_bucket_n is painted in the caption, so it keys the repaint too.
  const sig = JSON.stringify(data && data.checkpoints) + '|' +
    JSON.stringify(data && data.min_bucket_n);
  if (sig === _sig) return;
  _sig = sig;
  mount.innerHTML = _html(data);
}

function _degraded() {
  const mount = document.getElementById(_MOUNT);
  if (mount) {
    // Reset the sig: otherwise a refetch after a transient failure whose
    // payload matches the pre-failure sig early-returns in _paint and the
    // degraded text stays stuck on screen.
    _sig = '';
    mount.innerHTML = `<div class="se-empty">Snowball stats unavailable.</div>`;
  }
}

/** Render the Snowball tab. Idempotent - safe on every tab activation. */
export function renderSnowballElasticity() {
  const mount = document.getElementById(_MOUNT);
  if (!mount) return;
  const key = _KEY;
  const now = Date.now();
  const cached = _CACHE[key];
  // A stale answer still paints (the sig skips an unchanged rebuild) while
  // its refresh is out.
  if (cached) _paint(cached);
  // S144-T-3021: an answer stamped in the future (the wall clock stepped
  // back) is stale, not fresh until the clock catches up.
  const age = now - _TS[key];
  if (cached && age >= 0 && age < _TTL_MS) return;
  _GUARD.get(key, _url(),
    // S144-T-3020: only ok: true is an answer. A body without it was kept
    // for 5 minutes and read "Not enough SR games tracked yet."
    (data) => data.ok === true,
    (data) => {
      _CACHE[key] = data; _TS[key] = Date.now();
      // A painter error degrades the tab, as the old fetch catch did.
      try { _paint(data); } catch (_e) { _degraded(); }
    },
    _retry,
    () => {
      // A key with an answer keeps it: a 5 min old personal-corpus chart
      // beats the "unavailable" line.
      if (_CACHE[key]) _paint(_CACHE[key]);
      else _degraded();
    });
}

// The back-off's nudge: re-render only a tab that already holds content,
// so a retry never fetches a tab the user has not opened.
function _retry() {
  const mount = document.getElementById(_MOUNT);
  if (mount && mount.firstChild) renderSnowballElasticity();
}
