// web/js/lib/ds_queue_mode.test.mjs
//
// S144-U-677: dsModeForQueue is the queue_id -> DS mode table the sweep,
// matchup and profile cards now read. It must answer what the relscore, knobs
// and statcheck cards answer for the same queue, or the cards in one Active
// Match pane would ask their routes for different modes. Run with
// `node --test`. ASCII only.

import test from "node:test";
import assert from "node:assert";

import { dsModeForQueue, __test as lib } from "./ds_queue_mode.js";
import { __test as relscore } from "../panels/ds_relscore.js";
import { __test as knobs } from "../panels/ds_knobs.js";
import { __test as statcheck } from "../panels/ds_statcheck.js";

// The table's own keys, plus integer queues outside it: 0 (none), 900 ARURF,
// 1900 URF, 1090 TFT, 2300 Brawl, a negative.
const QUEUES = [
  ...Object.keys(lib._MODE_BY_QUEUE).map(Number),
  0, 900, 1900, 1090, 2300, -1,
];

test("the three queues Active Match sends map to SR / ARAM / ARENA", () => {
  // active_match.js _amDsSyntheticCs: sr -> 420, aram -> 450, arena -> 1750.
  assert.strictEqual(dsModeForQueue(420), "SR");
  assert.strictEqual(dsModeForQueue(450), "ARAM");
  assert.strictEqual(dsModeForQueue(1750), "ARENA");
  assert.strictEqual(dsModeForQueue(2400), "ARAM");
});

test("every answer is one the DS routes accept", () => {
  for (const q of QUEUES) {
    assert.ok(["SR", "ARAM", "ARENA"].includes(dsModeForQueue(q)), String(q));
  }
});

test("it agrees with the relscore, knobs and statcheck cards", () => {
  for (const q of QUEUES) {
    const want = dsModeForQueue(q);
    assert.strictEqual(relscore._modeForQueue(q), want, `relscore ${q}`);
    assert.strictEqual(knobs._modeForQueue(q), want, `knobs ${q}`);
    assert.strictEqual(statcheck._modeFromQueue(q), want, `statcheck ${q}`);
  }
  assert.deepStrictEqual({ ...lib._MODE_BY_QUEUE },
                         { ...statcheck._DSS_MODE_MAP });
});

test("a digit string reads as its number; anything else is SR", () => {
  assert.strictEqual(dsModeForQueue("450"), "ARAM");
  assert.strictEqual(dsModeForQueue("1750"), "ARENA");
  for (const v of [undefined, null, "", "abc", NaN, 450.5, {}, [], true]) {
    assert.strictEqual(dsModeForQueue(v), "SR", String(v));
  }
});
