// web/js/panels/ds_sweep_fetch.test.mjs
//
// S144-U-441: the fetch half of the DS "DPS scaling" sweep card
// (#csv-sugg-ds-sweep, the Active Match DS cluster). The route
// (dashboard/routes_ds_sweep.py _serve_ds_sweep) answers 400 (champion
// missing or unresolved, unsupported axis, unsupported mode) and 503 (DS
// engine unavailable, compute failed) with an error status, and serves a
// sweep with no points as a 200 ok:false reason "no_points".
//
// MEASURED on the prior module (this file, red):
//   - a 400 / 503, a network error, a 200 whose body is not JSON and a 200
//     whose JSON is null were not remembered: every render re-requested
//     the failing sweep (no back-off);
//   - a 200 whose JSON is an array or text was cached as if it were an
//     answer (and onLand fired for it);
//   - a request that never answered held the in-flight flag for good: the
//     sweep was never asked for again, so the card stayed hidden for good
//     even once the route recovered;
//   - a fetch that threw synchronously escaped fetchDsSweep (and so the
//     whole card render) and left the in-flight flag set.
//
// Now: a failure (non-2xx, non-JSON, a body that is not a JSON object, a
// network error, a synchronous throw, or no answer after _DSW_TIMEOUT_MS,
// aborted) is remembered for _DSW_FAIL_TTL_MS, keeps any last good answer
// of the same sweep, and only the request the in-flight slot still names
// may settle it. A failed sweep paints exactly what a pending one paints
// (the card stays hidden; never a raw error), so a failure fires no onLand.

import test from "node:test";
import assert from "node:assert";

import {
  fetchDsSweep, getCachedDsSweep, renderDsSweep,
  _resetDsSweep, __test,
} from "./ds_sweep.js";

const GOOD = {
  ok: true, champion: "Jinx", axis: "target_armor", mode: "SR",
  points: [
    { x: 0, dps: 812.4 }, { x: 60, dps: 604.1 }, { x: 120, dps: 486.9 },
  ],
};

const realNow = Date.now;
let clock = 1_000_000;

function reset() {
  _resetDsSweep();
  clock = 1_000_000;
  Date.now = () => clock;
}

async function settle() {
  for (let i = 0; i < 5; i++) await new Promise((r) => setTimeout(r, 0));
}

function stub(answer) {
  const s = { calls: 0, signals: [], urls: [] };
  globalThis.fetch = (url, opts) => {
    s.calls += 1;
    s.urls.push(String(url));
    s.signals.push(opts && opts.signal);
    return answer(url);
  };
  return s;
}

function lander() {
  const l = { n: 0 };
  l.fn = () => { l.n += 1; };
  return l;
}

function card(payload) {
  const b = { id: "csv-sugg-ds-sweep", hidden: true, innerHTML: "",
              dataset: {}, clientWidth: 320 };
  renderDsSweep(b, payload);
  return b;
}

test.after(() => { Date.now = realNow; });

const ok200 = (body) => () => Promise.resolve({ ok: true, status: 200,
  json: async () => body });

const FAILURES = {
  "503": () => Promise.resolve({ ok: false, status: 503,
    json: async () => ({ ok: false, error: "DS engine unavailable" }) }),
  "400": () => Promise.resolve({ ok: false, status: 400,
    json: async () => ({ ok: false, error: "unsupported axis" }) }),
  "network error": () => Promise.reject(new TypeError("Failed to fetch")),
  "sync throw": () => { throw new TypeError("fetch is not callable"); },
  "200 non-JSON": () => Promise.resolve({ ok: true, status: 200,
    json: async () => { throw new SyntaxError("Unexpected token <"); } }),
  "200 JSON null": ok200(null),
  "200 JSON array": ok200([]),
  "200 JSON text": ok200("ok"),
};

test("a failed sweep is not re-requested on every render, only after the back-off", async () => {
  for (const [label, answer] of Object.entries(FAILURES)) {
    reset();
    const s = stub(answer);
    const l = lander();
    assert.doesNotThrow(
      () => fetchDsSweep("Jinx", "armor", "SR", l.fn), label);
    await settle();
    for (let i = 0; i < 5; i++) {
      clock += 1000;
      fetchDsSweep("Jinx", "armor", "SR", l.fn);
      await settle();
    }
    assert.equal(s.calls, 1, label);
    assert.equal(getCachedDsSweep("Jinx", "armor", "SR"), null, label);
    // A failure paints what a pending sweep paints: no needless re-render.
    assert.equal(l.n, 0, label);
    const b = card(getCachedDsSweep("Jinx", "armor", "SR"));
    assert.equal(b.hidden, true, label);
    assert.doesNotMatch(b.innerHTML, /error|unavailable|503|400/i, label);
    clock += __test._DSW_FAIL_TTL_MS;
    fetchDsSweep("Jinx", "armor", "SR", l.fn);
    assert.equal(s.calls, 2, label);
    await settle();
  }
});

test("the back-off is per champion, per axis and per mode", async () => {
  reset();
  const s = stub(FAILURES["503"]);
  fetchDsSweep("Jinx", "armor", "SR");
  await settle();
  fetchDsSweep("Garen", "armor", "SR");
  fetchDsSweep("Jinx", "mr", "SR");
  fetchDsSweep("Jinx", "armor", "ARAM");
  await settle();
  assert.equal(s.calls, 4);
  for (let i = 0; i < 5; i++) {
    clock += 1000;
    fetchDsSweep("Jinx", "armor", "SR");
    fetchDsSweep("Garen", "armor", "SR");
    await settle();
  }
  assert.equal(s.calls, 4);
});

test("a success after a failure clears it, lands and paints", async () => {
  reset();
  let fail = true;
  const s = stub(() => (fail ? FAILURES["503"]() : ok200(GOOD)()));
  const l = lander();
  fetchDsSweep("Jinx", "armor", "SR", l.fn);
  await settle();
  fail = false;
  clock += __test._DSW_FAIL_TTL_MS;
  fetchDsSweep("Jinx", "armor", "SR", l.fn);
  await settle();
  assert.equal(s.calls, 2);
  assert.equal(l.n, 1);
  const b = card(getCachedDsSweep("Jinx", "armor", "SR"));
  assert.equal(b.hidden, false);
  assert.match(b.innerHTML, /812 down to 487/);
  // Fresh: no request within the TTL.
  clock += 1000;
  fetchDsSweep("Jinx", "armor", "SR", l.fn);
  assert.equal(s.calls, 2);
});

test("a failed refetch after the TTL keeps the last good answer and backs off", async () => {
  reset();
  let fail = false;
  const s = stub(() => (fail ? FAILURES["503"]() : ok200(GOOD)()));
  fetchDsSweep("Jinx", "armor", "SR");
  await settle();
  fail = true;
  clock += __test._DSW_TTL_MS;
  fetchDsSweep("Jinx", "armor", "SR");
  await settle();
  assert.equal(s.calls, 2);
  assert.deepEqual(getCachedDsSweep("Jinx", "armor", "SR"), GOOD);
  clock += 1000;
  fetchDsSweep("Jinx", "armor", "SR");
  await settle();
  assert.equal(s.calls, 2);
});

// Capture the module's timeout timer instead of waiting for it.
function captureTimers(fn) {
  const real = globalThis.setTimeout;
  const realClear = globalThis.clearTimeout;
  const timers = [];
  globalThis.setTimeout = (cb, ms) => {
    timers.push({ cb, ms });
    return timers.length;
  };
  globalThis.clearTimeout = () => {};
  try { fn(); } finally {
    globalThis.setTimeout = real;
    globalThis.clearTimeout = realClear;
  }
  return timers;
}

test("a request that never answers is aborted after the timeout and retried after the back-off", async () => {
  reset();
  const s = stub(() => new Promise(() => {}));
  const l = lander();
  const timers = captureTimers(
    () => fetchDsSweep("Jinx", "armor", "SR", l.fn));
  assert.equal(s.calls, 1);
  const t = timers.find((x) => x.ms === __test._DSW_TIMEOUT_MS);
  assert.ok(t, JSON.stringify(timers.map((x) => x.ms)));
  // Still open: a render sends nothing new.
  fetchDsSweep("Jinx", "armor", "SR", l.fn);
  assert.equal(s.calls, 1);
  t.cb();
  await settle();
  if (typeof AbortController === "function") {
    assert.equal(s.signals[0] && s.signals[0].aborted, true);
  }
  assert.equal(l.n, 0);
  fetchDsSweep("Jinx", "armor", "SR", l.fn);
  assert.equal(s.calls, 1);
  clock += __test._DSW_FAIL_TTL_MS;
  captureTimers(() => fetchDsSweep("Jinx", "armor", "SR", l.fn));
  assert.equal(s.calls, 2);
});

test("an answer landing after its request timed out is dropped", async () => {
  reset();
  let land = null;
  const s = stub(() => new Promise((r) => { land = r; }));
  const l = lander();
  const timers = captureTimers(
    () => fetchDsSweep("Jinx", "armor", "SR", l.fn));
  timers.find((x) => x.ms === __test._DSW_TIMEOUT_MS).cb();
  await settle();
  land({ ok: true, status: 200, json: async () => GOOD });
  await settle();
  assert.equal(getCachedDsSweep("Jinx", "armor", "SR"), null);
  assert.equal(l.n, 0);
  assert.equal(s.calls, 1);
});

test("an answer clears its timeout timer", async () => {
  reset();
  stub(ok200(GOOD));
  const timers = captureTimers(() => fetchDsSweep("Jinx", "armor", "SR"));
  assert.ok(timers.some((x) => x.ms === __test._DSW_TIMEOUT_MS));
  const real = globalThis.clearTimeout;
  const cleared = [];
  globalThis.clearTimeout = (h) => { cleared.push(h); real(h); };
  try { await settle(); } finally { globalThis.clearTimeout = real; }
  assert.ok(getCachedDsSweep("Jinx", "armor", "SR"));
  assert.equal(cleared.length, 1);
});

test("a 200 ok:false no_points answer is a landed answer, not a failure", async () => {
  reset();
  const body = { ok: false, reason: "no_points", champion: "Jinx",
                 axis: "target_armor", mode: "SR", points: [], count: 0 };
  const s = stub(ok200(body));
  const l = lander();
  fetchDsSweep("Jinx", "armor", "SR", l.fn);
  await settle();
  assert.deepEqual(getCachedDsSweep("Jinx", "armor", "SR"), body);
  assert.equal(l.n, 1);
  assert.equal(card(body).hidden, true);
  clock += 1000;
  fetchDsSweep("Jinx", "armor", "SR", l.fn);
  assert.equal(s.calls, 1);
});

test("a throwing onLand does not wedge the sweep", async () => {
  reset();
  const s = stub(ok200(GOOD));
  fetchDsSweep("Jinx", "armor", "SR", () => { throw new Error("boom"); });
  await settle();
  assert.ok(getCachedDsSweep("Jinx", "armor", "SR"));
  clock += __test._DSW_TTL_MS;
  fetchDsSweep("Jinx", "armor", "SR");
  assert.equal(s.calls, 2);
  await settle();
});

test("the reset clears an open request's timer and its back-off", async () => {
  reset();
  stub(() => new Promise(() => {}));
  const timers = captureTimers(() => fetchDsSweep("Jinx", "armor", "SR"));
  const handle = timers.findIndex((x) => x.ms === __test._DSW_TIMEOUT_MS) + 1;
  assert.ok(handle > 0);
  const real = globalThis.clearTimeout;
  const cleared = [];
  globalThis.clearTimeout = (h) => { cleared.push(h); };
  try { _resetDsSweep(); } finally { globalThis.clearTimeout = real; }
  assert.deepEqual(cleared, [handle]);
  const s = stub(FAILURES["503"]);
  fetchDsSweep("Jinx", "armor", "SR");
  await settle();
  _resetDsSweep();
  fetchDsSweep("Jinx", "armor", "SR");
  assert.equal(s.calls, 2);
  await settle();
});
