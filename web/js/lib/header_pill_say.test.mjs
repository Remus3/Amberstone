// web/js/lib/header_pill_say.test.mjs
//
// S144-U-759 - pillSay(): the spoken line for each header row-1 pill. Pure
// function, no DOM. Run with `node --test`. ASCII only.

import test from "node:test";
import assert from "node:assert";

const { pillSay, wirePillSpeech, PILL_SPEECH } = await import("./header_pill_say.js");

test("each pill says its name and its value in words", () => {
  assert.strictEqual(pillSay("win", "58%"), "Win chance 58 percent");
  assert.strictEqual(pillSay("clock", "18:06"), "Game clock 18:06");
  assert.strictEqual(pillSay("vision", "18"), "Vision score 18");
  assert.strictEqual(pillSay("cs", "72"), "Creep score 72");
  assert.strictEqual(pillSay("cs", "72 \u00b7 13.1/m"), "Creep score 72, 13.1 per minute");
});

test("the zone call drops its glyph and reads as words", () => {
  assert.strictEqual(pillSay("zone", "\u26d4 DEEP ENEMY"), "Map zone deep enemy");
  assert.strictEqual(pillSay("zone", "\u26a0 ENEMY ZONE"), "Map zone enemy zone");
  assert.strictEqual(pillSay("zone", "\u2713 SAFE"), "Map zone safe");
  assert.strictEqual(pillSay("zone", "- DMZ"), "Map zone DMZ");
});

test("a dash placeholder or an empty value says no data, never a dash", () => {
  for (const [kind] of PILL_SPEECH) {
    for (const empty of ["-", "", "  ", " - ", null, undefined]) {
      const line = pillSay(kind, empty);
      assert.match(line, /, no data$/, `${kind} ${JSON.stringify(empty)}`);
      assert.doesNotMatch(line, /-/, `${kind} ${JSON.stringify(empty)}`);
    }
  }
});

test("an unknown kind says the value only", () => {
  assert.strictEqual(pillSay("other", "7"), "7");
  assert.strictEqual(pillSay("other", "-"), "no data");
});

test("every pill kind has a name", () => {
  for (const [kind] of PILL_SPEECH) {
    assert.ok(!pillSay(kind, "1").startsWith("1"), kind);
  }
});

test("wirePillSpeech is a no-op without MutationObserver (node)", () => {
  assert.deepStrictEqual(wirePillSpeech({ getElementById: () => null }), []);
});
