// DS action-queue combo simulator (competitor lift #2,
// docs/_archive/COMPETITOR_LIFT_2026-05-30.md). Sibling of the cooldown-watch card -
// surfaces a per-hit damage TIMELINE for an ordered cast/attack list the
// operator types ("Q, AA, W, R"). Turns RC's single aggregate burst into a
// calc.gg-style Action Queue: each row is one action with its clock time,
// raw + mitigated damage, and running cumulative total.
//
// Backend wire:
//   GET /api/ds-combo?champion=<id>&level=11&items=<id,..>&seq=Q,AA,W,R
//       &target_armor=&target_mr=&target_max_hp=&target_bonus_hp=&mode=SR
//       &runes=<id,..>   (optional; from the keystone selector)
//   Response: {
//     ok, champion, champion_name, level, mode, sequence,
//     hits:[{index, action, ability_key, is_ability, form_name, rank, t,
//            cast_time, cooldown_s, damage_type, raw, mitigated,
//            cumulative, status, note}],
//     totals:{total_raw, total_mitigated, duration_s},
//     notes, count, elapsed_ms, cached
//   }
//
// Discipline: pure ESM, ASCII only, sig-dedup gate, no DOM writes outside
// renderDsCombo(). The sequence input is rendered ONCE per block (rebuilt only
// when the block no longer holds it); later renders only repaint the timeline
// table so the operator's caret in the input is never clobbered.
//
// Hardening (true-audit cycle 323, S144-T-920..926):
//   - the repaint signature is the rendered markup, recorded after the write,
//     so every shown field repaints and a junk hit is skipped, never thrown
//     (a throw here aborted the host's whole DS cluster render);
//   - figures are finite numbers or "-", text is a capped string, and only the
//     boolean true reads LETHAL;
//   - a fetch is aborted after 15 s, a failed one backs off 30 s and shows a
//     degraded line, and the response cache is bounded;
//   - the cache key covers every query field (target HP included) and the
//     host opts are normalised once, so junk never reaches the query.
//
// S144-T-2987: a JSON object that is not an answer (_isAnswer) is a failure,
// a stamp after now is not trusted (_within), and a full cache drops by
// landing order, not by clock (_stamp, _bound).

import { releaseBody } from '../lib/helpers.js';

const _COMBO_CACHE = Object.create(null);     // cacheKey -> response JSON
const _COMBO_INFLIGHT = Object.create(null);  // cacheKey -> true while fetching
const _COMBO_TS = Object.create(null);        // cacheKey -> land time (ms)
const _COMBO_FAIL = Object.create(null);      // cacheKey -> last failure (ms)
const _COMBO_SIG = Object.create(null);       // blockId -> last rendered markup
const _COMBO_TTL_MS = 5 * 60 * 1000;          // matches backend TTL
const _COMBO_TIMEOUT_MS = 15 * 1000;          // abort a hung request
const _COMBO_FAIL_BACKOFF_MS = 30 * 1000;     // no refetch every tick on failure
const _COMBO_CACHE_MAX = 64;                  // one entry per typed queue
const _TEXT_MAX = 40;                         // action / form name cap
const _SEQ_STR_MAX = 200;                     // seeded input value cap
const _NUM_MAX = 1e12;                        // a bigger figure is junk

// Per-champion default combos. A small, conventional opener per common
// locked champion; everything else falls back to the generic burst opener.
const _DEFAULT_COMBOS = {
  Lux: "Q,AA,E,R",
  Caitlyn: "Q,AA,W,E,R",
  Ahri: "E,Q,W,R,AA",
  Syndra: "E,Q,W,R",
  Veigar: "E,W,Q,R",
  Annie: "W,Q,R,AA",
  Brand: "W,Q,E,R",
  Xerath: "W,E,Q,R",
  Ezreal: "Q,W,AA,R",
  Jinx: "Q,AA,AA,W,R",
};
const _GENERIC_COMBO = "Q,AA,W,E,R";

function _own(obj, key) {
  return Object.prototype.hasOwnProperty.call(obj, key);
}

// Own keys only: "constructor" / "toString" must not read an inherited
// function and seed the input with its source text.
function defaultComboFor(champion) {
  if (typeof champion === "string" && _own(_DEFAULT_COMBOS, champion)) {
    return _DEFAULT_COMBOS[champion];
  }
  return _GENERIC_COMBO;
}

// Keystone / rune options the selector offers. Ids match the backend
// rune_procs registry (agents/daemon_slayer/rune_procs.py); "" is the
// no-rune default which keeps the timeline byte-identical to today.
const _KEYSTONE_OPTIONS = [
  ["", "no keystone"],
  ["8005", "Press the Attack"],
  ["8008", "Lethal Tempo"],
  ["9923", "Hail of Blades"],
  ["8112", "Electrocute"],
  ["8128", "Dark Harvest"],
];

// Build the <option> list for the keystone selector. The empty-value first
// option is selected by default so a fresh panel sends no runes param.
function _keystoneOptionsHtml() {
  return _KEYSTONE_OPTIONS
    .map(([id, label]) => `<option value="${id}">${label}</option>`)
    .join("");
}

// A string (trimmed) or a finite number as text, capped; anything else "".
function _text(v, max = _TEXT_MAX) {
  let s;
  if (typeof v === "string") s = v.trim();
  else if (typeof v === "number" && Number.isFinite(v)) s = String(v);
  else return "";
  return s.length > max ? s.slice(0, max) : s;
}

// A finite number below the junk bound, else null.
function _num(v) {
  return typeof v === "number" && Number.isFinite(v) && Math.abs(v) < _NUM_MAX
    ? v : null;
}

function _fixed(v, digits) {
  const n = _num(v);
  return n === null ? "-" : n.toFixed(digits);
}

// A host number that may arrive as a numeric string (an input value).
function _coerce(v) {
  if (typeof v === "number") return v;
  if (typeof v === "string" && v.trim() !== "") return Number(v);
  return NaN;
}

// Non-negative finite figure, else 0 (the backend reads 0 as "absent").
function _nonNeg(v) {
  const n = _coerce(v);
  return Number.isFinite(n) && n >= 0 ? n : 0;
}

// Champion level: an integer in [1, 18]; junk, 0 or below reads the default
// 11 the panel always sent for a missing level.
function _level(v) {
  const n = _coerce(v);
  if (!Number.isFinite(n) || n < 1) return 11;
  return Math.min(18, Math.trunc(n));
}

// List entries that are non-blank strings without a comma, or safe integers.
function _tokens(list, pattern) {
  if (!Array.isArray(list)) return [];
  const out = [];
  for (const v of list) {
    let s = "";
    if (typeof v === "string") s = v.trim();
    else if (Number.isSafeInteger(v) && v >= 0) s = String(v);
    if (s && !s.includes(",") && (!pattern || pattern.test(s))) out.push(s);
  }
  return out;
}

// Resolve the active rune id list for an opts bag. The host may pass an
// explicit ``runes`` array; otherwise fall back to the panel's keystone
// selector value so the picker works without host changes. Always returns
// a clean digit-string array ([] when none picked).
function _resolveRunes(opts) {
  if (opts && Array.isArray(opts.runes)) return _tokens(opts.runes, /^\d{1,6}$/);
  if (typeof document === "undefined" || !document
      || typeof document.querySelector !== "function") return [];
  const sel = document.querySelector(".dscombo-keystone");
  return _tokens([sel ? sel.value : ""], /^\d{1,6}$/);
}

// Normalise the host opts once, so the cache key and the query read the
// same values. null when there is no usable champion.
function _normOpts(opts) {
  if (!opts || typeof opts !== "object") return null;
  const champion = typeof opts.champion === "string" ? opts.champion.trim() : "";
  if (!champion) return null;
  const mode = typeof opts.mode === "string" ? opts.mode.trim().toUpperCase() : "";
  return {
    champion,
    level: _level(opts.level),
    items: _tokens(opts.items),
    seq: _tokens(opts.seq),
    ta: _nonNeg(opts.target_armor),
    tm: _nonNeg(opts.target_mr),
    maxHp: _nonNeg(opts.target_max_hp),
    bonusHp: _nonNeg(opts.target_bonus_hp),
    mode: mode || "SR",
    runes: _resolveRunes(opts),
  };
}

// Every query field is in the key (a target HP change is its own TTK), and
// JSON keeps a "|" inside a typed token from colliding with another tuple.
function _cacheKey(n) {
  return JSON.stringify([
    n.champion, n.level, n.items, n.seq, n.ta, n.tm, n.maxHp, n.bonusHp,
    n.mode, n.runes,
  ]);
}

// Is a stamp less than ttl old? No stamp is not, and neither is one after
// now: the wall clock stepped back, and trusting it would hold the key until
// the clock caught up.
function _within(stamp, ttl) {
  const age = Date.now() - stamp;      // NaN when never stamped
  return age >= 0 && age < ttl;
}

// Stamp ``key`` and make it the last key of ``tsMap``, so key order is
// landing order whatever the wall clock did in between.
function _stamp(tsMap, key) {
  delete tsMap[key];
  tsMap[key] = Date.now();
}

// Drop the oldest entries of ``tsMap`` (and their twins in ``alsoMap``)
// until at most ``max`` remain.
function _bound(tsMap, alsoMap, max) {
  const keys = Object.keys(tsMap);
  for (const k of keys.slice(0, Math.max(0, keys.length - max))) {
    delete tsMap[k];
    if (alsoMap) delete alsoMap[k];
  }
}

// A body the route means (routes_ds_combo.py): a hits list with at least one
// hit that carries a damage figure, a list with no hits in it, or the
// empty_sequence reason. Any other 200 is a failure: cached, it would replace
// a good timeline for _COMBO_TTL_MS.
function _isAnswer(data) {
  if (!data || typeof data !== "object") return false;
  if (data.ok === false) return data.reason === "empty_sequence";
  if (data.ok !== true || !Array.isArray(data.hits)) return false;
  return !data.hits.length
    || data.hits.some((h) => !!h && _num(h.mitigated) !== null);
}

function _store(key, data) {
  _COMBO_CACHE[key] = data;
  _stamp(_COMBO_TS, key);
  delete _COMBO_FAIL[key];
  _bound(_COMBO_TS, _COMBO_CACHE, _COMBO_CACHE_MAX);
}

function _markFailed(key) {
  for (const k of Object.keys(_COMBO_FAIL)) {
    if (!_within(_COMBO_FAIL[k], _COMBO_FAIL_BACKOFF_MS)) delete _COMBO_FAIL[k];
  }
  _stamp(_COMBO_FAIL, key);
  _bound(_COMBO_FAIL, null, _COMBO_CACHE_MAX);
}

// Fetch the timeline for one (champion, level, seq, target) tuple. onLand
// fires once the request ends - landed or failed - so the caller can repaint
// (a failure inside its backoff never refetches, so this cannot loop).
export function fetchDsCombo(opts, onLand) {
  const n = _normOpts(opts);
  if (!n || n.seq.length < 1) return;
  const key = _cacheKey(n);
  if (_COMBO_INFLIGHT[key] || _within(_COMBO_TS[key], _COMBO_TTL_MS)
      || _within(_COMBO_FAIL[key], _COMBO_FAIL_BACKOFF_MS)) return;
  if (typeof fetch !== "function") return;
  _COMBO_INFLIGHT[key] = true;
  const params = new URLSearchParams({
    champion: n.champion,
    level: String(n.level),
    seq: n.seq.join(","),
    target_armor: String(n.ta),
    target_mr: String(n.tm),
    mode: n.mode,
  });
  if (n.items.length) params.set("items", n.items.join(","));
  if (n.runes.length) params.set("runes", n.runes.join(","));
  if (n.maxHp) params.set("target_max_hp", String(n.maxHp));
  if (n.bonusHp) params.set("target_bonus_hp", String(n.bonusHp));

  const ctl = typeof AbortController === "function" ? new AbortController() : null;
  let timer = null;
  if (ctl) timer = setTimeout(() => ctl.abort(), _COMBO_TIMEOUT_MS);
  const finish = (data) => {
    if (timer !== null) { clearTimeout(timer); timer = null; }
    delete _COMBO_INFLIGHT[key];
    if (_isAnswer(data)) _store(key, data);
    else _markFailed(key);
    if (typeof onLand === "function") {
      try { onLand(); } catch (_) { /* a host repaint error is the host's */ }
    }
  };
  let req;
  try {
    const init = { cache: "no-store" };
    if (ctl) init.signal = ctl.signal;
    req = fetch("/api/ds-combo?" + params.toString(), init);
  } catch (_) {
    finish(null);
    return;
  }
  Promise.resolve(req)
    .then((r) => (r && r.ok ? r.json() : releaseBody(r)))
    .then(finish, () => finish(null));
}

// The payload to render for ``opts``: the cached response; else a degraded
// marker when the queue is empty or the last fetch failed; else null (cold).
export function getCachedDsCombo(opts) {
  const n = _normOpts(opts);
  if (!n) return null;
  if (n.seq.length < 1) return { ok: false, reason: "empty_sequence" };
  const key = _cacheKey(n);
  if (_own(_COMBO_CACHE, key)) return _COMBO_CACHE[key];
  if (_own(_COMBO_FAIL, key)) return { ok: false, reason: "unavailable" };
  return null;
}

export function getDsComboCacheCount() {
  return Object.keys(_COMBO_CACHE).length;
}

// Parse a raw "Q, AA, w,r" string into clean uppercase tokens. Text only.
export function parseSeqInput(raw) {
  if (typeof raw !== "string" || !raw) return [];
  return raw
    .split(",")
    .map((s) => s.trim().toUpperCase())
    .filter((s) => s.length > 0);
}

// The repaint signature. renderDsCombo records it only after the write lands.
function _signature(payload) {
  // It IS the rendered table markup - every hit, the totals and the ttk
  // headline (_ttkHtml) - so any shown change repaints, a TTK-only change
  // included, and nothing unshown does.
  return _bodyHtml(payload);
}

// HTML-escape free-form strings (action token, form name) before innerHTML.
// hit.action traces back to the operator's typed action-queue string, so
// escape it defensively. Mirrors the local _esc pattern in ds_matchup.js.
function _esc(s) {
  return String(s == null ? "" : s)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function _statusBadge(hit) {
  return hit.status === "on_cooldown" ? "CD" : "";
}

// Build one timeline row. ``hit`` is a non-null object (the caller filters).
function _rowHtml(hit) {
  const onCd = hit.status === "on_cooldown";
  const label = hit.is_ability === true ? (_esc(_text(hit.action)) || "?") : "AA";
  const form = _text(hit.form_name);
  const name = form && form !== "Auto" ? _esc(form) : "";
  const raw = _fixed(hit.raw, 0);
  const mit = _fixed(hit.mitigated, 0);
  const cum = _fixed(hit.cumulative, 0);
  const t = _num(hit.t) === null ? "-" : `${hit.t.toFixed(2)}s`;
  const badge = _statusBadge(hit);
  return (
    `<div class="dscombo-row"${onCd ? ' data-dscombo-cd="1"' : ""}>`
    + `<span class="dscombo-t">${t}</span>`
    + `<span class="dscombo-act">`
    + `<span class="dscombo-slot">${label}</span>`
    + (name ? `<span class="dscombo-name">${name}</span>` : "")
    + (badge ? `<span class="dscombo-badge">${badge}</span>` : "")
    + `</span>`
    + `<span class="dscombo-raw">${raw}</span>`
    + `<span class="dscombo-mit">${mit}</span>`
    + `<span class="dscombo-cum">${cum}</span>`
    + `</div>`
  );
}

// Build the headline time-to-kill line from payload.ttk (T2-F3,
// docs/_archive/COMPETITOR_LIFT_2026-06-08.md section T2-F3). Renders nothing when
// the TTK is unavailable (no target HP / zero-damage combo) or its figures are
// junk, so the foot is unchanged in that case. Only the boolean true lethal
// reads "LETHAL"; otherwise it shows seconds-to-kill + whole rotations needed
// (a positive integer), plus the sustained DPS.
function _ttkHtml(payload) {
  const ttk = payload && typeof payload === "object" ? payload.ttk : null;
  if (!ttk || typeof ttk !== "object" || ttk.available !== true) return "";
  const hp = _num(ttk.target_hp);
  const dpsN = _num(ttk.dps);
  if (hp === null || hp <= 0 || dpsN === null || dpsN < 0) return "";
  const dps = dpsN.toFixed(0);
  if (ttk.lethal === true) {
    return (
      `<div class="dscombo-ttk" data-dscombo-lethal="1">`
      + `<span class="dscombo-ttk-verdict">LETHAL</span>`
      + `<span class="dscombo-ttk-detail">one combo kills `
      + `${hp.toFixed(0)} HP (${dps} DPS)</span>`
      + `</div>`
    );
  }
  const secsN = _num(ttk.ttk_s);
  const rot = ttk.rotations_to_kill;
  if (secsN === null || secsN <= 0 || !Number.isSafeInteger(rot) || rot < 1) return "";
  const rotWord = rot === 1 ? "rotation" : "rotations";
  return (
    `<div class="dscombo-ttk">`
    + `<span class="dscombo-ttk-verdict">TTK ${secsN.toFixed(1)}s</span>`
    + `<span class="dscombo-ttk-detail">${rot} ${rotWord} `
    + `vs ${hp.toFixed(0)} HP (${dps} DPS)</span>`
    + `</div>`
  );
}

function _tableHtml(payload, hits) {
  const tot = payload.totals && typeof payload.totals === "object" ? payload.totals : {};
  const head = (
    `<div class="dscombo-row dscombo-head-row">`
    + `<span class="dscombo-t">t</span>`
    + `<span class="dscombo-act">action</span>`
    + `<span class="dscombo-raw">raw</span>`
    + `<span class="dscombo-mit">hit</span>`
    + `<span class="dscombo-cum">total</span>`
    + `</div>`
  );
  const rows = hits.map(_rowHtml).join("");
  const dur = _num(tot.duration_s) === null ? "-" : `${tot.duration_s.toFixed(2)}s`;
  const totMit = _fixed(tot.total_mitigated, 0);
  const totRaw = _fixed(tot.total_raw, 0);
  const foot = (
    `<div class="dscombo-foot">`
    + `<span class="dscombo-foot-dur">${dur}</span>`
    + `<span class="dscombo-foot-tot">`
    + `${totMit} dmg <span class="dscombo-foot-raw">(${totRaw} raw)</span>`
    + `</span>`
    + `</div>`
  );
  return head + rows + foot + _ttkHtml(payload);
}

// The table body for a payload: a timeline, or one empty-state line. Only
// ``ok === true`` is a timeline; a non-object hit is skipped.
function _bodyHtml(payload) {
  const isObj = payload && typeof payload === "object" && !Array.isArray(payload);
  if (!isObj || payload.ok !== true) {
    const reason = isObj ? payload.reason : null;
    let msg = "no timeline yet";
    if (reason === "empty_sequence") msg = "enter an action queue above";
    else if (reason === "unavailable") msg = "combo timeline unavailable - retrying";
    return `<div class="dscombo-empty">${msg}</div>`;
  }
  const hits = (Array.isArray(payload.hits) ? payload.hits : [])
    .filter((h) => h && typeof h === "object" && !Array.isArray(h));
  if (!hits.length) {
    return `<div class="dscombo-empty">no resolvable actions</div>`;
  }
  return _tableHtml(payload, hits);
}

// Render the combo panel into the provided element. ``payload`` is the
// backend response (may be null on cold load). ``opts`` carries the
// champion + current seq string so the input box can be (re)seeded. The
// input element is created once per block and never repainted, so the
// operator's caret survives timeline repaints; a block that lost it (its
// markup was replaced) is rebuilt instead of staying blank.
export function renderDsCombo(blockEl, payload, opts) {
  if (!blockEl || typeof blockEl.querySelector !== "function") return;
  const o = opts && typeof opts === "object" ? opts : {};
  const sigKey = typeof blockEl.id === "string" && blockEl.id
    ? blockEl.id : "_dscombo_default";

  // First paint for this block: build the input row + an empty timeline
  // container. Wiring of the input is left to the host (active_match.js)
  // which owns the re-fetch cadence; this panel just renders.
  if (!blockEl.querySelector(".dscombo-input")
      || !blockEl.querySelector(".dscombo-table")) {
    const seqStr = _text(o.seqStr, _SEQ_STR_MAX) || defaultComboFor(o.champion);
    const idBase = _esc(sigKey);
    blockEl.innerHTML = (
      `<div class="dscombo-head">`
      + `<span class="dscombo-head-title">Combo timeline</span>`
      + `<span class="dscombo-head-sub">type an action queue: Q, AA, W, R</span>`
      + `</div>`
      + `<div class="dscombo-input-row">`
      + `<input type="text" class="dscombo-input" id="${idBase}-input" `
      + `value="${_esc(seqStr)}" spellcheck="false" `
      + `aria-label="combo action queue" />`
      + `<select class="dscombo-keystone" id="${idBase}-keystone" `
      + `aria-label="keystone rune">`
      + _keystoneOptionsHtml()
      + `</select>`
      + `</div>`
      + `<div class="dscombo-table" id="${idBase}-table"></div>`
    );
    delete _COMBO_SIG[sigKey];
    // Self-wire the keystone select: on change, nudge the action-queue input
    // so the host's existing re-fetch listener picks up the new rune without
    // any host-side change. Falls back silently if the input is absent.
    const ksEl = blockEl.querySelector(".dscombo-keystone");
    const inEl = blockEl.querySelector(".dscombo-input");
    if (ksEl && inEl && typeof Event === "function") {
      ksEl.addEventListener("change", () => {
        inEl.dispatchEvent(new Event("input", { bubbles: true }));
      });
    }
  }

  const tableEl = blockEl.querySelector(".dscombo-table");
  if (!tableEl) return;

  const sig = _signature(payload);
  if (_COMBO_SIG[sigKey] === sig) return;
  tableEl.innerHTML = sig;
  _COMBO_SIG[sigKey] = sig;
}

// Reset helper for tests (clears in-memory cache, failures + sig stamps).
export function _resetDsCombo() {
  for (const k of Object.keys(_COMBO_CACHE))    delete _COMBO_CACHE[k];
  for (const k of Object.keys(_COMBO_INFLIGHT)) delete _COMBO_INFLIGHT[k];
  for (const k of Object.keys(_COMBO_TS))       delete _COMBO_TS[k];
  for (const k of Object.keys(_COMBO_FAIL))     delete _COMBO_FAIL[k];
  for (const k of Object.keys(_COMBO_SIG))      delete _COMBO_SIG[k];
}

export const __test = {
  _cacheKey,
  _normOpts,
  _signature,
  _rowHtml,
  _ttkHtml,
  parseSeqInput,
  defaultComboFor,
  _resolveRunes,
  _keystoneOptionsHtml,
  _KEYSTONE_OPTIONS,
  _COMBO_TTL_MS,
  _COMBO_TIMEOUT_MS,
  _COMBO_FAIL_BACKOFF_MS,
  _COMBO_CACHE_MAX,
};
