// web/js/lib/dedup_fetch.test.mjs
//
// In-flight fetch dedup (item 186) - behaviour tests. Run with `node --test`;
// gated in pytest by tests/test_dedup_fetch_node_suite.py.
//
// Lane 8 true-audit (S144-T-843..846). Before this audit the only tests were
// source greps (tests/test_loadout_list_dedup.py), and the coalescing path had
// never worked: the FIRST caller received the master Response and read it, so
// every coalesced caller's resp.clone() threw "Body has already been consumed"
// - champ_select's user-variant list and rune-page model cached [] for the
// page lifetime whenever item_build fetched the same (champion, mode) first.
//
// global fetch is replaced per test with a counting stub that returns a real
// Response, so clone / bodyUsed semantics are Node's (undici) real ones.

import test from "node:test";
import assert from "node:assert";

import {
  dedupFetch,
  _dedupInflightSize,
  _dedupInflightClear,
} from "./dedup_fetch.js";

const _realFetch = globalThis.fetch;

function _sleep(ms) {
  return new Promise((r) => setTimeout(r, ms));
}

// Install a stub fetch. Each call gets a distinct body {n} so a test can tell
// which network call a caller's response came from.
function _stub({ delayMs = 5, fail = false } = {}) {
  const calls = [];
  globalThis.fetch = async (url, init) => {
    calls.push({ url, init });
    const n = calls.length;
    await _sleep(delayMs);
    if (fail) throw new TypeError("network down " + n);
    return new Response(JSON.stringify({ n }), {
      status: 200,
      headers: { "Content-Type": "application/json" },
    });
  };
  return calls;
}

test.beforeEach(() => {
  _dedupInflightClear();
});

test.afterEach(() => {
  globalThis.fetch = _realFetch;
  _dedupInflightClear();
});

// ---- S144-T-843: every caller can read its own body ----------------------

test("two concurrent identical GETs share one fetch and BOTH read the body", async () => {
  const calls = _stub();
  const a = dedupFetch("/api/decisions").then((r) => r.json());
  const b = dedupFetch("/api/decisions").then((r) => r.json());
  const [ra, rb] = await Promise.all([a, b]);
  assert.deepStrictEqual(ra, { n: 1 });
  assert.deepStrictEqual(rb, { n: 1 });
  assert.strictEqual(calls.length, 1);
});

test("the item_build + champ_select POST pair both read the loadout body", async () => {
  const calls = _stub();
  const init = () => ({
    method: "POST", cache: "no-store",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ champion: "Ahri", mode: "aram" }),
  });
  const a = dedupFetch("/api/loadout/list", init()).then((r) => r.json());
  const b = dedupFetch("/api/loadout/list", init()).then((r) => r.json());
  const c = dedupFetch("/api/loadout/list", init()).then((r) => r.text());
  const [ra, rb, rc] = await Promise.all([a, b, c]);
  assert.deepStrictEqual(ra, { n: 1 });
  assert.deepStrictEqual(rb, { n: 1 });
  assert.strictEqual(rc, JSON.stringify({ n: 1 }));
  assert.strictEqual(calls.length, 1);
});

test("a caller inside the post-settle grace TTL coalesces and reads the body", async () => {
  const calls = _stub({ delayMs: 1 });
  const first = await dedupFetch("/x", { dedupTtlMs: 200 });
  assert.deepStrictEqual(await first.json(), { n: 1 });
  // The first caller has consumed its body; a late caller in the TTL window
  // must still get a readable response, not a clone of a used body.
  const late = await dedupFetch("/x", { dedupTtlMs: 200 });
  assert.deepStrictEqual(await late.json(), { n: 1 });
  assert.strictEqual(calls.length, 1);
});

test("each caller gets its own Response object", async () => {
  _stub();
  const [a, b] = await Promise.all([dedupFetch("/x"), dedupFetch("/x")]);
  assert.notStrictEqual(a, b);
  assert.strictEqual(a.bodyUsed, false);
  assert.strictEqual(b.bodyUsed, false);
});

// ---- characterization: keying, eviction, errors --------------------------

test("distinct URLs, methods and bodies are distinct keys", async () => {
  const calls = _stub();
  await Promise.all([
    dedupFetch("/x"),
    dedupFetch("/x?a=1"),
    dedupFetch("/x", { method: "POST", body: "1" }),
    dedupFetch("/x", { method: "POST", body: "2" }),
  ]);
  assert.strictEqual(calls.length, 4);
});

test("method case is normalised: get and GET coalesce", async () => {
  const calls = _stub();
  await Promise.all([dedupFetch("/x", { method: "get" }), dedupFetch("/x")]);
  assert.strictEqual(calls.length, 1);
});

test("the entry is evicted after the TTL, so a later call refetches", async () => {
  const calls = _stub({ delayMs: 1 });
  await dedupFetch("/x", { dedupTtlMs: 5 });
  await _sleep(30);
  assert.strictEqual(_dedupInflightSize(), 0);
  await dedupFetch("/x", { dedupTtlMs: 5 });
  assert.strictEqual(calls.length, 2);
});

test("a rejection reaches every waiter and evicts at once", async () => {
  const calls = _stub({ fail: true });
  const a = dedupFetch("/x");
  const b = dedupFetch("/x");
  await assert.rejects(a, /network down 1/);
  await assert.rejects(b, /network down 1/);
  assert.strictEqual(_dedupInflightSize(), 0);
  _stub();
  const r = await dedupFetch("/x");
  assert.deepStrictEqual(await r.json(), { n: 1 });
  assert.strictEqual(calls.length, 1);
});

test("dedupTtlMs is stripped before the real fetch sees init", async () => {
  const calls = _stub();
  const init = { method: "GET", dedupTtlMs: 50 };
  await dedupFetch("/x", init);
  assert.ok(!("dedupTtlMs" in calls[0].init));
  assert.strictEqual(init.dedupTtlMs, 50, "caller's init object was mutated");
});

test("a non-string body bypasses dedup", async () => {
  const calls = _stub();
  const body = new Uint8Array([1, 2]);
  await Promise.all([
    dedupFetch("/x", { method: "POST", body }),
    dedupFetch("/x", { method: "POST", body }),
  ]);
  assert.strictEqual(calls.length, 2);
  assert.strictEqual(_dedupInflightSize(), 0);
});

// ---- S144-T-844: a non-string resource never collides --------------------

test("two different Request objects are never coalesced into one response", async () => {
  const calls = _stub();
  const a = dedupFetch(new Request("http://127.0.0.1/a"));
  const b = dedupFetch(new Request("http://127.0.0.1/b"));
  await Promise.all([a, b]);
  assert.strictEqual(calls.length, 2, "a Request object keyed as [object Request]");
});

test("a URL object keys by its href", async () => {
  const calls = _stub();
  await Promise.all([
    dedupFetch(new URL("http://127.0.0.1/a")),
    dedupFetch("http://127.0.0.1/a"),
    dedupFetch(new URL("http://127.0.0.1/b")),
  ]);
  assert.strictEqual(calls.length, 2);
});

test("a non-string method passes through to fetch instead of throwing synchronously", async () => {
  const calls = _stub();
  let p;
  assert.doesNotThrow(() => { p = dedupFetch("/x", { method: 7 }); });
  await p.catch(() => {});
  assert.strictEqual(calls.length, 1, "fetch never saw the call");
  assert.strictEqual(calls[0].init.method, 7);
  assert.strictEqual(_dedupInflightSize(), 0);
});

// ---- S144-T-845: abort signals and headers stay per caller ---------------

test("a call carrying an AbortSignal is never coalesced", async () => {
  const calls = _stub();
  const ac = new AbortController();
  await Promise.all([
    dedupFetch("/x", { signal: ac.signal }),
    dedupFetch("/x"),
    dedupFetch("/x", { signal: new AbortController().signal }),
  ]);
  assert.strictEqual(calls.length, 3);
});

test("different request headers are different keys", async () => {
  const calls = _stub();
  await Promise.all([
    dedupFetch("/x", { headers: { Accept: "application/json" } }),
    dedupFetch("/x", { headers: { Accept: "text/plain" } }),
  ]);
  assert.strictEqual(calls.length, 2);
});

test("equal headers in any spelling coalesce", async () => {
  const calls = _stub();
  await Promise.all([
    dedupFetch("/x", { headers: { "Content-Type": "a", "X-B": "1" } }),
    dedupFetch("/x", { headers: { "x-b": "1", "content-type": "a" } }),
    dedupFetch("/x", { headers: new Headers({ "Content-Type": "a", "X-B": "1" }) }),
    dedupFetch("/x", { headers: [["X-B", "1"], ["Content-Type", "a"]] }),
  ]);
  assert.strictEqual(calls.length, 1);
});

test("headers given as a Map (or other non-plain iterable) bypass dedup", async () => {
  const calls = _stub();
  const h = new Map([["X-A", "1"]]);
  await Promise.all([
    dedupFetch("/x", { headers: h }),
    dedupFetch("/x"),
    dedupFetch("/x", { headers: h }),
  ]);
  assert.strictEqual(calls.length, 3, "a Map header set keyed like no headers");
  assert.strictEqual(_dedupInflightSize(), 1);
});

// ---- S144-T-846: the TTL is bounded ---------------------------------------

test("a negative, NaN or non-finite dedupTtlMs falls back to the default", async () => {
  const { _dedupTtlFor } = await import("./dedup_fetch.js");
  for (const bad of [-5, NaN, Infinity, -Infinity, "500", null]) {
    assert.strictEqual(_dedupTtlFor({ dedupTtlMs: bad }), 100, "ttl " + bad);
  }
  for (const bad of [-5, NaN, Infinity, -Infinity]) {
    _dedupInflightClear();
    const calls = _stub({ delayMs: 1 });
    await dedupFetch("/x", { dedupTtlMs: bad });
    // Default grace (100 ms): an immediate second call still coalesces.
    await dedupFetch("/x", { dedupTtlMs: bad });
    assert.strictEqual(calls.length, 1, "ttl " + bad);
  }
});

test("a huge dedupTtlMs is capped, so the entry cannot live for days", async () => {
  // setTimeout overflows past 2^31-1 ms and fires at once; the cap keeps the
  // grace window a short coalescing window, never a long-lived cache.
  const { DEDUP_MAX_TTL_MS, _dedupTtlFor } = await import("./dedup_fetch.js");
  assert.ok(Number.isFinite(DEDUP_MAX_TTL_MS) && DEDUP_MAX_TTL_MS <= 60000);
  assert.strictEqual(_dedupTtlFor({ dedupTtlMs: 1e12 }), DEDUP_MAX_TTL_MS);
  assert.strictEqual(_dedupTtlFor({ dedupTtlMs: 250 }), 250);
  assert.strictEqual(_dedupTtlFor({ dedupTtlMs: 0 }), 0);
  assert.strictEqual(_dedupTtlFor(undefined), 100);
});

// ---- S144-U-632: a hung request is not joined forever ----------------------

// A fetch stub whose first `hangFirst` calls never settle; later calls answer.
function _hangStub(hangFirst) {
  const calls = [];
  globalThis.fetch = (url, init) => {
    calls.push({ url, init });
    const n = calls.length;
    if (n <= hangFirst) return new Promise(() => {});
    return Promise.resolve(new Response(JSON.stringify({ n }), {
      status: 200,
      headers: { "Content-Type": "application/json" },
    }));
  };
  return calls;
}

test("a pending request younger than DEDUP_MAX_JOIN_MS is still joined", async (t) => {
  const { DEDUP_MAX_JOIN_MS } = await import("./dedup_fetch.js");
  let now = 1_000_000;
  t.mock.method(Date, "now", () => now);
  const calls = _hangStub(1);
  dedupFetch("/api/loadout/list", { method: "POST", body: "{}" });
  now += DEDUP_MAX_JOIN_MS - 1;
  dedupFetch("/api/loadout/list", { method: "POST", body: "{}" });
  assert.strictEqual(calls.length, 1);
});

test("a request pending DEDUP_MAX_JOIN_MS is not joined: the next caller reaches the network", async (t) => {
  const { DEDUP_MAX_JOIN_MS } = await import("./dedup_fetch.js");
  assert.ok(DEDUP_MAX_JOIN_MS > 0 && DEDUP_MAX_JOIN_MS <= 8000,
    "below item_build's 8 s list timeout, so its retry is a fresh request");
  let now = 1_000_000;
  t.mock.method(Date, "now", () => now);
  const calls = _hangStub(1);
  dedupFetch("/api/loadout/list", { method: "POST", body: "{}" });
  now += DEDUP_MAX_JOIN_MS;
  const fresh = await dedupFetch("/api/loadout/list", { method: "POST", body: "{}" })
    .then((r) => r.json());
  assert.strictEqual(calls.length, 2);
  assert.deepStrictEqual(fresh, { n: 2 });
  // The fresh request owns the key: an immediate caller joins it, not the hang.
  const joined = await dedupFetch("/api/loadout/list", { method: "POST", body: "{}" })
    .then((r) => r.json());
  assert.strictEqual(calls.length, 2);
  assert.deepStrictEqual(joined, { n: 2 });
});

test("a superseded request's late answer never evicts the newer entry", async (t) => {
  const { DEDUP_MAX_JOIN_MS } = await import("./dedup_fetch.js");
  let now = 1_000_000;
  t.mock.method(Date, "now", () => now);
  let release = null;
  const calls = [];
  globalThis.fetch = () => {
    calls.push(1);
    if (calls.length === 1) {
      return new Promise((_, rej) => { release = () => rej(new TypeError("late")); });
    }
    return new Promise(() => {});  // the newer request is still pending
  };
  const old = dedupFetch("/x").catch((e) => e.message);
  now += DEDUP_MAX_JOIN_MS;
  dedupFetch("/x");
  assert.strictEqual(calls.length, 2);
  release();
  assert.strictEqual(await old, "late");
  assert.strictEqual(_dedupInflightSize(), 1);
  now += 1;
  dedupFetch("/x");
  assert.strictEqual(calls.length, 2, "the newer pending entry is still joined");
});

test("a settled answer inside its grace TTL is joined whatever its age", async (t) => {
  const { DEDUP_MAX_JOIN_MS } = await import("./dedup_fetch.js");
  let now = 1_000_000;
  t.mock.method(Date, "now", () => now);
  const calls = _hangStub(0);
  await dedupFetch("/x", { dedupTtlMs: 10000 });
  now += DEDUP_MAX_JOIN_MS + 1;
  await dedupFetch("/x", { dedupTtlMs: 10000 });
  assert.strictEqual(calls.length, 1);
});
