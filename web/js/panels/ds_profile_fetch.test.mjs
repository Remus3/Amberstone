// web/js/panels/ds_profile_fetch.test.mjs
//
// S144-U-442: the fetch half of the DS profile card (#csv-sugg-ds-profile,
// the Active Match DS cluster). The route
// (dashboard/routes_ds_profile.py _serve_ds_profile) answers 400 (champion
// missing or unresolved, unsupported mode) and 503 (DS engine unavailable,
// compute failed) with an error status, and serves a champion with no
// profile as a 200 ok:false reason "no_profile".
//
// MEASURED on the prior module (this file, red):
//   - a 400 / 503, a network error, a 200 whose body is not JSON and a 200
//     whose JSON is null were not remembered: every render re-requested
//     the failing profile (no back-off);
//   - a 200 whose JSON is an array or text was cached as if it were an
//     answer (and onLand fired for it);
//   - a request that never answered held the in-flight flag for good: the
//     profile was never asked for again, so the card stayed hidden for good
//     even once the route recovered;
//   - a fetch that threw synchronously escaped fetchDsProfile (and so the
//     whole card render) and left the in-flight flag set.
//
// Now: a failure (non-2xx, non-JSON, a body that is not a JSON object, a
// network error, a synchronous throw, or no answer after _DSP_TIMEOUT_MS,
// aborted) is remembered for _DSP_FAIL_TTL_MS, keeps any last good answer
// of the same profile, and only the request the in-flight slot still names
// may settle it. A failed profile paints exactly what a pending one paints
// (the card stays hidden; never a raw error), so a failure fires no onLand.

import test from "node:test";
import assert from "node:assert";

import {
  fetchDsProfile, getCachedDsProfile, renderDsProfile,
  _resetDsProfile, __test,
} from "./ds_profile.js";

const GOOD = {
  ok: true, champion: "Jinx", mode: "SR",
  axes: [
    { key: "mobility", label: "Mobility", score: 2.1, pct: 34,
      tier: "LOW", detail: "1 dash" },
    { key: "scaling", label: "Scaling", score: 8.4, pct: 88,
      tier: "HIGH", detail: "late spike", trajectory: "UP" },
  ],
};

const realNow = Date.now;
let clock = 1_000_000;

function reset() {
  _resetDsProfile();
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
  const b = { id: "csv-sugg-ds-profile", hidden: true, innerHTML: "",
              dataset: {} };
  renderDsProfile(b, payload);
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

test("a failed profile is not re-requested on every render, only after the back-off", async () => {
  for (const [label, answer] of Object.entries(FAILURES)) {
    reset();
    const s = stub(answer);
    const l = lander();
    assert.doesNotThrow(() => fetchDsProfile("Jinx", "SR", l.fn), label);
    await settle();
    for (let i = 0; i < 5; i++) {
      clock += 1000;
      fetchDsProfile("Jinx", "SR", l.fn);
      await settle();
    }
    assert.equal(s.calls, 1, label);
    assert.equal(getCachedDsProfile("Jinx", "SR"), null, label);
    // A failure paints what a pending profile paints: no needless re-render.
    assert.equal(l.n, 0, label);
    const b = card(getCachedDsProfile("Jinx", "SR"));
    assert.equal(b.hidden, true, label);
    assert.doesNotMatch(b.innerHTML, /error|unavailable|503|400/i, label);
    clock += __test._DSP_FAIL_TTL_MS;
    fetchDsProfile("Jinx", "SR", l.fn);
    assert.equal(s.calls, 2, label);
    await settle();
  }
});

test("the back-off is per champion and per mode", async () => {
  reset();
  const s = stub(FAILURES["503"]);
  fetchDsProfile("Jinx", "SR");
  await settle();
  fetchDsProfile("Garen", "SR");
  fetchDsProfile("Jinx", "ARAM");
  await settle();
  assert.equal(s.calls, 3);
  for (let i = 0; i < 5; i++) {
    clock += 1000;
    fetchDsProfile("Jinx", "SR");
    fetchDsProfile("Garen", "SR");
    fetchDsProfile("Jinx", "ARAM");
    await settle();
  }
  assert.equal(s.calls, 3);
});

test("a success after a failure clears it, lands and paints", async () => {
  reset();
  let fail = true;
  const s = stub(() => (fail ? FAILURES["503"]() : ok200(GOOD)()));
  const l = lander();
  fetchDsProfile("Jinx", "SR", l.fn);
  await settle();
  fail = false;
  clock += __test._DSP_FAIL_TTL_MS;
  fetchDsProfile("Jinx", "SR", l.fn);
  await settle();
  assert.equal(s.calls, 2);
  assert.equal(l.n, 1);
  const b = card(getCachedDsProfile("Jinx", "SR"));
  assert.equal(b.hidden, false);
  assert.match(b.innerHTML, /Mobility/);
  assert.match(b.innerHTML, /width:88%/);
  // Fresh: no request within the TTL.
  clock += 1000;
  fetchDsProfile("Jinx", "SR", l.fn);
  assert.equal(s.calls, 2);
});

test("a failed refetch after the TTL keeps the last good answer and backs off", async () => {
  reset();
  let fail = false;
  const s = stub(() => (fail ? FAILURES["503"]() : ok200(GOOD)()));
  fetchDsProfile("Jinx", "SR");
  await settle();
  fail = true;
  clock += __test._DSP_TTL_MS;
  fetchDsProfile("Jinx", "SR");
  await settle();
  assert.equal(s.calls, 2);
  assert.deepEqual(getCachedDsProfile("Jinx", "SR"), GOOD);
  clock += 1000;
  fetchDsProfile("Jinx", "SR");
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
  const timers = captureTimers(() => fetchDsProfile("Jinx", "SR", l.fn));
  assert.equal(s.calls, 1);
  const t = timers.find((x) => x.ms === __test._DSP_TIMEOUT_MS);
  assert.ok(t, JSON.stringify(timers.map((x) => x.ms)));
  // Still open: a render sends nothing new.
  fetchDsProfile("Jinx", "SR", l.fn);
  assert.equal(s.calls, 1);
  t.cb();
  await settle();
  if (typeof AbortController === "function") {
    assert.equal(s.signals[0] && s.signals[0].aborted, true);
  }
  assert.equal(l.n, 0);
  fetchDsProfile("Jinx", "SR", l.fn);
  assert.equal(s.calls, 1);
  clock += __test._DSP_FAIL_TTL_MS;
  captureTimers(() => fetchDsProfile("Jinx", "SR", l.fn));
  assert.equal(s.calls, 2);
});

test("an answer landing after its request timed out is dropped", async () => {
  reset();
  let land = null;
  const s = stub(() => new Promise((r) => { land = r; }));
  const l = lander();
  const timers = captureTimers(() => fetchDsProfile("Jinx", "SR", l.fn));
  timers.find((x) => x.ms === __test._DSP_TIMEOUT_MS).cb();
  await settle();
  land({ ok: true, status: 200, json: async () => GOOD });
  await settle();
  assert.equal(getCachedDsProfile("Jinx", "SR"), null);
  assert.equal(l.n, 0);
  assert.equal(s.calls, 1);
});

test("an answer clears its timeout timer", async () => {
  reset();
  stub(ok200(GOOD));
  const timers = captureTimers(() => fetchDsProfile("Jinx", "SR"));
  assert.ok(timers.some((x) => x.ms === __test._DSP_TIMEOUT_MS));
  const real = globalThis.clearTimeout;
  const cleared = [];
  globalThis.clearTimeout = (h) => { cleared.push(h); real(h); };
  try { await settle(); } finally { globalThis.clearTimeout = real; }
  assert.ok(getCachedDsProfile("Jinx", "SR"));
  assert.equal(cleared.length, 1);
});

test("a 200 ok:false no_profile answer is a landed answer, not a failure", async () => {
  reset();
  const body = { ok: false, reason: "no_profile", champion: "Jinx",
                 mode: "SR", axes: [] };
  const s = stub(ok200(body));
  const l = lander();
  fetchDsProfile("Jinx", "SR", l.fn);
  await settle();
  assert.deepEqual(getCachedDsProfile("Jinx", "SR"), body);
  assert.equal(l.n, 1);
  assert.equal(card(body).hidden, true);
  clock += 1000;
  fetchDsProfile("Jinx", "SR", l.fn);
  assert.equal(s.calls, 1);
});

test("a throwing onLand does not wedge the profile", async () => {
  reset();
  const s = stub(ok200(GOOD));
  fetchDsProfile("Jinx", "SR", () => { throw new Error("boom"); });
  await settle();
  assert.ok(getCachedDsProfile("Jinx", "SR"));
  clock += __test._DSP_TTL_MS;
  fetchDsProfile("Jinx", "SR");
  assert.equal(s.calls, 2);
  await settle();
});

test("the reset clears an open request's timer and its back-off", async () => {
  reset();
  stub(() => new Promise(() => {}));
  const timers = captureTimers(() => fetchDsProfile("Jinx", "SR"));
  const handle = timers.findIndex((x) => x.ms === __test._DSP_TIMEOUT_MS) + 1;
  assert.ok(handle > 0);
  const real = globalThis.clearTimeout;
  const cleared = [];
  globalThis.clearTimeout = (h) => { cleared.push(h); };
  try { _resetDsProfile(); } finally { globalThis.clearTimeout = real; }
  assert.deepEqual(cleared, [handle]);
  const s = stub(FAILURES["503"]);
  fetchDsProfile("Jinx", "SR");
  await settle();
  _resetDsProfile();
  fetchDsProfile("Jinx", "SR");
  assert.equal(s.calls, 2);
  await settle();
});
