// DS engine-knobs control panel (competitor lift #1,
// docs/_archive/COMPETITOR_LIFT_2026-05-30.md "Lift 1", lolsolved.gg engine-knobs
// UX). A control strip above a compact ranked-rows list for the LOCKED
// champion: the operator overrides enemy armor / enemy MR / gold cap and
// the DS DPS ranking re-ranks for that chosen fight model, instead of
// accepting the single auto-resolved enemy curve.
//
// Backend wire:
//   GET /api/ds-knobs?champion=<champ>&mode=SR[&items=][&target_armor=]
//       [&target_mr=][&budget=][&level=11]
//   Response: {
//     ok, champion, knobs:{target_armor, target_mr, budget, level, mode,
//                          armor_source, mr_source},
//     rows:[{item_id, name, delta_dps, new_dps, gold, scorer}],
//     count, elapsed_ms, cached
//   }
//
// FOUR knobs: armor / MR / gold-cap + fight-length (item 219 C follow-up).
// Fight length (seconds) reweights the ranking by total damage over a fight
// of that length (burst + sustained): short fights favor burst items, long
// fights favor sustained-DPS items. Blank fight length = no reweight (pure
// delta-DPS ranking). Each knob maps to an existing rank_items arg.
//
// The locked champion comes from cs.my_champion (numeric LCU championId)
// resolved via resolveChampNames (re-exported from
// cc_conditional_pressure.js). Mode comes from cs.queue_id through the shared
// table in ../lib/ds_queue_mode.js (S144-U-682).
//
// Discipline: pure ESM, ASCII only, sig-dedup gate on the rows render, no
// DOM writes outside renderDsKnobs(). Knob-change re-fetches are debounced.
// Mirrors the cc_conditional_pressure.js pattern.

import { resolveChampNames } from './cc_conditional_pressure.js';
import { releaseBody } from '../lib/helpers.js';
import { dsModeForQueue } from '../lib/ds_queue_mode.js';

const _DSK_CACHE = Object.create(null);     // cacheKey -> response JSON
const _DSK_INFLIGHT = Object.create(null);  // cacheKey -> the open request
const _DSK_TS = Object.create(null);
const _DSK_FAIL = Object.create(null);      // cacheKey -> ts of last failure
const _DSK_SIG = Object.create(null);
const _DSK_TTL_MS = 5 * 60 * 1000;          // matches backend TTL
const _DSK_DEBOUNCE_MS = 350;

// S144-U-437: the fetch half, shared by this card and the overlay
// fight-model pane (overlay_ds_controls.js). The route answers 400 (champion
// missing, unsupported mode) and 503 (DS engine unavailable / compute
// failed) with an error status, and none of those was cached here: both
// cards read "resolving fight model..." for good, onLand never fired, and
// every render re-requested the failing route. A request that never
// answered held the in-flight flag for good (never retried). Now a failure
// (non-2xx, a body that is not JSON or not a JSON object, a network error
// or a synchronous fetch throw, or no answer after _DSK_TIMEOUT_MS, aborted)
// is remembered for _DSK_FAIL_TTL_MS, repaints the card, and only the
// request the in-flight slot still names may settle it. The timeout matches
// ds_relscore.js: both run the in-process rank_items compute, and the route
// caches its answer before it writes it, so a retry after an aborted
// compute lands from the server cache.
// S144-T-2987: a JSON object that is not an answer (_isAnswer) is a failure
// too, and a stamp after now is not trusted (_within).
const _DSK_FAIL_TTL_MS = 30 * 1000;
const _DSK_TIMEOUT_MS = 15 * 1000;

// S144-U-438: who a settled request repaints. The in-flight slot used to
// keep only the onLand of the FIRST caller for a key, so a second host
// asking for the same key while it was open (the dashboard card and the
// overlay pane share this fetch) was never repainted when it landed; and
// renderDsKnobs handed in a closure over the cs of the render that STARTED
// the request, so an answer for an older build repainted the card with
// that build's rows over the current one. Now every distinct onLand handed
// in while a key is open is called once on settle (a throwing one cannot
// skip the rest), and each card hands in one stable repaint that reads its
// LATEST cs (card -> { cs, repaint }).
let _dskHosts = new WeakMap();

// Per-champion operator knob state. Persists across re-renders so a state
// tick does not wipe a knob the operator just set. null => use auto / no-cap
// / no-reweight.
const _DSK_KNOBS = Object.create(null);     // champ -> {armor, mr, budget, fight_length}

// queue_id -> DS mode: dsModeForQueue (../lib/ds_queue_mode.js), the one
// table every DS card reads (S144-U-682). The card's own copy read
// `queueId | 0`, so a junk 450.5 or [1750] asked ARAM / ARENA where the
// statcheck card beside it asked SR.

const _DSK_LEVEL = 11;

// S144-U-675: the level the card asks at - the operator's live champion
// level when Active Match passes one (cs.live_level, active_match.js
// _amDsSyntheticCs), else _DSK_LEVEL. The route scores the champion and the
// auto-resolved enemy resists at that level. Anything that is not an
// integer 1..18 keeps _DSK_LEVEL.
function _levelFor(cs) {
  const lv = cs ? cs.live_level : null;
  return (Number.isInteger(lv) && lv >= 1 && lv <= 18) ? lv : _DSK_LEVEL;
}

let _dskDebounceTimer = null;
let _dskWired = false;        // control-strip listeners attached once per block

function _knobsFor(champ) {
  if (!_DSK_KNOBS[champ]) {
    _DSK_KNOBS[champ] = { armor: null, mr: null, budget: null, fight_length: null };
  }
  return _DSK_KNOBS[champ];
}

function _numOrNull(raw) {
  if (raw === null || raw === undefined) return null;
  const s = String(raw).trim();
  if (!s) return null;
  const n = Number(s);
  return Number.isFinite(n) ? n : null;
}

function _cacheKey(champ, mode, items, knobs, level) {
  return [
    champ,
    mode,
    (items || []).slice().sort().join(","),
    knobs.armor === null ? "" : knobs.armor,
    knobs.mr === null ? "" : knobs.mr,
    knobs.budget === null ? "" : knobs.budget,
    knobs.fight_length === null ? "" : knobs.fight_length,
    level,
  ].join("|");
}

function _buildUrl(champ, mode, items, knobs, level) {
  const p = new URLSearchParams({ champion: champ, mode, level: String(level) });
  if ((items || []).length) p.set("items", items.join(","));
  if (knobs.armor !== null) p.set("target_armor", String(knobs.armor));
  if (knobs.mr !== null) p.set("target_mr", String(knobs.mr));
  if (knobs.budget !== null) p.set("budget", String(knobs.budget));
  if (knobs.fight_length !== null) p.set("fight_length", String(knobs.fight_length));
  return "/api/ds-knobs?" + p.toString();
}

function _isPayload(data) {
  return !!data && typeof data === "object" && !Array.isArray(data);
}

// S144-T-2987: is a stamp less than ttl old? No stamp is not, and neither is
// one after now: the wall clock stepped back, and trusting it would hold the
// key until the clock caught up.
function _within(stamp, ttl) {
  const age = Date.now() - stamp;      // NaN when never stamped
  return age >= 0 && age < ttl;
}

// S144-T-2987: a body the route means (routes_ds_knobs.py _compute): a rows
// list with at least one row that names an item, a list with no rows in it,
// or a known terminal reason. Any other 200 is a failure: cached, it would
// replace good rows on both fight-model cards for _DSK_TTL_MS.
function _isAnswer(data) {
  const state = knobRowsState(data, false);
  if (state === "rows") return data.rows.some(_namesItem);
  if (state === "no_rows") return data.ok === false || Array.isArray(data.rows);
  return state === "build_complete";
}

export function fetchDsKnobs(champ, mode, items, knobs, level, onLand) {
  if (!champ) return;
  const key = _cacheKey(champ, mode, items, knobs, level);
  const open = _DSK_INFLIGHT[key];
  if (open) {
    if (typeof onLand === "function" && !open.onLands.includes(onLand)) {
      open.onLands.push(onLand);
    }
    return;
  }
  if (_within(_DSK_TS[key], _DSK_TTL_MS)
      || _within(_DSK_FAIL[key], _DSK_FAIL_TTL_MS)) return;
  const ctl = (typeof AbortController === "function")
    ? new AbortController() : null;
  const req = { timer: null, onLands: [] };
  if (typeof onLand === "function") req.onLands.push(onLand);
  _DSK_INFLIGHT[key] = req;
  // Runs once, for the request the in-flight slot still names.
  const settle = (data) => {
    if (_DSK_INFLIGHT[key] !== req) return;
    delete _DSK_INFLIGHT[key];
    if (req.timer !== null) {
      clearTimeout(req.timer);
      req.timer = null;
    }
    if (_isAnswer(data)) {
      _DSK_CACHE[key] = data;
      _DSK_TS[key] = Date.now();
      delete _DSK_FAIL[key];
    } else {
      // A failure keeps any last good answer in _DSK_CACHE (same key, same
      // knobs, so its rows stay honest) and backs off.
      _DSK_FAIL[key] = Date.now();
    }
    // Every caller that asked while this request was open, once each; the
    // first throw is re-raised only after the rest have repainted.
    let thrown = null;
    for (const fn of req.onLands) {
      try {
        fn();
      } catch (e) {
        if (thrown === null) thrown = e;
      }
    }
    if (thrown !== null) throw thrown;
  };
  req.timer = setTimeout(() => {
    req.timer = null;
    if (_DSK_INFLIGHT[key] !== req) return;
    // Abort first: the rejection it causes lands after settle() below and
    // finds the slot already cleared, and a throwing onLand cannot skip it.
    if (ctl) ctl.abort();
    settle(null);
  }, _DSK_TIMEOUT_MS);
  const opts = { cache: "no-store" };
  if (ctl) opts.signal = ctl.signal;
  let sent;
  try {
    sent = fetch(_buildUrl(champ, mode, items, knobs, level), opts);
  } catch (_e) {
    sent = Promise.reject(_e);
  }
  Promise.resolve(sent)
    .then((r) => (r && r.ok ? r.json() : releaseBody(r)))
    .then((data) => settle(data), () => settle(null))
    .catch(() => {});
}

export function getCachedDsKnobs(champ, mode, items, knobs, level) {
  return _DSK_CACHE[_cacheKey(champ, mode, items, knobs, level)] || null;
}

// True while the last request for this key failed and nothing newer landed.
export function dsKnobsFailed(champ, mode, items, knobs, level) {
  return typeof _DSK_FAIL[_cacheKey(champ, mode, items, knobs, level)]
    === "number";
}

// S144-U-437: the one line both fight-model cards paint when they hold no
// rows, by state. A landed ok:false answer used to read "resolving fight
// model..." for its whole cache life (this card) or "no items rank under
// this fight model" whatever its reason (the overlay pane); a failed route
// read "resolving" for good on both.
export const KNOB_EMPTY_LINES = Object.freeze({
  resolving: "resolving fight model...",
  failed: "fight model not available",
  no_rows: "no items rank under this fight model",
  build_complete: "build complete - no open slot to rank",
  absent: "fight model not available",
});

// The rows state of a cached payload (or null) and the key's failure flag:
// "rows" (ok === true with at least one row), "no_rows" (ok === true with
// none, or the route's own no_rows reason), "build_complete", "absent" (any
// other landed answer, a truthy non-true ok included), "failed" (nothing
// landed and the last request failed) or "resolving".
export function knobRowsState(payload, failed) {
  if (!_isPayload(payload)) return failed ? "failed" : "resolving";
  if (payload.ok === true) {
    const rows = Array.isArray(payload.rows) ? payload.rows : [];
    return rows.length ? "rows" : "no_rows";
  }
  if (payload.ok === false && payload.reason === "no_rows") return "no_rows";
  if (payload.ok === false && payload.reason === "build_complete") {
    return "build_complete";
  }
  return "absent";
}

export function getDsKnobsCacheCount() {
  return Object.keys(_DSK_CACHE).length;
}

function _signature(payload, failed) {
  const state = knobRowsState(payload, failed);
  if (state !== "rows") return `_${state}`;
  const k = payload.knobs || {};
  const rows = Array.isArray(payload.rows) ? payload.rows : [];
  const head = `${k.target_armor || 0}/${k.target_mr || 0}/${k.budget || 0}`;
  return head + "#" + knobRowsSig(rows);
}

function _goldLabel(g) {
  const n = +g || 0;
  return n >= 1000 ? `${(n / 1000).toFixed(1)}k` : String(n);
}

// HTML-escape free-form strings (item / champ names) before innerHTML.
// Mirrors the local _esc pattern in ds_matchup.js / ds_profile.js.
function _esc(s) {
  return String(s == null ? "" : s)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

// S144-U-413: a number field of a ranked row, or null when it is not a
// finite number (null, "", "abc", an object, NaN). A numeric string still
// reads, as the old unary + did; "" and null no longer read as 0.
function _finite(v) {
  if (typeof v === "number") return Number.isFinite(v) ? v : null;
  if (typeof v !== "string" || !v.trim()) return null;
  const n = Number(v);
  return Number.isFinite(n) ? n : null;
}

// A row's item name, else "Item <id>", else "" when it names no item.
function _rowItemName(row) {
  if (typeof row.name === "string" && row.name.trim()) return row.name.trim();
  const id = typeof row.item_id === "string" ? row.item_id.trim()
    : (typeof row.item_id === "number" && Number.isFinite(row.item_id)
      ? String(row.item_id) : "");
  return id ? `Item ${id}` : "";
}

function _namesItem(r) {
  return !!r && typeof r === "object" && _rowItemName(r) !== "";
}

// The list name both fight-model cards give their ranked rows (S144-U-413).
export const KNOB_ROWS_LABEL = "Items ranked by DPS gain for this fight model";

// S144-U-413: one ranked row's painted and spoken parts, shared by this card
// and the overlay fight-model pane (overlay_ds_controls.js) so the two never
// drift. A value that is not a finite number paints "-" and is spoken "not
// available" (it used to paint "+0" / "0g", a false zero gain or a free
// item); a negative gain paints "-4", not "+-4"; a nameless row reads
// "Item <id>" or "Unknown item", never a bare id or "[object Object]". The
// spoken run carries the units the painted cells leave out ("plus 11 DPS",
// "3333 gold" where the cell reads "3.3kg").
export function knobRowParts(r) {
  const row = r && typeof r === "object" ? r : {};
  const name = _rowItemName(row) || "Unknown item";
  const d = _finite(row.delta_dps);
  const n = d === null ? null : Math.round(d);
  let delta = "-";
  let deltaSaid = "DPS gain not available";
  if (n !== null && n > 0) { delta = `+${n}`; deltaSaid = `plus ${n} DPS`; }
  else if (n !== null && n < 0) { delta = `-${-n}`; deltaSaid = `minus ${-n} DPS`; }
  else if (n !== null) { delta = "0"; deltaSaid = "no DPS gain"; }
  const g = _finite(row.gold);
  const ok = g !== null && g >= 0;
  return {
    name,
    delta,
    deltaNa: n === null,
    gold: ok ? `${_goldLabel(g)}g` : "-",
    said: `, ${deltaSaid}, ${ok ? `${Math.round(g)} gold` : "gold not available"}`,
  };
}

// S144-U-414: the rows part of both fight-model cards' paint-skip
// signature. It keys each row on what knobRowParts paints and speaks (name,
// gain, gold and the spoken run), so a refreshed ranking that changes only a
// row's name, its gold, or its gain from not-a-number to a number that
// rounds to 0 repaints. The old key (item_id plus the rounded gain, with
// null read as 0) skipped those and left the stale row on screen.
export function knobRowsSig(rows) {
  const list = Array.isArray(rows) ? rows : [];
  if (!list.length) return "_norows";
  return JSON.stringify(list.map((r) => {
    const k = knobRowParts(r);
    return [k.name, k.delta, k.gold, k.said];
  }));
}

// S144-U-413: the rows box is a named list only while it holds rows; the
// empty / resolving message is not announced as a list.
export function markKnobRowsList(el, hasRows) {
  if (!el) return;
  if (hasRows) {
    el.setAttribute("role", "list");
    el.setAttribute("aria-label", KNOB_ROWS_LABEL);
  } else {
    el.removeAttribute("role");
    el.removeAttribute("aria-label");
  }
}

function _rowsHtml(payload, failed) {
  const state = knobRowsState(payload, failed);
  if (state !== "rows") {
    return `<div class="dsk-empty">${KNOB_EMPTY_LINES[state]}</div>`;
  }
  const rows = payload.rows;
  // S144-U-413: the painted delta and gold are aria-hidden; one visually
  // hidden run speaks them in words after the item name.
  return rows.map((r) => {
    const k = knobRowParts(r);
    return (
      `<div class="dsk-row" role="listitem">`
      + `<span class="dsk-item">${_esc(k.name)}</span>`
      + `<span class="dsk-delta${k.deltaNa ? " is-na" : ""}" aria-hidden="true">${k.delta}</span>`
      + `<span class="dsk-gold" aria-hidden="true">${k.gold}</span>`
      + `<span class="dsk-sr">${_esc(k.said)}</span>`
      + `</div>`
    );
  }).join("");
}

function _stripHtml(champ, knobs, resolved) {
  // Inputs show the operator override when set, else the resolved auto
  // value as a placeholder so the field reads as "auto: 80".
  // S144-T-2987: only a finite number is written into the markup.
  const ra = (resolved ? _finite(resolved.target_armor) : null) ?? "";
  const rm = (resolved ? _finite(resolved.target_mr) : null) ?? "";
  const av = knobs.armor === null ? "" : knobs.armor;
  const mv = knobs.mr === null ? "" : knobs.mr;
  const bv = knobs.budget === null ? "" : knobs.budget;
  const fv = knobs.fight_length === null ? "" : knobs.fight_length;
  return (
    `<div class="dsk-head">`
    + `<span class="dsk-head-title">Fight model</span>`
    + `<span class="dsk-head-sub">re-rank ${_esc(champ)} for a chosen target</span>`
    + `</div>`
    + `<div class="dsk-strip">`
    + `<label class="dsk-knob"><span>Enemy armor</span>`
    + `<input type="number" id="dsk-armor" min="0" max="500" step="5"`
    + ` value="${av}" placeholder="auto ${ra}"></label>`
    + `<label class="dsk-knob"><span>Enemy MR</span>`
    + `<input type="number" id="dsk-mr" min="0" max="500" step="5"`
    + ` value="${mv}" placeholder="auto ${rm}"></label>`
    + `<label class="dsk-knob"><span>Gold cap</span>`
    + `<input type="number" id="dsk-budget" min="0" max="20000" step="250"`
    + ` value="${bv}" placeholder="none"></label>`
    + `<label class="dsk-knob"><span>Fight length (s)</span>`
    + `<input type="number" id="dsk-fight-length" min="0" max="120" step="0.5"`
    + ` value="${fv}" placeholder="auto"></label>`
    + `</div>`
    + `<div class="dsk-rows" id="dsk-rows"></div>`
  );
}

// Render the DS knobs panel into the provided element from champ-select
// state cs. Reads cs.my_champion (numeric) + cs.queue_id. Hidden until a
// champion is locked.
export function renderDsKnobs(blockEl, cs) {
  if (!blockEl) return;
  cs = cs || {};
  // S144-U-438: remember this card's latest cs; its one repaint reads it.
  let hostRec = _dskHosts.get(blockEl);
  if (!hostRec) {
    const rec = { cs, repaint: null };
    rec.repaint = () => renderDsKnobs(blockEl, rec.cs);
    _dskHosts.set(blockEl, rec);
    hostRec = rec;
  }
  hostRec.cs = cs;
  const myId = (cs.my_champion | 0);
  if (myId <= 0) {
    blockEl.hidden = true;
    _dskWired = false;
    return;
  }
  const names = resolveChampNames([myId]);
  const champ = names.length ? names[0] : "";
  if (!champ) {
    // CHAMPS index not yet loaded - keep hidden, resolves next tick.
    blockEl.hidden = true;
    return;
  }
  const mode = dsModeForQueue(cs.queue_id);
  const items = (cs.my_owned_items || cs.owned_items || [])
    .map((x) => String(x)).filter(Boolean);
  const knobs = _knobsFor(champ);

  // Kick a fetch with the current knob state; re-render on land off this
  // card's latest cs (S144-U-438), never the cs that started the request.
  const level = _levelFor(cs);
  fetchDsKnobs(champ, mode, items, knobs, level, hostRec.repaint);
  const payload = getCachedDsKnobs(champ, mode, items, knobs, level);
  const failed = dsKnobsFailed(champ, mode, items, knobs, level);

  // Build the control strip once (or when the champion changes); wiring
  // listeners every tick would stack handlers.
  const wantChamp = blockEl.getAttribute("data-dsk-champ");
  if (!_dskWired || wantChamp !== champ) {
    blockEl.hidden = false;
    const resolved = payload && payload.knobs ? payload.knobs : null;
    blockEl.innerHTML = _stripHtml(champ, knobs, resolved);
    blockEl.setAttribute("data-dsk-champ", champ);
    _wireStrip(blockEl, cs, champ);
    _dskWired = true;
    _DSK_SIG[blockEl.id || "_dsk_default"] = null;  // force first rows paint
  }
  blockEl.hidden = false;

  // Sig-dedup the rows paint only (the strip is static between champ
  // changes). Update auto placeholders if the resolved values arrived.
  const sigKey = blockEl.id || "_dsk_default";
  const sig = _signature(payload, failed);
  if (_DSK_SIG[sigKey] === sig) return;
  _DSK_SIG[sigKey] = sig;

  const rowsEl = blockEl.querySelector("#dsk-rows");
  if (rowsEl) {
    rowsEl.innerHTML = _rowsHtml(payload, failed);
    markKnobRowsList(rowsEl, !!rowsEl.querySelector(".dsk-row"));
  }
  if (payload && payload.knobs) _refreshPlaceholders(blockEl, payload.knobs, knobs);
}

function _refreshPlaceholders(blockEl, resolved, knobs) {
  const a = blockEl.querySelector("#dsk-armor");
  const m = blockEl.querySelector("#dsk-mr");
  const armor = _finite(resolved.target_armor);
  const mr = _finite(resolved.target_mr);
  if (a && knobs.armor === null && armor !== null) a.placeholder = `auto ${armor}`;
  if (m && knobs.mr === null && mr !== null) m.placeholder = `auto ${mr}`;
}

function _wireStrip(blockEl, cs, champ) {
  const onChange = () => {
    const knobs = _knobsFor(champ);
    const a = blockEl.querySelector("#dsk-armor");
    const m = blockEl.querySelector("#dsk-mr");
    const b = blockEl.querySelector("#dsk-budget");
    const f = blockEl.querySelector("#dsk-fight-length");
    knobs.armor = a ? _numOrNull(a.value) : null;
    knobs.mr = m ? _numOrNull(m.value) : null;
    knobs.budget = b ? _numOrNull(b.value) : null;
    knobs.fight_length = f ? _numOrNull(f.value) : null;
    if (_dskDebounceTimer) clearTimeout(_dskDebounceTimer);
    _dskDebounceTimer = setTimeout(() => {
      // Force a fresh rows paint after a knob change, off the card's LATEST
      // cs (S144-U-438): the strip is wired once per champion, so the cs
      // captured here is the build the champion was locked with.
      _DSK_SIG[blockEl.id || "_dsk_default"] = null;
      const rec = _dskHosts.get(blockEl);
      renderDsKnobs(blockEl, rec ? rec.cs : cs);
    }, _DSK_DEBOUNCE_MS);
  };
  ["dsk-armor", "dsk-mr", "dsk-budget", "dsk-fight-length"].forEach((id) => {
    const el = blockEl.querySelector("#" + id);
    if (el) el.addEventListener("input", onChange);
  });
}

// Reset helper for tests (clears in-memory cache + knob state + sig stamps).
export function _resetDsKnobs() {
  for (const k of Object.keys(_DSK_CACHE))    delete _DSK_CACHE[k];
  for (const k of Object.keys(_DSK_INFLIGHT)) {
    const req = _DSK_INFLIGHT[k];
    if (req && req.timer !== null) clearTimeout(req.timer);
    delete _DSK_INFLIGHT[k];
  }
  for (const k of Object.keys(_DSK_TS))       delete _DSK_TS[k];
  for (const k of Object.keys(_DSK_FAIL))     delete _DSK_FAIL[k];
  for (const k of Object.keys(_DSK_SIG))      delete _DSK_SIG[k];
  for (const k of Object.keys(_DSK_KNOBS))    delete _DSK_KNOBS[k];
  _dskWired = false;
  _dskHosts = new WeakMap();
  if (_dskDebounceTimer) clearTimeout(_dskDebounceTimer);
  _dskDebounceTimer = null;
}

export const __test = {
  _cacheKey,
  _signature,
  _modeForQueue: dsModeForQueue,
  _levelFor,
  _numOrNull,
  _goldLabel,
  _finite,
  _buildUrl,
  _DSK_TTL_MS,
  _DSK_FAIL_TTL_MS,
  _DSK_TIMEOUT_MS,
};
