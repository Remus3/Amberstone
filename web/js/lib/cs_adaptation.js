// Champ-select ADAPTATION request (RM-1211).
//
// 2026-04-25 cold-start champ-select coaching: once a champion is picked in
// ChampSelect, the dashboard surfaces the operator's historical adaptation
// data BEFORE the game starts. handleChampSelect (panels/champ_select.js)
// used to make that call itself, but fetchAdaptation is module-local to
// main.js and panels never import main.js, so since the Phase 3.1 ESM split
// the bare call threw a ReferenceError on every LCU envelope of a pick and
// cut main.js handleLcuEnvelope short. s162 moved four calls of the same
// class into handleLcuEnvelope and missed this one.
//
// So the request is built here, pure and DOM-free, and main.js
// handleLcuEnvelope makes the call (the s162 shape: orchestration lives where
// the cross-cutting functions are defined). Guarded tree-wide by
// tests/test_web_js_unimported_calls_s144q43.py; contract pinned by
// cs_adaptation.test.mjs.

// Queue id -> the DASHBOARD mode tag fetchAdaptation takes (sr / aram /
// arena), which it maps to the analyzer's mode itself (sr -> sr_ranked).
// Every entry mirrors core/queue_modes.py QUEUE_ID_TO_MODE_KEY, and every id
// that map resolves to sr / aram / arena is here except the rotating-mode
// queues 900 (ARURF), 1020 (One for All), 1400 (Ultimate Spellbook) and 1900
// (URF): those flip the pre-game view to sr, but in game they route to
// MODE_BRAWL, so neither SR nor ARAM adaptation data is theirs and they keep
// the fallback below. Pinned both ways by
// tests/test_cs_adaptation_queue_parity_true_audit_s144t508.py. Unknown
// queues fall back to aram, as before.
//
// The inline map this replaces (in the code since the initial commit) sent
// the ANALYZER name "sr_ranked" for every SR queue but 400; fetchAdaptation's
// own map has no "sr_ranked" key, so ranked SR fell through to "aram" and
// asked for ARAM adaptation data and ARAM trending. Measured by the headless
// test tests/snapshot_panels/test_champ_select_adaptation_fetch_s144q43.py.
// s144t508 F1: the copy then carried 13 of the 27 core ids, so Swiftplay
// (480), Clash (700 / 720) and the current bot queues (870-893) hit the same
// fallback. F6: frozen with a null prototype, so no importer can re-route
// every caller and no inherited key ("constructor", "__proto__") is a tag.
const CS_ADAPT_MODE = Object.freeze(Object.assign(Object.create(null), {
  // Summoner's Rift
  400: "sr", 420: "sr", 430: "sr", 440: "sr", 480: "sr", 490: "sr",
  700: "sr", 710: "sr",
  830: "sr", 840: "sr", 850: "sr", 870: "sr", 880: "sr", 890: "sr", 893: "sr",
  // ARAM family (450 / 720 Clash / 920 Poro King / the 2400 Mayhem set)
  450: "aram", 720: "aram", 920: "aram",
  2400: "aram", 2401: "aram", 2403: "aram", 2405: "aram", 2410: "aram", 2450: "aram",
  // Arena (1750 live, 1700 / 1710 legacy)
  1750: "arena", 1700: "arena", 1710: "arena",
}));

const FALLBACK_TAG = "aram";

// s144t508 F4: an id is a positive integer or its plain decimal string
// (some LCU builds emitted champ-select ids as JSON strings, RM-313). The old
// String() coercion read an array [22] as "22" and resolved it.
const DECIMAL_ID = /^[1-9][0-9]{0,8}$/;

function idKey(value) {
  if (typeof value === "number") {
    return Number.isSafeInteger(value) && value > 0 ? String(value) : null;
  }
  if (typeof value === "string" && DECIMAL_ID.test(value)) return value;
  return null;
}

// s144t508 F3 + F5: an OWN property only (an inherited "constructor" or
// "__proto__" resolved to a function or to Object.prototype), and only a
// non-blank string is a name (a numeric or object value reached
// fetchAdaptation's encodeURIComponent and its cache key).
function ownString(map, key) {
  if (key === null || !map || typeof map !== "object") return null;
  if (!Object.prototype.hasOwnProperty.call(map, key)) return null;
  const v = map[key];
  return typeof v === "string" && v.trim() !== "" ? v : null;
}

function modeTagOf(queueId) {
  return ownString(CS_ADAPT_MODE, idKey(queueId)) || FALLBACK_TAG;
}

// Returns { champion, modeTag, enemies } for fetchAdaptation(champion,
// modeTag, enemies), or null when there is nothing to ask for: not in
// ChampSelect, no pick yet, the champion-name index not loaded, or the
// picked id unresolved. `champs` is the lib/items_index.js CHAMPS index
// ({ ready, byId }). Never throws: main.js handleLcuEnvelope calls this
// before the home chip, the view resolve and the lobby refresh, so a throw
// here cuts all of them short (the RM-1211 class); s144t508 F2 closed the
// last path, a truthy non-array their_team.
function csAdaptationRequest(lcu, champs) {
  if (!lcu || typeof lcu !== "object" || lcu.phase !== "ChampSelect") return null;
  const cs = lcu.champ_select && typeof lcu.champ_select === "object" ? lcu.champ_select : {};
  if (!champs || typeof champs !== "object" || !champs.ready) return null;
  const champion = ownString(champs.byId, idKey(cs.my_champion));
  if (!champion) return null;
  const team = Array.isArray(cs.their_team) ? cs.their_team : [];
  const enemies = [];
  for (const p of team) {
    const name = p && typeof p === "object" ? ownString(champs.byId, idKey(p.championId)) : null;
    if (name) enemies.push(name);
  }
  return { champion, modeTag: modeTagOf(cs.queue_id), enemies };
}

export { csAdaptationRequest, CS_ADAPT_MODE };
