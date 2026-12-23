// RM-2242: what the TFT match page's rounds pane says for one /api/tft/live.
import test from "node:test";
import assert from "node:assert/strict";
import { tftRoundsView, tftRoundWords } from "./tft_match.js";

const doc = (series, over) => ({ match: { in_progress: true, ...over }, series });
const row = (over) => ({ round_seq: 1, stage: null, round: null, label: null,
  hp_start: null, hp_end: null, gold_start: null, level: null, verdict: null, ...over });

test("no game, a finished game and a torn answer all wait, and never throw", () => {
  for (const d of [null, "x", [], {}, { match: null }, doc(null), doc([null, 3]),
    doc([row()], { in_progress: false }), doc([row()], { in_progress: "yes" })]) {
    const v = tftRoundsView(d);
    assert.deepEqual(v.rounds, []);
    assert.match(v.empty, /^Rounds appear after/);
  }
});

test("a round is named by its label, then its stage, then its number", () => {
  const v = tftRoundsView(doc([row({ label: "2-1" }), row({ stage: 3, round: 2 }),
    row({ round_seq: 7 }), row({ round_seq: null })]));
  assert.deepEqual(v.rounds.map((r) => r.label), ["2-1", "3-2", "7", "?"]);
});

test("values outside the game's range are not values", () => {
  const [r] = tftRoundsView(doc([row({ hp_start: 101, gold_start: -1, level: 12 })])).rounds;
  assert.equal(tftRoundWords(r), "Round 1, HP not recorded, gold not recorded");
});

test("the key says when gold was never recorded", () => {
  assert.match(tftRoundsView(doc([row({ hp_start: 50 })])).key, /Gold per round is not recorded/);
  const v = tftRoundsView(doc([row({ hp_start: 50, gold_start: 0, level: 4 })]));
  assert.match(v.key, /gold at the start of the round/);
  assert.equal(tftRoundWords(v.rounds[0]), "Round 1, 50 HP, 0 gold, level 4");
});
