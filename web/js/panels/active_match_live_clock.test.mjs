// web/js/panels/active_match_live_clock.test.mjs
//
// S144-U-726: one source order for every dashboard game clock - the header
// #game-time pill (web/js/main.js renderHeader) and the Active Match
// subtitle (#am-sub, _amSubClock). The live feed's game_time_s (the
// /api/state liveclient summary) first, the coach's game_time_s second, the
// coach's "M:SS" string last. The TFT coach file is written only when its
// advice changes, so its game_time_s can trail the game: the recorded row
// carries coach 1074.7 s beside liveclient 1086.8 s ("18:06"), and the
// header read 17:54 while the overlay read 18:06.
// ASCII only. Run with `node --test`.

import test from "node:test";
import assert from "node:assert";

import { amGameClockSeconds, __test as am } from "./active_match.js";

const sub = am._amSubClock;

test("the live feed's seconds win over the coach's last write", () => {
  const coach = { game_time_s: 1074.7, game_time: "18:06" };
  const lc = { game_time_s: 1086.8, game_time: "18:06" };
  assert.strictEqual(amGameClockSeconds(coach, lc), 1086.8);
  assert.strictEqual(sub(coach, lc), "18:06");
});

test("no usable live seconds falls back to the coach's seconds", () => {
  const coach = { game_time_s: 1107.716796875 };
  for (const lc of [null, undefined, {}, [], "x", 7,
                    { game_time_s: null }, { game_time_s: "1110" },
                    { game_time_s: NaN }, { game_time_s: Infinity },
                    // the raw Live Client envelope (ui_mock fixtures only)
                    // carries gameData, never game_time_s; its coach
                    // carries the same clock
                    { gameData: { gameTime: 1200 } }]) {
    assert.strictEqual(amGameClockSeconds(coach, lc), 1107.716796875);
    assert.strictEqual(sub(coach, lc), "18:27");
  }
});

test("the coach string is the last resort, as before", () => {
  assert.strictEqual(amGameClockSeconds({ game_time: "8:12" }, null), null);
  assert.strictEqual(sub({ game_time: "8:12" }, null), "8:12");
  assert.strictEqual(sub({ game_time: "8:12" }, { game_time_s: 500 }), "8:20");
});

test("a live 0 is a clock (game start), and a negative clamps to 0:00", () => {
  assert.strictEqual(sub({ game_time_s: 25.1 }, { game_time_s: 0 }), "0:00");
  assert.strictEqual(sub({ game_time_s: 25.1 }, { game_time_s: -3 }), "0:00");
});

test("no clock anywhere is the no-data dash, never a throw", () => {
  assert.strictEqual(amGameClockSeconds(null, null), null);
  assert.strictEqual(sub(null, null), "-");
  assert.strictEqual(sub(undefined, undefined), "-");
  assert.strictEqual(sub({}, {}), "-");
});

test("the one-argument call still reads the coach (existing call sites)", () => {
  assert.strictEqual(sub({ game_time_s: 765 }), "12:45");
});
