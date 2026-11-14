// web/js/panels/ds_relscore.test.mjs
//
// S144-U-435: the DS relative-power card (#csv-ds-relscore) never paints a
// false score, a false gold figure, a thrown render or a stuck "resolving"
// line from a /api/ds-relscore value that is not a number, not text, or a
// terminal ok:false the route caches.
//
// MEASURED on the prior module (this file, red):
//   - a null row threw a TypeError out of renderDsRelscore (and so out of
//     active_match.js _amRenderDsCluster, which calls it unguarded);
//   - a null / "" / "abc" score_pct painted a real "0" and true a "1";
//     150 painted a clamped full "100" bar;
//   - a real negative score (an item that lowers DPS) painted a false "0";
//   - a null / "abc" gold painted "0g", true "1g", -500 "-500g";
//   - a non-text name painted "[object Object]";
//   - ok "false" (a truthy string) painted its rows;
//   - a cached build_full / no_rows payload read "resolving relative
//     power..." forever;
//   - a refetch that changed only a gold figure or a name never repainted.
//
// Every value now goes through one exported reader, dsRelscoreView().

import test from "node:test";
import assert from "node:assert";

import { CHAMPS } from "../lib/items_index.js";
import {
  renderDsRelscore, dsRelscoreView, getCachedDsRelscore, _resetDsRelscore,
} from "./ds_relscore.js";

const CS = { my_champion: 51, queue_id: 420 };

function host() {
  const rows = { innerHTML: "" };
  const attrs = {};
  let html = "";
  return {
    id: "csv-ds-relscore",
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

// Render, let the stubbed fetch land, return the host.
async function paint(payload) {
  _resetDsRelscore();
  CHAMPS.byId["51"] = "Caitlyn";
  globalThis.fetch = async () => ({ ok: true, json: async () => payload });
  const b = host();
  renderDsRelscore(b, CS);
  await settle();
  return b;
}

function text(html) {
  return html.replace(/<span class="dsr-sr">[^<]*<\/span>/g, " ")
    .replace(/<[^>]*>/g, " ").replace(/\s+/g, " ").trim();
}

function rowsOf(b) {
  return b.rows.innerHTML.split('<div class="dsr-row">').slice(1);
}

function row(name, pct, gold, id) {
  return { item_id: id || "3031", name, delta_dps: 100, score_pct: pct, gold };
}

function ok(rows) {
  return { ok: true, champion: "Caitlyn", rows, count: rows.length };
}

test("an honest payload paints as before: name, bar, pct, gold", async () => {
  const b = await paint(ok([
    row("Infinity Edge", 100.0, 3450, "3031"),
    row("Lord Dominik's", 80.0, 3000, "3036"),
  ]));
  assert.equal(b.hidden, false);
  const r = rowsOf(b);
  assert.equal(r.length, 2);
  assert.match(r[0], /width:100%/);
  assert.match(r[1], /width:80%/);
  assert.equal(text(r[0]), "Infinity Edge 100 3.5kg");
  assert.equal(text(r[1]), "Lord Dominik's 80 3.0kg");
  assert.ok(!b.rows.innerHTML.includes("is-empty"));
});

test("a null or non-object row is skipped, never thrown", async () => {
  const b = await paint(ok([null, 7, "x", [1], row("Kraken Slayer", 70, 3100)]));
  const r = rowsOf(b);
  assert.equal(r.length, 1);
  assert.equal(text(r[0]), "Kraken Slayer 70 3.1kg");
  // The cached payload re-renders synchronously on the next tick.
  assert.doesNotThrow(() => renderDsRelscore(b, CS));
});

test("a junk score paints the sentinel, never 0 / 1 / a clamped 100", async () => {
  for (const pct of [null, "", "abc", true, {}, 150, 100.6, Infinity, NaN]) {
    const b = await paint(ok([row("Infinity Edge", pct, 3450)]));
    const r = rowsOf(b);
    assert.equal(r.length, 1, String(pct));
    assert.ok(!/dsr-bar-fill/.test(r[0]), `no fill for ${String(pct)}`);
    assert.match(r[0], /dsr-bar is-empty/);
    assert.match(r[0], /class="dsr-pct is-empty" aria-hidden="true">-</);
    assert.match(r[0], /relative power not available/);
    assert.equal(text(r[0]), "Infinity Edge - 3.5kg", String(pct));
  }
});

test("a numeric-string score and a score rounding to 100 are read", async () => {
  const b = await paint(ok([row("A", "80", 3000), row("B", 100.4, 3000)]));
  const r = rowsOf(b);
  assert.equal(text(r[0]), "A 80 3.0kg");
  assert.match(r[0], /width:80%/);
  assert.equal(text(r[1]), "B 100 3.0kg");
  assert.match(r[1], /width:100%/);
});

test("a real negative score paints its value with an empty fill", async () => {
  const b = await paint(ok([row("Sunfire Aegis", -12.4, 2700)]));
  const r = rowsOf(b);
  assert.equal(text(r[0]), "Sunfire Aegis -12 2.7kg");
  assert.match(r[0], /width:0%/);
  assert.ok(!r[0].includes("is-empty"));
  // Below the 3-char label floor: the sentinel, not a wrapped label.
  const b2 = await paint(ok([row("Sunfire Aegis", -150, 2700)]));
  assert.equal(text(rowsOf(b2)[0]), "Sunfire Aegis - 2.7kg");
  // A tiny negative never paints "-0".
  const b3 = await paint(ok([row("Sunfire Aegis", -0.3, 2700)]));
  assert.equal(text(rowsOf(b3)[0]), "Sunfire Aegis 0 2.7kg");
});

test("a junk gold paints the sentinel, never 0g / 1g / -500g", async () => {
  for (const gold of [null, "abc", true, -500, Infinity, 1e7, {}]) {
    const b = await paint(ok([row("Infinity Edge", 100, gold)]));
    const r = rowsOf(b);
    assert.match(r[0], /class="dsr-gold is-empty" aria-hidden="true">-</,
      String(gold));
    assert.match(r[0], /gold not available/);
    assert.equal(text(r[0]), "Infinity Edge 100 -", String(gold));
  }
  const b = await paint(ok([row("Doran's Blade", 100, 450), row("X", 50, 0)]));
  assert.equal(text(rowsOf(b)[0]), "Doran's Blade 100 450g");
  assert.equal(text(rowsOf(b)[1]), "X 50 0g");
});

test("a non-text name falls back to the item id, or the row is dropped", async () => {
  const b = await paint(ok([
    row({ x: 1 }, 100, 3450, "3031"),
    row("  ", 90, 3000, 3036),
    row(null, 80, 3000, { x: 1 }),
    row("<b>Edge</b>", 70, 3000),
  ]));
  const html = b.rows.innerHTML;
  assert.ok(!html.includes("[object Object]"));
  assert.ok(!html.includes("<b>"));
  const r = rowsOf(b);
  assert.equal(r.length, 3);
  assert.equal(text(r[0]), "3031 100 3.5kg");
  assert.equal(text(r[1]), "3036 90 3.0kg");
  assert.match(r[2], /&lt;b&gt;Edge&lt;\/b&gt;/);
});

test("only ok === true paints rows; ok \"false\" reads not available", async () => {
  for (const okv of ["false", 1, "true", null]) {
    const b = await paint({ ok: okv, rows: [row("Infinity Edge", 100, 3450)] });
    assert.equal(rowsOf(b).length, 0, String(okv));
    assert.equal(text(b.rows.innerHTML), "relative power not available");
  }
});

test("a cached terminal ok:false paints its state, never 'resolving'", async () => {
  const full = await paint({ ok: false, reason: "build_full", rows: [] });
  assert.equal(text(full.rows.innerHTML), "build full - no open slot to rank");
  const none = await paint({ ok: false, reason: "no_rows", rows: [] });
  assert.equal(text(none.rows.innerHTML), "no items rank for this build");
  for (const reason of ["constructor", "__proto__", { x: 1 }, "", "boom"]) {
    const b = await paint({ ok: false, reason });
    assert.equal(text(b.rows.innerHTML), "relative power not available",
      String(reason));
  }
});

test("nothing landed yet reads resolving", () => {
  _resetDsRelscore();
  CHAMPS.byId["51"] = "Caitlyn";
  globalThis.fetch = () => new Promise(() => {});
  const b = host();
  renderDsRelscore(b, CS);
  assert.equal(b.hidden, false);
  assert.equal(text(b.rows.innerHTML), "resolving relative power...");
});

test("a refetch changing only a gold figure or a name repaints", async () => {
  const b = await paint(ok([row("Infinity Edge", 100, 3450)]));
  const cached = getCachedDsRelscore("Caitlyn", "SR", [], 11);
  assert.ok(cached);
  cached.rows[0].gold = 3500;
  renderDsRelscore(b, CS);
  assert.equal(text(rowsOf(b)[0]), "Infinity Edge 100 3.5kg");
  cached.rows[0].gold = 2900;
  renderDsRelscore(b, CS);
  assert.equal(text(rowsOf(b)[0]), "Infinity Edge 100 2.9kg");
  cached.rows[0].name = "Edge of Night";
  renderDsRelscore(b, CS);
  assert.equal(text(rowsOf(b)[0]), "Edge of Night 100 2.9kg");
  // A change to a value the card drops (delta_dps) does not repaint.
  const before = b.rows.innerHTML;
  b.rows.innerHTML = "SENTINEL";
  cached.rows[0].delta_dps = 1;
  renderDsRelscore(b, CS);
  assert.equal(b.rows.innerHTML, "SENTINEL");
  assert.ok(before.includes("Edge of Night"));
});

test("dsRelscoreView: shapes", () => {
  assert.equal(dsRelscoreView(null), null);
  assert.equal(dsRelscoreView("x"), null);
  assert.equal(dsRelscoreView([]), null);
  assert.deepStrictEqual(dsRelscoreView({ ok: true }),
    { state: "rows", rows: [] });
  assert.deepStrictEqual(dsRelscoreView(ok([row("A", 99.6, 1234.4, "1")])),
    { state: "rows", rows: [{ id: "1", name: "A", pct: 99.6, gold: 1234 }] });
  assert.deepStrictEqual(dsRelscoreView({ ok: false, reason: "build_full" }),
    { state: "build_full" });
  assert.deepStrictEqual(dsRelscoreView({ ok: "false", reason: "build_full" }),
    { state: "absent" });
});
