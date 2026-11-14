// web/js/panels/ds_relscore_onland.test.mjs
//
// S144-U-443: who fetchDsRelscore repaints when an answer lands. The DS
// relative-power card (#csv-ds-relscore, renderDsRelscore) is driven by the
// Active Match DS cluster off a synthetic cs that carries the player's
// owned items, and the items are part of the cache key.
//
// MEASURED on the prior module (this file, red):
//   - renderDsRelscore handed fetchDsRelscore a closure over the cs of the
//     render that STARTED the request, so an answer for an older build (the
//     items the player held before buying one) landing after the current
//     build's answer repainted the card with that older build's rows over
//     the current one (until the next cluster tick);
//   - the in-flight slot kept only the onLand of the FIRST caller for a
//     key: a second card asking for the same key while the request was open
//     was never repainted when it landed (it kept "resolving relative
//     power..." until its own next render).
//
// Now: every distinct onLand handed in while a key is open is called once
// when it settles (success, failure or timeout; a throwing one cannot skip
// the rest), and each card hands in one stable repaint that reads the
// card's LATEST cs. Same shape as fetchDsKnobs (S144-U-438).

import test from "node:test";
import assert from "node:assert";

import { CHAMPS } from "../lib/items_index.js";
import {
  renderDsRelscore, fetchDsRelscore, getCachedDsRelscore, _resetDsRelscore,
} from "./ds_relscore.js";

const RESOLVING = "resolving relative power...";
const NA = "relative power not available";

function host(id) {
  const rows = { innerHTML: "" };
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
    querySelector(sel) { return sel === "#dsr-rows" ? rows : null; },
  };
}

async function settle() {
  for (let i = 0; i < 5; i++) await new Promise((r) => setTimeout(r, 0));
}

function text(html) {
  return html.replace(/<span class="dsr-sr">[^<]*<\/span>/g, " ")
    .replace(/<[^>]*>/g, " ").replace(/\s+/g, " ").trim();
}

function payload(name, itemId) {
  return {
    ok: true, champion: "Caitlyn",
    rows: [{ item_id: itemId, name, delta_dps: 210, score_pct: 100,
             gold: 3400 }],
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
  _resetDsRelscore();
  CHAMPS.byId["51"] = "Caitlyn";
  clock = 1_000_000;
  Date.now = () => clock;
}

test.after(() => { Date.now = realNow; _resetDsRelscore(); });

test("every caller asking for one open key is repainted when it lands", async () => {
  reset();
  const f = heldFetch();
  let a = 0;
  let b = 0;
  fetchDsRelscore("Caitlyn", "SR", [], 11, () => { a += 1; });
  fetchDsRelscore("Caitlyn", "SR", [], 11, () => { b += 1; });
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
  fetchDsRelscore("Caitlyn", "SR", [], 11, () => { a += 1; });
  fetchDsRelscore("Caitlyn", "SR", [], 11, () => { b += 1; });
  f.fail(0);
  await settle();
  assert.deepStrictEqual([a, b], [1, 1]);
});

test("the same callback handed in on every render is called once", async () => {
  reset();
  const f = heldFetch();
  let n = 0;
  const repaint = () => { n += 1; };
  for (let i = 0; i < 4; i++) fetchDsRelscore("Caitlyn", "SR", [], 11, repaint);
  f.answer(0, payload("Bloodthirster", "3072"));
  await settle();
  assert.strictEqual(n, 1);
});

test("a throwing callback does not skip the next one", async () => {
  reset();
  const f = heldFetch();
  let b = 0;
  fetchDsRelscore("Caitlyn", "SR", [], 11, () => { throw new Error("boom"); });
  fetchDsRelscore("Caitlyn", "SR", [], 11, () => { b += 1; });
  f.answer(0, payload("Bloodthirster", "3072"));
  await settle();
  assert.strictEqual(b, 1);
  assert.ok(getCachedDsRelscore("Caitlyn", "SR", [], 11), "answer cached");
});

test("a fresh or backing-off key never adds a caller", async () => {
  reset();
  const f = heldFetch();
  let n = 0;
  fetchDsRelscore("Caitlyn", "SR", [], 11, () => { n += 1; });
  f.answer(0, payload("Bloodthirster", "3072"));
  await settle();
  assert.strictEqual(n, 1);
  // Fresh: no request and no callback.
  fetchDsRelscore("Caitlyn", "SR", [], 11, () => { n += 1; });
  assert.strictEqual(f.urls.length, 1);
  await settle();
  assert.strictEqual(n, 1);
});

test("two relative-power cards on one key both paint the landed rows", async () => {
  reset();
  const f = heldFetch();
  const one = host("csv-ds-relscore");
  const two = host("csv-ds-relscore-2");
  const cs = { my_champion: 51, queue_id: 420 };
  renderDsRelscore(one, cs);
  renderDsRelscore(two, cs);
  assert.strictEqual(f.urls.length, 1);
  assert.strictEqual(text(two.rows.innerHTML), RESOLVING);
  f.answer(0, payload("Bloodthirster", "3072"));
  await settle();
  assert.match(text(one.rows.innerHTML), /^Bloodthirster /);
  assert.match(text(two.rows.innerHTML), /^Bloodthirster /);
});

test("a failure on one open key repaints both cards not available", async () => {
  reset();
  const f = heldFetch();
  const one = host("csv-ds-relscore");
  const two = host("csv-ds-relscore-2");
  const cs = { my_champion: 51, queue_id: 420 };
  renderDsRelscore(one, cs);
  renderDsRelscore(two, cs);
  f.fail(0);
  await settle();
  assert.strictEqual(text(one.rows.innerHTML), NA);
  assert.strictEqual(text(two.rows.innerHTML), NA);
});

test("an answer for an older build never paints over the current build", async () => {
  reset();
  const f = heldFetch();
  const card = host("csv-ds-relscore");
  // The request for the starting build is open when the player buys an item.
  renderDsRelscore(card, { my_champion: 51, queue_id: 420, my_owned_items: [] });
  renderDsRelscore(card, { my_champion: 51, queue_id: 420,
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

test("an older build's failure never repaints the current build's rows away", async () => {
  reset();
  const f = heldFetch();
  const card = host("csv-ds-relscore");
  renderDsRelscore(card, { my_champion: 51, queue_id: 420, my_owned_items: [] });
  renderDsRelscore(card, { my_champion: 51, queue_id: 420,
                           my_owned_items: [3031] });
  f.answer(1, payload("Mortal Reminder", "3033"));
  await settle();
  f.fail(0);
  await settle();
  assert.match(text(card.rows.innerHTML), /^Mortal Reminder /,
    "the older build's failure repainted the card not available");
});
