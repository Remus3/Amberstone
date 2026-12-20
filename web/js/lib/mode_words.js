// web/js/lib/mode_words.js
//
// S144-U-895: the one map from a mode RC FOLDED to the name of the game the
// player was in. RC folds several Riot modes into one of its own
// (core/game_snapshot.py mode_from_game_mode_string; performance_tracker.py
// stores the same fold as the match row's mode):
//   - ARAM Mayhem (gameMode KIWI, queue 2400) into ARAM;
//   - the rotating modes (URF / ARURF / ONEFORALL / NEXUSBLITZ / ULTBOOK /
//     GAMEMODEX) into its own BRAWL - which is also the name of a DIFFERENT
//     Riot mode RC never touches (core/game_snapshot.py FORBIDDEN_GAME_MODES).
// So a surface that prints only the folded mode names a game the player was
// not in ("BRAWL" for a URF game). The game's own gameMode (the Live Client
// gameData.gameMode, or the LCU match detail's gameMode) refines the word.
//
// The words are the queue names lib/queue_names.js QUEUE_NAMES holds,
// upper-cased (S144-U-901: one table for champ select, Replay and these).
// GAMEMODEX has no game name RC tracks and keeps the folded word. First used by active_match.js amLiveSubLine
// (S144-U-892 / S144-U-894), now shared with the Post Game Review.

import { QUEUE_NAMES, queueIdOf } from "./queue_names.js";

const _FOLDED_GAME_MODE = Object.freeze({
  aram: Object.freeze({ KIWI: "ARAM MAYHEM" }),
  brawl: Object.freeze({
    URF: "URF",
    ARURF: "ARURF",
    ONEFORALL: "ONE FOR ALL",
    NEXUSBLITZ: "NEXUS BLITZ",
    ULTBOOK: "ULTIMATE SPELLBOOK",
  }),
});

function _token(v) {
  const s = typeof v === "string" ? v.trim() : "";
  return s && s !== "-" ? s : "";
}

// The name of the game for a folded mode, or "" when there is none: the mode
// is not one RC folds, or the gameMode is not a token folded into it. A
// gameMode never renames a mode it was not folded from, and never fills a
// missing mode. Both inputs are read case-insensitively and trimmed; any
// non-string is "".
export function foldedModeWord(mode, gameMode) {
  const m = _token(mode).toLowerCase();
  if (!Object.prototype.hasOwnProperty.call(_FOLDED_GAME_MODE, m)) return "";
  const folds = _FOLDED_GAME_MODE[m];
  const gm = _token(gameMode).toUpperCase();
  return Object.prototype.hasOwnProperty.call(folds, gm) ? folds[gm] : "";
}

// S144-U-899: the pre-game half. Before a game RC's mode is derived from the
// LCU queue id (dashboard/_state_builder.py _preflip_mode_from_lcu over
// core/queue_modes.py QUEUE_ID_TO_MODE_KEY), which folds too: Poro King and
// the ARAM Mayhem set into "aram", the rotating queues into "sr". In game and
// after it RC routes the rotating queues to its own "brawl". So the
// between-games line read "ARAM" for a Mayhem lobby and "SR" / "BRAWL" for a
// One for All one. The queue id refines the word only where that queue folds
// into that mode; the words are the live line's (foldedModeWord above), and
// 900 / 1900 are ARURF / URF as core/queue_modes.py and the Replay list name
// them. Pinned against core/queue_modes.py by
// tests/snapshot_panels/test_am_sub_idle_queue_words_s144u899.py. S144-U-901:
// the words are QUEUE_NAMES' (lib/queue_names.js), upper-cased; this table
// only says which queue folds into which mode.
const _ROTATING = [900, 1020, 1400, 1900];
const _MAYHEM_SET = [2400, 2401, 2403, 2405, 2410, 2450];

// S144-T-2760: built at import, so a throw here fails every importer
// (main.js included) and blanks the whole dashboard. A queue QUEUE_NAMES does
// not name with a string is left out instead: foldedQueueWord gives "" for it
// and the caller keeps its plain mode word. mode_words.test.mjs pins that the
// shipped table names every queue listed here, so this never hides a gap.
function _words(ids) {
  const rows = Object.create(null);
  for (const q of ids) {
    const name = QUEUE_NAMES[q];
    const word = typeof name === "string" ? name.trim().toUpperCase() : "";
    if (word) rows[q] = word;
  }
  return Object.freeze(rows);
}

export const FOLDED_QUEUE_WORDS = Object.freeze({
  sr: _words(_ROTATING),
  aram: _words([920, ..._MAYHEM_SET]),
  // Nexus Blitz (1300) has no pre-game mode in core/queue_modes.py, so it is
  // named only once RC reads the game as "brawl".
  brawl: _words([..._ROTATING, 1300]),
});

function _obj(v) {
  return v && typeof v === "object" && !Array.isArray(v) ? v : null;
}

// S144-T-2759: Python truthiness, because the server decides a lobby is
// custom with `not lobby.get("is_custom")` (_preflip_mode_from_lcu). The LCU
// shape emits a bool today (lcu/snapshot_shape.py); any other value must still
// read the same on both sides. Falsy: missing, null, false, 0, "", [] and {}.
function _pyTruthy(v) {
  if (v === undefined || v === null || v === false || v === 0 || v === "") return false;
  if (Array.isArray(v)) return v.length > 0;
  if (typeof v === "object") return Object.keys(v).length > 0;
  return true;
}

// The name of the game for a folded queue, or "" when there is none: the
// mode is not one RC folds a queue into, or the queue does not fold into it.
// A queue never renames a mode it was not folded into, and never fills a
// missing mode.
export function foldedQueueWord(mode, queueId) {
  const m = _token(mode).toLowerCase();
  if (!Object.prototype.hasOwnProperty.call(FOLDED_QUEUE_WORDS, m)) return "";
  const q = queueIdOf(queueId);
  if (q === null) return "";
  const word = FOLDED_QUEUE_WORDS[m][q];
  return typeof word === "string" ? word : "";
}

// The queue id the served /api/state.lcu block carries: champ select's
// first, then a non-custom lobby's - the order _preflip_mode_from_lcu reads
// them in. null when neither carries a usable id.
export function lcuQueueId(lcu) {
  const l = _obj(lcu);
  if (!l) return null;
  const cs = _obj(l.champ_select);
  const fromCs = cs ? queueIdOf(cs.queue_id) : null;
  if (fromCs !== null) return fromCs;
  const lobby = _obj(l.lobby);
  if (!lobby || _pyTruthy(lobby.is_custom)) return null;
  return queueIdOf(lobby.queue_id);
}
