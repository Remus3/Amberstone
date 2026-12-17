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

const _NAME = {
  win: "Win chance",
  zone: "Map zone",
  clock: "Game clock",
  cs: "Creep score",
  vision: "Vision score",
};

// The pills wirePillSpeech() keeps: [kind, painted value node id, pill id].
export const PILL_SPEECH = [
  ["win", "win-pct-val", "win-pill"],
  ["zone", "zone-label", "zone-pill"],
  ["clock", "game-time-val", "game-time"],
  ["cs", "cs-val", "cs-pill"],
  ["vision", "vis-val", "vis-pill"],
];

// True for a value that carries no data: empty, or only dashes / spaces
// (the static-pill "-" placeholder).
function _noData(text) {
  return !/[^\s\-]/.test(text);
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
    // "72 \u00b7 13.1/m" -> "72, 13.1 per minute".
    return text
      .split("\u00b7")
      .map((part) => part.trim().replace(/\/m$/, " per minute"))
      .filter(Boolean)
      .join(", ");
  }
  return text;
}

/** The spoken line for one pill: its name, then its value in words, or
 *  "no data" for an empty or "-" value. Unknown kinds say the value only. */
export function pillSay(kind, painted) {
  const text = String(painted == null ? "" : painted).replace(/\s+/g, " ").trim();
  const name = _NAME[kind];
  if (_noData(text)) return name ? `${name}, no data` : "no data";
  const words = _words(kind, text);
  return name ? `${name} ${words}` : words;
}

/** Write each pill's spoken line now, and again on every change to its
 *  painted value. Returns the observers (a test seam; the page never
 *  disconnects them). A pill whose value node or .pill-sr line is absent is
 *  skipped. */
export function wirePillSpeech(doc = document) {
  const observers = [];
  if (typeof MutationObserver !== "function") return observers;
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
