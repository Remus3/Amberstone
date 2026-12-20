// Interactive Item Shaper 3-knob strip (OQ14).
//
// A compact DAMAGE / SURV / UTILITY control strip that the operator nudges
// with - / + buttons (each axis clamps to [-2, +2]). Each change re-fetches a
// SHAPED-EMPHASIS preview from the backend and renders three ASCII lines
// "LABEL base% -> shaped%".
//
// State is NON-PERSISTING by design: a plain module var, NO localStorage.
// renderShaperStrip zeroes the knobs whenever the champion argument differs
// from the tracked one. A second match on the SAME champion keeps them:
// resetShaper() is the zeroing hook for a match end, but no host calls it yet
// (S144-T-3128).
//
// Route contract (built in parallel - code against it):
//   GET /api/ds-shape?champion=<name>&damage=<int -2..2>
//       &survivability=<int -2..2>&utility=<int -2..2>
//   <name> is sent verbatim: the Live Client display name ("Lee Sin") or a
//   canonical id; the route resolves it to the DDragon id (RM-1447).
//   200 -> { ok:true, champion, archetype_source,
//            knobs:{damage,survivability,utility},
//            baseline:{...}(fractions), shaped:{...}(fractions),
//            baseline_pct:{...}(ints), shaped_pct:{...}(ints), elapsed_ms }
//   blank champion -> 400 { ok:false, error }
//
// The pure helper computeShaperQuery() is shared by _refresh and the DOM test.
//
// Preview contract (S144-T-3124..3127; pinned by ds_shaper.test.mjs):
// - Only the newest query paints. A press or a rebuild aborts the request it
//   supersedes, and an answer to an older query is dropped.
// - An answer is good only when it is a 2xx with ok === true and a whole
//   percent in [0, 100] for every axis, baseline and shaped. Anything else is
//   a failed answer.
// - A failed answer keeps the good lines already up for the same query, else
//   shows the "unavailable" note. It is asked again after 5 s, 15 s, then
//   every 60 s while the strip is in the page; a 4xx is final.
// - A request that has not answered after 8 s is aborted and counts as failed.

import { escHtml, releaseBody } from '../lib/helpers.js';

// ----- module state (NON-persisting; NO localStorage) --------------------
const _S = { champion: null, damage: 0, survivability: 0, utility: 0 };

// The three axes, in render order. `field` is the _S key + query param name;
// `label` is the short strip caption. The steppers' accessible names spell
// the axis out from `field` ("Increase damage"), never from `label`, which
// a screen reader reads letter by letter (S144-U-348).
const AXES = [
  { field: 'damage', label: 'DMG' },
  { field: 'survivability', label: 'SURV' },
  { field: 'utility', label: 'UTIL' },
];

const KNOB_MIN = -2;
const KNOB_MAX = 2;
const _DEBOUNCE_MS = 180;
const _FETCH_TIMEOUT_MS = 8000;
// Waits before asking again after a failed answer; the last one repeats.
const _RETRY_MS = [5000, 15000, 60000];

// The newest query's one pending timer (the debounce, or the wait before a
// retry) and the cancel of its request in flight, if any.
let _timer = null;
let _cancelAsk = null;

// S144-U-374: the preview last rendered and the query it answers ('' for the
// no-champion note). The host rebuilds the whole BUILD pane, this strip
// included, on every input-signature change (an item buy, a rerank), and a
// fresh preview area stayed EMPTY for the debounce plus the fetch (~200 ms):
// in the overlay shell the BUILD widget is anchored at its bottom edge, so the
// pane lost its three preview lines and the LIVE row above jumped down 62 px
// and back up on every repaint. A rebuild for the same query now starts from
// the lines it already showed; the fetch then repaints them in place. The
// preview is a pure function of the query, so the carry survives
// resetShaper (a later match on the same champion and knobs shows the same
// lines until its own fetch lands).
let _lastOut = { key: null, html: '', good: false };

// Zero all knobs and forget the tracked champion, for a host to call on match
// end (none does yet, S144-T-3128).
export function resetShaper() {
  _S.champion = null;
  _S.damage = 0;
  _S.survivability = 0;
  _S.utility = 0;
}

// PURE. Build the /api/ds-shape query string for a champion + knob state.
// champion is URL-encoded; the three knob ints are emitted verbatim (their
// range is already clamped by the caller). Shared by _refresh + the DOM test.
export function computeShaperQuery(champion, s) {
  const c = encodeURIComponent(champion == null ? '' : String(champion));
  const d = (s && s.damage) | 0;
  const v = (s && s.survivability) | 0;
  const u = (s && s.utility) | 0;
  return 'champion=' + c + '&damage=' + d + '&survivability=' + v + '&utility=' + u;
}

// Clamp an integer knob value into [KNOB_MIN, KNOB_MAX].
function _clampKnob(n) {
  const i = n | 0;
  if (i < KNOB_MIN) return KNOB_MIN;
  if (i > KNOB_MAX) return KNOB_MAX;
  return i;
}

// The preview lines of a good answer, or null when `data` is not one.
function _linesHtml(data) {
  if (!data || data.ok !== true) return null;
  const base = data.baseline_pct || {};
  const shaped = data.shaped_pct || {};
  const isPct = (n) => Number.isInteger(n) && n >= 0 && n <= 100;
  if (!AXES.every((ax) => isPct(base[ax.field]) && isPct(shaped[ax.field]))) return null;
  return AXES.map((ax) => '<div class="bm-shaper-line">'
    + escHtml(ax.label) + ' ' + base[ax.field] + ' -&gt; ' + shaped[ax.field]
    + '</div>').join('');
}

// Paint the answer to query `key` into outEl: three ASCII lines
// "LABEL base -> shaped", or, for a failed answer (`html` null), the good
// lines already held for that query, else a dim note. Records the render for
// the next rebuild's carry (S144-U-374).
function _renderOut(outEl, html, key) {
  if (!outEl) return;
  if (html !== null) {
    _lastOut = { key, html, good: true };
  } else if (!(_lastOut.good && _lastOut.key === key)) {
    _lastOut = { key, html: '<span class="bm-shaper-note">shaper preview unavailable</span>', good: false };
  }
  if (outEl.innerHTML !== _lastOut.html) outEl.innerHTML = _lastOut.html;
}

// The query the preview for `champion` at the current knobs answers: '' with
// no champion (the note), else computeShaperQuery.
function _outKey(champion) {
  return champion ? computeShaperQuery(champion, _S) : '';
}

// Debounced fetch + render. Rapid clicks coalesce into one network call, and
// whatever the previous query still had pending is cancelled.
function _refresh(champion, mode, outEl) {
  clearTimeout(_timer);
  if (_cancelAsk) _cancelAsk();
  const q = _outKey(champion);
  _timer = setTimeout(() => {
    if (q) _ask(q, outEl, 0);
    else _renderOut(outEl, null, q);
  }, _DEBOUNCE_MS);
}

// One request for query `q`; `tries` failed ones went before it.
function _ask(q, outEl, tries) {
  if (outEl.isConnected === false) return;  // the pane dropped this strip
  const ctl = new AbortController();
  let timeout = null;
  const settle = (html, final) => {
    if (_cancelAsk !== cancel) return;  // timed out or superseded already
    _cancelAsk = null;
    clearTimeout(timeout);
    _renderOut(outEl, html, q);
    if (html !== null || final) return;
    _timer = setTimeout(() => _ask(q, outEl, tries + 1),
      _RETRY_MS[Math.min(tries, _RETRY_MS.length - 1)]);
  };
  const cancel = () => {
    _cancelAsk = null;
    clearTimeout(timeout);
    ctl.abort();
  };
  _cancelAsk = cancel;
  timeout = setTimeout(() => {
    settle(null, false);
    ctl.abort();
  }, _FETCH_TIMEOUT_MS);
  fetch('/api/ds-shape?' + q, { signal: ctl.signal })
    .then((r) => {
      if (r.ok) return r.json().then((data) => settle(_linesHtml(data), false));
      releaseBody(r);
      return settle(null, r.status >= 400 && r.status < 500);
    })
    .catch(() => settle(null, false));
}

// PURE. The spoken word for an axis field ("damage" -> "Damage"): the step
// status sentence opens with it and each axis group is named by it
// (S144-U-750), so the strip says one word per axis everywhere.
export function shaperAxisWord(field) {
  const f = String(field || '');
  return f.charAt(0).toUpperCase() + f.slice(1);
}

// PURE. The sentence the strip's status region carries after one press
// (S144-U-358). `before` / `after` are the knob values around the press. A
// press that moves the level reads "<Axis> <n>", plus ", maximum" /
// ", minimum" when it lands on the bound; a press the clamp stops reads
// "<Axis> already at maximum, <n>" so the stopped press is not silent.
export function shaperStepText(field, before, after) {
  const axis = shaperAxisWord(field);
  const bound = (after >= KNOB_MAX) ? 'maximum' : ((after <= KNOB_MIN) ? 'minimum' : '');
  if (after === before) {
    return bound ? axis + ' already at ' + bound + ', ' + after : axis + ' ' + after;
  }
  return axis + ' ' + after + (bound ? ', ' + bound : '');
}

// Build one axis block: label, minus button, value, plus button. Wires the
// clamp + refresh handlers. stopPropagation mirrors the active_match.js meta
// strip so the overlay ACTIVE-mode click/contextmenu dismiss handler does not
// fire on a knob press. statusEl is the strip's one live region (S144-U-358):
// each press writes its sentence there, never into a per-axis region.
function _buildAxis(ax, champion, mode, outEl, statusEl) {
  const wrap = document.createElement('div');
  wrap.className = 'bm-shaper-axis';
  wrap.dataset.axis = ax.field;
  // S144-U-750: the axis is one group named by its word, so its level ("0")
  // is read as that axis's; the abbreviated caption below (DMG / SURV /
  // UTIL, spelled letter by letter) is that name and is not read again.
  wrap.setAttribute('role', 'group');
  wrap.setAttribute('aria-label', shaperAxisWord(ax.field));

  // BATCH A counter layout: the "- value +" counter on top, the cyan axis label
  // directly BELOW it (the operator EXAMPLE - a compact 2-row block), instead of
  // the old inline "LABEL - value +".
  const counter = document.createElement('div');
  counter.className = 'bm-shaper-counter';

  const minus = document.createElement('button');
  minus.className = 'bm-shaper-btn';
  minus.type = 'button';
  minus.textContent = '-';
  // The glyph alone names no axis: a screen reader heard "minus, button"
  // six times across the strip (S144-U-348).
  minus.setAttribute('aria-label', 'Decrease ' + ax.field);

  const val = document.createElement('span');
  val.className = 'bm-shaper-val';
  val.textContent = String(_S[ax.field]);

  const plus = document.createElement('button');
  plus.className = 'bm-shaper-btn';
  plus.type = 'button';
  plus.textContent = '+';
  plus.setAttribute('aria-label', 'Increase ' + ax.field);

  const step = (delta) => {
    const before = _S[ax.field];
    _S[ax.field] = _clampKnob(before + delta);
    val.textContent = String(_S[ax.field]);
    if (statusEl) statusEl.textContent = shaperStepText(ax.field, before, _S[ax.field]);
    _refresh(champion, mode, outEl);
  };
  minus.addEventListener('click', (e) => {
    if (e && typeof e.stopPropagation === 'function') e.stopPropagation();
    step(-1);
  });
  plus.addEventListener('click', (e) => {
    if (e && typeof e.stopPropagation === 'function') e.stopPropagation();
    step(1);
  });

  counter.appendChild(minus);
  counter.appendChild(val);
  counter.appendChild(plus);

  const label = document.createElement('span');
  label.className = 'bm-shaper-label';
  label.textContent = ax.label;
  label.setAttribute('aria-hidden', 'true');

  wrap.appendChild(counter);
  wrap.appendChild(label);
  return wrap;
}

// Remove all children of an element (idempotent render: wipe + rebuild).
function _clear(elm) {
  if (!elm) return;
  if (typeof elm.replaceChildren === 'function') {
    elm.replaceChildren();
    return;
  }
  while (elm.firstChild) elm.removeChild(elm.firstChild);
}

// Public entry: (re)build the shaper strip under rowEl for `champion` / `mode`.
// If champion differs from the tracked one, knobs reset to 0 (the snap-back on
// champion change / match end). Idempotent - wipes rowEl before rebuilding.
export function renderShaperStrip(rowEl, champion, mode) {
  if (!rowEl) return;
  if (champion !== _S.champion) {
    _S.champion = champion;
    _S.damage = 0;
    _S.survivability = 0;
    _S.utility = 0;
  }

  _clear(rowEl);

  const strip = document.createElement('div');
  strip.className = 'bm-shaper-strip';
  // BATCH A dead-counter fix: mark the strip an interactive zone so the in-game
  // overlay (rc-shell click-through) captures the cursor over the +/- buttons -
  // without it every click passed through the overlay to the game and the
  // counters never changed (clickthrough_zones.js ZONE_SELECTOR = [data-rc-zone]).
  strip.setAttribute('data-rc-zone', '');
  // S144-U-750: the three axes are one group, "Build shaper" (the row's
  // painted SHAPER label is wiped by the rebuild above, so nothing names it).
  strip.setAttribute('role', 'group');
  strip.setAttribute('aria-label', 'Build shaper');

  const out = document.createElement('div');
  out.className = 'bm-shaper-out';
  // S144-U-374: a rebuild for the query the last preview answered starts
  // from those lines, so the pane keeps its height across the repaint.
  if (_lastOut.key !== null && _lastOut.key === _outKey(champion)) out.innerHTML = _lastOut.html;

  // S144-U-358: one polite, atomic, visually hidden status region for the
  // whole strip. It starts empty, so a (re)render announces nothing; a press
  // writes one sentence ("Damage 1"). The preview lines in `out` stay silent.
  const status = document.createElement('span');
  status.className = 'bm-shaper-status';
  status.setAttribute('role', 'status');
  status.setAttribute('aria-live', 'polite');
  status.setAttribute('aria-atomic', 'true');

  AXES.forEach((ax) => {
    strip.appendChild(_buildAxis(ax, champion, mode, out, status));
  });
  strip.appendChild(status);

  rowEl.appendChild(strip);
  rowEl.appendChild(out);

  // Initial preview at the current (freshly zeroed or retained) knob state.
  _refresh(champion, mode, out);
  return strip;
}

// S144-U-359: focus carry across a host rebuild. The Active Match BUILD pane
// (active_match.js _renderAmBuildBody) wipes and rebuilds the whole pane, this
// strip included, when its input signature changes (an item buy, a rerank), so
// a focused stepper was detached and focus fell to <body> mid-game. The host
// reads the key BEFORE its wipe and hands it back AFTER the new strip is
// attached. The key is the stepper's accessible name ("Increase damage"): it
// is unique in a strip and stable across renders. Focus that is not on a
// stepper yields no key, so the host never moves focus it does not own.
export function shaperFocusKey(doc) {
  const a = doc && doc.activeElement;
  if (!a || !a.classList || typeof a.closest !== 'function') return null;
  if (!a.classList.contains('bm-shaper-btn') || !a.closest('.bm-shaper-strip')) return null;
  return a.getAttribute('aria-label') || null;
}

// Focus the stepper named `key` under rootEl, without scrolling. Returns true
// when a stepper took focus; false (and no focus change) when the key is empty
// or the rebuilt pane holds no such stepper (no champion, no strip).
export function restoreShaperFocus(rootEl, key) {
  if (!rootEl || !key || typeof rootEl.querySelectorAll !== 'function') return false;
  const btns = rootEl.querySelectorAll('.bm-shaper-strip .bm-shaper-btn');
  for (const b of btns) {
    if (b.getAttribute('aria-label') !== key) continue;
    try {
      b.focus({ preventScroll: true });
    } catch (_e) {
      b.focus();
    }
    return true;
  }
  return false;
}

// Test-only introspection of the non-persisting module state.
export function _shaperState() {
  return { champion: _S.champion, damage: _S.damage, survivability: _S.survivability, utility: _S.utility };
}
