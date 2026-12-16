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
// The words are the queue names champ_select.js _CSV_QUEUE_NAMES uses,
// upper-cased; ARURF, which has no row there, is the word
// lib/bench_cohort.js _WHO uses. GAMEMODEX has no game name RC tracks and
// keeps the folded word. First used by active_match.js amLiveSubLine
// (S144-U-892 / S144-U-894), now shared with the Post Game Review.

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
