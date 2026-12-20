// DS-Profile champion panel. Renders the LOCKED champion's DS "profile" as
// EIGHT labelled horizontal bars (Mobility / Sustain / Scaling / Waveclear /
// Range / Zone / Objective / Duel) - a one-glance read on how the operator's
// own pick is shaped along the axes the DS engine already scores. Pure
// presentation over the existing engine; no new compute lives here.
//
// Backend wire:
//   GET /api/ds-profile?champion=<slug-or-numeric>&mode=SR
//   Response: {
//     ok, champion, mode,
//     axes:[{key, label, score, pct, tier, detail,
//            slope?, trajectory?, ranged_shove?,
//            is_artillery?, controls_terrain?, pressures_structures?,
//            ramps?}],
//     elapsed_ms, cached
//   }
//   Failure: ok=false (reason "no_profile" for unknown champ) -> panel hides.
//   A 400 / 503 / network failure / timeout backs off for _DSP_FAIL_TTL_MS
//   instead of re-requesting on every render (S144-U-442).
//
// Per-axis marker tags appended to the detail chip (all share the .dsp-flag
// look alongside the legacy .dsp-traj / .dsp-shove markers):
//   scaling     -> trajectory word (up/flat/down) via .dsp-traj
//   waveclear   -> "ranged" when ranged_shove           via .dsp-shove
//   threatrange -> "artillery" when is_artillery        via .dsp-flag
//   zonecontrol -> "terrain" when controls_terrain      via .dsp-flag
//   objdamage   -> "towers" when pressures_structures   via .dsp-flag
//   extendedduel-> "ramps" when ramps                   via .dsp-flag
//
// The locked champion is read from the champ-select state (cs.my_champion,
// the operator's own numeric LCU id) and resolved to a DDragon slug via
// resolveChampNames (re-exported from cc_conditional_pressure.js).
//
// Discipline: pure ESM, ASCII only, sig-dedup gate, no DOM writes outside
// renderDsProfile(). Bar rendering mirrors the ds_sweep.js module shape
// (per-key cache + TTL, inflight guard, sig stamp). Fail-soft on null / empty
// / not-ok payloads. ASCII trajectory markers (up/flat/down) - no unicode
// arrows.

import { resolveChampNames } from './cc_conditional_pressure.js';
import { champDisplayName } from '../lib/items_index.js';
import { releaseBody } from '../lib/helpers.js';
import { dsModeForQueue } from '../lib/ds_queue_mode.js';

const _DSP_CACHE = Object.create(null);     // cacheKey -> response JSON
const _DSP_INFLIGHT = Object.create(null);  // cacheKey -> the open request
const _DSP_TS = Object.create(null);
const _DSP_FAIL = Object.create(null);      // cacheKey -> ts of last failure
const _DSP_SIG = Object.create(null);       // mount-id -> last-rendered sig
const _DSP_TTL_MS = 5 * 60 * 1000;          // matches backend TTL
// S144-U-442: the fetch half. The route answers 400 (champion missing or
// unresolved, unsupported mode) and 503 (DS engine unavailable / compute
// failed) with an error status, and none of those was remembered here:
// every render of the Active Match DS cluster re-requested the failing
// profile. A 200 whose JSON was an array or text was cached as an answer.
// A request that never answered held the in-flight flag for good, so the
// profile was never asked for again and the card stayed hidden even once
// the route recovered; a fetch that threw synchronously escaped the whole
// card render with the flag set. Now a failure (non-2xx, a body that is not
// JSON or not a JSON object, a network error, a synchronous throw, or no
// answer after _DSP_TIMEOUT_MS, aborted) is remembered per profile for
// _DSP_FAIL_TTL_MS and keeps any last good answer of the same profile, and
// only the request the in-flight slot still names may settle it. Same
// timings as the S144-U-436 / 437 / 439 / 440 / 441 DS cards.
// S144-T-2987: a JSON object that is not an answer (_isAnswer) is a failure
// too, and a stamp after now is not trusted (_within).
const _DSP_FAIL_TTL_MS = 30 * 1000;
const _DSP_TIMEOUT_MS = 15 * 1000;

function _cacheKey(champion, mode) {
  return `${champion || ""}|${(mode || "SR").toUpperCase()}`;
}

// S144-U-432: every /api/ds-profile value goes through one reader,
// dsProfileView(). The prior card coerced with `+pct` and String(): a null
// axis threw out of the render (active_match.js _amRenderDsCluster reaches
// it unguarded), a null / "abc" / true pct painted a real "0" / "1" bar, a
// pct of 150 painted a clamped "100", a truthy non-true `ok` or flag
// painted, a non-text label / detail / champion painted "[object Object]",
// a non-text trajectory read "flat", and a detail-only refetch never
// repainted.
function _isRow(r) {
  return !!r && typeof r === "object" && !Array.isArray(r);
}

function _finite(v) {
  if (typeof v === "number") return isFinite(v) ? v : null;
  if (typeof v === "string" && v.trim() !== "") {
    const x = Number(v);
    return isFinite(x) ? x : null;
  }
  return null;
}

function _text(v) {
  return typeof v === "string" ? v.trim() : "";
}

// Map a tier string onto its row modifier class. Only HIGH / MED / LOW text
// (any case) is read; anything else falls back to the neutral "med" tint so
// a partial payload still renders a bar.
function _tierClass(tier) {
  const t = _text(tier).toUpperCase();
  if (t === "HIGH") return "dsp-tier-high";
  if (t === "LOW") return "dsp-tier-low";
  return "dsp-tier-med";
}

// ASCII trajectory marker for the scaling axis. The engine sends UP/EVEN/DOWN;
// we render a short ASCII word (no unicode arrows - repo ASCII hard rule).
// Anything else is no word at all, never a guessed "flat".
function _trajWord(trajectory) {
  const t = _text(trajectory).toUpperCase();
  if (t === "UP") return "up";
  if (t === "DOWN") return "down";
  if (t === "EVEN") return "flat";
  return null;
}

// The bar value: a finite pct that rounds into 0..100, else null (the row
// is dropped, never painted as a clamped or coerced bar).
function _pct(pct) {
  const n = _finite(pct);
  if (n === null) return null;
  const r = Math.round(n);
  if (r < 0 || r > 100) return null;
  return r;
}

// Per-axis marker: the flag must be exactly true.
const _FLAG_MARKERS = {
  waveclear: ["ranged_shove", "dsp-shove", "ranged"],
  threatrange: ["is_artillery", "dsp-flag", "artillery"],
  zonecontrol: ["controls_terrain", "dsp-flag", "terrain"],
  objdamage: ["pressures_structures", "dsp-flag", "towers"],
  extendedduel: ["ramps", "dsp-flag", "ramps"],
};

function _marker(axis, key) {
  if (key === "scaling") {
    const word = _trajWord(axis.trajectory);
    return word ? { cls: "dsp-traj", word } : null;
  }
  if (!Object.prototype.hasOwnProperty.call(_FLAG_MARKERS, key)) return null;
  const [flag, cls, word] = _FLAG_MARKERS[key];
  return axis[flag] === true ? { cls, word } : null;
}

// S144-U-574: the route's detail is the engine's own token (measured over
// all 173 champions: every Waveclear detail upper-case snake, MULTI_HIT /
// FULL_AOE / ...; every Objective detail lower-case snake, sustained_dps /
// monster_bonus / ...), and the card painted it verbatim. A detail that is
// one token (letters and underscores, with an underscore or all upper case,
// or one of the run-together words below) reads as words: the measured
// tokens the plain rule gets wrong come from this map, any other token is
// lower-cased with its underscores as spaces. Free text (a space, a digit,
// a single ordinary word) is drawn as sent.
const _DETAIL_WORDS = {
  ms_steroid: "move speed boost",
  untarget_reposition: "untargetable reposition",
  spellvamp: "spell vamp",
  lifesteal: "life steal",
  duelheal: "duel heal",
  multi_hit: "multi-hit",
  full_aoe: "full AoE",
  aoe_dot: "AoE over time",
  cleave_aa: "cleave autos",
  sustained_dps: "sustained DPS",
  summon_dps: "summon DPS",
};

function _detailText(v) {
  const t = _text(v);
  if (!/^[A-Za-z]+(?:_[A-Za-z]+)*$/.test(t)) return t;
  const low = t.toLowerCase();
  if (Object.prototype.hasOwnProperty.call(_DETAIL_WORDS, low)) {
    return _DETAIL_WORDS[low];
  }
  if (t.indexOf("_") < 0 && (t.length < 2 || t !== t.toUpperCase())) return t;
  return low.replace(/_/g, " ");
}

// S144-U-574: a marker that restates its detail is not drawn: a flag
// ("artillery" + ARTILLERY on 43 champions, "terrain" + TERRAIN on 10,
// "ramp" + RAMPS on 55), and the scaling trajectory under the route's own
// phrase for that same trajectory (routes_ds_profile._scaling_phrase:
// "scales up" + UP, "falls off" + DOWN, "even" + FLAT on all 171 profiles).
// A marker that adds something ("long" + ARTILLERY) is drawn.
const _TRAJ_PHRASE = { "scales up": "up", "falls off": "down", even: "flat" };

function _restates(marker, detail) {
  if (!marker) return false;
  const d = detail.toLowerCase();
  if (marker.cls === "dsp-traj") {
    return Object.prototype.hasOwnProperty.call(_TRAJ_PHRASE, d)
      && _TRAJ_PHRASE[d] === marker.word;
  }
  return d === marker.word || `${d}s` === marker.word;
}

// The painted view of a payload, or null when there is nothing honest to
// draw: ok must be exactly true, an axis is kept only when it is an object
// with a non-empty text label and a pct that rounds into 0..100, and no
// kept axis hides the card.
export function dsProfileView(payload) {
  if (!_isRow(payload) || payload.ok !== true) return null;
  if (!Array.isArray(payload.axes)) return null;
  const rows = [];
  for (const a of payload.axes) {
    if (!_isRow(a)) continue;
    const label = _text(a.label);
    const pct = _pct(a.pct);
    if (!label || pct === null) continue;
    const key = _text(a.key);
    const detail = _detailText(a.detail);
    const marker = _marker(a, key);
    rows.push({
      key,
      label,
      pct,
      tierCls: _tierClass(a.tier),
      detail,
      marker: _restates(marker, detail) ? null : marker,
    });
  }
  if (!rows.length) return null;
  return { champ: _text(payload.champion), rows };
}

// S144-T-2987: is a stamp less than ttl old? No stamp is not, and neither is
// one after now: the wall clock stepped back, and trusting it would hold the
// profile until the clock caught up.
function _within(stamp, ttl) {
  const age = Date.now() - stamp;      // NaN when never stamped
  return age >= 0 && age < ttl;
}

// S144-T-2987: a body the route means (routes_ds_profile.py _compute): a
// profile the card can paint, or the no_profile verdict. Any other 200 is a
// failure: cached, it would hide a good profile for _DSP_TTL_MS.
function _isAnswer(data) {
  return dsProfileView(data) !== null
    || (_isRow(data) && data.ok === false && data.reason === "no_profile");
}

// Fetch + memoize. Returns nothing - caller re-renders on next tick when
// the cache lands. ``onLand`` is an optional re-render callback, fired only
// when an answer lands: a failed profile paints exactly what a pending one
// paints (the card stays hidden), so a failure (which keeps whatever the
// cache already holds) changes nothing the card paints.
export function fetchDsProfile(champion, mode, onLand) {
  if (!champion) return;
  const key = _cacheKey(champion, mode);
  if (_within(_DSP_TS[key], _DSP_TTL_MS)
      || _within(_DSP_FAIL[key], _DSP_FAIL_TTL_MS)
      || _DSP_INFLIGHT[key]) return;
  const ctl = (typeof AbortController === "function")
    ? new AbortController() : null;
  const req = { timer: null };
  _DSP_INFLIGHT[key] = req;
  // Acts once, for the request the in-flight slot still names.
  const settle = (data) => {
    if (_DSP_INFLIGHT[key] !== req) return;
    delete _DSP_INFLIGHT[key];
    if (req.timer !== null) {
      clearTimeout(req.timer);
      req.timer = null;
    }
    if (_isAnswer(data)) {
      _DSP_CACHE[key] = data;
      _DSP_TS[key] = Date.now();
      delete _DSP_FAIL[key];
      if (typeof onLand === "function") onLand();
    } else {
      _DSP_FAIL[key] = Date.now();
    }
  };
  req.timer = setTimeout(() => {
    req.timer = null;
    if (_DSP_INFLIGHT[key] !== req) return;
    // Abort first: the rejection it causes lands after settle() below and
    // finds the slot already cleared.
    if (ctl) ctl.abort();
    settle(null);
  }, _DSP_TIMEOUT_MS);
  const qs = new URLSearchParams({
    champion: String(champion),
    mode: String(mode || "SR").toUpperCase(),
  });
  const opts = { cache: "no-store" };
  if (ctl) opts.signal = ctl.signal;
  let sent;
  try {
    sent = fetch("/api/ds-profile?" + qs.toString(), opts);
  } catch (_e) {
    sent = Promise.reject(_e);
  }
  Promise.resolve(sent)
    .then((r) => (r && r.ok ? r.json() : releaseBody(r)))
    .then((data) => settle(data), () => settle(null))
    .catch(() => {});
}

export function getCachedDsProfile(champion, mode) {
  return _DSP_CACHE[_cacheKey(champion, mode)] || null;
}

export function getDsProfileCacheCount() {
  return Object.keys(_DSP_CACHE).length;
}

// Signature for the sig-dedup gate: the painted view itself, so a refetch
// that changes only values the card drops (score, slope) does not repaint
// and every change the card would show (a detail, a marker) does.
function _signature(view) {
  return view ? JSON.stringify(view) : "_empty";
}

// HTML-escape the small free-form strings (champion display name, detail chip)
// the backend passes through. Mirrors the defensive escaping the sibling
// champ-select panels use before innerHTML.
function _esc(s) {
  return String(s == null ? "" : s)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

// Build a single axis row from a kept view row. Returns an HTML string. The
// fill width is the row's pct; the row carries the tier modifier class; the
// marker word (trajectory or flag) follows the detail.
function _axisRow(row) {
  const extra = row.marker
    ? `<span class="${row.marker.cls}">${_esc(row.marker.word)}</span>` : "";
  return (
    `<div class="dsp-row ${row.tierCls}">`
    + `<span class="dsp-label">${_esc(row.label)}</span>`
    + `<span class="dsp-track">`
    + `<span class="dsp-fill" style="width:${row.pct}%"></span>`
    + `</span>`
    + `<span class="dsp-val">${row.pct}</span>`
    + `<span class="dsp-detail">${_esc(row.detail)}${extra}</span>`
    + `</div>`
  );
}

// Render the profile card into the provided element. payload is the backend
// response (may be null on cold-load). Hides when dsProfileView() keeps
// nothing.
export function renderDsProfile(blockEl, payload) {
  if (!blockEl) return;
  const sigKey = blockEl.id || "_dsp_default";
  const view = dsProfileView(payload);
  // S144-U-431: the header names the champion by its DDragon display name
  // ("MonkeyKing" -> "Wukong"), the way the champ-select cards do
  // (S144-U-318). The view keeps the slug (a key); the display name is read
  // here and keys the repaint too, so a champion index that lands after the
  // first paint replaces the slug.
  const champName = view && view.champ ? champDisplayName(view.champ) : "";
  const sig = `${_signature(view)}|${champName}`;
  // S144-U-427: renderDsProfileForChampSelect() and active_match.js
  // _amRenderDsCluster hide this card themselves, without a render() call.
  // Skip only when the card already shows what this payload paints, so the
  // same champion coming back with the same cached profile brings it back.
  const hide = view === null;
  if (_DSP_SIG[sigKey] === sig && blockEl.hidden === hide) return;
  _DSP_SIG[sigKey] = sig;

  if (hide) {
    blockEl.hidden = true;
    return;
  }
  blockEl.hidden = false;

  blockEl.innerHTML = (
    `<div class="dsp-head">`
    + `<span class="dsp-head-title">DS profile</span>`
    + `<span class="dsp-head-sub">${_esc(champName)}</span>`
    + `</div>`
    + view.rows.map(_axisRow).join("")
  );
}

// Champ-select entry point. Mirrors renderDsSweepForChampSelect(cs): read the
// LOCKED champion from the champ-select state, resolve its slug, fetch the SR
// profile, render the cached payload. ``blockId`` defaults to the
// Suggestions-card mount but is overridable for tests.
export function renderDsProfileForChampSelect(cs, blockId) {
  const block = document.getElementById(blockId || "csv-sugg-ds-profile");
  if (!block) return;
  const myId = (cs && (cs.my_champion | 0)) || 0;
  if (myId <= 0) {
    block.hidden = true;
    return;
  }
  const names = resolveChampNames([myId]);
  if (!names.length) {
    // CHAMPS index not yet loaded - keep hidden, resolves next tick.
    block.hidden = true;
    return;
  }
  const champ = names[0];
  // S144-U-677: the mode of the game cs describes (Active Match passes the
  // live game's queue_id), not a fixed SR.
  const mode = dsModeForQueue(cs.queue_id);
  fetchDsProfile(champ, mode, _dspOnLand);
  const payload = getCachedDsProfile(champ, mode);
  renderDsProfile(block, payload);
}

// Re-render hook fired when a fetch lands. The orchestrator wires the real
// champ-select scheduler in champ_select.js; this module-local default is a
// no-op so the panel is safe to import standalone (tests + cold mount).
let _dspScheduleRender = null;
function _dspOnLand() {
  if (typeof _dspScheduleRender === "function") _dspScheduleRender();
}
export function setDsProfileScheduler(fn) {
  _dspScheduleRender = (typeof fn === "function") ? fn : null;
}

// Reset helper for tests (clears in-memory cache, open request timers,
// failure back-offs + sig stamps).
export function _resetDsProfile() {
  for (const k of Object.keys(_DSP_CACHE))    delete _DSP_CACHE[k];
  for (const k of Object.keys(_DSP_INFLIGHT)) {
    const req = _DSP_INFLIGHT[k];
    if (req && req.timer !== null) clearTimeout(req.timer);
    delete _DSP_INFLIGHT[k];
  }
  for (const k of Object.keys(_DSP_TS))       delete _DSP_TS[k];
  for (const k of Object.keys(_DSP_FAIL))     delete _DSP_FAIL[k];
  for (const k of Object.keys(_DSP_SIG))      delete _DSP_SIG[k];
}

export const __test = {
  _cacheKey,
  _tierClass,
  _trajWord,
  _pct,
  _signature,
  _axisRow,
  _esc,
  _DSP_TTL_MS,
  _DSP_FAIL_TTL_MS,
  _DSP_TIMEOUT_MS,
};
