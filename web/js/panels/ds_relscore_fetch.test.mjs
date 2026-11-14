// web/js/panels/ds_relscore_fetch.test.mjs
//
// S144-U-436: the fetch half of the DS relative-power card
// (#csv-ds-relscore). The route answers 400 (unknown champion / item, bad
// mode) and 503 (DS engine unavailable or compute failed) with an error
// status; neither is cached by the card.
//
// MEASURED on the prior module (this file, red):
//   - a 400 / 503, a network error, a 200 whose body is not JSON and a 200
//     whose JSON is null painted "resolving relative power..." for good:
//     nothing was cached and onLand never fired;
//   - every render re-requested a failing route (no back-off), so the
//     active-match DS cluster tick hammered it once per render;
//   - a request that never answered held the in-flight flag for good: the
//     card read "resolving" forever and the champion was never retried;
//   - a request answering after a newer one had been sent could still land.
//
// Now: a failure (non-2xx, non-JSON, non-object body, network error, or no
// answer after _DSR_TIMEOUT_MS, aborted) is remembered for
// _DSR_FAIL_TTL_MS, paints "relative power not available" when nothing good
// is cached and keeps the last good rows when something is, and only the
// request the in-flight slot still names may settle it.

import test from "node:test";
import assert from "node:assert";

import { CHAMPS } from "../lib/items_index.js";
import {
  renderDsRelscore, getCachedDsRelscore, _resetDsRelscore, __test,
} from "./ds_relscore.js";

const CS = { my_champion: 51, queue_id: 420 };
const NA = "relative power not available";
const RESOLVING = "resolving relative power...";

function host() {
  const rows = { innerHTML: "" };
  const attrs = {};
  let html = "";
  return {
    id: "csv-ds-relscore",
    hidden: true,
    rows,
    get innerHTML() { return html; },
    set innerHTML(v) { html = v; rows.innerHTML = ""; },
    getAttribute(k) { return k in attrs ? attrs[k] : null; },
    setAttribute(k, v) { attrs[k] = String(v); },
    querySelector(sel) { return sel === "#dsr-rows" ? rows : null; },
  };
}

async function settle() {
  for (let i = 0; i < 5; i++) await new Promise((r) => setTimeout(r, 0));
}

function text(html) {
  return html.replace(/<span class="dsr-sr">[^<]*<\/span>/g, " ")
    .replace(/<[^>]*>/g, " ").replace(/\s+/g, " ").trim();
}

const GOOD = {
  ok: true, champion: "Caitlyn",
  rows: [{ item_id: "3072", name: "Bloodthirster", delta_dps: 210,
           score_pct: 100, gold: 3450 }],
  count: 1,
};

const realNow = Date.now;
let clock = 1_000_000;

function reset() {
  _resetDsRelscore();
  CHAMPS.byId["51"] = "Caitlyn";
  clock = 1_000_000;
  Date.now = () => clock;
}

// A fetch stub answering with `answer()` and counting calls.
function stub(answer) {
  const s = { calls: 0, signals: [] };
  globalThis.fetch = (url, opts) => {
    s.calls += 1;
    s.signals.push(opts && opts.signal);
    return answer();
  };
  return s;
}

test.after(() => { Date.now = realNow; });

const FAILURES = {
  "503": () => Promise.resolve({ ok: false, status: 503,
    json: async () => ({ ok: false, error: "DS engine compute failed" }) }),
  "400": () => Promise.resolve({ ok: false, status: 400,
    json: async () => ({ ok: false, error: "unknown champion" }) }),
  "network error": () => Promise.reject(new TypeError("Failed to fetch")),
  "200 non-JSON": () => Promise.resolve({ ok: true, status: 200,
    json: async () => { throw new SyntaxError("Unexpected token <"); } }),
  "200 JSON null": () => Promise.resolve({ ok: true, status: 200,
    json: async () => null }),
  "200 JSON array": () => Promise.resolve({ ok: true, status: 200,
    json: async () => [] }),
  "200 JSON text": () => Promise.resolve({ ok: true, status: 200,
    json: async () => "ok" }),
};

test("a failed answer with nothing cached reads not available, never resolving", async () => {
  for (const [label, answer] of Object.entries(FAILURES)) {
    reset();
    stub(answer);
    const b = host();
    renderDsRelscore(b, CS);
    assert.equal(text(b.rows.innerHTML), RESOLVING, label);
    await settle();
    // The failure itself repaints the card (no further render needed).
    assert.equal(text(b.rows.innerHTML), NA, label);
    assert.equal(b.hidden, false, label);
    assert.equal(getCachedDsRelscore("Caitlyn", "SR", [], 11), null, label);
  }
});

test("a failed route is not re-requested on every render, only after the back-off", async () => {
  for (const [label, answer] of Object.entries(FAILURES)) {
    reset();
    const s = stub(answer);
    const b = host();
    renderDsRelscore(b, CS);
    await settle();
    for (let i = 0; i < 5; i++) {
      clock += 1000;
      renderDsRelscore(b, CS);
      await settle();
    }
    assert.equal(s.calls, 1, label);
    clock += __test._DSR_FAIL_TTL_MS;
    renderDsRelscore(b, CS);
    assert.equal(s.calls, 2, label);
    // While the retry is open the card keeps "not available" (no blink
    // back to "resolving").
    assert.equal(text(b.rows.innerHTML), NA, label);
    await settle();
    assert.equal(text(b.rows.innerHTML), NA, label);
  }
});

test("a success after a failure clears it and paints the rows", async () => {
  reset();
  let fail = true;
  const s = stub(() => (fail ? FAILURES["503"]()
    : Promise.resolve({ ok: true, status: 200, json: async () => GOOD })));
  const b = host();
  renderDsRelscore(b, CS);
  await settle();
  assert.equal(text(b.rows.innerHTML), NA);
  fail = false;
  clock += __test._DSR_FAIL_TTL_MS;
  renderDsRelscore(b, CS);
  await settle();
  assert.equal(s.calls, 2);
  assert.equal(text(b.rows.innerHTML), "Bloodthirster 100 3.5kg");
  // Fresh again: no request within the TTL.
  clock += 1000;
  renderDsRelscore(b, CS);
  assert.equal(s.calls, 2);
});

test("a failed refetch after the TTL keeps the last good rows", async () => {
  reset();
  let fail = false;
  const s = stub(() => (fail ? FAILURES["503"]()
    : Promise.resolve({ ok: true, status: 200, json: async () => GOOD })));
  const b = host();
  renderDsRelscore(b, CS);
  await settle();
  assert.equal(text(b.rows.innerHTML), "Bloodthirster 100 3.5kg");
  fail = true;
  clock += __test._DSR_TTL_MS;
  renderDsRelscore(b, CS);
  await settle();
  assert.equal(s.calls, 2);
  assert.equal(text(b.rows.innerHTML), "Bloodthirster 100 3.5kg");
  assert.ok(getCachedDsRelscore("Caitlyn", "SR", [], 11));
  // ... and backs off instead of re-requesting each render.
  clock += 1000;
  renderDsRelscore(b, CS);
  await settle();
  assert.equal(s.calls, 2);
});

// Capture the module's timeout timer instead of waiting for it.
function captureTimers(fn) {
  const real = globalThis.setTimeout;
  const realClear = globalThis.clearTimeout;
  const timers = [];
  globalThis.setTimeout = (cb, ms) => { timers.push({ cb, ms }); return timers.length; };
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
  const b = host();
  const timers = captureTimers(() => renderDsRelscore(b, CS));
  assert.equal(s.calls, 1);
  const t = timers.find((x) => x.ms === __test._DSR_TIMEOUT_MS);
  assert.ok(t, JSON.stringify(timers.map((x) => x.ms)));
  assert.equal(text(b.rows.innerHTML), RESOLVING);
  // Still open: a render sends nothing new.
  renderDsRelscore(b, CS);
  assert.equal(s.calls, 1);
  t.cb();
  await settle();
  assert.equal(text(b.rows.innerHTML), NA);
  if (typeof AbortController === "function") {
    assert.equal(s.signals[0] && s.signals[0].aborted, true);
  }
  renderDsRelscore(b, CS);
  assert.equal(s.calls, 1);
  clock += __test._DSR_FAIL_TTL_MS;
  captureTimers(() => renderDsRelscore(b, CS));
  assert.equal(s.calls, 2);
});

test("an answer landing after its request timed out is dropped", async () => {
  reset();
  let land = null;
  const s = stub(() => new Promise((r) => { land = r; }));
  const b = host();
  const timers = captureTimers(() => renderDsRelscore(b, CS));
  timers.find((x) => x.ms === __test._DSR_TIMEOUT_MS).cb();
  await settle();
  assert.equal(text(b.rows.innerHTML), NA);
  land({ ok: true, status: 200, json: async () => GOOD });
  await settle();
  assert.equal(getCachedDsRelscore("Caitlyn", "SR", [], 11), null);
  assert.equal(text(b.rows.innerHTML), NA);
  assert.equal(s.calls, 1);
});

test("a cached terminal ok:false answer is still a landed answer, not a failure", async () => {
  reset();
  const s = stub(() => Promise.resolve({ ok: true, status: 200,
    json: async () => ({ ok: false, reason: "build_full" }) }));
  const b = host();
  renderDsRelscore(b, CS);
  await settle();
  assert.equal(text(b.rows.innerHTML), "build full - no open slot to rank");
  clock += 1000;
  renderDsRelscore(b, CS);
  assert.equal(s.calls, 1);
});
