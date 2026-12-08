// rc-gep/test/scrub.test.mjs
//
// Hard unit tests for the scrub choke point. Run: node --test
//
// ASCII only.

import test from "node:test";
import assert from "node:assert/strict";

import { scrub, scrubInfoUpdate, isForwardableInfo, REDACTED, _internals } from "../src/scrub.js";
import { INFO_MAP } from "../src/features.js";

test("drops augment fields at any depth", () => {
  const ev = {
    feature: "me",
    augments: ["Thrill of the Hunt", "Cybernetic Uplink"],
    augment_select: { offered: ["a", "b"] },
    "augment-select": true,
    picked_augment: "x",
    god_roll: "y",
    data: {
      nested_augments: [{ augment: "deep" }],
      keep: 1,
    },
  };
  const out = scrub(ev);
  assert.equal("augments" in out, false);
  assert.equal("augment_select" in out, false);
  assert.equal("augment-select" in out, false);
  assert.equal("picked_augment" in out, false);
  assert.equal("god_roll" in out, false);
  assert.equal("nested_augments" in out.data, false);
  assert.equal(out.data.keep, 1);
  assert.equal(out.feature, "me");
});

test("redacts session secrets but keeps the key", () => {
  const ev = {
    token: "super-secret",
    jwt: "a.b.c",
    puuid: "abc-123",
    encryptionKey: "k",
    lcu: { auth_token: "t", port: 54321, pid: 9000 },
    password: "pw",
    normal: "visible",
  };
  const out = scrub(ev);
  assert.equal(out.token, REDACTED);
  assert.equal(out.jwt, REDACTED);
  assert.equal(out.puuid, REDACTED);
  assert.equal(out.encryptionKey, REDACTED);
  assert.equal(out.lcu.auth_token, REDACTED);
  assert.equal(out.lcu.port, REDACTED);
  assert.equal(out.lcu.pid, REDACTED);
  assert.equal(out.password, REDACTED);
  assert.equal(out.normal, "visible");
});

test("port matcher does not redact report/support/teleport", () => {
  assert.equal(_internals.isSecretKey("report"), false);
  assert.equal(_internals.isSecretKey("support"), false);
  assert.equal(_internals.isSecretKey("teleport"), false);
  assert.equal(_internals.isSecretKey("port"), true);
  assert.equal(_internals.isSecretKey("lcu_port"), true);
  assert.equal(_internals.isSecretKey("app_port"), true);
});

test("ANCHOR: an absent traits list stays ABSENT, never 0 or []", () => {
  const piece = { name: "TFT_Ahri", level: 2, item_1: 44 };
  const out = scrub({ board_pieces: [piece] });
  const p = out.board_pieces[0];
  assert.equal("traits" in p, false, "scrub must not invent a traits key");
  assert.equal(p.level, 2);
  assert.equal(p.item_1, 44);
  // item_2 / item_3 were absent -> must still be absent (not 0).
  assert.equal("item_2" in p, false);
  assert.equal("item_3" in p, false);
});

test("an empty array that WAS present is preserved as an empty array", () => {
  const out = scrub({ board_pieces: [], traits: [] });
  assert.deepEqual(out.board_pieces, []);
  assert.deepEqual(out.traits, []);
});

test("scrub is pure: input is not mutated", () => {
  const ev = { token: "x", augments: [1], keep: { a: 1 } };
  const copy = JSON.parse(JSON.stringify(ev));
  scrub(ev);
  assert.deepEqual(ev, copy, "scrub must not mutate its argument");
});

test("primitive and null inputs pass through without throwing", () => {
  assert.equal(scrub("hello"), "hello");
  assert.equal(scrub(42), 42);
  assert.equal(scrub(null), null);
  assert.equal(scrub(true), true);
});

test("nested zero/false values survive (not confused with absence)", () => {
  const out = scrub({ gold: 0, dead: false, health: 0 });
  assert.equal(out.gold, 0);
  assert.equal(out.dead, false);
  assert.equal(out.health, 0);
});

// RM-2161 / 2a RULING A: scrub is an info-key allowlist bound to INFO_MAP.
test("a roster.player_status update forwards nothing (RM-2161)", () => {
  const ev = {
    feature: "roster",
    key: "player_status",
    value: { name: "Someone", health: 55, level: 6, rank: "GOLD" },
  };
  assert.equal(isForwardableInfo(ev), false);
  assert.equal(scrubInfoUpdate(ev), null);
});

test("an unknown feature.key update forwards nothing (RM-2161)", () => {
  assert.equal(scrubInfoUpdate({ feature: "me", key: "opponent_health", value: 1 }), null);
  assert.equal(scrubInfoUpdate({ feature: "lobby_info", key: "players", value: [] }), null);
  assert.equal(scrubInfoUpdate({ feature: "weird", key: "gold", value: 1 }), null);
  // Shapes with no feature/key, or non-objects, never forward.
  assert.equal(scrubInfoUpdate({ gold: 30 }), null);
  assert.equal(scrubInfoUpdate({ feature: "me" }), null);
  assert.equal(scrubInfoUpdate({ key: "gold" }), null);
  assert.equal(scrubInfoUpdate(null), null);
  assert.equal(scrubInfoUpdate("me.gold"), null);
  assert.equal(scrubInfoUpdate(["me", "gold"]), null);
  // Inherited Object.prototype names are not INFO_MAP keys.
  assert.equal(scrubInfoUpdate({ feature: "constructor", key: "prototype" }), null);
  assert.equal(scrubInfoUpdate({ feature: "__proto__", key: "x" }), null);
});

test("every INFO_MAP key still forwards, scrubbed (RM-2161)", () => {
  for (const mapKey of Object.keys(INFO_MAP)) {
    const [feature, key] = mapKey.split(".");
    const ev = { gameId: 21570, feature, key, value: { gold: 0 }, token: "t", augments: [1] };
    assert.equal(isForwardableInfo(ev), true, mapKey);
    const out = scrubInfoUpdate(ev);
    assert.notEqual(out, null, mapKey);
    assert.equal(out.feature, feature);
    assert.equal(out.key, key);
    assert.deepEqual(out.value, { gold: 0 });
    assert.equal(out.token, REDACTED);
    assert.equal("augments" in out, false);
  }
});
