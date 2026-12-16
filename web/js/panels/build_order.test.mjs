// web/js/panels/build_order.test.mjs
//
// The champ-select ordered-build fetcher (build_order.js): the request body,
// the per-key cache, and the fetch lifetime - a hung request is aborted and
// released, a failed one backs off instead of re-firing the N-engine-call
// route on every render, the cache is bounded, a malformed reply never
// reaches the cache or the consumer's HTML, a stale reply never overwrites
// the incumbent echoed on the next plan, and the incumbent is scoped to the
// (champion, mode, archetype) it was planned for. Run with `node --test`;
// the gated suite runs it through tests/test_web_panels_node_suite.py.
//
// Every test imports a FRESH module instance (a distinct ?t= query), so the
// module-level caches never leak between tests. fetch is a fake whose calls
// stay pending until the test answers them. ASCII only.

import test from "node:test";
import assert from "node:assert";

let _n = 0;
async function fresh() {
  _n += 1;
  return import(`./build_order.js?t=${_n}`);
}

function installFetch() {
  const calls = [];
  globalThis.fetch = (url, init) => {
    let resolve;
    let reject;
    const p = new Promise((res, rej) => { resolve = res; reject = rej; });
    const call = { url, init, body: JSON.parse(init.body), resolve, reject };
    if (init && init.signal) {
      init.signal.addEventListener("abort", () => {
        const e = new Error("aborted");
        e.name = "AbortError";
        reject(e);
      });
    }
    calls.push(call);
    return p;
  };
  return calls;
}

function answer(call, json, ok = true) {
  call.resolve({ ok, json: async () => json });
}

const flush = () => new Promise((r) => setImmediate(r));

// Fake setTimeout + Date in every test: the module arms a 45 s abort timer
// per request, and a real one would hold the test process open.
function useClock(t) {
  t.mock.timers.enable({ apis: ["setTimeout", "Date"] });
}

function row(id, slot, extra = {}) {
  return { item_id: id, slot, item_name: "Item " + id, delta: 12.4, unit: "dps", gold: 3000, ...extra };
}

test("characterization: one fetch per key, body shape, cache + onLand", async (t) => {
  useClock(t);
  const calls = installFetch();
  const bo = await fresh();
  let landed = 0;
  bo.fetchBuildOrder("Ahri", "SR", "burst", () => { landed += 1; }, ["Zed", "Lux"]);
  bo.fetchBuildOrder("Ahri", "SR", "burst", () => { landed += 1; }, ["Lux", "Zed"]);
  assert.strictEqual(calls.length, 1, "inflight-gated: same key (enemy order ignored) fetches once");
  const c = calls[0];
  assert.strictEqual(c.url, "/api/build-order");
  assert.strictEqual(c.init.method, "POST");
  assert.deepStrictEqual(
    { ...c.body },
    { champion: "Ahri", mode: "SR", level: 13, items: [], slots: 7, archetype: "burst", enemies: ["Zed", "Lux"] });
  answer(c, { ok: true, order: [row("3020", 1), row("6655", 2)], unique_passive_safe: true });
  await flush();
  assert.strictEqual(landed, 1);
  const got = bo.getCachedBuildOrder("Ahri", "SR", "burst", ["Zed", "Lux"]);
  assert.ok(got && got.ok);
  assert.deepStrictEqual(got.order.map((o) => o.item_id), ["3020", "6655"]);
  assert.strictEqual(got.unique_passive_safe, true);
  bo.fetchBuildOrder("Ahri", "SR", "burst", null, ["Zed", "Lux"]);
  assert.strictEqual(calls.length, 1, "a cached key never refetches");
  assert.strictEqual(bo.getCachedBuildOrder("Ahri", "SR", "burst", ["Zed"]), null);
});

test("a hung request is aborted and the key released (no permanent inflight)", async (t) => {
  useClock(t);
  const calls = installFetch();
  const bo = await fresh();
  bo.fetchBuildOrder("Ahri", "SR", "", null, []);
  assert.strictEqual(calls.length, 1);
  assert.ok(calls[0].init.signal, "the request carries an abort signal");
  t.mock.timers.tick(bo.BO_FETCH_TIMEOUT_MS + 1);
  await flush();
  assert.strictEqual(calls[0].init.signal.aborted, true, "timed-out request is aborted");
  t.mock.timers.tick(bo.BO_FAIL_BACKOFF_MS + 1);
  bo.fetchBuildOrder("Ahri", "SR", "", null, []);
  assert.strictEqual(calls.length, 2, "the key is fetchable again after the timeout + backoff");
});

test("a failed reply backs off instead of re-firing on every render", async (t) => {
  useClock(t);
  const calls = installFetch();
  const bo = await fresh();
  bo.fetchBuildOrder("Ahri", "SR", "", null, []);
  answer(calls[0], { ok: false, error: "DS engine unavailable" }, false);
  await flush();
  bo.fetchBuildOrder("Ahri", "SR", "", null, []);
  bo.fetchBuildOrder("Ahri", "SR", "", null, []);
  assert.strictEqual(calls.length, 1, "no refetch inside the backoff window");
  t.mock.timers.tick(bo.BO_FAIL_BACKOFF_MS + 1);
  bo.fetchBuildOrder("Ahri", "SR", "", null, []);
  assert.strictEqual(calls.length, 2, "refetch once the backoff expires");
  // a network rejection backs off too
  calls[1].reject(new Error("net down"));
  await flush();
  bo.fetchBuildOrder("Ahri", "SR", "", null, []);
  assert.strictEqual(calls.length, 2);
  // another key is not blocked by this key's failure
  bo.fetchBuildOrder("Lux", "SR", "", null, []);
  assert.strictEqual(calls.length, 3);
});

test("a null / non-object order row is dropped before the cache, never cached raw", async (t) => {
  useClock(t);
  const calls = installFetch();
  const bo = await fresh();
  let landed = 0;
  bo.fetchBuildOrder("Ahri", "SR", "", () => { landed += 1; }, []);
  answer(calls[0], { ok: true, order: [null, row("3020", 1), "x", 7, [], row("6655", 2)] });
  await flush();
  assert.strictEqual(landed, 1, "onLand fires for the valid rows");
  const got = bo.getCachedBuildOrder("Ahri", "SR", "", []);
  assert.ok(got);
  assert.deepStrictEqual(got.order.map((o) => o.item_id), ["3020", "6655"]);
  for (const o of got.order) assert.strictEqual(typeof o, "object");
});

test("an order with no valid row is not cached (RM-1163 invariant kept) and backs off", async (t) => {
  useClock(t);
  const calls = installFetch();
  const bo = await fresh();
  let landed = 0;
  bo.fetchBuildOrder("Ahri", "SR", "", () => { landed += 1; }, []);
  answer(calls[0], { ok: true, order: [null, { item_id: "../x" }] });
  await flush();
  assert.strictEqual(landed, 0);
  assert.strictEqual(bo.getCachedBuildOrder("Ahri", "SR", "", []), null);
  bo.fetchBuildOrder("Ahri", "SR", "", null, []);
  assert.strictEqual(calls.length, 1);
  // a non-object reply / a truthy non-true ok is not a success either
  const calls2 = installFetch();
  const bo2 = await fresh();
  bo2.fetchBuildOrder("Ahri", "SR", "", () => { landed += 1; }, []);
  answer(calls2[0], { ok: "yes", order: [row("3020", 1)] });
  await flush();
  assert.strictEqual(bo2.getCachedBuildOrder("Ahri", "SR", "", []), null);
  assert.strictEqual(landed, 0);
});

test("row fields the consumer writes into HTML / an inline handler are normalized", async (t) => {
  useClock(t);
  const calls = installFetch();
  const bo = await fresh();
  bo.fetchBuildOrder("Ahri", "SR", "", null, []);
  answer(calls[0], {
    ok: true,
    order: [
      row('3020" onmouseover="x', 1),
      row("3020'+alert(1)+'", 2),
      row("", 3),
      row(0, 4),
      row(-5, 5),
      row(3.5, 6),
      row(6655, '<b>2</b>', { unit: '"><img src=x>', gold: Infinity, delta: NaN, item_name: { a: 1 } }),
      row("3089", 3, { gold: "1200", delta: "7", unit: "ehp" }),
      row("3157", 1e9, { gold: -40, delta: -3.2, unit: 5 }),
    ],
  });
  await flush();
  const got = bo.getCachedBuildOrder("Ahri", "SR", "", []);
  assert.ok(got);
  const ids = got.order.map((o) => o.item_id);
  assert.deepStrictEqual(ids, ["6655", "3089", "3157"], "only plain positive integer ids survive");
  const [a, b, c] = got.order;
  assert.strictEqual(a.slot, 1, "a non-integer slot falls back to the row position");
  assert.strictEqual(a.unit, "", "a hostile unit is blanked (consumer defaults to dps)");
  assert.strictEqual(a.gold, 0);
  assert.strictEqual(a.delta, 0);
  assert.strictEqual(a.item_name, "");
  assert.strictEqual(b.slot, 3);
  assert.strictEqual(b.gold, 0, "a string gold is not a number");
  assert.strictEqual(b.delta, 0);
  assert.strictEqual(b.unit, "ehp");
  assert.strictEqual(c.slot, 3, "an out-of-range slot falls back to the row position");
  assert.strictEqual(c.gold, 0, "negative gold reads 0");
  assert.strictEqual(c.delta, -3.2);
  assert.strictEqual(c.unit, "");
});

test("every unit the route emits survives normalization (hybrid is %)", async (t) => {
  useClock(t);
  const calls = installFetch();
  const bo = await fresh();
  // core/build_order.py _UNIT_SUFFIX values plus its "delta" / "boots" rows
  const units = ["dps", "ehp", "%", "adps", "burst", "hps", "delta"];
  bo.fetchBuildOrder("Ahri", "SR", "", null, []);
  answer(calls[0], { ok: true, order: units.map((u, i) => row(String(3001 + i), i + 1, { unit: u })) });
  await flush();
  assert.deepStrictEqual(bo.getCachedBuildOrder("Ahri", "SR", "", []).order.map((o) => o.unit), units);
  bo.fetchBuildOrder("Lux", "SR", "", null, []);
  answer(calls[1], { ok: true, order: [row("3001", 1, { unit: "boots" }), row("3002", 2, { unit: "%%" }),
    row("3003", 3, { unit: "a%" }), row("3004", 4, { unit: "dps/s" })] });
  await flush();
  assert.deepStrictEqual(bo.getCachedBuildOrder("Lux", "SR", "", []).order.map((o) => o.unit),
    ["boots", "", "", ""]);
});

test("the order is capped at BO_SLOTS rows",async (t) => {
  useClock(t);
  const calls = installFetch();
  const bo = await fresh();
  bo.fetchBuildOrder("Ahri", "SR", "", null, []);
  const order = [];
  for (let i = 1; i <= 40; i += 1) order.push(row(String(3000 + i), i));
  answer(calls[0], { ok: true, order });
  await flush();
  const got = bo.getCachedBuildOrder("Ahri", "SR", "", []);
  assert.strictEqual(got.order.length, bo.BO_SLOTS);
});

test("a stale (older-issued) reply never overwrites the incumbent of a newer one", async (t) => {
  useClock(t);
  const calls = installFetch();
  const bo = await fresh();
  bo.fetchBuildOrder("Ahri", "SR", "", null, ["Zed"]);
  bo.fetchBuildOrder("Ahri", "SR", "", null, ["Zed", "Lux"]);
  assert.strictEqual(calls.length, 2);
  answer(calls[1], { ok: true, order: [row("3020", 1), row("6655", 2)] });
  await flush();
  answer(calls[0], { ok: true, order: [row("3006", 1), row("3285", 2)] });
  await flush();
  // both replies are still cached under their own key
  assert.ok(bo.getCachedBuildOrder("Ahri", "SR", "", ["Zed"]));
  assert.ok(bo.getCachedBuildOrder("Ahri", "SR", "", ["Zed", "Lux"]));
  bo.fetchBuildOrder("Ahri", "SR", "", null, ["Zed", "Lux", "Ahri"]);
  assert.deepStrictEqual(calls[2].body.incumbent, ["3020", "6655"],
    "the newest-issued order is the incumbent, not the late stale one");
});

test("the incumbent is scoped to (champion, mode, archetype), not just the champion", async (t) => {
  useClock(t);
  const calls = installFetch();
  const bo = await fresh();
  bo.fetchBuildOrder("Ahri", "SR", "burst", null, []);
  answer(calls[0], { ok: true, order: [row("3020", 1), row("6655", 2)] });
  await flush();
  bo.fetchBuildOrder("Ahri", "SR", "burst", null, ["Zed"]);
  assert.deepStrictEqual(calls[1].body.incumbent, ["3020", "6655"], "same scope, new comp: echoed");
  bo.fetchBuildOrder("Ahri", "SR", "tank", null, []);
  assert.strictEqual(calls[2].body.incumbent, undefined, "another archetype: not echoed");
  bo.fetchBuildOrder("Ahri", "ARAM", "burst", null, []);
  assert.strictEqual(calls[3].body.incumbent, undefined, "another mode: not echoed");
  bo.fetchBuildOrder("Lux", "SR", "burst", null, []);
  assert.strictEqual(calls[4].body.incumbent, undefined, "another champion: not echoed");
  // the echoed array is a copy, never the module's own state
  calls[1].body.incumbent.push("9999");
  bo.fetchBuildOrder("Ahri", "SR", "burst", null, ["Lux"]);
  assert.deepStrictEqual(calls[5].body.incumbent, ["3020", "6655"]);
});

test("enemies: only non-empty strings are sent and keyed", async (t) => {
  useClock(t);
  const calls = installFetch();
  const bo = await fresh();
  bo.fetchBuildOrder("Ahri", "SR", "", null, [{}, 7, " ", null, "Zed", { toString: () => "Lux" }]);
  assert.deepStrictEqual(calls[0].body.enemies, ["Zed"]);
  answer(calls[0], { ok: true, order: [row("3020", 1)] });
  await flush();
  assert.ok(bo.getCachedBuildOrder("Ahri", "SR", "", ["Zed"]), "junk entries do not change the key");
  bo.fetchBuildOrder("Lux", "SR", "", null, "Zed");
  assert.strictEqual(calls[1].body.enemies, undefined, "a non-array enemies is no comp");
});

test("a separator inside a name never makes two keys collide", async (t) => {
  useClock(t);
  const calls = installFetch();
  const bo = await fresh();
  bo.fetchBuildOrder("A|B", "SR", "", null, ["X,Y"]);
  answer(calls[0], { ok: true, order: [row("3020", 1)] });
  await flush();
  assert.strictEqual(bo.getCachedBuildOrder("A", "B|SR", "", ["X,Y"]), null);
  assert.strictEqual(bo.getCachedBuildOrder("A|B", "SR", "", ["X", "Y"]), null);
  assert.ok(bo.getCachedBuildOrder("A|B", "SR", "", ["X,Y"]));
});

test("non-string champion / mode / archetype never fire a request",async (t) => {
  useClock(t);
  const calls = installFetch();
  const bo = await fresh();
  bo.fetchBuildOrder({ name: "Ahri" }, "SR", "", null, []);
  bo.fetchBuildOrder("Ahri", 1, "", null, []);
  bo.fetchBuildOrder("", "SR", "", null, []);
  bo.fetchBuildOrder("Ahri", "", "", null, []);
  assert.strictEqual(calls.length, 0);
  assert.strictEqual(bo.getCachedBuildOrder({ name: "Ahri" }, "SR", "", []), null);
  bo.fetchBuildOrder("Ahri", "SR", { k: "tank" }, null, []);
  assert.strictEqual(calls.length, 1);
  assert.strictEqual(calls[0].body.archetype, undefined, "a non-string archetype is no archetype");
});

test("the reply cache is bounded and evicts the oldest key first", async (t) => {
  useClock(t);
  const calls = installFetch();
  const bo = await fresh();
  const n = bo.BO_CACHE_MAX + 5;
  for (let i = 0; i < n; i += 1) {
    bo.fetchBuildOrder("Champ" + i, "SR", "", null, []);
    answer(calls[i], { ok: true, order: [row("3020", 1)] });
    await flush();
  }
  assert.strictEqual(bo.getCachedBuildOrder("Champ0", "SR", "", []), null, "oldest evicted");
  assert.strictEqual(bo.getCachedBuildOrder("Champ4", "SR", "", []), null);
  assert.ok(bo.getCachedBuildOrder("Champ5", "SR", "", []));
  assert.ok(bo.getCachedBuildOrder("Champ" + (n - 1), "SR", "", []));
  assert.strictEqual(bo._buildOrderCacheSize(), bo.BO_CACHE_MAX);
});

test("_resetBuildOrder clears caches, backoff and the incumbent", async (t) => {
  useClock(t);
  const calls = installFetch();
  const bo = await fresh();
  bo.fetchBuildOrder("Ahri", "SR", "", null, []);
  answer(calls[0], { ok: true, order: [row("3020", 1)] });
  await flush();
  bo.fetchBuildOrder("Lux", "SR", "", null, []);
  answer(calls[1], { ok: false }, false);
  await flush();
  bo._resetBuildOrder();
  assert.strictEqual(bo.getCachedBuildOrder("Ahri", "SR", "", []), null);
  bo.fetchBuildOrder("Lux", "SR", "", null, []);
  assert.strictEqual(calls.length, 3, "backoff cleared");
  bo.fetchBuildOrder("Ahri", "SR", "", null, ["Zed"]);
  assert.strictEqual(calls[3].body.incumbent, undefined, "incumbent cleared");
  // a request in flight across a reset is dropped when it lands, and does not
  // release the inflight gate of the same key fetched after the reset
  bo.fetchBuildOrder("Ashe", "SR", "", null, []);
  assert.strictEqual(calls.length, 5);
  bo._resetBuildOrder();
  bo.fetchBuildOrder("Ashe", "SR", "", null, []);
  assert.strictEqual(calls.length, 6);
  answer(calls[4], { ok: true, order: [row("3031", 1)] });
  await flush();
  assert.strictEqual(bo.getCachedBuildOrder("Ashe", "SR", "", []), null, "pre-reset reply dropped");
  bo.fetchBuildOrder("Ashe", "SR", "", null, []);
  assert.strictEqual(calls.length, 6, "the post-reset request still holds the key");
  answer(calls[5], { ok: true, order: [row("3046", 1)] });
  await flush();
  assert.deepStrictEqual(
    bo.getCachedBuildOrder("Ashe", "SR", "", []).order.map((o) => o.item_id), ["3046"]);
});

test("a reply that lands after the timeout is dropped (no AbortController)", async (t) => {
  useClock(t);
  const calls = installFetch();
  const saved = globalThis.AbortController;
  globalThis.AbortController = undefined;
  try {
    const bo = await fresh();
    let landed = 0;
    bo.fetchBuildOrder("Ahri", "SR", "", () => { landed += 1; }, []);
    assert.strictEqual(calls[0].init.signal, undefined);
    t.mock.timers.tick(bo.BO_FETCH_TIMEOUT_MS + 1);
    answer(calls[0], { ok: true, order: [row("3020", 1)] });
    await flush();
    assert.strictEqual(landed, 0);
    assert.strictEqual(bo.getCachedBuildOrder("Ahri", "SR", "", []), null);
  } finally {
    globalThis.AbortController = saved;
  }
});

test("a synchronous fetch throw releases the key into backoff", async (t) => {
  useClock(t);
  globalThis.fetch = () => { throw new TypeError("no fetch"); };
  const bo = await fresh();
  assert.doesNotThrow(() => bo.fetchBuildOrder("Ahri", "SR", "", null, []));
  const calls = installFetch();
  bo.fetchBuildOrder("Ahri", "SR", "", null, []);
  assert.strictEqual(calls.length, 0, "backing off");
  t.mock.timers.tick(bo.BO_FAIL_BACKOFF_MS + 1);
  bo.fetchBuildOrder("Ahri", "SR", "", null, []);
  assert.strictEqual(calls.length, 1);
});

// S144-U-945: a failed request tells its caller. Before, fail() only stamped
// the backoff, so the champ-select strip that asked was never re-rendered and
// read "computing..." for good after a refused, non-2xx, unusable or hung
// request. onFail fires once per failed request (never on success, never for
// a request dropped by _resetBuildOrder), and buildOrderFailed reads the
// key's last outcome for the renderer.
test("S144-U-945: onFail fires once per failure and buildOrderFailed reads it", async (t) => {
  useClock(t);
  const calls = installFetch();
  const bo = await fresh();
  let landed = 0;
  let failed = 0;
  const onLand = () => { landed += 1; };
  const onFail = () => { failed += 1; };
  assert.strictEqual(bo.buildOrderFailed("Ahri", "SR", "", []), false, "never asked");
  // a non-2xx reply
  bo.fetchBuildOrder("Ahri", "SR", "", onLand, [], onFail);
  assert.strictEqual(bo.buildOrderFailed("Ahri", "SR", "", []), false, "in flight");
  answer(calls[0], { ok: false }, false);
  await flush();
  assert.strictEqual(failed, 1);
  assert.strictEqual(landed, 0);
  assert.strictEqual(bo.buildOrderFailed("Ahri", "SR", "", []), true);
  // inside the backoff no request starts, and no second onFail fires
  bo.fetchBuildOrder("Ahri", "SR", "", onLand, [], onFail);
  assert.strictEqual(calls.length, 1);
  assert.strictEqual(failed, 1);
  // after the backoff a retry is in flight: not failed while it is out
  t.mock.timers.tick(bo.BO_FAIL_BACKOFF_MS + 1);
  bo.fetchBuildOrder("Ahri", "SR", "", onLand, [], onFail);
  assert.strictEqual(calls.length, 2);
  assert.strictEqual(bo.buildOrderFailed("Ahri", "SR", "", []), false);
  // a good answer clears it and never calls onFail
  answer(calls[1], { ok: true, order: [row("3020", 1)] });
  await flush();
  assert.strictEqual(landed, 1);
  assert.strictEqual(failed, 1);
  assert.strictEqual(bo.buildOrderFailed("Ahri", "SR", "", []), false);
  // a rejected fetch (connection refused)
  bo.fetchBuildOrder("Lux", "SR", "", onLand, [], onFail);
  calls[2].reject(new TypeError("Failed to fetch"));
  await flush();
  assert.strictEqual(failed, 2);
  assert.strictEqual(bo.buildOrderFailed("Lux", "SR", "", []), true);
  // an ok reply with no usable row
  bo.fetchBuildOrder("Zed", "SR", "", onLand, [], onFail);
  answer(calls[3], { ok: true, order: [] });
  await flush();
  assert.strictEqual(failed, 3);
  assert.strictEqual(bo.buildOrderFailed("Zed", "SR", "", []), true);
  // a hung request: onFail on the timeout, once, even after the abort lands
  bo.fetchBuildOrder("Ashe", "SR", "", onLand, [], onFail);
  t.mock.timers.tick(bo.BO_FETCH_TIMEOUT_MS + 1);
  await flush();
  assert.strictEqual(failed, 4);
  assert.strictEqual(bo.buildOrderFailed("Ashe", "SR", "", []), true);
  assert.strictEqual(landed, 1);
});

test("S144-U-945: a request dropped by _resetBuildOrder never calls onFail", async (t) => {
  useClock(t);
  const calls = installFetch();
  const bo = await fresh();
  let failed = 0;
  bo.fetchBuildOrder("Ahri", "SR", "", null, [], () => { failed += 1; });
  bo._resetBuildOrder();
  answer(calls[0], { ok: false }, false);
  await flush();
  assert.strictEqual(failed, 0);
  assert.strictEqual(bo.buildOrderFailed("Ahri", "SR", "", []), false);
});

test("S144-U-945: an onFail that throws still backs the key off", async (t) => {
  useClock(t);
  const calls = installFetch();
  const bo = await fresh();
  bo.fetchBuildOrder("Ahri", "SR", "", null, [], () => { throw new Error("boom"); });
  answer(calls[0], { ok: false }, false);
  await flush();
  assert.strictEqual(bo.buildOrderFailed("Ahri", "SR", "", []), true);
  bo.fetchBuildOrder("Ahri", "SR", "", null, []);
  assert.strictEqual(calls.length, 1, "backing off");
});
