// web/js/panels/ds_knobs_onland.test.mjs
//
// S144-U-438: who the shared fetchDsKnobs repaints when an answer lands.
// fetchDsKnobs is shared by the dashboard Fight model card (#csv-ds-knobs,
// renderDsKnobs) and the overlay fight-model pane (overlay_ds_controls.js).
//
// MEASURED on the prior module (this file, red):
//   - the in-flight slot kept only the onLand of the FIRST caller for a
//     key: a second host asking for the same key while the request was open
//     was never repainted when it landed (it kept "resolving fight model..."
//     until its own next render);
//   - renderDsKnobs handed fetchDsKnobs a closure over the cs of the render
//     that STARTED the request, so an answer for an older build (items the
//     player has since changed) repainted the card with that older build's
//     rows over the current one;
//   - a knob edit re-rendered the card with the cs captured when its input
//     strip was wired (once per champion), so after the player bought an
//     item, editing a knob asked the route for the starting build.
//
// Now: every distinct onLand handed in while a key is open is called once
// when it settles (a throwing one cannot skip the rest), the card hands in
// one stable repaint per card that reads the card's LATEST cs, and a knob
// edit re-renders off that latest cs (the overlay pane already did).

import test from "node:test";
import assert from "node:assert";

import { CHAMPS } from "../lib/items_index.js";
import {
  renderDsKnobs, fetchDsKnobs, getCachedDsKnobs, _resetDsKnobs,
} from "./ds_knobs.js";

const NONE = { armor: null, mr: null, budget: null, fight_length: null };
const RESOLVING = "resolving fight model...";

function rowsStub() {
  const attrs = {};
  return {
    innerHTML: "",
    setAttribute(k, v) { attrs[k] = String(v); },
    removeAttribute(k) { delete attrs[k]; },
    getAttribute(k) { return k in attrs ? attrs[k] : null; },
    querySelector(sel) {
      return sel === ".dsk-row" && this.innerHTML.includes('class="dsk-row"')
        ? {} : null;
    },
  };
}

function inputStub() {
  const listeners = [];
  return {
    value: "",
    placeholder: "",
    addEventListener(kind, fn) { if (kind === "input") listeners.push(fn); },
    fire() { for (const fn of listeners) fn(); },
  };
}

const INPUT_IDS = ["#dsk-armor", "#dsk-mr", "#dsk-budget", "#dsk-fight-length"];

function host(id) {
  const rows = rowsStub();
  const attrs = {};
  let inputs = {};
  let html = "";
  return {
    id,
    hidden: true,
    rows,
    get inputs() { return inputs; },
    get innerHTML() { return html; },
    set innerHTML(v) {
      html = v;
      rows.innerHTML = "";
      inputs = {};
      for (const sel of INPUT_IDS) inputs[sel] = inputStub();
    },
    getAttribute(k) { return k in attrs ? attrs[k] : null; },
    setAttribute(k, v) { attrs[k] = String(v); },
    querySelector(sel) {
      if (sel === "#dsk-rows") return rows;
      return inputs[sel] || null;
    },
  };
}

async function settle() {
  for (let i = 0; i < 5; i++) await new Promise((r) => setTimeout(r, 0));
}

function text(html) {
  return html.replace(/<span class="dsk-sr">[^<]*<\/span>/g, " ")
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

// A fetch stub that holds every request open until answer(i, body) or
// fail(i) releases it, and records each URL.
function heldFetch() {
  const s = { urls: [], pending: [] };
  globalThis.fetch = (url) => {
    s.urls.push(String(url));
    return new Promise((resolve, reject) => { s.pending.push({ resolve, reject }); });
  };
  s.answer = (i, body) => s.pending[i].resolve(
    { ok: true, status: 200, json: async () => body });
  s.fail = (i) => s.pending[i].resolve(
    { ok: false, status: 503, json: async () => ({ ok: false }) });
  return s;
}

const realNow = Date.now;
let clock = 1_000_000;

function reset() {
  _resetDsKnobs();
  CHAMPS.byId["51"] = "Caitlyn";
  clock = 1_000_000;
  Date.now = () => clock;
}

test.after(() => { Date.now = realNow; });

test("every caller asking for one open key is repainted when it lands", async () => {
  reset();
  const f = heldFetch();
  let a = 0;
  let b = 0;
  fetchDsKnobs("Caitlyn", "SR", [], NONE, 11, () => { a += 1; });
  fetchDsKnobs("Caitlyn", "SR", [], NONE, 11, () => { b += 1; });
  assert.strictEqual(f.urls.length, 1, "one request per open key");
  f.answer(0, payload("Bloodthirster", "3072"));
  await settle();
  assert.deepStrictEqual([a, b], [1, 1]);
});

test("a failure also repaints every caller", async () => {
  reset();
  const f = heldFetch();
  let a = 0;
  let b = 0;
  fetchDsKnobs("Caitlyn", "SR", [], NONE, 11, () => { a += 1; });
  fetchDsKnobs("Caitlyn", "SR", [], NONE, 11, () => { b += 1; });
  f.fail(0);
  await settle();
  assert.deepStrictEqual([a, b], [1, 1]);
});

test("the same callback handed in on every render is called once", async () => {
  reset();
  const f = heldFetch();
  let n = 0;
  const repaint = () => { n += 1; };
  for (let i = 0; i < 4; i++) fetchDsKnobs("Caitlyn", "SR", [], NONE, 11, repaint);
  f.answer(0, payload("Bloodthirster", "3072"));
  await settle();
  assert.strictEqual(n, 1);
});

test("a throwing callback does not skip the next one", async () => {
  reset();
  const f = heldFetch();
  let b = 0;
  fetchDsKnobs("Caitlyn", "SR", [], NONE, 11, () => { throw new Error("boom"); });
  fetchDsKnobs("Caitlyn", "SR", [], NONE, 11, () => { b += 1; });
  f.answer(0, payload("Bloodthirster", "3072"));
  await settle();
  assert.strictEqual(b, 1);
  assert.ok(getCachedDsKnobs("Caitlyn", "SR", [], NONE, 11), "answer cached");
});

test("two fight-model cards on one key both paint the landed rows", async () => {
  reset();
  const f = heldFetch();
  const one = host("csv-ds-knobs");
  const two = host("csv-ds-knobs-2");
  const cs = { my_champion: 51, queue_id: 420 };
  renderDsKnobs(one, cs);
  renderDsKnobs(two, cs);
  assert.strictEqual(f.urls.length, 1);
  assert.strictEqual(text(two.rows.innerHTML), RESOLVING);
  f.answer(0, payload("Bloodthirster", "3072"));
  await settle();
  assert.match(text(one.rows.innerHTML), /^Bloodthirster /);
  assert.match(text(two.rows.innerHTML), /^Bloodthirster /);
});

test("an answer for an older build never paints over the current build", async () => {
  reset();
  const f = heldFetch();
  const card = host("csv-ds-knobs");
  // The request for the starting build is open when the player buys an item.
  renderDsKnobs(card, { my_champion: 51, queue_id: 420, my_owned_items: [] });
  renderDsKnobs(card, { my_champion: 51, queue_id: 420,
                        my_owned_items: [3031] });
  assert.strictEqual(f.urls.length, 2);
  assert.ok(f.urls[1].includes("items=3031"), f.urls[1]);
  // The current build's answer lands first, the older one after it.
  f.answer(1, payload("Mortal Reminder", "3033"));
  await settle();
  assert.match(text(card.rows.innerHTML), /^Mortal Reminder /);
  f.answer(0, payload("Infinity Edge", "3031"));
  await settle();
  assert.match(text(card.rows.innerHTML), /^Mortal Reminder /,
    "the older build's rows painted over the current build");
});

test("a knob edit asks for the current build, not the one the strip was wired on", async () => {
  reset();
  const f = heldFetch();
  const card = host("csv-ds-knobs");
  renderDsKnobs(card, { my_champion: 51, queue_id: 420, my_owned_items: [] });
  renderDsKnobs(card, { my_champion: 51, queue_id: 420,
                        my_owned_items: [3031] });
  const armor = card.inputs["#dsk-armor"];
  assert.ok(armor, "the strip has an armor input");
  armor.value = "120";
  armor.fire();
  await new Promise((r) => setTimeout(r, 450));
  const last = f.urls[f.urls.length - 1];
  assert.ok(last.includes("target_armor=120"), last);
  assert.ok(last.includes("items=3031"), last);
  _resetDsKnobs();
});
