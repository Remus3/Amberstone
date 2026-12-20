// CC-blended EHP threat balance chip (item 139 carry (a)).
//
// FIRST DASHBOARD UI CONSUMER of cc_blended_ehp. Surfaces the dual-team
// CC-blended EHP balance shipped by:
//   - item 137 (engine math, compute_ehp)
//   - item 138 Slice A (coach prompt, cc_blended_ehp_impact_line)
//   - item 139 Slice A (DS scorer, compute_hybrid)
//
// Backend wire:
//   GET /api/cc-blended-ehp-threat?ally=<champ,champ,...>
//                                  &enemy=<champ,champ,...>
//                                  [&mode=ARAM]
//   Response: {
//     ok, mode,
//     ally_avg_cc_blended_ehp, enemy_avg_cc_blended_ehp,
//     ratio, tier,
//     ally_total_cc_seconds, enemy_total_cc_seconds,
//     elapsed_ms, cached
//   }
//
// Champion ids in the query string are canonical DDragon slugs
// (e.g. "Annie", "Galio", "MonkeyKing") - the cc_pressure registry
// is keyed on these. The frontend resolves numeric LCU championId
// via CHAMPS.byId before fetching.
//
// Discipline: pure ESM, ASCII only, sig-dedup gate, no DOM writes
// outside renderCcBlendedEhpThreat(). The response is a trust boundary:
// tier, seconds and EHP are normalized before they reach the DOM, and a
// failed or junk response is never cached (S144-T-1341..1348).
//
// S144-T-2982..2984 (true-audit): the fetch runs through the shared guarded
// GET (web/js/lib/guarded_fetch.js), as cc_conditional_pressure.js does.
//   - a failure backed off but asked nobody to render again, and champ
//     select renders only when its draft signature changes, so one failed
//     answer after the last pick hid the chip for the rest of the draft. A
//     failed roster pair now asks for one more render after its back-off,
//     at most 3 times in a row;
//   - any 200 object was cached as an answer for the TTL, so a junk one hid
//     a good chip or painted "Neither team has meaningful hard CC". Only
//     four readable painted numbers or the route's no_champions verdict
//     count;
//   - an answer or a failure stamped after now (the clock stepped back)
//     held until the clock caught up. Neither does now.

import { CHAMPS } from '../lib/items_index.js';
import { createGuardedFetch, GUARDED_TIMEOUT_MS, GUARDED_FAIL_TTL_MS }
  from '../lib/guarded_fetch.js';

const _CC_CACHE = Object.create(null);     // cacheKey -> response JSON
// S144-T-1347 / 1348: in-flight marks, the request timeout, the failure
// back-off and (S144-T-2982) the retry nudge.
const _CC_GUARD = createGuardedFetch();
const _CC_TS = Object.create(null);
// S144-T-1342: element -> last painted signature. Keyed on the element
// itself (not its id), so a re-mounted node with a reused id is painted
// and two id-less blocks never share one slot.
let _CC_SIG = new WeakMap();
const _CC_TTL_MS = 5 * 60 * 1000;          // matches backend TTL

const _TIER_LABEL = Object.freeze({ good: "FAVORABLE", warn: "EVEN", bad: "AT RISK" });

const _hasOwn = (o, k) => Object.prototype.hasOwnProperty.call(o, k);

// S144-T-1346: a non-string mode reads as the backend default (ARAM)
// instead of throwing from toUpperCase().
function _normMode(mode) {
  return (typeof mode === "string" && mode.trim()) ? mode.trim().toUpperCase() : "ARAM";
}

// S144-T-1346: a non-array roster reads as empty instead of throwing from
// slice().sort().
function _names(list) {
  return Array.isArray(list) ? list.map((n) => String(n)) : [];
}

function _cacheKey(allyNames, enemyNames, mode) {
  const a = _names(allyNames).sort().join(",");
  const e = _names(enemyNames).sort().join(",");
  return `${a}|${e}|${_normMode(mode)}`;
}

// S144-T-1345: a champion id is a positive safe integer (or its plain
// decimal string). `raw | 0` used to map true, 1.5 and 2 ** 32 + 1 onto
// champion 1 - a real champion the roster never picked.
function _champId(raw) {
  let id = NaN;
  if (typeof raw === "number") id = raw;
  else if (typeof raw === "string" && /^[0-9]{1,10}$/.test(raw)) id = Number(raw);
  return (Number.isSafeInteger(id) && id > 0) ? id : 0;
}

// Convert numeric LCU champion ids into canonical DDragon slugs via the
// CHAMPS.byId map. Unknown / zero / junk ids drop silently (mirrors backend
// fail-soft contract). Returns a fresh array - never mutates input.
export function resolveChampNames(numericIds) {
  if (!Array.isArray(numericIds) || !numericIds.length) return [];
  const byId = (CHAMPS && CHAMPS.byId) ? CHAMPS.byId : {};
  const out = [];
  for (const raw of numericIds) {
    const id = _champId(raw);
    if (!id) continue;
    const key = String(id);
    const slug = _hasOwn(byId, key) ? byId[key] : null;
    if (slug) out.push(String(slug));
  }
  return out;
}

// Fetch + memoize. onLand (optional) fires when an answer lands, and once
// after a failure's back-off so the caller's render asks again.
export function fetchCcBlendedEhpThreat(allyNames, enemyNames, mode, onLand) {
  // Need at least one champ on EACH side - otherwise the comparison
  // is meaningless (the backend returns ok=false reason=no_champions
  // when both sides resolve to zero, which we render as hidden).
  if (!Array.isArray(allyNames) || allyNames.length < 1) return;
  if (!Array.isArray(enemyNames) || enemyNames.length < 1) return;
  const safeMode = _normMode(mode);
  const key = _cacheKey(allyNames, enemyNames, safeMode);
  const age = Date.now() - _CC_TS[key];      // NaN when never answered
  if (age >= 0 && age < _CC_TTL_MS) return;
  const qs = new URLSearchParams({
    ally:  _names(allyNames).join(","),
    enemy: _names(enemyNames).join(","),
    mode:  safeMode,
  });
  const land = () => { if (typeof onLand === "function") onLand(); };
  _CC_GUARD.get(key, "/api/cc-blended-ehp-threat?" + qs.toString(),
    _isAnswer,
    (data) => {
      _CC_CACHE[key] = data;
      _CC_TS[key] = Date.now();
      land();
    },
    land);
}

export function getCachedCcBlendedEhpThreat(allyNames, enemyNames, mode) {
  const key = _cacheKey(allyNames, enemyNames, mode);
  return _hasOwn(_CC_CACHE, key) ? _CC_CACHE[key] : null;
}

export function getCcBlendedEhpThreatCacheCount() {
  return Object.keys(_CC_CACHE).length;
}

function _isOk(payload) {
  return !!payload && typeof payload === "object" && payload.ok === true;
}

// A body the route means: the four painted numbers are finite and >= 0, or
// its verdict that no champion was named. Anything else is a failure. An
// unknown tier is not one: it reads as "warn" (S144-T-1343).
function _isAnswer(data) {
  if (_isOk(data)) {
    return [data.ally_total_cc_seconds, data.enemy_total_cc_seconds,
            data.ally_avg_cc_blended_ehp, data.enemy_avg_cc_blended_ehp]
      .every((v) => Number.isFinite(v) && v >= 0);
  }
  return data.ok === false && data.reason === "no_champions";
}

// S144-T-1343: an unknown or non-string tier reads as "warn", so the
// data-cc-tier attribute (CSS tint) and the label always agree.
function _normTier(tier) {
  return (typeof tier === "string" && _hasOwn(_TIER_LABEL, tier)) ? tier : "warn";
}

// S144-T-1344: a finite, positive JSON number, else 0. A bool used to read
// as 1 ("1.0s"), a negative rendered as "-2.0s" and a numeric string past
// the double range as "Infinity".
function _num(v) {
  return (typeof v === "number" && Number.isFinite(v) && v > 0) ? v : 0;
}

// The normalized view of an ok payload: every rendered value comes from
// here, so the signature and the paint can never disagree.
function _view(payload) {
  const allyCcS = _num(payload.ally_total_cc_seconds);
  const enemyCcS = _num(payload.enemy_total_cc_seconds);
  return {
    tier: _normTier(payload.tier),
    allyAvg: Math.round(_num(payload.ally_avg_cc_blended_ehp)),
    enemyAvg: Math.round(_num(payload.enemy_avg_cc_blended_ehp)),
    allyCcS,
    enemyCcS,
    allyCc: allyCcS.toFixed(1),
    enemyCc: enemyCcS.toFixed(1),
    ratio: _num(payload.ratio).toFixed(2),
  };
}

function _signature(payload) {
  if (!_isOk(payload)) {
    const reason = (payload && typeof payload === "object") ? payload.reason : null;
    return (typeof reason === "string" && reason) ? `_${reason}` : "_empty";
  }
  const v = _view(payload);
  return [v.tier, v.allyAvg, v.enemyAvg, v.allyCc, v.enemyCc, v.ratio].join(":");
}

function _tierLabel(tier) {
  return _TIER_LABEL[_normTier(tier)];
}

// item 213 (2026-05-28): plain-language verdict for the unconditional
// CC card. enemyCc / allyCc are seconds of crowd control a team can
// chain onto ONE target. A teamfight is roughly 5-6s, so "X seconds
// locked" is framed as a share of a fight the operator loses control.
// S144-T-1341: the comparisons read the RAW seconds (the same numbers the
// TEAM ANALYSIS header verdict in champ_select.js compares); only the text
// uses the 1-decimal display form. Comparing the display strings made the
// chip say "Even CC" under a header that said "CC deficit".
const _CC_FIGHT_S = 6;
function _ccVerdict(allyCc, enemyCc) {
  const a = _num(allyCc);
  const e = _num(enemyCc);
  if (e <= 0.05 && a <= 0.05) {
    return "Neither team has meaningful hard CC to chain.";
  }
  const lossPct = Math.min(99, Math.round((e / _CC_FIGHT_S) * 100));
  if (e > a + 0.5) {
    return `Enemy out-chains you ${e.toFixed(1)}s vs ${a.toFixed(1)}s - you `
         + `lose ~${lossPct}% of a fight locked down. Consider Cleanse / QSS `
         + `and spread out.`;
  }
  if (a > e + 0.5) {
    return `You out-chain them ${a.toFixed(1)}s vs ${e.toFixed(1)}s - force `
         + `fights and chain your CC to delete a target.`;
  }
  return `Even CC: ${a.toFixed(1)}s you vs ${e.toFixed(1)}s enemy - `
       + `whoever lands first CC wins the trade.`;
}

// Render the CC-blended EHP threat chip into the provided element.
// payload is the backend response (may be null on cold-load).
export function renderCcBlendedEhpThreat(blockEl, payload) {
  if (!blockEl) return;
  const sig = _signature(payload);
  const wantHidden = !_isOk(payload);
  // S144-T-1342 / S144-U-426: skip only when this element already shows this
  // signature AND its hidden flag still matches. champ_select.js hides the
  // block directly on a roster gap without coming through here; trusting the
  // signature alone then left the chip hidden when the same payload came
  // back (the G3-11 "stale-signature trap").
  if (_CC_SIG.get(blockEl) === sig && blockEl.hidden === wantHidden) return;
  _CC_SIG.set(blockEl, sig);

  if (wantHidden) {
    // Cold load (null), or no_champions / another non-ok response: keep
    // the chip hidden (it is not informative without data).
    blockEl.hidden = true;
    return;
  }

  const v = _view(payload);
  const tier = v.tier;
  blockEl.hidden = false;
  blockEl.dataset.ccTier = tier;

  // item 213: lead with the CC-CHAIN seconds (the actionable number:
  // "how long one target can be locked down") not the bare cc-blended
  // EHP figure. EHP is kept as a secondary "effective HP under that CC
  // pressure" caption so the tier still has its underlying math, but it
  // no longer headlines the card. Every interpolated value below is a
  // fixed label or a number from _view(), never raw payload text.
  const allyAvg = v.allyAvg;
  const enemyAvg = v.enemyAvg;
  const allyCc = v.allyCc;
  const enemyCc = v.enemyCc;
  const tierLabel = _TIER_LABEL[tier];
  const verdict = _ccVerdict(v.allyCcS, v.enemyCcS);

  blockEl.innerHTML = (
    `<div class="cc-blended-ehp-threat-head">`
    + `<span class="cc-blended-ehp-threat-tier">${tierLabel}</span>`
    + `<span>CC chain on one target</span>`
    + `</div>`
    + `<div class="cc-blended-ehp-threat-row">`
    + `<span class="cc-blended-ehp-threat-row-label">Enemy can chain on you</span>`
    + `<span>`
    + `<span class="cc-blended-ehp-threat-row-value">${enemyCc}s</span> `
    + `<span class="cc-blended-ehp-threat-row-cc"`
    + ` title="Your team's effective HP under that CC pressure">`
    + `(your EHP ${allyAvg})</span>`
    + `</span>`
    + `</div>`
    + `<div class="cc-blended-ehp-threat-row">`
    + `<span class="cc-blended-ehp-threat-row-label">You can chain on them</span>`
    + `<span>`
    + `<span class="cc-blended-ehp-threat-row-value">${allyCc}s</span> `
    + `<span class="cc-blended-ehp-threat-row-cc"`
    + ` title="Enemy team's effective HP under your CC pressure">`
    + `(enemy EHP ${enemyAvg})</span>`
    + `</span>`
    + `</div>`
    + `<div class="cc-blended-ehp-threat-verdict">${verdict}</div>`
  );
}

// Reset helper for tests (clears the cache, the back-off, the open requests
// and the sig stamps).
export function _resetCcBlendedEhpThreat() {
  _CC_GUARD.reset();
  for (const k of Object.keys(_CC_CACHE)) delete _CC_CACHE[k];
  for (const k of Object.keys(_CC_TS))    delete _CC_TS[k];
  _CC_SIG = new WeakMap();
}

export const __test = {
  _cacheKey,
  _signature,
  _tierLabel,
  _ccVerdict,
  _CC_TTL_MS,
  _CC_FETCH_TIMEOUT_MS: GUARDED_TIMEOUT_MS,
  _CC_FAIL_BACKOFF_MS: GUARDED_FAIL_TTL_MS,
};
