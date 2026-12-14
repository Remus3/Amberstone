// web/js/panels/active_match_live_sub.test.mjs
//
// S144-U-832: the Active Match #am-sub line while a game is live names the
// mode, the champion and the clock, never the raw LCU enum. Before,
// renderActiveMatch printed `${MODE} - ${champ} - ${time} - phase ${phase}`,
// so every live line ended "- phase InProgress", and a missing champion or
// clock left a bare "-" segment. Run with `node --test`.

import test from "node:test";
import assert from "node:assert";

import { amLiveSubLine, amLiveFallbackModel } from "./active_match.js";

test("mode, champion and clock read as words", () => {
  assert.strictEqual(amLiveSubLine("sr", "Jinx", "31:20"), "SR - Jinx - 31:20");
  assert.strictEqual(amLiveSubLine("aram", "Ziggs", "9:47"), "ARAM - Ziggs - 9:47");
  assert.strictEqual(amLiveSubLine("arena", "Vayne", "18:27"), "ARENA - Vayne - 18:27");
});

test("without a clock the line says the game is in progress", () => {
  assert.strictEqual(amLiveSubLine("arena", "Vayne", "-"), "ARENA - Vayne - Game in progress");
  assert.strictEqual(amLiveSubLine("sr", "Jinx", ""), "SR - Jinx - Game in progress");
  assert.strictEqual(amLiveSubLine("sr", "Jinx", undefined), "SR - Jinx - Game in progress");
});

test("a missing champion adds no segment", () => {
  assert.strictEqual(amLiveSubLine("sr", undefined, "12:00"), "SR - 12:00");
  assert.strictEqual(amLiveSubLine("sr", "-", "12:00"), "SR - 12:00");
  assert.strictEqual(amLiveSubLine("sr", "  ", "-"), "SR - Game in progress");
});

test("a missing mode reads GAME, never a bare dash", () => {
  assert.strictEqual(amLiveSubLine("-", "Jinx", "1:00"), "GAME - Jinx - 1:00");
  assert.strictEqual(amLiveSubLine(null, null, null), "GAME - Game in progress");
});

test("no input leaks the enum, the word phase or a bare dash segment", () => {
  const odd = [null, undefined, "", "-", 0, 12, {}, [], "toString", "__proto__"];
  for (const m of odd) for (const c of odd) for (const t of odd) {
    const s = amLiveSubLine(m, c, t);
    assert.strictEqual(typeof s, "string");
    assert.ok(!/phase|InProgress/i.test(s), s);
    assert.ok(!s.split(" - ").some((seg) => seg.trim() === "-" || seg.trim() === ""), s);
  }
});

test("the TFT no-feed line drops the enum too", () => {
  const none = amLiveFallbackModel("tft", "InProgress", {});
  assert.strictEqual(none.sub, "TFT - Game in progress - live data unavailable");
  const stage = amLiveFallbackModel("tft", "InProgress", { stage_round: "4-2", level: 8 });
  assert.strictEqual(stage.sub, "TFT - stage 4-2");
  const hpOnly = amLiveFallbackModel("tft", "InProgress", { hp: 70 });
  assert.strictEqual(hpOnly.sub, "TFT - Game in progress");
  const other = amLiveFallbackModel("client", "InProgress", {});
  assert.ok(!/InProgress/.test(other.sub), other.sub);
});
