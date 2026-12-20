// rc-gep/test/renderer_model_true_audit.test.mjs
//
// First true-audit pass on rc-gep/renderer/model.js (S144-T-2791..2794).
// Every test here failed against the pre-audit file. Run: node --test
//
// ASCII only.

import test from "node:test";
import assert from "node:assert/strict";

import {
  boardStages,
  countBySource,
  countLabel,
  evidenceLine,
  filterComps,
  formatDuration,
  formatTimestamp,
  ordinal,
  placementBand,
  postGameFacts,
  sortBoard,
  sourceLabel,
  splitTraits,
  unitInfo,
  unitsOf,
} from "../renderer/model.js";
import { MOCK } from "../renderer/data/mock_data.js";

const COMPS = MOCK.compbook.comps;

// S144-T-2791: an absent value (null, "", a boolean, an array) is not a
// number. Before: Number(null) === 0 rendered an unknown duration as "0:00",
// an unknown unit count as "0 units", and ordinal(true) as "1st".
test("S144-T-2791 absent or non-numeric values read '-', never 0 or 1", () => {
  for (const bad of [null, undefined, "", "  ", true, false, [], [5], {}, "12abc", NaN, Infinity]) {
    assert.equal(formatDuration(bad), "-", "formatDuration(" + JSON.stringify(bad) + ")");
    assert.equal(ordinal(bad), "-", "ordinal(" + JSON.stringify(bad) + ")");
    assert.equal(countLabel(bad, "unit"), "- units", "countLabel(" + JSON.stringify(bad) + ")");
    assert.equal(placementBand(bad, 8), "unknown", "placementBand(" + JSON.stringify(bad) + ")");
  }
  // Real numbers and numeric strings still work.
  assert.equal(formatDuration(0), "0:00");
  assert.equal(formatDuration("125"), "2:05");
  assert.equal(ordinal("3"), "3rd");
  assert.equal(countLabel(0, "unit"), "0 units");
  assert.equal(countLabel("1", "unit"), "1 unit");
  assert.equal(placementBand("1", "8"), "first");
  // A lobby size that is not a positive integer falls back to 8.
  assert.equal(placementBand(4, null), "top");
  assert.equal(placementBand(4, true), "top");
  assert.equal(placementBand(4, -2), "top");
  assert.equal(placementBand(5, [2]), "bottom");
  // A placement past the lobby size is not a real placement.
  assert.equal(placementBand(9, 8), "unknown");
  assert.equal(placementBand(2.5, 8), "unknown");
});

// S144-T-2792: lookups keyed by data never reach Object.prototype.
test("S144-T-2792 prototype keys are plain unknown keys", () => {
  for (const key of ["constructor", "toString", "__proto__", "hasOwnProperty", "valueOf"]) {
    assert.equal(sourceLabel(key), "Untested", "sourceLabel(" + key + ")");
    const u = unitInfo({ units: {} }, key);
    assert.equal(u.name, key, "unitInfo name for " + key);
    assert.equal(u.cost, null);
  }
  const counts = countBySource([
    { origin: "all" },
    { origin: "toString" },
    { origin: "own" },
  ]);
  assert.deepEqual({ ...counts }, { all: 3, operator: 0, own: 1, solver: 0 });
  assert.equal(typeof counts.toString, "function");
  assert.equal(Object.prototype.hasOwnProperty.call(counts, "toString"), false);
});

// S144-T-2793: a timestamp whose fields are out of range is unparseable.
test("S144-T-2793 formatTimestamp refuses out-of-range fields", () => {
  for (const bad of [
    "2026-10-00 17:06:18",
    "2026-10-32 17:06:18",
    "2026-02-30 10:00:00",
    "2026-13-01 10:00:00",
    "2026-10-25 24:00:00",
    "2026-10-25 17:60:00",
  ]) {
    assert.equal(formatTimestamp(bad), "-", bad);
  }
  assert.equal(formatTimestamp("2024-02-29 00:00"), "Feb 29, 2024 00:00");
  assert.equal(formatTimestamp("2026-12-31T23:59:59Z"), "Dec 31, 2026 23:59");
  assert.equal(formatTimestamp(" 2026-10-25 17:06"), "-");
});

// S144-T-2794: a malformed list, entry or match degrades instead of throwing
// and never prints "undefined" into a fact or line.
test("S144-T-2794 malformed shapes degrade, never throw", () => {
  const junk = [null, undefined, 7, "x", { origin: "own" }];
  assert.doesNotThrow(() => filterComps(junk, { query: "x" }));
  assert.deepEqual(filterComps(junk, { source: "own" }), [{ origin: "own" }]);
  assert.doesNotThrow(() => filterComps("not-a-list", {}));
  assert.deepEqual(filterComps("not-a-list", {}), []);
  assert.deepEqual(countBySource(junk), { all: 1, operator: 0, own: 1, solver: 0 });
  assert.deepEqual(countBySource({ length: 2 }), { all: 0, operator: 0, own: 0, solver: 0 });

  // Non-array nested fields.
  const weird = {
    origin: "own",
    label: "W",
    boards: { early: "AB", mid: null, late: [null, "u1"] },
    trait_targets: "nope",
    carry: { name: "C", cost: 3, items: "nope" },
    units: { u1: { name: "Unit One", cost: 2 } },
    three_star: "u1",
  };
  assert.doesNotThrow(() => filterComps([weird], { query: "unit one" }));
  assert.equal(filterComps([weird], { query: "unit one" }).length, 1);
  assert.deepEqual(unitsOf(weird).map((u) => u.api), ["u1"]);
  const stages = boardStages(weird);
  assert.deepEqual(stages.map((s) => s.units.length), [0, 0, 1]);
  assert.equal(stages[2].units[0].threeStar, false);
  assert.doesNotThrow(() => boardStages(null));

  // A cost filter outside 1..5 (or a blank DOM value) is no filter at all.
  for (const cost of ["", "abc", 0, 6, 2.5, true]) {
    assert.equal(filterComps(COMPS, { cost }).length, COMPS.length, "cost " + JSON.stringify(cost));
  }
  assert.equal(filterComps(COMPS, { cost: "5" }).length, filterComps(COMPS, { cost: 5 }).length);

  // splitTraits / sortBoard skip non-object entries and survive NaN keys.
  const traits = [null, 3, { name: "A", active: true, tier: "x" }, { name: "B", active: true, tier: 2 }];
  const { active, inactive } = splitTraits(traits);
  assert.deepEqual(active.map((t) => t.name), ["B", "A"]);
  assert.deepEqual(inactive, []);
  assert.deepEqual(splitTraits("nope"), { active: [], inactive: [] });
  assert.deepEqual(sortBoard([null, { name: "a", cost: "x" }, { name: "b", cost: 2 }]).map((u) => u.name), ["b", "a"]);
  assert.deepEqual(sortBoard("nope"), []);

  // evidenceLine: a games value that is not a non-negative integer is unknown.
  for (const games of ["abc", -1, 2.5, true, "", [3]]) {
    assert.equal(evidenceLine({ origin: "own", games }), "Not played yet - built from set data", JSON.stringify(games));
  }
  assert.equal(evidenceLine({ origin: "own", games: "4" }), "Seen in 4 of your games");
  assert.doesNotThrow(() => evidenceLine(null));

  // postGameFacts: null match, non-array fields, unnamed strongest trait.
  assert.deepEqual(postGameFacts(null), []);
  assert.deepEqual(postGameFacts({ board: "nope", traits: "nope" }), []);
  const facts = postGameFacts({
    board: [null, { star: 2, items: "nope" }, { star: 1, items: ["i"] }],
    traits: [{ active: true, tier: 1 }],
  });
  for (const f of facts) assert.doesNotMatch(f, /undefined|null|NaN/, f);
  assert.ok(facts.includes("1 items across 1 of 2 units on your final board"), JSON.stringify(facts));
  assert.ok(facts.includes("1 traits active at the end"), JSON.stringify(facts));
});
