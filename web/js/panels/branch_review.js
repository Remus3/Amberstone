// branch_review.js - B4-e (RM-189) DECISION BRANCHES, post-game only.
//
// The post-game half of the B4 compliance split. Riot's third-party rules ban
// in-game notifications that dictate player action, so RC computes the
// multi-path choice set DURING the game, writes it to the shadow corpus and
// renders NOTHING live (see dashboard/_state_builder.suppress_live_directives
// and web/js/lib/live_directive_gate.js). This module replays that capture
// afterwards: "here is the branch you were at, here is what each path was
// worth".
//
// Source: GET /api/branch-review (core/branch_review.py). Render-only - it
// never computes a verdict and never posts.
//
// It deliberately does NOT claim what the operator CHOSE. Once the chips stop
// rendering in-game there is no click to capture, so the capture records what
// was OFFERED. Asserting a choice RC never observed would be a fabrication;
// see docs/OVERLAY_B4_DESIGN.md section 2, gap 2.
//
// HARD CONSTRAINT: this block must never mount in the ?overlay=1 shell. It
// lives inside #view-last-match, which the overlay never shows, and the
// module self-gates as well - defence in depth, because the compliance
// question a reviewer asks is about the in-game surface.
//
// PAYLOAD TRUST (s144 true-audit, S144-T-905..910). The route sanitises its
// own fields, but a choice's key / label / outcome / confidence are copied
// from the corpus row unvetted, and this module is also the last line before
// innerHTML. So every field is read through one rule: text is a string or a
// finite number (never an object, array, bool or null); a count is a
// non-negative integer; a flag that DISCLOSES something is the boolean true;
// a flag that WITHHOLDS paths (precompute_excluded) stays truthy, because
// erring there hides SR content instead of showing it. Junk elements of the
// branch and choice lists are skipped, never thrown on.

import { directivesAllowed } from '../lib/live_directive_gate.js';
import { releaseBody } from '../lib/helpers.js';

const WRAP_ID = 'lm-branch-review';
const LIST_ID = 'lm-br-list';
const META_ID = 'lm-br-meta';
const NOTE_ID = 'lm-br-note';
const EMPTY_ID = 'lm-br-empty';

// A hung route must not hold a request open forever (S144-T-910).
const FETCH_TIMEOUT_MS = 15000;

// No League match runs a day; a clock past this is junk, not a time.
const MAX_CLOCK_S = 86400;

// Render dedup over the RENDERED output (S144-T-905): the post-game view
// re-renders on every navigation and an unchanged card must not rewrite the
// DOM, but any visible change - meta, note, a row's content - must repaint.
// Recorded only after the DOM write, so a failed render is retried.
let _lastSig = '';

// Fetch sequence: only the newest refresh may paint, and starting one aborts
// the request it supersedes (S144-T-910).
let _seq = 0;
let _inflight = null;

function _el(id) { return document.getElementById(id); }

function _isObj(v) { return !!v && typeof v === 'object' && !Array.isArray(v); }

function _esc(s) {
  return String(s == null ? '' : s)
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}

// A printable field, capped: a string (trimmed) or a finite number, else ''.
function _text(v, cap) {
  let s;
  if (typeof v === 'string') s = v.trim();
  else if (typeof v === 'number' && Number.isFinite(v)) s = String(v);
  else return '';
  return s.slice(0, cap);
}

// A count: a non-negative safe integer, else null.
function _count(v) {
  return (typeof v === 'number' && Number.isSafeInteger(v) && v >= 0) ? v : null;
}

// Seconds -> "M:SS". Anything but a real finite number in [0, MAX_CLOCK_S]
// reads as "-": an unknown clock is never a fabricated 0:00 (S144-T-909).
function fmtClock(sec) {
  // Number.isFinite never coerces: null, '', true and [5] are all false.
  if (!Number.isFinite(sec) || sec < 0 || sec > MAX_CLOCK_S) return '-';
  const m = Math.floor(sec / 60);
  const s = Math.floor(sec % 60);
  return `${m}:${s < 10 ? '0' : ''}${s}`;
}

// Own keys only: an inherited name ("constructor", "__proto__") is not a
// confidence level and must never reach the class attribute (S144-T-908).
const _CONF_CLASS = Object.freeze({ high: 'is-high', mid: 'is-mid', low: 'is-low' });

function _choiceHtml(c) {
  const key = _esc(_text(c.key, 2) || '?');
  const label = _esc(_text(c.label, 120));
  const outcome = _esc(_text(c.expected_outcome, 160));
  const conf = _text(c.confidence, 16).toLowerCase();
  const confClass = Object.prototype.hasOwnProperty.call(_CONF_CLASS, conf)
    ? _CONF_CLASS[conf] : '';
  const confTag = conf ? `<span class="lm-br-conf ${confClass}">${_esc(conf)}</span>` : '';
  const outcomeLine = outcome
    ? `<div class="lm-br-outcome">${outcome}</div>`
    : '';
  return `
    <div class="lm-br-choice">
      <span class="lm-br-key">${key}</span>
      <div class="lm-br-choice-body">
        <div class="lm-br-label">${label}${confTag}</div>
        ${outcomeLine}
      </div>
    </div>`;
}

function _branchHtml(b) {
  const clock = _esc(fmtClock(b.game_time_s));
  const bits = [];
  const band = _text(b.band, 24);
  if (band) bits.push(_esc(band));
  const items = _count(b.item_count);
  if (items !== null) bits.push(`${items} item${items === 1 ? '' : 's'}`);
  const context = bits.length
    ? `<span class="lm-br-context">${bits.join(' - ')}</span>` : '';
  // An excluded row still renders, so the reader learns the moment existed
  // and why its paths are missing, rather than seeing an unexplained gap.
  const choices = Array.isArray(b.choices) ? b.choices.filter(_isObj) : [];
  const body = b.precompute_excluded
    ? `<div class="lm-br-excluded">paths withheld - this mode's precompute
         table is not mode-native (RM-158)</div>`
    : choices.map(_choiceHtml).join('');
  const nativeText = _text(b.native_action, 160);
  const native = nativeText
    ? `<div class="lm-br-native">live coach said: ${_esc(nativeText)}</div>`
    : '';
  return `
    <li class="lm-br-row">
      <div class="lm-br-when"><span class="lm-br-clock">${clock}</span>${context}</div>
      <div class="lm-br-paths">${body}${native}</div>
    </li>`;
}

function _noteFor(data, branches) {
  const notes = [];
  if (data.truncated === true) {
    notes.push('showing the most recent part of this match - the capture '
               + 'window clipped earlier branches');
  }
  const rows = Array.isArray(branches) ? branches : [];
  if (data.precompute_excluded === true
      || rows.some((b) => _isObj(b) && b.precompute_excluded)) {
    notes.push('some paths are withheld: this mode\'s precompute table '
               + 'carries SR content (RM-158)');
  }
  const legacy = _count(data.legacy_rows_skipped);
  if (legacy) {
    notes.push(`${legacy} older records carry no match id `
               + 'and could not be grouped');
  }
  return notes;
}

// The whole card as plain values; nothing here touches the DOM.
function _view(d) {
  const branches = (d && Array.isArray(d.branches)) ? d.branches.filter(_isObj) : [];
  if (!branches.length) {
    return { wrapHidden: !d, emptyHidden: false, meta: '-', note: '', html: '' };
  }
  const me = _text(d.my_champion, 40);
  const foe = _text(d.enemy, 40);
  const who = foe ? (me ? `${me} vs ${foe}` : `vs ${foe}`) : me;
  const modeTag = _text(d.mode, 16).toUpperCase();
  return {
    wrapHidden: false,
    emptyHidden: true,
    meta: [modeTag, who, `${branches.length} branches`].filter(Boolean).join(' - '),
    note: _noteFor(d, branches).join('; '),
    html: branches.map(_branchHtml).join(''),
  };
}

/**
 * Render the decision-branch series.
 *
 * @param {object|null} data - the /api/branch-review payload.
 * @param {object|null} state - the /api/state envelope, for the live gate.
 */
export function renderBranchReview(data, state) {
  const wrap = _el(WRAP_ID);
  if (!wrap) return;
  const list = _el(LIST_ID);
  const meta = _el(META_ID);
  const note = _el(NOTE_ID);
  const empty = _el(EMPTY_ID);
  if (!list || !meta || !note || !empty) return;

  // Self-gate: never surface branch paths while a game is live, even if some
  // caller wires this into an in-game tick by mistake.
  const live = state !== undefined && !directivesAllowed(state);
  const d = (live || !_isObj(data)) ? null : data;

  const v = _view(d);
  const sig = JSON.stringify([v.wrapHidden, v.emptyHidden, v.meta, v.note, v.html]);
  if (sig === _lastSig) return;

  wrap.hidden = v.wrapHidden;
  empty.hidden = v.emptyHidden;
  meta.textContent = v.meta;
  note.hidden = v.note === '';
  note.textContent = v.note;
  list.innerHTML = v.html;
  // S144-U-774: no rows, no list - an empty <ol> reads "list, 0 items"
  // beside the card's own empty line. The list is named by the card head
  // (web/index.html aria-labelledby="lm-br-h") whenever it shows.
  list.hidden = v.html === '';
  _lastSig = sig;
}

// "?run=<id>" for a non-blank string or a safe integer, else '' (the most
// recent run). A bool, an object or a fraction never reaches the query.
function _runQuery(runId) {
  let id = '';
  if (typeof runId === 'string') id = runId.trim();
  else if (Number.isSafeInteger(runId)) id = String(runId);
  return id ? `?run=${encodeURIComponent(id)}` : '';
}

/**
 * Fetch + render. Fail-soft: a dead route, a non-object body, a timeout or a
 * network error hides the card (renderBranchReview(null)). Only the newest
 * call paints; starting one aborts the request it supersedes.
 */
export function refreshBranchReview(state, runId) {
  _seq += 1;
  const mine = _seq;
  if (_inflight) { try { _inflight.abort(); } catch (_) { /* already done */ } }
  const ctl = typeof AbortController === 'function' ? new AbortController() : null;
  _inflight = ctl;
  const timer = ctl ? setTimeout(() => ctl.abort(), FETCH_TIMEOUT_MS) : null;
  const opts = { cache: 'no-store' };
  if (ctl) opts.signal = ctl.signal;
  const paint = (data) => { if (mine === _seq) renderBranchReview(data, state); };
  let req;
  try {
    req = Promise.resolve(fetch(`/api/branch-review${_runQuery(runId)}`, opts));
  } catch (err) {
    req = Promise.reject(err);
  }
  return req
    .then((r) => ((r && r.ok) ? r.json() : releaseBody(r)))  // RM-2174
    .then((data) => paint(data))
    .catch(() => paint(null))
    .finally(() => {
      if (timer !== null) clearTimeout(timer);
      if (_inflight === ctl) _inflight = null;
    });
}

// Test seam.
export const _internals = { fmtClock, _choiceHtml, _branchHtml, _noteFor, _esc, _text, _count };
