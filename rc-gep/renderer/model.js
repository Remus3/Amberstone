// rc-gep/renderer/model.js
//
// Pure view-model helpers for the Amberstone desktop window (RM-2154). No DOM,
// no network, no Electron: every function here is unit-tested under
// `node --test` (rc-gep/test/renderer_model.test.mjs).
//
// Compliance (docs/AMBERSTONE_PUBLIC_APP.md section 2): nothing here computes
// or exposes a win-rate, and nothing reads augment data. The preview data is
// already scrubbed by tools/build_amberstone_app_mock.py; this layer only
// filters, orders and formats it.
//
// ASCII only.

"use strict";

// Overwolf desktop ad unit. The slot is a sized PLACEHOLDER only: no ad SDK is
// loaded and no request is made (the window CSP sets connect-src 'none').
// 400x600 PROVISIONAL (RM-2154 Q1/Q5, pending operator confirm).
export const AD_SLOT = Object.freeze({ width: 400, height: 600 });

export const PAGES = Object.freeze(["home", "compbook", "review", "league-review", "about"]);

export const NAV = Object.freeze([
  { page: "home", label: "Home" },
  { page: "compbook", label: "Comp Book" },
  { page: "review", label: "TFT review" },
  { page: "league-review", label: "League review" },
  { page: "about", label: "About and legal" },
]);

// RM-2162 B1 (docs/AMBERSTONE_PUBLIC_APP.md 2a RULING B): the first public
// submission has no "lobby" comp source; the shaper drops those rows too.
export const SOURCE_FILTERS = Object.freeze([
  { id: "all", label: "All" },
  { id: "operator", label: "Pinned" },
  { id: "own", label: "Your games" },
  { id: "solver", label: "Untested" },
]);

const SOURCE_LABELS = Object.freeze({
  operator: "Pinned",
  own: "Your games",
  solver: "Untested",
});

// S144-T-2791..2794 (first true-audit pass): the preview data is our own, but
// it is read from a generated file and later from a live feed, so every
// helper below takes any value without throwing, never resolves a data key
// through Object.prototype, and never reads an absent value as 0.

const hasOwn = (obj, key) => Object.prototype.hasOwnProperty.call(obj, key);

function isObj(v) {
  return v !== null && typeof v === "object" && !Array.isArray(v);
}

function list(v) {
  return Array.isArray(v) ? v : [];
}

// A finite number, or a plain decimal string; everything else (null, "",
// booleans, arrays, objects, "12abc") is NaN, never Number()'s 0 or 1.
function toNum(v) {
  if (typeof v === "number") return Number.isFinite(v) ? v : NaN;
  if (typeof v === "string" && /^\s*-?\d+(\.\d+)?\s*$/.test(v)) return Number(v);
  return NaN;
}

// Sort key: a number, else 0.
function sortKey(v) {
  const n = toNum(v);
  return Number.isNaN(n) ? 0 : n;
}

export function sourceLabel(origin) {
  return typeof origin === "string" && hasOwn(SOURCE_LABELS, origin) ? SOURCE_LABELS[origin] : "Untested";
}

// Route grammar: "#/<page>" or "#/compbook/<comp_id>". Anything else is home.
export function parseRoute(hash) {
  const raw = String(hash || "").replace(/^#\/?/, "");
  const parts = raw.split("/").filter(Boolean).map((p) => {
    try {
      return decodeURIComponent(p);
    } catch (_err) {
      return p;
    }
  });
  const page = PAGES.includes(parts[0]) ? parts[0] : "home";
  const compId = page === "compbook" && parts[1] ? parts[1] : null;
  return { page, compId };
}

export function routeHref(page, compId) {
  const p = PAGES.includes(page) ? page : "home";
  if (p === "compbook" && compId) return "#/compbook/" + encodeURIComponent(compId);
  return "#/" + p;
}

const STAGE_IDS = ["early", "mid", "late"];

// The unit api names on one board stage: non-empty strings only, so a string
// board is never iterated character by character and a null slot is skipped.
function stageApis(comp, stage) {
  const boards = isObj(comp) && isObj(comp.boards) ? comp.boards : {};
  const apis = hasOwn(boards, stage) ? boards[stage] : null;
  return list(apis).filter((api) => typeof api === "string" && api !== "");
}

export function unitsOf(comp) {
  const all = new Set();
  for (const stage of STAGE_IDS) {
    for (const api of stageApis(comp, stage)) all.add(api);
  }
  return [...all].map((api) => unitInfo(comp, api));
}

export function unitInfo(comp, api) {
  const units = isObj(comp) && isObj(comp.units) ? comp.units : {};
  const key = String(api);
  const u = hasOwn(units, key) && isObj(units[key]) ? units[key] : {};
  const name = typeof u.name === "string" && u.name ? u.name : api;
  return { api, name, cost: Number.isInteger(u.cost) ? u.cost : null };
}

// filters: { source: "all"|origin, cost: null|1..5, query: string }. A cost
// outside 1..5 (a blank DOM value, "abc", 0, 2.5) is no cost filter at all,
// never a filter that hides every comp.
export function filterComps(comps, filters = {}) {
  const f = isObj(filters) ? filters : {};
  const source = f.source || "all";
  const c0 = toNum(f.cost);
  const cost = Number.isInteger(c0) && c0 >= 1 && c0 <= 5 ? c0 : null;
  const q = String(f.query || "").trim().toLowerCase();
  return list(comps).filter((c) => {
    if (!isObj(c)) return false;
    if (source !== "all" && c.origin !== source) return false;
    const carry = isObj(c.carry) ? c.carry : null;
    if (cost != null && (!carry || carry.cost !== cost)) return false;
    if (!q) return true;
    const hay = [
      c.label,
      carry && carry.name,
      ...list(c.trait_targets).map((t) => (isObj(t) ? t.trait : null)),
      ...unitsOf(c).map((u) => u.name),
      ...list(carry && carry.items).map((i) => (isObj(i) ? i.name : null)),
    ]
      .filter((s) => typeof s === "string" && s !== "")
      .join(" ")
      .toLowerCase();
    return hay.includes(q);
  });
}

// "all" counts every comp row; only the three real origins have their own
// bucket (an origin of "all" or "toString" is not one).
export function countBySource(comps) {
  const out = { all: 0, operator: 0, own: 0, solver: 0 };
  for (const c of list(comps)) {
    if (!isObj(c)) continue;
    out.all += 1;
    if (typeof c.origin === "string" && hasOwn(SOURCE_LABELS, c.origin)) out[c.origin] += 1;
  }
  return out;
}

// The comp to show in the detail pane: the routed one if it survives the
// filter, else the first visible comp, else null.
export function pickSelected(visible, compId) {
  const rows = list(visible);
  if (rows.length === 0) return null;
  return rows.find((c) => isObj(c) && c.comp_id === compId) || rows[0];
}

export function boardStages(comp) {
  const threeStar = new Set(list(isObj(comp) ? comp.three_star : null));
  return [
    { id: "early", label: "Early" },
    { id: "mid", label: "Mid" },
    { id: "late", label: "Late" },
  ].map((s) => ({
    id: s.id,
    label: s.label,
    units: stageApis(comp, s.id).map((api) => ({
      ...unitInfo(comp, api),
      threeStar: threeStar.has(api),
    })),
  }));
}

// Plain games count from the user's own history; never a rate. A games value
// that is not a non-negative integer is unknown, never printed verbatim.
export function evidenceLine(comp) {
  const c = isObj(comp) ? comp : {};
  const games = toNum(c.games);
  if (c.origin === "solver" || !Number.isInteger(games) || games < 0) {
    return "Not played yet - built from set data";
  }
  return "Seen in " + games + " of your games";
}

// "1 unit", "3 units". Non-integer counts (null and "" included) read "-".
export function countLabel(n, singular, pluralWord) {
  const v = toNum(n);
  if (!Number.isInteger(v)) return "- " + (pluralWord || singular + "s");
  return v + " " + (v === 1 ? singular : pluralWord || singular + "s");
}

export function costClass(cost) {
  return Number.isInteger(cost) && cost >= 1 && cost <= 5 ? "cost-" + cost : "cost-x";
}

export function initials(name) {
  const words = String(name || "?").replace(/[^A-Za-z0-9 ]/g, " ").split(/\s+/).filter(Boolean);
  if (words.length === 0) return "?";
  if (words.length === 1) return words[0].slice(0, 2).toUpperCase();
  return (words[0][0] + words[1][0]).toUpperCase();
}

export function ordinal(n) {
  const v = toNum(n);
  if (!Number.isInteger(v) || v < 1) return "-";
  const mod100 = v % 100;
  if (mod100 >= 11 && mod100 <= 13) return v + "th";
  const suffix = { 1: "st", 2: "nd", 3: "rd" }[v % 10] || "th";
  return v + suffix;
}

// Seconds -> "m:ss". An absent duration (null, "") reads "-", never "0:00".
export function formatDuration(seconds) {
  const s = toNum(seconds);
  if (!Number.isFinite(s) || s < 0) return "-";
  const m = Math.floor(s / 60);
  const r = Math.floor(s % 60);
  return m + ":" + String(r).padStart(2, "0");
}

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

// "2026-10-25 17:06:18" -> "Oct 25, 2026 17:06". Unparseable or out of range
// (day 0, Feb 30, hour 24, minute 60) -> "-".
export function formatTimestamp(ts) {
  const m = /^(\d{4})-(\d{2})-(\d{2})[ T](\d{2}):(\d{2})/.exec(String(ts || ""));
  if (!m) return "-";
  const year = Number(m[1]);
  const mon = Number(m[2]);
  const day = Number(m[3]);
  const month = MONTHS[mon - 1];
  if (!month) return "-";
  const daysInMonth = new Date(Date.UTC(year, mon, 0)).getUTCDate();
  if (day < 1 || day > daysInMonth) return "-";
  if (Number(m[4]) > 23 || Number(m[5]) > 59) return "-";
  return month + " " + day + ", " + m[1] + " " + m[4] + ":" + m[5];
}

// first / top (upper half) / bottom, or "unknown" for a placement that is not
// an integer in 1..lobby size. A lobby size that is not a positive integer
// falls back to 8.
export function placementBand(placement, lobbySize) {
  const p = toNum(placement);
  const s0 = toNum(lobbySize);
  const size = Number.isInteger(s0) && s0 >= 1 ? s0 : 8;
  if (!Number.isInteger(p) || p < 1 || p > size) return "unknown";
  if (p === 1) return "first";
  if (p <= size / 2) return "top";
  return "bottom";
}

// Active traits first (highest tier, then most units), then inactive ones.
// Non-object entries are dropped; a non-numeric tier or count sorts as 0.
export function splitTraits(traits) {
  const rows = list(traits).filter(isObj);
  const byStrength = (a, b) =>
    sortKey(b.tier) - sortKey(a.tier) || sortKey(b.units) - sortKey(a.units) ||
    String(a.name).localeCompare(String(b.name));
  return {
    active: rows.filter((t) => t.active).sort(byStrength),
    inactive: rows.filter((t) => !t.active).sort(byStrength),
  };
}

// Board sorted by cost desc, then star desc, then name. Non-object entries are
// dropped; a non-numeric cost or star sorts as 0.
export function sortBoard(board) {
  return list(board).filter(isObj).sort(
    (a, b) =>
      sortKey(b.cost) - sortKey(a.cost) || sortKey(b.star) - sortKey(a.star) ||
      String(a.name).localeCompare(String(b.name))
  );
}

// Factual post-game lines from the user's own match. Observations only: no
// win-rate, no augment, no other player's data. A malformed match yields
// fewer facts, never a throw or an "undefined" in a line.
export function postGameFacts(match) {
  const facts = [];
  const m = isObj(match) ? match : {};
  const board = list(m.board).filter(isObj);
  if (board.length) {
    const withItems = board.filter((u) => list(u.items).length > 0).length;
    const itemCount = board.reduce((n, u) => n + list(u.items).length, 0);
    facts.push(
      itemCount + " items across " + withItems + " of " + board.length + " units on your final board"
    );
    const twoPlus = board.filter((u) => sortKey(u.star) >= 2).length;
    facts.push(twoPlus + " of " + board.length + " units were 2-star or better");
  }
  const { active } = splitTraits(m.traits);
  if (active.length) {
    const top = active[0].name;
    facts.push(
      active.length + " traits active at the end" +
        (typeof top === "string" && top !== "" ? "; strongest: " + top : "")
    );
  }
  if (Number.isInteger(m.level) && Number.isInteger(m.gold_left)) {
    facts.push("Ended at level " + m.level + " with " + m.gold_left + " gold unspent");
  }
  return facts;
}
