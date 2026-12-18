// web/js/lib/tft_round_hold.test.mjs
//
// S144-U-1010: the TFT round-file values ride out an LCU blink. With no LCU
// snapshot the server cannot tell that the TFT client is in a match, so it
// serves liveclient {} and the raw coach file: no board, no lobby, no
// placement. holdTftRound answers such a row with the last round file for at
// most FEED_HOLD_MS, inside the same match.
// Synthetic values only (RM-906). ASCII only. Run with `node --test`.

import test from "node:test";
import assert from "node:assert";

import { holdTftRound, isLiveGame, FEED_HOLD_MS } from "./live_directive_gate.js";

const PLAYERS = [{ standing: 1, health: 83, you: false }, { standing: 2, health: 78, you: true }];
const BOARD = [{ name: "Yunara", star: 1, items: [] }];
const AS_OF = { game_s: 1047, clock: "17:27" };

function live(over = {}) {
  return {
    mode_key: "tft",
    lcu: { phase: "InProgress" },
    liveclient: {
      game_mode: "TFT", source: "tft_standalone", game_time_s: 1086, hp: 78,
      standing: 2, players_alive: 8, board: BOARD, players: PLAYERS, as_of: AS_OF,
    },
    coach: {
      mode: "tft", stage_round: "3-5", level: 7, health: 78, hp: 78, standing: 2,
      players_alive: 8, tft_board: BOARD, tft_players: PLAYERS, tft_as_of: AS_OF,
      game_time_s: 1074, tft_live: { source: "tft_standalone", eog: true },
    },
    ...over,
  };
}

function blink(coach = {}, over = {}) {
  return {
    mode_key: "tft",
    lcu: {},
    liveclient: {},
    coach: {
      mode: "tft", stage_round: "3-5", level: 7, health: 78, game_time_s: 1074,
      tft_live: { source: "none", eog: false }, ...coach,
    },
    ...over,
  };
}

// A definite phase out of the match forgets the last test's row.
const reset = () => holdTftRound({ mode_key: "client", lcu: { phase: "None" } }, 0);

test("a blink keeps the board, the lobby, the placement and the live block", () => {
  reset();
  const row = live();
  assert.strictEqual(holdTftRound(row, 1000), row, "a live row is handed back as it is");
  const served = blink();
  const before = JSON.stringify(served);
  const got = holdTftRound(served, 1500);
  assert.deepStrictEqual(got.liveclient, row.liveclient);
  assert.deepStrictEqual(got.coach.tft_board, BOARD);
  assert.deepStrictEqual(got.coach.tft_players, PLAYERS);
  assert.deepStrictEqual(got.coach.tft_as_of, AS_OF);
  assert.strictEqual(got.coach.standing, 2);
  assert.strictEqual(got.coach.tft_live.source, "none", "provenance stays the server's");
  assert.deepStrictEqual(got.lcu, {}, "the phase is not invented");
  assert.strictEqual(JSON.stringify(served), before, "the served row is not mutated");
});

test("a fresh coach write wins over the held values", () => {
  reset();
  holdTftRound(live(), 1000);
  const got = holdTftRound(blink({ level: 8, health: 60, hp: 60 }), 1500);
  assert.strictEqual(got.coach.level, 8);
  assert.strictEqual(got.coach.health, 60);
  assert.strictEqual(got.coach.hp, 60);
});

test("an earlier game's coach file never comes back through the blink", () => {
  reset();
  const row = live();
  row.coach = { mode: "tft", coach_stale: true, hp: 78, health: 78, tft_players: PLAYERS };
  holdTftRound(row, 1000);
  const got = holdTftRound(blink({ stage_round: "6-1", level: 9 }), 1500);
  assert.strictEqual(got.coach.stage_round, undefined);
  assert.strictEqual(got.coach.level, undefined);
  assert.deepStrictEqual(got.coach.tft_players, PLAYERS);
});

test("the hold ends FEED_HOLD_MS after the last live row, and a blink never renews it", () => {
  reset();
  holdTftRound(live(), 1000);
  assert.notDeepStrictEqual(holdTftRound(blink(), 1000 + FEED_HOLD_MS - 1).liveclient, {});
  const late = blink();
  assert.strictEqual(holdTftRound(late, 1000 + FEED_HOLD_MS), late);
  const back = blink();
  assert.strictEqual(holdTftRound(back, 500), back, "a clock that stepped back holds nothing");
});

test("a definite phase with no live block ends the hold", () => {
  for (const phase of ["EndOfGame", "None", "ChampSelect", "GameStart", "InProgress", "Reconnect"]) {
    reset();
    holdTftRound(live(), 1000);
    const row = blink({}, { lcu: { phase } });
    assert.strictEqual(holdTftRound(row, 1100), row, phase);
    const after = blink();
    assert.strictEqual(holdTftRound(after, 1200), after, `${phase}, then a blink`);
  }
});

test("a live row with no round file yet holds nothing, and drops the last one", () => {
  reset();
  holdTftRound(live(), 1000);
  holdTftRound(live({ liveclient: { source: "tft_standalone", game_time_s: 5 } }), 1100);
  const row = blink();
  assert.strictEqual(holdTftRound(row, 1200), row);
});

test("another mode is never touched, and a League row never gets a TFT block", () => {
  reset();
  holdTftRound(live(), 1000);
  const sr = { mode_key: "sr", lcu: {}, liveclient: {}, coach: {} };
  assert.strictEqual(holdTftRound(sr, 1100), sr);
});

test("the B4 gate reads the held row as the live game it is", () => {
  reset();
  holdTftRound(live(), 1000);
  assert.strictEqual(isLiveGame(blink(), 1500), false, "premise: the bare row opens the gate");
  assert.strictEqual(isLiveGame(holdTftRound(blink(), 1500), 1500), true);
});

test("garbage comes back as it went in", () => {
  reset();
  for (const bad of [null, undefined, 7, "x", {}]) assert.strictEqual(holdTftRound(bad, 1), bad);
  holdTftRound(live(), 1000);
  const noCoach = blink();
  noCoach.coach = null;
  assert.deepStrictEqual(holdTftRound(noCoach, 1100).coach.tft_board, BOARD);
});
