// web/js/lib/next_buy_model.test.mjs
//
// NEXT BUY pure model - unit tests. Run with `node --test`.
// The DOM render (panels/next_buy.js renderNextBuy) is exercised by the
// rendered Chromium harness; these pin the mirrors of
// core/build_planner/scoring.stage_for + core/build_planner/replan's
// upgrade_trinket rule, the component-credit gold arithmetic, and the honest
// no-data gates - the same discipline as objective_gauges.test.mjs.

import test from "node:test";
import assert from "node:assert";
import fs from "node:fs";

import { ITEMS, _itemResolveCache, _resolveItemId } from "./items_index.js";
import {
  NB_COMPLETED_GOLD_MIN,
  NB_STAGE,
  NB_TRINKET_FROM,
  NB_TRINKET_TO,
  NB_TRINKET_MIN_STAGE,
  stageFor,
  completedCount,
  nextItemName,
  goldRemaining,
  trinketNudge,
  computeNextBuy,
} from "./next_buy_model.js";

// A tiny fake item dictionary. Kraken Slayer 6672 (3100g) is built from
// Noonquiver 6670 (1300g) + Recurve Bow 1043 (1000g); shapes mirror
// items_index.ITEM_COSTS.byId / ITEM_RECIPES.byId.
const COSTS = { byId: { 6672: 3100, 6670: 1300, 1043: 1000, 3006: 1100 } };
const RECIPES = { byId: { 6672: { from: ["6670", "1043"], gold: 3100 } } };
const NAMES = {
  "kraken slayer": "6672",
  "noonquiver": "6670",
  "recurve bow": "1043",
  "berserker's greaves": "3006",
};
const DEPS = {
  costs: COSTS,
  recipes: RECIPES,
  resolve: (n) => NAMES[String(n || "").trim().toLowerCase()] || null,
};

test("NB_STAGE mirrors the core/build_planner/scoring.py constants", () => {
  assert.strictEqual(NB_STAGE.earlyClockS, 600);
  assert.strictEqual(NB_STAGE.lateClockS, 1320);
  assert.strictEqual(NB_STAGE.midOwned, 2);
  assert.strictEqual(NB_STAGE.lateOwned, 4);
});

test("stageFor: clock OR owned count, whichever is further along", () => {
  assert.strictEqual(stageFor(0, 0), "early");
  assert.strictEqual(stageFor(599, 1), "early");
  assert.strictEqual(stageFor(600, 0), "mid");      // clock crosses
  assert.strictEqual(stageFor(0, 2), "mid");        // owned crosses
  assert.strictEqual(stageFor(1320, 0), "late");
  assert.strictEqual(stageFor(0, 4), "late");
  assert.strictEqual(stageFor(1320, 0), "late");
  // Garbage clock degrades to the owned axis, never throws.
  assert.strictEqual(stageFor("x", 4), "late");
  assert.strictEqual(stageFor(null, 0), "early");
});

test("completedCount ignores trinkets and blanks", () => {
  assert.strictEqual(completedCount(null, DEPS), 0);
  assert.strictEqual(completedCount([], DEPS), 0);
  assert.strictEqual(
    completedCount(["Kraken Slayer", "", "Stealth Ward", "Kraken Slayer"], DEPS),
    2);
  // No trinket name counts, resolvable or not.
  assert.strictEqual(completedCount([
    "Farsight Alteration", "Stealth Ward", "Oracle Lens",
    "Scrying Orb", "Warding Totem"], DEPS), 0);
});

test("nextItemName picks the first next===true row", () => {
  assert.strictEqual(nextItemName(null), "");
  assert.strictEqual(nextItemName([]), "");
  assert.strictEqual(nextItemName([{ name: "A", owned: true, next: false }]), "");
  assert.strictEqual(nextItemName([
    { name: "A", owned: true, next: false },
    { name: "B", owned: false, next: true },
    { name: "C", owned: false, next: true },
  ]), "B");
  // Defensive: junk rows are skipped, not thrown on.
  assert.strictEqual(nextItemName([null, 7, { next: true }, { name: "D", next: true }]), "D");
});

test("goldRemaining: plain cost minus gold", () => {
  assert.strictEqual(goldRemaining("Kraken Slayer", 0, [], DEPS), 3100);
  assert.strictEqual(goldRemaining("Kraken Slayer", 600, [], DEPS), 2500);
});

test("goldRemaining credits owned DIRECT components once each", () => {
  // Noonquiver owned -> 3100 - 1300 - 500 gold in hand = 1300.
  assert.strictEqual(
    goldRemaining("Kraken Slayer", 500, ["Noonquiver"], DEPS), 1300);
  // Both components owned -> 3100 - 2300 - 0 = 800.
  assert.strictEqual(
    goldRemaining("Kraken Slayer", 0, ["Noonquiver", "Recurve Bow"], DEPS), 800);
  // A duplicate name credits once, never twice.
  assert.strictEqual(
    goldRemaining("Kraken Slayer", 0, ["Noonquiver", "Noonquiver"], DEPS), 1800);
  // An owned item that is NOT a component of the target credits nothing.
  assert.strictEqual(
    goldRemaining("Kraken Slayer", 0, ["Berserker's Greaves"], DEPS), 3100);
});

test("goldRemaining floors at 0 and never goes negative", () => {
  assert.strictEqual(goldRemaining("Kraken Slayer", 9999, [], DEPS), 0);
});

test("goldRemaining returns null (the '-' sentinel) on unknown cost", () => {
  // Unresolvable name.
  assert.strictEqual(goldRemaining("Nonexistent Item", 100, [], DEPS), null);
  // Resolvable but no cost entry.
  const thin = { ...DEPS, costs: { byId: {} } };
  assert.strictEqual(goldRemaining("Kraken Slayer", 100, [], thin), null);
  // Missing deps entirely.
  assert.strictEqual(goldRemaining("Kraken Slayer", 100, [], null), null);
  // Non-numeric gold: unknown, not 0.
  assert.strictEqual(goldRemaining("Kraken Slayer", "x", [], DEPS), null);
  assert.strictEqual(goldRemaining("", 100, [], DEPS), null);
});

test("goldRemaining survives a missing recipe graph (no credit, no throw)", () => {
  const noRecipes = { ...DEPS, recipes: { byId: {} } };
  assert.strictEqual(
    goldRemaining("Kraken Slayer", 0, ["Noonquiver"], noRecipes), 3100);
});

test("trinketNudge mirrors replan upgrade_trinket (3340 -> 3363, stage >= mid)", () => {
  assert.strictEqual(NB_TRINKET_TO, "Farsight Alteration");
  assert.strictEqual(NB_TRINKET_MIN_STAGE, "mid");
  assert.deepStrictEqual(NB_TRINKET_FROM, ["stealth ward", "warding totem"]);
  // Early stage: the free upgrade is NOT yet nudged.
  assert.strictEqual(trinketNudge(["Stealth Ward"], 300, 0), "");
  // Mid by clock.
  assert.strictEqual(trinketNudge(["Stealth Ward"], 600, 0), "Farsight Alteration");
  // Mid by completed-item count even on an early clock.
  assert.strictEqual(trinketNudge(["Warding Totem"], 120, 2), "Farsight Alteration");
  // Late still fires (>= mid).
  assert.strictEqual(trinketNudge(["Stealth Ward"], 1800, 5), "Farsight Alteration");
});

test("trinketNudge stays silent when the yellow trinket is not held", () => {
  assert.strictEqual(trinketNudge(["Farsight Alteration"], 1800, 5), "");
  assert.strictEqual(trinketNudge(["Oracle Lens"], 1800, 5), "");
  assert.strictEqual(trinketNudge([], 1800, 5), "");
  assert.strictEqual(trinketNudge(null, 1800, 5), "");
});

test("computeNextBuy: honest no-data whole-widget gates", () => {
  const ok = {
    game_time_s: 700, gold: 500,
    sr_items: [{ name: "Kraken Slayer", owned: false, next: true }],
    owned_items: [],
  };
  assert.strictEqual(computeNextBuy(null, DEPS), null);
  assert.strictEqual(computeNextBuy({}, DEPS), null);
  // No game clock.
  assert.strictEqual(computeNextBuy({ ...ok, game_time_s: "x" }, DEPS), null);
  // No build path.
  assert.strictEqual(computeNextBuy({ ...ok, sr_items: [] }, DEPS), null);
  assert.strictEqual(computeNextBuy({ ...ok, sr_items: null }, DEPS), null);
  // No gold reading (activePlayer-only field, absent for a spectator frame).
  assert.strictEqual(computeNextBuy({ ...ok, gold: null }, DEPS), null);
  assert.notStrictEqual(computeNextBuy(ok, DEPS), null);
});

test("computeNextBuy assembles both rule lines", () => {
  const m = computeNextBuy({
    game_time_s: 900,
    gold: 500,
    sr_items: [
      { name: "Berserker's Greaves", owned: true, next: false },
      { name: "Kraken Slayer", owned: false, next: true },
    ],
    owned_items: ["Berserker's Greaves", "Noonquiver", "Stealth Ward"],
  }, DEPS);
  assert.strictEqual(m.item, "Kraken Slayer");
  assert.strictEqual(m.remaining, 1300);           // 3100 - 1300 comp - 500 gold
  assert.strictEqual(m.trinket, "Farsight Alteration");
});

test("computeNextBuy keeps the rows present when a value is absent", () => {
  // Build path exists but nothing is flagged next -> item "" + remaining null,
  // so the render falls to the "-" sentinel WITHOUT dropping a row.
  const m = computeNextBuy({
    game_time_s: 200, gold: 0,
    sr_items: [{ name: "Doran's Blade", owned: true, next: false }],
    owned_items: ["Doran's Blade"],
  }, DEPS);
  assert.strictEqual(m.item, "");
  assert.strictEqual(m.remaining, null);
  assert.strictEqual(m.trinket, "");
});

// --- s144 true-audit (S144-T-887..891) --------------------------------------
// Every case below was RED against the pre-audit model.

const OK_LC = {
  game_time_s: 700, gold: 500,
  sr_items: [{ name: "Kraken Slayer", owned: false, next: true }],
  owned_items: [],
};

test("S144-T-887: a junk game clock hides the widget instead of reading 0:00", () => {
  // Number(null) / Number("") / Number(false) / Number([]) are all 0 and
  // Number(true) is 1, so each used to pass the finite check as a real clock.
  for (const junk of [null, "", "   ", true, false, [], [700], {}, -5, Infinity]) {
    assert.strictEqual(
      computeNextBuy({ ...OK_LC, game_time_s: junk }, DEPS), null,
      `game_time_s=${JSON.stringify(junk)}`);
  }
  // A real clock, including the 0:00 opening second and a numeric string,
  // still renders.
  assert.notStrictEqual(computeNextBuy({ ...OK_LC, game_time_s: 0 }, DEPS), null);
  assert.notStrictEqual(computeNextBuy({ ...OK_LC, game_time_s: "700" }, DEPS), null);
});

test("S144-T-887: a junk gold reading hides the widget instead of reading 0g / 1g", () => {
  for (const junk of ["", "   ", true, false, [], [500], {}, NaN]) {
    assert.strictEqual(
      computeNextBuy({ ...OK_LC, gold: junk }, DEPS), null,
      `gold=${JSON.stringify(junk)}`);
  }
  // A real 0g purse is a reading, not absence.
  const zero = computeNextBuy({ ...OK_LC, gold: 0 }, DEPS);
  assert.strictEqual(zero.remaining, 3100);
  assert.strictEqual(computeNextBuy({ ...OK_LC, gold: "500" }, DEPS).remaining, 2600);
});

test("S144-T-888: a non-text owned entry is not a completed item", () => {
  assert.strictEqual(
    completedCount([{}, {}, 7, true, ["Kraken Slayer"]], DEPS), 0);
  assert.strictEqual(
    completedCount(["Kraken Slayer", {}, "Kraken Slayer"], DEPS), 2);
  // Two junk entries used to advance the stage to mid at 2:00 and fire the
  // trinket nudge eight minutes early.
  const m = computeNextBuy({
    ...OK_LC, game_time_s: 120,
    owned_items: ["Stealth Ward", {}, { name: "x" }],
  }, DEPS);
  assert.strictEqual(m.trinket, "");
});

test("S144-T-889: a non-text or blank next-item name is skipped, never rendered", () => {
  assert.strictEqual(nextItemName([{ name: {}, next: true }]), "");
  assert.strictEqual(nextItemName([{ name: ["A"], next: true }]), "");
  assert.strictEqual(nextItemName([{ name: 7, next: true }]), "");
  assert.strictEqual(nextItemName([{ name: true, next: true }]), "");
  assert.strictEqual(nextItemName([{ name: "   ", next: true }]), "");
  // A junk row does not hide the real next item behind it.
  assert.strictEqual(
    nextItemName([{ name: {}, next: true }, { name: "Kraken Slayer", next: true }]),
    "Kraken Slayer");
  assert.strictEqual(nextItemName([{ name: "  Kraken Slayer ", next: true }]),
    "Kraken Slayer");
});

// Caulfield's Warhammer-shaped recipe: two of the SAME component.
const DUP_COSTS = { byId: { 3133: 1100, 1036: 350 } };
const DUP_RECIPES = { byId: { 3133: { from: ["1036", "1036"] } } };
const DUP_NAMES = { "caulfield's warhammer": "3133", "long sword": "1036" };
const DUP_DEPS = {
  costs: DUP_COSTS,
  recipes: DUP_RECIPES,
  resolve: (n) => DUP_NAMES[String(n || "").trim().toLowerCase()] || null,
};

test("S144-T-890: a recipe needing two of one component credits each owned copy", () => {
  // The shop consumes BOTH owned Long Swords: 1100 - 700 = 400, not 750.
  assert.strictEqual(
    goldRemaining("Caulfield's Warhammer", 0, ["Long Sword", "Long Sword"], DUP_DEPS),
    400);
  // One copy owned credits one.
  assert.strictEqual(
    goldRemaining("Caulfield's Warhammer", 0, ["Long Sword"], DUP_DEPS), 750);
  // A third copy is never consumed: still 400, never an over-credit.
  assert.strictEqual(
    goldRemaining("Caulfield's Warhammer", 0,
      ["Long Sword", "Long Sword", "Long Sword"], DUP_DEPS), 400);
  // 400g in hand with both swords is BUY NOW (0), not 350g short.
  assert.strictEqual(
    goldRemaining("Caulfield's Warhammer", 400, ["Long Sword", "Long Sword"], DUP_DEPS),
    0);
});

test("S144-T-891: a junk cost table value is an unknown cost, never coerced", () => {
  for (const junk of [true, "", "   ", [3100], {}, false, null]) {
    const d = { ...DEPS, costs: { byId: { ...COSTS.byId, 6672: junk } } };
    assert.strictEqual(goldRemaining("Kraken Slayer", 0, [], d), null,
      `cost=${JSON.stringify(junk)}`);
  }
  // A junk COMPONENT cost credits nothing (Number(true) credited 1g).
  const d = { ...DEPS, costs: { byId: { ...COSTS.byId, 6670: true } } };
  assert.strictEqual(goldRemaining("Kraken Slayer", 0, ["Noonquiver"], d), 3100);
  // A numeric-string cost still reads.
  const s = { ...DEPS, costs: { byId: { ...COSTS.byId, 6672: "3100" } } };
  assert.strictEqual(goldRemaining("Kraken Slayer", 0, [], s), 3100);
});

test("S144-T-888: a non-text owned name never reaches the resolver", () => {
  const seen = [];
  const d = { ...DEPS, resolve: (n) => { seen.push(n); return DEPS.resolve(n); } };
  goldRemaining("Kraken Slayer", 0, ["Noonquiver", {}, 7, true, ["x"]], d);
  for (const n of seen) assert.strictEqual(typeof n, "string", `resolved ${String(n)}`);
});

test("S144-T-888: only a text owned entry can be the yellow trinket", () => {
  assert.strictEqual(trinketNudge([["Stealth Ward"]], 900, 0), "");
  assert.strictEqual(trinketNudge([{ name: "Stealth Ward" }], 900, 0), "");
  assert.strictEqual(trinketNudge(["  Stealth Ward "], 900, 0), "Farsight Alteration");
});

test("S144-T-889: goldRemaining prices only a text item name", () => {
  // String(["Kraken Slayer"]) is "Kraken Slayer", so an array used to price.
  assert.strictEqual(goldRemaining(["Kraken Slayer"], 0, [], DEPS), null);
  assert.strictEqual(goldRemaining({}, 0, [], DEPS), null);
  assert.strictEqual(goldRemaining("   ", 0, [], DEPS), null);
});

// --- s144 true-audit cycle 865 (S144-T-3376, S144-T-3377) -------------------

const _web = (rel) => JSON.parse(
  fs.readFileSync(new URL(`../../data/${rel}`, import.meta.url), "utf8"));

// Run fn with the shipped name index + cost table, resolved by the page's own
// resolver, exactly as panels/next_buy.js injects them.
function withShippedTables(fn) {
  const index = _web("items_index.json");
  const saved = [ITEMS.byName, ITEMS.byId];
  [ITEMS.byName, ITEMS.byId] = [index.byName, index.byId];
  _itemResolveCache.clear();
  try {
    fn({ costs: _web("items_costs.json"), recipes: { byId: {} }, resolve: _resolveItemId });
  } finally {
    [ITEMS.byName, ITEMS.byId] = saved;
    _itemResolveCache.clear();
  }
}

test("S144-T-3376: only a finished item advances the stage, not a slot", () => {
  withShippedTables((deps) => {
    const n = (...names) => completedCount(names, deps);
    // What a player holds in the opening minutes: 0 finished items.
    assert.strictEqual(n("Doran's Blade", "Health Potion", "Stealth Ward"), 0);
    assert.strictEqual(n("World Atlas", "Health Potion", "Control Ward"), 0);
    assert.strictEqual(
      n("Long Sword", "Long Sword", "Pickaxe", "Noonquiver", "Cull"), 0);
    // Boots are a build slot, not a finished item (tier 1 and tier 2).
    assert.strictEqual(n("Boots", "Berserker's Greaves"), 0);
    // Finished items, the 2200g support tier and a transformed one included.
    assert.strictEqual(n("Kraken Slayer"), 1);
    assert.strictEqual(
      n("Locket of the Iron Solari", "Muramana", "Infinity Edge"), 3);
  });
});

test("S144-T-3376: a starter inventory never fires the trinket nudge early", () => {
  withShippedTables((deps) => {
    const at = (t, owned) => computeNextBuy({
      game_time_s: t, gold: 0,
      sr_items: [{ name: "Kraken Slayer", owned: false, next: true }],
      owned_items: owned,
    }, deps).trinket;
    // Was "Farsight Alteration" at 0:30, 9.5 minutes before the rule's clock.
    assert.strictEqual(at(30, ["Doran's Blade", "Health Potion", "Stealth Ward"]), "");
    assert.strictEqual(at(599, ["Berserker's Greaves", "Noonquiver", "Stealth Ward"]), "");
    // The clock axis and two real finished items still fire it.
    assert.strictEqual(
      at(600, ["Doran's Blade", "Health Potion", "Stealth Ward"]), "Farsight Alteration");
    assert.strictEqual(
      at(599, ["Kraken Slayer", "Infinity Edge", "Stealth Ward"]), "Farsight Alteration");
  });
});

test("S144-T-3376: an unpriced item is not counted, and no tables count 0", () => {
  assert.strictEqual(completedCount(["Kraken Slayer"]), 0);
  assert.strictEqual(completedCount(["Kraken Slayer"], {}), 0);
  assert.strictEqual(completedCount(["Kraken Slayer"], { ...DEPS, costs: { byId: {} } }), 0);
  assert.strictEqual(completedCount(["Kraken Slayer"], { ...DEPS, resolve: null }), 0);
  assert.strictEqual(completedCount(["Kraken Slayer"], { resolve: DEPS.resolve }), 0);
  // The floor itself counts; one gold under it does not.
  const at = (gold) => completedCount(["Kraken Slayer"],
    { ...DEPS, costs: { byId: { 6672: gold } } });
  assert.strictEqual(at(NB_COMPLETED_GOLD_MIN), 1);
  assert.strictEqual(at(NB_COMPLETED_GOLD_MIN - 1), 0);
});

test("S144-T-3377: a fraction of gold short is never BUY NOW", () => {
  assert.strictEqual(goldRemaining("Kraken Slayer", 3099.6, [], DEPS), 1);
  assert.strictEqual(goldRemaining("Kraken Slayer", 3100, [], DEPS), 0);
  assert.strictEqual(goldRemaining("Kraken Slayer", 3100.4, [], DEPS), 0);
});
