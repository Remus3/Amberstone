// web/js/lib/raw_push_superseded.test.mjs
//
// S144-U-1011: the age rule that lets a raw :8891 coach-file push draw only when
// the page has no fresh /api/state row. ASCII only. Run with `node --test`.

import test from "node:test";
import assert from "node:assert";

import { rawPushSuperseded, STATE_ROW_FRESH_MS } from "./idempotent_render.js";

const NOW = 1_000_000;
const row = (lastSseTs, lastStateHttpTs) => ({ lastSseTs, lastStateHttpTs });

test("no row yet: the push draws", () => {
  assert.equal(rawPushSuperseded(row(0, 0), NOW), false);
  assert.equal(rawPushSuperseded({}, NOW), false);
  assert.equal(rawPushSuperseded(row(0, 0), 5), false, "a small clock is not a fresh row");
});

test("a fresh stream row or a fresh HTTP row skips the push", () => {
  assert.equal(rawPushSuperseded(row(NOW, 0), NOW), true);
  assert.equal(rawPushSuperseded(row(0, NOW - 1), NOW), true);
  assert.equal(rawPushSuperseded(row(1, NOW - 1), NOW), true, "the newer stamp counts");
});

test("the limit is past the stream's 15 s heartbeat, and it ends", () => {
  assert.ok(STATE_ROW_FRESH_MS > 15_000);
  assert.equal(rawPushSuperseded(row(NOW - STATE_ROW_FRESH_MS + 1, 0), NOW), true);
  assert.equal(rawPushSuperseded(row(NOW - STATE_ROW_FRESH_MS, 0), NOW), false);
});

test("a clock set back never holds the push off", () => {
  assert.equal(rawPushSuperseded(row(NOW + 1, 0), NOW), false);
});
