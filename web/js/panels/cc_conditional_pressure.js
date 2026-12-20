// CC-conditional pressure balance chip (item 144 - 5th overall consumer
// of the cc_conditional ecosystem; FIRST dashboard UI consumer).
//
// cc_conditional ecosystem to date (engine math chain shipped at
// ENGINE 1.38.0 + 1.39.0; item 144 ships parallel dashboard UI +
// coach prompt as the 4th + 5th overall consumers):
//   1. cc_pressure   (DIRECT  / ENGINE 1.38.0 / item 142 Slice A)
//   2. compute_ehp   (INDIRECT / ENGINE 1.39.0 / item 143 Slice A)
//   3. compute_hybrid (INDIRECT / ENGINE 1.39.0 / item 143 Slice B)
//   4. coach prompt  (Slice A this run, parallel slice)
//   5. dashboard UI  (THIS module + dashboard/routes_cc_conditional_pressure.py)
//
// Backend wire:
//   GET /api/cc-conditional-pressure?ally=<champ,champ,...>
//                                    &enemy=<champ,champ,...>
//                                    [&mode=ARAM]
//   Response: {
//     ok, mode,
//     ally_conditional_cc_s, enemy_conditional_cc_s,
//     ratio, tier,
//     ally_total_cc_seconds, enemy_total_cc_seconds,
//     elapsed_ms, cached
//   }
//
// Champion ids in the query string are canonical DDragon slugs
// (e.g. "Brand", "Mordekaiser", "TwistedFate") - the cc_conditional
// registry is keyed on these. The frontend resolves numeric LCU
// championId via CHAMPS.byId before fetching.
//
// Discipline: pure ESM, ASCII only, sig-dedup gate, no DOM writes
// outside renderCcConditionalPressure(). Mirrors the item 140
// cc_blended_ehp_threat.js pattern exactly so the two chips stay
// visually + behaviourally coherent.
//
// S144-U-428: the response is read through one finite-number reader
// (ccConditionalChains), and the badge, the tint and the verdict all come
// from the two chain values the rows paint, so the chip never says
// "AT RISK" over "You out-chain them".
//
// S144-T-2979..2981 (true-audit): the fetch runs through the shared guarded
// GET (web/js/lib/guarded_fetch.js), as ds_skill_order.js does.
//   - a failure asked nobody to render again, and champ select renders only
//     when its draft signature changes, so one failed answer after the last
//     pick hid the chip for the rest of the draft; a busy draft re-asked on
//     every render; a request that never answered held its rosters for the
//     page life. A failed roster pair now backs off, then asks for one more
//     render, at most 3 times in a row, and a hung request is given up on;
//   - any 200 body was cached as an answer for the TTL, so a junk one hid a
//     good chip or painted "Neither team has conditional CC chains". Only
//     two readable chain values or the route's no_champions verdict count;
//   - an answer stamped after now (the clock stepped back) stayed fresh
//     until the clock caught up. It no longer counts as fresh.

import { CHAMPS } from '../lib/items_index.js';
import { createGuardedFetch } from '../lib/guarded_fetch.js';

const _CCP_CACHE = Object.create(null);     // cacheKey -> response JSON
const _CCP_GUARD = createGuardedFetch();    // in-flight, back-off, retry
const _CCP_TS = Object.create(null);
// element -> last painted signature (S144-U-428: keyed on the element, not
// its id).
let _CCP_SIG = new WeakMap();
const _CCP_TTL_MS = 5 * 60 * 1000;          // matches backend TTL

function _cacheKey(allyNames, enemyNames, mode) {
  const a = (allyNames || []).slice().sort().join(",");
  const e = (enemyNames || []).slice().sort().join(",");
  const m = (mode || "ARAM").toUpperCase();
  return `${a}|${e}|${m}`;
}

// Convert numeric LCU champion ids into canonical DDragon slugs via the
// CHAMPS.byId map. Unknown / zero ids drop silently (mirrors backend
// fail-soft contract). Returns a fresh array - never mutates input.
export function resolveChampNames(numericIds) {
  if (!Array.isArray(numericIds) || !numericIds.length) return [];
  const byId = (CHAMPS && CHAMPS.byId) ? CHAMPS.byId : {};
  const out = [];
  for (const raw of numericIds) {
    const id = raw | 0;
    if (id <= 0) continue;
    const slug = byId[String(id)];
    if (slug) out.push(String(slug));
  }
  return out;
}

// Fetch + memoize. onLand (optional) fires when an answer lands, and once
// after a failure's back-off so the caller's render asks again.
export function fetchCcConditionalPressure(allyNames, enemyNames, mode, onLand) {
  // Need at least one champ on EACH side - otherwise the comparison
  // is meaningless. Mirrors the cc_blended_ehp_threat gate.
  if (!Array.isArray(allyNames) || allyNames.length < 1) return;
  if (!Array.isArray(enemyNames) || enemyNames.length < 1) return;
  const safeMode = (mode || "ARAM").toUpperCase();
  const key = _cacheKey(allyNames, enemyNames, safeMode);
  const age = Date.now() - _CCP_TS[key];     // NaN when never answered
  if (age >= 0 && age < _CCP_TTL_MS) return;
  const qs = new URLSearchParams({
    ally:  allyNames.join(","),
    enemy: enemyNames.join(","),
    mode:  safeMode,
  });
  const land = () => { if (typeof onLand === "function") onLand(); };
  _CCP_GUARD.get(key, "/api/cc-conditional-pressure?" + qs.toString(),
    _isAnswer,
    (data) => {
      _CCP_CACHE[key] = data;
      _CCP_TS[key] = Date.now();
      land();
    },
    land);
}

export function getCachedCcConditionalPressure(allyNames, enemyNames, mode) {
  const safeMode = (mode || "ARAM").toUpperCase();
  return _CCP_CACHE[_cacheKey(allyNames, enemyNames, safeMode)] || null;
}

export function getCcConditionalPressureCacheCount() {
  return Object.keys(_CCP_CACHE).length;
}

const _TIER_LABEL = Object.freeze({ good: "FAVORABLE", warn: "EVEN", bad: "AT RISK" });

const _hasOwn = (o, k) => Object.prototype.hasOwnProperty.call(o, k);

// S144-U-428: only a plain object whose ok is the boolean true paints.
// ok "true" (a string) or 1 used to paint the chip from whatever else the
// body held.
function _isOk(payload) {
  return !!payload && typeof payload === "object" && !Array.isArray(payload)
    && payload.ok === true;
}

function _isNum(v) {
  return typeof v === "number" && Number.isFinite(v);
}

// S144-U-428: a finite, positive JSON number, else 0. A string used to
// paint "NaNs", true "1.0s" and a negative "-1.5s".
function _num(v) {
  return (_isNum(v) && v > 0) ? v : 0;
}

// The payload's two raw conditional chain values: the team totals (seconds
// one team can chain on one target if its setup lands), or, when the route
// sends no total at all, the per-champion averages. The basis is chosen once
// for BOTH sides, so the two rows never compare a total against an average.
function _rawChains(payload) {
  const totals = _isNum(payload.ally_total_cc_seconds)
              || _isNum(payload.enemy_total_cc_seconds);
  return totals
    ? [payload.ally_total_cc_seconds, payload.enemy_total_cc_seconds]
    : [payload.ally_conditional_cc_s, payload.enemy_conditional_cc_s];
}

// The two chain values the chip paints, in seconds. Exported so the TEAM
// ANALYSIS header verdict in champ_select.js reads the same two numbers the
// chip shows. null when the payload is not an ok response.
export function ccConditionalChains(payload) {
  if (!_isOk(payload)) return null;
  const [ally, enemy] = _rawChains(payload);
  return { ally: _num(ally), enemy: _num(enemy) };
}

// A body the route means: both painted chain values are real numbers >= 0,
// or its verdict that no champion was named. Anything else is a failure.
function _isAnswer(data) {
  if (_isOk(data)) return _rawChains(data).every((v) => _isNum(v) && v >= 0);
  return data.ok === false && data.reason === "no_champions";
}

// S144-U-428: the badge, the tint and the verdict all come from the two
// painted chain values with the verdict's own 0.3 s margin. The route's
// `tier` is the ratio of PER-CHAMPION AVERAGES with a 5% band, so it
// contradicted the rows: a full 5v5 at 3.0 s vs 3.2 s painted "AT RISK"
// over "Even conditional CC", and a partial roster (5 allies, 2 enemies
// picked) painted "AT RISK" over "You out-chain them 3.0s vs 2.0s".
const _CHAIN_MARGIN_S = 0.3;
function _chainTier(allyChain, enemyChain) {
  const a = _num(allyChain);
  const e = _num(enemyChain);
  if (e > a + _CHAIN_MARGIN_S) return "bad";
  if (a > e + _CHAIN_MARGIN_S) return "good";
  return "warn";
}

// The normalized view of an ok payload: every painted value comes from
// here, so the signature and the paint can never disagree.
function _view(payload) {
  const ch = ccConditionalChains(payload);
  const tier = _chainTier(ch.ally, ch.enemy);
  return {
    tier,
    label: _TIER_LABEL[tier],
    allyCc: ch.ally.toFixed(1),
    enemyCc: ch.enemy.toFixed(1),
    verdict: _conditionalVerdict(ch.ally, ch.enemy),
  };
}

function _signature(payload) {
  if (!_isOk(payload)) {
    const reason = (payload && typeof payload === "object") ? payload.reason : null;
    return (typeof reason === "string" && reason) ? `_${reason}` : "_empty";
  }
  const v = _view(payload);
  return [v.tier, v.enemyCc, v.allyCc, v.verdict].join("|");
}

function _tierLabel(tier) {
  return (typeof tier === "string" && _hasOwn(_TIER_LABEL, tier))
    ? _TIER_LABEL[tier] : _TIER_LABEL.warn;
}

// item 213 (2026-05-28): plain-language one-liner the operator can act
// on. Built from the team CC-chain totals (seconds of crowd control one
// team can land on a single target). enemyChain / allyChain are the
// load-bearing numbers; conditional = "if the setup condition is met".
function _conditionalVerdict(allyChain, enemyChain) {
  const a = _num(allyChain);
  const e = _num(enemyChain);
  if (e <= 0.05 && a <= 0.05) {
    return "Neither team has conditional CC chains to set up.";
  }
  if (e > a + _CHAIN_MARGIN_S) {
    return `Enemy out-chains you ${e.toFixed(1)}s vs ${a.toFixed(1)}s of `
         + `conditional CC - consider Cleanse / QSS and do not group tight.`;
  }
  if (a > e + _CHAIN_MARGIN_S) {
    return `You out-chain them ${a.toFixed(1)}s vs ${e.toFixed(1)}s - `
         + `set up your conditional CC to lock a target in fights.`;
  }
  return `Even conditional CC: ${a.toFixed(1)}s you vs ${e.toFixed(1)}s enemy.`;
}

// Render the CC-conditional pressure chip into the provided element.
// payload is the backend response (may be null on cold-load).
export function renderCcConditionalPressure(blockEl, payload) {
  if (!blockEl) return;
  const sig = _signature(payload);
  // S144-U-426: champ_select.js hides this chip itself while no ally or no
  // enemy is committed, without a render() call. Skip only when the chip
  // already shows what this payload paints, so the same rosters coming back
  // with the same cached payload bring the chip back.
  // S144-U-428: the stamp is keyed on the element itself, so a re-mounted
  // node that reuses the id is painted instead of left an empty box.
  const hide = !_isOk(payload);
  if (_CCP_SIG.get(blockEl) === sig && blockEl.hidden === hide) return;
  _CCP_SIG.set(blockEl, sig);

  if (hide) {
    // Cold load (null), or no_champions / another non-ok response: keep
    // the chip hidden until a usable response lands.
    blockEl.hidden = true;
    return;
  }

  // item 213: the CONDITIONAL chain totals are the actionable numbers -
  // "how many seconds of conditional CC can land on one target if the
  // setup condition is met". Every interpolated value below is a fixed
  // label or a number from _view(), never raw payload text.
  const v = _view(payload);
  blockEl.hidden = false;
  blockEl.dataset.ccCondTier = v.tier;

  blockEl.innerHTML = (
    `<div class="cc-conditional-pressure-head">`
    + `<span class="cc-conditional-pressure-tier">${v.label}</span>`
    + `<span>Conditional CC (if setup lands)</span>`
    + `</div>`
    + `<div class="cc-conditional-pressure-row">`
    + `<span class="cc-conditional-pressure-row-label">Enemy can chain on one target</span>`
    + `<span class="cc-conditional-pressure-row-value">${v.enemyCc}s</span>`
    + `</div>`
    + `<div class="cc-conditional-pressure-row">`
    + `<span class="cc-conditional-pressure-row-label">You can chain on one target</span>`
    + `<span class="cc-conditional-pressure-row-value">${v.allyCc}s</span>`
    + `</div>`
    + `<div class="cc-conditional-pressure-verdict">${v.verdict}</div>`
  );
}

// Reset helper for tests (clears the cache, the back-off, the open requests
// and the sig stamps).
export function _resetCcConditionalPressure() {
  _CCP_GUARD.reset();
  for (const k of Object.keys(_CCP_CACHE)) delete _CCP_CACHE[k];
  for (const k of Object.keys(_CCP_TS))    delete _CCP_TS[k];
  _CCP_SIG = new WeakMap();
}

export const __test = {
  _cacheKey,
  _signature,
  _tierLabel,
  _chainTier,
  _conditionalVerdict,
  _CCP_TTL_MS,
};
