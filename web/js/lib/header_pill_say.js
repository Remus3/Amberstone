// web/js/lib/header_pill_say.js
// S144-U-759: the dashboard header's row-1 pills say what they are and their
// value in words. Before this a screen reader heard bare paint: "5:30" (a
// clock with no name), "-" (vision, no name), "58% WIN", "CS 72 . 13.1/m",
// "- DMZ" - and every "-" placeholder as a lone dash.
//
// The painted pill is unchanged. Each pill holds a visually hidden .pill-sr
// line (header.css) and its painted parts are aria-hidden in web/index.html.
// pillSay() turns the painted value into the spoken line; wirePillSpeech()
// keeps the line in step with whatever writes the painted value (main.js
// renderHeader, map_state.js zone calls, a test seam) through one
// MutationObserver per value node, so no writer has to know about it.
//
// s144 true-audit: only text or a finite number that holds a letter or a digit
// is a value. A "NaN" / "Infinity" reading, a lone glyph or any other type is
// "no data", and a creep score with a bad rate keeps the score alone.

// Null prototype: no inherited key ("constructor") is a pill kind.
const _NAME = Object.freeze(Object.assign(Object.create(null), {
  win: "Win chance",
  zone: "Map zone",
  clock: "Game clock",
  cs: "Creep score",
  vision: "Vision score",
}));

// The pills wirePillSpeech() keeps: [kind, painted value node id, pill id].
export const PILL_SPEECH = Object.freeze([
  ["win", "win-pct-val", "win-pill"],
  ["zone", "zone-label", "zone-pill"],
  ["clock", "game-time-val", "game-time"],
  ["cs", "cs-val", "cs-pill"],
  ["vision", "vis-val", "vis-pill"],
].map((row) => Object.freeze(row)));

// The painted value as one-line text; "" for anything but text or a number.
function _text(painted) {
  if (typeof painted !== "string" && typeof painted !== "number") return "";
  return String(painted).replace(/\s+/g, " ").trim();
}

// True for a value that carries no data: no letter or digit in it (empty, the
// static-pill "-" placeholder, a lone glyph), or a number that went wrong.
function _noData(text) {
  return !/[\p{L}\p{N}]/u.test(text) || /\b(?:NaN|Infinity)\b/.test(text);
}

function _words(kind, text) {
  if (kind === "win") {
    return text.replace(/%/g, " percent");
  }
  if (kind === "zone") {
    // "\u26d4 DEEP ENEMY" / "\u2713 SAFE" / "- DMZ": drop the leading glyph
    // or dash, keep the call. DMZ stays an initialism.
    const call = text.replace(/^[^A-Za-z0-9]+/, "").trim();
    return call === "DMZ" ? call : call.toLowerCase();
  }
  if (kind === "cs") {
    // "72 \u00b7 13.1/m" -> "72, 13.1 per minute"; a part with no data is dropped.
    return text
      .split("\u00b7")
      .filter((part) => !_noData(part))
      .map((part) => part.trim().replace(/\/m$/, " per minute"))
      .join(", ");
  }
  return text;
}

/** The spoken line for one pill: its name, then its value in words, or
 *  "no data" for a value that holds none (_noData). Unknown kinds say the value only. */
export function pillSay(kind, painted) {
  const text = _text(painted);
  const name = _NAME[kind];
  const words = kind === "cs" || !_noData(text) ? _words(kind, text) : "";
  if (!words) return name ? `${name}, no data` : "no data";
  return name ? `${name} ${words}` : words;
}

/** Write each pill's spoken line now, and again on every change to its
 *  painted value. Returns the observers (a test seam; the page never
 *  disconnects them). A pill whose value node or .pill-sr line is absent is
 *  skipped; with no page or no MutationObserver nothing is wired. */
export function wirePillSpeech(doc = globalThis.document) {
  const observers = [];
  if (!doc || typeof MutationObserver !== "function") return observers;
  for (const [kind, valueId, pillId] of PILL_SPEECH) {
    const val = doc.getElementById(valueId);
    const pill = doc.getElementById(pillId);
    const sr = pill ? pill.querySelector(".pill-sr") : null;
    if (!val || !sr) continue;
    const sync = () => {
      const line = pillSay(kind, val.textContent);
      if (sr.textContent !== line) sr.textContent = line;
    };
    sync();
    const mo = new MutationObserver(sync);
    mo.observe(val, { childList: true, characterData: true, subtree: true });
    observers.push(mo);
  }
  return observers;
}
