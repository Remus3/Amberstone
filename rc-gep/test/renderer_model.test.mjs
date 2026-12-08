// rc-gep/test/renderer_model.test.mjs
//
// RM-2154: the desktop window's pure view-model (routing, Comp Book filters,
// post-game shaping) and an import of every renderer module (a real ES module
// parse, which `node --check` is not). Run: node --test
//
// ASCII only.

import test from "node:test";
import assert from "node:assert/strict";

import {
  AD_SLOT,
  NAV,
  PAGES,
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
} from "../renderer/model.js";
import { MOCK } from "../renderer/data/mock_data.js";
import * as app from "../renderer/app.js";

const COMPS = MOCK.compbook.comps;

test("parseRoute maps every page, a comp id, and junk to home", () => {
  assert.deepEqual(parseRoute(""), { page: "home", compId: null });
  assert.deepEqual(parseRoute("#/"), { page: "home", compId: null });
  assert.deepEqual(parseRoute("#/nope"), { page: "home", compId: null });
  for (const p of PAGES) assert.equal(parseRoute("#/" + p).page, p);
  assert.deepEqual(parseRoute("#/compbook/op-ahri-line"), { page: "compbook", compId: "op-ahri-line" });
  assert.equal(parseRoute("#/review/op-ahri-line").compId, null);
  assert.equal(parseRoute("#/compbook/%E0%A4%A").compId, "%E0%A4%A");
});

test("routeHref round-trips through parseRoute", () => {
  assert.equal(routeHref("compbook", "a b"), "#/compbook/a%20b");
  assert.deepEqual(parseRoute(routeHref("compbook", "a b")), { page: "compbook", compId: "a b" });
  assert.equal(routeHref("bogus"), "#/home");
  assert.equal(routeHref("review", "x"), "#/review");
  assert.deepEqual(NAV.map((n) => n.page), PAGES.slice());
});

test("filterComps by source, carry cost and free-text query", () => {
  assert.equal(filterComps(COMPS, {}).length, COMPS.length);
  const solver = filterComps(COMPS, { source: "solver" });
  assert.ok(solver.length > 0 && solver.every((c) => c.origin === "solver"));
  const five = filterComps(COMPS, { cost: 5 });
  assert.ok(five.length > 0 && five.every((c) => c.carry.cost === 5));
  const kaisa = filterComps(COMPS, { query: "  KAISA " });
  assert.ok(kaisa.some((c) => c.carry.name === "Kaisa"));
  const byItem = filterComps(COMPS, { query: "blue buff" });
  assert.ok(byItem.length > 0);
  assert.deepEqual(filterComps(COMPS, { query: "zzz-no-such" }), []);
  // All three filters AND together.
  const combo = filterComps(COMPS, { source: "solver", cost: 5, query: "bodyguard" });
  assert.ok(combo.length > 0);
  for (const c of combo) {
    assert.equal(c.origin, "solver");
    assert.equal(c.carry.cost, 5);
  }
  assert.ok(combo.length < filterComps(COMPS, { source: "solver" }).length);
  assert.deepEqual(filterComps(COMPS, { source: "operator", cost: 5 }), []);
});

test("countBySource sums to all and pickSelected falls back to the first visible", () => {
  const counts = countBySource(COMPS);
  assert.equal(counts.all, COMPS.length);
  assert.equal(counts.operator + counts.own + counts.solver, counts.all);
  assert.equal("lobby" in counts, false);
  assert.equal(pickSelected(COMPS, COMPS[2].comp_id), COMPS[2]);
  assert.equal(pickSelected(COMPS, "missing"), COMPS[0]);
  assert.equal(pickSelected([], "x"), null);
});

test("boardStages resolves names, costs and 3-star targets", () => {
  const comp = COMPS.find((c) => c.comp_id === MOCK.compbook.selected_comp_id);
  const stages = boardStages(comp);
  assert.deepEqual(stages.map((s) => s.id), ["early", "mid", "late"]);
  for (const s of stages) {
    assert.equal(s.units.length, comp.boards[s.id].length);
    for (const u of s.units) assert.ok(u.name && u.name !== u.api, "unit name resolved for " + u.api);
  }
  const flagged = stages.flatMap((s) => s.units).filter((u) => u.threeStar).map((u) => u.api);
  assert.ok(comp.three_star.every((api) => flagged.includes(api)));
});

test("evidenceLine is a plain games count, never a rate", () => {
  for (const c of COMPS) {
    const line = evidenceLine(c);
    assert.doesNotMatch(line, /%|rate|top ?4|avg/i);
  }
  assert.equal(evidenceLine({ origin: "own", games: 6 }), "Seen in 6 of your games");
  assert.equal(evidenceLine({ origin: "solver", games: null }), "Not played yet - built from set data");
});

test("formatting helpers", () => {
  assert.deepEqual([1, 2, 3, 4, 11, 12, 13, 21, 22].map(ordinal), ["1st", "2nd", "3rd", "4th", "11th", "12th", "13th", "21st", "22nd"]);
  assert.equal(ordinal(0), "-");
  assert.equal(formatDuration(2169), "36:09");
  assert.equal(formatDuration(-1), "-");
  assert.equal(formatTimestamp("2026-10-25 17:06:18"), "Oct 25, 2026 17:06");
  assert.equal(formatTimestamp("garbage"), "-");
  assert.equal(initials("Dr Mundo"), "DM");
  assert.equal(initials("Ahri"), "AH");
  assert.equal(initials(""), "?");
  assert.equal(costClass(4), "cost-4");
  assert.equal(costClass(9), "cost-x");
  assert.equal(countLabel(1, "unit"), "1 unit");
  assert.equal(countLabel(3, "unit"), "3 units");
  assert.equal(sourceLabel("weird"), "Untested");
});

// RM-2162 B1 / 2a RULING B: the first public submission has no "Your lobbies"
// comp source: no filter, no label, no mock row.
test("no lobby source filter, label or mock comp (RM-2162 B1)", () => {
  assert.deepEqual(SOURCE_FILTERS.map((f) => f.id), ["all", "operator", "own", "solver"]);
  for (const f of SOURCE_FILTERS) assert.doesNotMatch(f.label, /lobb/i);
  assert.equal(sourceLabel("lobby"), "Untested");
  assert.notEqual(sourceLabel("lobby"), "Your lobbies");
  assert.equal(COMPS.some((c) => c.origin === "lobby"), false);
  assert.deepEqual(filterComps(COMPS, { source: "lobby" }), []);
});

test("placementBand and trait / board ordering", () => {
  assert.equal(placementBand(1, 8), "first");
  assert.equal(placementBand(4, 8), "top");
  assert.equal(placementBand(5, 8), "bottom");
  assert.equal(placementBand(null, 8), "unknown");
  const { active, inactive } = splitTraits(MOCK.post_game.traits);
  assert.ok(active.length > 0 && active.every((t) => t.active));
  assert.ok(inactive.every((t) => !t.active));
  for (let i = 1; i < active.length; i++) assert.ok((active[i - 1].tier || 0) >= (active[i].tier || 0));
  const board = sortBoard(MOCK.post_game.board);
  for (let i = 1; i < board.length; i++) assert.ok(board[i - 1].cost >= board[i].cost);
});

test("postGameFacts reads only the user's own match", () => {
  const facts = postGameFacts(MOCK.post_game);
  assert.ok(facts.length >= 3);
  for (const f of facts) assert.doesNotMatch(f, /augment|%|win ?rate|lobby/i);
  assert.ok(facts.some((f) => /units on your final board/.test(f)));
  assert.deepEqual(postGameFacts({ board: [], traits: [] }), []);
});

test("preview data carries no forbidden field", () => {
  const text = JSON.stringify(MOCK);
  assert.doesNotMatch(text, /augment|top4|avg_placement|_rate"|winrate|puuid|"lobby":/i);
  assert.equal(MOCK.preview, true);
});

test("the ad slot is the fixed Overwolf desktop unit, and the shell puts it in the rail", () => {
  assert.deepEqual({ ...AD_SLOT }, { width: 400, height: 300 });
  const html = app.shellHtml();
  const rail = html.slice(html.indexOf('<aside class="adrail"'));
  assert.ok(rail.includes('id="ad-slot"'));
  assert.ok(!html.slice(0, html.indexOf('<aside class="adrail"')).includes("ad-slot"));
  assert.ok(html.includes(app.esc(app.RIOT_DISCLAIMER)));
  assert.ok(app.RIOT_DISCLAIMER.startsWith("Amberstone isn't endorsed by Riot Games"));
  // No ad SDK or any other script is injected by the shell.
  assert.doesNotMatch(html, /<script/i);
  assert.doesNotMatch(html, /https?:\/\//);
});

test("esc neutralises markup", () => {
  assert.equal(app.esc('<a href="x">&\'</a>'), "&lt;a href=&quot;x&quot;&gt;&amp;&#39;&lt;/a&gt;");
  assert.equal(app.esc(null), "");
});
