// rc-gep/renderer/app.js
//
// Amberstone desktop window renderer (RM-2154 look-and-feel prototype).
// Hash-routed single page: Home, Comp Book, TFT review, League review, About
// and legal.
// Driven by the scrubbed preview data in ./data/mock_data.js; makes NO network
// request (the page CSP sets connect-src 'none') and loads NO ad SDK - the
// Overwolf Ads slot is a sized placeholder in the desktop window only.
//
// Focus rule: filter controls are rendered once per page visit; a filter or
// selection change repaints only the list and the detail pane, so keyboard
// focus in the search box or on a list entry is never destroyed.
//
// The module is import-safe under node (no DOM access at import time), so the
// node test sweep parses it as a real ES module.
//
// ASCII only.

"use strict";

import { MOCK } from "./data/mock_data.js";
import {
  AD_SLOT,
  NAV,
  SOURCE_FILTERS,
  boardStages,
  costClass,
  countBySource,
  countLabel,
  evidenceLine,
  filterComps,
  formatDuration,
  formatTimestamp,
  initials,
  ordinal,
  parseRoute,
  pickSelected,
  placementBand,
  postGameFacts,
  routeHref,
  sortBoard,
  sourceLabel,
  splitTraits,
  unitInfo,
} from "./model.js";
import { groupThousands, lolReview, timelineRows } from "./lol_model.js";

export const RIOT_DISCLAIMER =
  "Amberstone isn't endorsed by Riot Games and doesn't reflect the views or " +
  "opinions of Riot Games or anyone officially involved in producing or " +
  "managing Riot Games properties. Riot Games, and all associated properties " +
  "are trademarks or registered trademarks of Riot Games, Inc.";

export function esc(value) {
  return String(value == null ? "" : value)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

const state = {
  page: null,
  compId: null,
  filters: { source: "all", cost: null, query: "" },
};

// ---------------------------------------------------------------------------
// Small render helpers (return HTML strings; every value goes through esc()).
// ---------------------------------------------------------------------------

function unitTile(unit, opts = {}) {
  const star = opts.star ? '<span class="tile-star">' + esc(opts.star) + "-star</span>" : "";
  const three = unit.threeStar ? '<span class="tile-flag">3-star target</span>' : "";
  const cost = unit.cost == null ? "" : '<span class="tile-cost">' + esc(unit.cost) + "g</span>";
  return (
    '<li class="tile ' + costClass(unit.cost) + '">' +
    '<span class="tile-mono" aria-hidden="true">' + esc(initials(unit.name)) + "</span>" +
    '<span class="tile-name">' + esc(unit.name) + "</span>" +
    '<span class="tile-meta">' + cost + star + three + "</span>" +
    "</li>"
  );
}

function sourceBadge(origin) {
  return '<span class="badge badge-' + esc(origin) + '">' + esc(sourceLabel(origin)) + "</span>";
}

function itemChips(names) {
  if (!names || names.length === 0) return '<p class="muted small">No items</p>';
  return (
    '<ul class="chips" aria-label="Items">' +
    names.map((n) => '<li class="chip chip-item">' + esc(n) + "</li>").join("") +
    "</ul>"
  );
}

// ---------------------------------------------------------------------------
// Pages
// ---------------------------------------------------------------------------

function renderHome() {
  const book = MOCK.compbook;
  const pg = MOCK.post_game;
  const pinned = book.comps.find((c) => c.comp_id === book.selected_comp_id) || book.comps[0];
  const counts = countBySource(book.comps);
  const band = placementBand(pg.placement, pg.lobby_size);
  const countRows = SOURCE_FILTERS.filter((f) => f.id !== "all")
    .map(
      (f) =>
        '<li><a class="stat-link" href="' + esc(routeHref("compbook")) + '" data-source="' + esc(f.id) + '">' +
        '<span class="stat-num">' + esc(counts[f.id]) + "</span>" +
        '<span class="stat-label">' + esc(f.label) + "</span></a></li>"
    )
    .join("");
  return (
    '<header class="page-head"><h1 id="page-title" tabindex="-1">Welcome back</h1>' +
    '<p class="lead">Your Comp Book and your last game, in one place.</p></header>' +
    '<div class="home-grid">' +
    '<section class="card card-hero place-' + esc(band) + '" aria-labelledby="h-last">' +
    '<h2 id="h-last">Last game</h2>' +
    '<p class="hero-place"><span class="hero-num">' + esc(ordinal(pg.placement)) + "</span>" +
    '<span class="hero-of">of ' + esc(pg.lobby_size) + "</span></p>" +
    '<p class="muted">' + esc(pg.queue_label) + " - Set " + esc(pg.set_number) + " - " +
    esc(formatTimestamp(pg.timestamp)) + " - " + esc(formatDuration(pg.duration_s)) + "</p>" +
    '<a class="btn btn-primary" href="' + esc(routeHref("review")) + '">Open post-game review</a>' +
    "</section>" +
    '<section class="card" aria-labelledby="h-pinned">' +
    '<h2 id="h-pinned">Pinned line</h2>' +
    '<p class="card-title">' + esc(pinned.label) + " " + sourceBadge(pinned.origin) + "</p>" +
    '<p class="muted">Carry: ' + esc(pinned.carry.name) + "</p>" +
    itemChips(pinned.carry.items.map((i) => i.name)) +
    '<a class="btn btn-ghost" href="' + esc(routeHref("compbook", pinned.comp_id)) + '">Open in Comp Book</a>' +
    "</section>" +
    '<section class="card" aria-labelledby="h-book">' +
    '<h2 id="h-book">Comp Book</h2>' +
    '<p class="muted">Set ' + esc(book.set_id) + " - " + esc(counts.all) + " lines</p>" +
    '<ul class="stat-list">' + countRows + "</ul>" +
    "</section>" +
    '<section class="card" aria-labelledby="h-live">' +
    '<h2 id="h-live">In game</h2>' +
    "<p>During a TFT game Amberstone shows the Comp Book line you picked before the game. " +
    "It never gives live board advice.</p>" +
    '<p class="status-line"><span class="dot dot-wait" aria-hidden="true"></span>' +
    "Live game connection: waiting for Overwolf approval</p>" +
    "</section>" +
    "</div>"
  );
}

function renderCompBookShell() {
  const counts = countBySource(MOCK.compbook.comps);
  const f = state.filters;
  const sourceBtns = SOURCE_FILTERS.map(
    (s) =>
      '<button type="button" class="seg" data-filter-source="' + esc(s.id) + '" aria-pressed="' +
      (f.source === s.id ? "true" : "false") + '">' + esc(s.label) +
      ' <span class="seg-count">' + esc(counts[s.id]) + "</span></button>"
  ).join("");
  const costBtns = [null, 1, 2, 3, 4, 5]
    .map(
      (c) =>
        '<button type="button" class="seg seg-cost ' + (c == null ? "" : costClass(c)) +
        '" data-filter-cost="' + (c == null ? "any" : c) + '" aria-pressed="' +
        (f.cost === c ? "true" : "false") + '">' + (c == null ? "Any" : c + "g") + "</button>"
    )
    .join("");
  return (
    '<header class="page-head page-head-row"><div><h1 id="page-title" tabindex="-1">Comp Book</h1>' +
    '<p class="lead">Set ' + esc(MOCK.compbook.set_id) + " lines from your own games and set data. " +
    "Pick one before a game; it is what you see in game.</p></div></header>" +
    '<div class="filters" role="search">' +
    '<div class="filter-group" role="group" aria-label="Source">' + sourceBtns + "</div>" +
    '<div class="filter-group" role="group" aria-label="Carry cost">' + costBtns + "</div>" +
    '<label class="search"><span class="search-label">Search</span>' +
    '<input id="cb-query" type="search" autocomplete="off" spellcheck="false" ' +
    'placeholder="Unit, trait or item" value="' + esc(f.query) + '"></label>' +
    "</div>" +
    '<div class="cb-layout">' +
    '<nav class="cb-list" aria-label="Comp Book lines"><p class="cb-count muted small" id="cb-count" aria-live="polite"></p>' +
    '<ul id="cb-items"></ul></nav>' +
    '<section class="cb-detail card" id="cb-detail" aria-live="polite"></section>' +
    "</div>"
  );
}

function compListItem(c, selectedId) {
  const traits = (c.trait_targets || []).map((t) => t.trait + " " + t.count).join(" - ");
  return (
    '<li><a class="cb-item" href="' + esc(routeHref("compbook", c.comp_id)) + '" data-comp="' + esc(c.comp_id) + '"' +
    (c.comp_id === selectedId ? ' aria-current="true"' : "") + ">" +
    '<span class="cb-item-mono ' + costClass(c.carry.cost) + '" aria-hidden="true">' + esc(initials(c.carry.name)) + "</span>" +
    '<span class="cb-item-body"><span class="cb-item-title">' + esc(c.label) + "</span>" +
    '<span class="cb-item-sub">' + esc(c.carry.name) + (traits ? " - " + esc(traits) : "") + "</span></span>" +
    sourceBadge(c.origin) +
    "</a></li>"
  );
}

function compDetail(c) {
  if (!c) {
    return '<h2 class="detail-title">No lines match</h2><p class="muted">Clear a filter to see more of your Comp Book.</p>';
  }
  const carryUnit = unitInfo(c, c.carry.unit_api);
  const stages = boardStages(c)
    .map(
      (s) =>
        '<div class="stage"><h4 class="stage-label">' + esc(s.label) + ' <span class="muted small">' +
        esc(countLabel(s.units.length, "unit")) + "</span></h4>" +
        '<ul class="tiles">' + s.units.map((u) => unitTile(u)).join("") + "</ul></div>"
    )
    .join("");
  const traits = (c.trait_targets || []).length
    ? '<ul class="chips">' +
      c.trait_targets.map((t) => '<li class="chip chip-trait">' + esc(t.trait) + " " + esc(t.count) + "</li>").join("") +
      "</ul>"
    : '<p class="muted small">No trait target recorded</p>';
  const notes = c.notes ? '<p class="detail-notes">' + esc(c.notes) + "</p>" : "";
  const inferred = c.inferred
    ? '<p class="muted small">Some trait counts are read from patch notes while set data is incomplete.</p>'
    : "";
  return (
    '<div class="detail-head"><h2 class="detail-title" id="cb-detail-title" tabindex="-1">' + esc(c.label) + "</h2>" +
    sourceBadge(c.origin) + "</div>" +
    '<p class="muted">' + esc(evidenceLine(c)) + "</p>" + notes +
    '<div class="detail-grid">' +
    '<div class="carry"><h3>Carry</h3><ul class="tiles tiles-lg">' + unitTile(carryUnit) + "</ul>" +
    itemChips(c.carry.items.map((i) => i.name)) + "</div>" +
    '<div class="targets"><h3>Trait targets</h3>' + traits + inferred + "</div>" +
    "</div>" +
    '<h3>Board by stage</h3><div class="stages">' + stages + "</div>"
  );
}

function renderReview() {
  const m = MOCK.post_game;
  const band = placementBand(m.placement, m.lobby_size);
  const { active, inactive } = splitTraits(m.traits);
  const stat = (label, value) =>
    '<div class="stat"><dt>' + esc(label) + "</dt><dd>" + esc(value == null ? "-" : value) + "</dd></div>";
  const units = sortBoard(m.board)
    .map(
      (u) =>
        '<li class="unit-card ' + costClass(u.cost) + '">' +
        '<div class="unit-head"><span class="tile-mono" aria-hidden="true">' + esc(initials(u.name)) + "</span>" +
        '<div><p class="unit-name">' + esc(u.name) + "</p>" +
        '<p class="muted small">' + esc(u.star) + "-star - " + esc(u.cost) + "g</p></div></div>" +
        (u.items.length
          ? '<ul class="chips">' + u.items.map((i) => '<li class="chip chip-item">' + esc(i) + "</li>").join("") + "</ul>"
          : '<p class="muted small">No items</p>') +
        '<p class="unit-traits small">' + esc(u.traits.join(" - ")) + "</p>" +
        "</li>"
    )
    .join("");
  const traitRow = (t) =>
    '<li class="trait-row' + (t.active ? " is-active" : "") + '">' +
    '<span class="trait-name">' + esc(t.name) + "</span>" +
    '<span class="trait-units">' + esc(countLabel(t.units, "unit")) + "</span>" +
    '<span class="trait-tier">' + (t.active ? "Tier " + esc(t.tier) : "Inactive") + "</span></li>";
  const facts = postGameFacts(m).map((f) => "<li>" + esc(f) + "</li>").join("");
  return (
    '<header class="page-head"><h1 id="page-title" tabindex="-1">TFT post-game review</h1>' +
    '<p class="lead">Your last TFT game only. Your board, your traits, your numbers.</p></header>' +
    '<section class="card review-hero place-' + esc(band) + '" aria-labelledby="h-result">' +
    '<div class="review-place"><h2 id="h-result" class="sr-only">Result</h2>' +
    '<span class="hero-num">' + esc(ordinal(m.placement)) + '</span><span class="hero-of">of ' + esc(m.lobby_size) + "</span></div>" +
    '<div class="review-meta"><p class="review-title">' + esc(m.queue_label) + " - Set " + esc(m.set_number) + "</p>" +
    '<p class="muted">' + esc(formatTimestamp(m.timestamp)) + "</p></div>" +
    '<dl class="stats">' +
    stat("Duration", formatDuration(m.duration_s)) +
    stat("Level", m.level) +
    stat("Gold left", m.gold_left) +
    stat("Last round", m.last_round) +
    stat("Final HP", m.hp_final) +
    "</dl></section>" +
    '<div class="review-grid">' +
    '<section class="card" aria-labelledby="h-board"><h2 id="h-board">Final board</h2>' +
    '<ul class="unit-grid">' + units + "</ul></section>" +
    '<div class="review-side">' +
    '<section class="card" aria-labelledby="h-traits"><h2 id="h-traits">Traits</h2>' +
    '<ul class="trait-list">' + active.map(traitRow).join("") + inactive.map(traitRow).join("") + "</ul></section>" +
    '<section class="card" aria-labelledby="h-facts"><h2 id="h-facts">At a glance</h2>' +
    '<ul class="facts">' + facts + "</ul></section>" +
    "</div></div>"
  );
}

// League of Legends post-game review (s185 C29). Mirrors renderReview: one
// result hero, the build and timeline on the left, loadout and facts on the
// right. Every block and stat is omitted when its GEP source is absent; the
// page reads only the user's own row (lol_model.js) and has no control of any
// kind.
export function renderLolReview(record) {
  const v = lolReview(record);
  const head =
    '<header class="page-head"><h1 id="page-title" tabindex="-1">League post-game review</h1>' +
    '<p class="lead">Your last League game only. Your champion, your build, your numbers.</p></header>';
  if (!v) {
    return (
      head +
      '<section class="card review-empty" aria-labelledby="h-lol-empty"><h2 id="h-lol-empty">No League game recorded yet</h2>' +
      "<p>When your next League game ends, its review appears here.</p></section>"
    );
  }
  const stat = (label, value, sub) =>
    value == null
      ? ""
      : '<div class="stat"><dt>' + esc(label) + "</dt><dd>" + esc(value) +
        (sub == null ? "" : '<span class="stat-sub">' + esc(sub) + "</span>") + "</dd></div>";
  const kda =
    v.kills != null && v.deaths != null && v.assists != null ? v.kills + " / " + v.deaths + " / " + v.assists : null;
  const stats =
    stat("KDA", kda) +
    stat("CS", v.cs, v.csPerMin == null ? null : v.csPerMin + " / min") +
    stat("Gold", groupThousands(v.gold), v.goldPerMin == null ? null : v.goldPerMin + " / min") +
    stat("Vision score", v.visionScore) +
    stat("Champion damage", groupThousands(v.damageDealt)) +
    stat("Damage taken", groupThousands(v.damageTaken)) +
    // The level timeline ends at the final level; show it here only without one.
    (v.levels.length ? "" : stat("Level", v.level));
  const resultWord = v.result === "win" ? "Victory" : v.result === "loss" ? "Defeat" : null;
  const band = v.result === "win" ? "first" : v.result === "loss" ? "bottom" : "unknown";
  const title = [v.champion, v.role].filter(Boolean).join(" - ");
  const when = v.recordedAt ? formatTimestamp(v.recordedAt) : "-";
  const sub = [v.queue, v.durationS == null ? null : formatDuration(v.durationS), when === "-" ? null : when]
    .filter(Boolean)
    .join(" - ");
  const meta =
    title || sub
      ? '<div class="review-meta">' + (title ? '<p class="review-title">' + esc(title) + "</p>" : "") +
        (sub ? '<p class="muted">' + esc(sub) + "</p>" : "") + "</div>"
      : "";
  const hero =
    '<section class="card review-hero review-hero-lol place-' + esc(band) + '" aria-labelledby="h-lol-result">' +
    '<h2 id="h-lol-result" class="sr-only">Result</h2>' +
    (resultWord ? '<div class="review-place"><span class="hero-num">' + esc(resultWord) + "</span></div>" : "") +
    meta +
    (stats ? '<dl class="stats">' + stats + "</dl>" : "") +
    "</section>";

  const build = v.build.length
    ? '<section class="card" aria-labelledby="h-lol-build"><h2 id="h-lol-build">Final build</h2>' +
      '<ul class="item-grid">' +
      v.build
        .map(
          (b) =>
            '<li class="item-tile' + (b.trinket ? " is-trinket" : "") + '">' +
            '<span class="tile-mono" aria-hidden="true">' + esc(initials(b.name.replace(/'/g, ""))) + "</span>" +
            '<span class="item-name">' + esc(b.name) + "</span>" +
            (b.trinket ? '<span class="item-meta">Trinket</span>' : "") + "</li>"
        )
        .join("") +
      "</ul></section>"
    : "";

  const rows = timelineRows(v);
  const levels = v.levels.length
    ? '<h3>Level ups</h3><ol class="lvl-strip">' +
      v.levels
        .map(
          (l) =>
            '<li class="lvl-chip"><span class="sr-only">Level </span><span class="lvl-num">' + esc(l.level) +
            '</span><span class="sr-only"> at </span><span class="lvl-time">' + esc(formatDuration(l.t)) + "</span></li>"
        )
        .join("") +
      "</ol>"
    : "";
  const events = rows.length
    ? '<h3>Game events</h3><ol class="tl-list">' +
      rows
        .map(
          (r) =>
            '<li class="tl-row tl-' + esc(r.kind) + '"><span class="tl-time">' + esc(formatDuration(r.t)) + "</span>" +
            '<span class="tl-tag">' + esc(r.label) + "</span>" +
            (r.detail ? '<span class="tl-detail">' + esc(r.detail) + "</span>" : "") + "</li>"
        )
        .join("") +
      "</ol>"
    : "";
  const timeline =
    levels || events
      ? '<section class="card" aria-labelledby="h-lol-timeline"><h2 id="h-lol-timeline">Timeline</h2>' +
        levels + events + "</section>"
      : "";

  const chipList = (names, cls) =>
    '<ul class="chips">' + names.map((n) => '<li class="chip ' + cls + '">' + esc(n) + "</li>").join("") + "</ul>";
  const row = (label, body) => '<div class="loadout-row"><dt>' + esc(label) + "</dt><dd>" + body + "</dd></div>";
  const r = v.runes || {};
  const tree = (name, runes, fallback) => {
    if (runes && runes.length) return row(name || fallback, chipList(runes, "chip-rune"));
    return name ? row(fallback, chipList([name], "chip-rune")) : "";
  };
  const loadoutRows =
    (v.spells.length ? row("Spells", chipList(v.spells, "chip-spell")) : "") +
    (r.keystone ? row("Keystone", chipList([r.keystone], "chip-key")) : "") +
    tree(r.primaryTree, r.primary, "Primary") +
    tree(r.secondaryTree, r.secondary, "Secondary");
  const loadout = loadoutRows
    ? '<section class="card" aria-labelledby="h-lol-loadout"><h2 id="h-lol-loadout">Runes and spells</h2>' +
      '<dl class="loadout">' + loadoutRows + "</dl></section>"
    : "";
  const facts = v.facts.length
    ? '<section class="card" aria-labelledby="h-lol-facts"><h2 id="h-lol-facts">At a glance</h2>' +
      '<ul class="facts">' + v.facts.map((f) => "<li>" + esc(f) + "</li>").join("") + "</ul></section>"
    : "";
  const left = build + timeline;
  const right = loadout + facts;
  return (
    head +
    hero +
    (left || right
      ? '<div class="review-grid">' +
        '<div class="review-main">' + left + "</div>" +
        '<div class="review-side">' + right + "</div></div>"
      : "")
  );
}

function renderAbout() {
  return (
    '<header class="page-head"><h1 id="page-title" tabindex="-1">About and legal</h1>' +
    '<p class="lead">Amberstone is a Teamfight Tactics and League of Legends companion: a Comp Book you ' +
    "pick from before a TFT game, and a review of your own games after.</p></header>" +
    '<div class="about-grid">' +
    '<section class="card" aria-labelledby="h-rules"><h2 id="h-rules">What Amberstone never does</h2>' +
    '<ul class="facts">' +
    "<li>No live board advice during a TFT game.</li>" +
    "<li>No live coaching during a League game.</li>" +
    "<li>No augment data, anywhere.</li>" +
    "<li>No win rates, anywhere.</li>" +
    "<li>Post-game review shows only your own data.</li>" +
    "</ul></section>" +
    '<section class="card" aria-labelledby="h-legal"><h2 id="h-legal">Your data and ads</h2>' +
    "<p>Ads appear in this desktop window only, never in game.</p>" +
    '<ul class="link-list">' +
    '<li><a href="https://amberstone.lol/terms" rel="noopener noreferrer" target="_blank">Terms of use (EULA)</a></li>' +
    '<li><a href="https://amberstone.lol/privacy" rel="noopener noreferrer" target="_blank">Privacy policy</a></li>' +
    "</ul>" +
    '<h3 id="h-privacy" class="privacy-head">Privacy</h3>' +
    '<p class="muted">See or change how ad partners may use your data, at any time.</p>' +
    '<button type="button" class="btn btn-ghost" data-action="manage-ad-privacy" ' +
    'aria-describedby="ad-privacy-status">Manage ad privacy</button>' +
    '<p class="muted small" id="ad-privacy-status" role="status" aria-live="polite"></p>' +
    "</section>" +
    '<section class="card about-wide" aria-labelledby="h-disclaimer"><h2 id="h-disclaimer">Riot Games</h2>' +
    "<p>" + esc(RIOT_DISCLAIMER) + "</p></section>" +
    "</div>"
  );
}

// ---------------------------------------------------------------------------
// Shell
// ---------------------------------------------------------------------------

// Stroke-only 24x24 nav glyphs (authored here; no icon font, no third-party art).
const NAV_ICONS = {
  home: "M3 11 12 3l9 8M5 9.5V21h5v-6h4v6h5V9.5",
  compbook: "M5 4.5A1.5 1.5 0 0 1 6.5 3H19v15H6.5A1.5 1.5 0 0 0 5 19.5zM5 19.5A1.5 1.5 0 0 0 6.5 21H19M9 7h6M9 10.5h6",
  review: "M3 21h18M6 21V12M11 21V6M16 21v-6M21 21V9",
  "league-review": "M12 3l8 3v6c0 4.6-3.4 8.2-8 9-4.6-.8-8-4.4-8-9V6zM9 12l2 2 4-4",
  about: "M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18zM12 11v6M12 7.5v.5",
};

function navIcon(page) {
  return (
    '<svg class="nav-icon" viewBox="0 0 24 24" aria-hidden="true" focusable="false">' +
    '<path d="' + esc(NAV_ICONS[page] || NAV_ICONS.home) + '"/></svg>'
  );
}

export function shellHtml() {
  const navLinks = NAV.map(
    (n) =>
      '<li><a class="nav-link" href="' + esc(routeHref(n.page)) + '" data-page="' + esc(n.page) +
      '" title="' + esc(n.label) + '">' +
      navIcon(n.page) +
      '<span class="nav-text">' + esc(n.label) + "</span></a></li>"
  ).join("");
  return (
    '<a class="skip-link" href="#main">Skip to content</a>' +
    '<div class="app">' +
    '<header class="topbar">' +
    '<a class="brand" href="#/home"><svg class="brand-mark" viewBox="0 0 64 64" aria-hidden="true">' +
    '<rect width="64" height="64" rx="12" fill="#16130e"/>' +
    '<polygon points="32,10 52,24 44,52 20,52 12,24" fill="#f0a830"/>' +
    '<polygon points="32,10 52,24 32,30 12,24" fill="#ffc14d"/>' +
    '<polygon points="32,30 44,52 20,52" fill="#d98b1f"/></svg>' +
    '<span class="brand-name">Amberstone</span></a>' +
    '<p class="topbar-status"><span class="pill pill-preview">Preview data</span>' +
    '<span class="pill"><span class="dot dot-wait" aria-hidden="true"></span>Live game: waiting for Overwolf approval</span></p>' +
    "</header>" +
    '<nav class="sidenav" aria-label="Primary"><ul>' + navLinks + "</ul></nav>" +
    '<main id="main" class="main" tabindex="-1"></main>' +
    '<aside class="adrail" aria-label="Advertisement">' +
    '<p class="ad-label">Advertisement</p>' +
    '<div class="ad-slot" id="ad-slot" data-ad-width="' + AD_SLOT.width + '" data-ad-height="' + AD_SLOT.height + '">' +
    '<p class="ad-slot-title">Overwolf Ads</p>' +
    '<p class="ad-slot-size">' + AD_SLOT.width + " x " + AD_SLOT.height + "</p>" +
    '<p class="ad-slot-note">Placeholder - no ad is loaded in this preview</p>' +
    "</div>" +
    '<p class="rail-disclaimer">' + esc(RIOT_DISCLAIMER) + "</p>" +
    "</aside>" +
    "</div>"
  );
}

function setNavCurrent(page) {
  for (const a of document.querySelectorAll(".nav-link")) {
    if (a.dataset.page === page) a.setAttribute("aria-current", "page");
    else a.removeAttribute("aria-current");
  }
}

function paintCompBook(focusDetail) {
  const comps = MOCK.compbook.comps;
  const visible = filterComps(comps, state.filters);
  const selected = pickSelected(visible, state.compId);
  const list = document.getElementById("cb-items");
  list.innerHTML = visible.map((c) => compListItem(c, selected && selected.comp_id)).join("");
  document.getElementById("cb-count").textContent =
    "Showing " + visible.length + " of " + comps.length + " lines";
  document.getElementById("cb-detail").innerHTML = compDetail(selected);
  for (const b of document.querySelectorAll("[data-filter-source]")) {
    b.setAttribute("aria-pressed", b.dataset.filterSource === state.filters.source ? "true" : "false");
  }
  for (const b of document.querySelectorAll("[data-filter-cost]")) {
    const v = b.dataset.filterCost === "any" ? null : Number(b.dataset.filterCost);
    b.setAttribute("aria-pressed", v === state.filters.cost ? "true" : "false");
  }
  if (focusDetail) {
    const h = document.getElementById("cb-detail-title");
    if (h) h.focus({ preventScroll: false });
  }
}

function selectComp(compId) {
  // Selection inside the Comp Book: update aria-current in place and repaint
  // only the detail pane, so the clicked list entry keeps focus.
  state.compId = compId;
  const visible = filterComps(MOCK.compbook.comps, state.filters);
  const selected = pickSelected(visible, compId);
  for (const a of document.querySelectorAll(".cb-item")) {
    if (selected && a.dataset.comp === selected.comp_id) a.setAttribute("aria-current", "true");
    else a.removeAttribute("aria-current");
  }
  document.getElementById("cb-detail").innerHTML = compDetail(selected);
}

// s185 C33: the League review reads the last FINISHED game from the main
// process (src/lol_recorder.js over the preload bridge). The main process
// answers record: null while a League game is running, so this page never
// shows anything from a game in progress. No bridge (a plain browser preview)
// means the bundled preview data. Never throws; any failure is the empty state.
export async function loadLeagueRecord(bridge, previewRecord) {
  if (!bridge || typeof bridge.lastReview !== "function") return previewRecord == null ? null : previewRecord;
  try {
    const res = await bridge.lastReview();
    return res && res.record && typeof res.record === "object" ? res.record : null;
  } catch (_err) {
    return null;
  }
}

function paintLeagueReview(main) {
  const bridge = window.amberstoneLeague;
  if (!bridge) {
    main.innerHTML = renderLolReview(MOCK.lol_post_game);
    return;
  }
  // Empty state first; the recorded game replaces it if one is stored.
  main.innerHTML = renderLolReview(null);
  loadLeagueRecord(bridge, null).then((record) => {
    if (state.page !== "league-review" || !record) return;
    main.innerHTML = renderLolReview(record);
  });
}

function render() {
  const route = parseRoute(window.location.hash);
  const main = document.getElementById("main");
  if (route.page === "compbook" && state.page === "compbook") {
    selectComp(route.compId);
    return;
  }
  state.page = route.page;
  state.compId = route.compId;
  setNavCurrent(route.page);
  if (route.page === "compbook") {
    main.innerHTML = renderCompBookShell();
    paintCompBook(false);
  } else if (route.page === "review") {
    main.innerHTML = renderReview();
  } else if (route.page === "league-review") {
    paintLeagueReview(main);
  } else if (route.page === "about") {
    main.innerHTML = renderAbout();
  } else {
    main.innerHTML = renderHome();
  }
  document.title = (document.getElementById("page-title") || {}).textContent + " - Amberstone";
  main.scrollTop = 0;
}

function onClick(ev) {
  const src = ev.target.closest("[data-filter-source]");
  if (src) {
    state.filters.source = src.dataset.filterSource;
    paintCompBook(false);
    return;
  }
  const cost = ev.target.closest("[data-filter-cost]");
  if (cost) {
    state.filters.cost = cost.dataset.filterCost === "any" ? null : Number(cost.dataset.filterCost);
    paintCompBook(false);
    return;
  }
  const statLink = ev.target.closest("[data-source]");
  if (statLink) {
    state.filters = { source: statLink.dataset.source, cost: null, query: "" };
    return; // the href routes to the Comp Book, which paints with this filter
  }
  const manage = ev.target.closest('[data-action="manage-ad-privacy"]');
  if (manage) {
    openAdPrivacy(window.amberstonePrivacy).then((text) => {
      const status = document.getElementById("ad-privacy-status");
      if (status) status.textContent = text;
    });
  }
}

// Section 2c (b): the Manage button opens the Overwolf ad-privacy settings
// window through the preload bridge (src/preload.cjs -> src/consent.js). It is
// shown to every user. Resolves to the status line to show ("" on success);
// never throws and never shows a raw error.
export const AD_PRIVACY_MESSAGES = Object.freeze({
  unavailable: "Ad privacy settings open in the installed Amberstone app.",
  failed: "Ad privacy settings could not open. Try again in a moment.",
});

export async function openAdPrivacy(bridge) {
  if (!bridge || typeof bridge.openAdPrivacySettings !== "function") {
    return AD_PRIVACY_MESSAGES.unavailable;
  }
  try {
    const res = await bridge.openAdPrivacySettings();
    if (res && res.ok) return "";
    if (res && res.reason === "cmp-api-missing") return AD_PRIVACY_MESSAGES.unavailable;
    return AD_PRIVACY_MESSAGES.failed;
  } catch (_err) {
    return AD_PRIVACY_MESSAGES.failed;
  }
}

function onInput(ev) {
  if (ev.target && ev.target.id === "cb-query") {
    state.filters.query = ev.target.value;
    paintCompBook(false);
  }
}

export function init() {
  document.body.innerHTML = shellHtml();
  // Size the ad slot from AD_SLOT through the CSSOM (allowed under the CSP;
  // an inline style attribute would not be).
  const slot = document.getElementById("ad-slot");
  slot.style.width = AD_SLOT.width + "px";
  slot.style.height = AD_SLOT.height + "px";
  document.addEventListener("click", onClick);
  document.addEventListener("input", onInput);
  window.addEventListener("hashchange", render);
  // A League game just ended: repaint the League review if it is open.
  if (window.amberstoneLeague && typeof window.amberstoneLeague.onReviewReady === "function") {
    window.amberstoneLeague.onReviewReady(() => {
      if (state.page === "league-review") paintLeagueReview(document.getElementById("main"));
    });
  }
  if (!window.location.hash) window.location.replace("#/home");
  render();
}

if (typeof document !== "undefined" && typeof window !== "undefined") {
  init();
}
