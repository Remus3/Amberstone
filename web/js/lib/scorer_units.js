// scorer_units.js - DS pick row -> display unit mapping.
//
// Source of truth: coach_integration/archetype_dispatch.py:_UNIT_SUFFIX (s182).
// Per-archetype DS scorers produce different deltas (DPS / EHP / hybrid %
// / ability-DPS / burst / HPS). The legacy schema's `delta_dps` field
// carries the scorer's primary delta regardless of scorer; this helper
// maps `row.scorer` to the correct unit suffix so the chip / icon title
// renderers show "+25hps" for an enchanter pick instead of "+25dps".
//
// Mapping must stay in sync with the Python helper
// (tests/test_ds_pick_consumption_p1l11.py). Rows without a `scorer` field,
// or with one this map does not know, read "dps".
//
// S144-T-3069..3071 (true-audit):
//   - the map is a Map, so a scorer named like an Object.prototype member
//     ("constructor") reads "dps"; the plain object painted that member's
//     source text as the unit;
//   - the number is signed once: a negative row read "+-5dps", which the
//     Python prompt line had already stopped doing;
//   - only a number or a numeric string is a delta and only a string is a
//     scorer. An object with no primitive value threw out of the caller's
//     render, true read +1, and an unusable delta_dps hid a good delta.
const SCORER_UNIT = new Map([
  ['dps',     'dps'],
  ['ehp',     'ehp'],
  ['hybrid',  '%'],
  ['ability', 'adps'],
  ['burst',   'burst'],
  ['hps',     'hps'],
  ['onhit',   'dps'],
]);

export function scorerUnit(scorer) {
  const key = typeof scorer === 'string' ? scorer.toLowerCase() : '';
  return SCORER_UNIT.get(key) || 'dps';
}

// A finite number, or a non-blank string that reads as one; else null.
function _finite(v) {
  const isNum = typeof v === 'number' || (typeof v === 'string' && v.trim() !== '');
  const n = isNum ? Number(v) : NaN;
  return Number.isFinite(n) ? n : null;
}

// Formats a single DS pick row's delta into "<sign><N><unit>", "+0dps" for no
// row. Reads `row.delta_dps` (legacy field, populated for every scorer), else
// `row.delta`, and `row.scorer` (s182+). The result is a sign, a number and a
// fixed suffix, so a caller may put it in markup unescaped. Used by the
// item-build DS chips (item_build.js).
export function formatDsDelta(row) {
  if (!row) return '+0dps';
  const n = Math.round(_finite(row.delta_dps) ?? _finite(row.delta) ?? 0);
  return `${n < 0 ? '-' : '+'}${Math.abs(n)}${scorerUnit(row.scorer)}`;
}
