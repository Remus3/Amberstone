// rc-gep/test/features.test.mjs
//
// The FEATURES list must EXCLUDE augments, and the TFT game-id allow-list must
// reject a non-TFT id. Run: node --test
//
// ASCII only.

import test from "node:test";
import assert from "node:assert/strict";

import {
  FEATURES,
  TFT_GAME_IDS,
  isTftGameId,
  INFO_MAP,
  assertFeaturesSafe,
} from "../src/features.js";

test("FEATURES excludes augments", () => {
  assert.equal(FEATURES.includes("augments"), false);
  // No feature name even mentions augment.
  for (const f of FEATURES) {
    assert.equal(f.toLowerCase().includes("augment"), false, f);
  }
});

test("FEATURES carries the expected coaching features", () => {
  for (const want of [
    "me",
    "board",
    "bench",
    "store",
    "carousel",
    "match_info",
    "end_game",
  ]) {
    assert.equal(FEATURES.includes(want), true, "missing " + want);
  }
});

// RM-2161 / 2a RULING A: the opponent roster is never subscribed, never mapped.
test("FEATURES drops roster; INFO_MAP holds no roster key (RM-2161)", () => {
  assert.equal(FEATURES.includes("roster"), false);
  for (const k of Object.keys(INFO_MAP)) {
    assert.equal(k.startsWith("roster."), false, k);
  }
  assert.equal("roster.player_status" in INFO_MAP, false);
});

test("FEATURES is trimmed to features that feed an INFO_MAP key (RM-2161)", () => {
  const fed = new Set(Object.keys(INFO_MAP).map((k) => k.split(".")[0]));
  for (const f of FEATURES) {
    assert.equal(fed.has(f), true, "FEATURES names an unconsumed feature: " + f);
  }
  // The opponent-bearing and secret-bearing features are not subscribed.
  for (const f of ["roster", "lobby_info", "lcu_info", "summoner_info"]) {
    assert.equal(FEATURES.includes(f), false, f);
  }
});

test("assertFeaturesSafe throws on roster and on augments (load-time guard)", () => {
  assert.throws(() => assertFeaturesSafe(["me", "roster"]), /roster/);
  assert.throws(() => assertFeaturesSafe(["me", "augments"]), /augments/);
  assert.doesNotThrow(() => assertFeaturesSafe(["me", "board"]));
});

test("TFT game-id allow-list accepts only the two documented TFT ids", () => {
  // RM-2166: Overwolf docs name 28164 = TFT and 28162 = TFT PBE (see features.js).
  assert.deepEqual([...TFT_GAME_IDS].sort((a, b) => a - b), [28162, 28164]);
  assert.equal(isTftGameId(28164), true);
  assert.equal(isTftGameId(28162), true);
  // string form still matches
  assert.equal(isTftGameId("28164"), true);
});

test("TFT allow-list rejects 21570, the undocumented Set 17 status-feed id (RM-2166)", () => {
  assert.equal(isTftGameId(21570), false);
  assert.equal(isTftGameId("21570"), false);
});

test("TFT allow-list rejects a non-TFT id (e.g. League 5426)", () => {
  assert.equal(isTftGameId(5426), false);
  assert.equal(isTftGameId(0), false);
  assert.equal(isTftGameId(null), false);
  assert.equal(isTftGameId(undefined), false);
});

test("INFO_MAP documents the keys RC consumes, with no augment key", () => {
  assert.equal(typeof INFO_MAP["me.gold"], "string");
  assert.equal(typeof INFO_MAP["board.board_pieces"], "string");
  assert.equal(typeof INFO_MAP["end_game.tft_end_game_stats"], "string");
  for (const k of Object.keys(INFO_MAP)) {
    assert.equal(k.toLowerCase().includes("augment"), false, k);
  }
});
