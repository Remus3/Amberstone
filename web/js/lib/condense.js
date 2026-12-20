// condense.js - RC2 Phase 3.6 dashboard primary-panel condensation.
//
// Spec lineage: docs/_archive/2026-07-28-research-consolidation/RC2_OVERLAY_CONDENSATION_SPEC.md gave the OVERLAY
// its slot budget + 2-row callout clamp. 3.6 is the DASHBOARD counterpart: the
// full :8888 view keeps its density (it is NOT the 460px HUD), but the PRIMARY
// coaching panel (RIGHT NOW; the NEXT panel is retired, S144-U-265) renders
// fixed supporting KV rows that paint
// the "-" no-data sentinel in client / pregame / ARAM / aftergame states - a
// dead-dash wall under the live headline. This module collapses those empty
// rows so the glance lands on the rows that actually carry a value. It is the
// same move the STATS panel already makes inline (right_now.js
// _hideEmptyStatRows), generalized into one reusable + testable helper.
//
// Idempotent: toggles display only, never rewrites innerHTML, so a row
// reappears the tick its value latches (e.g. Fight rule arrives at the first
// teamfight). It undoes only a hide it made itself. Dual ESM/CJS export so the node test can require() the decision
// logic with no DOM emulation (jsdom/playwright are absent on CI).

// The no-data sentinels a coaching KV row paints when its producer is silent.
// "-" is the repo-wide functional no-data sentinel (CLAUDE.md). "- / -" covers
// the paired-stat rows; "" covers an un-set textContent. "0" is NOT here - a
// zero is a real value (0 deaths, 0 wards), never a no-data dash.
// Frozen: every importer shares this one array.
const EMPTY_SENTINELS = Object.freeze(["", "-", "- / -"]);

// Rows this module hid -> the inline display each one had before.
const _hiddenByUs = new WeakMap();

/**
 * Is this KV value text the no-data sentinel (the row carries nothing to read)?
 * Pure - the single decision the DOM pass and the test share.
 * @param {string} text - the value cell's textContent.
 * @param {string[]|Set<string>} [sentinels] - override; anything that is not
 *   an array or a Set reads as no override (EMPTY_SENTINELS).
 * @returns {boolean} true iff the trimmed text is a no-data sentinel.
 */
function isEmptyValue(text, sentinels) {
  const t = (text == null ? "" : String(text)).trim();
  if (sentinels instanceof Set) return sentinels.has(t);
  return (Array.isArray(sentinels) ? sentinels : EMPTY_SENTINELS).includes(t);
}

/**
 * Given the value-cell text of each KV row in order, return a parallel boolean
 * plan: true == hide this row. Pure; condenseKvRows applies the same decision
 * row by row. Never throws on a non-array input (reads as no rows).
 * @param {string[]} values
 * @param {string[]|Set<string>} [sentinels]
 * @returns {boolean[]}
 */
function planKvCondense(values, sentinels) {
  if (!Array.isArray(values)) return [];
  return values.map(function (v) { return isEmptyValue(v, sentinels); });
}

/**
 * Collapse empty supporting KV rows under a dashboard panel root.
 *
 * Scans `.kv` rows in root (the RIGHT NOW supporting rows), reads each
 * row's value cell (the LAST of the row's own spans - the key label is the
 * first; a span nested inside the value is not a cell), and hides the row when
 * the value is a no-data sentinel. Once a value arrives it puts back the inline
 * display the row had. A row some other writer hid stays hidden and is tallied
 * as hidden. Writes style only on a change. Null-safe.
 *
 * In the ?overlay=1 shell these `.kv` rows are already
 * `display:none !important` (overlay.css `#right-now .panel-body > *`), so an
 * inline display write can never reveal them there - this stays a
 * dashboard-surface condensation by construction, no shell guard needed.
 *
 * @param {Element|null} root - the panel section (RN.root).
 * @param {string[]|Set<string>} [sentinels]
 * @returns {{visible:number, hidden:number}} per-call row tallies.
 */
function condenseKvRows(root, sentinels) {
  const out = { visible: 0, hidden: 0 };
  if (!root || typeof root.querySelectorAll !== "function") return out;
  const rows = root.querySelectorAll(".kv");
  rows.forEach(function (row) {
    const cells = row.querySelectorAll(":scope > span");
    const valEl = cells.length ? cells[cells.length - 1] : null;
    const empty = isEmptyValue(valEl ? valEl.textContent : "", sentinels);
    // Shown since we hid it: another writer took the row over, so drop the claim.
    if (row.style.display !== "none") _hiddenByUs.delete(row);
    if (empty && row.style.display !== "none") {
      _hiddenByUs.set(row, row.style.display);
      row.style.display = "none";
    } else if (!empty && _hiddenByUs.has(row)) {
      row.style.display = _hiddenByUs.get(row);
      _hiddenByUs.delete(row);
    }
    if (row.style.display === "none") out.hidden += 1;
    else out.visible += 1;
  });
  return out;
}

// Dual export: ES module for the browser dashboard (import { condenseKvRows }
// from '../lib/condense.js') AND CommonJS for the node-run test. The browser
// never sees `module`; node (22+ require-of-ESM) takes the CJS export.
if (typeof module !== "undefined" && module.exports) {
  module.exports = { EMPTY_SENTINELS, isEmptyValue, planKvCondense,
                     condenseKvRows };
}
export { EMPTY_SENTINELS, isEmptyValue, planKvCondense, condenseKvRows };
