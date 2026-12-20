// web/js/lib/scorer_units.test.mjs
//
// True-audit (S144-T-3069..3071) - scorerUnit() / formatDsDelta(): the one
// "+<N><unit>" text a Daemon Slayer pick chip shows. Pure functions, no DOM.
// Run with `node --test`. ASCII only.

import test from "node:test";
import assert from "node:assert";

const { scorerUnit, formatDsDelta } = await import("./scorer_units.js");

test("every scorer has its unit, in any letter case", () => {
  const want = {
    dps: "dps", ehp: "ehp", hybrid: "%", ability: "adps",
    burst: "burst", hps: "hps", onhit: "dps",
  };
  for (const [scorer, unit] of Object.entries(want)) {
    assert.strictEqual(scorerUnit(scorer), unit);
    assert.strictEqual(scorerUnit(scorer.toUpperCase()), unit);
  }
});

test("a missing or unknown scorer reads dps", () => {
  for (const s of [undefined, null, "", "bogus", 0, 7, true, {}, []]) {
    assert.strictEqual(scorerUnit(s), "dps");
  }
});

test("S144-T-3069: a scorer named like an Object.prototype member reads dps", () => {
  for (const s of ["constructor", "__proto__", "valueOf", "toString", "hasOwnProperty"]) {
    assert.strictEqual(scorerUnit(s), "dps", s);
    assert.strictEqual(formatDsDelta({ delta_dps: 5, scorer: s }), "+5dps", s);
  }
});

test("S144-T-3070: a negative delta is signed once", () => {
  assert.strictEqual(formatDsDelta({ delta_dps: -5, scorer: "dps" }), "-5dps");
  assert.strictEqual(formatDsDelta({ delta_dps: -12.6, scorer: "hybrid" }), "-13%");
  assert.strictEqual(formatDsDelta({ delta_dps: "-5", scorer: "ehp" }), "-5ehp");
});

test("a delta that rounds to zero reads +0, never -0", () => {
  for (const d of [0, -0, 0.4, -0.4, -0.5]) {
    assert.strictEqual(formatDsDelta({ delta_dps: d }), "+0dps");
  }
});

test("a positive delta rounds to a whole number", () => {
  assert.strictEqual(formatDsDelta({ delta_dps: 25.4, scorer: "hps" }), "+25hps");
  assert.strictEqual(formatDsDelta({ delta_dps: 25.5 }), "+26dps");
  assert.strictEqual(formatDsDelta({ delta_dps: "25.4" }), "+25dps");
});

test("S144-T-3071: junk JSON in a row never throws and never reads as a number", () => {
  const noPrimitive = JSON.parse('{"toString": 1, "valueOf": 1}');
  assert.strictEqual(scorerUnit(noPrimitive), "dps");
  assert.strictEqual(scorerUnit(["ehp"]), "dps");
  assert.strictEqual(formatDsDelta({ delta_dps: 5, scorer: noPrimitive }), "+5dps");
  for (const d of [noPrimitive, {}, [5], [], true, "", "  ", "junk", NaN, Infinity, -Infinity, null]) {
    assert.strictEqual(formatDsDelta({ delta_dps: d, scorer: "burst" }), "+0burst");
  }
});

test("S144-T-3071: an unusable delta_dps falls back to the row's delta", () => {
  for (const d of [undefined, null, NaN, "NaN", "", [5], {}, true]) {
    assert.strictEqual(formatDsDelta({ delta_dps: d, delta: 42, scorer: "burst" }), "+42burst");
  }
  // A real zero is a value, not a miss.
  assert.strictEqual(formatDsDelta({ delta_dps: 0, delta: 42 }), "+0dps");
  assert.strictEqual(formatDsDelta({ delta_dps: 7, delta: 42 }), "+7dps");
});

test("a row that is not an object reads +0dps", () => {
  for (const r of [null, undefined, 0, "", "x", 5, true, [], {}]) {
    assert.strictEqual(formatDsDelta(r), "+0dps");
  }
});
