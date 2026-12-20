// web/js/panels/ds_relscore_answer.test.mjs
//
// S144-T-2987 (true-audit): what the DS relative-power card takes for an
// answer, and how long it trusts a stamp.
//
//   - any 200 plain object was cached as an answer for _DSR_TTL_MS, so a junk
//     one replaced good rows with "relative power not available" for five
//     minutes;
//   - an answer or a failure stamped after now (the wall clock stepped back)
//     counted as current until the clock caught up.
//
// fetch and Date.now are stubbed; nothing touches the network.

import test from "node:test";
import assert from "node:assert";

import { CHAMPS } from "../lib/items_index.js";
import {
  renderDsRelscore, fetchDsRelscore, getCachedDsRelscore, _resetDsRelscore,
  __test,
} from "./ds_relscore.js";

// Route-shaped (dashboard/routes_ds_relscore.py _compute), synthetic values.
const GOOD = {
  ok: true, champion: "Caitlyn",
  target: { armor: 80, mr: 52, level: 11, mode: "SR" },
  rows: [
    { item_id: "3031", name: "Infinity Edge", delta_dps: 210.4,
      score_pct: 100, gold: 3450 },
    { item_id: "3036", name: "Lord Dominik's Regards", delta_dps: 168.3,
      score_pct: 80, gold: 3000 },
  ],
  count: 2, cached: false, elapsed_ms: 3,
};
const TERMINAL = { ok: false, champion: "Caitlyn", target: GOOD.target,
                   rows: [], count: 0, cached: false, elapsed_ms: 1 };

const JUNK = {
  "an empty object": {},
  "ok true with no rows": { ok: true },
  "ok true with rows that are not a list": { ...GOOD, rows: { 0: 1 } },
  "ok true with only junk rows": { ...GOOD, rows: [null, 3, { gold: 1 }] },
  "ok as text": { ...GOOD, ok: "true" },
  "ok missing": { ...GOOD, ok: undefined },
  "ok false with no reason": { ok: false },
  "ok false with an error": { ok: false, error: "see logs" },
  "ok false with another reason": { ok: false, reason: "other" },
  "ok false with an inherited name": { ok: false, reason: "toString" },
  "a reason without ok false": { reason: "no_rows" },
};

const CS = { my_champion: 51, queue_id: 420 };
const NA = "relative power not available";
const T0 = 1_000_000_000;

async function settle() {
  for (let i = 0; i < 12; i += 1) await Promise.resolve();
}

function host() {
  const rows = { innerHTML: "" };
  const attrs = {};
  return {
    id: "csv-ds-relscore", hidden: true, rows, innerHTML: "",
    getAttribute(k) { return k in attrs ? attrs[k] : null; },
    setAttribute(k, v) { attrs[k] = String(v); },
    querySelector(sel) { return sel === "#dsr-rows" ? rows : null; },
  };
}

function world(t, body) {
  const savedFetch = globalThis.fetch;
  const savedNow = Date.now;
  const savedName = CHAMPS.byId["51"];
  CHAMPS.byId["51"] = "Caitlyn";
  _resetDsRelscore();
  const w = { calls: 0, landed: 0, body, status: 200, now: T0 };
  Date.now = () => w.now;
  globalThis.fetch = () => {
    w.calls += 1;
    return Promise.resolve({ ok: w.status === 200, status: w.status,
                             json: async () => w.body });
  };
  w.ask = async () => {
    fetchDsRelscore("Caitlyn", "SR", [], 11, () => { w.landed += 1; });
    await settle();
  };
  w.cached = () => getCachedDsRelscore("Caitlyn", "SR", [], 11);
  t.after(() => {
    _resetDsRelscore();
    globalThis.fetch = savedFetch;
    Date.now = savedNow;
    if (savedName === undefined) delete CHAMPS.byId["51"];
    else CHAMPS.byId["51"] = savedName;
  });
  return w;
}

for (const [label, body] of Object.entries(JUNK)) {
  test(`a junk 200 is a failure, not an answer: ${label}`, async (t) => {
    const w = world(t, GOOD);
    await w.ask();
    assert.deepEqual(w.cached(), GOOD);
    w.now += __test._DSR_TTL_MS;
    w.body = body;
    await w.ask();
    assert.equal(w.calls, 2);
    assert.deepEqual(w.cached(), GOOD, "the good rows stay");
    // Backs off like any failure, then asks again.
    w.now += __test._DSR_FAIL_TTL_MS - 1;
    await w.ask();
    assert.equal(w.calls, 2);
    w.now += 1;
    const next = { ...GOOD, rows: [GOOD.rows[0]] };
    w.body = next;
    await w.ask();
    assert.equal(w.calls, 3);
    assert.deepEqual(w.cached(), next);
  });
}

const HONEST = {
  "rows": GOOD,
  "one row": { ...GOOD, rows: [GOOD.rows[0]], count: 1 },
  "rows all at zero": { ...GOOD, rows: [{ ...GOOD.rows[0], delta_dps: 0,
                                          score_pct: 0 }] },
  "an empty list": { ...GOOD, rows: [], count: 0 },
  "no_rows": { ...TERMINAL, reason: "no_rows" },
  "build_full": { ...TERMINAL, reason: "build_full" },
};

for (const [label, body] of Object.entries(HONEST)) {
  test(`an honest body is still an answer: ${label}`, async (t) => {
    const w = world(t, body);
    await w.ask();
    assert.deepEqual(w.cached(), body);
    assert.equal(w.landed, 1);
    w.now += __test._DSR_TTL_MS - 1;
    await w.ask();
    assert.equal(w.calls, 1, "fresh for the whole TTL");
    w.now += 1;
    await w.ask();
    assert.equal(w.calls, 2, "asked again at the TTL");
  });
}

test("the card keeps its good rows through a junk answer", async (t) => {
  const w = world(t, GOOD);
  const b = host();
  renderDsRelscore(b, CS);
  await settle();
  const painted = b.rows.innerHTML;
  assert.match(painted, /Infinity Edge/);
  w.now += __test._DSR_TTL_MS;
  w.body = {};
  renderDsRelscore(b, CS);
  await settle();
  assert.equal(w.calls, 2);
  assert.equal(b.rows.innerHTML, painted);
});

test("a junk answer with nothing good cached reads not available", async (t) => {
  const w = world(t, {});
  const b = host();
  renderDsRelscore(b, CS);
  await settle();
  assert.ok(b.rows.innerHTML.includes(NA));
  assert.equal(w.cached(), null);
});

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

test("a failure stamped after now does not hold the card", async (t) => {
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
