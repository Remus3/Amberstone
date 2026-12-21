// web/js/lib/tft_view_phase.js
//
// RM-2238: the gameflow phase a TFT match is read by. The Riot Client starts TFT
// itself, so the League client idles in phase "None" for the whole match, or is
// closed (no phase at all). The view router (main.js _viewAutoDerive) then chose
// the review page during the match and never opened it afterwards. The router is
// Settled and stays as it is: this corrects the phase it is given, from the
// server's tft_context (dashboard/routes_tft.py tft_context, the one authority).
//
// Only an IDLE phase is ever corrected (blank or "None"). A phase the League
// client does name is passed through, so every other mode, and TFT started from
// the League client, routes exactly as before.
//
// MIRROR: dashboard/view_router_state.py tft_view_phase, compared case by case in
// tests/test_tft_view_phase_rm2238.py. Change both.

// The "last_match" post context comes from the match store, not from a match the
// server watched end: an RC restart mid-match serves it until RC has read the TFT
// client's log again. Such a post must last this long before it ends the match.
export const TFT_POST_SETTLE_MS = 15000;

/** A fresh memo: has this page seen the match, and since when is it "over". */
export function newTftViewMemo() {
  return { match: false, postAtMs: null };
}

const _obj = (v) => (v && typeof v === "object" && !Array.isArray(v) ? v : null);
const _idle = (phase) => !phase || phase === "None";

function _live(latest) {
  const lc = latest && latest.liveclient;
  return !!lc && Object.keys(lc).length > 0;
}

/**
 * Is a TFT match running that the League client does not name? A stale TFT flag
 * with no live block is not one (item 281) unless this page already saw the match.
 *
 * @param {{match: boolean}} memo - read only here.
 * @param {*} phase - lcu.phase as served.
 * @param {object|null} latest - tft_context + liveclient of the same state row.
 * @returns {boolean}
 */
export function tftMatchUnnamed(memo, phase, latest) {
  const ctx = _obj(latest && latest.tft_context);
  return _idle(phase) && !!ctx && ctx.phase === "match" && (memo.match || _live(latest));
}

/**
 * The lcu block the view router reads. "InProgress" while an unnamed TFT match
 * runs, then "EndOfGame" on the one call that ends a match this page saw; the lcu
 * as given in every other case.
 *
 * @param {{match: boolean, postAtMs: number|null}} memo - kept by the caller.
 * @param {object} lcu - the served lcu block; never mutated.
 * @param {object|null} latest - as tftMatchUnnamed.
 * @param {number} [nowMs] - the clock, for tests.
 * @returns {object}
 */
export function tftViewLcu(memo, lcu, latest, nowMs = Date.now()) {
  const phase = lcu && lcu.phase;
  const ctx = _obj(latest && latest.tft_context) || {};
  if (!_idle(phase)) {
    memo.match = ctx.phase === "match";
    memo.postAtMs = null;
    return lcu;
  }
  if (tftMatchUnnamed(memo, phase, latest)) {
    memo.match = true;
    memo.postAtMs = null;
    return { ...lcu, phase: "InProgress" };
  }
  if (ctx.phase !== "post" || !memo.match) {
    memo.postAtMs = null;
    return lcu;
  }
  if (ctx.source === "last_match") {
    if (memo.postAtMs === null) memo.postAtMs = nowMs;
    if (nowMs - memo.postAtMs < TFT_POST_SETTLE_MS) return lcu;
  }
  memo.match = false;
  memo.postAtMs = null;
  return { ...lcu, phase: "EndOfGame" };
}
