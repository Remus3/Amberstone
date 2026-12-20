// web/js/lib/next_buy_model.js
//
// Pure model behind the NEXT BUY overlay widget (web/js/panels/next_buy.js) -
// the BACKLOG "Overlay HUD micro-lifts" gold + trinket rule lines. ZERO API,
// zero LLM: every value below is arithmetic over fields /api/state already
// carries. Pure (no DOM / fetch / module singletons) so it unit-tests under
// `node --test` and the panel stays a thin render - the same split as
// web/js/lib/item_value.js.
//
//   gold    - gold remaining to the NEXT Daemon-Slayer-recommended item. The
//             next item is the first liveclient.sr_items[] row with
//             next===true (`sr_items` built by `liveclient_summary()` in
//             dashboard/_liveclient.py from item_advisor.resolve_build). Gold
//             is the activePlayer currentGold, surfaced as `out["gold"]` in
//             the same function. Cost + recipe are injected (web/js/lib/
//             items_index.js `ITEM_COSTS` / `ITEM_RECIPES` / `_resolveItemId`).
//             Already-owned DIRECT components are credited against the total -
//             the same one-level `from` walk `componentProgress` uses
//             (items_index.js), not a
//             full recursive closure, so the figure is a truthful UNDER-credit
//             rather than a fabricated one.
//
//   trinket - the free yellow-trinket upgrade nudge. MIRRORS the server rule
//             the `upgrade_trinket` action in core/build_planner/replan.py
//             (3340 Stealth Ward -> 3363 Farsight Alteration, gated stage >=
//             mid) with the stage function `stage_for` in
//             core/build_planner/scoring.py and its `_EARLY_CLOCK_S` /
//             `_LATE_CLOCK_S` /
//             `_MID_OWNED` / `_LATE_OWNED` constants. The count is FINISHED
//             items (completedCount), as stage_for documents; replan.py itself
//             still passes every owned id (S144-T-893). Nothing new is invented; this
//             is that server-side action rendered as a rule line, which no
//             surface did before. It is NOT a ward-cooldown cue: the Live
//             Client API exposes no cooldowns, which is exactly why the
//             w-trinket / Ward Cue widget was removed 2026-07-05
//             (see the w-trinket removal note in overlay_layout.js). A pure
//             inventory + clock rule cannot go
//             stale that way.
//
// ASCII only.

// Stage mirror - `stage_for` and its clock / owned-count constants in
// core/build_planner/scoring.py. The stage
// advances on EITHER the clock OR the completed-item count, whichever is
// further along. tests/test_next_buy_overlay.py pins these copies against the
// Python constants so drift fails CI.
export const NB_STAGE = {
  earlyClockS: 600,
  lateClockS: 1320,
  midOwned: 2,
  lateOwned: 4,
};
export const NB_STAGE_ORDER = { early: 0, mid: 1, late: 2 };

// Trinket mirror - `_STAGE_ORDER`, `_STEALTH_WARD_ID`, `_FARSIGHT_ID` and the
// `upgrade_trinket` action in core/build_planner/replan.py.
export const NB_TRINKET_FROM = ["stealth ward", "warding totem"];
export const NB_TRINKET_TO = "Farsight Alteration";
export const NB_TRINKET_MIN_STAGE = "mid";

// A completed item costs at least this much: the same floor as
// `_AM_COMPLETED_GOLD_MIN` in web/js/panels/active_match.js (pinned by
// tests/test_next_buy_overlay.py). Components, tier-2 boots, starters,
// potions and trinkets all cost less (S144-T-3376).
export const NB_COMPLETED_GOLD_MIN = 2000;

// A finite number from a real numeric reading, else null. Number() alone
// coerces null / "" / "  " / false / [] to 0 and true / [n] to 1, so every
// one of those passed a Number.isFinite gate as a fabricated reading
// (S144-T-887, S144-T-891). Only a number or a non-blank numeric string
// counts.
function _num(v) {
  if (typeof v === "number") return Number.isFinite(v) ? v : null;
  if (typeof v !== "string" || v.trim() === "") return null;
  const n = Number(v);
  return Number.isFinite(n) ? n : null;
}

// A non-blank item name, trimmed, else "" (S144-T-888, S144-T-889). A
// non-text value is never an item: String({}) is "[object Object]".
function _name(v) {
  return typeof v === "string" ? v.trim() : "";
}

// A cost from the injected table, or null when absent / junk / not positive.
function _cost(costs, id) {
  const n = _num(costs[id]);
  return n !== null && n > 0 ? n : null;
}

// Stage label for a game clock + completed-item count (scoring.stage_for).
export function stageFor(clockS, ownedCount) {
  const c = Number(clockS);
  const n = Number(ownedCount);
  const byClock = !Number.isFinite(c) || c < NB_STAGE.earlyClockS
    ? "early"
    : c < NB_STAGE.lateClockS ? "mid" : "late";
  const byOwned = !Number.isFinite(n) || n < NB_STAGE.midOwned
    ? "early"
    : n < NB_STAGE.lateOwned ? "mid" : "late";
  return NB_STAGE_ORDER[byClock] >= NB_STAGE_ORDER[byOwned] ? byClock : byOwned;
}

// Owned items that are FINISHED, by cost (S144-T-3376). It used to count every
// non-trinket inventory slot, so Doran's Blade + a potion read as two completed
// items and the trinket nudge fired from the first seconds of the game. An
// item with no known cost does not count, nor does anything before the tables
// land: the clock axis still advances the stage. A non-text entry is not an
// item (S144-T-888). deps = {costs, resolve}, as goldRemaining.
export function completedCount(ownedNames, deps) {
  const d = deps || {};
  const resolve = typeof d.resolve === "function" ? d.resolve : null;
  const costs = (d.costs && d.costs.byId) || null;
  if (!Array.isArray(ownedNames) || !resolve || !costs) return 0;
  let n = 0;
  for (const it of ownedNames) {
    const k = _name(it);
    const id = k ? resolve(k) : null;
    const cost = id ? _cost(costs, String(id)) : null;
    if (cost !== null && cost >= NB_COMPLETED_GOLD_MIN) n += 1;
  }
  return n;
}

// The first sr_items row flagged as the next recommendation whose name is
// non-blank text (trimmed), or "". A junk row is skipped, so it neither
// renders as "[object Object]" nor hides the real next item (S144-T-889).
export function nextItemName(srItems) {
  if (!Array.isArray(srItems)) return "";
  for (const row of srItems) {
    if (!row || typeof row !== "object" || row.next !== true) continue;
    const nm = _name(row.name);
    if (nm) return nm;
  }
  return "";
}

// Gold still needed for itemName, or null when the cost is unknown (the row
// then renders "-"; an unknown cost must NEVER render as 0g, which would read
// as "you can buy it now").
// deps = {costs, recipes, resolve} - the items_index singletons, injected.
export function goldRemaining(itemName, gold, ownedNames, deps) {
  const d = deps || {};
  const resolve = typeof d.resolve === "function" ? d.resolve : null;
  const costs = (d.costs && d.costs.byId) || null;
  if (!itemName || !resolve || !costs) return null;
  const g = _num(gold);
  if (g === null || g < 0) return null;
  const name = _name(itemName);
  if (!name) return null;
  const id = resolve(name);
  if (!id) return null;
  const total = _cost(costs, String(id));
  if (total === null) return null;

  // Credit owned DIRECT components (one level, componentProgress idiom). Each
  // owned copy is consumed at most once, and a component is credited at most
  // as many times as the recipe lists it - the shop's own rule, so a recipe
  // needing two Long Swords credits both owned swords (S144-T-890) and a third
  // owned sword credits nothing. Only text names reach the resolver
  // (S144-T-888).
  let credit = 0;
  const recipes = (d.recipes && d.recipes.byId) || null;
  const entry = recipes ? recipes[String(id)] : null;
  const from = (entry && Array.isArray(entry.from)) ? entry.from : [];
  if (from.length && Array.isArray(ownedNames)) {
    const ownedIds = new Map();
    for (const nm of ownedNames) {
      const k = _name(nm);
      if (!k) continue;
      const oid = resolve(k);
      if (!oid) continue;
      const key = String(oid);
      ownedIds.set(key, (ownedIds.get(key) || 0) + 1);
    }
    for (const c of from) {
      const cid = String(c);
      const left = ownedIds.get(cid) || 0;
      if (left <= 0) continue;
      ownedIds.set(cid, left - 1);
      const cv = _cost(costs, cid);
      if (cv !== null) credit += cv;
    }
  }
  // Rounded UP: 0 paints BUY NOW, so any shortfall must stay above it
  // (S144-T-3377).
  return Math.max(0, Math.ceil(total - credit - g));
}

// The trinket upgrade target, or "" when the rule does not fire.
export function trinketNudge(ownedNames, clockS, ownedCount) {
  if (!Array.isArray(ownedNames)) return "";
  // Text entries only: String(["stealth ward"]) is "stealth ward", so an array
  // entry used to read as the trinket (S144-T-888).
  const has = ownedNames.some((n) => NB_TRINKET_FROM.includes(_name(n).toLowerCase()));
  if (!has) return "";
  const stg = stageFor(clockS, ownedCount);
  if (NB_STAGE_ORDER[stg] < NB_STAGE_ORDER[NB_TRINKET_MIN_STAGE]) return "";
  return NB_TRINKET_TO;
}

// Full widget model, or null when the widget must hide entirely (HONEST
// NO-DATA: no live game clock, no build path, or no gold reading).
export function computeNextBuy(lc, deps) {
  const block = lc && typeof lc === "object" ? lc : null;
  if (!block) return null;
  // A junk or negative clock is no clock (S144-T-887).
  const gt = _num(block.game_time_s);
  if (gt === null || gt < 0) return null;
  const srItems = Array.isArray(block.sr_items) ? block.sr_items : null;
  if (!srItems || srItems.length === 0) return null;
  // Gold is activePlayer-only, so it can be absent (a spectator / relayed
  // frame). Number(null) / Number("") / Number(false) are 0, and an absent
  // purse rendering as "you have 0g" is a fabricated reading, so only a real
  // numeric reading passes (S144-T-887).
  const gold = _num(block.gold);
  if (gold === null) return null;

  const owned = Array.isArray(block.owned_items) ? block.owned_items : [];
  const item = nextItemName(srItems);
  return {
    item,
    remaining: item ? goldRemaining(item, gold, owned, deps) : null,
    trinket: trinketNudge(owned, gt, completedCount(owned, deps)),
  };
}
