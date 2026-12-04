// web/js/panels/active_match_call_idle.test.mjs
//
// S144-U-662: the Active Match CALL pane line when a live coach payload has
// nothing to paint. The Arena coach never writes objective and the server
// blanks immediate / action / next while a game is live (B4), so every live
// Arena tick reached "waiting for coach tick...", which claimed the coach had
// not ticked while the row carried its clock. _amCallIdleLine(p, allowed)
// returns [label, value]: a coach with a clock reads "live calls are off in
// game" while the B4 client gate is closed, else "no call this tick"; a
// coach with no clock still waits.
// ASCII only. Run with `node --test`.

import test from "node:test";
import assert from "node:assert";

import { __test as am } from "./active_match.js";

const f = am._amCallIdleLine;
const OFF = ["COACH", "running - live calls are off in game"];
const NONE = ["COACH", "running - no call this tick"];
const WAIT = ["RIGHT NOW", "waiting for coach tick..."];

test("a ticked coach with the B4 gate closed reads live calls are off", () => {
  // The recorded Arena row: game_time_s 1107.7, no game_time string.
  assert.deepStrictEqual(f({ game_time_s: 1107.716796875, round: "~11" }, false), OFF);
  assert.deepStrictEqual(f({ game_time_s: 0 }, false), OFF);
});

test("a ticked coach with the gate open reads no call this tick", () => {
  assert.deepStrictEqual(f({ game_time_s: 444 }, true), NONE);
  // ARAM / Brawl coaches also carry a M:SS string.
  assert.deepStrictEqual(f({ game_time: "17:07" }, true), NONE);
});

test("a coach with no clock is still waiting, gate open or closed", () => {
  for (const allowed of [true, false]) {
    assert.deepStrictEqual(f({}, allowed), WAIT);
    assert.deepStrictEqual(f(null, allowed), WAIT);
    assert.deepStrictEqual(f({ game_time_s: null, game_time: "  " }, allowed), WAIT);
    assert.deepStrictEqual(f({ game_time_s: Number.NaN }, allowed), WAIT);
    assert.deepStrictEqual(f({ game_time_s: "444" }, allowed), WAIT);
  }
});

// S144-U-670: the state the idle line's gate is asked about. The ui_mock
// dispatch passes ctx.gate (built from the fixture); the live path passes
// none and the cached envelope answers.
const g = am._amIdleGateState;

test("ctx.gate, when a plain object, is the state the gate reads", () => {
  const latest = { mode_key: "client", liveclient: {} };
  const gate = { mode_key: "arena", liveclient: { level: 15 }, lcu: { phase: "InProgress" } };
  assert.strictEqual(g({ mode: "arena", gate }, latest), gate);
});

test("no usable ctx.gate falls back to the cached envelope", () => {
  const latest = { mode_key: "aram", liveclient: { level: 3 } };
  for (const ctx of [undefined, null, {}, { mode: "sr" }, { gate: null },
                     { gate: [] }, { gate: "arena" }, { gate: 1 },
                     Object.create({ gate: { mode_key: "arena" } })]) {
    assert.strictEqual(g(ctx, latest), latest);
  }
  assert.strictEqual(g(null, null), null);
});
