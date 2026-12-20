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

// A game id as a number, or NaN when the value is not one. Only a number or a
// decimal-digit string (surrounding whitespace tolerated, matching gep_args.js
// idArg) is read; callers then test membership in a frozen id list. Nothing
// else is Number()-coerced: Number([28164]), Number("0x6E04") and
// Number("2.8164e4") are all 28164, and Number(Symbol()) or a null-prototype
// object THROWS (S144-T-2787).
function toGameId(v) {
  if (typeof v === "number") return v;
  if (typeof v === "string" && /^\s*[0-9]{1,15}\s*$/.test(v)) return Number(v);
  return NaN;
}

// A game id (or any value) for an error or log message, never throwing (a
// Symbol or a null-prototype object cannot be "+"-concatenated). Exported for
// main.js, whose handlers log the id they were given.
export function describeId(v) {
  if (typeof v === "number" || typeof v === "string") return JSON.stringify(v);
  return "<" + (v === null ? "null" : typeof v) + ">";
}

// The canonical spelling a feature name is compared under, so a respelled
// forbidden name ("Roster", " augments ") is still caught (S144-T-2788).
function canon(f) {
  return f.trim().toLowerCase();
}

// A feature list: a real array of non-blank strings, else throw. Nothing that
// merely has an includes() method is trusted (S144-T-2788).
function featureList(features, who) {
  if (!Array.isArray(features)) {
    throw new Error("rc-gep: " + who + " must be an array of feature names, got " + describeId(features));
  }
  for (const f of features) {
    if (typeof f !== "string" || !f.trim()) {
      throw new Error("rc-gep: " + who + " holds a non-name entry " + describeId(f));
    }
  }
  return features;
}

// Throw when a list names a forbidden feature (any spelling) or a feature
// outside the allowed set (an allowlist, not only a blocklist: a feature no
// consumer reads is pure intake, S144-T-2788).
function checkFeatures(features, who, forbidden, allowed) {
  const list = featureList(features, who);
  for (const f of list) {
    if (forbidden.includes(canon(f))) {
      throw new Error("rc-gep: " + who + " must never include " + canon(f));
    }
  }
  for (const f of list) {
    if (!allowed.includes(f)) {
      throw new Error("rc-gep: " + who + " may name only " + allowed.join(", ") + ", never " + JSON.stringify(f));
    }
  }
  return list;
}

// TFT game ids recognised by Overwolf GEP. RC-GEP enables ONLY these; any other
// detected game is ignored (fail closed).
// RM-2166, verified 2026-12-08 against Overwolf's own pages: the ow-electron
// TFT page says "TFT and TFT PBE have their own Game IDs (28164 and 28162),
// separate from LOL" (https://dev.overwolf.com/ow-electron/live-game-data-gep/
// supported-games/teamfight-tactics); the live status feed
// https://game-events-status.overwolf.com/gamestatus_prod.json names 28164 =
// "Teamfight Tactics", 28162 = "Teamfight Tactics PBE", 5426 = "League of
// Legends" (NOT TFT, never in this list; see the League section below). 21570 appears there only as
// "Teamfight Tactics Set 17" (state 0), is on no docs page, and was removed
// from this list as unconfirmed.
export const TFT_GAME_IDS = Object.freeze([28164, 28162]);

export function isTftGameId(gameId) {
  // A numeric string game id from an event still matches; nothing else is
  // coerced (toGameId).
  return TFT_GAME_IDS.includes(toGameId(gameId));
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

// Fail loud if a features list is not an array of names, names a forbidden
// feature in any spelling, or names a feature outside FEATURES. Runs at module
// load below (so a careless edit fails in every test that imports FEATURES) and
// in main.js wireGep on its features override; exported so a test can prove
// the guard throws.
export function assertFeaturesSafe(features) {
  checkFeatures(features, "FEATURES", FORBIDDEN_FEATURES, FEATURES);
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

// ---------------------------------------------------------------------------
// League of Legends (s185 C33): the user's OWN post-game review only.
//
// Kept apart from TFT_GAME_IDS / FEATURES so the TFT path is unchanged. The
// IN-GAME League id is enabled with LOL_FEATURES; the League LAUNCHER id is
// enabled with EXACTLY one feature, end_game (s185 C36 decision,
// docs/AMBERSTONE_PUBLIC_APP.md section 3): post-game data about the user's
// own finished match. No champ-select, lobby, queue or live in-game display
// feature is ever subscribed (2a RULING C: no live League surface; post-game
// own data only). 5426 = "League of Legends" in the live status feed and on the
// ow-electron League page
// (https://dev.overwolf.com/ow-electron/live-game-data-gep/supported-games/
// league-of-legends).
// ---------------------------------------------------------------------------
export const LOL_GAME_IDS = Object.freeze([5426]);

export function isLolGameId(gameId) {
  return LOL_GAME_IDS.includes(toGameId(gameId));
}

// The minimum feature set for the fields renderLolReview already reads
// (rc-gep/renderer/lol_model.js):
//   live_client_data  active_player names + fullRunes (lol_model.js:151-154,
//                     :367-368), the own all_players row: championName,
//                     position, items, summonerSpells, scores, level, runes
//                     (:191-194, :216, :232, :389-392, :404-447), events incl.
//                     GameEnd for result and duration (:272-276, :326, :415),
//                     game_data.gameTime to stamp the snapshots (:197-204)
//   matchState        queueId for the queue label (:424, :430; gameMode is
//                     unreliable per Overwolf), matchId, and the matchEnd event
// Fields lol_model reads only from the launcher end_game feature (gold,
// damage, the "At a glance" facts) come from LOL_LAUNCHER_FEATURES below.
export const LOL_FEATURES = Object.freeze(["live_client_data", "matchState"]);

// The info keys the League recorder accepts per feature; every other key is
// dropped at ingest (live_client_data.port is a local client port, never kept).
export const LOL_INFO_KEYS = Object.freeze({
  live_client_data: Object.freeze(["active_player", "all_players", "events", "game_data"]),
  matchState: Object.freeze(["queueId", "matchId", "matchStarted"]),
});

// Features the in-game League id may NEVER subscribe: champ-select / lobby /
// launcher (game_flow, lcu_info, end_game, lobby_info, champ_select), other players
// (summoner_info carries rank; teams is the whole roster; team_frames carries
// ally ultimate cooldowns; chat), jungle timers, and augments (operator rule).
export const LOL_FORBIDDEN_FEATURES = Object.freeze([
  "augments",
  "champ_select",
  "lobby_info",
  "game_flow",
  "lcu_info",
  "end_game",
  "summoner_info",
  "teams",
  "team_frames",
  "chat",
  "jungle_camps",
]);

// Same shape as assertFeaturesSafe: an array of names, no forbidden feature in
// any spelling, nothing outside LOL_FEATURES.
export function assertLolFeaturesSafe(features) {
  checkFeatures(features, "LOL_FEATURES", LOL_FORBIDDEN_FEATURES, LOL_FEATURES);
}
assertLolFeaturesSafe(LOL_FEATURES);

// ---------------------------------------------------------------------------
// League LAUNCHER (s185 C36): end_game only.
//
// lol_end_game_stats (category end_game_lol) is the only GEP source of gold,
// damage and the "At a glance" facts, and it lives only on the launcher id
// (https://dev.overwolf.com/ow-electron/live-game-data-gep/supported-games/
// league-of-legends-launcher; the live status feed names the launcher 10902).
// It is post-game data about the user's own finished match. The launcher's
// other features (game_flow, summoner_info, champ_select, lobby_info,
// lcu_info, game_info, clash, chat) stay barred: they are champ select, lobby,
// queue control or session data. Only lol_end_game_stats is read; the
// league_points key (rank) and the TFT / Arena end-game keys are dropped.
// ---------------------------------------------------------------------------
export const LOL_LAUNCHER_GAME_ID = 10902;
export const LOL_LAUNCHER_FEATURES = Object.freeze(["end_game"]);
export const LOL_LAUNCHER_INFO_KEYS = Object.freeze({
  end_game: Object.freeze(["lol_end_game_stats"]),
});

export function isLolLauncherGameId(gameId) {
  return toGameId(gameId) === LOL_LAUNCHER_GAME_ID;
}

// The feature list wireLolGep registers for a detected game id, or null when
// the League side registers nothing for it.
export function lolFeaturesFor(gameId) {
  if (isLolGameId(gameId)) return LOL_FEATURES;
  if (isLolLauncherGameId(gameId)) return LOL_LAUNCHER_FEATURES;
  return null;
}

// The League registration guard. The launcher may register ONLY ["end_game"]
// (any other launcher feature throws, and so does an empty list); end_game on
// any other id throws; the in-game id keeps the LOL_FORBIDDEN_FEATURES list;
// any other id is not the League side's to register. A missing list is an
// empty one; anything else that is not an array of names throws, and so does an
// empty in-game list (S144-T-2789: a non-array used to pass as [] on the
// in-game id and reach setRequiredFeatures unchanged). Runs at module load
// below and again inside wireLolGep before every setRequiredFeatures call.
export function assertLolRegistrationSafe(gameId, features) {
  const list = featureList(features == null ? [] : features, "a League registration");
  if (isLolLauncherGameId(gameId)) {
    if (!list.length) throw new Error("rc-gep: the League launcher registers end_game only, got none");
    for (const f of list) {
      if (!LOL_LAUNCHER_FEATURES.includes(f)) {
        throw new Error("rc-gep: the League launcher may register end_game only, never " + f);
      }
    }
    return;
  }
  if (list.some((f) => canon(f) === "end_game")) {
    throw new Error("rc-gep: end_game may be registered on the League launcher only, never on game " + describeId(gameId));
  }
  if (isLolGameId(gameId)) {
    if (!list.length) throw new Error("rc-gep: the in-game League id registers LOL_FEATURES, got none");
    assertLolFeaturesSafe(list);
    return;
  }
  throw new Error("rc-gep: game " + describeId(gameId) + " is not a League id the League side registers");
}
assertLolRegistrationSafe(LOL_GAME_IDS[0], LOL_FEATURES);
assertLolRegistrationSafe(LOL_LAUNCHER_GAME_ID, LOL_LAUNCHER_FEATURES);
