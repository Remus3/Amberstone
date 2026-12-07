// rc-gep/src/features.js
//
// PURE module. No electron, no ow-electron import - the testable core of what
// RC-GEP asks Overwolf GEP for and the TFT game ids it will enable.
//
// First principle: RC-GEP is a READ-ONLY coaching feed. It NEVER requests or
// forwards augment data (operator rule, s182). The FEATURES list below is the
// single source of truth for setRequiredFeatures(); it deliberately EXCLUDES
// the GEP "augments" feature. The scrub.js choke point is the second line of
// defence that drops augment fields if Overwolf ever folds them into another
// feature's payload.
//
// ASCII only. No em/en dashes, no smart quotes (RC CLAUDE.md hard rule).

"use strict";

// TFT game ids recognised by Overwolf GEP. RC-GEP enables ONLY these; any other
// detected game is ignored. 21570 = TFT (live), 28164 / 28162 = TFT variant /
// mobile client ids carried in the ow-electron GEP docs for the TFT package.
export const TFT_GAME_IDS = Object.freeze([21570, 28164, 28162]);

export function isTftGameId(gameId) {
  // Coerce to Number so a string game id from an event still matches.
  const n = Number(gameId);
  return TFT_GAME_IDS.includes(n);
}

// The GEP required-features RC-GEP subscribes to. EXCLUDES "augments" on
// purpose (see header). Each key is a GEP TFT feature name; the mapping notes
// below document which info updates each one produces and which fields RC uses.
export const FEATURES = Object.freeze([
  "game_flow",
  "lcu_info",
  "summoner_info",
  "lobby_info",
  "game_info",
  "me",
  "roster",
  "store",
  "board",
  "bench",
  "carousel",
  "match_info",
  "match_stats",
  "end_game",
]);

// Belt and braces: assert at module load that augments never slips into the
// list, so a careless edit fails loud in every test that imports FEATURES.
if (FEATURES.includes("augments")) {
  throw new Error("rc-gep: FEATURES must never include augments");
}

// ---------------------------------------------------------------------------
// Normalised-shape mapping notes.
//
// This is a REFERENCE for the RC-side normaliser (built later, server-side),
// not executable mapping. It documents, per GEP info key, the field RC cares
// about and the normalised name RC will store it under. Keys that do not
// appear here are forwarded (after scrub) but are not yet consumed by RC.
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

  // feature "roster": the lobby of opponents.
  // roster.player_status carries each opponent's name / health / level / rank.
  "roster.player_status": "player_status",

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
