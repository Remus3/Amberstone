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

const SOURCE_LABELS = {
  operator: "Pinned",
  own: "Your games",
  solver: "Untested",
};

export function sourceLabel(origin) {
  return SOURCE_LABELS[origin] || "Untested";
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

export function unitsOf(comp) {
  const all = new Set();
  for (const stage of ["early", "mid", "late"]) {
    for (const api of (comp.boards && comp.boards[stage]) || []) all.add(api);
  }
  return [...all].map((api) => unitInfo(comp, api));
}

export function unitInfo(comp, api) {
  const u = (comp.units && comp.units[api]) || {};
  return { api, name: u.name || api, cost: Number.isInteger(u.cost) ? u.cost : null };
}

// filters: { source: "all"|origin, cost: null|1..5, query: string }
export function filterComps(comps, filters = {}) {
  const source = filters.source || "all";
  const cost = filters.cost == null ? null : Number(filters.cost);
  const q = String(filters.query || "").trim().toLowerCase();
  return (comps || []).filter((c) => {
    if (source !== "all" && c.origin !== source) return false;
    if (cost != null && (!c.carry || c.carry.cost !== cost)) return false;
    if (!q) return true;
    const hay = [
      c.label,
      c.carry && c.carry.name,
      ...(c.trait_targets || []).map((t) => t.trait),
      ...unitsOf(c).map((u) => u.name),
      ...((c.carry && c.carry.items) || []).map((i) => i.name),
    ]
      .filter(Boolean)
      .join(" ")
      .toLowerCase();
    return hay.includes(q);
  });
}

export function countBySource(comps) {
  const out = { all: 0, operator: 0, own: 0, solver: 0 };
  for (const c of comps || []) {
    out.all += 1;
    if (c.origin in out) out[c.origin] += 1;
  }
  return out;
}

// The comp to show in the detail pane: the routed one if it survives the
// filter, else the first visible comp, else null.
export function pickSelected(visible, compId) {
  if (!visible || visible.length === 0) return null;
  return visible.find((c) => c.comp_id === compId) || visible[0];
}

export function boardStages(comp) {
  const threeStar = new Set(comp.three_star || []);
  return [
    { id: "early", label: "Early" },
    { id: "mid", label: "Mid" },
    { id: "late", label: "Late" },
  ].map((s) => ({
    id: s.id,
    label: s.label,
    units: ((comp.boards && comp.boards[s.id]) || []).map((api) => ({
      ...unitInfo(comp, api),
      threeStar: threeStar.has(api),
    })),
  }));
}

// Plain games count from the user's own history; never a rate.
export function evidenceLine(comp) {
  if (comp.origin === "solver" || comp.games == null) {
    return "Not played yet - built from set data";
  }
  return "Seen in " + comp.games + " of your games";
}

// "1 unit", "3 units". Non-integer counts read "-".
export function countLabel(n, singular, pluralWord) {
  const v = Number(n);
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
  const v = Number(n);
  if (!Number.isInteger(v) || v < 1) return "-";
  const mod100 = v % 100;
  if (mod100 >= 11 && mod100 <= 13) return v + "th";
  const suffix = { 1: "st", 2: "nd", 3: "rd" }[v % 10] || "th";
  return v + suffix;
}

export function formatDuration(seconds) {
  const s = Number(seconds);
  if (!Number.isFinite(s) || s < 0) return "-";
  const m = Math.floor(s / 60);
  const r = Math.floor(s % 60);
  return m + ":" + String(r).padStart(2, "0");
}

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

// "2026-10-25 17:06:18" -> "Oct 25, 2026 17:06". Unparseable -> "-".
export function formatTimestamp(ts) {
  const m = /^(\d{4})-(\d{2})-(\d{2})[ T](\d{2}):(\d{2})/.exec(String(ts || ""));
  if (!m) return "-";
  const month = MONTHS[Number(m[2]) - 1];
  if (!month) return "-";
  return month + " " + Number(m[3]) + ", " + m[1] + " " + m[4] + ":" + m[5];
}

export function placementBand(placement, lobbySize) {
  const p = Number(placement);
  const size = Number(lobbySize) || 8;
  if (!Number.isInteger(p) || p < 1) return "unknown";
  if (p === 1) return "first";
  if (p <= size / 2) return "top";
  return "bottom";
}

// Active traits first (highest tier, then most units), then inactive ones.
export function splitTraits(traits) {
  const list = (traits || []).slice();
  const byStrength = (a, b) =>
    (b.tier || 0) - (a.tier || 0) || (b.units || 0) - (a.units || 0) ||
    String(a.name).localeCompare(String(b.name));
  return {
    active: list.filter((t) => t.active).sort(byStrength),
    inactive: list.filter((t) => !t.active).sort(byStrength),
  };
}

// Board sorted by cost desc, then star desc, then name.
export function sortBoard(board) {
  return (board || []).slice().sort(
    (a, b) =>
      (b.cost || 0) - (a.cost || 0) || (b.star || 0) - (a.star || 0) ||
      String(a.name).localeCompare(String(b.name))
  );
}

// Factual post-game lines from the user's own match. Observations only: no
// win-rate, no augment, no other player's data.
export function postGameFacts(match) {
  const facts = [];
  const board = match.board || [];
  if (board.length) {
    const withItems = board.filter((u) => (u.items || []).length > 0).length;
    const itemCount = board.reduce((n, u) => n + (u.items || []).length, 0);
    facts.push(
      itemCount + " items across " + withItems + " of " + board.length + " units on your final board"
    );
    const twoPlus = board.filter((u) => (u.star || 0) >= 2).length;
    facts.push(twoPlus + " of " + board.length + " units were 2-star or better");
  }
  const { active } = splitTraits(match.traits);
  if (active.length) {
    facts.push(active.length + " traits active at the end; strongest: " + active[0].name);
  }
  if (Number.isInteger(match.level) && Number.isInteger(match.gold_left)) {
    facts.push("Ended at level " + match.level + " with " + match.gold_left + " gold unspent");
  }
  return facts;
}
