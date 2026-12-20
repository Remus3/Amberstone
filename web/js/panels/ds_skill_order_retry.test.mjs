// web/js/panels/ds_skill_order_retry.test.mjs
//
// S144-T-2976..2978 (true-audit): the champ-select DS skill-order card asks
// again after a failed answer, keeps its last good order over a junk 200 and
// does not trust an age below zero.
//
// Champ select renders only when its draft signature changes
// (champ_select.js _csvComputeSig) or when a card schedules a render. A
// failed skill-order answer scheduled none, so after the lock-in the card
// stayed hidden until somebody else in the draft moved.
//
// fetch, setTimeout and Date are stubbed; nothing touches the network.

import test from "node:test";
import assert from "node:assert";

import { CHAMPS } from "../lib/items_index.js";
import {
  fetchDsSkillOrder, getCachedDsSkillOrder, renderDsSkillOrderForChampSelect,
  setDsSkillOrderScheduler, _resetDsSkillOrder, __test,
} from "./ds_skill_order.js";

const GOOD = {
  ok: true, champion: "Jinx", mode: "SR",
  max_order: ["Q", "W", "E"], max_order_str: "Q > W > E",
  ult_levels: [6, 11, 16],
};
const NONE = { ok: false, reason: "no_skill_order", champion: "Jinx",
               mode: "SR", skill_order: [] };

const answer = (body, ok = true) =>
  Promise.resolve({ ok, json: () => Promise.resolve(body) });

async function flush() {
  for (let i = 0; i < 12; i += 1) await Promise.resolve();
}

// One test's world: mock timers + clock, a counted fetch whose answer can be
// swapped, and a card mount wired the way champ_select.js wires it.
function world(t, impl) {
  t.mock.timers.enable({ apis: ["setTimeout", "Date"], now: 1_000_000_000 });
  _resetDsSkillOrder();
  const w = { calls: 0, impl, renders: 0, tick: (ms) => t.mock.timers.tick(ms) };
  const saved = { fetch: globalThis.fetch, doc: globalThis.document };
  globalThis.fetch = () => { w.calls += 1; return w.impl(); };
  w.card = { id: "csv-sugg-ds-skill-order", hidden: true, innerHTML: "" };
  globalThis.document = { getElementById: (id) => (id === w.card.id ? w.card : null) };
  CHAMPS.byId = { 222: "Jinx" };
  w.render = () => {
    w.renders += 1;
    renderDsSkillOrderForChampSelect({ my_champion: 222 });
  };
  setDsSkillOrderScheduler(w.render);
  t.after(() => {
    setDsSkillOrderScheduler(null);
    _resetDsSkillOrder();
    globalThis.fetch = saved.fetch;
    globalThis.document = saved.doc;
  });
  return w;
}

const FAILS = {
  "a 503": () => answer({ ok: false, error: "DS engine compute failed" }, false),
  "a network error": () => Promise.reject(new TypeError("Failed to fetch")),
  "a 200 that is not JSON": () => Promise.resolve({
    ok: true, json: () => Promise.reject(new SyntaxError("bad")) }),
  "a synchronous throw": () => { throw new TypeError("no fetch"); },
};

for (const [label, impl] of Object.entries(FAILS)) {
  test(`${label} on the lock-in render recovers with no draft change`, async (t) => {
    const w = world(t, impl);
    w.render();                       // the lock-in: the last draft change
    await flush();
    assert.strictEqual(w.card.hidden, true);
    assert.strictEqual(w.renders, 1, "a failure paints nothing new at once");
    w.impl = () => answer(GOOD);
    w.tick(__test._DSSO_FAIL_TTL_MS + 100);
    await flush();
    assert.strictEqual(w.calls, 2);
    assert.strictEqual(w.card.hidden, false);
    assert.match(w.card.innerHTML, /Max: Q &gt; W &gt; E/);
  });
}

test("a request that never answers is given up on and asked again", async (t) => {
  const w = world(t, () => new Promise(() => {}));
  w.render();
  w.tick(__test._DSSO_TIMEOUT_MS);
  await flush();
  w.impl = () => answer(GOOD);
  w.tick(__test._DSSO_FAIL_TTL_MS + 100);
  await flush();
  assert.strictEqual(w.calls, 2);
  assert.strictEqual(w.card.hidden, false);
});

test("a route that stays down is asked 4 times, then left alone", async (t) => {
  const w = world(t, FAILS["a 503"]);
  w.render();
  await flush();
  for (let i = 0; i < 10; i += 1) {
    w.tick(__test._DSSO_FAIL_TTL_MS + 100);
    await flush();
  }
  assert.strictEqual(w.calls, 4);
});

test("a junk 200 object is a failure, not an answer", async (t) => {
  const w = world(t, () => answer({}));
  const junk = [
    {}, { ok: true }, { ok: true, max_order: ["R"] }, { ok: "true", max_order: ["Q"] },
    { ok: false }, { ok: false, error: "DS engine compute failed" },
    { reason: "no_skill_order" },
  ];
  for (const body of junk) {
    _resetDsSkillOrder();
    w.impl = () => answer(body);
    fetchDsSkillOrder("Jinx", "SR");
    await flush();
    assert.strictEqual(getCachedDsSkillOrder("Jinx", "SR"), null, JSON.stringify(body));
  }
});

test("a junk refresh keeps the order already painted", async (t) => {
  const w = world(t, () => answer(GOOD));
  w.render();
  await flush();
  assert.strictEqual(w.card.hidden, false);
  w.impl = () => answer({});
  w.tick(__test._DSSO_TTL_MS);
  w.render();
  await flush();
  assert.strictEqual(w.calls, 2, "the order was past its TTL");
  w.render();
  assert.strictEqual(w.card.hidden, false);
  assert.deepStrictEqual(getCachedDsSkillOrder("Jinx", "SR"), GOOD);
});

test("no_skill_order is an answer: cached, hidden, not asked again", async (t) => {
  const w = world(t, () => answer(NONE));
  w.render();
  await flush();
  w.tick(__test._DSSO_FAIL_TTL_MS * 4);
  await flush();
  w.render();
  assert.strictEqual(w.calls, 1);
  assert.strictEqual(w.card.hidden, true);
  assert.deepStrictEqual(getCachedDsSkillOrder("Jinx", "SR"), NONE);
});

test("an answer stamped after now is not fresh", async (t) => {
  const w = world(t, () => answer(GOOD));
  w.render();
  await flush();
  assert.strictEqual(w.calls, 1);
  t.mock.timers.setTime(1_000_000_000);
  w.render();
  assert.strictEqual(w.calls, 1, "age zero is fresh");
  const real = Date.now;
  Date.now = () => 1_000_000_000 - 3_600_000;
  try { w.render(); } finally { Date.now = real; }
  assert.strictEqual(w.calls, 2);
});

test("a failure stamped after now does not hold the champion", async (t) => {
  const w = world(t, FAILS["a 503"]);
  w.render();
  await flush();
  const real = Date.now;
  Date.now = () => 1_000_000_000 - 3_600_000;
  try { w.render(); } finally { Date.now = real; }
  assert.strictEqual(w.calls, 2);
});
