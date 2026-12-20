// web/js/panels/ds_skill_order_fetch.test.mjs
//
// S144-U-439: the fetch half of the champ-select DS skill-order card
// (#csv-sugg-ds-skill-order). The route (dashboard/routes_ds_skill_order.py)
// answers 400 (champion missing / blank, unsupported mode) and 503 (DS
// engine unavailable, compute failed) with an error status, and serves an
// unknown champion as a 200 ok:false reason "no_skill_order".
//
// MEASURED on the prior module (this file, red):
//   - a 400 / 503, a network error, a 200 whose body is not JSON and a 200
//     whose JSON is null were not remembered: every champ-select render
//     re-requested the failing route (no back-off);
//   - a 200 whose JSON is an array or text was cached as if it were an
//     answer (and onLand fired for it);
//   - a request that never answered held the in-flight flag for good: the
//     champion was never asked for again, so the card stayed hidden for
//     good even once the route recovered;
//   - a request answering after it had timed out could still land;
//   - a fetch that threw synchronously escaped fetchDsSkillOrder and left
//     the in-flight flag set.
//
// Now: a failure (non-2xx, non-JSON, a body that is not a JSON object, a
// network error, a synchronous throw, or no answer after _DSSO_TIMEOUT_MS,
// aborted) is remembered for _DSSO_FAIL_TTL_MS, keeps any last good answer
// of the same key, and only the request the in-flight slot still names may
// settle it. The card hides on no answer, so a failure paints nothing new
// and fires no onLand at once (S144-T-2976: it fires one after the back-off,
// so the render asks again).

import test from "node:test";
import assert from "node:assert";

import {
  fetchDsSkillOrder, getCachedDsSkillOrder, renderDsSkillOrder,
  _resetDsSkillOrder, __test,
} from "./ds_skill_order.js";

const GOOD = {
  ok: true, champion: "Jinx", mode: "SR",
  max_order: ["Q", "W", "E"], max_order_str: "Q > W > E",
  ult_levels: [6, 11, 16],
};

// A failure schedules one more render after its back-off (S144-T-2976, tested
// in ds_skill_order_retry.test.mjs). No case here waits for it, so a long
// timer must not hold the process open.
const realSetTimeout = globalThis.setTimeout;
globalThis.setTimeout = (cb, ms, ...args) => {
  const h = realSetTimeout(cb, ms, ...args);
  if (ms > 1000) h.unref();
  return h;
};

const realNow = Date.now;
let clock = 1_000_000;

function reset() {
  _resetDsSkillOrder();
  clock = 1_000_000;
  Date.now = () => clock;
}

async function settle() {
  for (let i = 0; i < 5; i++) await new Promise((r) => setTimeout(r, 0));
}

function stub(answer) {
  const s = { calls: 0, signals: [] };
  globalThis.fetch = (url, opts) => {
    s.calls += 1;
    s.signals.push(opts && opts.signal);
    return answer();
  };
  return s;
}

function lander() {
  const l = { n: 0 };
  l.fn = () => { l.n += 1; };
  return l;
}

function card(payload) {
  const b = { id: "csv-sugg-ds-skill-order", hidden: true, innerHTML: "" };
  renderDsSkillOrder(b, payload);
  return b;
}

test.after(() => { Date.now = realNow; });

const ok200 = (body) => () => Promise.resolve({ ok: true, status: 200,
  json: async () => body });

const FAILURES = {
  "503": () => Promise.resolve({ ok: false, status: 503,
    json: async () => ({ ok: false, error: "DS engine unavailable" }) }),
  "400": () => Promise.resolve({ ok: false, status: 400,
    json: async () => ({ ok: false, error: "unsupported mode" }) }),
  "network error": () => Promise.reject(new TypeError("Failed to fetch")),
  "sync throw": () => { throw new TypeError("fetch is not callable"); },
  "200 non-JSON": () => Promise.resolve({ ok: true, status: 200,
    json: async () => { throw new SyntaxError("Unexpected token <"); } }),
  "200 JSON null": ok200(null),
  "200 JSON array": ok200([]),
  "200 JSON text": ok200("ok"),
};

test("a failed route is not re-requested on every render, only after the back-off", async () => {
  for (const [label, answer] of Object.entries(FAILURES)) {
    reset();
    const s = stub(answer);
    const l = lander();
    assert.doesNotThrow(() => fetchDsSkillOrder("Jinx", "SR", l.fn), label);
    await settle();
    for (let i = 0; i < 5; i++) {
      clock += 1000;
      fetchDsSkillOrder("Jinx", "SR", l.fn);
      await settle();
    }
    assert.equal(s.calls, 1, label);
    assert.equal(getCachedDsSkillOrder("Jinx", "SR"), null, label);
    // Nothing landed, the card stays hidden: no needless re-render.
    assert.equal(l.n, 0, label);
    assert.equal(card(getCachedDsSkillOrder("Jinx", "SR")).hidden, true, label);
    clock += __test._DSSO_FAIL_TTL_MS;
    fetchDsSkillOrder("Jinx", "SR", l.fn);
    assert.equal(s.calls, 2, label);
    await settle();
  }
});

test("the back-off is per cache key", async () => {
  reset();
  const s = stub(FAILURES["503"]);
  fetchDsSkillOrder("Jinx", "SR");
  await settle();
  fetchDsSkillOrder("Ahri", "SR");
  fetchDsSkillOrder("Jinx", "ARAM");
  await settle();
  assert.equal(s.calls, 3);
});

test("a success after a failure clears it, lands and paints", async () => {
  reset();
  let fail = true;
  const s = stub(() => (fail ? FAILURES["503"]() : ok200(GOOD)()));
  const l = lander();
  fetchDsSkillOrder("Jinx", "SR", l.fn);
  await settle();
  fail = false;
  clock += __test._DSSO_FAIL_TTL_MS;
  fetchDsSkillOrder("Jinx", "SR", l.fn);
  await settle();
  assert.equal(s.calls, 2);
  assert.equal(l.n, 1);
  const b = card(getCachedDsSkillOrder("Jinx", "SR"));
  assert.equal(b.hidden, false);
  assert.match(b.innerHTML, /Max: Q &gt; W &gt; E/);
  // Fresh: no request within the TTL.
  clock += 1000;
  fetchDsSkillOrder("Jinx", "SR", l.fn);
  assert.equal(s.calls, 2);
});

test("a failed refetch after the TTL keeps the last good order and backs off", async () => {
  reset();
  let fail = false;
  const s = stub(() => (fail ? FAILURES["503"]() : ok200(GOOD)()));
  fetchDsSkillOrder("Jinx", "SR");
  await settle();
  fail = true;
  clock += __test._DSSO_TTL_MS;
  fetchDsSkillOrder("Jinx", "SR");
  await settle();
  assert.equal(s.calls, 2);
  assert.deepEqual(getCachedDsSkillOrder("Jinx", "SR"), GOOD);
  clock += 1000;
  fetchDsSkillOrder("Jinx", "SR");
  await settle();
  assert.equal(s.calls, 2);
});

// Capture the module's timeout timer instead of waiting for it.
function captureTimers(fn) {
  const real = globalThis.setTimeout;
  const realClear = globalThis.clearTimeout;
  const timers = [];
  const cleared = [];
  globalThis.setTimeout = (cb, ms) => {
    timers.push({ cb, ms });
    return timers.length;
  };
  globalThis.clearTimeout = (h) => { cleared.push(h); };
  try { fn(); } finally {
    globalThis.setTimeout = real;
    globalThis.clearTimeout = realClear;
  }
  timers.cleared = cleared;
  return timers;
}

test("a request that never answers is aborted after the timeout and retried after the back-off", async () => {
  reset();
  const s = stub(() => new Promise(() => {}));
  const l = lander();
  const timers = captureTimers(() => fetchDsSkillOrder("Jinx", "SR", l.fn));
  assert.equal(s.calls, 1);
  const t = timers.find((x) => x.ms === __test._DSSO_TIMEOUT_MS);
  assert.ok(t, JSON.stringify(timers.map((x) => x.ms)));
  // Still open: a render sends nothing new.
  fetchDsSkillOrder("Jinx", "SR", l.fn);
  assert.equal(s.calls, 1);
  t.cb();
  await settle();
  if (typeof AbortController === "function") {
    assert.equal(s.signals[0] && s.signals[0].aborted, true);
  }
  assert.equal(l.n, 0);
  fetchDsSkillOrder("Jinx", "SR", l.fn);
  assert.equal(s.calls, 1);
  clock += __test._DSSO_FAIL_TTL_MS;
  captureTimers(() => fetchDsSkillOrder("Jinx", "SR", l.fn));
  assert.equal(s.calls, 2);
});

test("an answer landing after its request timed out is dropped", async () => {
  reset();
  let land = null;
  const s = stub(() => new Promise((r) => { land = r; }));
  const l = lander();
  const timers = captureTimers(() => fetchDsSkillOrder("Jinx", "SR", l.fn));
  timers.find((x) => x.ms === __test._DSSO_TIMEOUT_MS).cb();
  await settle();
  land({ ok: true, status: 200, json: async () => GOOD });
  await settle();
  assert.equal(getCachedDsSkillOrder("Jinx", "SR"), null);
  assert.equal(l.n, 0);
  assert.equal(s.calls, 1);
});

test("an answer clears its timeout timer", async () => {
  reset();
  stub(ok200(GOOD));
  const timers = captureTimers(() => fetchDsSkillOrder("Jinx", "SR"));
  assert.ok(timers.some((x) => x.ms === __test._DSSO_TIMEOUT_MS));
  const real = globalThis.clearTimeout;
  const cleared = [];
  globalThis.clearTimeout = (h) => { cleared.push(h); real(h); };
  try { await settle(); } finally { globalThis.clearTimeout = real; }
  assert.ok(getCachedDsSkillOrder("Jinx", "SR"));
  assert.equal(cleared.length, 1);
});

test("a 200 ok:false no_skill_order answer is a landed answer, not a failure", async () => {
  reset();
  const body = { ok: false, reason: "no_skill_order", champion: "Nobody",
                 mode: "SR", skill_order: [] };
  const s = stub(ok200(body));
  const l = lander();
  fetchDsSkillOrder("Nobody", "SR", l.fn);
  await settle();
  assert.deepEqual(getCachedDsSkillOrder("Nobody", "SR"), body);
  assert.equal(l.n, 1);
  assert.equal(card(body).hidden, true);
  clock += 1000;
  fetchDsSkillOrder("Nobody", "SR", l.fn);
  assert.equal(s.calls, 1);
});

test("a throwing onLand does not wedge the key", async () => {
  reset();
  const s = stub(ok200(GOOD));
  fetchDsSkillOrder("Jinx", "SR", () => { throw new Error("boom"); });
  await settle();
  assert.ok(getCachedDsSkillOrder("Jinx", "SR"));
  clock += __test._DSSO_TTL_MS;
  fetchDsSkillOrder("Jinx", "SR");
  assert.equal(s.calls, 2);
  await settle();
});

test("the reset aborts an open request, drops its answer and its back-off", async () => {
  reset();
  let land = null;
  const open = stub(() => new Promise((r) => { land = r; }));
  captureTimers(() => fetchDsSkillOrder("Jinx", "SR"));
  _resetDsSkillOrder();
  if (typeof AbortController === "function") {
    assert.equal(open.signals[0].aborted, true);
  }
  land({ ok: true, status: 200, json: async () => GOOD });
  await settle();
  assert.equal(getCachedDsSkillOrder("Jinx", "SR"), null);
  const s = stub(FAILURES["503"]);
  fetchDsSkillOrder("Jinx", "SR");
  await settle();
  _resetDsSkillOrder();
  fetchDsSkillOrder("Jinx", "SR");
  assert.equal(s.calls, 2);
  await settle();
});
