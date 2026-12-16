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

// S144-U-892: RC folds ARAM Mayhem (Live Client gameMode KIWI) into its ARAM
// mode; the feed's gameMode names the game on the live line.
test("a Mayhem game (gameMode KIWI) reads ARAM MAYHEM", () => {
  assert.strictEqual(amLiveSubLine("aram", "Ziggs", "9:47", "KIWI"), "ARAM MAYHEM - Ziggs - 9:47");
  assert.strictEqual(amLiveSubLine("ARAM", "Ziggs", "9:47", " kiwi "), "ARAM MAYHEM - Ziggs - 9:47");
  assert.strictEqual(amLiveSubLine("aram", "Ziggs", "-", "KIWI"), "ARAM MAYHEM - Ziggs - Game in progress");
});

test("a plain ARAM game, or no gameMode, keeps ARAM", () => {
  for (const gm of ["ARAM", "", "-", null, undefined, 7, {}, "toString", "__proto__"]) {
    assert.strictEqual(amLiveSubLine("aram", "Ziggs", "9:47", gm), "ARAM - Ziggs - 9:47", String(gm));
  }
});

test("gameMode never renames a mode RC did not fold, and never fills a missing mode", () => {
  assert.strictEqual(amLiveSubLine("sr", "Jinx", "18:42", "KIWI"), "SR - Jinx - 18:42");
  assert.strictEqual(amLiveSubLine("arena", "Vayne", "18:27", "CHERRY"), "ARENA - Vayne - 18:27");
  assert.strictEqual(amLiveSubLine("aram", "Ziggs", "9:47", "URF"), "ARAM - Ziggs - 9:47");
  assert.strictEqual(amLiveSubLine("brawl", "Smolder", "11:00", "KIWI"), "BRAWL - Smolder - 11:00");
  assert.strictEqual(amLiveSubLine("-", "Ziggs", "9:47", "KIWI"), "GAME - Ziggs - 9:47");
  assert.strictEqual(amLiveSubLine("-", "Ziggs", "9:47", "URF"), "GAME - Ziggs - 9:47");
  assert.strictEqual(amLiveSubLine(null, null, null, "KIWI"), "GAME - Game in progress");
});

test("no gameMode input leaks the enum, the word phase or a bare dash segment", () => {
  const odd = [null, undefined, "", "-", 0, {}, "toString", "__proto__", "KIWI", "kiwi"];
  for (const m of ["aram", "sr", "-", null, "toString", "__proto__"]) for (const g of odd) {
    const s = amLiveSubLine(m, "Ziggs", "9:47", g);
    assert.ok(!/phase|InProgress|KIWI/i.test(s), s);
    assert.ok(!s.split(" - ").some((seg) => seg.trim() === "-" || seg.trim() === ""), s);
  }
});

// S144-U-894: RC folds the rotating modes into its own "brawl"; the feed's
// gameMode names the game, in the queue words champ select already uses.
test("a folded brawl game reads its own name, never BRAWL", () => {
  const cases = [
    ["URF", "URF"], ["ARURF", "ARURF"], ["ONEFORALL", "ONE FOR ALL"],
    ["NEXUSBLITZ", "NEXUS BLITZ"], ["ULTBOOK", "ULTIMATE SPELLBOOK"],
    [" urf ", "URF"], ["oneforall", "ONE FOR ALL"],
  ];
  for (const [gm, word] of cases) {
    assert.strictEqual(amLiveSubLine("brawl", "Smolder", "11:00", gm), word + " - Smolder - 11:00", gm);
  }
  assert.strictEqual(amLiveSubLine("BRAWL", "Smolder", "-", "NEXUSBLITZ"), "NEXUS BLITZ - Smolder - Game in progress");
});

test("a brawl game with no named token keeps BRAWL", () => {
  for (const gm of ["GAMEMODEX", "", "-", null, undefined, 7, {}, "toString", "__proto__", "BRAWL", "URF_2026"]) {
    assert.strictEqual(amLiveSubLine("brawl", "Smolder", "11:00", gm), "BRAWL - Smolder - 11:00", String(gm));
  }
});
