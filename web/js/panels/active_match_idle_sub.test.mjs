// web/js/panels/active_match_idle_sub.test.mjs
//
// S144-U-830: the Active Match #am-sub line between games names the phase in
// words. Before, renderActiveMatch printed `${MODE} - phase ${phase} - waiting
// for in-game data`, so a closed client read "CLIENT - phase - - waiting for
// in-game data" and a served phase read as the raw LCU enum. Run with
// `node --test`.

import test from "node:test";
import assert from "node:assert";

import { amIdleSubLine, amLiveGameModeLatch } from "./active_match.js";

test("an unread phase with no game mode reads the plain waiting line", () => {
  assert.strictEqual(amIdleSubLine("client", ""), "Waiting for in-game data");
  assert.strictEqual(amIdleSubLine("client", "-"), "Waiting for in-game data");
  assert.strictEqual(amIdleSubLine("-", "-"), "Waiting for in-game data");
  assert.strictEqual(amIdleSubLine(undefined, null), "Waiting for in-game data");
  assert.strictEqual(amIdleSubLine("", ""), "Waiting for in-game data");
});

test("a game mode prefixes the line as the live line names it", () => {
  assert.strictEqual(amIdleSubLine("sr", "ChampSelect"), "SR - Champ select - waiting for in-game data");
  assert.strictEqual(amIdleSubLine("aram", "GameStart"), "ARAM - Game loading - waiting for in-game data");
  assert.strictEqual(amIdleSubLine("ARENA", ""), "ARENA - waiting for in-game data");
  assert.strictEqual(amIdleSubLine("tft", "Reconnect"), "TFT - Reconnecting to the game - waiting for in-game data");
  assert.strictEqual(amIdleSubLine("brawl", "Lobby"), "BRAWL - In the lobby - waiting for in-game data");
});

test("the no-game mode key never reaches the line", () => {
  for (const ph of ["", "None", "Lobby", "Matchmaking", "ReadyCheck"]) {
    assert.ok(!/client/i.test(amIdleSubLine("client", ph)), ph);
  }
  assert.strictEqual(amIdleSubLine("client", "None"), "Not in a game - waiting for in-game data");
  assert.strictEqual(amIdleSubLine("client", "Matchmaking"), "In queue - waiting for in-game data");
  assert.strictEqual(amIdleSubLine("client", "ReadyCheck"), "Match found - waiting for in-game data");
});

test("after a game the line waits for the next game", () => {
  assert.strictEqual(amIdleSubLine("sr", "EndOfGame"), "SR - Game over - waiting for the next game");
  assert.strictEqual(amIdleSubLine("arena", "WaitingForStats"),
    "ARENA - Game over, stats loading - waiting for the next game");
  assert.strictEqual(amIdleSubLine("aram", "PreEndOfGame"),
    "ARAM - Game over, stats loading - waiting for the next game");
  assert.strictEqual(amIdleSubLine("sr", "TerminatedInError"),
    "SR - Game ended with an error - waiting for the next game");
});

test("an unknown phase or mode never prints its raw value", () => {
  assert.strictEqual(amIdleSubLine("client", "SomeNewPhase"), "Between games - waiting for in-game data");
  assert.strictEqual(amIdleSubLine("swarm", "Lobby"), "In the lobby - waiting for in-game data");
  assert.strictEqual(amIdleSubLine("sr", "toString"), "SR - Between games - waiting for in-game data");
  assert.strictEqual(amIdleSubLine("constructor", ""), "Waiting for in-game data");
});

test("no line carries 'phase', a bare dash segment or a CamelCase enum", () => {
  const phases = ["", "-", "None", "Lobby", "Matchmaking", "ReadyCheck", "CheckedIntoTournament",
    "ChampSelect", "GameStart", "InProgress", "Reconnect", "WaitingForStats", "PreEndOfGame",
    "EndOfGame", "TerminatedInError", "Unknown"];
  for (const mode of ["client", "sr", "aram", "arena", "brawl", "tft", "-", ""]) {
    for (const ph of phases) {
      const line = amIdleSubLine(mode, ph);
      assert.ok(!/phase/i.test(line), line);
      assert.ok(line.split(" - ").every((seg) => seg.trim() && seg.trim() !== "-"), line);
      assert.ok(!/\b[A-Z][a-z]+[A-Z][A-Za-z]*\b/.test(line), line);
      assert.ok(/^[\x20-\x7e]+$/.test(line), line);
    }
  }
});

// S144-U-899: a folded queue names the game in place of RC's mode word, as
// the live line does from the feed's gameMode (S144-U-892 / S144-U-894).
test("a folded queue names the game before and after it", () => {
  assert.strictEqual(amIdleSubLine("aram", "Lobby", 2400),
    "ARAM MAYHEM - In the lobby - waiting for in-game data");
  assert.strictEqual(amIdleSubLine("sr", "Matchmaking", 1020),
    "ONE FOR ALL - In queue - waiting for in-game data");
  assert.strictEqual(amIdleSubLine("sr", "ChampSelect", 1900),
    "URF - Champ select - waiting for in-game data");
  assert.strictEqual(amIdleSubLine("aram", "GameStart", 920),
    "PORO KING - Game loading - waiting for in-game data");
  assert.strictEqual(amIdleSubLine("brawl", "EndOfGame", 1400),
    "ULTIMATE SPELLBOOK - Game over - waiting for the next game");
});

test("a queue never renames a mode it was not folded into, nor fills none", () => {
  assert.strictEqual(amIdleSubLine("sr", "Lobby", 420), "SR - In the lobby - waiting for in-game data");
  assert.strictEqual(amIdleSubLine("aram", "Lobby", 450), "ARAM - In the lobby - waiting for in-game data");
  assert.strictEqual(amIdleSubLine("sr", "Lobby", 2400), "SR - In the lobby - waiting for in-game data");
  assert.strictEqual(amIdleSubLine("client", "Lobby", 2400), "In the lobby - waiting for in-game data");
  assert.strictEqual(amIdleSubLine("sr", "Lobby", null), "SR - In the lobby - waiting for in-game data");
  assert.strictEqual(amIdleSubLine("sr", "Lobby", "toString"), "SR - In the lobby - waiting for in-game data");
});

// S144-U-902: after a game the Live Client feed and the lobby are gone, so a
// URF / One for All / ARAM Mayhem game read "BRAWL - Game over" or "ARAM -
// Game over". The live feed's gameMode, latched while the game ran
// (amLiveGameModeLatch), names the game that just ended - only in the
// after-game phases, only where RC folded that mode.
const _NEXT = "waiting for the next game";

test("the latched live gameMode names the game that just ended", () => {
  assert.strictEqual(amIdleSubLine("brawl", "EndOfGame", null, "ULTBOOK"),
    "ULTIMATE SPELLBOOK - Game over - " + _NEXT);
  assert.strictEqual(amIdleSubLine("brawl", "WaitingForStats", null, "ONEFORALL"),
    "ONE FOR ALL - Game over, stats loading - " + _NEXT);
  assert.strictEqual(amIdleSubLine("aram", "PreEndOfGame", null, "KIWI"),
    "ARAM MAYHEM - Game over, stats loading - " + _NEXT);
  assert.strictEqual(amIdleSubLine("brawl", "TerminatedInError", null, " urf "),
    "URF - Game ended with an error - " + _NEXT);
  // the game that ended wins over a lobby's queue
  assert.strictEqual(amIdleSubLine("brawl", "EndOfGame", 1400, "URF"),
    "URF - Game over - " + _NEXT);
});

test("the latched gameMode never names a phase before a game, nor an unfolded mode", () => {
  assert.strictEqual(amIdleSubLine("brawl", "Lobby", null, "URF"),
    "BRAWL - In the lobby - waiting for in-game data");
  assert.strictEqual(amIdleSubLine("brawl", "GameStart", null, "URF"),
    "BRAWL - Game loading - waiting for in-game data");
  assert.strictEqual(amIdleSubLine("sr", "EndOfGame", null, "URF"), "SR - Game over - " + _NEXT);
  assert.strictEqual(amIdleSubLine("aram", "EndOfGame", null, "URF"), "ARAM - Game over - " + _NEXT);
  assert.strictEqual(amIdleSubLine("brawl", "EndOfGame", null, "GAMEMODEX"), "BRAWL - Game over - " + _NEXT);
  assert.strictEqual(amIdleSubLine("brawl", "EndOfGame", null, "CLASSIC"), "BRAWL - Game over - " + _NEXT);
  assert.strictEqual(amIdleSubLine("client", "EndOfGame", null, "URF"), "Game over - " + _NEXT);
  for (const junk of [null, undefined, "", "-", 7, {}, ["URF"], "toString"]) {
    assert.strictEqual(amIdleSubLine("brawl", "EndOfGame", null, junk), "BRAWL - Game over - " + _NEXT);
  }
  // with no latched word the queue still names it (S144-U-899)
  assert.strictEqual(amIdleSubLine("brawl", "EndOfGame", 1400, ""),
    "ULTIMATE SPELLBOOK - Game over - " + _NEXT);
});

test("the latch holds one game's gameMode from InProgress into its after-game phases", () => {
  const memo = {};
  assert.strictEqual(amLiveGameModeLatch(memo, "brawl", "InProgress", "URF"), "URF");
  // a feed blink mid-game keeps the word; so do a Reconnect and an LCU blink
  assert.strictEqual(amLiveGameModeLatch(memo, "brawl", "InProgress", null), "URF");
  assert.strictEqual(amLiveGameModeLatch(memo, "brawl", "Reconnect", null), "URF");
  assert.strictEqual(amLiveGameModeLatch(memo, "brawl", "", null), "URF");
  assert.strictEqual(amLiveGameModeLatch(memo, "brawl", "-", null), "URF");
  for (const ph of ["WaitingForStats", "PreEndOfGame", "EndOfGame", "TerminatedInError"]) {
    assert.strictEqual(amLiveGameModeLatch(memo, "brawl", ph, null), "URF", ph);
  }
  // a different served mode is not the same game
  assert.strictEqual(amLiveGameModeLatch(memo, "sr", "EndOfGame", null), "");
  assert.strictEqual(amLiveGameModeLatch(memo, "BRAWL", "EndOfGame", null), "URF");
});

test("any phase that starts a new game releases the latch", () => {
  for (const ph of ["None", "Lobby", "Matchmaking", "ReadyCheck", "CheckedIntoTournament",
    "ChampSelect", "GameStart", "SomeNewPhase"]) {
    const memo = {};
    amLiveGameModeLatch(memo, "brawl", "InProgress", "ONEFORALL");
    assert.strictEqual(amLiveGameModeLatch(memo, "brawl", ph, null), "", ph);
    assert.strictEqual(amLiveGameModeLatch(memo, "brawl", "EndOfGame", null), "", ph);
  }
  // a new game's own gameMode replaces the last one; a new mode with none is empty
  const memo = {};
  amLiveGameModeLatch(memo, "brawl", "InProgress", "URF");
  assert.strictEqual(amLiveGameModeLatch(memo, "brawl", "InProgress", "ULTBOOK"), "ULTBOOK");
  assert.strictEqual(amLiveGameModeLatch(memo, "aram", "InProgress", null), "");
  assert.strictEqual(amLiveGameModeLatch(memo, "aram", "EndOfGame", null), "");
  // a junk gameMode is never latched
  const m2 = {};
  for (const junk of [7, {}, ["URF"], "  "]) {
    assert.strictEqual(amLiveGameModeLatch(m2, "brawl", "InProgress", junk), "", String(junk));
  }
});
