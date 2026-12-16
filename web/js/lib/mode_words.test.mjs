// web/js/lib/mode_words.test.mjs
//
// S144-U-895: foldedModeWord names a game RC folded into one of its own
// modes ("URF", "ARAM MAYHEM"), and is "" for everything else, so the caller
// keeps its stored mode. ASCII only. Run with `node --test`.

import test from "node:test";
import assert from "node:assert";

import { foldedModeWord } from "./mode_words.js";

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
