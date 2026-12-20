// web/js/panels/spike_markers_true_audit_s144t3102.test.mjs
//
// s144 true-audit of the Active Match power-spike strip (spike_markers.js).
// Drives the exported fetch / cache / render functions with a stubbed fetch
// and a mocked clock. Synthetic payloads only (RM-906).
//
// S144-T-3102: one malformed marker (null, text, no kind) threw out of the
//   render, which runs inside the whole Active Match render; a marker with no
//   readable threshold painted "0" and an unreadable DPS painted "0".
// S144-T-3103: an answer with no readable "next" read "all spikes online"
//   while a spike on the same strip was still ahead.
// S144-T-3104: the 5 minute TTL never ran: active_match.js asks only when
//   getCachedSpikeMarkers returns nothing, and an expired answer was returned
//   as if fresh, so one answer lasted the life of the page.
// S144-T-3105: the answer cache had no bound.

import test from "node:test";
import assert from "node:assert";

import {
  fetchSpikeMarkers, getCachedSpikeMarkers, getSpikeMarkersCacheCount,
  renderSpikeMarkers, _resetSpikeMarkers, __test,
} from "./spike_markers.js";

const TTL = __test._SPM_TTL_MS;
const ARGS = ["Jinx", 8, 1, "SR", ["3031"]];   // getCached argument order

const mark = (kind, threshold, over) => ({
  kind, threshold, label: `${kind}-${threshold}`, crossed: false, next: false, ...over,
});

function body(over) {
  return {
    ok: true, champion: "Jinx", level: 8,
    markers: [
      mark("level", 6, { label: "R unlock", crossed: true, dps_at: 210.4 }),
      mark("level", 11, { label: "R rank 2", next: true, dps_at: 318.9 }),
      mark("item", 1, { label: "first item", crossed: true }),
      mark("item", 2, { label: "two items" }),
    ],
    next: { kind: "level", threshold: 11, label: "R rank 2" },
    count: 4,
    ...over,
  };
}

function paint(payload) {
  _resetSpikeMarkers();
  const el = { id: "am-spike-markers", innerHTML: "", hidden: false };
  renderSpikeMarkers(el, payload);
  return el;
}

const cells = (el) => el.innerHTML.split('class="spm-cell"').length - 1;

// A fetch stub answering each call with the next body (the last one repeats);
// a null body is a 503.
function stubFetch(t, ...bodies) {
  const calls = [];
  const prev = globalThis.fetch;
  t.after(() => { globalThis.fetch = prev; _resetSpikeMarkers(); });
  globalThis.fetch = (url) => {
    const b = bodies[Math.min(calls.length, bodies.length - 1)];
    calls.push(String(url));
    return Promise.resolve(b === null
      ? { ok: false, status: 503, body: null }
      : { ok: true, status: 200, json: () => Promise.resolve(b) });
  };
  return calls;
}

// Let the fetch stub's promise chain run (no timer involved).
async function flush() {
  for (let i = 0; i < 20; i += 1) await Promise.resolve();
}

// What active_match.js _renderSpikeMarkersFromCtx does on every render.
function tick(land, args = ARGS) {
  const [champ, level, count, mode, ids] = args;
  const cached = getCachedSpikeMarkers(champ, level, count, mode, ids);
  if (!cached) fetchSpikeMarkers(champ, level, ids, mode, count, land);
  return cached;
}

function clock(t) {
  _resetSpikeMarkers();
  t.mock.timers.enable({ apis: ["setTimeout", "Date"], now: 1_000_000_000 });
}

// ---- controls ---------------------------------------------------------------

test("control: a well-formed answer paints in full", () => {
  const el = paint(body());
  assert.strictEqual(el.hidden, false);
  assert.strictEqual(cells(el), 4);
  assert.match(el.innerHTML, /<span class="spm-dps">210<\/span>/);
  assert.match(el.innerHTML, /<span class="spm-dps">319<\/span>/);
  assert.match(el.innerHTML, /NEXT SPIKE: level 11 \(R rank 2\) - level threshold</);
});

test("control: an item spike names the item step", () => {
  const el = paint(body({ next: { kind: "item", threshold: 2, label: "two items" } }));
  assert.match(el.innerHTML, /NEXT SPIKE: two items - item threshold</);
});

test("control: every spike crossed reads all spikes online", () => {
  const markers = body().markers.map((m) => ({ ...m, crossed: true, next: false }));
  const el = paint(body({ markers, next: null }));
  assert.match(el.innerHTML, /all spikes online/);
});

test("control: ok:false and no markers hide the strip", () => {
  for (const p of [null, { ok: false, reason: "no_markers" }, body({ markers: [] })]) {
    const el = paint(p);
    assert.strictEqual(el.hidden, true);
    assert.strictEqual(el.innerHTML, "");
  }
});

// ---- S144-T-3102 ------------------------------------------------------------

for (const [name, bad] of [
  ["null", null], ["undefined", undefined], ["text", "level"], ["a number", 6],
  ["an unknown kind", mark("rune", 6)],
  ["no threshold", mark("level", undefined)],
  ["a null threshold", mark("level", null)],
  ["a blank threshold", mark("item", "")],
  ["a text threshold", mark("item", "2")],
  ["a zero threshold", mark("item", 0)],
  ["an infinite threshold", mark("item", Infinity)],
]) {
  test(`S144-T-3102: a marker that is ${name} is dropped, the rest paint`, () => {
    const good = body().markers;
    const el = paint(body({ markers: [good[0], bad, ...good.slice(1)] }));
    assert.strictEqual(el.hidden, false);
    assert.strictEqual(cells(el), 4);
    assert.doesNotMatch(el.innerHTML, /<span class="spm-mark">(0|)<\/span>/);
  });
}

test("S144-T-3102: only malformed markers hides the strip", () => {
  const el = paint(body({ markers: [null, mark("rune", 1)] }));
  assert.strictEqual(el.hidden, true);
  assert.strictEqual(el.innerHTML, "");
});

test("S144-T-3102: an unreadable DPS paints no figure", () => {
  for (const dps of ["", true, [], "abc", NaN, Infinity, null]) {
    const el = paint(body({ markers: [mark("level", 6, { dps_at: dps })] }));
    assert.doesNotMatch(el.innerHTML, /spm-dps/, String(dps));
  }
  const zero = paint(body({ markers: [mark("level", 6, { dps_at: 0 })] }));
  assert.match(zero.innerHTML, /<span class="spm-dps">0<\/span>/);
});

// ---- S144-T-3103 ------------------------------------------------------------

test("S144-T-3103: a missing next falls back to the marker flagged next", () => {
  for (const next of [null, undefined, "level", {}, { kind: "level" },
    { kind: "rune", threshold: 3, label: "x" }]) {
    const el = paint(body({ next }));
    assert.doesNotMatch(el.innerHTML, /all spikes online/);
    assert.match(el.innerHTML, /NEXT SPIKE: level 11 \(R rank 2\)/);
  }
});

test("S144-T-3103: no next anywhere and a spike ahead claims nothing", () => {
  const markers = body().markers.map((m) => ({ ...m, next: false }));
  const el = paint(body({ markers, next: null }));
  assert.strictEqual(cells(el), 4);
  assert.doesNotMatch(el.innerHTML, /all spikes online/);
  assert.doesNotMatch(el.innerHTML, /NEXT SPIKE/);
});

test("S144-T-3103: a next without a label still names its threshold", () => {
  const lvl = paint(body({ next: { kind: "level", threshold: 11 } }));
  assert.match(lvl.innerHTML, /NEXT SPIKE: level 11 - level threshold</);
  const item = paint(body({ next: { kind: "item", threshold: 2 } }));
  assert.match(item.innerHTML, /NEXT SPIKE: item 2 - item threshold</);
});

test("S144-T-3103: the caption repaints when only the fallback next moved", () => {
  _resetSpikeMarkers();
  const el = { id: "am-spike-markers", innerHTML: "", hidden: false };
  const ahead = body().markers.map((m) => ({ ...m, next: false }));
  renderSpikeMarkers(el, body({ markers: ahead, next: null }));
  renderSpikeMarkers(el, body({ next: null }));
  assert.match(el.innerHTML, /NEXT SPIKE: level 11/);
});

// ---- S144-T-3104 ------------------------------------------------------------

test("S144-T-3104: a fresh answer is not asked again", async (t) => {
  clock(t);
  const calls = stubFetch(t, body());
  tick(null);
  await flush();
  t.mock.timers.tick(TTL - 1);
  assert.ok(tick(null));
  assert.strictEqual(calls.length, 1);
});

test("S144-T-3104: an expired answer stays up and is asked again once", async (t) => {
  clock(t);
  const second = body({ level: 8, count: 99 });
  const calls = stubFetch(t, body(), second);
  let landed = 0;
  const land = () => { landed += 1; };
  tick(land);
  await flush();
  assert.strictEqual(landed, 1);
  t.mock.timers.tick(TTL);
  assert.strictEqual(tick(land).count, 4, "the old answer stays up meanwhile");
  tick(land);
  assert.strictEqual(calls.length, 2, "one request, not one per render");
  assert.strictEqual(calls[1], calls[0], "the same question");
  await flush();
  assert.strictEqual(landed, 2, "the landing repaints without a state tick");
  assert.strictEqual(tick(land).count, 99);
  assert.strictEqual(calls.length, 2);
});

test("S144-T-3104: an answer stamped in the future is asked again", async (t) => {
  clock(t);
  const calls = stubFetch(t, body());
  tick(null);
  await flush();
  t.mock.timers.setTime(1_000_000_000 - 3_600_000);
  tick(null);
  assert.strictEqual(calls.length, 2);
});

test("S144-T-3104: a failed re-ask keeps the old answer and backs off", async (t) => {
  clock(t);
  const calls = stubFetch(t, body(), null);
  tick(null);
  await flush();
  t.mock.timers.tick(TTL);
  tick(null);
  await flush();
  assert.strictEqual(tick(null).count, 4);
  assert.strictEqual(tick(null).count, 4);
  assert.strictEqual(calls.length, 2);
});

test("S144-T-3104: a direct fetch asks only when the answer has expired", async (t) => {
  clock(t);
  const calls = stubFetch(t, body());
  const ask = () => fetchSpikeMarkers("Jinx", 8, ["3031"], "SR", 1, null);
  ask();
  await flush();
  ask();
  await flush();
  assert.strictEqual(calls.length, 1, "fresh: not asked");
  t.mock.timers.tick(TTL);
  ask();
  assert.strictEqual(calls.length, 2, "expired: asked");
});

test("S144-T-3104: reading a key nobody fetched starts no request", (t) => {
  clock(t);
  const calls = stubFetch(t, body());
  assert.strictEqual(getCachedSpikeMarkers(...ARGS), null);
  assert.strictEqual(calls.length, 0);
});

// ---- S144-T-3105 ------------------------------------------------------------

test("S144-T-3105: the cache is bounded and keeps the newest answers", async (t) => {
  clock(t);
  stubFetch(t, body());
  const argsFor = (i) => ["Jinx", 8, 1, "SR", [String(1000 + i)]];
  const max = __test._SPM_CACHE_MAX;
  assert.ok(Number.isInteger(max) && max > 0);
  for (let i = 0; i < max; i += 1) {
    tick(null, argsFor(i));
    await flush();
  }
  assert.strictEqual(getSpikeMarkersCacheCount(), max);
  // Re-landing the oldest key makes it the newest, so it outlives the next one.
  t.mock.timers.tick(TTL);
  tick(null, argsFor(0));
  await flush();
  assert.strictEqual(getSpikeMarkersCacheCount(), max);
  tick(null, argsFor(max));
  await flush();
  assert.strictEqual(getSpikeMarkersCacheCount(), max);
  assert.ok(getCachedSpikeMarkers(...argsFor(max)), "newest kept");
  assert.ok(getCachedSpikeMarkers(...argsFor(0)), "re-landed kept");
  assert.strictEqual(getCachedSpikeMarkers(...argsFor(1)), null, "oldest dropped");
});
