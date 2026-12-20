// web/js/lib/tooltip_wrap.test.mjs
//
// S144-U-833: the app tooltip wraps at six words per row and never splits a
// parenthetical group across rows. ASCII only. Run with `node --test`.

import test from "node:test";
import assert from "node:assert";

import { wrapTooltipText, TOOLTIP_WORDS_PER_LINE } from "./tooltip_wrap.js";

function oldWrap(text) {
  // The pre-S144-U-833 main.js wrapSixWords, verbatim in behaviour.
  const out = [];
  for (const line of String(text).split("\n")) {
    const words = line.split(/\s+/).filter(Boolean);
    if (!words.length) { out.push(""); continue; }
    for (let i = 0; i < words.length; i += 6) {
      out.push(words.slice(i, i + 6).join(" "));
    }
  }
  return out.join("\n");
}

function balanced(row) {
  let depth = 0;
  for (const ch of row) {
    if (ch === "(") depth += 1;
    else if (ch === ")") depth -= 1;
    if (depth < 0) return false;
  }
  return depth === 0;
}

test("the row limit is six words", () => {
  assert.strictEqual(TOOLTIP_WORDS_PER_LINE, 6);
});

test("a cohort line keeps its sample count group whole", () => {
  const got = wrapTooltipText(
    "Compared with mid laners in games of 30 min or longer (455 player games).");
  assert.strictEqual(got,
    "Compared with mid laners in games\nof 30 min or longer\n(455 player games).");
});

test("every row is balanced and at most six words", () => {
  const cases = [
    "Compared with top laners in games under 20 min (214 player games).",
    "Compared with junglers in games of 20 to 30 min (660 player games).",
    "Compared with Arena players in games under 20 min (1,216 player games).",
    "a b c d e (f g) h i j k l (m n o p) q",
    "one two three four five (six seven)",
  ];
  for (const text of cases) {
    for (const row of wrapTooltipText(text).split("\n")) {
      assert.ok(balanced(row), `${row} | ${text}`);
      assert.ok(row.split(" ").length <= 6, `${row} | ${text}`);
    }
  }
});

test("text with no parenthetical wraps exactly as before", () => {
  const cases = [
    "",
    "one",
    "one two three four five six",
    "one two three four five six seven",
    "Kill participation - share of team kills you took part in.",
    "line one here\n\nline two has seven words in it now",
    "  spaced   out   words  ",
  ];
  for (const text of cases) {
    assert.strictEqual(wrapTooltipText(text), oldWrap(text), text);
  }
});

test("explicit newlines still start a new row", () => {
  assert.strictEqual(
    wrapTooltipText("Gold share (of team).\nCompared with mid laners in games of 30 min or longer (455 player games)."),
    "Gold share (of team).\nCompared with mid laners in games\nof 30 min or longer\n(455 player games).");
});

test("a group that opens and closes in one word is a plain word", () => {
  assert.strictEqual(wrapTooltipText("a b c d e (f) g"), "a b c d e (f)\ng");
});

test("an unclosed paren falls back to the plain six-word wrap", () => {
  const text = "a b c d e (f g h i j k l";
  assert.strictEqual(wrapTooltipText(text), oldWrap(text));
});

test("a group longer than a row wraps at six words, starting a fresh row", () => {
  const got = wrapTooltipText("x y (a b c d e f g h) z");
  assert.strictEqual(got, "x y\n(a b c d e f\ng h) z");
});

test("a nested group stays whole with its outer group", () => {
  assert.strictEqual(
    wrapTooltipText("a b c d e (f (g h) i)"),
    "a b c d e\n(f (g h) i)");
});

test("a non-string input is read as text", () => {
  assert.strictEqual(wrapTooltipText(null), "null");
  assert.strictEqual(wrapTooltipText(42), "42");
});

// S144-T-2762 (true-audit): perLine is honoured only as a whole number of
// words, at least one. Before, 0 or a negative number put an empty row
// before every word, NaN never wrapped at all, a fraction such as 2.5 broke
// plain words at 2 but let a group run past the row, and a numeric string
// such as "3" broke plain words at 3 but never capped a long group. Anything
// that is not a number of at least 1 now falls back to the six-word row; a
// fraction rounds down; Infinity still means one row per line.
test("a perLine that is not a usable word count falls back to six", () => {
  const text = "a b c d e f g h";
  const six = wrapTooltipText(text);
  assert.strictEqual(six, "a b c d e f\ng h");
  for (const bad of [0, -1, -0.5, 0.5, NaN, "3", "", null, {}, true]) {
    assert.strictEqual(wrapTooltipText(text, bad), six, String(bad));
  }
  assert.strictEqual(wrapTooltipText(text, undefined), six);
});

test("a fractional perLine rounds down and caps a long group too", () => {
  assert.strictEqual(wrapTooltipText("a b c d e", 2.5), "a b\nc d\ne");
  assert.strictEqual(
    wrapTooltipText("x (a b c d e) y", 2.9),
    "x\n(a b\nc d\ne) y");
});

test("a whole perLine is honoured for groups and plain words", () => {
  assert.strictEqual(
    wrapTooltipText("x (a b c d e f g) y", 3),
    "x\n(a b c\nd e f\ng) y");
  assert.strictEqual(wrapTooltipText("a b c d", 1), "a\nb\nc\nd");
  assert.strictEqual(wrapTooltipText("a b c d e f g h", Infinity), "a b c d e f g h");
});
