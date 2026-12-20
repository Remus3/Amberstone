// web/js/panels/ds_matchup_answer.test.mjs
//
// S144-T-2985 (true-audit): what the DS matchup card takes for an answer, and
// how long it trusts a stamp.
//
//   - any 200 plain object was cached as an answer for _DSM_TTL_MS, so a junk
//     one replaced a good pairing with the "-" sentinel for five minutes;
//   - an answer or a failure stamped after now (the wall clock stepped back)
//     counted as current until the clock caught up.
//
// fetch and Date.now are stubbed; nothing touches the network.

import test from "node:test";
import assert from "node:assert";

import {
  fetchDsMatchup, getCachedDsMatchup, _resetDsMatchup, __test,
} from "./ds_matchup.js";

// Route-shaped (dashboard/routes_ds_matchup.py _compute), synthetic values.
const GOOD = {
  ok: true, champ_a: "Jinx", champ_b: "Darius", level_a: 1, level_b: 1,
  mode: "SR", verdict: "back_off", net_swing: -0.38, swing_pct: 31,
  favored: "B", pct_a_removed: 0.8, pct_b_removed: 0.35, dmg_a_to_b: 210.5,
  dmg_b_to_a: 480.1, a_can_full_combo: false, b_can_full_combo: true,
  notes: ["casts gated"], elapsed_ms: 3, cached: false,
};
const NO_MATCHUP = { ok: false, reason: "no_matchup", champ_a: "Jinx",
                     champ_b: "Darius", mode: "SR", elapsed_ms: 1,
                     cached: false };

const JUNK = {
  "an empty object": {},
  "ok true with no reading": { ok: true },
  "ok true with junk readings": { ok: true, verdict: "abc", swing_pct: null },
  "ok as text": { ...GOOD, ok: "true" },
  "ok missing": { ...GOOD, ok: undefined },
  "ok false with no reason": { ok: false },
  "ok false with an error": { ok: false, error: "see logs" },
  "ok false with another reason": { ok: false, reason: "other" },
  "no_matchup without ok false": { reason: "no_matchup" },
};

const T0 = 1_000_000_000;

async function settle() {
  for (let i = 0; i < 12; i += 1) await Promise.resolve();
}

function world(t, body) {
  const savedFetch = globalThis.fetch;
  const savedNow = Date.now;
  _resetDsMatchup();
  const w = { calls: 0, landed: 0, body, status: 200, now: T0 };
  Date.now = () => w.now;
  globalThis.fetch = () => {
    w.calls += 1;
    return Promise.resolve({ ok: w.status === 200, status: w.status,
                             json: async () => w.body });
  };
  w.ask = async () => {
    fetchDsMatchup("Jinx", "Darius", "SR", () => { w.landed += 1; });
    await settle();
  };
  w.cached = () => getCachedDsMatchup("Jinx", "Darius", "SR");
  t.after(() => {
    _resetDsMatchup();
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
    w.now += __test._DSM_TTL_MS;
    w.body = body;
    await w.ask();
    assert.equal(w.calls, 2);
    assert.deepEqual(w.cached(), GOOD, "the good answer stays");
    assert.equal(w.landed, 1, "a failure asks for no repaint");
    // Backs off like any failure, then asks again.
    w.now += __test._DSM_FAIL_TTL_MS - 1;
    await w.ask();
    assert.equal(w.calls, 2);
    w.now += 1;
    const next = { ...GOOD, swing_pct: 40 };
    w.body = next;
    await w.ask();
    assert.equal(w.calls, 3);
    assert.deepEqual(w.cached(), next);
    assert.equal(w.landed, 2);
  });
}

const HONEST = {
  "all_in": { ...GOOD, verdict: "all_in" },
  "trade": { ...GOOD, verdict: "trade" },
  "back_off": GOOD,
  "even": { ...GOOD, verdict: "even", net_swing: 0, swing_pct: 50 },
  "no_matchup": NO_MATCHUP,
  // The card paints each half it can read (S144-U-434).
  "a verdict and no swing": { ok: true, verdict: "trade" },
  "a swing and no verdict": { ok: true, swing_pct: 0 },
};

for (const [label, body] of Object.entries(HONEST)) {
  test(`an honest body is still an answer: ${label}`, async (t) => {
    const w = world(t, body);
    await w.ask();
    assert.deepEqual(w.cached(), body);
    assert.equal(w.landed, 1);
    w.now += __test._DSM_TTL_MS - 1;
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

test("a failure stamped after now does not hold the pairing", async (t) => {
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
