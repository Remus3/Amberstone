// web/js/panels/active_match_idle_sub.test.mjs
//
// S144-U-830: the Active Match #am-sub line between games names the phase in
// words. Before, renderActiveMatch printed `${MODE} - phase ${phase} - waiting
// for in-game data`, so a closed client read "CLIENT - phase - - waiting for
// in-game data" and a served phase read as the raw LCU enum. Run with
// `node --test`.

import test from "node:test";
import assert from "node:assert";

import { amIdleSubLine } from "./active_match.js";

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
