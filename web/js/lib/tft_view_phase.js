// web/js/lib/tft_view_phase.js
//
// RM-2238: the gameflow phase a TFT match is read by. The Riot Client starts TFT
// itself, so the League client idles in phase "None" for the whole match, or is
// closed (no phase at all). The view router (main.js _viewAutoDerive) then chose
// the review page during the match and never opened it afterwards. The router is
// Settled and stays as it is: this corrects the phase it is given, from the
// server's tft_context (dashboard/routes_tft.py tft_context, the one authority).
//
// Only the page's TFT rows are ever corrected. tft_context can be a tick older than
// the rest of the page, so the page's own mode decides: "tft" for a running match,
// and "client" too for its end, because for an idle phase the server serves "post"
// with mode_key "client" only. There an IDLE phase (blank or "None") is corrected,
// and "Reconnect", which is still the match while the TFT client is up. Every other
// phase the League client names is passed through.
//
// MIRROR: dashboard/view_router_state.py tft_view_phase, compared case by case in
// tests/test_tft_view_phase_rm2238.py. Change both.

// The "last_match" post context comes from the match store, not from a match the
// server watched end: an RC restart mid-match serves it until RC has read the TFT
// client's log again. Such a post must last this long before it ends the match.
export const TFT_POST_SETTLE_MS = 15000;

// A start can be aborted: on 2026-12-13 a match read as running for 22 s with no
// round file, then the real one began. A match counts as played, so its end opens
// the review, once its round file has been read (liveclient.as_of), or after this
// long for one whose file is never read.
export const TFT_REAL_MATCH_MS = 120000;

/**
 * What the page remembers: match = it saw one running, real = that one was played,
 * sinceMs / postAtMs = when it began and first read as over, aborted = the last
 * tftViewLcu call ended a match that was never played.
 */
export function newTftViewMemo() {
  return { match: false, real: false, sinceMs: null, postAtMs: null, aborted: false };
}

const _obj = (v) => (v && typeof v === "object" && !Array.isArray(v) ? v : null);
const _idle = (phase) => !phase || phase === "None";

function _live(latest) {
  const lc = latest && latest.liveclient;
  return !!lc && Object.keys(lc).length > 0;
}

function _seen(memo, latest, nowMs) {
  if (!memo.match || memo.sinceMs === null) memo.sinceMs = nowMs;
  memo.match = true;
  memo.postAtMs = null;
  const lc = _obj(latest && latest.liveclient);
  if (_obj(lc && lc.as_of) || nowMs - memo.sinceMs >= TFT_REAL_MATCH_MS) memo.real = true;
}

function _forget(memo) {
  memo.match = false;
  memo.real = false;
  memo.sinceMs = null;
  memo.postAtMs = null;
}

/**
 * Is a TFT match running that the League client does not name? A stale TFT flag
 * with no live block is not one (item 281) unless this page already saw the match.
 *
 * @param {object} memo - newTftViewMemo; read only here.
 * @param {*} phase - lcu.phase as served.
 * @param {object|null} latest - tft_context + liveclient of the same state row.
 * @param {*} mode - the page's mode (state.mode).
 * @returns {boolean}
 */
export function tftMatchUnnamed(memo, phase, latest, mode) {
  const ctx = _obj(latest && latest.tft_context);
  if (mode !== "tft" || !ctx || ctx.phase !== "match") return false;
  if (phase === "Reconnect") return _live(latest);
  return _idle(phase) && (memo.match || _live(latest));
}

/**
 * The lcu block the view router reads. "InProgress" while an unnamed TFT match
 * runs, then "EndOfGame" on the one call that ends a match that was played; the
 * lcu as given in every other case. After a call that sets memo.aborted the caller
 * drops its own in-game sticky: the match is over and there is nothing to review.
 *
 * @param {object} memo - newTftViewMemo, kept by the caller.
 * @param {object} lcu - the served lcu block; never mutated.
 * @param {object|null} latest - as tftMatchUnnamed.
 * @param {*} mode - as tftMatchUnnamed.
 * @param {number} [nowMs] - the clock, for tests.
 * @returns {object}
 */
export function tftViewLcu(memo, lcu, latest, mode, nowMs = Date.now()) {
  memo.aborted = false;
  if (mode !== "tft" && mode !== "client") {
    _forget(memo);
    return lcu;
  }
  const phase = lcu && lcu.phase;
  const ctx = _obj(latest && latest.tft_context) || {};
  if (tftMatchUnnamed(memo, phase, latest, mode)) {
    _seen(memo, latest, nowMs);
    return { ...lcu, phase: "InProgress" };
  }
  if (!_idle(phase)) {
    if (mode === "tft" && ctx.phase === "match") _seen(memo, latest, nowMs);
    else _forget(memo);
    return lcu;
  }
  if (ctx.phase !== "post" || !memo.match) {
    memo.postAtMs = null;
    return lcu;
  }
  if (ctx.source === "last_match") {
    if (memo.postAtMs === null) memo.postAtMs = nowMs;
    if (nowMs - memo.postAtMs < TFT_POST_SETTLE_MS) return lcu;
  }
  const played = memo.real;
  _forget(memo);
  memo.aborted = !played;
  return played ? { ...lcu, phase: "EndOfGame" } : lcu;
}

function _inTft(latest, phase) {
  const c = latest && latest.tft_context;
  return !!c && typeof c === "object" && c.active === true && c.phase === phase;
}

/** Is the League client in a TFT lobby (or queue)? `latest` = state.latest. */
export function isTftLobby(latest) {
  return _inTft(latest, "lobby");
}

/** Was the last game a TFT one that ended lately? `latest` = state.latest. */
export function isTftPost(latest) {
  return _inTft(latest, "post");
}
