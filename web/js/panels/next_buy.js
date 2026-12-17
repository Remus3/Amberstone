// web/js/panels/next_buy.js
//
// NEXT BUY - two precomputed overlay rule lines from the BACKLOG "Overlay HUD
// micro-lifts" item, rendered as three fixed rows (NEXT / GOLD / TRINKET).
// ZERO API, zero LLM: all of it is arithmetic over fields /api/state already
// carries. The maths + every cited producer live in the pure model
// web/js/lib/next_buy_model.js; this file is the thin DOM render (the same
// split as web/js/lib/item_value.js -> map_state.renderItemValueDiff).
//
// HONEST NO-DATA: the widget hides ENTIRELY outside a live game with a build
// path (no sr_items, or no game clock, or no gold). Once visible ALL THREE
// rows always render - an absent value is the approved "-" sentinel, never a
// removed row - so the widget cannot reflow mid-game.
//
// Discipline mirrors objective_gauges.js / patch_impact.js: pure ESM, ASCII
// only, sig-dedup so an unchanged tick skips the DOM write, no DOM writes
// outside renderNextBuy(), self-gates on body[data-shell="overlay"] (a cheap
// no-op on the 1920 dashboard). No fetch of its own: every input rides
// /api/state or an items_index.js table.

import { ITEM_COSTS, ITEM_RECIPES, _resolveItemId, ensureItemDict } from '../lib/items_index.js';
import { computeNextBuy } from '../lib/next_buy_model.js';

function _esc(s) {
  return String(s == null ? "" : s)
    .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
}

// S144-U-741: the painted key and value are aria-hidden, and the row speaks
// ONE sentence (`spoken`) from a visually hidden .nb-sr span, so a screen
// reader hears "Gold still needed: 2500", never the loose "GOLD", "2500g",
// and never "-" read as a dash. The painted text is unchanged.
function _row(key, label, value, state, spoken) {
  return (
    `<div class="nb-row nb-${key}" data-nb-row="${key}"`
    + `${state ? ` data-nb-state="${state}"` : ""}>`
    + `<span class="nb-k" aria-hidden="true">${_esc(label)}</span>`
    + `<span class="nb-v" aria-hidden="true">${_esc(value)}</span>`
    + `<span class="nb-sr">${_esc(spoken)}</span>`
    + `</div>`
  );
}

// The spoken GOLD row, from the same model the painted row reads: no next
// item, an unknown cost (the "-" sentinel), affordable ("BUY NOW") or the
// whole gold still needed ("<n>g").
export function goldSpoken(m) {
  if (!m.item) return "Gold: no next item";
  const known = m.remaining !== null && m.remaining !== undefined;
  if (!known) return "Gold still needed: unknown";
  if (m.remaining <= 0) return "Gold: enough to buy now";
  return `Gold still needed: ${m.remaining}`;
}

// A null/undefined remaining is the "-" sentinel (unknown cost), NOT 0g - an
// unknown cost must never read as "you can buy it now".
export function nextBuyHtml(m) {
  const known = m.remaining !== null && m.remaining !== undefined;
  const goldTxt = !known ? "-" : (m.remaining <= 0 ? "BUY NOW" : `${m.remaining}g`);
  return (
    `<div class="nb-grid" role="group" aria-label="Next buy">`
    + _row("item", "NEXT", m.item || "-", "",
      `Next item: ${m.item || "none"}`)
    + _row("gold", "GOLD", goldTxt, known && m.remaining <= 0 ? "ready" : "",
      goldSpoken(m))
    + _row("trinket", "TRINKET", m.trinket || "-", m.trinket ? "due" : "",
      m.trinket ? `Trinket: free upgrade to ${m.trinket}` : "Trinket: no upgrade due")
    + `</div>`
  );
}

// Signature over the rendered model so an unchanged tick skips the DOM write.
export function nextBuySig(m) {
  const rem = (m.remaining === null || m.remaining === undefined) ? "-" : m.remaining;
  return `${m.item || ""}|${rem}|${m.trinket || ""}`;
}

// --- DOM render (overlay-only) -------------------------------------------------
let _sig = null;
let _lastEnv = null;
let _wired = false;

// The item name index + the cost table are ASYNC fetches in items_index.js. A
// render that lands before they resolve can only show the "-" sentinel, and
// sig-dedup would then pin that sentinel until some OTHER field changed. So
// re-render once each table lands (the rc:items-ready idiom items_index.js
// already uses for the tile caches).
function _wireDictReady() {
  if (_wired || typeof document === "undefined") return;
  _wired = true;
  const again = () => { _sig = null; renderNextBuy(_lastEnv); };
  document.addEventListener("rc:items-ready", again);
  document.addEventListener("rc:item-costs-ready", again);
  // S144-U-446: the recipe table (component credit) lands async too, and a
  // failed one is asked again from renderNextBuy after its back-off.
  document.addEventListener("rc:recipes-ready", again);
}

// env = { liveclient } - threaded by main.js at both the ui_mock and live
// active-match dispatch sites (beside renderObjectiveGauges).
export function renderNextBuy(env) {
  _wireDictReady();
  _lastEnv = env;
  const mount = document.getElementById("am-next-buy");
  if (!mount) return;
  if (!document.body || document.body.dataset.shell !== "overlay") {
    mount.hidden = true;
    // S144-U-626: forget the painted signature, as objective_gauges.js
    // (S144-U-616) and objective_chips.js (S144-T-1856) do, so a return to
    // the overlay with an unchanged tick repaints instead of staying hidden.
    _sig = null;
    return;
  }
  // S144-U-446: on the overlay, where the widget paints, a failed recipe
  // table is asked again after its back-off.
  if (!ITEM_RECIPES.ready) ensureItemDict();
  const e = env && typeof env === "object" ? env : {};
  const model = computeNextBuy(e.liveclient, {
    costs: ITEM_COSTS,
    recipes: ITEM_RECIPES,
    resolve: _resolveItemId,
  });
  if (!model) {
    if (_sig !== "_hidden") {
      mount.innerHTML = "";
      mount.hidden = true;
      _sig = "_hidden";
    }
    return;
  }
  const sig = nextBuySig(model);
  if (sig === _sig) return;
  _sig = sig;
  mount.innerHTML = nextBuyHtml(model);
  mount.hidden = false;
}

// Test reset (module-scope sig).
export function _resetNextBuy() {
  _sig = null;
  _lastEnv = null;
}

export const __test = { nextBuyHtml, nextBuySig, goldSpoken };
