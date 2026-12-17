// web/js/lib/match_family.js
//
// S144-U-911: a finished game's family - "sr", "aram" or "arena" - for the
// Post Game Review (panels/last_match.js) and the archived review
// (panels/historical_pgr.js). Both hand-rolled it: ARAM was queue 450 / 2400
// or game mode ARAM / KIWI, Arena queue 1700 / 1710 / 1750 or CHERRY (the
// result pill skipped CHERRY). So a 720 ARAM Clash, 920 Poro King or ARAM
// Mayhem-variant (2401 / 2403 / 2405 / 2410 / 2450) game with a blank stored
// game mode read as SR, and with no map id drew the Rift's pit rows.
//
// The queue id is read from the core-pinned family table (lib/cs_adaptation.js
// CS_ADAPT_MODE, held equal to core/queue_modes.py) through lib/queue_names.js
// queueIdOf (a positive safe integer or its plain decimal string), the same
// read as lib/ds_queue_mode.js. The stored game mode stays a fallback with the
// words the old checks used (ARAM / KIWI, CHERRY), trimmed, any case; as before
// it is an OR with the queue, ARAM first. Anything else - a rotating Rift queue,
// an unknown id, junk - is "sr". Pure, no DOM, never throws. ASCII only.
//
// S144-U-912: the text may also be the store row's own mode word
// (core/match_db.py: SR / ARAM / ARENA / BRAWL / TFT), which
// last_match.js _pgrInferMode falls back to. ARENA is that store's Arena word,
// read as Arena the way dashboard/builders_last_match.py _is_arena_game reads
// it; before, it read "sr" and the PGR card asked for the SR profile.

import { CS_ADAPT_MODE } from "./cs_adaptation.js";
import { queueIdOf } from "./queue_names.js";

const _ARAM_GAME_MODES = Object.freeze(["ARAM", "KIWI"]);
const _ARENA_GAME_MODES = Object.freeze(["CHERRY", "ARENA"]);

function _queueFamily(queueId) {
  const q = queueIdOf(queueId);
  if (q === null || !Object.prototype.hasOwnProperty.call(CS_ADAPT_MODE, q)) return "";
  const fam = CS_ADAPT_MODE[q];
  return typeof fam === "string" ? fam : "";
}

function _gameModeWord(gameMode) {
  return typeof gameMode === "string" ? gameMode.trim().toUpperCase() : "";
}

export function matchFamily(queueId, gameMode) {
  const fam = _queueFamily(queueId);
  const gm = _gameModeWord(gameMode);
  if (fam === "aram" || _ARAM_GAME_MODES.includes(gm)) return "aram";
  if (fam === "arena" || _ARENA_GAME_MODES.includes(gm)) return "arena";
  return "sr";
}
