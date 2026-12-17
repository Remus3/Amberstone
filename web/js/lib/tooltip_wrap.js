// web/js/lib/tooltip_wrap.js
//
// S144-U-833: the app tooltip's plain-text wrap.
//
// The app tooltip (web/js/main.js initTooltips) keeps its rows narrow by
// wrapping plain text at six words per row (the CSS rule .app-tooltip in
// web/css/panels/base.css is white-space: pre-wrap, so these rows are what
// paints). The wrap used to count words blindly, so a parenthetical group
// tore across rows: the Post Game Review cohort line (S144-U-825) read
//   "of 30 min or longer (455" / "player games)."
//
// wrapTooltipText(text) still makes rows of at most six words and still
// starts a new row at every explicit "\n" (s218, the health-dot sections),
// but a parenthetical group that fits in a row is never split: the row
// breaks before the group. A group longer than a row starts a fresh row
// and wraps at six words. An unclosed "(" is a plain word. Text with no
// parenthetical wraps exactly as before.
//
// Pinned by web/js/lib/tooltip_wrap.test.mjs and
// tests/snapshot_panels/test_tooltip_wrap_keeps_groups_s144u833.py.

export const TOOLTIP_WORDS_PER_LINE = 6;

// Split one source line's words into units: a single word, or a whole
// parenthetical group (from a word that opens a "(" to the word that
// closes it, nesting counted). A group with no closer on the line is
// returned as single words.
function _units(words) {
  const units = [];
  let i = 0;
  while (i < words.length) {
    let depth = 0;
    let end = -1;
    for (let j = i; j < words.length; j += 1) {
      for (const ch of words[j]) {
        if (ch === "(") depth += 1;
        else if (ch === ")" && depth > 0) depth -= 1;
      }
      if (j === i && depth === 0) break;
      if (depth === 0) { end = j; break; }
    }
    if (end > i) {
      units.push(words.slice(i, end + 1));
      i = end + 1;
    } else {
      units.push([words[i]]);
      i += 1;
    }
  }
  return units;
}

export function wrapTooltipText(text, perLine = TOOLTIP_WORDS_PER_LINE) {
  const out = [];
  for (const line of String(text).split("\n")) {
    const words = line.split(/\s+/).filter(Boolean);
    if (!words.length) { out.push(""); continue; }
    let row = [];
    for (const unit of _units(words)) {
      if (row.length && row.length + unit.length > perLine) {
        out.push(row.join(" "));
        row = [];
      }
      for (const word of unit) {
        if (row.length === perLine) {
          out.push(row.join(" "));
          row = [];
        }
        row.push(word);
      }
    }
    if (row.length) out.push(row.join(" "));
  }
  return out.join("\n");
}
