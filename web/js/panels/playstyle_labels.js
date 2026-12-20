// Playstyle-labels card (Session view). Renders core.playstyle_labels'
// deterministic per-champion playstyle fingerprint over the operator's OWN
// rewind corpus: for each champion with enough games, a set of SELF-RELATIVE
// verdict labels (dies more/less than your own norm, kill-focused,
// team-involved, consistent / coinflip) alongside the honest WR. Computed
// entirely over the operator's own games (no global / Riot / Claude
// dependency) - an observation, not causal advice; the Haiku-to-ZERO north
// star.
//
// Backend wire:
//   GET /api/playstyle-labels[?queue=<id,..>][&min_games=N]
//   Response: { ok, n, overall_wr, baseline:{kills,deaths,assists,kp,kda_ratio},
//     champions:[{champion_id, champion_name, games, wins, wr, kda_cv,
//       labels:[{tag, verdict, basis, value}, ...]}, ...] }
//
// Only champions that earned at least one label surface (the interesting
// ones); the card caps the list and notes the cap. Champions with no labels
// are your baseline-normal picks and are omitted to keep the card glanceable.
//
// Discipline mirrors session_hygiene.js / duration_winrate.js: pure ESM, ASCII
// only, single cache + TTL, inflight guard, sig-dedup, no DOM writes outside
// renderPlaystyleLabels(), degraded text on error.

import { escHtml } from '../lib/helpers.js';
import { createGuardedFetch } from '../lib/guarded_fetch.js';

const _MOUNT = 'playstyle-labels-card';
const _TTL_MS = 5 * 60 * 1000;
const _MAX_ROWS = 12;   // keep the card glanceable; note when truncated
let _cache = null;
let _ts = 0;
const _GUARD = createGuardedFetch();
let _sig = '';

// Verdict tags -> a good/bad/neutral lean for the chip color. These are
// self-relative observations, so "kill-focused" is not intrinsically good;
// the coloring only flags the direction relative to the player's own norm.
const _TAG_TONE = {
  'death-averse': 'pl-good',
  'death-prone': 'pl-bad',
  'kill-focused': 'pl-good',
  'low-kill': 'pl-dim',
  'team-involved': 'pl-good',
  'solo-leaning': 'pl-dim',
  'consistent': 'pl-good',
  'high-variance': 'pl-bad',
};

// Escape via the shared 5-char helper: the output lands in double-quoted
// title= attributes as well as text, so quotes must be escaped too (CodeQL
// js/incomplete-html-attribute-sanitization).
function _esc(s) {
  return escHtml(s);
}

// S144-U-423: one reader per payload value (the patch_impact.js U-422
// pattern), so a value that is not a number or not text paints no NaN, no
// "[object Object]", no false 0 / 1 (Number("") / Number(true)) and no
// count wrapped by "| 0" (1e10 read 1410065408).
// _finite: a finite number or a numeric string, else null. _count: a number
// >= 0, rounded down, else null. _text: a non-empty string, else null.
// _list: an array, else empty (a string or an object has no rows).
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

function _text(v) {
  return (typeof v === 'string' && v.trim() !== '') ? v : null;
}

function _list(v) {
  return Array.isArray(v) ? v : [];
}

function _isRow(r) {
  return !!r && typeof r === 'object' && !Array.isArray(r);
}

function _plural(n, word) {
  return `${n} ${word}${n === 1 ? '' : 's'}`;
}

// The tone table is read by OWN key only: a tag "constructor" or
// "toString" used to find the prototype's function and write its source
// into the chip's class= (S144-U-423).
function _tagTone(tag) {
  const t = String(tag || '');
  return Object.prototype.hasOwnProperty.call(_TAG_TONE, t)
    ? _TAG_TONE[t] : 'pl-dim';
}

// The route's wr is a fraction 0..1 (core.playstyle_labels rounds
// wins / games); anything else is not a win rate and reads null, so it is
// the dim "-", never a "bad" 0% (Number("") is 0) or a "good" 100%
// (Number(true) is 1).
function _wr(v) {
  const w = _finite(v);
  return (w !== null && w >= 0 && w <= 1) ? w : null;
}

function _wrClass(wr) {
  const w = _wr(wr);
  if (w === null) return 'pl-dim';
  return w >= 0.5 ? 'pl-good' : 'pl-bad';
}

// The labels that carry a word to paint: object rows with a text tag.
function _labels(c) {
  return _list(c.labels).filter((l) => _isRow(l) && _text(l.tag));
}

// The painted name: the champion name, else the id (text or a finite
// number), else "-".
function _who(c) {
  if (_text(c.champion_name)) return c.champion_name;
  if (_text(c.champion_id)) return c.champion_id;
  const id = _finite(c.champion_id);
  return (typeof c.champion_id === 'number' && id !== null) ? String(id) : '-';
}

function _labelChip(l) {
  const tag = _esc(l.tag);
  const verdict = _text(l.verdict);
  const tip = verdict ? ` title="${_esc(verdict)}"` : '';
  return `<span class="pl-chip ${_tagTone(l.tag)}"${tip}>${tag}</span>`;
}

function _champRow(c) {
  const chips = _labels(c).map(_labelChip).join('');
  const w = _wr(c.wr);
  const wr = w !== null ? `${(w * 100).toFixed(0)}%` : '-';
  const games = _count(c.games);
  return (
    `<div class="pl-row">` +
      `<div class="pl-champ">${_esc(_who(c))}` +
        `<span class="pl-games">${games !== null ? `${games}g` : '-'}</span></div>` +
      `<div class="pl-wr ${_wrClass(c.wr)}">${wr}</div>` +
      `<div class="pl-chips">${chips}</div>` +
    `</div>`
  );
}

// The norm chip shows only when all four averages read; one junk average
// used to paint "your norm: NaN/9.7/18.4". An average of counts is never
// negative (S144-T-3054).
function _baseChip(payload) {
  const b = _isRow(payload.baseline) ? payload.baseline : {};
  const vals = [b.kills, b.deaths, b.assists, b.kda_ratio].map(_finite);
  if (vals.some((v) => v === null || v < 0)) return '';
  const [k, d, a, r] = vals;
  return `<span class="pl-baseline" title="Your cross-champion averages - the ` +
    `bar each label is measured against">your norm: ${k.toFixed(1)}/` +
    `${d.toFixed(1)}/${a.toFixed(1)} (${r.toFixed(2)} KDA)</span>`;
}

// Only object rows with at least one paintable label, most games first; a
// junk games count sorts last.
function _labeled(payload) {
  const rows = _list(payload.champions).filter(
    (c) => _isRow(c) && _labels(c).length);
  const key = (c) => { const g = _count(c.games); return g === null ? -1 : g; };
  return rows.sort((a, b) => key(b) - key(a));
}

function playstyleLabelsHtml(payload) {
  if (!payload || payload.ok === false) {
    return '<div class="pl-empty">Playstyle labels unavailable.</div>';
  }
  const labeled = _labeled(payload);
  const shown = labeled.slice(0, _MAX_ROWS);
  const baseChip = _baseChip(payload);
  if (!shown.length) {
    return `<div class="session-card-head">PLAYSTYLE ${baseChip}</div>` +
      `<div class="pl-empty">No champion stands out from your own norm yet ` +
      `(need enough games per champ). "-" until the sample clears.</div>`;
  }
  const rows = shown.map(_champRow).join('');
  const more = labeled.length > shown.length
    ? `<div class="pl-more">+ ${_plural(labeled.length - shown.length,
      'more labeled champion')} not shown</div>` : '';
  const n = _count(payload.n);
  return (
    `<div class="session-card-head">PLAYSTYLE ${baseChip}</div>` +
    `<div class="pl-rows">${rows}</div>${more}` +
    `<div class="pl-caption">Self-relative labels over your own games` +
    `${n !== null ? ` (n=${n})` : ''} - each champ vs YOUR cross-champion ` +
    `norm, not the global meta. An observation, not advice.</div>`
  );
}

// S144-U-423: the repaint key is the painted card, so a refetch that moves
// only a win rate, a games count, a name, a verdict or the norm repaints
// (the old key read n, ids and tags only, and kept the stale value).
function _signature(payload) {
  if (!payload || payload.ok === false) return '_empty';
  return playstyleLabelsHtml(payload);
}

// S144-U-634: the fetch runs through the shared guarded GET
// (web/js/lib/guarded_fetch.js). Before, a module-wide in-flight flag was
// cleared only when the request answered, and main.js renders this card
// only when the Session view is activated: a request that never answered
// kept the card hidden for the page life (every later visit returned at the
// flag), and a failed answer painted the degraded line and asked nobody to
// render again, so it stayed until the operator left the view and came
// back. Now a request settles as failed after 15 s (the degraded line
// paints), the card is held off 15 s, then asks again on its own, at most
// 3 times in a row.
// True-audit: only ok: true is an answer (S144-T-3051); one stamped in the
// future, the wall clock having stepped back, is stale (S144-T-3052); a good
// card outlives a failed refresh, as it describes all the games on record and
// hardly moves between two answers (S144-T-3053).
export function renderPlaystyleLabels() {
  const mount = document.getElementById(_MOUNT);
  if (!mount) return;
  const age = Date.now() - _ts;
  if (_cache && age >= 0 && age < _TTL_MS) { _paint(mount, _cache); return; }
  _GUARD.get('live', '/api/playstyle-labels',
    (data) => data.ok === true,
    (data) => {
      _cache = data; _ts = Date.now();
      // A painter error degrades the card, as the old fetch catch did.
      try { _paint(mount, data); } catch (_e) { _degraded(mount); }
    },
    renderPlaystyleLabels,
    () => { if (!_cache) _degraded(mount); });
}

function _paint(mount, data) {
  const sig = _signature(data);
  if (sig === _sig) return;
  _sig = sig;
  mount.hidden = false;
  mount.innerHTML = playstyleLabelsHtml(data);
}

function _degraded(mount) {
  _sig = '';
  mount.hidden = false;
  mount.innerHTML = '<div class="session-card-head">PLAYSTYLE</div>' +
    '<div class="pl-empty">Playstyle labels unavailable.</div>';
}

export function _resetPlaystyleLabels() {
  _cache = null; _ts = 0; _sig = '';
  _GUARD.reset();
}

export const __test = {
  _tagTone, _wrClass, _labelChip, _champRow, playstyleLabelsHtml, _signature,
  _MAX_ROWS, _TAG_TONE, _esc, _finite, _count, _text, _list, _wr,
};
