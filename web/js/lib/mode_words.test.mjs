// web/js/lib/mode_words.test.mjs
//
// S144-U-895: foldedModeWord names a game RC folded into one of its own
// modes ("URF", "ARAM MAYHEM"), and is "" for everything else, so the caller
// keeps its stored mode. ASCII only. Run with `node --test`.

import test from "node:test";
import assert from "node:assert";

import { foldedModeWord, foldedQueueWord, lcuQueueId, FOLDED_QUEUE_WORDS } from "./mode_words.js";

test("a folded game reads its own name", () => {
  const cases = [
    ["brawl", "URF", "URF"],
    ["brawl", "ARURF", "ARURF"],
    ["brawl", "ONEFORALL", "ONE FOR ALL"],
    ["brawl", "NEXUSBLITZ", "NEXUS BLITZ"],
    ["brawl", "ULTBOOK", "ULTIMATE SPELLBOOK"],
    ["aram", "KIWI", "ARAM MAYHEM"],
    // the stored match row's upper-case category and padded tokens
    ["BRAWL", "URF", "URF"],
    [" ARAM ", " kiwi ", "ARAM MAYHEM"],
  ];
  for (const [mode, gm, word] of cases) {
    assert.strictEqual(foldedModeWord(mode, gm), word, `${mode}/${gm}`);
  }
});

test("a token never renames a mode it was not folded from", () => {
  const cases = [
    ["sr", "KIWI"], ["SR", "URF"], ["arena", "CHERRY"], ["tft", "URF"],
    ["aram", "URF"], ["aram", "ARAM"], ["brawl", "KIWI"], ["brawl", "CLASSIC"],
  ];
  for (const [mode, gm] of cases) {
    assert.strictEqual(foldedModeWord(mode, gm), "", `${mode}/${gm}`);
  }
});

test("an unnamed, missing or non-text input gives no word", () => {
  const junk = ["GAMEMODEX", "", "-", "  ", null, undefined, 7, true, {}, ["URF"],
    "toString", "__proto__", "constructor", "BRAWL", "URF_2026"];
  for (const gm of junk) {
    assert.strictEqual(foldedModeWord("brawl", gm), "", String(gm));
  }
  for (const mode of ["", "-", null, undefined, 7, {}, ["brawl"], "toString", "__proto__"]) {
    assert.strictEqual(foldedModeWord(mode, "URF"), "", String(mode));
    assert.strictEqual(foldedModeWord(mode, "KIWI"), "", String(mode));
  }
});

// S144-U-899: the pre-game half. Before a game RC's mode comes from the LCU
// queue id, which folds the rotating queues into "sr" and Poro King / the
// Mayhem set into "aram"; the queue id names the game where RC folded it.

test("a folded queue reads its own name", () => {
  const cases = [
    ["sr", 900, "ARURF"],
    ["sr", 1020, "ONE FOR ALL"],
    ["sr", 1400, "ULTIMATE SPELLBOOK"],
    ["sr", 1900, "URF"],
    ["aram", 920, "PORO KING"],
    ["aram", 2400, "ARAM MAYHEM"],
    ["aram", 2401, "ARAM MAYHEM"],
    ["aram", 2450, "ARAM MAYHEM"],
    // in game (and after it) the same queues are RC's "brawl"
    ["brawl", 900, "ARURF"],
    ["brawl", 1020, "ONE FOR ALL"],
    ["brawl", 1300, "NEXUS BLITZ"],
    ["brawl", 1400, "ULTIMATE SPELLBOOK"],
    ["brawl", 1900, "URF"],
    // the LCU's decimal-string id and a padded upper-case mode
    ["SR", "1020", "ONE FOR ALL"],
    [" aram ", "2400", "ARAM MAYHEM"],
  ];
  for (const [mode, q, word] of cases) {
    assert.strictEqual(foldedQueueWord(mode, q), word, `${mode}/${q}`);
  }
});

test("a queue never renames a mode it was not folded into", () => {
  const cases = [
    ["sr", 420], ["sr", 400], ["sr", 2400], ["sr", 920], ["sr", 1300],
    ["aram", 450], ["aram", 720], ["aram", 900], ["arena", 1750],
    ["tft", 1100], ["tft", 2400], ["brawl", 2400], ["brawl", 420],
    ["client", 2400], ["client", 900], ["", 2400], [null, 900],
  ];
  for (const [mode, q] of cases) {
    assert.strictEqual(foldedQueueWord(mode, q), "", `${mode}/${q}`);
  }
});

test("a missing or malformed queue id gives no word", () => {
  const junk = [0, -900, 900.5, NaN, Infinity, "", " ", "0900", "900x", "9e2",
    null, undefined, true, {}, [900], "toString", "__proto__", "constructor"];
  for (const q of junk) {
    assert.strictEqual(foldedQueueWord("sr", q), "", String(q));
    assert.strictEqual(foldedQueueWord("aram", q), "", String(q));
  }
});

test("the table is frozen and every word is plain upper-case ASCII", () => {
  assert.ok(Object.isFrozen(FOLDED_QUEUE_WORDS));
  const modes = Object.keys(FOLDED_QUEUE_WORDS);
  assert.deepStrictEqual(modes.sort(), ["aram", "brawl", "sr"]);
  for (const m of modes) {
    assert.ok(Object.isFrozen(FOLDED_QUEUE_WORDS[m]), m);
    for (const w of Object.values(FOLDED_QUEUE_WORDS[m])) {
      assert.ok(/^[A-Z][A-Z ]*[A-Z]$/.test(w), w);
    }
  }
});

test("lcuQueueId reads champ select first, then a non-custom lobby", () => {
  assert.strictEqual(lcuQueueId({ champ_select: { queue_id: 2400 }, lobby: { queue_id: 450 } }), 2400);
  assert.strictEqual(lcuQueueId({ champ_select: { queue_id: "1020" } }), 1020);
  assert.strictEqual(lcuQueueId({ lobby: { queue_id: 900 } }), 900);
  assert.strictEqual(lcuQueueId({ champ_select: { queue_id: 0 }, lobby: { queue_id: 1400 } }), 1400);
  assert.strictEqual(lcuQueueId({ champ_select: {}, lobby: { queue_id: 920, is_custom: false } }), 920);
});

test("lcuQueueId gives null for a custom lobby or no usable id", () => {
  const cases = [
    { lobby: { queue_id: 900, is_custom: true } },
    { champ_select: { queue_id: -1 } },
    { champ_select: { queue_id: "abc" }, lobby: { queue_id: [900] } },
    { champ_select: null, lobby: "900" },
    { phase: "Lobby" },
    {}, null, undefined, "lcu", 7, [],
  ];
  for (const lcu of cases) {
    assert.strictEqual(lcuQueueId(lcu), null, JSON.stringify(lcu));
  }
});

test("a rotating queue's word is the word its in-game gameMode gives", () => {
  const live = new Set(["URF", "ARURF", "ONEFORALL", "NEXUSBLITZ", "ULTBOOK"]
    .map((gm) => foldedModeWord("brawl", gm)));
  for (const w of Object.values(FOLDED_QUEUE_WORDS.brawl)) {
    assert.ok(live.has(w), w);
  }
  for (const w of Object.values(FOLDED_QUEUE_WORDS.sr)) {
    assert.ok(live.has(w), w);
  }
  for (const w of Object.values(FOLDED_QUEUE_WORDS.aram)) {
    assert.ok(w === foldedModeWord("aram", "KIWI") || w === "PORO KING", w);
  }
});
