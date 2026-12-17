// web/js/panels/active_match_sub_clock.test.mjs
//
// S144-U-661: the Active Match subtitle clock (#am-sub, "ARENA - Vayne -
// 18:28"; S144-U-832 dropped the "- phase InProgress" tail).
//
// Every coach serves game_time_s (seconds): coaches/_base_coach.py
// mirror_live_stats maps the coach state's game_seconds onto it, and the
// header #game-time pill (web/js/main.js) reads it first. Only the ARAM and
// Brawl coaches ALSO write a "M:SS" game_time string; the Arena coach does
// not (coaches/arena_coach.py, and the recorded data/arena_coaching_data.json
// row carries game_time_s 1107.7 with no game_time key). The subtitle read
// game_time alone, so a live Arena row painted "ARENA - Vayne - - - phase
// InProgress" while the header showed 18:28.
//
// _amSubClock: game_time_s first with the header's rule, the string
// second, "-" when neither is usable. S144-U-725: the rule is whole elapsed
// seconds (floor), the game HUD's own count, so 1107.7 s reads 18:27.
// ASCII only. Run with `node --test`.

import test from "node:test";
import assert from "node:assert";

import { __test as am } from "./active_match.js";

const f = am._amSubClock;

test("game_time_s names the clock (the served Arena row sends no game_time)", () => {
  assert.strictEqual(f({ game_time_s: 1107.716796875 }), "18:27");
  assert.strictEqual(f({ game_time_s: 765 }), "12:45");
  assert.strictEqual(f({ game_time_s: 0 }), "0:00");
  assert.strictEqual(f({ game_time_s: 59.6 }), "0:59");
  assert.strictEqual(f({ game_time_s: 60 }), "1:00");
});

test("game_time_s wins over the coach string, so subtitle and header agree", () => {
  // The recorded ARAM row: game_time "17:07", game_time_s 1027.998; the
  // header floors the seconds to 17:07 (S144-U-725), the coach's own count.
  assert.strictEqual(f({ game_time: "17:07", game_time_s: 1027.9976806640625 }), "17:07");
  assert.strictEqual(f({ game_time: "9:59", game_time_s: 600 }), "10:00");
});

test("a negative clock clamps to 0:00 as the header does", () => {
  assert.strictEqual(f({ game_time_s: -42 }), "0:00");
});

test("the string is the fallback when no usable seconds arrive", () => {
  assert.strictEqual(f({ game_time: "8:12" }), "8:12");
  assert.strictEqual(f({ game_time: " 8:12 ", game_time_s: null }), "8:12");
  assert.strictEqual(f({ game_time: "8:12", game_time_s: "492" }), "8:12");
  assert.strictEqual(f({ game_time: "8:12", game_time_s: NaN }), "8:12");
});

test("no usable clock is the no-data dash, never a throw", () => {
  assert.strictEqual(f({}), "-");
  assert.strictEqual(f(null), "-");
  assert.strictEqual(f(undefined), "-");
  assert.strictEqual(f({ game_time: "" }), "-");
  assert.strictEqual(f({ game_time: "   " }), "-");
  assert.strictEqual(f({ game_time: 17 }), "-");
  assert.strictEqual(f({ game_time_s: Infinity }), "-");
});
