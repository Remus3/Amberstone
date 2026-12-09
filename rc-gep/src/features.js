// rc-gep/src/features.js
//
// PURE module. No electron, no ow-electron import - the testable core of what
// RC-GEP asks Overwolf GEP for and the TFT game ids it will enable.
//
// First principle: RC-GEP is a READ-ONLY coaching feed. It NEVER requests or
// forwards augment data (operator rule, s182) and never requests the opponent
// "roster" feature (RM-2161). The FEATURES list below is the single source of
// truth for setRequiredFeatures(); it deliberately EXCLUDES both. The scrub.js
// choke point is the second line of defence: it drops augment fields and
// forwards only info keys named in INFO_MAP.
//
// ASCII only. No em/en dashes, no smart quotes (RC CLAUDE.md hard rule).

"use strict";

// TFT game ids recognised by Overwolf GEP. RC-GEP enables ONLY these; any other
// detected game is ignored (fail closed).
// RM-2166, verified 2026-12-08 against Overwolf's own pages: the ow-electron
// TFT page says "TFT and TFT PBE have their own Game IDs (28164 and 28162),
// separate from LOL" (https://dev.overwolf.com/ow-electron/live-game-data-gep/
// supported-games/teamfight-tactics); the live status feed
// https://game-events-status.overwolf.com/gamestatus_prod.json names 28164 =
// "Teamfight Tactics", 28162 = "Teamfight Tactics PBE", 5426 = "League of
// Legends" (NOT TFT, never enabled here). 21570 appears there only as
// "Teamfight Tactics Set 17" (state 0), is on no docs page, and was removed
// from this list as unconfirmed.
export const TFT_GAME_IDS = Object.freeze([28164, 28162]);

export function isTftGameId(gameId) {
  // Coerce to Number so a string game id from an event still matches.
  const n = Number(gameId);
  return TFT_GAME_IDS.includes(n);
}

// The GEP required-features RC-GEP subscribes to. EXCLUDES "augments" and
// "roster" on purpose (see header and assertFeaturesSafe). Trimmed (RM-2161,
// docs/AMBERSTONE_PUBLIC_APP.md 2a RULING A) to the features that feed an
// INFO_MAP key below: nothing consumes a game event by name today, and
// game_flow / lcu_info / summoner_info / lobby_info / game_info / match_stats
// fed no INFO_MAP key (lobby_info names the other players; lcu_info and
// summoner_info carry session secrets). Each key is a GEP TFT feature name; the
// mapping notes below document which info updates each one produces.
export const FEATURES = Object.freeze([
  "me",
  "store",
  "board",
  "bench",
  "carousel",
  "match_info",
  "end_game",
]);

// Features that may NEVER be subscribed. augments: operator rule (s182).
// roster: the opponent roster is the raw feed of an opponent tracker, which the
// TFT policy bars (2a RULING A, RM-2161).
const FORBIDDEN_FEATURES = Object.freeze(["augments", "roster"]);

// Fail loud if a features list names a forbidden feature. Runs at module load
// below, so a careless edit fails in every test that imports FEATURES; exported
// so a test can prove the guard throws.
export function assertFeaturesSafe(features) {
  for (const bad of FORBIDDEN_FEATURES) {
    if (features.includes(bad)) {
      throw new Error("rc-gep: FEATURES must never include " + bad);
    }
  }
}
assertFeaturesSafe(FEATURES);

// ---------------------------------------------------------------------------
// Normalised-shape mapping notes.
//
// This is a REFERENCE for the RC-side normaliser (built later, server-side),
// not executable mapping. It documents, per GEP info key, the field RC cares
// about and the normalised name RC will store it under. It is ALSO the
// forwarding allowlist (RM-2161): scrub.js forwards an info update only when
// its "<feature>.<key>" is a key of INFO_MAP; every other info key is dropped.
//
// GEP delivers info as "new-info-update" events ({ feature, key, value, ... })
// and gameplay pulses as "new-game-event" events ({ name, data, ... }). Values
// arrive as JSON strings in classic GEP and as objects in ow-electron GEP; the
// RC normaliser parses a string value with JSON.parse before reading it.
// ---------------------------------------------------------------------------
export const INFO_MAP = Object.freeze({
  // feature "me": the local player's economy and life.
  "me.gold": "gold",
  "me.xp": "xp", // GEP "xp" carries the level; RC reads level = xp.level.
  "me.level": "level",
  "me.health": "health",

  // feature "board": the player's active units on the hex board.
  // board.board_pieces is an array; each piece carries:
  //   name     -> champion id
  //   level    -> star level (1..3+); NOT the player level
  //   item_1, item_2, item_3 -> equipped item ids (absent slot = absent, not 0)
  //   traits[] -> UE5 client only; older clients omit it (absent, not empty 0)
  "board.board_pieces": "board_pieces",

  // feature "bench": units sitting on the bench (same piece shape as board).
  "bench.bench_pieces": "bench_pieces",

  // feature "store": the current shop roll.
  // store.shop_pieces is an array of offered champions (name, cost, tier).
  "store.shop_pieces": "shop_pieces",

  // feature "match_info": round and stage context.
  //   round_type.stage  -> e.g. "2-1" stage/round label
  //   round_outcome     -> win / loss for the just-finished combat round
  "match_info.round_type": "round_type",
  "match_info.round_outcome": "round_outcome",

  // feature "carousel": shared-draft / carousel state (units available to grab).
  "carousel.carousel": "carousel",

  // feature "end_game": post-match summary.
  // end_game.tft_end_game_stats -> placement, damage, gold spent, etc.
  "end_game.tft_end_game_stats": "end_game_stats",
});

// GEP info keys whose level field is the STAR level of a unit, kept distinct
// from the player level, so the RC normaliser never conflates the two.
export const STAR_LEVEL_KEYS = Object.freeze(["board_pieces", "bench_pieces"]);
