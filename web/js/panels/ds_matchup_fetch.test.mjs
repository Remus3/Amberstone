// web/js/panels/ds_matchup_fetch.test.mjs
//
// S144-U-440: the fetch half of the DS matchup card (#csv-sugg-ds-matchup,
// also the Active Match DS cluster). The route
// (dashboard/routes_ds_matchup.py) answers 400 (champ_a / champ_b missing or
// blank, unsupported mode) and 503 (DS engine unreachable, compute failed)
// with an error status, and serves an unknown pairing as a 200 ok:false
// reason "no_matchup". The card fans the same call out over every committed
// enemy (up to five pairings per render).
//
// MEASURED on the prior module (this file, red):
//   - a 400 / 503, a network error, a 200 whose body is not JSON and a 200
//     whose JSON is null were not remembered: every render re-requested
//     every failing pairing (no back-off);
//   - a 200 whose JSON is an array or text was cached as if it were an
//     answer (and onLand fired for it);
//   - a request that never answered held the in-flight flag for good: the
//     pairing was never asked for again, so its row kept the "-" sentinel
//     for good even once the route recovered;
//   - a fetch that threw synchronously escaped fetchDsMatchup (and so the
//     whole card render) and left the in-flight flag set.
//
// Now: a failure (non-2xx, non-JSON, a body that is not a JSON object, a
// network error, a synchronous throw, or no answer after _DSM_TIMEOUT_MS,
// aborted) is remembered for _DSM_FAIL_TTL_MS, keeps any last good answer
// of the same pairing, and only the request the in-flight slot still names
// may settle it. A failed pairing paints exactly what a pending one paints
// (the "-" sentinel, spoken "not available"), so a failure fires no onLand.

import test from "node:test";
import assert from "node:assert";

import {
  fetchDsMatchup, getCachedDsMatchup, renderDsMatchup,
  _resetDsMatchup, __test,
} from "./ds_matchup.js";

const GOOD = {
  ok: true, champ_a: "Jinx", champ_b: "Darius", mode: "SR",
  verdict: "back_off", swing_pct: 31, favored: "B",
  pct_a_removed: 0.8, pct_b_removed: 0.35, notes: [],
};

const realNow = Date.now;
let clock = 1_000_000;

function reset() {
  _resetDsMatchup();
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
  const b = { id: "csv-sugg-ds-matchup", hidden: true, innerHTML: "" };
  renderDsMatchup(b, payload, [
    { champ: "Darius", champA: "Jinx", role: "", isLane: true, payload },
    { champ: "Garen", champA: "Jinx", role: "", isLane: false, payload: null },
  ]);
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

test("a failed pairing is not re-requested on every render, only after the back-off", async () => {
  for (const [label, answer] of Object.entries(FAILURES)) {
    reset();
    const s = stub(answer);
    const l = lander();
    assert.doesNotThrow(
      () => fetchDsMatchup("Jinx", "Darius", "SR", l.fn), label);
    await settle();
    for (let i = 0; i < 5; i++) {
      clock += 1000;
      fetchDsMatchup("Jinx", "Darius", "SR", l.fn);
      await settle();
    }
    assert.equal(s.calls, 1, label);
    assert.equal(getCachedDsMatchup("Jinx", "Darius", "SR"), null, label);
    // A failure paints what a pending pairing paints: no needless re-render.
    assert.equal(l.n, 0, label);
    const b = card(getCachedDsMatchup("Jinx", "Darius", "SR"));
    assert.equal(b.hidden, false, label);
    assert.match(b.innerHTML, /not available/, label);
    assert.doesNotMatch(b.innerHTML, /error|unavailable|503|400/i, label);
    clock += __test._DSM_FAIL_TTL_MS;
    fetchDsMatchup("Jinx", "Darius", "SR", l.fn);
    assert.equal(s.calls, 2, label);
    await settle();
  }
});

test("the back-off is per pairing and per mode", async () => {
  reset();
  const s = stub(FAILURES["503"]);
  fetchDsMatchup("Jinx", "Darius", "SR");
  await settle();
  fetchDsMatchup("Jinx", "Garen", "SR");
  fetchDsMatchup("Jinx", "Darius", "ARAM");
  fetchDsMatchup("Darius", "Jinx", "SR");
  await settle();
  assert.equal(s.calls, 4);
  // Five renders over a four-enemy roster still send each pairing once.
  for (let i = 0; i < 5; i++) {
    clock += 1000;
    for (const b of ["Darius", "Garen"]) fetchDsMatchup("Jinx", b, "SR");
    await settle();
  }
  assert.equal(s.calls, 4);
});

test("a success after a failure clears it, lands and paints", async () => {
  reset();
  let fail = true;
  const s = stub(() => (fail ? FAILURES["503"]() : ok200(GOOD)()));
  const l = lander();
  fetchDsMatchup("Jinx", "Darius", "SR", l.fn);
  await settle();
  fail = false;
  clock += __test._DSM_FAIL_TTL_MS;
  fetchDsMatchup("Jinx", "Darius", "SR", l.fn);
  await settle();
  assert.equal(s.calls, 2);
  assert.equal(l.n, 1);
  const b = card(getCachedDsMatchup("Jinx", "Darius", "SR"));
  assert.equal(b.hidden, false);
  assert.match(b.innerHTML, /BACK OFF|Back off|back off/i);
  // Fresh: no request within the TTL.
  clock += 1000;
  fetchDsMatchup("Jinx", "Darius", "SR", l.fn);
  assert.equal(s.calls, 2);
});

test("a failed refetch after the TTL keeps the last good answer and backs off", async () => {
  reset();
  let fail = false;
  const s = stub(() => (fail ? FAILURES["503"]() : ok200(GOOD)()));
  fetchDsMatchup("Jinx", "Darius", "SR");
  await settle();
  fail = true;
  clock += __test._DSM_TTL_MS;
  fetchDsMatchup("Jinx", "Darius", "SR");
  await settle();
  assert.equal(s.calls, 2);
  assert.deepEqual(getCachedDsMatchup("Jinx", "Darius", "SR"), GOOD);
  clock += 1000;
  fetchDsMatchup("Jinx", "Darius", "SR");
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
    () => fetchDsMatchup("Jinx", "Darius", "SR", l.fn));
  assert.equal(s.calls, 1);
  const t = timers.find((x) => x.ms === __test._DSM_TIMEOUT_MS);
  assert.ok(t, JSON.stringify(timers.map((x) => x.ms)));
  // Still open: a render sends nothing new.
  fetchDsMatchup("Jinx", "Darius", "SR", l.fn);
  assert.equal(s.calls, 1);
  t.cb();
  await settle();
  if (typeof AbortController === "function") {
    assert.equal(s.signals[0] && s.signals[0].aborted, true);
  }
  assert.equal(l.n, 0);
  fetchDsMatchup("Jinx", "Darius", "SR", l.fn);
  assert.equal(s.calls, 1);
  clock += __test._DSM_FAIL_TTL_MS;
  captureTimers(() => fetchDsMatchup("Jinx", "Darius", "SR", l.fn));
  assert.equal(s.calls, 2);
});

test("an answer landing after its request timed out is dropped", async () => {
  reset();
  let land = null;
  const s = stub(() => new Promise((r) => { land = r; }));
  const l = lander();
  const timers = captureTimers(
    () => fetchDsMatchup("Jinx", "Darius", "SR", l.fn));
  timers.find((x) => x.ms === __test._DSM_TIMEOUT_MS).cb();
  await settle();
  land({ ok: true, status: 200, json: async () => GOOD });
  await settle();
  assert.equal(getCachedDsMatchup("Jinx", "Darius", "SR"), null);
  assert.equal(l.n, 0);
  assert.equal(s.calls, 1);
});

test("an answer clears its timeout timer", async () => {
  reset();
  stub(ok200(GOOD));
  const timers = captureTimers(() => fetchDsMatchup("Jinx", "Darius", "SR"));
  assert.ok(timers.some((x) => x.ms === __test._DSM_TIMEOUT_MS));
  const real = globalThis.clearTimeout;
  const cleared = [];
  globalThis.clearTimeout = (h) => { cleared.push(h); real(h); };
  try { await settle(); } finally { globalThis.clearTimeout = real; }
  assert.ok(getCachedDsMatchup("Jinx", "Darius", "SR"));
  assert.equal(cleared.length, 1);
});

test("a 200 ok:false no_matchup answer is a landed answer, not a failure", async () => {
  reset();
  const body = { ok: false, reason: "no_matchup", champ_a: "Jinx",
                 champ_b: "Nobody", mode: "SR" };
  const s = stub(ok200(body));
  const l = lander();
  fetchDsMatchup("Jinx", "Nobody", "SR", l.fn);
  await settle();
  assert.deepEqual(getCachedDsMatchup("Jinx", "Nobody", "SR"), body);
  assert.equal(l.n, 1);
  clock += 1000;
  fetchDsMatchup("Jinx", "Nobody", "SR", l.fn);
  assert.equal(s.calls, 1);
});

test("a throwing onLand does not wedge the pairing", async () => {
  reset();
  const s = stub(ok200(GOOD));
  fetchDsMatchup("Jinx", "Darius", "SR", () => { throw new Error("boom"); });
  await settle();
  assert.ok(getCachedDsMatchup("Jinx", "Darius", "SR"));
  clock += __test._DSM_TTL_MS;
  fetchDsMatchup("Jinx", "Darius", "SR");
  assert.equal(s.calls, 2);
  await settle();
});

test("the reset clears an open request's timer and its back-off", async () => {
  reset();
  stub(() => new Promise(() => {}));
  const timers = captureTimers(() => fetchDsMatchup("Jinx", "Darius", "SR"));
  const handle = timers.findIndex((x) => x.ms === __test._DSM_TIMEOUT_MS) + 1;
  assert.ok(handle > 0);
  const real = globalThis.clearTimeout;
  const cleared = [];
  globalThis.clearTimeout = (h) => { cleared.push(h); };
  try { _resetDsMatchup(); } finally { globalThis.clearTimeout = real; }
  assert.deepEqual(cleared, [handle]);
  const s = stub(FAILURES["503"]);
  fetchDsMatchup("Jinx", "Darius", "SR");
  await settle();
  _resetDsMatchup();
  fetchDsMatchup("Jinx", "Darius", "SR");
  assert.equal(s.calls, 2);
  await settle();
});
