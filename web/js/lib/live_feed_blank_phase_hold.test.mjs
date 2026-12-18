// web/js/lib/live_feed_blank_phase_hold.test.mjs
//
// S144-U-1007: the live feed and the LCU fallback both come through the :8889
// relay, so one tick can serve liveclient {} AND lcu {}
// (dashboard/_liveclient.py). A fresh live block bridges that tick for
// FEED_HOLD_MS in the same feed mode; and while the feed answers, a blank
// phase alone never reads as "no game" to Active Match.
// ASCII only. Run with `node --test`.

import test from "node:test";
import assert from "node:assert";

import {
  FEED_HOLD_MS, FEED_MODE_KEYS, isLiveGame, liveFeedBlock, liveMatchPhase, noteLiveFeed,
} from "./live_directive_gate.js";

const FEED = { level: 6, game_time_s: 120 };
const T0 = 1_000_000;
const st = (lcu, liveclient, mode_key = "sr") => ({ mode_key, lcu, liveclient });
const BLANKS = [{}, null, undefined, { phase: "" }, { phase: null }, { phase: 7 }, "x"];
// Module state: every case starts from a definite out-of-match row.
const arm = (mode = "sr") => {
  noteLiveFeed(st({ phase: "Lobby" }, {}), T0);
  noteLiveFeed(st({ phase: "InProgress" }, FEED, mode), T0);
};

test("a tick with no feed and no phase is held, in every feed mode", () => {
  for (const mode of FEED_MODE_KEYS) {
    for (const lcu of BLANKS) {
      arm(mode);
      const blink = st(lcu, {}, mode);
      noteLiveFeed(blink, T0 + 2000);
      assert.strictEqual(liveFeedBlock(blink, T0 + 2000), FEED, mode);
      assert.strictEqual(isLiveGame(blink, T0 + 2000), true, mode);
      assert.strictEqual(liveMatchPhase(blink, T0 + 2000), "InProgress", mode);
    }
  }
});

test("the hold ends at FEED_HOLD_MS, so it cannot reach the next match", () => {
  arm();
  const blink = st({}, {});
  noteLiveFeed(blink, T0 + FEED_HOLD_MS - 1);
  assert.strictEqual(isLiveGame(blink, T0 + FEED_HOLD_MS - 1), true);
  for (const now of [T0 + FEED_HOLD_MS, T0 - 1]) {
    assert.strictEqual(isLiveGame(blink, now), false);
    assert.strictEqual(liveFeedBlock(blink, now), blink.liveclient);
    assert.strictEqual(liveMatchPhase(blink, now), "");
  }
});

test("a definite phase outside the match drops it, None included", () => {
  for (const phase of ["None", "Lobby", "ChampSelect", "GameStart", "EndOfGame"]) {
    arm();
    noteLiveFeed(st({ phase }, {}), T0 + 1);
    const blink = st({}, {});
    assert.strictEqual(isLiveGame(blink, T0 + 2), false, phase);
    assert.strictEqual(liveFeedBlock(blink, T0 + 2), blink.liveclient, phase);
    assert.strictEqual(liveMatchPhase(blink, T0 + 2), "", phase);
  }
});

test("it never crosses modes, and a mode with no feed never gets it", () => {
  arm();
  for (const mode of ["aram", "tft", "client", null, 7]) {
    const blink = st({}, {}, mode);
    assert.strictEqual(isLiveGame(blink, T0 + 1), false, String(mode));
    assert.strictEqual(liveFeedBlock(blink, T0 + 1), blink.liveclient, String(mode));
    assert.strictEqual(liveMatchPhase(blink, T0 + 1), "", String(mode));
  }
});

test("a blank phase with the feed up is the match, for as long as the feed answers", () => {
  for (const mode of FEED_MODE_KEYS) {
    for (const lcu of BLANKS) {
      assert.strictEqual(liveMatchPhase(st(lcu, FEED, mode), T0), "InProgress", mode);
    }
  }
  // Outside the :2999 modes active_match.js amStickyPhase holds the phase.
  assert.strictEqual(liveMatchPhase(st({}, FEED, "tft"), T0), "");
  assert.strictEqual(liveMatchPhase(st({}, FEED, "client"), T0), "");
});

test("a definite phase is returned as it is, feed or not, and garbage is blank", () => {
  arm();
  for (const phase of ["InProgress", "ChampSelect", "EndOfGame", "None", "Future"]) {
    assert.strictEqual(liveMatchPhase(st({ phase }, FEED), T0 + 1), phase);
    assert.strictEqual(liveMatchPhase(st({ phase }, {}), T0 + 1), phase);
  }
  for (const junk of [null, undefined, 7, "x", {}]) {
    assert.strictEqual(liveMatchPhase(junk, T0 + 1), "");
  }
});

// S144-U-1009: the match is still running in "Reconnect"; the feed says whether
// the operator is in it.
test("Reconnect is the match while the feed answers or is bridged, then itself", () => {
  const at = (lc, mode, now) => liveMatchPhase(st({ phase: "Reconnect" }, lc, mode), now);
  for (const mode of FEED_MODE_KEYS) {
    noteLiveFeed(st({ phase: "Lobby" }, {}), T0);
    assert.strictEqual(at({}, mode, T0), "Reconnect", "no feed seen in this match");
    assert.strictEqual(at(FEED, mode, T0), "InProgress", mode);
    arm(mode);
    noteLiveFeed(st({ phase: "Reconnect" }, {}, mode), T0 + 1);
    assert.strictEqual(at({}, mode, T0 + FEED_HOLD_MS - 1), "InProgress", mode);
    assert.strictEqual(at({}, mode, T0 + FEED_HOLD_MS), "Reconnect", mode);
    assert.strictEqual(at({}, mode === "sr" ? "aram" : "sr", T0 + 1), "Reconnect", "another mode");
  }
  // No :2999 feed to ask: active_match.js amTftReconnectPhase reads the TFT client.
  for (const mode of ["tft", "client", null]) {
    assert.strictEqual(at(FEED, mode, T0 + 1), "Reconnect", String(mode));
  }
});
