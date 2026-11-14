// web/js/lib/items_index_dict.test.mjs
//
// S144-U-446: lib/items_index.js loads the raw DDragon items dictionary
// (/api/dictionary/items) into ITEM_RECIPES (the recipe `from` graph behind
// the build module's partial-component pip and ring, and the next-buy
// component credit) and ITEM_DETAILS (the build-module hover card's stats and
// passive). The route answers 404 / 500 on a missing or unreadable file
// (dashboard/routes_dictionary.py), and the dashboard can be mid-restart when
// the page loads.
//
// MEASURED on the prior module (this file, red):
//   - the load ran ONCE, in a module-load IIFE: a failed load (non-2xx,
//     network error, non-JSON) was never asked again until a page reload,
//     so recipe pips and the hover card's stats stayed empty for the page's
//     life, and no reader could ask again;
//   - a body of the wrong shape or with no item was kept as an EMPTY ready
//     dictionary for good;
//   - a request that never answered held the load open forever.
//
// Now: the module-load request still runs; a failed dictionary is not kept;
// a reader (componentProgress, ensureItemDict) asks again after
// ITEM_DICT_FAIL_TTL_MS (no re-request inside that window), a request with
// no answer after ITEM_DICT_TIMEOUT_MS is aborted and counts as failed (a
// late answer does not land), concurrent calls share one request, a good
// dictionary is kept for the page's life (never re-requested), bad rows are
// skipped, and rc:recipes-ready fires only on a landing.

import test from "node:test";
import assert from "node:assert";

const EVENTS = [];
globalThis.document = {
  createElement: () => ({ textContent: "", innerHTML: "" }),
  getElementById: () => null,
  addEventListener: () => {},
  dispatchEvent: (ev) => { EVENTS.push(ev && ev.type); },
};
globalThis.CustomEvent = class CustomEvent {
  constructor(type, init) { this.type = type; this.detail = init && init.detail; }
};

const DICT_URL = "/api/dictionary/items";
const STATE = { answer: null, calls: 0, signals: [], syncThrow: false };
globalThis.fetch = (url, opts) => {
  if (String(url) !== DICT_URL) return new Promise(() => {});
  STATE.calls += 1;
  STATE.signals.push(opts && opts.signal);
  if (STATE.syncThrow) { STATE.syncThrow = false; throw new TypeError("fetch threw"); }
  return STATE.answer();
};

const TIMEOUT_MS = 15 * 1000;
const FAIL_TTL_MS = 30 * 1000;

const realSetTimeout = globalThis.setTimeout;
const realClearTimeout = globalThis.clearTimeout;
const realNow = Date.now;
let clock = 1_000_000;
let timers = [];

function installClock() {
  Date.now = () => clock;
  globalThis.setTimeout = (cb, ms, ...a) => {
    if (ms === TIMEOUT_MS) {
      const t = { cb, ms, cleared: false };
      timers.push(t);
      return t;
    }
    return realSetTimeout(cb, ms, ...a);
  };
  globalThis.clearTimeout = (t) => {
    if (t && typeof t === "object" && "cleared" in t) {
      t.cleared = true;
      return;
    }
    realClearTimeout(t);
  };
}

test.after(() => {
  Date.now = realNow;
  globalThis.setTimeout = realSetTimeout;
  globalThis.clearTimeout = realClearTimeout;
});

async function settle() {
  for (let i = 0; i < 8; i++) await new Promise((r) => realSetTimeout(r, 0));
}

// Infinity Edge: a 3-component recipe (public DDragon item ids).
const IE = { name: "Infinity Edge",
  description: "<mainText><stats><attention>65</attention> Attack Damage</stats></mainText>",
  from: ["1038", "1037", "1018"], gold: { total: 3450 } };
const ITEMS = { type: "item", version: "15.1.1", data: { "3031": IE } };
const OWNED = new Set(["1038"]);

const good = (body) => () => Promise.resolve({ ok: true, status: 200,
  json: async () => body });

const FAILURES = {
  "500": () => Promise.resolve({ ok: false, status: 500,
    json: async () => ({ error: "dictionary_read_failed" }) }),
  "404": () => Promise.resolve({ ok: false, status: 404,
    json: async () => ({ error: "dictionary file missing" }) }),
  "network error": () => Promise.reject(new TypeError("Failed to fetch")),
  "200 non-JSON": () => Promise.resolve({ ok: true, status: 200,
    json: async () => { throw new SyntaxError("Unexpected token <"); } }),
  "200 JSON null": good(null),
  "200 JSON text": good("ok"),
  "200 JSON list": good([]),
  "200 data not an object": good({ data: "x" }),
  "200 no item": good({ data: {} }),
};

let instance = 0;
let mod = null;

// A fresh module instance; its module-load request answers `answer`.
async function load(answer) {
  instance += 1;
  clock = 1_000_000;
  timers = [];
  installClock();
  STATE.calls = 0;
  STATE.signals = [];
  STATE.syncThrow = false;
  STATE.answer = answer;
  EVENTS.length = 0;
  mod = await import(`./items_index.js?dict=${instance}`);
  await settle();
}

const progress = () => mod.componentProgress("3031", OWNED);
const landed = () => mod.ITEM_RECIPES.ready === true
  && mod.ITEM_DETAILS.ready === true
  && (mod.ITEM_DETAILS.byId["3031"] || {}).name === "Infinity Edge";
const readyEvents = () => EVENTS.filter((t) => t === "rc:recipes-ready");

test("the module's timeout and back-off are the ones this file drives", async () => {
  await load(good(ITEMS));
  assert.strictEqual(mod.__itemDictTest.TIMEOUT_MS, TIMEOUT_MS);
  assert.strictEqual(mod.__itemDictTest.FAIL_TTL_MS, FAIL_TTL_MS);
});

test("a good module-load dictionary lands once: recipes, details, one ready event", async () => {
  await load(good(ITEMS));
  assert.strictEqual(STATE.calls, 1);
  assert.ok(landed());
  assert.deepStrictEqual(progress(), { owned: 1, total: 3 });
  assert.deepStrictEqual(mod.ITEM_RECIPES.byId["3031"],
    { from: ["1038", "1037", "1018"], gold: 3450 });
  assert.strictEqual(mod.ITEM_DETAILS.byId["3031"].description, IE.description);
  assert.deepStrictEqual(readyEvents(), ["rc:recipes-ready"]);
  assert.strictEqual(timers.filter((t) => !t.cleared).length, 0,
    "the landed request's timeout is cleared");
});

test("a failed module-load dictionary is asked again by a reader after the back-off", async () => {
  for (const [label, answer] of Object.entries(FAILURES)) {
    await load(answer);
    assert.strictEqual(STATE.calls, 1, `${label}: the module-load request`);
    assert.strictEqual(mod.ITEM_RECIPES.ready, false, `${label}: not kept`);
    assert.strictEqual(mod.ITEM_DETAILS.ready, false, `${label}: not kept`);
    assert.deepStrictEqual(progress(), { owned: 0, total: 0 }, label);
    await settle();
    assert.deepStrictEqual(readyEvents(), [], `${label}: no ready event on a failure`);
    STATE.answer = good(ITEMS);
    clock += FAIL_TTL_MS;
    progress();
    await settle();
    assert.strictEqual(STATE.calls, 2, `${label}: re-asked after the back-off`);
    assert.ok(landed(), `${label}: the dictionary lands`);
    assert.deepStrictEqual(progress(), { owned: 1, total: 3 }, label);
    assert.deepStrictEqual(readyEvents(), ["rc:recipes-ready"], `${label}: one ready event`);
  }
});

test("inside the back-off a reader does not re-request", async () => {
  await load(FAILURES["500"]);
  clock += FAIL_TTL_MS - 1;
  progress();
  mod.ensureItemDict();
  progress();
  await settle();
  assert.strictEqual(STATE.calls, 1);
  assert.strictEqual(await mod.ensureItemDict(), false, "resolves false while failed");
});

test("ensureItemDict asks again after the back-off and resolves true on a landing", async () => {
  await load(FAILURES["network error"]);
  STATE.answer = good(ITEMS);
  clock += FAIL_TTL_MS;
  assert.strictEqual(await mod.ensureItemDict(), true);
  assert.strictEqual(STATE.calls, 2);
  assert.ok(landed());
});

test("a synchronous fetch throw fails the load and it is asked again", async () => {
  instance += 1;
  clock = 1_000_000;
  timers = [];
  installClock();
  STATE.calls = 0;
  STATE.signals = [];
  STATE.answer = good(ITEMS);
  STATE.syncThrow = true;
  EVENTS.length = 0;
  mod = await import(`./items_index.js?dict=${instance}`);
  await settle();
  assert.strictEqual(STATE.calls, 1);
  assert.strictEqual(mod.ITEM_RECIPES.ready, false);
  clock += FAIL_TTL_MS;
  progress();
  await settle();
  assert.strictEqual(STATE.calls, 2);
  assert.ok(landed());
});

test("a hung request is aborted at the timeout, a late answer does not land, and it is asked again", async () => {
  let late = null;
  await load(() => new Promise((r) => { late = r; }));
  assert.strictEqual(STATE.calls, 1);
  const live = timers.filter((t) => !t.cleared);
  assert.strictEqual(live.length, 1, "one timeout armed");
  live[0].cb();
  await settle();
  const sig = STATE.signals[0];
  if (sig) assert.strictEqual(sig.aborted, true, "the request is aborted");
  late({ ok: true, status: 200, json: async () => ITEMS });
  await settle();
  assert.strictEqual(mod.ITEM_RECIPES.ready, false, "a late answer does not land");
  assert.deepStrictEqual(progress(), { owned: 0, total: 0 });
  assert.deepStrictEqual(readyEvents(), []);
  STATE.answer = good(ITEMS);
  clock += FAIL_TTL_MS;
  progress();
  await settle();
  assert.strictEqual(STATE.calls, 2);
  assert.ok(landed());
});

test("concurrent calls share one request and a good dictionary is never re-requested", async () => {
  let release = null;
  await load(() => new Promise((r) => { release = r; }));
  progress();
  mod.ensureItemDict();
  progress();
  await settle();
  assert.strictEqual(STATE.calls, 1, "one request while it is open");
  release({ ok: true, status: 200, json: async () => ITEMS });
  await settle();
  assert.ok(landed());
  clock += FAIL_TTL_MS * 10;
  progress();
  assert.strictEqual(await mod.ensureItemDict(), true);
  await settle();
  assert.strictEqual(STATE.calls, 1, "a good dictionary is kept");
  assert.deepStrictEqual(readyEvents(), ["rc:recipes-ready"]);
});

test("a row that is not an object is skipped and the good rows still land", async () => {
  await load(good({ data: { "1": null, "2": 5, "3": [], "3031": IE,
    "3032": { name: "No Recipe" } } }));
  assert.ok(landed());
  assert.strictEqual(mod.ITEM_RECIPES.byId["1"], undefined);
  assert.strictEqual(mod.ITEM_RECIPES.byId["2"], undefined);
  assert.strictEqual(mod.ITEM_RECIPES.byId["3"], undefined);
  assert.deepStrictEqual(mod.ITEM_RECIPES.byId["3032"], { from: [], gold: 0 });
  assert.deepStrictEqual(mod.ITEM_DETAILS.byId["3032"], { name: "No Recipe", description: "" });
});

test("a body without a data key is read as the table itself", async () => {
  await load(good({ "3031": IE }));
  assert.ok(landed());
  assert.deepStrictEqual(progress(), { owned: 1, total: 3 });
});
