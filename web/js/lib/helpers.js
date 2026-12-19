// Shared pure-utility functions - no DOM side-effects, no module state.
// Import specific exports; tree-shake unused helpers as needed.

// 12-hour clock. Accepts a Date or "HH:MM"/"HH:MM:SS" string.
// Duration formats (game time, cooldowns) stay as-is - only wall-clock.
// An invalid Date (the WS heartbeat builds one from a server field) renders
// "" rather than "NaN:NaN:NaN AM"; a string that is not a real clock time
// (out of range, signed, padded or trailing junk: "25:99", "-1:30",
// "12:3x") is returned unchanged rather than formatted into a bogus clock
// (S144-T-1651). Any other type renders "".
const _CLOCK_RE = /^(\d{1,2}):(\d{1,2})(?::(\d{1,2}))?$/;

export function _to12(input) {
  let h, m, s = null;
  if (input instanceof Date) {
    h = input.getHours(); m = input.getMinutes(); s = input.getSeconds();
    if (Number.isNaN(h)) return "";
  } else if (typeof input === "string") {
    const hit = _CLOCK_RE.exec(input);
    if (!hit) return input;
    h = Number(hit[1]);
    m = Number(hit[2]);
    if (hit[3] !== undefined) s = Number(hit[3]);
    if (h > 23 || m > 59 || (s !== null && s > 59)) return input;
  } else { return ""; }
  const ampm = h >= 12 ? "PM" : "AM";
  let h12 = h % 12; if (h12 === 0) h12 = 12;
  const mm = String(m).padStart(2, "0");
  if (s !== null) {
    return `${h12}:${mm}:${String(s).padStart(2, "0")} ${ampm}`;
  }
  return `${h12}:${mm} ${ampm}`;
}

// Convenience wrapper for document.getElementById.
export const el = (id) => document.getElementById(id);

// Strip the coach inline bracket-markup tags - timer tags like [t]14s[/t]
// and sibling single-letter tags [x]...[/x] - that are an internal authoring
// convention, not display text. The paired form removes the WHOLE tag
// including its inner content (so [t]14s[/t] disappears, "14s" and all), then
// any stray/unclosed single-letter tag goes, then the whitespace the removal
// left behind is collapsed. Only single LOWERCASE-letter tags match, so item
// refs like [Kraken Slayer] and digit refs like [3153] are preserved. A
// no-tag string is returned byte-identical (internal whitespace kept) so
// folding this into safe() never alters non-coach values.
export function stripCoachTags(s) {
  if (s == null) return "";
  const str = String(s);
  const out = str
    .replace(/\[[a-z]\].*?\[\/[a-z]\]/gi, " ")
    .replace(/\[\/?[a-z]\]/gi, " ");
  return out === str ? str : out.replace(/\s+/g, " ").trim();
}

// Null-safe string trim. Also strips the coach bracket-timer tags (a no-op
// for non-coach values, which carry no single-letter bracket tags), so every
// render sink that already routes through safe() - right_now.js -
// inherits a tag-free, untruncated coach string and a clean clipboard copy.
export function safe(s) {
  if (s == null) return "";
  return stripCoachTags(String(s)).trim();
}

// Escape the five HTML-significant characters so an untrusted string can
// be safely interpolated into an innerHTML template literal. Use for any
// value sourced from the live client / LCU / a remote player (e.g.
// summoner names) before it lands inside an innerHTML build. A plain
// ASCII string is returned unchanged, so escaping is a no-op for normal
// inputs and only differs when the source carries < > & " ' (the XSS
// vector). Prefer element.textContent when building a single text node;
// this helper is for the template-literal innerHTML sites.
export function escHtml(s) {
  if (s == null) return "";
  return String(s)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

// S144-U-1052: escaped HTML in which a word holding a hyphen ("2026-05-22",
// "8W-7L") is never split over two lines: a browser may break a line after a
// hyphen, and only white-space: nowrap (.nw, header.css) stops it. The text
// content is unchanged and the line still breaks at its spaces.
export function wholeWordsHtml(s) {
  return escHtml(s).replace(/[^\s-]*-\S*/g, '<span class="nw">$&</span>');
}

// Remove every <...> tag. The removal repeats until nothing changes, so a tag
// can never be spliced back together by removing another one (CodeQL
// js/incomplete-multi-character-sanitization). For this pattern one pass
// already reaches the fixpoint - [^>]* consumes any inner "<" - so the loop
// costs one extra scan and changes no output. The result is TEXT, not safe
// HTML: an unterminated "<x" survives, so escape it (escHtml) or assign it
// via textContent / a DOM property before it reaches the page.
export function stripTags(s) {
  let out = String(s == null ? "" : s);
  let prev;
  do {
    prev = out;
    out = out.replace(/<[^>]*>/g, "");
  } while (out !== prev);
  return out;
}

// LoL / DDragon HTML (rune shortDesc etc.) -> plain text for a title= hover:
// strip every tag, decode the handful of entities DDragon emits, collapse
// whitespace. &amp; is decoded LAST so "&amp;lt;" decodes once to the literal
// text "&lt;" instead of twice to "<" (CodeQL js/double-escaping). Null-safe.
// Callers escape the result (escHtml) or assign it as text.
export function htmlToText(s) {
  return stripTags(s || "")
    .replace(/&lt;/g, "<")
    .replace(/&gt;/g, ">")
    .replace(/&#39;/g, "'")
    .replace(/&nbsp;/g, " ")
    .replace(/&amp;/g, "&")
    .replace(/\s+/g, " ")
    .trim();
}

// Rich app tooltip (main.js data-tt-html): build the tooltip DOM from an HTML
// string WITHOUT handing the string to innerHTML (CodeQL js/xss-through-dom).
// Only the tags the producers emit are rebuilt - lib/lol_descriptions item +
// keystone tips, the main.js games-by-mode tip, the last_match Quick Review
// `why` - which is div / span / b / i / br, each keeping at most its class
// attribute. Any other tag is dropped but its text is kept (script / style
// and the other raw-text elements lose their content too); text is inserted
// as text nodes with the entities escHtml emits, &apos; / &nbsp; and numeric
// references decoded (any other named entity stays literal - no producer
// emits one). Nothing in the attribute can execute, whoever wrote it, and the
// producers' markup rebuilds exactly.
// The tables are frozen NULL-PROTOTYPE maps (S144-T-1650): a tag name is
// payload text, and a plain object literal answers _TT_SKIP["constructor"]
// with the inherited Object function, so a <constructor> tag used to open a
// raw-text skip and drop the rest of the tooltip.
const _nullMap = (o) => Object.freeze(Object.assign(Object.create(null), o));
const _TT_TAGS = _nullMap({ div: "div", span: "span", b: "b", i: "i", br: "br" });
const _TT_VOID = _nullMap({ br: true });
const _TT_SKIP = _nullMap({ script: true, style: true, template: true, textarea: true, title: true,
  iframe: true, noscript: true, noembed: true, noframes: true, object: true, xmp: true });
// nbsp built from its code point (160) so the source carries no glyph escape.
const _TT_ENT = _nullMap({ amp: "&", lt: "<", gt: ">", quot: '"', apos: "'", nbsp: String.fromCharCode(160) });

function _ttDecode(s) {
  return s.replace(/&(#[xX][0-9a-fA-F]+|#[0-9]+|[A-Za-z]+);/g, (m, e) => {
    if (e[0] === "#") {
      const hex = e[1] === "x" || e[1] === "X";
      const cp = parseInt(e.slice(hex ? 2 : 1), hex ? 16 : 10);
      const ok = cp > 0 && cp <= 0x10ffff && !(cp >= 0xd800 && cp <= 0xdfff);
      return ok ? String.fromCodePoint(cp) : m;
    }
    return Object.prototype.hasOwnProperty.call(_TT_ENT, e) ? _TT_ENT[e] : m;
  });
}

export function renderTooltipHtml(target, html) {
  if (!target) return;
  const doc = target.ownerDocument || document;
  while (target.firstChild) target.removeChild(target.firstChild);
  const src = String(html == null ? "" : html);
  const nodes = [target];
  const names = [""];
  const tagRe = /<!--[\s\S]*?-->|<(\/?)([A-Za-z][A-Za-z0-9-]*)([^>]*)>/g;
  let skip = "";
  let last = 0;
  const addText = (t) => {
    if (t && !skip) nodes[nodes.length - 1].appendChild(doc.createTextNode(_ttDecode(t)));
  };
  let m;
  while ((m = tagRe.exec(src)) !== null) {
    addText(src.slice(last, m.index));
    last = tagRe.lastIndex;
    if (m[2] === undefined) continue;            // comment
    const name = m[2].toLowerCase();
    const closing = m[1] === "/";
    if (skip) {
      if (closing && name === skip) skip = "";
      continue;
    }
    if (_TT_SKIP[name]) {
      if (!closing) skip = name;
      continue;
    }
    const tag = _TT_TAGS[name];
    if (!tag) continue;                          // not allowlisted: drop the tag, keep its text
    if (closing) {
      const at = names.lastIndexOf(tag);
      if (at > 0) { nodes.length = at; names.length = at; }
      continue;
    }
    const node = doc.createElement(tag);
    const cls = /(?:^|\s)class\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s"'=<>`]+))/i.exec(m[3]);
    if (cls) node.setAttribute("class", _ttDecode(cls[1] ?? cls[2] ?? cls[3]));
    nodes[nodes.length - 1].appendChild(node);
    if (!_TT_VOID[tag]) { nodes.push(node); names.push(tag); }
  }
  addText(src.slice(last));
}

// No-op stub kept so call-sites compile after the Event Log panel was removed.
export function logLine(_src, _body, _cls) {}

// RM-2174: release a fetch Response the caller drops without reading. In
// Chromium an unread body keeps its loader and data pipe alive, and a forced
// GC does not free it (measured s185 C53), so a poller whose endpoint keeps
// answering non-2xx (the packaged profile's supervisor_unreachable 502s)
// leaked renderer handles for as long as the window stayed open. Call it on
// every branch that drops a Response unread. Returns null, so
// `r.ok ? r.json() : releaseBody(r)` reads as before. Never throws.
export function releaseBody(resp) {
  try {
    if (resp && resp.body && !resp.bodyUsed && typeof resp.body.cancel === "function") {
      const p = resp.body.cancel();
      if (p && typeof p.catch === "function") p.catch(() => {});
    }
  } catch (_) { /* locked or already released */ }
  return null;
}

// RM-2174: `fetch(url).then(releaseUnlessOk)` - a non-2xx Response comes back
// with its body already released, for pollers that read only an ok body.
export function releaseUnlessOk(resp) {
  if (resp && !resp.ok) releaseBody(resp);
  return resp;
}

// True when the coaching payload belongs to Arena mode.
export function isArenaPayload(p) {
  if (!p) return false;
  if (p.mode === "arena") return true;
  if (Array.isArray(p.teams) && p.teams.length &&
      p.teams.some(t => t && (t.is_partner || t.is_next_opponent))) return true;
  if (p.augment_advice || p.anvil_advice || p.round_strategy) return true;
  return false;
}

// Map the action headline to a CSS class: "urgent" | "fight" | "good".
// A non-string (a malformed payload field) is the neutral "fight" band, never
// a TypeError out of the RIGHT NOW render (S144-T-1653).
export function classifyAction(text) {
  const t = (typeof text === "string" ? text : "").toUpperCase();
  if (/\b(DEAD|DANGER|DISENGAGE|FLEE|RECALL|RETREAT|BACK|BAIT|SURRENDER|GANK|COLLAPSE|DIVE|BOXED|CAUGHT|TRAPPED|RUN|ABORT|EMERGENCY|LOW HP|LOW MANA)\b/.test(t)
      || /^(BACK|FLEE|RECALL|DEAD|RUN|ABORT|GANK|DISENGAGE)/.test(t)) return "urgent";
  if (/\b(SAFE|WON|PUSH|CLEAR|OBJECTIVE|SECURED|FREE|SOUL|ACED|DOUBLE|TRIPLE|QUADRA|PENTA)\b/.test(t)) return "good";
  return "fight";
}

// Activity-event glyph prefix for fast peripheral-vision pattern matching.
export function _opGlyph(op) {
  const o = String(op || "").toLowerCase();
  if (o.includes("advisory"))        return "\u26a0";
  if (o.includes("analyze"))         return "\u2697";
  if (o.includes("summary"))         return "\u03a3";
  if (o.includes("prime"))           return "\u2726";
  if (o.includes("digest"))          return "\u2261";
  if (o.includes("vision") || o.includes("screen")) return "\u25c9";
  if (o.includes("game"))            return "\u25b6";
  if (o.includes("file") || o.includes("ingest")) return "\u25e7";
  if (o.includes("champ") || o.includes("pick")) return "\u265b";
  return "\u2022";
}

// Human-readable relative age from a Unix timestamp (seconds). A number or a
// numeric string is read; anything else, and any non-finite or non-positive
// stamp, is the no-data dash instead of "NaNd ago" (S144-T-1652). Each unit
// is chosen on the ROUNDED value, so 59.6 s reads "1m ago", never "60s ago"
// (likewise 60m and 24.0h roll over). A future stamp clamps to "0s ago".
export function _formatRelativeAge(unixSec) {
  const t = (typeof unixSec === "number" || typeof unixSec === "string") && unixSec !== ""
    ? Number(unixSec) : NaN;
  if (!Number.isFinite(t) || t <= 0) return "-";
  const ageS = Math.max(0, (Date.now() / 1000) - t);
  if (Math.round(ageS) < 60)          return `${Math.round(ageS)}s ago`;
  if (Math.round(ageS / 60) < 60)     return `${Math.round(ageS / 60)}m ago`;
  const h = (ageS / 3600).toFixed(1);
  if (Number(h) < 24)                 return `${h}h ago`;
  return `${Math.max(1, Math.round(ageS / 86400))}d ago`;
}
