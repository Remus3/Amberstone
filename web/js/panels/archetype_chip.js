// Combat-style archetype chip for the champ-select My Pick card (R89 Aggregator C
// competitor lift - the RC analog of a per-champion class tag).
//
// RC resolves the primary archetype (carry / bruiser / tank / mage / assassin /
// enchanter, plus "onhit" for the on-hit AP roster) via
// core.archetype_picks.get_archetype_for and serves it on
// /api/cs-archetype-pick; champ_select.js fetches + caches it in _CSV_ARCH_CACHE
// and feeds it to the DS scorer cache key. Since the operator archetype picker
// was removed (LEDGER 823) nothing renders it, so the operator never sees the
// combat style the coach + builds are keyed to. This chip surfaces it read-only.
//
// Pure presentation over already-computed, already-client-cached data - no fetch,
// no backend, no new math. Reuses the existing .csv-build-badge tint family
// (champ_select_view.css) so it adds zero new CSS / UI-audit surface.
//
// Discipline: pure ESM, DOM-free (node --test importable), ASCII only, fail-soft
// on empty / null. Mirrors the ds_matchup.js pure-function shape.
//
// Trust boundary (S144-T-1646..1649): the value is a field of a JSON body, so
// it is validated here rather than trusted as the enum it is meant to be. Only
// a primitive string whose trimmed form is a short ASCII word renders a chip;
// anything else (a non-string, a throwing toString, markup, an invisible or
// control-only label, an oversized one) renders no chip and never throws,
// because the chip is interpolated into the whole My Pick card template.

// Resolved archetype primary -> an existing .csv-build-badge tint class. Unknown
// but well-formed primaries fall through to the neutral default tint so a future
// taxonomy addition still renders a correctly-labeled chip rather than vanishing.
// A frozen null-prototype map, so a primary named after an Object.prototype
// member ("constructor", "__proto__") is unknown, never that member (S144-T-1646).
const _ARCH_TINT = Object.freeze(Object.assign(Object.create(null), {
  carry:     "csv-build-badge-crit",
  marksman:  "csv-build-badge-crit",
  adc:       "csv-build-badge-crit",
  // S144-T-1647: core/archetype_picks.py serves "onhit" for the on-hit AP
  // roster; champ_select.js tints an on-hit build badge the same way.
  onhit:     "csv-build-badge-onhit",
  "on-hit":  "csv-build-badge-onhit",
  bruiser:   "csv-build-badge-tank",
  tank:      "csv-build-badge-tank",
  mage:      "csv-build-badge-ap",
  assassin:  "csv-build-badge-lethality",
  enchanter: "csv-build-badge-support",
  support:   "csv-build-badge-support",
}));

const _DEFAULT_TINT = "csv-build-badge-default";

// Accepted label shape after trimming: an ASCII letter, then up to 23 ASCII
// letters, digits, spaces, underscores or hyphens (S144-T-1649). Every served
// archetype fits; a zero-width space, NUL, newline, non-ASCII letter or markup
// character does not, so the chip can never be an empty-looking or runaway pill.
const _LABEL_RE = /^[A-Za-z][A-Za-z0-9 _-]{0,23}$/;

// The validated, trimmed label, or "" when the input must not render. Only a
// primitive string is read (S144-T-1648): String() on an object can throw or
// yield "[object Object]", and a boxed String is not what the route serves.
function _label(primary) {
  if (typeof primary !== "string") return "";
  const key = primary.trim();
  return _LABEL_RE.test(key) ? key : "";
}

function _archTint(primary) {
  // A plain lookup is safe only because _ARCH_TINT has no prototype; the test
  // "_ARCH_TINT: frozen and free of an inherited prototype" pins that.
  const key = _label(primary).toLowerCase();
  return (key && _ARCH_TINT[key]) || _DEFAULT_TINT;
}

// HTML-escape the label. _label already admits no metacharacter, but the chip is
// written via innerHTML in champ_select.js, so escape defensively anyway.
// Mirrors ds_matchup.js, plus the single quote.
function _esc(s) {
  return String(s == null ? "" : s)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

// Build the combat-style chip HTML for a resolved archetype primary. Returns ""
// (no chip) on empty / null / whitespace / malformed input so the My Pick card
// never shows an empty or junk pill before (or instead of) the archetype fetch.
export function archetypeChipHtml(primary) {
  const key = _label(primary);
  if (!key) return "";
  const tint = _archTint(key);
  const label = _esc(key.toUpperCase());
  return `<span class="csv-build-badge csv-archetype-chip ${tint}" title="Combat style (DS archetype)">${label}</span>`;
}

export const __test = { archetypeChipHtml, _archTint, _esc, _label, _ARCH_TINT };
