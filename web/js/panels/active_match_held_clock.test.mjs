// web/js/panels/active_match_held_clock.test.mjs
//
// S144-U-1004: the game clock never runs backwards inside one game. The
// server serves an empty liveclient summary while the relay frame is over
// 5 s old, and the coach's game_time_s is the time of its last write, so a
// stale tick used to drop the header pill and the Active Match subtitle from
// the feed's 18:30 back to the coach's 18:27. amHeldGameClockSeconds holds
// the last live clock per mode until the coach clock passes it;
// amForgetHeldGameClock drops it between games.
// ASCII only. Run with `node --test`.

import test from "node:test";
import assert from "node:assert";

import {
  amHeldGameClockSeconds as held,
  amForgetHeldGameClock as forget,
  __test as am,
} from "./active_match.js";

const sub = am._amSubClock;

test("a stale tick holds the last live clock while the coach trails it", () => {
  forget();
  const coach = { game_time_s: 1107.7 };
  assert.strictEqual(held(coach, { game_time_s: 1110 }, "arena"), 1110);
  assert.strictEqual(held(coach, {}, "arena"), 1110);
  assert.strictEqual(sub(coach, {}, "arena"), "18:30");
});

test("the coach clock takes over once it passes the hold", () => {
  forget();
  held({ game_time_s: 1107.7 }, { game_time_s: 1110 }, "arena");
  assert.strictEqual(held({ game_time_s: 1121.4 }, {}, "arena"), 1121.4);
});

test("a live clock always wins, even one earlier than the hold", () => {
  forget();
  held({}, { game_time_s: 1800 }, "sr");
  // A new game's feed starts at 0: the live clock is the truth.
  assert.strictEqual(held({ game_time_s: 900 }, { game_time_s: 4 }, "sr"), 4);
  assert.strictEqual(held({ game_time_s: 2 }, {}, "sr"), 4);
});

test("the hold never crosses modes", () => {
  forget();
  held({}, { game_time_s: 1110 }, "arena");
  assert.strictEqual(held({ game_time_s: 30 }, {}, "aram"), 30);
});

test("forget drops the hold between games", () => {
  forget();
  held({}, { game_time_s: 1110 }, "arena");
  forget();
  assert.strictEqual(held({ game_time_s: 32 }, {}, "arena"), 32);
});

test("no mode means no hold (the pure order of S144-U-726)", () => {
  forget();
  held({}, { game_time_s: 1110 }, "arena");
  assert.strictEqual(held({ game_time_s: 30 }, {}), 30);
  assert.strictEqual(held({ game_time_s: 30 }, {}, ""), 30);
  assert.strictEqual(sub({ game_time_s: 765 }), "12:45");
  // and a mode-less live clock is not held
  forget();
  held({}, { game_time_s: 1110 });
  assert.strictEqual(held({ game_time_s: 30 }, {}, "arena"), 30);
});

test("no coach clock and no live clock is still null (the caller's fallback)", () => {
  forget();
  held({}, { game_time_s: 1110 }, "arena");
  assert.strictEqual(held({}, {}, "arena"), null);
  assert.strictEqual(held(null, null, "arena"), null);
});
