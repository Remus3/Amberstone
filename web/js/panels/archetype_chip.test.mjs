// web/js/panels/archetype_chip.test.mjs
//
// R89 competitor lift (Aggregator C per-champion class tag). Pure-logic tests for
// the champ-select combat-style archetype chip. Run with `node --test`.
//
// The DOM mount (My Pick card) is exercised at runtime in champ_select.js; these
// pin the tint mapping, the label, the fail-soft empty branch, and the defensive
// escape so the chip can never render an empty pill, an untinted badge, or raw
// markup. Mirrors the ds_matchup.js pure-function __test idiom.

import test from "node:test";
import assert from "node:assert";

import { __test } from "./archetype_chip.js";

const { archetypeChipHtml, _archTint, _esc, _ARCH_TINT } = __test;

test("archetypeChipHtml: known archetypes reuse their existing build-badge tint", () => {
  assert.match(archetypeChipHtml("carry"), /csv-build-badge-crit/);
  assert.match(archetypeChipHtml("bruiser"), /csv-build-badge-tank/);
  assert.match(archetypeChipHtml("tank"), /csv-build-badge-tank/);
  assert.match(archetypeChipHtml("mage"), /csv-build-badge-ap/);
  assert.match(archetypeChipHtml("assassin"), /csv-build-badge-lethality/);
  assert.match(archetypeChipHtml("enchanter"), /csv-build-badge-support/);
});

test("archetypeChipHtml: label is the uppercased archetype word", () => {
  assert.match(archetypeChipHtml("bruiser"), />BRUISER</);
  assert.match(archetypeChipHtml("Mage"), />MAGE</);
  assert.match(archetypeChipHtml("enchanter"), />ENCHANTER</);
});

test("archetypeChipHtml: always carries the base pill class + a semantic hook", () => {
  const html = archetypeChipHtml("carry");
  assert.match(html, /class="csv-build-badge /);
  assert.match(html, /csv-archetype-chip/);
});

test("archetypeChipHtml: empty / null / undefined / whitespace -> no chip", () => {
  assert.strictEqual(archetypeChipHtml(""), "");
  assert.strictEqual(archetypeChipHtml(null), "");
  assert.strictEqual(archetypeChipHtml(undefined), "");
  assert.strictEqual(archetypeChipHtml("   "), "");
});

test("archetypeChipHtml: unknown-but-nonempty primary renders with the default tint", () => {
  const html = archetypeChipHtml("specialist");
  assert.match(html, /csv-build-badge-default/);
  assert.match(html, />SPECIALIST</);
});

test("_archTint: case + whitespace insensitive; unknown -> default", () => {
  assert.strictEqual(_archTint("  BRUISER "), "csv-build-badge-tank");
  assert.strictEqual(_archTint("bogus"), "csv-build-badge-default");
  assert.strictEqual(_archTint(""), "csv-build-badge-default");
});

test("archetypeChipHtml: a hostile markup label renders no chip (S144-T-1649)", () => {
  // Was: rendered an escaped "&lt;B&gt;X&lt;/B&gt;" pill. The label is a
  // controlled archetype word; markup is malformed input, so no chip at all.
  assert.strictEqual(archetypeChipHtml("<b>x</b>"), "");
  assert.strictEqual(archetypeChipHtml('mage" onclick="x'), "");
});

test("_esc: escapes the five HTML metacharacters (belt and braces)", () => {
  assert.strictEqual(_esc(`<a href="x">'&'</a>`),
    "&lt;a href=&quot;x&quot;&gt;&#39;&amp;&#39;&lt;/a&gt;");
  assert.strictEqual(_esc(null), "");
});

// S144-T-1646: the tint map was a plain object, so an archetype named after an
// Object.prototype member resolved to that member and its text (function source,
// "[object Object]") was written into the class attribute.
test("archetypeChipHtml: Object.prototype names never leak into the class attribute (S144-T-1646)", () => {
  // Underscore-led names fail the label shape outright: no chip, default tint.
  for (const name of ["__proto__", "__defineGetter__", "__lookupSetter__"]) {
    assert.strictEqual(archetypeChipHtml(name), "", `${name}: must render no chip`);
    assert.strictEqual(_archTint(name), "csv-build-badge-default");
  }
  // Word-shaped names pass the label shape, so the tint lookup itself must hold.
  for (const name of ["constructor", "toString", "hasOwnProperty", "valueOf",
                      "isPrototypeOf", "propertyIsEnumerable", "toLocaleString"]) {
    const html = archetypeChipHtml(name);
    const cls = /class="([^"]*)"/.exec(html);
    assert.ok(cls, `${name}: chip must still render with a class attribute`);
    assert.strictEqual(cls[1], "csv-build-badge csv-archetype-chip csv-build-badge-default",
      `${name}: class attribute must be exactly the base + default tint`);
    assert.strictEqual(_archTint(name), "csv-build-badge-default");
  }
});

test("_ARCH_TINT: frozen and free of an inherited prototype", () => {
  assert.ok(Object.isFrozen(_ARCH_TINT));
  assert.strictEqual(Object.getPrototypeOf(_ARCH_TINT), null);
  for (const v of Object.values(_ARCH_TINT)) assert.match(v, /^csv-build-badge-[a-z]+$/);
});

// S144-T-1647: core/archetype_picks.py serves primary "onhit" for the on-hit AP
// roster (Gwen / Kayle / Kog'Maw-AP) and champ_select.js tints an on-hit build
// badge csv-build-badge-onhit, but the chip fell through to the neutral tint.
test("archetypeChipHtml: the served onhit primary gets the on-hit tint (S144-T-1647)", () => {
  assert.match(archetypeChipHtml("onhit"), /csv-build-badge-onhit/);
  assert.match(archetypeChipHtml("on-hit"), /csv-build-badge-onhit/);
  assert.match(archetypeChipHtml("onhit"), />ONHIT</);
});

// S144-T-1648: the chip is interpolated into the My Pick card template, so a
// throw here takes the whole card down; a non-string rendered a junk pill.
test("archetypeChipHtml: a non-string primary renders no chip and never throws (S144-T-1648)", () => {
  const throwing = { toString() { throw new Error("boom"); } };
  for (const v of [{}, [], ["mage"], true, false, 0, 1, 7n, NaN, Symbol("mage"),
                   Object.create(null), throwing, () => "mage", new String("mage")]) {
    let out;
    assert.doesNotThrow(() => { out = archetypeChipHtml(v); }, `input ${typeof v}`);
    assert.strictEqual(out, "", `input of type ${typeof v} must render no chip`);
    assert.doesNotThrow(() => _archTint(v));
    assert.strictEqual(_archTint(v), "csv-build-badge-default");
  }
});

// S144-T-1649: "never an empty pill" held only for ASCII whitespace; an
// invisible or control-only label (zero-width space, NUL, no-break space)
// rendered an empty-looking pill, and an unbounded label an unbounded pill.
test("archetypeChipHtml: invisible, control, non-ASCII or oversized labels render no chip (S144-T-1649)", () => {
  for (const v of ["\u200b", "\u0000", "\u200b\u200b ", "mage\u0000", "ma\u200bge",
                   "\u00a0", "Stra\u00dfe", "mage\nx", "x".repeat(25), "9mage", "-", "_"]) {
    assert.strictEqual(archetypeChipHtml(v), "", `label ${JSON.stringify(v)} must render no chip`);
  }
});

test("archetypeChipHtml: a well-formed unknown word up to 24 chars still renders (taxonomy growth)", () => {
  assert.match(archetypeChipHtml("x".repeat(24)), /csv-build-badge-default/);
  assert.match(archetypeChipHtml("battle mage"), />BATTLE MAGE</);
  assert.match(archetypeChipHtml("  on_hit  "), />ON_HIT</);
});
