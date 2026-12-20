// web/js/lib/bench_cohort.test.mjs
//
// S144-U-825: benchCohortLine names a PGR benchmark cohort in words, never
// the raw "MIDDLE|long" key. ASCII only. Run with `node --test`.

import test from "node:test";
import assert from "node:assert";

import { benchCohortLine, setCellCohortTooltip } from "./bench_cohort.js";

test("every role key reads as a player role", () => {
  assert.strictEqual(benchCohortLine("MIDDLE|long", 455),
    "Compared with mid laners in games of 30 min or longer (455 player games).");
  assert.strictEqual(benchCohortLine("TOP|short", 214),
    "Compared with top laners in games under 20 min (214 player games).");
  assert.strictEqual(benchCohortLine("JUNGLE|mid", 660),
    "Compared with junglers in games of 20 to 30 min (660 player games).");
  assert.strictEqual(benchCohortLine("BOTTOM|all", 1332),
    "Compared with bot laners in games of any length (1,332 player games).");
  assert.strictEqual(benchCohortLine("UTILITY|long", 458),
    "Compared with supports in games of 30 min or longer (458 player games).");
});

test("every mode key in the shipped benchmark file reads as a mode", () => {
  const cases = {
    CLASSIC: "Summoner's Rift players", ARAM: "ARAM players",
    CHERRY: "Arena players", URF: "URF players",
    NEXUSBLITZ: "Nexus Blitz players", ONEFORALL: "One for All players",
    ULTBOOK: "Ultimate Spellbook players", SWIFTPLAY: "Swiftplay players",
  };
  for (const [part, who] of Object.entries(cases)) {
    assert.strictEqual(benchCohortLine(`${part}|all`, 20434),
      `Compared with ${who} in games of any length (20,434 player games).`);
  }
});

test("no line ever carries the raw key or a pipe", () => {
  for (const key of ["MIDDLE|long", "ARAM|short", "CHERRY|mid", "KIWI|all",
                     "URF|weird"]) {
    const line = benchCohortLine(key, 10);
    assert.ok(line && !line.includes("|"), line);
    assert.ok(!line.includes(key), line);
  }
});

test("an unknown mode token and an unknown bucket degrade, not vanish", () => {
  assert.strictEqual(benchCohortLine("KIWI|short", 40),
    "Compared with KIWI players in games under 20 min (40 player games).");
  assert.strictEqual(benchCohortLine("ARAM|weird", 40),
    "Compared with ARAM players (40 player games).");
});

test("no sample count means no benchmark, so no comparison is claimed", () => {
  // The server sends n null for a metric the cohort has no benchmark for
  // (dashboard/builders_last_match.py _carry_normalized), beside a live
  // bench_key the other metrics use.
  for (const n of [null, undefined, "455", 45.5, 0, -0, -1, NaN, Infinity,
                   1e21, true, [455]]) {
    assert.strictEqual(benchCohortLine("MIDDLE|long", n), null, String(n));
  }
});

test("a metric with no benchmark keeps its cell's own tooltip", () => {
  const cell = { dataset: { tt: "Gold share." } };
  setCellCohortTooltip(cell, "MIDDLE|long", 455);
  setCellCohortTooltip(cell, "MIDDLE|long", null);
  assert.strictEqual(cell.dataset.tt, "Gold share.");
});

test("a count of one reads singular", () => {
  assert.strictEqual(benchCohortLine("ARAM|short", 1),
    "Compared with ARAM players in games under 20 min (1 player game).");
});

test("a cell with no tooltip of its own gets no blank first row", () => {
  const line = "Compared with ARAM players in games under 20 min (40 player games).";
  const cell = { dataset: {} };
  setCellCohortTooltip(cell, "ARAM|short", 40);
  assert.strictEqual(cell.dataset.tt, line);
  setCellCohortTooltip(cell, "ARAM|short", 40);
  assert.strictEqual(cell.dataset.tt, line);
  setCellCohortTooltip(cell, null, null);
  assert.strictEqual(cell.dataset.tt, "");
});

test("a key that is not one ROLE|bucket pair gives no line", () => {
  for (const key of [null, undefined, 7, "", "MIDDLE", "A|B|C", "|long",
                     "mid|long", "<b>|long", "MIDDLE long"]) {
    assert.strictEqual(benchCohortLine(key, 455), null, String(key));
  }
});

test("the cell tooltip re-composes from its pristine text", () => {
  const cell = { dataset: { tt: "Kill participation." } };
  setCellCohortTooltip(cell, "MIDDLE|long", 455);
  assert.strictEqual(cell.dataset.tt, "Kill participation.\n"
    + "Compared with mid laners in games of 30 min or longer (455 player games).");
  setCellCohortTooltip(cell, "ARAM|short", 12274);
  assert.strictEqual(cell.dataset.tt, "Kill participation.\n"
    + "Compared with ARAM players in games under 20 min (12,274 player games).");
  setCellCohortTooltip(cell, null, null);
  assert.strictEqual(cell.dataset.tt, "Kill participation.");
  assert.strictEqual(cell.dataset.ttBase, "Kill participation.");
  setCellCohortTooltip(null, "ARAM|short", 1);
});
