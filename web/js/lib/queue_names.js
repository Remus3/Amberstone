// web/js/lib/queue_names.js
//
// S144-U-901: the one queue id -> queue name table the dashboard paints.
// Champ select (panels/champ_select.js sub-line), the Replay list
// (panels/dev.js) and the folded-mode words (lib/mode_words.js
// FOLDED_QUEUE_WORDS, upper-cased) all read it. Before this, three hand-kept
// tables named one queue three ways: champ select called 900 "URF" and had
// no row for 1900 or the ARAM Mayhem variants ("queue 1900"), Replay called
// 420 "Ranked Solo" and had no 1020 / 1300 / 1400 row.
//
// The ids are the League queues core/queue_modes.py QUEUE_ID_TO_MODE_KEY
// maps to "sr", "aram" or "arena", plus Nexus Blitz (1300), which RC names
// only once it reads the game as "brawl". The names follow that file's own
// comments: 900 is ARURF (single-lane URF on Rift), 1900 is URF pick, the
// 2400 set is ARAM Mayhem (RM-140). Pinned against core/queue_modes.py by
// tests/snapshot_panels/test_queue_names_one_source_s144u901.py. TFT and
// Jade queues are not League draft queues and have no row.
//
// The agent keeps its own names: the `_LOBBY_QUEUE_NAMES` map in
// lcu/snapshot_shape.py, sent as the lobby envelope's queue_name (never on
// the champ-select envelope, which is why champ select needed a local table
// before this one). The lobby header reads it only for an id this table does
// not name (the TFT / Swarm queues).

const _MAYHEM = "ARAM Mayhem";
const _ARENA = "Arena";

export const QUEUE_NAMES = Object.freeze(Object.assign(Object.create(null), {
  // Summoner's Rift
  400: "Normal Draft",
  420: "Ranked Solo/Duo",
  430: "Normal Blind",
  440: "Ranked Flex",
  480: "Swiftplay",
  490: "Quickplay",
  700: "Clash",
  710: "Ranked 5s",
  830: "Co-op vs AI Intro",
  840: "Co-op vs AI Beginner",
  850: "Co-op vs AI Intermediate",
  870: "Co-op vs AI Intro",
  880: "Co-op vs AI Beginner",
  890: "Co-op vs AI Intermediate",
  893: "Bots Easy 1v1",
  // Rotating modes (RC routes these to its own "brawl" in game)
  900: "ARURF",
  1020: "One for All",
  1300: "Nexus Blitz",
  1400: "Ultimate Spellbook",
  1900: "URF",
  // ARAM
  450: "ARAM",
  720: "ARAM Clash",
  920: "Poro King",
  2400: _MAYHEM,
  2401: _MAYHEM,
  2403: _MAYHEM,
  2405: _MAYHEM,
  2410: _MAYHEM,
  2450: _MAYHEM,
  // Arena (1750 live; 1700 / 1710 legacy ids still in rewind_history.db)
  1700: _ARENA,
  1710: _ARENA,
  1750: _ARENA,
}));

// An id is a positive safe integer or its plain decimal string (some LCU
// builds emit ids as JSON strings, RM-313); anything else is null.
const _DECIMAL_ID = /^[1-9][0-9]{0,8}$/;

export function queueIdOf(v) {
  if (typeof v === "number") return Number.isSafeInteger(v) && v > 0 ? v : null;
  if (typeof v === "string" && _DECIMAL_ID.test(v)) return Number(v);
  return null;
}

// The name of a queue, or "" when the table has none.
export function queueName(queueId) {
  const q = queueIdOf(queueId);
  if (q === null) return "";
  const name = QUEUE_NAMES[q];
  return typeof name === "string" ? name : "";
}

// S144-U-904: the Rift queues with a ban-and-pick draft. Champ select says
// "SR DRAFT" only for these; a blind, quick, bot or rotating Rift queue
// (430 / 480 / 490 / the Co-op vs AI set / 900 / 1020 / 1400 / 1900) and an
// unknown or missing id read plain "SR". Pinned against core/queue_modes.py
// and the upstream queue catalog snapshot (every id here is a
// kSummonersRift "sr" queue) by
// tests/snapshot_panels/test_champ_select_mode_word_s144u904.py.
// A frozen array (a frozen Set still takes .add); lookups use a private Set.
export const DRAFT_QUEUE_IDS = Object.freeze([400, 420, 440, 700, 710]);
const _DRAFT_SET = new Set(DRAFT_QUEUE_IDS);

export function isDraftQueue(queueId) {
  const q = queueIdOf(queueId);
  return q !== null && _DRAFT_SET.has(q);
}

// The painted label: the queue's name, "queue <id>" for a real id the table
// does not name (so an unknown queue stays visible), "" for no id.
export function queueLabel(queueId) {
  const q = queueIdOf(queueId);
  if (q === null) return "";
  return queueName(q) || "queue " + q;
}

// S144-U-918: a stored game's word when its queue has no row. The Replay
// list and its meta line read a match from data/rewind_history.db, which
// keeps the game mode beside the queue id (core/replay_history.py
// list_matches / match_detail). MEASURED 2026-12-16 there: 5 games on queue
// 740 with game mode URF, 1 custom game on queue 0 with game mode ARAM and
// 1 Practice Tool game on queue 3140 - painted "queue 740", "" and
// "queue 3140". The words are this table's own; CLASSIC has none (it is
// every Rift queue, so it names no one game). Pinned by
// tests/snapshot_panels/test_replay_queue_game_mode_s144u918.py.
export const GAME_MODE_WORDS = Object.freeze(Object.assign(Object.create(null), {
  ARAM: QUEUE_NAMES[450],
  KIWI: _MAYHEM,
  CHERRY: _ARENA,
  URF: QUEUE_NAMES[1900],
  ARURF: QUEUE_NAMES[900],
  ONEFORALL: QUEUE_NAMES[1020],
  NEXUSBLITZ: QUEUE_NAMES[1300],
  ULTBOOK: QUEUE_NAMES[1400],
  SWIFTPLAY: QUEUE_NAMES[480],
  PRACTICETOOL: "Practice Tool",
}));

// The word for a stored game mode (trimmed, case-insensitive), or "".
export function gameModeWord(gameMode) {
  if (typeof gameMode !== "string") return "";
  const key = gameMode.trim().toUpperCase();
  if (!Object.prototype.hasOwnProperty.call(GAME_MODE_WORDS, key)) return "";
  return GAME_MODE_WORDS[key];
}

// A stored match's label: the queue's name; else its game mode's word;
// queue 0 (Riot's custom-game queue) reads "Custom", plus the mode word
// when there is one; else queueLabel's "queue <id>" / "".
export function matchQueueLabel(queueId, gameMode) {
  const name = queueName(queueId);
  if (name) return name;
  const word = gameModeWord(gameMode);
  if (queueId === 0 || queueId === "0") return word ? "Custom " + word : "Custom";
  return word || queueLabel(queueId);
}
