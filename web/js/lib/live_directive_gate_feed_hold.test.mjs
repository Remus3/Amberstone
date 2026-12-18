// web/js/lib/live_directive_gate_feed_hold.test.mjs
//
// S144-U-1005: a live-feed stall is not the loading screen. /api/state serves
// liveclient {} whenever the relay's last frame is over 5 s old
// (dashboard/_liveclient.py liveclient_summary), which in a :2999 mode is also
// what the loading screen looks like. Once the feed has answered in this
// match, an empty block while the LCU still reads in-match is a stall: the B4
// gate stays closed and the overlay phase stays in-game.
// ASCII only. Run with `node --test`.

import test from "node:test";
import assert from "node:assert";

import {
  FEED_HOLD_MS, FEED_MODE_KEYS, directivesAllowed, isLiveGame, liveFeedHeld, noteLiveFeed,
} from "./live_directive_gate.js";
import { nextOverlayPhase, overlayPhaseFromState } from "./overlay_phase.js";

const FEED = { level: 6, game_time_s: 120 };
const st = (phase, liveclient, mode_key = "sr") => ({ mode_key, lcu: { phase }, liveclient });
// Module state: every case starts from a definite out-of-match row.
const reset = () => noteLiveFeed(st("Lobby", {}));

test("a stall in a match whose feed has answered stays live, in every feed mode", () => {
  for (const mode of FEED_MODE_KEYS) {
    for (const phase of ["InProgress", "Reconnect"]) {
      reset();
      noteLiveFeed(st("InProgress", FEED, mode));
      const stall = st(phase, {}, mode);
      noteLiveFeed(stall);
      noteLiveFeed(stall);
      assert.strictEqual(isLiveGame(stall), true, mode + " " + phase);
      assert.strictEqual(directivesAllowed(stall), false, mode + " " + phase);
      assert.strictEqual(nextOverlayPhase("in-game", stall), "in-game", mode + " " + phase);
    }
  }
});

test("the loading screen, where the feed has not answered yet, stays coached", () => {
  reset();
  const loading = st("InProgress", {});
  noteLiveFeed(loading);
  assert.strictEqual(isLiveGame(loading), false);
  assert.strictEqual(nextOverlayPhase("loading", loading), "loading");
});

test("any definite phase outside the match drops the hold", () => {
  for (const phase of ["None", "Lobby", "ReadyCheck", "ChampSelect", "GameStart",
    "WaitingForStats", "EndOfGame", "SomeFuturePhase"]) {
    reset();
    noteLiveFeed(st("InProgress", FEED));
    noteLiveFeed(st(phase, {}));
    const next = st("InProgress", {});
    assert.strictEqual(liveFeedHeld(next), false, phase);
    assert.strictEqual(isLiveGame(next), false, phase);
    assert.strictEqual(nextOverlayPhase("in-game", next), "loading", phase);
  }
});

test("a late feed after the match does not arm the hold", () => {
  reset();
  noteLiveFeed(st("EndOfGame", FEED));
  assert.strictEqual(liveFeedHeld(st("InProgress", {})), false);
});

test("an LCU blink neither holds nor drops", () => {
  reset();
  noteLiveFeed(st("InProgress", FEED));
  const blank = { mode_key: "sr", lcu: {}, liveclient: {} };
  noteLiveFeed(blank);
  // No phase and no feed is no claim once the last block is old (inside
  // FEED_HOLD_MS it is S144-U-1007's blink): the gate fails open, the overlay
  // gates nothing.
  assert.strictEqual(isLiveGame(blank, Date.now() + FEED_HOLD_MS), false);
  assert.strictEqual(nextOverlayPhase("in-game", blank), "unknown");
  // The phase comes back before the feed does: still the same match.
  assert.strictEqual(isLiveGame(st("InProgress", {})), true);
  assert.strictEqual(nextOverlayPhase("unknown", st("InProgress", {})), "in-game");
  // The feed answering through a blink arms it: lcu.phase is blank for long stretches.
  reset();
  noteLiveFeed({ mode_key: "sr", lcu: {}, liveclient: FEED });
  assert.strictEqual(liveFeedHeld(st("InProgress", {})), true);
});

test("the hold never crosses modes, and a mode with no feed never arms it", () => {
  reset();
  noteLiveFeed(st("InProgress", FEED, "sr"));
  assert.strictEqual(liveFeedHeld(st("InProgress", {}, "aram")), false);
  reset();
  for (const mode of ["tft", "client", null, 7]) noteLiveFeed(st("InProgress", FEED, mode));
  for (const mode of ["sr", "tft", "client", null, 7]) {
    assert.strictEqual(liveFeedHeld(st("InProgress", {}, mode)), false, String(mode));
  }
});

test("the pure phase map is unchanged, and garbage never throws or arms", () => {
  reset();
  noteLiveFeed(st("InProgress", FEED));
  assert.strictEqual(overlayPhaseFromState(st("InProgress", {})), "loading");
  reset();
  for (const bad of [null, undefined, 7, "x", [], {}, { lcu: "x", liveclient: "y" },
    { mode_key: "sr", lcu: { phase: 12 }, liveclient: [] }]) {
    noteLiveFeed(bad);
    assert.strictEqual(liveFeedHeld(bad), false, JSON.stringify(bad));
  }
  assert.strictEqual(liveFeedHeld(st("InProgress", {})), false);
});
