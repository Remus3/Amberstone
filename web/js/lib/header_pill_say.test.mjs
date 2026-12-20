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

// s144 true-audit: one test per weakness found.

test("a non-finite number is no data, never read out", () => {
  for (const bad of ["NaN", "Infinity", "-Infinity", "NaN%", NaN, Infinity]) {
    assert.strictEqual(pillSay("vision", bad), "Vision score, no data", String(bad));
    assert.strictEqual(pillSay("win", bad), "Win chance, no data", String(bad));
  }
  assert.strictEqual(pillSay("clock", "NaN:NaN"), "Game clock, no data");
  assert.strictEqual(pillSay("cs", "NaN \u00b7 NaN/m"), "Creep score, no data");
});

test("a creep score keeps its good part when the rate is not a number", () => {
  assert.strictEqual(pillSay("cs", "72 \u00b7 NaN/m"), "Creep score 72");
  assert.strictEqual(pillSay("cs", "72 \u00b7 Infinity/m"), "Creep score 72");
  assert.strictEqual(pillSay("cs", "72 \u00b7 -"), "Creep score 72");
});

test("a value with no letter or digit is no data", () => {
  assert.strictEqual(pillSay("zone", "\u2713"), "Map zone, no data");
  assert.strictEqual(pillSay("win", "-%"), "Win chance, no data");
  assert.strictEqual(pillSay("cs", "\u00b7"), "Creep score, no data");
});

test("an inherited key is an unknown kind, not a name", () => {
  for (const kind of ["constructor", "toString", "__proto__"]) {
    assert.strictEqual(pillSay(kind, "7"), "7", kind);
    assert.strictEqual(pillSay(kind, "-"), "no data", kind);
  }
});

test("a value that is not text or a number is no data and never throws", () => {
  for (const bad of [Object.create(null), {}, [], [7], true, () => 1, Symbol("x")]) {
    assert.strictEqual(pillSay("vision", bad), "Vision score, no data");
  }
});

test("wirePillSpeech with no argument and no page is a no-op", (t) => {
  assert.strictEqual(typeof globalThis.document, "undefined");
  assert.deepStrictEqual(wirePillSpeech(), []);
  globalThis.MutationObserver = class {};
  t.after(() => { delete globalThis.MutationObserver; });
  assert.deepStrictEqual(wirePillSpeech(), []);
  assert.deepStrictEqual(wirePillSpeech(null), []);
});

test("PILL_SPEECH is read-only", () => {
  assert.ok(Object.isFrozen(PILL_SPEECH));
  assert.ok(PILL_SPEECH.every((row) => Object.isFrozen(row)));
});

// A page of plain objects plus a MutationObserver the test can fire.
function _fakePage(painted) {
  const nodes = {};
  for (const [kind, valueId, pillId] of PILL_SPEECH) {
    if (!(kind in painted)) continue;
    let line = "";
    const sr = {
      writes: 0,
      get textContent() { return line; },
      set textContent(v) { line = v; this.writes += 1; },
    };
    nodes[valueId] = { textContent: painted[kind] };
    nodes[pillId] = { sr, querySelector: (q) => (q === ".pill-sr" ? sr : null) };
  }
  return { nodes, getElementById: (id) => nodes[id] || null };
}

test("wirePillSpeech writes each line, follows a change, skips an absent pill", (t) => {
  const made = [];
  globalThis.MutationObserver = class {
    constructor(cb) { this.cb = cb; made.push(this); }
    observe(node, opts) { this.node = node; this.opts = opts; }
  };
  t.after(() => { delete globalThis.MutationObserver; });
  const page = _fakePage({ clock: "5:30", vision: "-" });
  const observers = wirePillSpeech(page);
  assert.strictEqual(observers.length, 2);
  const clock = page.nodes["game-time"].sr;
  assert.strictEqual(clock.textContent, "Game clock 5:30");
  assert.strictEqual(page.nodes["vis-pill"].sr.textContent, "Vision score, no data");
  const mo = made.find((m) => m.node === page.nodes["game-time-val"]);
  assert.deepStrictEqual(mo.opts, { childList: true, characterData: true, subtree: true });
  page.nodes["game-time-val"].textContent = "5:31";
  mo.cb();
  assert.strictEqual(clock.textContent, "Game clock 5:31");
  assert.strictEqual(clock.writes, 2);
  mo.cb();
  assert.strictEqual(clock.writes, 2, "an unchanged value is not written again");
});
