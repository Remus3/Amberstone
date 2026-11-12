// node --test web/js/lib/champion_tags.test.mjs
//
// True-audit S144-T-1214..1220 of web/js/lib/champion_tags.js - the lazy
// /api/dictionary/champion-tags cache behind the champ-select enemy-cell
// 2-piece tags (champ_select.js) and the stats-panel role default
// (stats_panel.js _detectRole).
//
// Each test imports a FRESH module instance (a unique ?case= query makes node
// load a new ES module record), so the module-level cache never leaks between
// cases. fetch, Date.now-based clock and document are stubbed per case; no
// network, no live ports.

import { test } from "node:test";
import assert from "node:assert/strict";

let _seq = 0;
async function freshModule() {
  _seq += 1;
  return import(`./champion_tags.js?case=${_seq}`);
}

const tick = () => new Promise((r) => setTimeout(r, 0));
async function settle() {
  for (let i = 0; i < 10; i += 1) await tick();
}

const GOOD = {
  "Kai'Sa": { tags: ["AD", "ADC"], attack: 8, magic: 5, defense: 5, primary: "Marksman" },
  "Lux": { tags: ["BURST", "MAGE"], attack: 2, magic: 9, defense: 4, primary: "Mage" },
};

function okResponse(body) {
  return { ok: true, status: 200, json: async () => body };
}

function withStubs(fetchImpl, fn) {
  const realFetch = globalThis.fetch;
  const realDoc = globalThis.document;
  const realWarn = console.warn;
  const events = [];
  const warns = [];
  globalThis.fetch = fetchImpl;
  globalThis.document = { dispatchEvent: (ev) => { events.push(ev.type); return true; } };
  console.warn = (...args) => { warns.push(args.map(String).join(" ")); };
  const restore = () => {
    globalThis.fetch = realFetch;
    if (realDoc === undefined) delete globalThis.document; else globalThis.document = realDoc;
    console.warn = realWarn;
  };
  return Promise.resolve()
    .then(() => fn({ events, warns }))
    .finally(restore);
}

// --- characterization: the happy path the callers rely on -----------------

test("a good payload is cached under every spelling variant and fires ready once", async () => {
  let calls = 0;
  await withStubs(async () => { calls += 1; return okResponse(GOOD); }, async ({ events }) => {
    const ct = await freshModule();
    assert.equal(ct.championTags("Kai'Sa"), null, "null until the cache lands");
    await settle();
    assert.deepEqual(ct.championTags("Kai'Sa"), GOOD["Kai'Sa"]);
    assert.deepEqual(ct.championTags("KaiSa"), GOOD["Kai'Sa"]);
    assert.deepEqual(ct.championTags("Lux"), GOOD.Lux);
    assert.equal(ct.championTags("Nobody"), null);
    ct.preloadChampionTags();
    ct.championTags("Lux");
    await settle();
    assert.equal(calls, 1, "a successful load is cached - no second fetch");
    assert.deepEqual(events, ["rc:champion-tags-ready"]);
  });
});

test("concurrent first calls share one in-flight fetch", async () => {
  let calls = 0;
  await withStubs(async () => { calls += 1; await tick(); return okResponse(GOOD); }, async () => {
    const ct = await freshModule();
    ct.preloadChampionTags();
    ct.championTags("Lux");
    ct.preloadChampionTags();
    await settle();
    assert.equal(calls, 1);
  });
});

// --- S144-T-1214: a failed load must not poison the cache for the page life --

for (const [label, impl] of [
  ["a non-ok status (route 500 / 404)", async () => ({ ok: false, status: 500, json: async () => ({}) })],
  ["a network error", async () => { throw new TypeError("Failed to fetch"); }],
  ["a body that is not JSON", async () => ({ ok: true, status: 200, json: async () => { throw new SyntaxError("Unexpected token"); } })],
]) {
  test(`S144-T-1214: ${label} is retried after the backoff, never cached`, async () => {
    let calls = 0;
    let fail = true;
    let now = 1_000_000;
    await withStubs(async (...a) => { calls += 1; if (fail) return impl(...a); return okResponse(GOOD); },
      async ({ events }) => {
        const ct = await freshModule();
        ct.__test.configure({ now: () => now, retryMs: 5000 });
        ct.preloadChampionTags();
        await settle();
        assert.equal(calls, 1);
        assert.equal(ct.championTags("Lux"), null);
        // Inside the backoff window: no re-fetch however often callers ask.
        ct.championTags("Lux");
        ct.preloadChampionTags();
        await settle();
        assert.equal(calls, 1, "a failed loader must not hammer the route inside the backoff");
        // Backoff elapsed and the route recovered: the next call loads.
        fail = false;
        now += 5000;
        ct.championTags("Lux");
        await settle();
        assert.equal(calls, 2, "the failed load must be retried, not cached forever");
        assert.deepEqual(ct.championTags("Lux"), GOOD.Lux);
        assert.deepEqual(events, ["rc:champion-tags-ready"]);
      });
  });
}

// --- S144-T-1215: failures are logged once per streak, never silently -------

test("S144-T-1215: a failure streak warns once, not once per retry", async () => {
  let fail = true;
  let now = 0;
  await withStubs(async () => (fail ? { ok: false, status: 503, json: async () => ({}) } : okResponse(GOOD)),
    async ({ warns }) => {
      const ct = await freshModule();
      ct.__test.configure({ now: () => now, retryMs: 10 });
      ct.preloadChampionTags();
      await settle();
      now += 10; ct.preloadChampionTags(); await settle();
      now += 10; ct.preloadChampionTags(); await settle();
      assert.equal(warns.length, 1, `one warning per failure streak, got ${JSON.stringify(warns)}`);
      assert.match(warns[0], /champion-tags/);
      assert.match(warns[0], /503/);
    });
});

// --- S144-T-1216: the cache is a null-prototype map ----------------------------

test("S144-T-1216: inherited Object.prototype names are not champions", async () => {
  await withStubs(async () => okResponse(GOOD), async () => {
    const ct = await freshModule();
    ct.preloadChampionTags();
    await settle();
    for (const name of ["constructor", "toString", "hasOwnProperty", "__proto__", "valueOf"]) {
      assert.equal(ct.championTags(name), null, `${name} must read as unknown`);
    }
  });
});

test("S144-T-1216: a __proto__ key in the payload cannot rewrite the cache prototype", async () => {
  const body = JSON.parse('{"__proto__": {"tags": ["AP", "MAGE"]}, "Lux": {"tags": ["BURST", "MAGE"]}}');
  await withStubs(async () => okResponse(body), async () => {
    const ct = await freshModule();
    ct.preloadChampionTags();
    await settle();
    assert.equal(ct.championTags("tags"), null, "prototype pollution leaked a payload field as a champion");
    assert.equal(ct.championTags("Garen"), null);
    assert.deepEqual(ct.championTags("Lux"), { tags: ["BURST", "MAGE"] });
    // Stored as plain data under its own key (null-prototype map), not
    // interpreted as the map's prototype.
    assert.deepEqual(ct.championTags("__proto__"), { tags: ["AP", "MAGE"] });
  });
});

// --- S144-T-1217: entry shape is checked at the trust boundary ---------------

test("S144-T-1217: entries the callers would choke on are dropped, good ones kept", async () => {
  const body = {
    Lux: { tags: ["BURST", "MAGE"] },
    NumTag: { tags: [7, "MAGE"] },             // t.toLowerCase() TypeError in champ_select
    HtmlTag: { tags: ["<img src=x onerror=alert(1)>", "AP"] },  // innerHTML sink
    StrTags: { tags: "AP" },                   // a string is not a tag list
    NullEntry: null,
    ArrEntry: [1, 2],
    BadPrimary: { tags: ["AD", "ADC"], primary: { x: 1 } },
    NoTags: { primary: "Mage" },               // tags absent: kept, callers guard it
  };
  await withStubs(async () => okResponse(body), async () => {
    const ct = await freshModule();
    ct.preloadChampionTags();
    await settle();
    assert.deepEqual(ct.championTags("Lux"), body.Lux);
    for (const bad of ["NumTag", "HtmlTag", "StrTags", "NullEntry", "ArrEntry", "BadPrimary"]) {
      assert.equal(ct.championTags(bad), null, `${bad} must be dropped`);
    }
    assert.deepEqual(ct.championTags("NoTags"), body.NoTags);
  });
});

// --- S144-T-1218: a body that is not a champion map is a failed load ---------

for (const [label, body] of [["an array", [GOOD.Lux]], ["null", null], ["a string", "Lux"], ["an empty map", {}],
  ["a map of only junk entries", { A: null, B: { tags: 3 } }]]) {
  test(`S144-T-1218: ${label} body is a failed load (retried, no ready event)`, async () => {
    let calls = 0;
    let now = 0;
    await withStubs(async () => { calls += 1; return calls === 1 ? okResponse(body) : okResponse(GOOD); },
      async ({ events, warns }) => {
        const ct = await freshModule();
        ct.__test.configure({ now: () => now, retryMs: 100 });
        ct.preloadChampionTags();
        await settle();
        assert.equal(ct.championTags("0"), null, "an array index must never read as a champion");
        assert.deepEqual(events, [], "no ready event for an unusable body");
        assert.equal(warns.length, 1);
        now += 100;
        ct.preloadChampionTags();
        await settle();
        assert.equal(calls, 2);
        assert.deepEqual(ct.championTags("Lux"), GOOD.Lux);
      });
  });
}

// --- S144-T-1219: a hung request is bounded by a timeout ---------------------

test("S144-T-1219: a fetch that never answers is aborted, then retried", async () => {
  let calls = 0;
  let sawSignal = false;
  let now = 0;
  const hang = (url, init) => new Promise((resolve, reject) => {
    calls += 1;
    if (calls > 1) { resolve(okResponse(GOOD)); return; }
    sawSignal = !!(init && init.signal);
    if (init && init.signal) {
      init.signal.addEventListener("abort", () => reject(new DOMException("aborted", "AbortError")));
    }
  });
  await withStubs(hang, async ({ warns }) => {
    const ct = await freshModule();
    ct.__test.configure({ now: () => now, retryMs: 50, timeoutMs: 20 });
    ct.preloadChampionTags();
    await new Promise((r) => setTimeout(r, 60));
    await settle();
    assert.ok(sawSignal, "the request must carry an AbortSignal");
    assert.equal(warns.length, 1, "the timeout is a logged failure");
    now += 50;
    ct.preloadChampionTags();
    await settle();
    assert.equal(calls, 2, "a timed-out load must not hold the in-flight slot forever");
    assert.deepEqual(ct.championTags("Lux"), GOOD.Lux);
  });
});

// --- S144-T-1220: no document (worker / node) is not a load failure ----------

test("S144-T-1220: a missing document does not turn a good load into a failure", async () => {
  const realDoc = globalThis.document;
  const realFetch = globalThis.fetch;
  const realWarn = console.warn;
  const warns = [];
  delete globalThis.document;
  globalThis.fetch = async () => okResponse(GOOD);
  console.warn = (...a) => { warns.push(a.join(" ")); };
  try {
    const ct = await freshModule();
    ct.preloadChampionTags();
    await settle();
    assert.deepEqual(ct.championTags("Lux"), GOOD.Lux);
    assert.deepEqual(warns, []);
  } finally {
    globalThis.fetch = realFetch;
    console.warn = realWarn;
    if (realDoc !== undefined) globalThis.document = realDoc;
  }
});

test("championTags tolerates a non-string name", async () => {
  await withStubs(async () => okResponse(GOOD), async () => {
    const ct = await freshModule();
    ct.preloadChampionTags();
    await settle();
    for (const n of [null, undefined, 0, {}, []]) assert.equal(ct.championTags(n), null);
  });
});
