// DS relative-score bar panel (competitor lift #3,
// docs/_archive/COMPETITOR_LIFT_2026-05-30.md "Lift 3", Aggregator P relative-score
// bars). A READ-ONLY ranked bar list for the LOCKED champion: each row is
// an item name + a horizontal bar filled to that item's DPS delta as a
// percent of the best item, with the percent label. NO control inputs -
// this is a relative-power view, not the operator-knob surface
// (/api/ds-knobs -> ds_knobs.js owns the knobs).
//
// This is the long-HELD competitor lift #3 surface: item 200 deleted the
// old DS-top-picks render row, so the relative-score bar needed a NEW home.
// It ships as its OWN champ-select panel - the same pattern the 4 item-219
// lifts used.
//
// Backend wire:
//   GET /api/ds-relscore?champion=<champ>&mode=SR[&items=][&level=11]
//   Response: {
//     ok, champion, target:{armor, mr, level, mode},
//     rows:[{item_id, name, delta_dps, score_pct, gold}],
//     count, elapsed_ms, cached
//   }
//
// The locked champion comes from cs.my_champion (numeric LCU championId)
// resolved via resolveChampNames (re-exported from
// cc_conditional_pressure.js). Mode comes from cs.queue_id.
//
// Discipline: pure ESM, ASCII only, sig-dedup gate on the render, no DOM
// writes outside renderDsRelscore(). Mirrors the ds_knobs.js /
// cc_conditional_pressure.js fetch discipline.

import { resolveChampNames } from './cc_conditional_pressure.js';

const _DSR_CACHE = Object.create(null);     // cacheKey -> response JSON
const _DSR_INFLIGHT = Object.create(null);
const _DSR_TS = Object.create(null);
const _DSR_SIG = Object.create(null);
const _DSR_TTL_MS = 5 * 60 * 1000;          // matches backend TTL

// queue_id -> DS mode (mirrors ds_knobs.js _DSK_MODE_MAP).
const _DSR_MODE_MAP = {
  450: "ARAM", 920: "ARAM", 2400: "ARAM",
  1750: "ARENA", 1700: "ARENA", 1710: "ARENA",
  400: "SR", 420: "SR", 430: "SR", 440: "SR",
  830: "SR", 840: "SR", 850: "SR",
};

const _DSR_LEVEL = 11;

function _modeForQueue(queueId) {
  return _DSR_MODE_MAP[queueId | 0] || "SR";
}

function _cacheKey(champ, mode, items, level) {
  return [
    champ,
    mode,
    (items || []).slice().sort().join(","),
    level,
  ].join("|");
}

function _buildUrl(champ, mode, items, level) {
  const p = new URLSearchParams({ champion: champ, mode, level: String(level) });
  if ((items || []).length) p.set("items", items.join(","));
  return "/api/ds-relscore?" + p.toString();
}

export function fetchDsRelscore(champ, mode, items, level, onLand) {
  if (!champ) return;
  const key = _cacheKey(champ, mode, items, level);
  const fresh = _DSR_CACHE[key] && _DSR_TS[key]
                && (Date.now() - _DSR_TS[key]) < _DSR_TTL_MS;
  if (fresh || _DSR_INFLIGHT[key]) return;
  _DSR_INFLIGHT[key] = true;
  fetch(_buildUrl(champ, mode, items, level), { cache: "no-store" })
    .then((r) => (r.ok ? r.json() : null))
    .then((data) => {
      _DSR_INFLIGHT[key] = false;
      if (data) {
        _DSR_CACHE[key] = data;
        _DSR_TS[key] = Date.now();
        if (typeof onLand === "function") onLand();
      }
    })
    .catch(() => { _DSR_INFLIGHT[key] = false; });
}

export function getCachedDsRelscore(champ, mode, items, level) {
  return _DSR_CACHE[_cacheKey(champ, mode, items, level)] || null;
}

export function getDsRelscoreCacheCount() {
  return Object.keys(_DSR_CACHE).length;
}

// S144-U-435: every /api/ds-relscore value goes through one reader.
// Before it, the card read `ok` truthily and coerced with `+v`: ok "false"
// painted its rows, a null / "" / "abc" score_pct painted a real "0" with a
// bar and true a "1", 150 a clamped full "100" bar, a real negative score
// (an item that LOWERS DPS: the route sends delta / top * 100, never clamped)
// a false "0", a null / "abc" gold "0g", true "1g", a non-text name
// "[object Object]", a null row threw a TypeError out of renderDsRelscore
// (and so out of active_match.js _amRenderDsCluster, which calls it
// unguarded), a cached terminal ok:false (build_full / no_rows, served 200
// and cached by the route) read "resolving relative power..." forever, and
// a refetch that changed only a name or a gold figure never repainted.
const _EMPTY = "-";
const _SR_ABSENT = "not available";
const _PCT_FLOOR = -99;     // the lowest rounded score the 3-char label holds
const _GOLD_CEIL = 99999;   // no shop item costs more; above it is junk

// Terminal ok:false states the route serves 200 (and so caches): reason text
// -> the line the card paints. Read by own key only.
const _DSR_REASONS = {
  no_rows: "no items rank for this build",
  build_full: "build full - no open slot to rank",
};
const _NOT_AVAILABLE = "relative power not available";
const _RESOLVING = "resolving relative power...";

function _finite(v) {
  if (typeof v === "number") return isFinite(v) ? v : null;
  if (typeof v === "string" && v.trim() !== "") {
    const x = Number(v);
    return isFinite(x) ? x : null;
  }
  return null;
}

function _isRow(r) {
  return !!r && typeof r === "object" && !Array.isArray(r);
}

function _text(v) {
  return typeof v === "string" ? v.trim() : "";
}

function _own(map, key) {
  return Object.prototype.hasOwnProperty.call(map, key) ? map[key] : null;
}

// Item id: non-empty text, or a whole number >= 0 (the route sends text).
function _itemId(v) {
  if (typeof v === "string") return v.trim();
  if (typeof v === "number" && Number.isInteger(v) && v >= 0) return String(v);
  return "";
}

// Exported reader. Returns null when the payload is not an object (the
// caller paints "resolving" only while nothing has landed), else one of
//   { state: "rows", rows: [{ id, name, pct, gold }] }
//   { state: "<reason>" }   a known terminal ok:false reason
//   { state: "absent" }     landed, but not ok === true and no known reason
// A row is kept when it is an object with a text name or an item id. Its
// pct is kept when finite and it rounds into _PCT_FLOOR..100 (else null, a
// "-" sentinel); its gold when finite and 0.._GOLD_CEIL (else null).
export function dsRelscoreView(payload) {
  if (!_isRow(payload)) return null;
  if (payload.ok !== true) {
    const reason = payload.ok === false ? _text(payload.reason) : "";
    return { state: _own(_DSR_REASONS, reason) !== null ? reason : "absent" };
  }
  const rows = [];
  if (Array.isArray(payload.rows)) {
    for (const r of payload.rows) {
      if (!_isRow(r)) continue;
      const id = _itemId(r.item_id);
      const name = _text(r.name) || id;
      if (!name) continue;
      let pct = _finite(r.score_pct);
      if (pct !== null) {
        const shown = Math.round(pct);
        if (shown > 100 || shown < _PCT_FLOOR) pct = null;
      }
      let gold = _finite(r.gold);
      if (gold !== null && (gold < 0 || gold > _GOLD_CEIL)) gold = null;
      rows.push({
        id,
        name,
        pct,
        gold: gold === null ? null : Math.round(gold),
      });
    }
  }
  return { state: "rows", rows };
}

// Signature for the sig-dedup gate: the painted view itself, so a refetch
// that changes only values the card drops does not repaint and every change
// the card would show (a name, a gold figure, a state) does.
function _signature(payload) {
  if (payload == null) return "_resolving";
  return JSON.stringify(dsRelscoreView(payload));
}

// HTML-escape backend item names / champ slug before innerHTML
// interpolation (defense-in-depth at the render boundary).
function _esc(s) {
  return String(s == null ? "" : s)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;");
}

// Gold label for a kept (finite, 0.._GOLD_CEIL, whole) gold figure.
function _goldLabel(g) {
  const n = +g || 0;
  return n >= 1000 ? `${(n / 1000).toFixed(1)}k` : String(n);
}

// Bar width for a kept pct: a negative score fills nothing.
function _clampPct(p) {
  const n = +p || 0;
  if (n < 0) return 0;
  if (n > 100) return 100;
  return n;
}

function _absent(cls, what) {
  return (
    `<span class="${cls} is-empty" aria-hidden="true">${_EMPTY}</span>`
    + `<span class="dsr-sr">${what} ${_SR_ABSENT}</span>`
  );
}

function _rowHtml(r) {
  const pctHtml = r.pct === null
    ? _absent("dsr-pct", "relative power")
    : `<span class="dsr-pct">${String(Math.round(r.pct) || 0)}</span>`;
  const barHtml = r.pct === null
    ? `<span class="dsr-bar is-empty"></span>`
    : `<span class="dsr-bar"><span class="dsr-bar-fill" style="width:${_clampPct(r.pct)}%"></span></span>`;
  const goldHtml = r.gold === null
    ? _absent("dsr-gold", "gold")
    : `<span class="dsr-gold">${_goldLabel(r.gold)}g</span>`;
  return (
    `<div class="dsr-row">`
    + `<span class="dsr-item">${_esc(r.name)}</span>`
    + barHtml
    + pctHtml
    + goldHtml
    + `</div>`
  );
}

function _rowsHtml(payload) {
  if (payload == null) return `<div class="dsr-empty">${_RESOLVING}</div>`;
  const view = dsRelscoreView(payload);
  if (!view || view.state === "absent") {
    return `<div class="dsr-empty">${_NOT_AVAILABLE}</div>`;
  }
  if (view.state !== "rows") {
    return `<div class="dsr-empty">${_own(_DSR_REASONS, view.state)}</div>`;
  }
  if (!view.rows.length) {
    return `<div class="dsr-empty">${_DSR_REASONS.no_rows}</div>`;
  }
  return view.rows.map(_rowHtml).join("");
}

function _shellHtml(champ) {
  return (
    `<div class="dsr-head">`
    + `<span class="dsr-head-title">Relative item power</span>`
    + `<span class="dsr-head-sub">${_esc(champ)} DPS delta vs best</span>`
    + `</div>`
    + `<div class="dsr-rows" id="dsr-rows"></div>`
  );
}

// Render the relative-score bar panel into the provided element from
// champ-select state cs. Reads cs.my_champion (numeric) + cs.queue_id.
// Hidden until a champion is locked.
export function renderDsRelscore(blockEl, cs) {
  if (!blockEl) return;
  cs = cs || {};
  const myId = (cs.my_champion | 0);
  if (myId <= 0) {
    blockEl.hidden = true;
    return;
  }
  const names = resolveChampNames([myId]);
  const champ = names.length ? names[0] : "";
  if (!champ) {
    // CHAMPS index not yet loaded - keep hidden, resolves next tick.
    blockEl.hidden = true;
    return;
  }
  const mode = _modeForQueue(cs.queue_id);
  const items = (cs.my_owned_items || cs.owned_items || [])
    .map((x) => String(x)).filter(Boolean);

  // Kick a fetch; re-render on land.
  fetchDsRelscore(champ, mode, items, _DSR_LEVEL,
    () => renderDsRelscore(blockEl, cs));
  const payload = getCachedDsRelscore(champ, mode, items, _DSR_LEVEL);

  // Build the static shell once (or when the champion changes); rewiring
  // the header every tick would thrash the DOM.
  const wantChamp = blockEl.getAttribute("data-dsr-champ");
  if (wantChamp !== champ) {
    blockEl.innerHTML = _shellHtml(champ);
    blockEl.setAttribute("data-dsr-champ", champ);
    _DSR_SIG[blockEl.id || "_dsr_default"] = null;  // force first rows paint
  }
  blockEl.hidden = false;

  // Sig-dedup the rows paint (the shell is static between champ changes).
  const sigKey = blockEl.id || "_dsr_default";
  const sig = _signature(payload);
  if (_DSR_SIG[sigKey] === sig) return;
  _DSR_SIG[sigKey] = sig;

  const rowsEl = blockEl.querySelector("#dsr-rows");
  if (rowsEl) rowsEl.innerHTML = _rowsHtml(payload);
}

// Reset helper for tests (clears in-memory cache + sig stamps).
export function _resetDsRelscore() {
  for (const k of Object.keys(_DSR_CACHE))    delete _DSR_CACHE[k];
  for (const k of Object.keys(_DSR_INFLIGHT)) delete _DSR_INFLIGHT[k];
  for (const k of Object.keys(_DSR_TS))       delete _DSR_TS[k];
  for (const k of Object.keys(_DSR_SIG))      delete _DSR_SIG[k];
}

export const __test = {
  _cacheKey,
  _rowsHtml,
  _signature,
  _modeForQueue,
  _goldLabel,
  _clampPct,
  _buildUrl,
  _DSR_TTL_MS,
};
