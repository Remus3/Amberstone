// Session-hygiene card (Session view). Renders core.session_hygiene's
// deterministic "Should I Queue" readiness read over the operator's OWN
// rewind corpus: a bounded 0-100 readiness score + HIGH/MED/LOW confidence +
// the contributing factors (session position, rust, hour, weekday,
// same-champ requeue) each as a signed win% nudge, plus a win-rate-by-
// session-position tilt strip. Computed entirely over the operator's own
// games (no global / Riot / Claude dependency) - the Haiku-to-ZERO north star.
//
// Backend wire:
//   GET /api/session-hygiene[?queue=<id,..>]
//   Response: { ok, n, overall_wr, readiness:{score, confidence,
//     factors:[{factor, delta_pts, note, contributed, n}, ...], context,
//     state, flags:[{flag, kind, n, delta_pts, note}, ...], basis},
//     wr_by_session_position:[{position, label, wr, games}, ...],
//     same_champ_requeue:{same_champ:{wr,games}, diff_champ:{wr,games}}, ... }
//   An inert factor (contributed=false) shows the "-" thin sentinel.
//   Y-04: score is null and state 'unknown' when no context bucket has
//   enough games; the card then shows "-" plus the basis line in the SAME
//   skeleton (no reflow), never "0/100" (Number(null) === 0).
//
// Discipline mirrors duration_winrate.js / draft_score.js: pure ESM, ASCII
// only, single-key cache + TTL, inflight guard, sig-dedup, no DOM writes
// outside renderSessionHygiene(), degraded text on error (never a raw error
// string - repo Error-Handling rule).

import { escHtml } from '../lib/helpers.js';
import { createGuardedFetch } from '../lib/guarded_fetch.js';

const _MOUNT = 'session-hygiene-card';
const _TTL_MS = 5 * 60 * 1000;
// S144-T-3048: how old a good card may be and still outlive a failed refresh.
// The read is about queueing now; past about one game it may be wrong.
const _KEEP_MS = 15 * 60 * 1000;
let _cache = null;
let _ts = 0;
const _GUARD = createGuardedFetch();
let _sig = '';

const _FACTOR_LABEL = {
  session_position: 'Session position',
  rust: 'Rust (time off)',
  hour: 'Time of day',
  weekday: 'Day of week',
  same_champ: 'Same-champ requeue',
  requeue: 'Same-champ requeue',
};

// Escape via the shared 5-char helper: the output lands in double-quoted
// title= attributes as well as text, so quotes must be escaped too (CodeQL
// js/incomplete-html-attribute-sanitization).
function _esc(s) {
  return escHtml(s);
}

// S144-U-424: one reader per payload value (the playstyle_labels.js U-423
// pattern), so a value that is not a number or not text paints no NaN, no
// "[object Object]", no false 0 / 1 (Number("") / Number(true)), no count
// wrapped by "| 0" (1e10 read 1410065408) and no prototype lookup.
// _finite: a finite number or a numeric string, else null. _count: a number
// >= 0, rounded down, else null. _text: a non-empty string, else null.
// _list: an array, else empty. _isRow: a plain object. _wr: a win rate in
// 0..1, else null. _score: a readiness in 0..100 (the route clamps it,
// core/session_hygiene.py), else null.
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
function _wr(v) {
  const w = _finite(v);
  return (w !== null && w >= 0 && w <= 1) ? w : null;
}
function _score(v) {
  const x = _finite(v);
  return (x !== null && x >= 0 && x <= 100) ? x : null;
}
function _own(table, key) {
  return (typeof key === 'string' && Object.prototype.hasOwnProperty.call(table, key))
    ? table[key] : null;
}

// Readiness is 0-100 (higher = a better time to queue). >=55 favorable,
// <=45 unfavorable, the middle reads neutral - a lean, not a guarantee.
// Y-04: a null score is UNKNOWN, not 0 - Number(null) is 0 and isFinite(0)
// is true, so null must be caught before the coercion (_score does).
function _readinessClass(score) {
  const s = _score(score);
  if (s === null) return 'sh-dim';
  if (s >= 55) return 'sh-good';
  if (s <= 45) return 'sh-bad';
  return 'sh-even';
}

const _CONFS = ['HIGH', 'MED', 'LOW'];

// The route sends HIGH / MED / LOW; anything else reads as the missing
// default LOW, never as object text.
function _conf(v) {
  const c = _text(v) ? v.trim().toUpperCase() : '';
  return _CONFS.includes(c) ? c : 'LOW';
}

function _confClass(conf) {
  const c = _conf(conf);
  if (c === 'HIGH') return 'sh-conf-high';
  if (c === 'LOW') return 'sh-conf-low';
  return 'sh-conf-med';
}

// A signed win% nudge is colored good/bad only past a +/-2pt band; smaller
// moves read neutral so noise near zero never looks decisive.
function _deltaClass(pts) {
  const d = _finite(pts);
  if (d === null) return 'sh-dim';
  if (d >= 2) return 'sh-good';
  if (d <= -2) return 'sh-bad';
  return 'sh-dim';
}

// Signed one decimal; a value that rounds to zero reads "+0.0", never
// "-0.0"; an unreadable value is "-" (never a false "+0.0").
function _fmtDelta(pts) {
  const d = _finite(pts);
  if (d === null) return '-';
  const r = Number(d.toFixed(1));
  return r === 0 ? '+0.0' : `${r > 0 ? '+' : ''}${r.toFixed(1)}`;
}

// A factor row needs a name: the label table by own key (a factor
// "constructor" never reads the prototype), else the route's text. A row
// with no name is skipped. A factor is live only when contributed is true.
function _factorName(f) {
  return _own(_FACTOR_LABEL, f.factor) || _text(f.factor);
}

// S144-U-469: the route's trust floor (min_games, core/session_hygiene.py
// MIN_GAMES = 5) only when it is an honest whole number 1..1000, else null.
function _minGames(v) {
  return (typeof v === 'number' && Number.isInteger(v) && v >= 1 && v <= 1000)
    ? v : null;
}

// S144-U-469: `_readiness` leaves a factor out (contributed=false) whenever
// its bucket holds fewer than min_games games, so an inert row with games in
// its bucket names them and the floor ("n=3, need 5"); with no floor to name,
// or a count at or past it, it reads "not counted". Only an empty or
// unreadable count is "no data" - before, a 3-game bucket read "no data".
function _inertCount(n, min) {
  if (n === null || n === 0) return 'no data';
  return (min !== null && n < min) ? `n=${n}, need ${min}` : `n=${n}, not counted`;
}

function _factorRow(f, minGames = null) {
  const name = _factorName(f) || '-';
  const live = f.contributed === true;
  const delta = _fmtDelta(f.delta_pts);
  const cls = live ? _deltaClass(f.delta_pts) : 'sh-dim';
  const val = (live && delta !== '-') ? `${delta}pt` : '-';
  const n = _count(f.n);
  const count = live ? `n=${n === null ? '-' : n}` : _inertCount(n, _minGames(minGames));
  const note = _text(f.note) ? ` <span class="sh-factor-note">${_esc(f.note)}</span>` : '';
  return (
    `<div class="sh-factor${live ? '' : ' is-inert'}">` +
      `<div class="sh-factor-name">${_esc(name)}${note}</div>` +
      `<div class="sh-factor-val ${cls}">${val}` +
        `<span class="sh-factor-n">${count}</span></div>` +
    `</div>`
  );
}

function _factorRows(rd) {
  return _list(rd.factors).filter((f) => _isRow(f) && _factorName(f));
}

// Small WR-by-session-position tilt strip: does win-rate decay as a session
// runs long? Bars are win% (0-100); a win rate outside 0..1 or not a number
// is the dim "-" with no bar. Non-object rows are skipped.
function _tiltStrip(rows) {
  const bars = _list(rows).filter(_isRow).map((r) => {
    const w = _wr(r.wr);
    const wr = w === null ? null : w * 100;
    const cls = wr === null ? 'sh-dim' : (wr >= 50 ? 'sh-good' : 'sh-bad');
    const val = wr === null ? '-' : `${wr.toFixed(0)}%`;
    const pos = _finite(r.position);
    const label = _text(r.label) || (pos === null ? '-' : String(pos));
    const g = _count(r.games);
    const games = g === null ? ', games not available'
      : ` over ${g} game${g === 1 ? '' : 's'}`;
    return (
      `<div class="sh-tilt-col" title="game #${_esc(label)}: ${val}${games}">` +
        `<div class="sh-tilt-track"><div class="sh-tilt-fill ${cls}" ` +
          `style="height:${wr === null ? 0 : wr}%"></div></div>` +
        `<div class="sh-tilt-label">${_esc(label)}</div>` +
      `</div>`
    );
  }).join('');
  return `<div class="sh-tilt" aria-label="Win rate by game number within a session">${bars}</div>`;
}

// Y-04 readiness light. The backend sends state in {unknown, green, yellow,
// red}; a legacy payload without it derives the light from the score with the
// same <=45 band the backend uses (core.session_hygiene._LIGHT_LOW_SCORE).
const _STATES = ['unknown', 'green', 'yellow', 'red'];
const _STATE_LABEL = {
  unknown: 'UNKNOWN', green: 'GREEN', yellow: 'YELLOW', red: 'RED',
};

function _state(rd) {
  const s = (_isRow(rd) && _text(rd.state)) ? rd.state.toLowerCase() : '';
  if (_STATES.includes(s)) return s;
  const score = _isRow(rd) ? _score(rd.score) : null;
  if (score === null) return 'unknown';
  return score <= 45 ? 'yellow' : 'green';
}

// One flag line: odds-shift wording comes from the backend note verbatim
// (escaped), else the flag key; an override flag is marked so it reads as
// the cap it is. A flag with neither text is skipped.
function _flagText(f) {
  return _isRow(f) ? (_text(f.note) || _text(f.flag)) : null;
}

function _flagRow(f) {
  const over = _isRow(f) && f.kind === 'override';
  return (
    `<div class="sh-flag${over ? ' is-override' : ''}">` +
      `${_esc(_flagText(f) || '')}</div>`
  );
}

function sessionHygieneHtml(payload) {
  if (!payload || payload.ok === false) {
    return '<div class="sh-empty">Session readiness unavailable.</div>';
  }
  const rd = _isRow(payload.readiness) ? payload.readiness : {};
  const state = _state(rd);
  const score = _score(rd.score);
  const unknown = state === 'unknown' || score === null;
  const cls = unknown ? 'sh-dim' : _readinessClass(score);
  const conf = _conf(rd.confidence);
  const minGames = payload.min_games;
  const factors = _factorRows(rd).map((f) => _factorRow(f, minGames)).join('');
  const tilt = _tiltStrip(payload.wr_by_session_position);
  const ow = _wr(payload.overall_wr);
  const n = _count(payload.n);
  // S144-T-3049: over 0 games the route's smoothed rate is 0.5, not a
  // measured win rate, so the caption names no baseline percent.
  const overall = (ow === null || n === 0) ? '' : ` ${(ow * 100).toFixed(1)}%`;
  const basis = _text(rd.basis)
    || (unknown ? 'Unknown: not enough games in any context bucket yet.' : '');
  const flagList = _list(rd.flags).filter(_flagText);
  const flags = flagList.length
    ? flagList.map(_flagRow).join('')
    : '<div class="sh-flag is-none">No flags</div>';
  return (
    `<div class="session-card-head">SHOULD I QUEUE</div>` +
    `<div class="sh-head">` +
      `<span class="sh-score ${cls}">${unknown ? '-' : score.toFixed(0)}` +
        `<span class="sh-score-max">/100</span></span>` +
      `<span class="sh-state sh-state-${state}" ` +
        `title="Readiness light: flags cap it; unknown means no read">` +
        `${_STATE_LABEL[state]}</span>` +
      `<span class="sh-conf ${_confClass(conf)}" ` +
        `title="Confidence from the evidence behind the readiness nudge">${_esc(conf)}</span>` +
    `</div>` +
    `<div class="sh-basis">${_esc(basis)}</div>` +
    `<div class="sh-flags">${flags}</div>` +
    `<div class="sh-factors">${factors}</div>` +
    `<div class="sh-tilt-wrap"><div class="sh-tilt-head">Win % by game # in a ` +
      `session</div>${tilt}</div>` +
    `<div class="sh-caption">Readiness is a signed nudge off your${overall} ` +
      `baseline over your own games${n === null ? '' : ` (n=${n})`} - a lean, ` +
      `not a guarantee. Inert factors show "-" and drop out.</div>`
  );
}

// S144-U-1099: the card before its first answer. Its body is the card of a
// store with no games, which the stylesheet hides and which only keeps the
// room, so nothing below the card moves when the answer lands. The two numbers
// only give the last line its usual length; they are never shown.
const _NO_DATA = {
  n: 1000, overall_wr: 0.5,
  readiness: {
    factors: ['session_position', 'rust', 'hour', 'weekday']
      .map((factor) => ({ factor })),
  },
  wr_by_session_position: [{ position: 1 }],
};
function waitingHtml() {
  const head = '<div class="session-card-head">SHOULD I QUEUE</div>';
  return sessionHygieneHtml(_NO_DATA)
    .replace(head, `${head}<div class="sh-wait">loading...</div>`);
}

// S144-U-424: the repaint key is the painted card, so a refetch that moves
// only a shown value (the baseline, a tilt bar, a note, the basis, a flag
// line, a factor count) repaints instead of leaving the stale text up.
function _signature(payload) {
  if (!payload || payload.ok === false) return '_empty';
  return sessionHygieneHtml(payload);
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
// True-audit: only ok: true is an answer (S144-T-3046); one stamped in the
// future, the wall clock having stepped back, is stale (S144-T-3047); a good
// card under _KEEP_MS old outlives a failed refresh (S144-T-3048).
export function renderSessionHygiene() {
  const mount = document.getElementById(_MOUNT);
  if (!mount) return;
  if (_cachedWithin(_TTL_MS)) { _paint(mount, _cache); return; }
  if (mount.hidden) {
    mount.innerHTML = waitingHtml();
    mount.setAttribute('aria-busy', 'true');
    mount.hidden = false;
  }
  // ?ui_mock=1 audit path: the Session view's mock fixture carries, under
  // `session_hygiene`, what core.session_hygiene computes for the fixture's
  // own six games (S144-U-469); the UNKNOWN branch (Y-04) is driven by the
  // snapshot tests that route their own payload.
  const mock = !!(document.body && document.body.dataset.uiMock === '1');
  const pick = (d) => {
    const x = mock ? d.session_hygiene : d;
    return (x && typeof x === 'object' && !Array.isArray(x)) ? x : null;
  };
  _GUARD.get(mock ? 'mock' : 'live',
    mock ? '/data/ui_mock/session.json' : '/api/session-hygiene',
    (d) => { const x = pick(d); return !!x && x.ok === true; },
    (d) => {
      const data = pick(d);
      _cache = data; _ts = Date.now();
      // A painter error degrades the card, as the old fetch catch did.
      try { _paint(mount, data); } catch (_e) { _degraded(mount); }
    },
    renderSessionHygiene,
    () => { if (!_cachedWithin(_KEEP_MS)) _degraded(mount); });
}

function _cachedWithin(ms) {
  const age = Date.now() - _ts;
  return !!_cache && age >= 0 && age < ms;
}

function _paint(mount, data) {
  const sig = _signature(data);
  if (sig === _sig) return;
  _sig = sig;
  mount.hidden = false;
  mount.removeAttribute('aria-busy');
  mount.innerHTML = sig;
}

function _degraded(mount) {
  _sig = '';
  mount.hidden = false;
  mount.removeAttribute('aria-busy');
  mount.innerHTML = '<div class="session-card-head">SHOULD I QUEUE</div>' +
    '<div class="sh-empty">Session readiness unavailable.</div>';
}

export function _resetSessionHygiene() {
  _cache = null; _ts = 0; _sig = '';
  _GUARD.reset();
}

export const __test = {
  _readinessClass, _confClass, _deltaClass, _fmtDelta, _factorRow, _tiltStrip,
  sessionHygieneHtml, _signature, _FACTOR_LABEL, _state, _flagRow, _esc,
  _finite, _count, _text, _list, _isRow, _wr, _score, _conf,
};
