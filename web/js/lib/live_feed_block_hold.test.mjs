// web/js/lib/live_feed_block_hold.test.mjs
//
// S144-U-1006: one failed relay poll serves liveclient {} for that tick
// (dashboard/_liveclient.py liveclient_summary). liveFeedBlock answers such a
// tick with the last block for FEED_HOLD_MS, inside the same match only.
// ASCII only. Run with `node --test`.

import test from "node:test";
import assert from "node:assert";

import {
  FEED_HOLD_MS, FEED_MODE_KEYS, liveFeedBlock, noteLiveFeed,
} from "./live_directive_gate.js";

const FEED = { level: 6, game_time_s: 120 };
const T0 = 1_000_000;
const st = (phase, liveclient, mode_key = "sr") => ({ mode_key, lcu: { phase }, liveclient });
// Module state: every case starts from a definite out-of-match row.
const arm = (mode = "sr") => {
  noteLiveFeed(st("Lobby", {}), T0);
  noteLiveFeed(st("InProgress", FEED, mode), T0);
};

test("a live block is returned as it is, never a held one", () => {
  arm();
  const next = { level: 7, game_time_s: 121 };
  assert.strictEqual(liveFeedBlock(st("InProgress", next), T0 + 1), next);
});

test("an empty tick in the same match gets the last block, in every feed mode", () => {
  for (const mode of FEED_MODE_KEYS) {
    for (const phase of ["InProgress", "Reconnect"]) {
      for (const empty of [{}, null, undefined]) {
        arm(mode);
        const stall = st(phase, empty, mode);
        noteLiveFeed(stall, T0 + 2000);
        assert.strictEqual(liveFeedBlock(stall, T0 + 2000), FEED, mode + " " + phase);
      }
    }
  }
});

test("the hold ends at FEED_HOLD_MS, counted from the last live block", () => {
  arm();
  const stall = st("InProgress", {});
  // An empty tick never renews it.
  noteLiveFeed(stall, T0 + FEED_HOLD_MS - 1);
  assert.strictEqual(liveFeedBlock(stall, T0 + FEED_HOLD_MS - 1), FEED);
  assert.strictEqual(liveFeedBlock(stall, T0 + FEED_HOLD_MS), stall.liveclient);
  // A clock set back is no claim about the block's age.
  assert.strictEqual(liveFeedBlock(stall, T0 - 1), stall.liveclient);
});

test("the end of the match drops the block for good", () => {
  for (const phase of ["None", "Lobby", "ChampSelect", "GameStart", "EndOfGame"]) {
    arm();
    const after = st(phase, {});
    assert.strictEqual(liveFeedBlock(after, T0 + 1), after.liveclient, phase);
    noteLiveFeed(after, T0 + 1);
    const loading = st("InProgress", {});
    assert.strictEqual(liveFeedBlock(loading, T0 + 2), loading.liveclient, phase);
  }
});

test("another mode, a blank phase and a mode with no feed get no held block", () => {
  arm();
  for (const row of [st("InProgress", {}, "aram"), st("InProgress", {}, "tft"),
    st("InProgress", {}, "client"), st("", {}), { mode_key: "sr", liveclient: {} }]) {
    assert.strictEqual(liveFeedBlock(row, T0 + 1), row.liveclient);
  }
});

test("no state is null, and garbage never throws", () => {
  arm();
  for (const junk of [null, undefined, 7, "x"]) {
    assert.strictEqual(liveFeedBlock(junk, T0 + 1), null);
  }
});
