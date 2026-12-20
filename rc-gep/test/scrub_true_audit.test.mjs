// rc-gep/test/scrub_true_audit.test.mjs
//
// True-audit pass on rc-gep/src/scrub.js (S144-T-2782..2785). Run: node --test
//
// ASCII only.

import test from "node:test";
import assert from "node:assert/strict";

import { scrub, scrubInfoUpdate, isForwardableInfo, REDACTED, MAX_DEPTH } from "../src/scrub.js";

// Synthetic values only (RM-906): no real puuid, token or game id.
const FAKE_PUUID = "synthetic-puuid-0000";
const FAKE_TOKEN = "synthetic-token-1111";

// ---------------------------------------------------------------------------
// S144-T-2782: classic GEP delivers an info value as a JSON STRING
// (features.js "Values arrive as JSON strings in classic GEP"). A string used
// to pass through untouched, so augment keys and secrets inside it left the
// companion verbatim.
// ---------------------------------------------------------------------------

test("T-2782: a JSON-string info value is scrubbed (augments dropped, secrets redacted)", () => {
  const value = JSON.stringify({
    placement: 3,
    augments: ["Thrill of the Hunt"],
    puuid: FAKE_PUUID,
    nested: { god_roll: 1, access_token: FAKE_TOKEN, keep: [0, false] },
  });
  const out = scrubInfoUpdate({ feature: "end_game", key: "tft_end_game_stats", value });
  assert.notEqual(out, null);
  assert.equal(typeof out.value, "string", "value stays a string for the RC normaliser");
  assert.equal(out.value.includes(FAKE_PUUID), false);
  assert.equal(out.value.includes(FAKE_TOKEN), false);
  assert.equal(/augment/i.test(out.value), false);
  assert.equal(out.value.includes("god_roll"), false);
  assert.deepEqual(JSON.parse(out.value), {
    placement: 3,
    puuid: REDACTED,
    nested: { access_token: REDACTED, keep: [0, false] },
  });
});

test("T-2782: a JSON array string is scrubbed, a JSON string inside it too", () => {
  const inner = JSON.stringify({ puuid: FAKE_PUUID, name: "TFT_Unit" });
  const value = JSON.stringify([{ name: "a", augment: "x" }, inner]);
  const out = scrub({ value });
  const parsed = JSON.parse(out.value);
  assert.deepEqual(parsed[0], { name: "a" });
  assert.deepEqual(JSON.parse(parsed[1]), { puuid: REDACTED, name: "TFT_Unit" });
});

test("T-2782: a plain or non-JSON string is unchanged (byte for byte)", () => {
  for (const s of ["", "TFT13_Jinx", "2-1", "{not json", "[1, 2", "  plain  ", "123", "\"q\"", "true", "null"]) {
    assert.equal(scrub({ v: s }).v, s, JSON.stringify(s));
  }
});

test("T-2782: a clean JSON string with nothing to scrub is unchanged byte for byte", () => {
  const value = "{ \"gold\" : 12,\n \"slots\": [1,2] }";
  assert.equal(scrub({ value }).value, value);
});

// ---------------------------------------------------------------------------
// S144-T-2783: an own "__proto__" key (JSON.parse makes one) was copied with
// `out[key] = ...`, which sets the PROTOTYPE of the fresh copy instead of an
// own property: the copy inherited fields and the key vanished.
// ---------------------------------------------------------------------------

test("T-2783: an own __proto__ key stays an own key and never becomes the prototype", () => {
  const ev = JSON.parse("{\"feature\":\"me\",\"__proto__\":{\"puuid\":\"" + FAKE_PUUID + "\",\"gold\":9}}");
  const out = scrub(ev);
  assert.equal(Object.getPrototypeOf(out), Object.prototype);
  assert.equal(out.gold, undefined, "no inherited field");
  assert.equal(Object.prototype.hasOwnProperty.call(out, "__proto__"), true);
  const own = Object.getOwnPropertyDescriptor(out, "__proto__").value;
  assert.deepEqual({ ...own }, { puuid: REDACTED, gold: 9 });
  assert.equal(JSON.stringify(out).includes(FAKE_PUUID), false);
});

test("T-2783: a primitive __proto__ value is kept as an own key", () => {
  const ev = JSON.parse("{\"__proto__\":5,\"a\":1}");
  const out = scrub(ev);
  assert.equal(Object.getOwnPropertyDescriptor(out, "__proto__").value, 5);
  assert.equal(out.a, 1);
});

// ---------------------------------------------------------------------------
// S144-T-2784: scrub recursed without a cycle or depth guard, so a cyclic or
// pathologically deep payload threw RangeError out of the GEP handler. The
// choke point now FAILS CLOSED: such a subtree is replaced by REDACTED and
// scrub never throws.
// ---------------------------------------------------------------------------

test("T-2784: a cyclic object does not throw and the cycle is cut to REDACTED", () => {
  const ev = { feature: "me", value: { gold: 1 } };
  ev.value.self = ev;
  let out;
  assert.doesNotThrow(() => {
    out = scrub(ev);
  });
  assert.equal(out.value.gold, 1);
  assert.equal(out.value.self, REDACTED);
});

test("T-2784: a cyclic array does not throw", () => {
  const arr = [1];
  arr.push(arr);
  const out = scrub({ a: arr });
  assert.deepEqual(out.a, [1, REDACTED]);
});

test("T-2784: a shared (non-cyclic) subtree is copied twice, not cut", () => {
  const shared = { n: 1 };
  const out = scrub({ a: shared, b: shared });
  assert.deepEqual(out, { a: { n: 1 }, b: { n: 1 } });
});

test("T-2784: nesting past MAX_DEPTH fails closed instead of throwing", () => {
  assert.equal(typeof MAX_DEPTH, "number");
  let deep = { puuid: FAKE_PUUID };
  for (let i = 0; i < 20000; i++) deep = { d: deep };
  let out;
  assert.doesNotThrow(() => {
    out = scrub(deep);
  });
  assert.equal(JSON.stringify(out).includes(FAKE_PUUID), false);
  assert.equal(JSON.stringify(out).includes(REDACTED), true);
});

test("T-2784: a deeply nested JSON string fails closed instead of throwing", () => {
  const value = "[".repeat(20000) + JSON.stringify({ puuid: FAKE_PUUID }) + "]".repeat(20000);
  let out;
  assert.doesNotThrow(() => {
    out = scrub({ value });
  });
  assert.equal(String(out.value).includes(FAKE_PUUID), false);
});

test("T-2784: nesting exactly at MAX_DEPTH is kept intact", () => {
  let deep = 7;
  for (let i = 0; i < MAX_DEPTH; i++) deep = { d: deep };
  const out = scrub(deep);
  let cur = out;
  for (let i = 0; i < MAX_DEPTH; i++) cur = cur.d;
  assert.equal(cur, 7);
});

test("T-2784: a JSON parse failure other than SyntaxError fails closed to REDACTED", () => {
  const realParse = JSON.parse;
  JSON.parse = () => {
    throw new RangeError("Maximum call stack size exceeded");
  };
  let out;
  try {
    out = scrub({ value: "{\"puuid\":\"" + FAKE_PUUID + "\"}" });
  } finally {
    JSON.parse = realParse;
  }
  assert.equal(out.value, REDACTED);
});

test("T-2784: a JSON string sitting at MAX_DEPTH is cut to the bare REDACTED sentinel", () => {
  let deep = "{\"puuid\":\"" + FAKE_PUUID + "\"}";
  for (let i = 0; i < MAX_DEPTH; i++) deep = { d: deep };
  let cur = scrub(deep);
  for (let i = 0; i < MAX_DEPTH; i++) cur = cur.d;
  assert.equal(cur, REDACTED);
});

test("T-2784: a throwing getter is cut to REDACTED, its siblings are kept", () => {
  const ev = { a: 1 };
  Object.defineProperty(ev, "boom", {
    enumerable: true,
    get() {
      throw new Error("getter " + FAKE_TOKEN);
    },
  });
  let out;
  assert.doesNotThrow(() => {
    out = scrub(ev);
  });
  assert.deepEqual({ ...out }, { a: 1, boom: REDACTED });
});

test("T-2784: a Proxy whose ownKeys or get trap throws fails closed, never throws", () => {
  const badKeys = new Proxy({}, { ownKeys() { throw new Error("ownKeys"); } });
  const badArr = new Proxy([1, 2], { get(t, k) { if (k === "map") throw new Error("get"); return t[k]; } });
  let out;
  assert.doesNotThrow(() => {
    out = scrub({ keep: 1, x: badKeys, y: badArr });
  });
  assert.deepEqual({ ...out }, { keep: 1, x: REDACTED, y: REDACTED });
});

// ---------------------------------------------------------------------------
// S144-T-2785: isForwardableInfo / scrubInfoUpdate read event.feature and
// event.key outside any guard and read them twice (check, then copy).
// ---------------------------------------------------------------------------

test("T-2785: an unreadable info update forwards nothing and never throws", () => {
  const { proxy, revoke } = Proxy.revocable({ feature: "me", key: "gold" }, {});
  revoke();
  const throwingFeature = {
    get feature() {
      throw new Error("feature");
    },
    key: "gold",
  };
  const trapProxy = new Proxy({ feature: "me", key: "gold" }, {
    ownKeys() {
      throw new Error("ownKeys");
    },
  });
  for (const ev of [proxy, throwingFeature, trapProxy]) {
    assert.doesNotThrow(() => isForwardableInfo(ev));
    let out;
    assert.doesNotThrow(() => {
      out = scrubInfoUpdate(ev);
    });
    assert.equal(out, null);
  }
  assert.equal(isForwardableInfo(proxy), false);
  assert.equal(isForwardableInfo(throwingFeature), false);
});

test("T-2785: feature and key are read once - a flip-flopping getter cannot smuggle a roster update", () => {
  let reads = 0;
  const ev = {
    get feature() {
      reads += 1;
      return reads === 1 ? "me" : "roster";
    },
    key: "gold",
    value: 5,
  };
  const out = scrubInfoUpdate(ev);
  assert.notEqual(out, null);
  assert.equal(out.feature, "me");
  assert.equal(out.key, "gold");
  assert.equal(out.value, 5);
});
