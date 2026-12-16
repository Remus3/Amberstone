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
