// web/js/lib/roster_score_tip.test.mjs
// S144-U-1078. Run: node --test web/js/lib/roster_score_tip.test.mjs
import test from "node:test";
import assert from "node:assert/strict";
import { rosterScoreTip } from "./roster_score_tip.js";

const BLEND = "blend of KDA, damage, gold, CS, vision, tanked";

test("a rank names the group it was counted in", () => {
  const cell = { badge: "", rank: 2, score: 61.25 };
  assert.equal(rosterScoreTip(cell, { size: 5 }),
    `Rank 2 of 5 on this team, by overall score 61.3/100 - ${BLEND}`);
  assert.equal(rosterScoreTip(cell, { size: 10, arena: true, others: true }),
    `Rank 2 of 10 across the other teams, by overall score 61.3/100 - ${BLEND}`);
});

test("a badge outside Arena names the side that won or lost", () => {
  assert.equal(rosterScoreTip({ badge: "MVP", rank: 1, score: 80 }, { size: 5 }),
    "MVP - best on the winning side (overall score 80.0/100)");
  assert.equal(rosterScoreTip({ badge: "SVP", rank: 1, score: 80 }, { size: 5 }),
    "SVP - best on the losing side (overall score 80.0/100)");
});

test("an Arena badge names the finish, and none when none was sent", () => {
  const cell = { badge: "MVP", rank: 1, score: 70 };
  const g = { size: 2, arena: true, place: 2, teams: 6 };
  assert.equal(rosterScoreTip(cell, g),
    "MVP - best on this team, which came #2 of 6 (overall score 70.0/100)");
  assert.equal(rosterScoreTip(cell, { ...g, size: 10, others: true }),
    "MVP - best across the other teams, from the team that came #2 of 6 (overall score 70.0/100)");
  assert.equal(rosterScoreTip(cell, { ...g, place: 0 }),
    "MVP - best on this team (overall score 70.0/100)");
});

test("a cell with no rank claims none", () => {
  for (const cell of [null, {}, { badge: "", rank: 0, score: 0 }]) {
    assert.equal(rosterScoreTip(cell, null), `Overall score 0.0/100 - ${BLEND}`);
  }
});
