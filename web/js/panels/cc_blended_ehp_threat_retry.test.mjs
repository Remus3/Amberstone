// web/js/panels/cc_blended_ehp_threat_retry.test.mjs
//
// S144-T-2982..2984 (true-audit): the champ-select CC chain chip asks again
// after a failed answer, never takes a junk 200 for an answer and does not
// trust an age below zero.
//
// Champ select renders only when its draft signature changes
// (champ_select.js _csvComputeSig) or when a card schedules a render. A
// failed answer backed off but scheduled none, so after the last pick the
// chip stayed hidden.
//
// fetch, setTimeout and Date are stubbed; nothing touches the network.

import test from "node:test";
import assert from "node:assert";

import {
  fetchCcBlendedEhpThreat, getCachedCcBlendedEhpThreat,
  renderCcBlendedEhpThreat, _resetCcBlendedEhpThreat, __test,
} from "./cc_blended_ehp_threat.js";

const ALLY = ["Leona", "Jinx"];
const ENEMY = ["Morgana"];
const T0 = 1_000_000_000;
const RETRY_MS = 15_100;      // the shared guard's back-off, then its nudge
const TIMEOUT_MS = 15_000;

// Route-shaped (dashboard/routes_cc_blended_ehp_threat.py _compute),
// synthetic values.
const GOOD = {
  ok: true, mode: "SR", ally_avg_cc_blended_ehp: 2500.4,
  enemy_avg_cc_blended_ehp: 2083.5, ratio: 1.2, tier: "good",
  ally_total_cc_seconds: 3.0, enemy_total_cc_seconds: 1.0,
  elapsed_ms: 3, cached: false,
};
// No registered crowd control on either side.
const ZERO = { ...GOOD, ratio: 1, tier: "warn",
               ally_total_cc_seconds: 0, enemy_total_cc_seconds: 0 };
// The enemy side resolved to no known champion: the route answers 0.
const ONE_SIDED = { ...GOOD, enemy_avg_cc_blended_ehp: 0, ratio: 1,
                    tier: "warn", enemy_total_cc_seconds: 0 };
const NONE = { ok: false, mode: "SR", reason: "no_champions" };

const answer = (body, ok = true) =>
  Promise.resolve({ ok, json: () => Promise.resolve(body) });

async function flush() {
  for (let i = 0; i < 12; i += 1) await Promise.resolve();
}

// One test's world: mock timers + clock, a recorded fetch whose answer can be
// swapped, and a render wired the way champ_select.js
// _csvRenderCcBlendedEhpThreat wires it (fetch, read the cache, paint).
function world(t, impl) {
  t.mock.timers.enable({ apis: ["setTimeout", "Date"], now: T0 });
  _resetCcBlendedEhpThreat();
  const w = { urls: [], opts: [], impl, renders: 0,
              tick: (ms) => t.mock.timers.tick(ms) };
  const saved = globalThis.fetch;
  globalThis.fetch = (url, opts) => {
    w.urls.push(url);
    w.opts.push(opts);
    return w.impl();
  };
  w.chip = { id: "csv-sugg-cc-blended-ehp-threat", hidden: true,
             innerHTML: "", dataset: {} };
  w.render = () => {
    w.renders += 1;
    fetchCcBlendedEhpThreat(ALLY, ENEMY, "SR", w.render);
    renderCcBlendedEhpThreat(
      w.chip, getCachedCcBlendedEhpThreat(ALLY, ENEMY, "SR"));
  };
  t.after(() => {
    _resetCcBlendedEhpThreat();
    globalThis.fetch = saved;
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
  test(`${label} on the last pick recovers with no draft change`, async (t) => {
    const w = world(t, impl);
    w.render();                       // the last draft change
    await flush();
    assert.strictEqual(w.chip.hidden, true);
    assert.strictEqual(w.renders, 1, "a failure paints nothing new at once");
    w.impl = () => answer(GOOD);
    w.tick(RETRY_MS);
    await flush();
    assert.strictEqual(w.urls.length, 2);
    assert.strictEqual(w.chip.hidden, false);
    assert.match(w.chip.innerHTML, /You out-chain them 3\.0s vs 1\.0s/);
  });
}

test("a busy draft does not re-ask inside the back-off", async (t) => {
  const w = world(t, FAILS["a 503"]);
  w.render();
  await flush();
  for (let i = 0; i < 5; i += 1) { w.render(); await flush(); }
  assert.strictEqual(w.urls.length, 1);
});

test("a request that never answers is aborted and asked again", async (t) => {
  const w = world(t, () => new Promise(() => {}));
  w.render();
  w.tick(TIMEOUT_MS);
  await flush();
  assert.strictEqual(w.opts[0].signal.aborted, true);
  w.impl = () => answer(GOOD);
  w.tick(RETRY_MS);
  await flush();
  assert.strictEqual(w.urls.length, 2);
  assert.strictEqual(w.chip.hidden, false);
});

test("a route that stays down is asked 4 times, then left alone", async (t) => {
  const w = world(t, FAILS["a 503"]);
  w.render();
  await flush();
  for (let i = 0; i < 10; i += 1) { w.tick(RETRY_MS); await flush(); }
  assert.strictEqual(w.urls.length, 4);
});

test("a junk 200 is a failure, not an answer", async (t) => {
  const w = world(t, null);
  const junk = [
    {}, [], "x", { ok: true }, { ...GOOD, ok: "true" }, { ok: false },
    { ok: false, error: "DS engine compute failed" }, { reason: "no_champions" },
    { ok: true, ally_total_cc_seconds: 3, enemy_total_cc_seconds: 1 },
    { ...GOOD, ally_total_cc_seconds: "3.0" },
    { ...GOOD, enemy_total_cc_seconds: null },
    { ...GOOD, enemy_total_cc_seconds: -1 },
    { ...GOOD, ally_avg_cc_blended_ehp: true },
    { ...GOOD, enemy_avg_cc_blended_ehp: Infinity },
  ];
  for (const body of junk) {
    _resetCcBlendedEhpThreat();
    w.impl = () => answer(body);
    let lands = 0;
    fetchCcBlendedEhpThreat(ALLY, ENEMY, "SR", () => { lands += 1; });
    await flush();
    assert.strictEqual(getCachedCcBlendedEhpThreat(ALLY, ENEMY, "SR"), null,
      JSON.stringify(body));
    assert.strictEqual(lands, 0, JSON.stringify(body));
  }
});

test("every honest body is an answer and is not asked again", async (t) => {
  const w = world(t, null);
  for (const body of [GOOD, ZERO, ONE_SIDED, NONE]) {
    _resetCcBlendedEhpThreat();
    w.urls.length = 0;
    w.impl = () => answer(body);
    w.render();
    await flush();
    w.tick(RETRY_MS * 4);
    await flush();
    w.render();
    assert.strictEqual(w.urls.length, 1, JSON.stringify(body));
    assert.deepStrictEqual(
      getCachedCcBlendedEhpThreat(ALLY, ENEMY, "SR"), body);
    assert.strictEqual(w.chip.hidden, body === NONE);
  }
});

test("a junk refresh keeps the chip already painted", async (t) => {
  const w = world(t, () => answer(GOOD));
  w.render();
  await flush();
  const painted = w.chip.innerHTML;
  w.impl = () => answer({ ok: true });
  w.tick(__test._CC_TTL_MS);
  w.render();
  await flush();
  assert.strictEqual(w.urls.length, 2, "the answer was past its TTL");
  w.render();
  assert.strictEqual(w.chip.hidden, false);
  assert.strictEqual(w.chip.innerHTML, painted);
});

test("an answer stamped after now is not fresh", async (t) => {
  const w = world(t, () => answer(GOOD));
  w.render();
  await flush();
  w.render();
  assert.strictEqual(w.urls.length, 1, "age zero is fresh");
  const real = Date.now;
  Date.now = () => T0 - 3_600_000;
  try { w.render(); } finally { Date.now = real; }
  assert.strictEqual(w.urls.length, 2);
});

test("reset aborts the open request and drops its late answer", async (t) => {
  let land = null;
  const w = world(t, () => new Promise((res) => { land = res; }));
  w.render();
  _resetCcBlendedEhpThreat();
  assert.strictEqual(w.opts[0].signal.aborted, true);
  land({ ok: true, json: () => Promise.resolve(GOOD) });
  await flush();
  assert.strictEqual(getCachedCcBlendedEhpThreat(ALLY, ENEMY, "SR"), null);
});

test("the request keeps its route, rosters, mode and no-store", (t) => {
  const w = world(t, () => new Promise(() => {}));
  fetchCcBlendedEhpThreat(["Leona", "Jinx"], ["Morgana"], "kiwi");
  fetchCcBlendedEhpThreat(["Jinx", "Leona"], ["Morgana"], "KIWI");
  fetchCcBlendedEhpThreat([], ENEMY, "SR");
  fetchCcBlendedEhpThreat(ALLY, [], "SR");
  assert.deepStrictEqual(w.urls, [
    "/api/cc-blended-ehp-threat?ally=Leona%2CJinx&enemy=Morgana&mode=KIWI"]);
  assert.strictEqual(w.opts[0].cache, "no-store");
});
