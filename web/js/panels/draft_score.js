// Draft-score card (Champ Select). Renders core.draft_score's deterministic
// five-layer draft-quality read for the operator's committed ally comp
// (optionally vs the enemy comp) as ONE bounded 42-58 score + a HIGH/MED/LOW
// confidence chip + a per-layer contributed/inert breakdown. Computed entirely
// over the operator's OWN rewind participant corpus + owned DS/101qq primitives
// (no global / Riot / Claude dependency) - the Haiku-to-ZERO north star.
//
// Backend wire:
//   GET /api/draft-score?ally=<id,id,id,id,id>[&enemy=<id,...5>][&queue=<id,..>]
//   ally  : EXACTLY 5 numeric riot champion ids (the LCU championId, not slug).
//   enemy : optional 5 enemy ids for the lane-matchup layer.
//   Response: { ok, score, confidence, band:[lo,hi], contributing,
//     layers:[{name, weight, sub_score|null, n, trust, contributed}, ...] }
//   A layer with no evidence (no enemy comp -> matchup; no scaling primitive ->
//   scaling) returns contributed=false + sub_score=null -> a muted "-" row.
//
// The card is HIDDEN until 5 ally champions are committed (the route rejects a
// short ally list). Enemy is optional - the matchup layer just goes inert.
//
// Discipline mirrors cc_conditional_pressure.js / duration_winrate.js: pure ESM,
// ASCII only, per-key cache + TTL, inflight guard, sig-dedup so an unchanged
// payload skips the rebuild, no DOM writes outside renderDraftScore(), degraded
// text on error (never a raw error string - repo Error-Handling rule).
//
// S144-U-425: every payload value goes through one reader set (_finite /
// _count / _text / _list / _isRow / _wr / _score / _conf / _band, plus an
// own-key label lookup), the session_hygiene.js U-424 pattern. A score that is
// not a finite 0..100 is the unknown "-"; an unreadable confidence reads LOW;
// an unreadable band reads the 42-58 default and is never written as markup;
// a layer is live only when contributed is true; a sub_score that is not a
// 0..1 win rate is the dim "-" with no bar; counts never go through "| 0"; a
// null, scalar or nameless layer row is skipped instead of throwing out of
// the champ-select render; the painted card keys the repaint.
//
// S144-U-633: the fetch runs through the shared guarded GET
// (web/js/lib/guarded_fetch.js). Before, a request that never answered
// pinned its draft in flight for the page life (the card stayed hidden), and
// a failed answer asked nobody to render again: champ select renders only on
// an LCU change, so the card stayed hidden until the draft moved, and each
// unrelated re-render re-asked with no back-off. Now a request settles as
// failed after 15 s, a failed draft is held off 15 s and then asks the
// caller to render once more, at most 3 times in a row.
//
// S144-T-3008..3011 (true-audit): the fifth enemy pick no longer hides the
// card while (or because) the full-draft answer is missing - the same ally
// comp's ally-only answer, whose matchup row reads "no data", stands in;
// only a body that says ok: true is an answer; an answer stamped in the
// future (the wall clock stepped back) is asked again; an enemy list that is
// not a full five is the ally-only draft in the key as it is on the wire.

import { createGuardedFetch } from '../lib/guarded_fetch.js';


const _DS_CACHE = Object.create(null);     // cacheKey -> response JSON
const _DS_GUARD = createGuardedFetch();
const _DS_TS = Object.create(null);
const _DS_SIG = Object.create(null);
const _DS_TTL_MS = 5 * 60 * 1000;          // matches backend TTL

// Human labels + display order for the five layers (source-of-truth order
// follows core.draft_score's weights: matchup 30 / synergy 20 / damage 15 /
// scaling 10 / base_wr 25).
const _LAYER_LABEL = {
  matchup: 'Lane matchup',
  synergy: 'Team synergy',
  damage_balance: 'Damage balance',
  scaling: 'Early / late scaling',
  base_wr: 'Champion base WR',
};

function _esc(s) {
  return String(s == null ? '' : s)
    .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
}

// -- payload readers (S144-U-425) ---------------------------------------------
// A finite number, or a numeric string; true / "" / objects are null, never
// the 1 / 0 Number() would make of them.
function _finite(v) {
  if (typeof v === 'number') return isFinite(v) ? v : null;
  if (typeof v === 'string' && v.trim() !== '') {
    const x = Number(v);
    return isFinite(x) ? x : null;
  }
  return null;
}
// A non-negative whole count (no "| 0": 1e10 would wrap to 1410065408).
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
// A 0..1 fraction (sub_score win rate, layer weight), else null.
function _wr(v) {
  const w = _finite(v);
  return (w !== null && w >= 0 && w <= 1) ? w : null;
}
// The headline score: a finite 0..100, else null (the route clamps to 42-58).
function _score(v) {
  const x = _finite(v);
  return (x !== null && x >= 0 && x <= 100) ? x : null;
}
const _CONFS = ['HIGH', 'MED', 'LOW'];
function _conf(v) {
  const c = _text(v) ? v.trim().toUpperCase() : '';
  return _CONFS.includes(c) ? c : 'LOW';
}
// [lo, hi] as two finite 0..100 numbers with lo < hi, else the route's
// 42-58 default. Only numbers reach the caption, so it is never markup.
const _BAND_DEFAULT = [42, 58];
function _band(v) {
  if (!Array.isArray(v) || v.length !== 2) return _BAND_DEFAULT;
  const lo = _score(v[0]);
  const hi = _score(v[1]);
  return (lo !== null && hi !== null && lo < hi) ? [lo, hi] : _BAND_DEFAULT;
}
function _own(table, key) {
  return (typeof key === 'string' && Object.prototype.hasOwnProperty.call(table, key))
    ? table[key] : null;
}

// The route takes a full enemy five or none, so any other list is "no enemy".
function _fullEnemy(enemyIds) {
  return (Array.isArray(enemyIds) && enemyIds.length === 5) ? enemyIds : null;
}

function _cacheKey(allyIds, enemyIds, queueIds) {
  const a = (allyIds || []).slice().sort((x, y) => x - y).join(',');
  const enemy = _fullEnemy(enemyIds);
  const e = enemy ? enemy.slice().sort((x, y) => x - y).join(',') : '';
  const q = (queueIds && queueIds.length) ? queueIds.join(',') : '';
  return `${a}|${e}|${q}`;
}

// Signature for the sig-dedup gate: the painted card itself (S144-U-425), so
// a refetch that moves any painted value (a band, a weight, a layer name, a
// count) repaints, and an unchanged payload never rebuilds the DOM.
function _signature(payload) {
  if (!_isRow(payload) || payload.ok === false) return '_empty';
  return draftScoreHtml(payload);
}

// Score band -> class. The honest band is [42,58]; >52 leans favorable, <48
// leans unfavorable, the middle reads even. A descriptive lean, not a win
// probability.
function _scoreClass(score) {
  const s = _finite(score);
  if (s === null) return 'ds-dim';
  if (s >= 52) return 'ds-good';
  if (s <= 48) return 'ds-bad';
  return 'ds-even';
}

function _confClass(conf) {
  const c = _conf(conf);
  if (c === 'HIGH') return 'ds-conf-high';
  if (c === 'LOW') return 'ds-conf-low';
  return 'ds-conf-med';
}

// One layer row. A contributed layer shows its sub_score as a WR% (sub_score
// is 0..1) with the sample n; an inert layer (contributed=false) shows the "-"
// thin sentinel and is muted so the operator sees WHY the band is what it is.
// A live layer whose sub_score is not a 0..1 win rate is the dim "-" with no
// bar; an unreadable weight or n is "-". A row that is not an object or has
// no text name returns '' (skipped).
function _layerRow(layer) {
  if (!_isRow(layer)) return '';
  const key = _text(layer.name);
  if (key === null) return '';
  const name = _own(_LAYER_LABEL, key) || key;
  const w = _wr(layer.weight);
  const wTxt = w === null ? '-' : `${Math.round(w * 100)}%`;
  const live = layer.contributed === true;
  const sub = live ? _wr(layer.sub_score) : null;
  const cls = sub === null ? 'ds-dim' : _scoreClass(sub * 100);
  const val = sub === null ? '-' : `${(sub * 100).toFixed(1)}%`;
  const pct = sub === null ? 0 : sub * 100;
  const n = _count(layer.n);
  const nTxt = live ? `n=${n === null ? '-' : n}` : 'no data';
  return (
    `<div class="ds-layer${live ? '' : ' is-inert'}">` +
      `<div class="ds-layer-name">${_esc(name)}` +
        `<span class="ds-layer-w">${wTxt}</span></div>` +
      `<div class="ds-layer-track"><div class="ds-layer-fill ${cls}" ` +
        `style="width:${pct}%"></div></div>` +
      `<div class="ds-layer-val ${cls}">${val}` +
        `<span class="ds-layer-n">${nTxt}</span></div>` +
    `</div>`
  );
}

// Full card HTML. payload is the backend response. The "N of M" caption
// counts the rows actually painted: M = readable rows, N = the payload's
// contributing when it is a readable count no larger than M, else the live
// rows painted (core.draft_score counts exactly the contributed layers).
function draftScoreHtml(payload) {
  if (!_isRow(payload) || payload.ok === false) {
    return '<div class="ds-draft-empty">Draft score unavailable.</div>';
  }
  const score = _score(payload.score);
  const cls = score === null ? 'ds-dim' : _scoreClass(score);
  const conf = _conf(payload.confidence);
  const band = _band(payload.band);
  const layers = _list(payload.layers);
  const rows = layers.map(_layerRow).filter((h) => h !== '');
  const liveRows = layers.filter((l) => _isRow(l) && _text(l.name) !== null
    && l.contributed === true).length;
  const given = _count(payload.contributing);
  const contributing = (given !== null && given <= rows.length) ? given : liveRows;
  return (
    `<div class="ds-draft-head">` +
      `<span class="ds-draft-title">DRAFT SCORE</span>` +
      `<span class="ds-draft-score ${cls}">${score === null ? '-' : score.toFixed(1)}</span>` +
      `<span class="ds-draft-conf ${_confClass(conf)}" ` +
        `title="Confidence tier from the evidence weight behind the score">` +
        `${conf}</span>` +
    `</div>` +
    `<div class="ds-draft-layers">${rows.join('')}</div>` +
    `<div class="ds-draft-caption">` +
      `${contributing} of ${rows.length} layer${rows.length === 1 ? '' : 's'} ` +
      `contributing over your own game corpus. Honest ${band[0]}-${band[1]} ` +
      `band - a lean, not a win probability; inert layers (e.g. no enemy ` +
      `comp) show "-" and drop out of the blend.` +
    `</div>`
  );
}

// -- fetch / cache -----------------------------------------------------------

export function fetchDraftScore(allyIds, enemyIds, queueIds, onLand) {
  if (!Array.isArray(allyIds) || allyIds.length !== 5) return;
  const key = _cacheKey(allyIds, enemyIds, queueIds);
  // A negative age is a stamp from before the wall clock stepped back.
  const age = Date.now() - _DS_TS[key];
  const fresh = !!_DS_CACHE[key] && age >= 0 && age < _DS_TTL_MS;
  if (fresh || _DS_GUARD.busy(key)) return;
  const params = { ally: allyIds.join(',') };
  const enemy = _fullEnemy(enemyIds);
  if (enemy) params.enemy = enemy.join(',');
  if (Array.isArray(queueIds) && queueIds.length) {
    params.queue = queueIds.join(',');
  }
  const qs = new URLSearchParams(params);
  const land = () => { if (typeof onLand === 'function') onLand(); };
  _DS_GUARD.get(key, '/api/draft-score?' + qs.toString(),
    (data) => data.ok === true,
    (data) => {
      _DS_CACHE[key] = data;
      _DS_TS[key] = Date.now();
      land();
    },
    land);
}

// The answer for this draft, else the same ally comp's ally-only answer
// (S144-T-3008), else null.
export function getCachedDraftScore(allyIds, enemyIds, queueIds) {
  return _DS_CACHE[_cacheKey(allyIds, enemyIds, queueIds)]
    || _DS_CACHE[_cacheKey(allyIds, null, queueIds)] || null;
}

export function getDraftScoreCacheCount() {
  return Object.keys(_DS_CACHE).length;
}

// Render the draft-score card into the provided element. payload may be null
// on cold-load (keep hidden until the response lands).
export function renderDraftScore(blockEl, payload) {
  if (!blockEl) return;
  const sigKey = blockEl.id || '_ds_default';
  const sig = _signature(payload);
  // S144-U-426: champ_select.js hides this card itself while fewer than 5
  // allies are committed, without a render() call. Skip only when the card
  // already shows what this payload paints, so the same 5 allies coming back
  // with the same cached payload bring the card back.
  const hide = !_isRow(payload) || payload.ok === false;
  if (_DS_SIG[sigKey] === sig && blockEl.hidden === hide) return;
  _DS_SIG[sigKey] = sig;
  if (hide) {
    blockEl.hidden = true;
    return;
  }
  blockEl.hidden = false;
  blockEl.innerHTML = draftScoreHtml(payload);
}

export function _resetDraftScore() {
  for (const k of Object.keys(_DS_CACHE)) delete _DS_CACHE[k];
  _DS_GUARD.reset();
  for (const k of Object.keys(_DS_TS)) delete _DS_TS[k];
  for (const k of Object.keys(_DS_SIG)) delete _DS_SIG[k];
}

export const __test = {
  _cacheKey, _signature, _scoreClass, _confClass, _layerRow, draftScoreHtml,
  _LAYER_LABEL, _finite, _count, _text, _wr, _score, _conf, _band,
};
