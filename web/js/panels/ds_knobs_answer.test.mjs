// web/js/panels/ds_knobs_answer.test.mjs
//
// S144-T-2987 (true-audit): what the shared fight-model fetch takes for an
// answer, how long it trusts a stamp, and what the card writes into its
// input strip.
//
//   - any 200 plain object was cached as an answer for _DSK_TTL_MS, so a junk
//     one replaced good rows with "fight model not available" for five
//     minutes, on the dashboard card and the overlay pane;
//   - an answer or a failure stamped after now (the wall clock stepped back)
//     counted as current until the clock caught up;
//   - the resolved armor / MR went into the strip's markup unescaped.
//
// fetch and Date.now are stubbed; nothing touches the network.

import test from "node:test";
import assert from "node:assert";

import { CHAMPS } from "../lib/items_index.js";
import {
  renderDsKnobs, fetchDsKnobs, getCachedDsKnobs, dsKnobsFailed, _resetDsKnobs,
  __test,
} from "./ds_knobs.js";

// Route-shaped (dashboard/routes_ds_knobs.py _compute), synthetic values.
const KNOBS = { target_armor: 80, target_mr: 52, budget: null,
                fight_length: null, level: 11, mode: "SR",
                armor_source: "auto", mr_source: "auto" };
const GOOD = {
  ok: true, champion: "Caitlyn", knobs: KNOBS,
  rows: [
    { item_id: "3031", name: "Infinity Edge", delta_dps: 210.4,
      new_dps: 612.1, gold: 3450, scorer: "dps", effective_score: 210.4 },
    { item_id: "3036", name: "Lord Dominik's Regards", delta_dps: 168.3,
      new_dps: 570, gold: 3000, scorer: "dps", effective_score: 168.3 },
  ],
  count: 2, cached: false, elapsed_ms: 3,
};
const NO_ROWS = { ok: false, reason: "no_rows", champion: "Caitlyn",
                  knobs: KNOBS, rows: [], count: 0, cached: false,
                  elapsed_ms: 1 };
// The route sends no knobs with this one.
const BUILD_COMPLETE = { ok: false, reason: "build_complete",
                         champion: "Caitlyn", rows: [], count: 0,
                         cached: false, elapsed_ms: 0 };

const JUNK = {
  "an empty object": {},
  "ok true with no rows key": { ok: true },
  "ok true with rows that are not a list": { ...GOOD, rows: { 0: 1 } },
  "ok true with rows null": { ...GOOD, rows: null },
  "ok true with only junk rows": { ...GOOD,
    rows: [null, 3, "x", {}, { name: " ", item_id: "" }, { gold: 1 }] },
  "ok as text": { ...GOOD, ok: "true" },
  "ok missing": { ...GOOD, ok: undefined },
  "ok false with no reason": { ok: false, rows: [] },
  "ok false with an error": { ok: false, error: "see logs" },
  "ok false with another reason": { ok: false, reason: "other" },
  "ok false with an inherited name": { ok: false, reason: "toString" },
  "a reason without ok false": { reason: "no_rows", rows: [] },
};

const CS = { my_champion: 51, queue_id: 420 };
const NONE = { armor: null, mr: null, budget: null, fight_length: null };
const NA = "fight model not available";
const T0 = 1_000_000_000;

async function settle() {
  for (let i = 0; i < 12; i += 1) await Promise.resolve();
}

function host() {
  const rows = {
    innerHTML: "",
    setAttribute() {}, removeAttribute() {},
    querySelector() { return null; },
  };
  const inputs = {};
  for (const id of ["#dsk-armor", "#dsk-mr", "#dsk-budget",
                    "#dsk-fight-length"]) {
    inputs[id] = { value: "", placeholder: "untouched", addEventListener() {} };
  }
  const attrs = {};
  return {
    id: "csv-ds-knobs", hidden: true, rows, inputs, innerHTML: "",
    getAttribute(k) { return k in attrs ? attrs[k] : null; },
    setAttribute(k, v) { attrs[k] = String(v); },
    querySelector(sel) {
      return sel === "#dsk-rows" ? rows : (inputs[sel] || null);
    },
  };
}

function world(t, body) {
  const savedFetch = globalThis.fetch;
  const savedNow = Date.now;
  const savedName = CHAMPS.byId["51"];
  CHAMPS.byId["51"] = "Caitlyn";
  _resetDsKnobs();
  const w = { calls: 0, landed: 0, body, status: 200, now: T0 };
  Date.now = () => w.now;
  globalThis.fetch = () => {
    w.calls += 1;
    return Promise.resolve({ ok: w.status === 200, status: w.status,
                             json: async () => w.body });
  };
  w.ask = async () => {
    fetchDsKnobs("Caitlyn", "SR", [], NONE, 11, () => { w.landed += 1; });
    await settle();
  };
  w.cached = () => getCachedDsKnobs("Caitlyn", "SR", [], NONE, 11);
  w.failed = () => dsKnobsFailed("Caitlyn", "SR", [], NONE, 11);
  t.after(() => {
    _resetDsKnobs();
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
    w.now += __test._DSK_TTL_MS;
    w.body = body;
    await w.ask();
    assert.equal(w.calls, 2);
    assert.deepEqual(w.cached(), GOOD, "the good rows stay");
    assert.equal(w.failed(), true);
    assert.equal(w.landed, 2, "the host is still repainted");
    // Backs off like any failure, then asks again.
    w.now += __test._DSK_FAIL_TTL_MS - 1;
    await w.ask();
    assert.equal(w.calls, 2);
    w.now += 1;
    const next = { ...GOOD, rows: [GOOD.rows[0]] };
    w.body = next;
    await w.ask();
    assert.equal(w.calls, 3);
    assert.deepEqual(w.cached(), next);
    assert.equal(w.failed(), false);
  });
}

const HONEST = {
  "rows": GOOD,
  "one good row among junk": { ...GOOD, rows: [null, GOOD.rows[0]] },
  "a row with only an id": { ...GOOD, rows: [{ item_id: 3031 }] },
  "a row with only a name": { ...GOOD, rows: [{ name: "Infinity Edge" }] },
  "an empty list": { ...GOOD, rows: [], count: 0 },
  "no_rows": NO_ROWS,
  "no_rows with no rows key": { ok: false, reason: "no_rows" },
  "build_complete": BUILD_COMPLETE,
};

for (const [label, body] of Object.entries(HONEST)) {
  test(`an honest body is still an answer: ${label}`, async (t) => {
    const w = world(t, body);
    await w.ask();
    assert.deepEqual(w.cached(), body);
    assert.equal(w.failed(), false);
    assert.equal(w.landed, 1);
    w.now += __test._DSK_TTL_MS - 1;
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
  renderDsKnobs(b, CS);
  await settle();
  const painted = b.rows.innerHTML;
  assert.match(painted, /Infinity Edge/);
  w.now += __test._DSK_TTL_MS;
  w.body = {};
  renderDsKnobs(b, CS);
  await settle();
  assert.equal(w.calls, 2);
  assert.equal(b.rows.innerHTML, painted);
});

test("a junk answer with nothing good cached reads not available", async (t) => {
  const w = world(t, { ok: true });
  const b = host();
  renderDsKnobs(b, CS);
  await settle();
  assert.ok(b.rows.innerHTML.includes(NA), b.rows.innerHTML);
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

test("the auto placeholders take the resolved numbers", async (t) => {
  const w = world(t, GOOD);
  const b = host();
  renderDsKnobs(b, CS);
  await settle();
  assert.equal(b.inputs["#dsk-armor"].placeholder, "auto 80");
  assert.equal(b.inputs["#dsk-mr"].placeholder, "auto 52");
  // A second card builds its strip off the cached answer.
  const c = host();
  renderDsKnobs(c, CS);
  assert.match(c.innerHTML, /id="dsk-armor"[^>]*placeholder="auto 80"/);
  assert.match(c.innerHTML, /id="dsk-mr"[^>]*placeholder="auto 52"/);
  assert.equal(w.calls, 1);
});

test("a resolved value of zero is still shown", async (t) => {
  world(t, { ...GOOD, knobs: { target_armor: 0, target_mr: 0 } });
  const b = host();
  renderDsKnobs(b, CS);
  await settle();
  assert.equal(b.inputs["#dsk-armor"].placeholder, "auto 0");
  assert.equal(b.inputs["#dsk-mr"].placeholder, "auto 0");
  const c = host();
  renderDsKnobs(c, CS);
  assert.match(c.innerHTML, /id="dsk-armor"[^>]*placeholder="auto 0"/);
  assert.match(c.innerHTML, /id="dsk-mr"[^>]*placeholder="auto 0"/);
});

test("a resolved value that is not a number never reaches the strip", async (t) => {
  const bad = '"><img src=x>';
  world(t, { ...GOOD, knobs: { target_armor: bad, target_mr: { a: 1 } } });
  const b = host();
  renderDsKnobs(b, CS);
  await settle();
  assert.equal(b.inputs["#dsk-armor"].placeholder, "untouched");
  assert.equal(b.inputs["#dsk-mr"].placeholder, "untouched");
  const c = host();
  renderDsKnobs(c, CS);
  assert.match(c.innerHTML, /id="dsk-armor"/);
  assert.ok(!c.innerHTML.includes("<img"), c.innerHTML);
  assert.ok(!c.innerHTML.includes("[object"), c.innerHTML);
});
