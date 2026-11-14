// Summoner spell ID -> DDragon slug + friendly name. Shared by the
// champ-select build chooser (rune+spell strip), the post-game loadout
// row (pgr_loadout.js) and any other surface that renders summoner-spell
// icons keyed by Riot's numeric spell IDs.
//
// Source: DDragon summoner.json (`key` -> `image.full` / `name`); pinned
// against the newest tracked data/meta_build/ddragon/<ver>/summoner.json by
// summoner_spells.test.mjs, which also requires every non-JADE spell there
// to be listed here. Resurrected from the s209-deleted loading.js panel;
// live at `web/js/lib/summoner_spells.js` so callers don't reach across
// panels. Local files live at data/icons/spells/<slug>.png (served by
// the `/icons/spells/` entry of GET_ROUTES in dashboard/routes_static.py
// -> /icons/spells/<slug>.png).
//
// The JADE-only spells (keys 71-777) are left out: no icon for them is
// tracked under data/icons/spells and no RC mode route reaches them yet.

// One row per spell so the slug and the name can never drift apart.
const _SPELLS = [
  [1,    "SummonerBoost",                    "Cleanse"],
  [3,    "SummonerExhaust",                  "Exhaust"],
  [4,    "SummonerFlash",                    "Flash"],
  [6,    "SummonerHaste",                    "Ghost"],
  [7,    "SummonerHeal",                     "Heal"],
  [11,   "SummonerSmite",                    "Smite"],
  [12,   "SummonerTeleport",                 "Teleport"],
  [13,   "SummonerMana",                     "Clarity"],          // ARAM
  [14,   "SummonerDot",                      "Ignite"],
  [21,   "SummonerBarrier",                  "Barrier"],
  [30,   "SummonerPoroRecall",               "To the King!"],     // KINGPORO
  [31,   "SummonerPoroThrow",                "Poro Toss"],        // KINGPORO
  [32,   "SummonerSnowball",                 "Mark"],             // ARAM / Mayhem
  [39,   "SummonerSnowURFSnowball_Mark",     "Mark"],             // SNOWURF
  // DDragon names the Ultimate Spellbook slots "Placeholder"; a tooltip
  // reading "Placeholder" looks like a bug, so these two are renamed.
  [54,   "Summoner_UltBookPlaceholder",      "Spellbook"],        // ULTBOOK
  [55,   "Summoner_UltBookSmitePlaceholder", "Spellbook Smite"],  // ULTBOOK
  [2201, "SummonerCherryHold",               "Flee"],             // Arena
  [2202, "SummonerCherryFlash",              "Flash"],            // Arena
];

// Frozen so no importer can repoint a spell at another path or name for
// every other surface sharing this module.
export const SUM_SPELLS = Object.freeze(
  Object.fromEntries(_SPELLS.map(([id, slug]) => [id, slug])));

export const SUM_NAMES = Object.freeze(
  Object.fromEntries(_SPELLS.map(([id, , name]) => [id, name])));

// Normalise a spell id to a table key, or 0 for anything that is not one.
// Accepts a number or a decimal-digit string naming a table key (LCU and
// match-history payloads carry either; surrounding whitespace is allowed).
// Never coerces: the old `spellId | 0` read `true` as Cleanse, 4.5 / [4] /
// "0x4" / 2**32 + 4 as Flash, and threw on a BigInt or Symbol.
function _spellKey(spellId) {
  let n = 0;
  if (typeof spellId === "number") {
    n = spellId;
  } else if (typeof spellId === "string") {
    const s = spellId.trim();
    if (!/^[0-9]{1,9}$/.test(s)) return 0;
    n = Number(s);
  } else {
    return 0;
  }
  // Own-key lookup only: a non-integer, negative, NaN or out-of-range number
  // stringifies to no table key, and no prototype name can match.
  return Object.hasOwn(SUM_SPELLS, n) ? n : 0;
}

// Returns "/icons/spells/<slug>.png" for known spell IDs; "" for unknown.
export function sumImg(spellId) {
  const key = _spellKey(spellId);
  return key ? `/icons/spells/${SUM_SPELLS[key]}.png` : "";
}

// Returns "Flash" / "Heal" / etc. - empty string for unknown spell IDs.
export function sumName(spellId) {
  const key = _spellKey(spellId);
  return key ? SUM_NAMES[key] : "";
}
