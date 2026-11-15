// web/js/panels/active_match_spike_now_minute.test.mjs
//
// S144-U-479: the Active Match spike-curve "now" marker minute.
//
// /api/state.liveclient is dashboard/_liveclient.py liveclient_summary(). It
// sends the game clock as game_time_s and never a gameData block (gameData is
// only in the ?ui_mock=1 fixtures, which carry the raw Live Client envelope).
// _renderSpikeCurveFromCtx read gameData.gameTime alone and fell back to 0, so
// on a real game the dashed "now" line sat at minute 0 for the whole match.
//
// _amLiveNowMinute: the summary key first, the raw envelope second, null (no
// marker) for an absent or junk clock, clamped to the 0..40 axis.
// ASCII only. Run with `node --test`.

import test from "node:test";
import assert from "node:assert";

import { __test as am } from "./active_match.js";

const f = am._amLiveNowMinute;

test("the summary clock game_time_s names the minute (no gameData sent)", () => {
  // liveclient_summary() at 18:42 - whole seconds, no gameData key.
  assert.strictEqual(f({ game_time_s: 1122, game_time: "18:42" }), 19);
  assert.strictEqual(f({ game_time_s: 600 }), 10);
  assert.strictEqual(f({ game_time_s: 29 }), 0);
  assert.strictEqual(f({ game_time_s: 0 }), 0);
});

test("the summary key wins over a raw envelope clock", () => {
  assert.strictEqual(f({ game_time_s: 1500, gameData: { gameTime: 60 } }), 25);
});

test("the raw envelope gameData.gameTime still names the minute (ui_mock fixtures)", () => {
  assert.strictEqual(f({ gameData: { gameTime: 1122.4 } }), 19);
  assert.strictEqual(f({ game_time_s: null, gameData: { gameTime: 738 } }), 12);
  assert.strictEqual(f({ game_time_s: "1500", gameData: { gameTime: 738 } }), 12);
});

test("a game past 40 minutes clamps to the end of the axis", () => {
  assert.strictEqual(f({ game_time_s: 3000 }), 40);
  assert.strictEqual(f({ gameData: { gameTime: 2700 } }), 40);
});

test("no clock, or a junk clock, is no marker - never a fabricated minute 0", () => {
  for (const lc of [
    null, undefined, 5, "x", [], {},
    { game_time_s: "1122" },
    { game_time_s: -5 },
    { game_time_s: NaN },
    { game_time_s: Infinity },
    { gameData: null },
    { gameData: [] },
    { gameData: { gameTime: "600" } },
    { gameData: { gameTime: -1 } },
    { gameData: { gameTime: Infinity } },
  ]) {
    assert.strictEqual(f(lc), null, JSON.stringify(lc));
  }
});
