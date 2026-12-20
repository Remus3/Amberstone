// live_directive_gate.js - B4 (RM-189) client-side directive gate.
//
// Riot's third-party rules ban "notifications that dictate player action based
// on the current game state". The AUTHORITATIVE gate is server-side: while a
// game is live, dashboard/_state_builder.py blanks the coach imperatives
// (suppress_live_directives) and the deterministic callout / lead feeds
// (suppress_live_envelope), so a compliant client has nothing to paint.
//
// This module is DEFENCE IN DEPTH ONLY. It exists because the served envelope
// is cached client-side (state.latest) and replayed on re-render, so a payload
// captured a tick before the game started could still repaint a directive
// after it. It is deliberately NOT the only gate: a renderer-only boundary
// still ships the banned content to the client, where a reviewer can read it
// straight off the network tab.
//
// PREDICATE - why not the health flags. `health.aram_mode` and friends are
// MIRRORED onto the served health during LCU champ select by
// apply_preflip_mirror (dashboard/_state_builder.py), so the flags alone
// cannot tell "in an ARAM" from "sitting in an ARAM lobby". Champ select is
// pre-game, where coaching is explicitly still allowed and is the single most
// useful surface RC has. So the client predicate is instead:
//
//     a game-shaped mode_key  AND  a non-empty liveclient
//
// `liveclient` is {} until a game is actually running (measured against the
// live endpoint 2026-08-12), which is the same contract the game-monitor tick
// already uses. Server-side the equivalent question is answered by
// is_live_game(health, preflip_active), which HAS the preflip flag and does
// not need this proxy.

//
// S134 T1 - the second arm. MEASURED 2026-10-25 in a live TFT match: TFT now
// runs as a standalone TFTClient process with NOTHING listening on :2999, so
// `liveclient` stayed {} for the whole match and the arm above never fired; the
// dashboard painted SR callouts ("Drake spawns 5:00 - set up vision") through
// the game. Outside the :2999 feed modes the LCU gameflow phase is the live
// signal: an in-match phase is never champ select. The feed modes keep the
// liveclient contract, so their loading screen (LCU already InProgress,
// liveclient not answering yet) stays coached exactly as before.
//
// S144-T-1668 - "Reconnect" is in-match too: the game is still running and the
// client is reconnecting to it. Every other in-game predicate in the tree says
// so (web/js/lib/overlay_phase.js _GAME, tft/tft_standalone.py IN_GAME_PHASES,
// core/hot_reload.py IN_GAME_PHASES); accepting only "InProgress" opened this
// gate for a TFT match in Reconnect. "GameStart" (the loading screen) stays
// out on purpose, for the same reason the feed modes' loading screen does.
//
// The exported lists are frozen (S144-T-1670): every importer shares them, so
// a push or splice by one consumer would re-shape this gate for all of them.

const GAME_MODE_KEYS = Object.freeze(["sr", "aram", "arena", "tft", "brawl"]);

// Modes whose live state arrives through the League :2999 Live Client API.
const FEED_MODE_KEYS = Object.freeze(["sr", "aram", "arena", "brawl"]);

// LCU gameflow phases during which a match is being played (exact strings).
const _IN_MATCH_PHASES = Object.freeze(["InProgress", "Reconnect"]);

function _isNonEmptyObject(v) {
  return !!v && typeof v === "object" && Object.keys(v).length > 0;
}

function _lcuInMatch(state) {
  const lcu = state.lcu;
  return !!lcu && typeof lcu === "object" && !Array.isArray(lcu)
    && _IN_MATCH_PHASES.indexOf(lcu.phase) !== -1;
}

// S144-U-1007 - no phase was read this tick (lcu {} on a failed or stale read).
// "None" is a phase: the client answered that it has no game.
function _blankPhase(state) {
  const lcu = state.lcu;
  return !(lcu && typeof lcu === "object" && typeof lcu.phase === "string" && lcu.phase);
}

// S144-U-1005 - the feed hold. The server serves liveclient {} whenever the
// relay's last frame is over 5 s old (dashboard/_liveclient.py
// liveclient_summary), which in a feed mode is exactly what the loading screen
// looks like. So a relay stall mid-game opened this gate and, through
// lib/overlay_phase.js, stripped the overlay to its loading set. The hold
// remembers the feed mode whose :2999 has answered in this match; an empty
// block is then a stall while the LCU still reads in-match. Any definite phase
// outside the match (GameStart, the next loading screen, included) drops it. A
// blank phase is the LCU blink and is no claim either way.
// Guards: live_directive_gate_feed_hold.test.mjs, tests/snapshot_panels/
// test_live_feed_stall_holds_the_game_s144u1005.py.
let _feedSeenMode = "";

// S144-U-1006 - the last live block and when it arrived (see liveFeedBlock).
// 15 s rides out a few failed relay polls; past it the numbers are too old to
// show as live.
const FEED_HOLD_MS = 15000;
let _feedBlock = null;
let _feedAtMs = 0;

/**
 * Note one /api/state tick for the feed hold. main.js onState calls it once
 * per tick, before any renderer asks the gate.
 *
 * @param {object|null} state - as isLiveGame.
 * @param {number} [nowMs] - the clock, for tests.
 */
function noteLiveFeed(state, nowMs = Date.now()) {
  if (!state || typeof state !== "object") return;
  const lcu = state.lcu;
  const phase = lcu && typeof lcu === "object" && typeof lcu.phase === "string"
    ? lcu.phase : "";
  if (phase && _IN_MATCH_PHASES.indexOf(phase) === -1) {
    _feedSeenMode = "";
    _feedBlock = null;
  } else if (FEED_MODE_KEYS.indexOf(state.mode_key) !== -1
      && _isNonEmptyObject(state.liveclient)) {
    _feedSeenMode = state.mode_key;
    _feedBlock = state.liveclient;
    _feedAtMs = nowMs;
  }
}

/** True when this in-match tick's mode has had a live feed in this match. */
function liveFeedHeld(state) {
  return !!state && typeof state === "object" && _feedSeenMode !== ""
    && state.mode_key === _feedSeenMode && _lcuInMatch(state);
}

// The last live block is under FEED_HOLD_MS old.
function _feedFresh(nowMs) {
  const age = nowMs - _feedAtMs;
  return !!_feedBlock && age >= 0 && age < FEED_HOLD_MS;
}

// S144-U-1007 - the feed and the LCU fallback both come through the :8889
// relay, so one bad read can drop the block AND the phase. A blank phase is no
// proof of a match, so only a fresh block bridges it; past FEED_HOLD_MS the
// row is no claim again, and no next match can start inside it.
function _blinkHeld(state, nowMs) {
  return !!state && typeof state === "object" && _blankPhase(state)
    && _feedBridged(state, nowMs);
}

// This mode's feed answered under FEED_HOLD_MS ago, in this match.
function _feedBridged(state, nowMs) {
  return state.mode_key === _feedSeenMode && _feedFresh(nowMs);
}

/**
 * S144-U-1007 - the LCU phase Active Match renders by. The read drops for long
 * stretches mid-game, and each blank tick told the operator "no in-game
 * session" and dropped their item overrides. In a :2999 mode a blank phase is
 * "InProgress" while the feed answers or is held; a definite phase is returned
 * as it is. TFT has no feed here: active_match.js amStickyPhase holds it.
 * S144-U-1009: "Reconnect" is the one definite phase that asks the feed too. The
 * match is still running, so a feed that answers means the operator is in it.
 * Guards: live_feed_blank_phase_hold.test.mjs, tests/snapshot_panels/
 * test_live_feed_and_phase_drop_together_s144u1007.py.
 *
 * @param {object|null} state - as isLiveGame.
 * @param {number} [nowMs] - the clock, for tests.
 * @returns {string} "" when no phase is known.
 */
function liveMatchPhase(state, nowMs = Date.now()) {
  if (!state || typeof state !== "object") return "";
  const phase = _blankPhase(state) ? "" : state.lcu.phase;
  if (phase && phase !== "Reconnect") return phase;
  const up = FEED_MODE_KEYS.indexOf(state.mode_key) !== -1
    && (_isNonEmptyObject(state.liveclient) || _feedBridged(state, nowMs));
  return up ? "InProgress" : phase;
}

/**
 * S144-U-1006 - the live block the panels draw from. One failed relay poll
 * serves liveclient {} for that tick, and every panel that reads the block hid
 * itself and came back on the next one: the dashboard column jumped 374 px and
 * three overlay widgets blinked. A live block is returned as it is; an empty
 * one, while liveFeedHeld or on a blank phase (S144-U-1007), is answered with
 * the last block for FEED_HOLD_MS.
 * Never for the B4 gate or the game clock, which keep their own holds.
 * Guards: live_feed_block_hold.test.mjs, tests/snapshot_panels/
 * test_live_feed_stall_keeps_the_panels_s144u1006.py.
 *
 * @param {object|null} state - as isLiveGame.
 * @param {number} [nowMs] - the clock, for tests.
 * @returns {object|null}
 */
function liveFeedBlock(state, nowMs = Date.now()) {
  const raw = (state && typeof state === "object" && state.liveclient) || null;
  if (_isNonEmptyObject(raw) || !_feedFresh(nowMs)) return raw;
  return liveFeedHeld(state) || _blinkHeld(state, nowMs) ? _feedBlock : raw;
}

// S144-U-1010 - the coach keys the server fills from the TFT round file, the
// mirror of _TFT_STANDALONE_COACH_FILL in dashboard/_state_builder.py.
const TFT_ROUND_KEYS = Object.freeze(["health", "hp", "game_time_s", "game_time",
  "standing", "board_size", "board_str", "players_alive", "tft_board",
  "tft_players", "tft_as_of"]);
let _tftRow = null;  // { liveclient, coach, atMs } of the last row with a round file

const _isRow = (v) => _isNonEmptyObject(v) && !Array.isArray(v);
const _hasRows = (v) => Array.isArray(v) && v.length > 0;
const _isBlankValue = (v) => v === null || v === undefined || v === "" || v === 0
  || (typeof v === "object" && Object.keys(v).length === 0);

/**
 * S144-U-1010 - the /api/state row the page draws. TFT has no :2999: the server
 * builds its live block from the round file only while the LCU snapshot says a
 * TFT match is running, so one dropped snapshot served liveclient {} and the raw
 * coach file. The board, the lobby and the placement went away mid-game and the
 * dashboard said the client had not written its first round yet.
 * A TFT row with a blank phase and no live block is answered with the last round
 * file for FEED_HOLD_MS. A fresh coach value wins, as on the server; a coach file
 * the server had called stale stays out. coach.tft_live and the phase stay as
 * served. A definite phase with no live block ends the hold. main.js passes every
 * /api/state row through here first; any other row comes back as it is.
 * Guards: tft_round_hold.test.mjs, tests/snapshot_panels/
 * test_tft_round_file_rides_out_lcu_blink_s144u1010.py.
 *
 * @param {object|null} st - one /api/state envelope; never mutated.
 * @param {number} [nowMs] - the clock, for tests.
 * @returns {object|null}
 */
function holdTftRound(st, nowMs = Date.now()) {
  if (!_isRow(st)) return st;
  const tft = st.mode_key === "tft";
  if (tft && _isRow(st.liveclient)) {
    const lc = st.liveclient;
    _tftRow = _hasRows(lc.board) || _hasRows(lc.players)
      ? { liveclient: lc, coach: _isRow(st.coach) ? st.coach : {}, atMs: nowMs } : null;
    return st;
  }
  if (!_blankPhase(st)) {
    _tftRow = null;
    return st;
  }
  const age = _tftRow ? nowMs - _tftRow.atMs : -1;
  if (!tft || age < 0 || age >= FEED_HOLD_MS) return st;
  const held = _tftRow.coach;
  const coach = { ...(held.coach_stale || !_isRow(st.coach) ? held : st.coach) };
  for (const k of TFT_ROUND_KEYS) {
    if (_isBlankValue(coach[k]) && !_isBlankValue(held[k])) coach[k] = held[k];
  }
  if (_isRow(st.coach) && "tft_live" in st.coach) coach.tft_live = st.coach.tft_live;
  return { ...st, liveclient: _tftRow.liveclient, coach };
}

/**
 * True when a game is actually running.
 *
 * @param {object|null} state - the /api/state envelope (or the dashboard's
 *   state.latest cache, which carries the same mode_key / liveclient / lcu).
 * @param {number} [nowMs] - the clock, for tests.
 * @returns {boolean} false for null/garbage/idle/champ-select.
 */
function isLiveGame(state, nowMs = Date.now()) {
  if (!state || typeof state !== "object") return false;
  if (GAME_MODE_KEYS.indexOf(state.mode_key) !== -1
      && _isNonEmptyObject(state.liveclient)) return true;
  if (liveFeedHeld(state)) return true;  // S144-U-1005: a stall, not a loading screen
  if (_blinkHeld(state, nowMs)) return true;  // S144-U-1007: feed and phase dropped together
  // No :2999 feed (TFT, or a live game whose mode RC has not resolved).
  return FEED_MODE_KEYS.indexOf(state.mode_key) === -1 && _lcuInMatch(state);
}

// The coach fields the server blanks while a game is live - a mirror of
// LIVE_SUPPRESSED_FIELDS in dashboard/_state_builder.py, pinned equal by
// tests/test_b4_client_directive_gate.py.
const LIVE_SUPPRESSED_FIELDS = Object.freeze([
  "action", "immediate", "fight_rule", "next", "risk",
  "target_priority", "round_strategy", "choices",
]);

/**
 * A copy of a coach payload with every LIVE_SUPPRESSED_FIELDS key blanked:
 * [] for choices (as the server does - coach_choices.js Array.isArray-tests
 * it) and "" for the rest (the server sends null; both are falsy to every
 * renderer). For renderers that read the coach payload directly instead of a
 * feed this module already gates; the input is never mutated (it is the
 * replayed state.latest cache). Absent fields stay absent; a non-object
 * passes through unchanged.
 *
 * S144-T-1669 - the copy is made with object spread, which DEFINES each own
 * key. Object.assign SETS them instead, so a "__proto__" key (an ordinary own
 * property after JSON.parse) re-prototyped the copy: the key vanished and its
 * value's fields read off the copy through inheritance.
 *
 * @param {object} coach - the coach payload (/api/state.coach).
 * @returns {object}
 */
function withoutLiveDirectives(coach) {
  if (!coach || typeof coach !== "object" || Array.isArray(coach)) return coach;
  const out = { ...coach };
  for (const f of LIVE_SUPPRESSED_FIELDS) {
    if (Object.prototype.hasOwnProperty.call(out, f)) {
      out[f] = (f === "choices") ? [] : "";
    }
  }
  return out;
}

/**
 * True when a coach imperative may be painted.
 *
 * Fail-SAFE on garbage: an unreadable state is not a live game, so directives
 * are allowed. The compliance guarantee rests on the server blanking the
 * fields, not on this returning false - a fail-closed default here would
 * instead blank the legitimate pre-game and post-game coaching surfaces every
 * time a tick arrived malformed.
 *
 * @param {object|null} state - the /api/state envelope.
 * @returns {boolean}
 */
function directivesAllowed(state) {
  return !isLiveGame(state);
}

// Dual export, mirroring web/js/lib/overlay_priority.js: ES module for the
// browser, CommonJS for the node-run test. The browser never sees `module`.
if (typeof module !== "undefined" && module.exports) {
  module.exports = { isLiveGame, directivesAllowed, withoutLiveDirectives,
    noteLiveFeed, liveFeedHeld, liveFeedBlock, liveMatchPhase, holdTftRound, FEED_HOLD_MS,
    GAME_MODE_KEYS, FEED_MODE_KEYS, LIVE_SUPPRESSED_FIELDS };
}
export { isLiveGame, directivesAllowed, withoutLiveDirectives,
  noteLiveFeed, liveFeedHeld, liveFeedBlock, liveMatchPhase, holdTftRound, FEED_HOLD_MS,
  GAME_MODE_KEYS, FEED_MODE_KEYS, LIVE_SUPPRESSED_FIELDS };
