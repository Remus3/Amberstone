// rc-gep/test/features.test.mjs
//
// The FEATURES list must EXCLUDE augments, and the TFT game-id allow-list must
// reject a non-TFT id. Run: node --test
//
// ASCII only.

import test from "node:test";
import assert from "node:assert/strict";

import { FEATURES, TFT_GAME_IDS, isTftGameId, INFO_MAP } from "../src/features.js";

test("FEATURES excludes augments", () => {
  assert.equal(FEATURES.includes("augments"), false);
  // No feature name even mentions augment.
  for (const f of FEATURES) {
    assert.equal(f.toLowerCase().includes("augment"), false, f);
  }
});

test("FEATURES carries the expected coaching features", () => {
  for (const want of [
    "game_flow",
    "me",
    "board",
    "bench",
    "store",
    "roster",
    "match_info",
    "end_game",
  ]) {
    assert.equal(FEATURES.includes(want), true, "missing " + want);
  }
});

test("TFT game-id allow-list accepts only the three TFT ids", () => {
  assert.deepEqual([...TFT_GAME_IDS].sort((a, b) => a - b), [21570, 28162, 28164]);
  assert.equal(isTftGameId(21570), true);
  assert.equal(isTftGameId(28164), true);
  assert.equal(isTftGameId(28162), true);
  // string form still matches
  assert.equal(isTftGameId("21570"), true);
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
