// web/js/panels/ds_sweep_answer.test.mjs
//
// S144-T-2986 (true-audit): what the DS sweep card takes for an answer, and
// how long it trusts a stamp.
//
//   - any 200 plain object was cached as an answer for _DSW_TTL_MS, so a junk
//     one replaced a good curve and hid the card for five minutes;
//   - an answer or a failure stamped after now (the wall clock stepped back)
//     counted as current until the clock caught up.
//
// fetch and Date.now are stubbed; nothing touches the network.

import test from "node:test";
import assert from "node:assert";

import {
  fetchDsSweep, getCachedDsSweep, _resetDsSweep, __test,
} from "./ds_sweep.js";

// Route-shaped (dashboard/routes_ds_sweep.py _compute), synthetic values.
const GOOD = {
  ok: true, champion: "Jinx", axis: "target_armor", mode: "SR", level: 11,
  item_ids: ["3031"],
  points: [
    { x: 0, dps: 812.4, phase: "mid" }, { x: 25, dps: 650.1, phase: "mid" },
  ],
  count: 2, cached: false, elapsed_ms: 3,
};
const NO_POINTS = { ok: false, reason: "no_points", champion: "Jinx",
                    axis: "target_armor", mode: "SR", level: 11,
                    item_ids: ["3031"], points: [], count: 0, cached: false,
                    elapsed_ms: 1 };

const JUNK = {
  "an empty object": {},
  "ok true with no points": { ok: true },
  "ok true with an empty curve": { ...GOOD, points: [], count: 0 },
  "ok true with junk points": { ...GOOD, points: [null, { x: "a", dps: 1 }] },
  "ok true with one point": { ...GOOD, points: [GOOD.points[0]] },
  "ok as text": { ...GOOD, ok: "true" },
  "ok missing": { ...GOOD, ok: undefined },
  "ok false with no reason": { ok: false },
  "ok false with an error": { ok: false, error: "see logs" },
  "ok false with another reason": { ok: false, reason: "other" },
  "no_points without ok false": { reason: "no_points" },
};

const T0 = 1_000_000_000;

async function settle() {
  for (let i = 0; i < 12; i += 1) await Promise.resolve();
}

function world(t, body) {
  const savedFetch = globalThis.fetch;
  const savedNow = Date.now;
  _resetDsSweep();
  const w = { calls: 0, landed: 0, body, status: 200, now: T0 };
  Date.now = () => w.now;
  globalThis.fetch = () => {
    w.calls += 1;
    return Promise.resolve({ ok: w.status === 200, status: w.status,
                             json: async () => w.body });
  };
  w.ask = async () => {
    fetchDsSweep("Jinx", "armor", "SR", () => { w.landed += 1; });
    await settle();
  };
  w.cached = () => getCachedDsSweep("Jinx", "armor", "SR");
  t.after(() => {
    _resetDsSweep();
    globalThis.fetch = savedFetch;
    Date.now = savedNow;
  });
  return w;
}

for (const [label, body] of Object.entries(JUNK)) {
  test(`a junk 200 is a failure, not an answer: ${label}`, async (t) => {
    const w = world(t, GOOD);
    await w.ask();
    assert.deepEqual(w.cached(), GOOD);
    w.now += __test._DSW_TTL_MS;
    w.body = body;
    await w.ask();
    assert.equal(w.calls, 2);
    assert.deepEqual(w.cached(), GOOD, "the good curve stays");
    assert.equal(w.landed, 1, "a failure asks for no repaint");
    // Backs off like any failure, then asks again.
    w.now += __test._DSW_FAIL_TTL_MS - 1;
    await w.ask();
    assert.equal(w.calls, 2);
    w.now += 1;
    const next = { ...GOOD, champion: "Garen" };
    w.body = next;
    await w.ask();
    assert.equal(w.calls, 3);
    assert.deepEqual(w.cached(), next);
    assert.equal(w.landed, 2);
  });
}

const HONEST = {
  "a falling curve": GOOD,
  "a curve at zero": { ...GOOD, points: [{ x: 0, dps: 0 }, { x: 25, dps: 0 }] },
  "a level curve": { ...GOOD, axis: "level",
                     points: [{ x: 1, dps: 60 }, { x: 18, dps: 400 }] },
  "no_points": NO_POINTS,
};

for (const [label, body] of Object.entries(HONEST)) {
  test(`an honest body is still an answer: ${label}`, async (t) => {
    const w = world(t, body);
    await w.ask();
    assert.deepEqual(w.cached(), body);
    assert.equal(w.landed, 1);
    w.now += __test._DSW_TTL_MS - 1;
    await w.ask();
    assert.equal(w.calls, 1, "fresh for the whole TTL");
    w.now += 1;
    await w.ask();
    assert.equal(w.calls, 2, "asked again at the TTL");
  });
}

test("an answer stamped after now is asked again", async (t) => {
  const w = world(t, GOOD);
  await w.ask();
  w.now -= 1;
  await w.ask();
  assert.equal(w.calls, 2);
  // The new stamp is trusted again.
  await w.ask();
  assert.equal(w.calls, 2);
});

test("a failure stamped after now does not hold the sweep", async (t) => {
  const w = world(t, GOOD);
  w.status = 503;
  await w.ask();
  await w.ask();
  assert.equal(w.calls, 1, "backing off in the same millisecond");
  w.now -= 60 * 60 * 1000;
  w.status = 200;
  await w.ask();
  assert.equal(w.calls, 2);
  assert.deepEqual(w.cached(), GOOD);
});
