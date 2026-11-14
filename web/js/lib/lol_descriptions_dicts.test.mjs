// web/js/lib/lol_descriptions_dicts.test.mjs
//
// S144-U-445 (a): lib/lol_descriptions.js lazily fetches two patch-stable
// dictionaries - /api/dictionary/items (item tooltips) and
// /api/dictionary/runes (keystone tooltips) - for champ select, the Post
// Game Review and the historical Post Game Review. The routes answer 404 /
// 500 on a missing or unreadable file (dashboard/routes_dictionary.py), and
// the dashboard can be mid-restart when a view mounts.
//
// MEASURED on the prior module (this file, red):
//   - a failed load (non-2xx, network error, non-JSON) left its settled
//     promise in .loading, and every lookup skipped the load while .loading
//     was set, so the dictionary was never asked again until a page reload:
//     item and keystone tooltips stayed plain for the page's life;
//   - a body of the wrong shape (null, a non-list runes body, an items body
//     with no item) was kept as an EMPTY ready dictionary for good;
//   - a null tree, slot, rune or item row threw out of the loader into the
//     same stuck state, dropping every good row with it;
//   - a request that never answered held .loading forever.
//
// Now: a failed dictionary is not kept; it is asked again by a lookup or a
// preload after _DICT_FAIL_TTL_MS (no re-request inside that window), a
// request with no answer after _DICT_TIMEOUT_MS is aborted and counts as
// failed (a late answer does not land), concurrent calls share one request,
// a good dictionary is kept for the page's life (never re-requested), bad
// rows are skipped, and rc:lol-descriptions-ready fires only on a landing.

import test from "node:test";
import assert from "node:assert";

const EVENTS = [];
globalThis.document = {
  createElement: () => ({ textContent: "", innerHTML: "" }),
  addEventListener: () => {},
  dispatchEvent: (ev) => { EVENTS.push(ev && ev.detail && ev.detail.kind); },
};

const DICT = { items: null, runes: null };
const CALLS = { items: 0, runes: 0 };
const SIGNALS = { items: [], runes: [] };
let syncThrow = false;
globalThis.fetch = (url, opts) => {
  const u = String(url);
  const kind = u === "/api/dictionary/items" ? "items"
    : u === "/api/dictionary/runes" ? "runes" : null;
  if (!kind) return new Promise(() => {});
  CALLS[kind] += 1;
  SIGNALS[kind].push(opts && opts.signal);
  if (syncThrow) { syncThrow = false; throw new TypeError("fetch threw"); }
  return DICT[kind]();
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

const ITEMS = { type: "item", version: "15.1.1", data: {
  "3031": { name: "Infinity Edge", plaintext: "Massively enhances critical strikes",
    description: "<mainText><stats><attention>65</attention> Attack Damage</stats></mainText>",
    gold: { total: 3450 } },
} };
const RUNES = [{ id: 8000, name: "Precision", slots: [
  { runes: [{ id: 8021, name: "Fleet Footwork",
    shortDesc: "Attacking and moving builds up Energy stacks." }] },
] }];

const good = (body) => () => Promise.resolve({ ok: true, status: 200,
  json: async () => body });
const hang = () => new Promise(() => {});

const COMMON_FAILURES = {
  "500": () => Promise.resolve({ ok: false, status: 500,
    json: async () => ({ error: "dictionary_read_failed" }) }),
  "404": () => Promise.resolve({ ok: false, status: 404,
    json: async () => ({ error: "dictionary file missing" }) }),
  "network error": () => Promise.reject(new TypeError("Failed to fetch")),
  "200 non-JSON": () => Promise.resolve({ ok: true, status: 200,
    json: async () => { throw new SyntaxError("Unexpected token <"); } }),
  "200 JSON null": good(null),
  "200 JSON text": good("ok"),
};
const FAILURES = {
  items: { ...COMMON_FAILURES,
    "200 JSON list": good([]),
    "200 data not an object": good({ data: "x" }),
    "200 no item": good({ data: {} }) },
  runes: { ...COMMON_FAILURES,
    "200 JSON object": good({ error: "not a tree list" }),
    "200 empty list": good([]) },
};

let instance = 0;
let mod = null;

async function reset() {
  instance += 1;
  mod = await import(`./lol_descriptions.js?i=${instance}`);
  clock = 1_000_000;
  timers = [];
  installClock();
  CALLS.items = 0;
  CALLS.runes = 0;
  SIGNALS.items = [];
  SIGNALS.runes = [];
  EVENTS.length = 0;
  syncThrow = false;
  DICT.items = good(ITEMS);
  DICT.runes = good(RUNES);
}

const LOOKUP = {
  items: () => mod.itemTooltipHtml(3031),
  runes: () => mod.keystoneTooltipHtml("Fleet Footwork"),
};
const NAME = { items: "Infinity Edge", runes: "Fleet Footwork" };
const GOOD = { items: ITEMS, runes: RUNES };

test("the module's timeout and back-off are the ones this file drives", async () => {
  const m = await import("./lol_descriptions.js");
  assert.strictEqual(m.__test._DICT_TIMEOUT_MS, TIMEOUT_MS);
  assert.strictEqual(m.__test._DICT_FAIL_TTL_MS, FAIL_TTL_MS);
});

for (const kind of ["items", "runes"]) {
  test(`a failed ${kind} dictionary is asked again after the back-off and its tooltip lands`, async () => {
    for (const [label, answer] of Object.entries(FAILURES[kind])) {
      await reset();
      DICT[kind] = answer;
      assert.strictEqual(LOOKUP[kind](), "", label);
      await settle();
      assert.strictEqual(CALLS[kind], 1, label);
      assert.strictEqual(LOOKUP[kind](), "", `${label}: no tooltip from a failed load`);
      assert.deepStrictEqual(EVENTS, [], `${label}: no ready event on a failure`);
      DICT[kind] = good(GOOD[kind]);
      clock += FAIL_TTL_MS;
      LOOKUP[kind]();
      await settle();
      assert.strictEqual(CALLS[kind], 2, `${label}: re-asked after the back-off`);
      assert.ok(LOOKUP[kind]().includes(NAME[kind]),
        `${label}: the tooltip lands once the dictionary does`);
      assert.deepStrictEqual(EVENTS, [kind], `${label}: one ready event`);
    }
  });

  test(`inside the back-off a ${kind} lookup or preload does not re-request`, async () => {
    await reset();
    DICT[kind] = FAILURES[kind]["500"];
    LOOKUP[kind]();
    await settle();
    clock += FAIL_TTL_MS - 1;
    LOOKUP[kind]();
    mod.preloadLolDescriptions();
    LOOKUP[kind]();
    await settle();
    assert.strictEqual(CALLS[kind], 1);
  });

  test(`a synchronous fetch throw fails the ${kind} load and it is asked again`, async () => {
    await reset();
    syncThrow = true;
    LOOKUP[kind]();
    await settle();
    assert.strictEqual(CALLS[kind], 1);
    assert.strictEqual(LOOKUP[kind](), "");
    clock += FAIL_TTL_MS;
    LOOKUP[kind]();
    await settle();
    assert.strictEqual(CALLS[kind], 2);
    assert.ok(LOOKUP[kind]().includes(NAME[kind]));
  });

  test(`a hung ${kind} request is aborted at the timeout, a late answer does not land, and it is asked again`, async () => {
    await reset();
    let late = null;
    DICT[kind] = () => new Promise((r) => { late = r; });
    LOOKUP[kind]();
    await settle();
    assert.strictEqual(CALLS[kind], 1);
    const live = timers.filter((t) => !t.cleared);
    assert.strictEqual(live.length, 1, "one timeout armed");
    live[0].cb();
    await settle();
    const sig = SIGNALS[kind][0];
    if (sig) assert.strictEqual(sig.aborted, true, "the request is aborted");
    late({ ok: true, status: 200, json: async () => GOOD[kind] });
    await settle();
    assert.strictEqual(LOOKUP[kind](), "", "a late answer does not land");
    assert.deepStrictEqual(EVENTS, []);
    DICT[kind] = good(GOOD[kind]);
    clock += FAIL_TTL_MS;
    LOOKUP[kind]();
    await settle();
    assert.strictEqual(CALLS[kind], 2);
    assert.ok(LOOKUP[kind]().includes(NAME[kind]));
  });

  test(`concurrent ${kind} calls share one request and a good dictionary is never re-requested`, async () => {
    await reset();
    let release = null;
    DICT[kind] = () => new Promise((r) => { release = r; });
    LOOKUP[kind]();
    LOOKUP[kind]();
    mod.preloadLolDescriptions();
    await settle();
    assert.strictEqual(CALLS[kind], 1, "one request while it is open");
    release({ ok: true, status: 200, json: async () => GOOD[kind] });
    await settle();
    assert.ok(LOOKUP[kind]().includes(NAME[kind]));
    assert.strictEqual(timers.filter((t) => !t.cleared).length, 0,
      "every landed request's timeout is cleared");
    clock += FAIL_TTL_MS * 10;
    LOOKUP[kind]();
    mod.preloadLolDescriptions();
    await settle();
    assert.strictEqual(CALLS[kind], 1, "a good dictionary is kept");
    assert.deepStrictEqual(EVENTS.filter((k) => k === kind), [kind]);
  });
}

test("a null tree, slot, rune or item row is skipped and the good rows still land", async () => {
  await reset();
  DICT.runes = good([null, 7, { name: "Broken", slots: [null, { runes: [null, 3] }] },
    { id: 8000, name: "Precision", slots: [null, { runes: [null,
      { id: 8021, name: "Fleet Footwork", shortDesc: "Energy stacks." }] }] }]);
  DICT.items = good({ data: { "1": null, "2": 5, "3031": ITEMS.data["3031"] } });
  mod.preloadLolDescriptions();
  await settle();
  assert.ok(mod.keystoneTooltipHtml("Fleet Footwork").includes("Precision"));
  assert.ok(mod.itemTooltipHtml(3031).includes("Infinity Edge"));
  assert.strictEqual(mod.itemTooltipHtml(1), "");
  assert.strictEqual(mod.itemTooltipHtml(2), "");
  assert.strictEqual(mod.keystoneTooltipHtml(""), "", "no nameless key is indexed");
  assert.deepStrictEqual(EVENTS.sort(), ["items", "runes"]);
});

test("an items body without a data key is read as the table itself", async () => {
  await reset();
  DICT.items = good({ "3031": ITEMS.data["3031"] });
  mod.itemTooltipHtml(3031);
  await settle();
  const html = mod.itemTooltipHtml(3031);
  assert.ok(html.includes("Infinity Edge"));
  assert.ok(html.includes("3450g"));
  assert.strictEqual(CALLS.items, 1);
});
