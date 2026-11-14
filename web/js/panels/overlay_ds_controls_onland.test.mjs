// web/js/panels/overlay_ds_controls_onland.test.mjs
//
// S144-U-438, the overlay half: the overlay fight-model pane
// (#am-pane-ovds, renderOverlayDsControls) shares fetchDsKnobs with the
// dashboard Fight model card (#csv-ds-knobs, renderDsKnobs).
//
// MEASURED on the prior modules (this file, red):
//   - when the dashboard card and the overlay pane asked for the same key
//     while its request was open, only the one that asked first was
//     repainted when it landed; the other kept "resolving fight model..."
//     until its own next tick;
//   - the pane handed fetchDsKnobs a closure over the envelope of the tick
//     that STARTED the request, so an answer for an older build landing
//     last repainted the pane with that build's rows over the current one
//     (and reset its latest-envelope memory to the older build).
//
// Now: every host asking while a key is open is repainted on settle, and
// the pane's one stable repaint reads its LATEST envelope.

import test from "node:test";
import assert from "node:assert";

import { CHAMPS } from "../lib/items_index.js";
import { renderDsKnobs, _resetDsKnobs } from "./ds_knobs.js";
import {
  renderOverlayDsControls, _resetOverlayDsControls,
} from "./overlay_ds_controls.js";

const RESOLVING = "resolving fight model...";

function el(id) {
  const attrs = {};
  return {
    id,
    hidden: true,
    innerHTML: "",
    setAttribute(k, v) { attrs[k] = String(v); },
    removeAttribute(k) { delete attrs[k]; },
    getAttribute(k) { return k in attrs ? attrs[k] : null; },
    querySelector() { return null; },
  };
}

// The overlay pane: #am-pane-ovds holding #ovds-body, whose scaffold is
// marked built so the settings strip (not under test) is not mounted.
function overlayDom() {
  const pane = el("am-pane-ovds");
  const body = el("ovds-body");
  const knobwrap = el("ovds-knobwrap");
  const rows = el("ovds-rows");
  body.setAttribute("data-ovds-init", "1");
  body.querySelector = (sel) => {
    if (sel === "#ovds-knobwrap") return knobwrap;
    if (sel === "#ovds-rows") return rows;
    return null;
  };
  globalThis.document = {
    body: { dataset: { shell: "overlay" } },
    getElementById(id) {
      if (id === "am-pane-ovds") return pane;
      if (id === "ovds-body") return body;
      return null;
    },
  };
  return { pane, body, rows };
}

// The dashboard card (same shape as ds_knobs_onland.test.mjs).
function card(id) {
  const rows = el("dsk-rows");
  const attrs = {};
  let html = "";
  return {
    id,
    hidden: true,
    rows,
    get innerHTML() { return html; },
    set innerHTML(v) { html = v; rows.innerHTML = ""; },
    getAttribute(k) { return k in attrs ? attrs[k] : null; },
    setAttribute(k, v) { attrs[k] = String(v); },
    querySelector(sel) { return sel === "#dsk-rows" ? rows : null; },
  };
}

async function settle() {
  for (let i = 0; i < 5; i++) await new Promise((r) => setTimeout(r, 0));
}

function text(html) {
  return html.replace(/<span class="(?:dsk|ovds)-sr">[^<]*<\/span>/g, " ")
    .replace(/<[^>]*>/g, " ").replace(/\s+/g, " ").trim();
}

function payload(name, itemId) {
  return {
    ok: true, champion: "Caitlyn",
    knobs: { target_armor: 80, target_mr: 50, budget: null },
    rows: [{ item_id: itemId, name, delta_dps: 21.4, new_dps: 210.0,
             gold: 3400, scorer: "dps" }],
    count: 1,
  };
}

function heldFetch() {
  const s = { urls: [], pending: [] };
  globalThis.fetch = (url) => {
    s.urls.push(String(url));
    return new Promise((resolve) => { s.pending.push(resolve); });
  };
  s.answer = (i, body) => s.pending[i](
    { ok: true, status: 200, json: async () => body });
  return s;
}

const realNow = Date.now;

function reset() {
  _resetDsKnobs();
  _resetOverlayDsControls();
  CHAMPS.byId["51"] = "Caitlyn";
  CHAMPS.version = "test-" + Math.random();
  Date.now = () => 1_000_000;
}

test.after(() => {
  Date.now = realNow;
  _resetDsKnobs();
  _resetOverlayDsControls();
  delete globalThis.document;
});

test("the dashboard card and the overlay pane on one key both paint the landed rows", async () => {
  reset();
  const dom = overlayDom();
  const f = heldFetch();
  const dash = card("csv-ds-knobs");
  // The card asks first (level 11, no items), then the pane on the same key.
  renderDsKnobs(dash, { my_champion: 51, queue_id: 420 });
  renderOverlayDsControls({ champion: "Caitlyn", level: 11, items: [] },
                          { mode: "sr" });
  assert.strictEqual(f.urls.length, 1, f.urls.join(" | "));
  assert.strictEqual(text(dom.rows.innerHTML), RESOLVING);
  f.answer(0, payload("Bloodthirster", "3072"));
  await settle();
  assert.match(text(dash.rows.innerHTML), /^Bloodthirster /);
  assert.match(text(dom.rows.innerHTML), /^Bloodthirster /);
});

test("an answer for an older build never paints over the pane's current build", async () => {
  reset();
  const dom = overlayDom();
  const f = heldFetch();
  const ctx = { mode: "sr" };
  renderOverlayDsControls({ champion: "Caitlyn", level: 11, items: [] }, ctx);
  renderOverlayDsControls({ champion: "Caitlyn", level: 11,
                            items: ["3031"] }, ctx);
  assert.strictEqual(f.urls.length, 2, f.urls.join(" | "));
  assert.ok(f.urls[1].includes("items=3031"), f.urls[1]);
  f.answer(1, payload("Mortal Reminder", "3033"));
  await settle();
  assert.match(text(dom.rows.innerHTML), /^Mortal Reminder /);
  f.answer(0, payload("Infinity Edge", "3031"));
  await settle();
  assert.match(text(dom.rows.innerHTML), /^Mortal Reminder /,
    "the older build's rows painted over the current build");
});
