// web/js/panels/ds_knobs_fetch.test.mjs
//
// S144-U-437: the fetch half of the DS Fight model card (#csv-ds-knobs,
// renderDsKnobs) and of the shared fetchDsKnobs the overlay fight-model pane
// (overlay_ds_controls.js) also uses. The route answers 400 (champion
// missing, unsupported mode) and 503 (DS engine unavailable or compute
// failed) with an error status, and 200 ok:false with reason "no_rows" or
// "build_complete" for its terminal states.
//
// MEASURED on the prior module (this file, red):
//   - a 400 / 503, a network error, a 200 whose body is not JSON and a 200
//     whose JSON is null painted "resolving fight model..." for good:
//     nothing was cached and onLand never fired;
//   - every render re-requested a failing route (no back-off);
//   - a request that never answered held the in-flight flag for good: the
//     card read "resolving" forever and the champion was never retried;
//   - a landed ok:false answer ("no_rows", "build_complete") painted
//     "resolving fight model..." for its whole 5-minute cache life;
//   - a truthy non-true ok ("false") painted its rows.
//
// Now: a failure (non-2xx, non-JSON, non-object body, network error, or no
// answer after _DSK_TIMEOUT_MS, aborted) is remembered for
// _DSK_FAIL_TTL_MS, paints "fight model not available" when nothing good is
// cached and keeps the last good rows when something is; only the request
// the in-flight slot still names may settle it; each terminal reason paints
// its own line.

import test from "node:test";
import assert from "node:assert";

import { CHAMPS } from "../lib/items_index.js";
import {
  renderDsKnobs, getCachedDsKnobs, _resetDsKnobs, __test,
  knobRowsState, KNOB_EMPTY_LINES,
} from "./ds_knobs.js";

const CS = { my_champion: 51, queue_id: 420 };
const NA = "fight model not available";
const RESOLVING = "resolving fight model...";
const NONE = { armor: null, mr: null, budget: null, fight_length: null };

function rowsStub() {
  const attrs = {};
  return {
    innerHTML: "",
    setAttribute(k, v) { attrs[k] = String(v); },
    removeAttribute(k) { delete attrs[k]; },
    getAttribute(k) { return k in attrs ? attrs[k] : null; },
    querySelector(sel) {
      return sel === ".dsk-row" && this.innerHTML.includes('class="dsk-row"')
        ? {} : null;
    },
  };
}

function host() {
  const rows = rowsStub();
  const attrs = {};
  let html = "";
  return {
    id: "csv-ds-knobs",
    hidden: true,
    rows,
    get innerHTML() { return html; },
    set innerHTML(v) { html = v; rows.innerHTML = ""; },
    getAttribute(k) { return k in attrs ? attrs[k] : null; },
    setAttribute(k, v) { attrs[k] = String(v); },
    querySelector(sel) { return sel === "#dsk-rows" ? rows : null; },
  };
}

async function settle() {
  for (let i = 0; i < 5; i++) await new Promise((r) => setTimeout(r, 0));
}

function text(html) {
  return html.replace(/<span class="dsk-sr">[^<]*<\/span>/g, " ")
    .replace(/<[^>]*>/g, " ").replace(/\s+/g, " ").trim();
}

const GOOD = {
  ok: true, champion: "Caitlyn",
  knobs: { target_armor: 80, target_mr: 50, budget: null },
  rows: [{ item_id: "3072", name: "Bloodthirster", delta_dps: 21.4,
           new_dps: 210.0, gold: 3400, scorer: "dps" }],
  count: 1,
};
const GOOD_TEXT = "Bloodthirster +21 3.4kg";

const realNow = Date.now;
let clock = 1_000_000;

function reset() {
  _resetDsKnobs();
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
    json: async () => ({ ok: false, error: "unsupported mode" }) }),
  "network error": () => Promise.reject(new TypeError("Failed to fetch")),
  "sync throw": () => { throw new TypeError("fetch is not a function"); },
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
    renderDsKnobs(b, CS);
    assert.equal(text(b.rows.innerHTML), RESOLVING, label);
    await settle();
    // The failure itself repaints the card (no further render needed).
    assert.equal(text(b.rows.innerHTML), NA, label);
    assert.equal(b.hidden, false, label);
    assert.equal(getCachedDsKnobs("Caitlyn", "SR", [], NONE, 11), null, label);
    // The not-available line is not announced as a list.
    assert.equal(b.rows.getAttribute("role"), null, label);
  }
});

test("a failed route is not re-requested on every render, only after the back-off", async () => {
  for (const [label, answer] of Object.entries(FAILURES)) {
    reset();
    const s = stub(answer);
    const b = host();
    renderDsKnobs(b, CS);
    await settle();
    for (let i = 0; i < 5; i++) {
      clock += 1000;
      renderDsKnobs(b, CS);
      await settle();
    }
    assert.equal(s.calls, 1, label);
    clock += __test._DSK_FAIL_TTL_MS;
    renderDsKnobs(b, CS);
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
  renderDsKnobs(b, CS);
  await settle();
  assert.equal(text(b.rows.innerHTML), NA);
  fail = false;
  clock += __test._DSK_FAIL_TTL_MS;
  renderDsKnobs(b, CS);
  await settle();
  assert.equal(s.calls, 2);
  assert.equal(text(b.rows.innerHTML), GOOD_TEXT);
  assert.equal(b.rows.getAttribute("role"), "list");
  // Fresh again: no request within the TTL.
  clock += 1000;
  renderDsKnobs(b, CS);
  assert.equal(s.calls, 2);
});

test("a failed refetch after the TTL keeps the last good rows", async () => {
  reset();
  let fail = false;
  const s = stub(() => (fail ? FAILURES["503"]()
    : Promise.resolve({ ok: true, status: 200, json: async () => GOOD })));
  const b = host();
  renderDsKnobs(b, CS);
  await settle();
  assert.equal(text(b.rows.innerHTML), GOOD_TEXT);
  fail = true;
  clock += __test._DSK_TTL_MS;
  renderDsKnobs(b, CS);
  await settle();
  assert.equal(s.calls, 2);
  assert.equal(text(b.rows.innerHTML), GOOD_TEXT);
  assert.ok(getCachedDsKnobs("Caitlyn", "SR", [], NONE, 11));
  // ... and backs off instead of re-requesting each render.
  clock += 1000;
  renderDsKnobs(b, CS);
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
  const timers = captureTimers(() => renderDsKnobs(b, CS));
  assert.equal(s.calls, 1);
  const t = timers.find((x) => x.ms === __test._DSK_TIMEOUT_MS);
  assert.ok(t, JSON.stringify(timers.map((x) => x.ms)));
  assert.equal(text(b.rows.innerHTML), RESOLVING);
  // Still open: a render sends nothing new.
  captureTimers(() => renderDsKnobs(b, CS));
  assert.equal(s.calls, 1);
  t.cb();
  await settle();
  assert.equal(text(b.rows.innerHTML), NA);
  if (typeof AbortController === "function") {
    assert.equal(s.signals[0] && s.signals[0].aborted, true);
  }
  captureTimers(() => renderDsKnobs(b, CS));
  assert.equal(s.calls, 1);
  clock += __test._DSK_FAIL_TTL_MS;
  captureTimers(() => renderDsKnobs(b, CS));
  assert.equal(s.calls, 2);
});

test("an answer landing after its request timed out is dropped", async () => {
  reset();
  let land = null;
  const s = stub(() => new Promise((r) => { land = r; }));
  const b = host();
  const timers = captureTimers(() => renderDsKnobs(b, CS));
  timers.find((x) => x.ms === __test._DSK_TIMEOUT_MS).cb();
  await settle();
  assert.equal(text(b.rows.innerHTML), NA);
  land({ ok: true, status: 200, json: async () => GOOD });
  await settle();
  assert.equal(getCachedDsKnobs("Caitlyn", "SR", [], NONE, 11), null);
  assert.equal(text(b.rows.innerHTML), NA);
  assert.equal(s.calls, 1);
});

test("each landed terminal answer paints its own line, cached, not resolving", async () => {
  const cases = [
    [{ ok: false, reason: "no_rows", rows: [], count: 0 },
      "no items rank under this fight model"],
    [{ ok: false, reason: "build_complete", rows: [], count: 0 },
      "build complete - no open slot to rank"],
    [{ ok: false, reason: "something_new" }, NA],
    [{}, NA],
    [{ ok: "false", rows: GOOD.rows }, NA],
    [{ ok: true, rows: [] }, "no items rank under this fight model"],
  ];
  for (const [body, want] of cases) {
    reset();
    const s = stub(() => Promise.resolve({ ok: true, status: 200,
      json: async () => body }));
    const b = host();
    renderDsKnobs(b, CS);
    await settle();
    assert.equal(text(b.rows.innerHTML), want, JSON.stringify(body));
    assert.equal(b.rows.getAttribute("role"), null, JSON.stringify(body));
    clock += 1000;
    renderDsKnobs(b, CS);
    assert.equal(s.calls, 1, JSON.stringify(body));
  }
});

test("knobRowsState names one state for every payload / failure pair", () => {
  assert.equal(knobRowsState(null, false), "resolving");
  assert.equal(knobRowsState(undefined, true), "failed");
  assert.equal(knobRowsState(GOOD, false), "rows");
  assert.equal(knobRowsState(GOOD, true), "rows");
  assert.equal(knobRowsState({ ok: true, rows: [] }, false), "no_rows");
  assert.equal(knobRowsState({ ok: true, rows: [null] }, false), "rows");
  assert.equal(knobRowsState({ ok: false, reason: "no_rows" }, false), "no_rows");
  assert.equal(knobRowsState({ ok: false, reason: "build_complete" }, false),
    "build_complete");
  assert.equal(knobRowsState({ ok: false, reason: "constructor" }, false), "absent");
  assert.equal(knobRowsState({ ok: false, reason: { a: 1 } }, false), "absent");
  assert.equal(knobRowsState({ ok: 1, rows: GOOD.rows }, false), "absent");
  for (const st of ["resolving", "failed", "no_rows", "build_complete", "absent"]) {
    assert.equal(typeof KNOB_EMPTY_LINES[st], "string", st);
  }
  assert.equal(KNOB_EMPTY_LINES.failed, NA);
  assert.equal(KNOB_EMPTY_LINES.absent, NA);
  assert.equal(KNOB_EMPTY_LINES.resolving, RESOLVING);
});

test("the reset clears an open request's timer and its in-flight slot", () => {
  reset();
  const s = stub(() => new Promise(() => {}));
  const b = host();
  const cleared = [];
  const real = globalThis.setTimeout;
  const realClear = globalThis.clearTimeout;
  globalThis.setTimeout = () => 77;
  globalThis.clearTimeout = (id) => { cleared.push(id); };
  try {
    renderDsKnobs(b, CS);
    _resetDsKnobs();
  } finally {
    globalThis.setTimeout = real;
    globalThis.clearTimeout = realClear;
  }
  assert.ok(cleared.includes(77), JSON.stringify(cleared));
  CHAMPS.byId["51"] = "Caitlyn";
  captureTimers(() => renderDsKnobs(host(), CS));
  assert.equal(s.calls, 2);
});
