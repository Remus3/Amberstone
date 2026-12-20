// web/js/panels/tft_comps.test.mjs
//
// s182 S5: the dashboard TFT Comp Book card. Run with `node --test`.
//
// The payloads below are INLINE (shaped per the S3 route response, s182
// rulings 3.3) - the overlay slice's mock file is not read here. Unit and item
// names are Set 18 names from the repo's own set extract.
//
// jsdom is not a repo dependency, so the DOM tests drive a MINIMAL document
// shim covering exactly what tft_comps.js touches.

import test from "node:test";
import assert from "node:assert";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";

import {
  COMPBOOK_URL, COMPBOOK_MOCK_URL, COMPBOOK_SELECT_URL, COMPBOOK_REFRESH_MS,
  compBookViewModel, mountTftCompBook, unmountTftCompBook,
  INFERRED_TEXT, COMPUTED_MARK, COMPUTED_ITEM_WORD, SOURCE_LABELS,
} from "./tft_comps.js";

const HERE = dirname(fileURLToPath(import.meta.url));
const SRC = readFileSync(join(HERE, "tft_comps.js"), "utf8");
const CSS = readFileSync(join(HERE, "..", "..", "css", "panels", "tft_comps.css"), "utf8");

// The engine's internal name, assembled at runtime: no tracked UI file may
// spell it (tests/test_tft_engine_guards.py guard 1 sweeps *.mjs too).
const ENGINE_NAME = ["Au", "gur"].join("");

// ----- inline payloads ------------------------------------------------------

const UNITS = {
  DA_18_Leona: { name: "Leona", cost: 1 },
  DA_18_Caitlyn: { name: "Caitlyn", cost: 2 },
  DA_18_Elise: { name: "Elise", cost: 2 },
  DA_18_Azir: { name: "Azir", cost: 3 },
  DA_18_Tristana: { name: "Tristana", cost: 3 },
  DA_18_Rammus: { name: "Rammus", cost: 3 },
  DA_18_Hecarim: { name: "Hecarim", cost: 3 },
};

function comp(id, origin, extra) {
  return Object.assign({
    comp_id: id,
    origin,
    source_label: { operator: "PINNED", own: "OWN-HISTORY", lobby: "CLUSTER", solver: "UNTESTED" }[origin],
    label: "Coven 4 + Vanguard 2",
    carry: {
      unit_api: "DA_18_Elise", name: "Elise", cost: 2,
      items: ["DA_RabadonsDeathcap", "DA_BlueBuff", "DA_JeweledGauntlet"],
      item_names: ["Rabadon's Deathcap", "Blue Buff", "Jeweled Gauntlet"],
      items_source: "unit",
    },
    boards: {
      early: ["DA_18_Leona", "DA_18_Caitlyn"],
      mid: ["DA_18_Leona", "DA_18_Caitlyn", "DA_18_Elise"],
      late: ["DA_18_Leona", "DA_18_Caitlyn", "DA_18_Elise", "DA_18_Azir"],
    },
    units: UNITS,
    trait_targets: [{ trait: "Coven", count: 4, breakpoint: 4 }, { trait: "Vanguard", count: 2, breakpoint: 2 }],
    three_star: ["DA_18_Leona"],
    sample: null,
    merged: [],
    notes: "",
  }, extra || {});
}

function payload(over) {
  return Object.assign({
    engine: "ZQ9-NOT-THE-ENGINE", schema: 1, ok: true,
    set_id: 18, live_set: 18, status: "ready", live: false, frozen: false,
    suppressed: null, set_complete: true, last_match_fit: null,
    book: {
      engine: "ZQ9-NOT-THE-ENGINE", set_id: 18, version: "abc123def0", selected_comp_id: null,
      sources: { operator: 1, own: 1, lobby: 1, solver: 1 }, solver_status: "ok",
      comps: [
        comp("op-coven", "operator", { label: "Coven line (own games)", notes: "Line from my own games" }),
        comp("c-own1", "own", {
          label: "Hecarim line",
          sample: { games: 6, top4_games: 5, avg_placement: 3.17, top4_rate: 0.83, insufficient: false },
          merged: ["lobby"],
        }),
        comp("l-1a2b3c4d5e", "lobby", {
          label: "Tristana line",
          sample: { games: 2, top4_games: 1, avg_placement: 4.5, top4_rate: 0.5, insufficient: true },
        }),
        comp("s-9f8e7d6c5b", "solver", {
          label: "Rammus 2 + Defender 4",
          carry: { unit_api: "DA_18_Rammus", name: "Rammus", cost: 3, items: [], item_names: [], items_source: "none" },
          trait_targets: [],
        }),
      ],
    },
  }, over || {});
}

// ----- minimal DOM shim -----------------------------------------------------

// S144-U-839: a text node, so a part-per-span sample line reads back whole.
class FakeText {
  constructor(doc, data) {
    this.ownerDocument = doc;
    this.data = String(data);
    this.className = "";
    this.parentNode = null;
    this._attrs = {};
  }
  get textContent() { return this.data; }
  contains(node) { return node === this; }
  all() { return [this]; }
}

class FakeEl {
  // S144-U-839: like the DOM, textContent reads the children when there are
  // any, and setting it replaces them with the plain text.
  get textContent() {
    return this.children.length ? this.children.map((c) => c.textContent).join("") : this._text;
  }
  set textContent(v) {
    for (const c of this.children) c.parentNode = null;
    this.children = [];
    this._text = String(v);
  }
  constructor(doc, tag) {
    this.ownerDocument = doc;
    this.tagName = String(tag).toUpperCase();
    this.className = "";
    this.children = [];
    this.textContent = "";
    this.hidden = false;
    this.type = "";
    this.dataset = {};
    this.children = [];
    this.parentNode = null;
    this._attrs = {};
    this._listeners = {};
  }
  setAttribute(k, v) { this._attrs[k] = String(v); }
  getAttribute(k) { return Object.prototype.hasOwnProperty.call(this._attrs, k) ? this._attrs[k] : null; }
  removeAttribute(k) { delete this._attrs[k]; }
  _detach(child) {
    if (child.parentNode) {
      const i = child.parentNode.children.indexOf(child);
      if (i >= 0) child.parentNode.children.splice(i, 1);
      if (this.ownerDocument.activeElement && child.contains(this.ownerDocument.activeElement)) {
        this.ownerDocument.activeElement = null; // a moved / removed node loses focus
      }
      child.parentNode = null;
    }
  }
  appendChild(child) {
    this._detach(child);
    child.parentNode = this;
    this.children.push(child);
    return child;
  }
  append(...kids) { for (const k of kids) this.appendChild(k); }
  insertBefore(child, ref) {
    this._detach(child);
    child.parentNode = this;
    const i = ref ? this.children.indexOf(ref) : -1;
    if (i < 0) this.children.push(child); else this.children.splice(i, 0, child);
    return child;
  }
  removeChild(child) { this._detach(child); return child; }
  contains(node) {
    for (let n = node; n; n = n.parentNode) if (n === this) return true;
    return false;
  }
  addEventListener(t, fn) { (this._listeners[t] = this._listeners[t] || []).push(fn); }
  click() { for (const fn of this._listeners.click || []) fn({ preventDefault() {} }); }
  focus() { this.ownerDocument.activeElement = this; }
  all() { return [this, ...this.children.flatMap((c) => c.all())]; }
  byClass(cls) { return this.all().filter((e) => String(e.className).split(/\s+/).includes(cls)); }
}

function makeDoc(mock) {
  const doc = {
    activeElement: null, hidden: false,
    body: { dataset: mock ? { uiMock: "1" } : {} },
    createElement(tag) { return new FakeEl(doc, tag); },
    createTextNode(data) { return new FakeText(doc, data); },
  };
  return doc;
}

const flush = async () => { for (let i = 0; i < 8; i += 1) await new Promise((r) => setImmediate(r)); };

function fakeTimers() {
  const t = { handlers: [], cleared: 0 };
  t.setInterval = (fn, ms) => { t.handlers.push({ fn, ms }); return t.handlers.length; };
  t.clearInterval = () => { t.cleared += 1; };
  return t;
}

// A fetch stub: routes by URL; records calls.
function fakeFetch(routes) {
  const calls = [];
  const f = async (url, init) => {
    calls.push({ url, init: init || {} });
    const r = routes[url];
    const out = typeof r === "function" ? await r(init || {}) : r;
    if (out instanceof Error) throw out;
    return { ok: out.ok !== false, status: out.status || 200, json: async () => out.body };
  };
  f.calls = calls;
  return f;
}

function mount(fetchImpl, phase, extra) {
  const doc = makeDoc(extra && extra.mock);
  const host = doc.createElement("div");
  const timers = fakeTimers();
  const state = { tft_context: { phase } };
  const ctl = mountTftCompBook(host, state, Object.assign({ doc, fetchImpl, timers }, extra || {}));
  return { doc, host, timers, ctl, state, sec: host.children[0] };
}

function renderedStrings(root) {
  const out = [];
  for (const e of root.all()) {
    if (e.textContent) out.push(e.textContent);
    for (const v of Object.values(e._attrs)) out.push(v);
  }
  return out;
}

// ----- view model -----------------------------------------------------------

test("view model: every row carries a source label and a sample string", () => {
  const vm = compBookViewModel(payload(), "lobby");
  assert.strictEqual(vm.rows.length, 4);
  assert.deepStrictEqual(vm.rows.map((r) => r.source_label),
    ["PINNED", "OWN-HISTORY", "CLUSTER", "UNTESTED"]);
  for (const r of vm.rows) {
    assert.ok(r.source_label && r.sample_text, r.comp_id);
  }
  assert.strictEqual(vm.rows[1].sample_text, "6 games, average place 3.2");
  assert.strictEqual(vm.rows[1].top4_text, "top 4 rate 83%");
  assert.strictEqual(vm.status_text, "");
});

test("view model: S144-U-834 games and cost read in words, never a 'g' shorthand", () => {
  const p = payload();
  const s = p.book.comps[1].sample;
  const row = () => compBookViewModel(p, "lobby").rows[1];
  assert.strictEqual(row().sample_text, "6 games, average place 3.2");
  // one game is singular
  s.games = 1;
  assert.strictEqual(row().sample_text, "1 game, average place 3.2");
  // a missing average adds no segment, never "average place -"
  s.avg_placement = null;
  assert.strictEqual(row().sample_text, "1 game");
  // a missing rate adds no "-" segment to the painted line
  s.top4_rate = null;
  assert.strictEqual(row().top4_text, "");
  for (const r of compBookViewModel(payload(), "lobby").rows) {
    assert.ok(!/\b\d+g\b/.test(r.sample_text + " " + r.carry_text), r.comp_id);
    assert.ok(!/avg|top4/.test(r.sample_text + " " + r.top4_text), r.comp_id);
  }
});

test("mount: S144-U-834 a missing top-4 rate paints no bare '-' segment", async () => {
  const p = payload();
  p.book.comps[1].sample.top4_rate = null;
  const m = mount(fakeFetch({ [COMPBOOK_URL]: { body: p } }), "match");
  await flush();
  const row = m.sec.byClass("tcb-row")[1];
  assert.strictEqual(row.byClass("tcb-sample")[0].textContent, "6 games, average place 3.2");
});

test("view model: a comp with no sample reads UNTESTED and never shows a number", () => {
  const vm = compBookViewModel(payload(), "lobby");
  for (const r of vm.rows.filter((x) => x.sample_text === "UNTESTED")) {
    assert.ok(!/\d/.test(r.sample_text + r.top4_text + r.sample_note), r.comp_id);
  }
  assert.ok(vm.rows.some((r) => r.sample_text === "UNTESTED"));
  // operator comp with no sample is also UNTESTED text but keeps its PINNED badge
  assert.strictEqual(vm.rows[0].source_label, "PINNED");
  assert.strictEqual(vm.rows[0].sample_text, "UNTESTED");
});

test("view model: an insufficient sample says so plainly (never hidden)", () => {
  const vm = compBookViewModel(payload(), "lobby");
  assert.strictEqual(vm.rows[2].sample_note, "insufficient sample");
  assert.strictEqual(vm.rows[1].sample_note, "");
});

test("view model: items pad to three with '-' and never invent", () => {
  const vm = compBookViewModel(payload(), "lobby");
  assert.deepStrictEqual(vm.rows[0].items, ["Rabadon's Deathcap", "Blue Buff", "Jeweled Gauntlet"]);
  assert.deepStrictEqual(vm.rows[3].items, ["-", "-", "-"]);
  assert.strictEqual(vm.rows[3].items_note, "no item data yet");
  const p = payload();
  p.book.comps[0].carry.items = ["DA_BlueBuff"];
  p.book.comps[0].carry.item_names = ["Blue Buff"];
  assert.deepStrictEqual(compBookViewModel(p, "lobby").rows[0].items, ["Blue Buff", "-", "-"]);
  // a missing display name falls back to the cleaned id, not to nothing
  p.book.comps[0].carry.item_names = [];
  assert.strictEqual(compBookViewModel(p, "lobby").rows[0].items[0], "BlueBuff");
});

test("view model: stages, traits, carry and three-star targets", () => {
  const r = compBookViewModel(payload(), "lobby").rows[0];
  assert.deepStrictEqual(r.stages.early, ["Leona", "Caitlyn"]);
  assert.deepStrictEqual(r.stages.late, ["Leona", "Caitlyn", "Elise", "Azir"]);
  assert.deepStrictEqual(r.traits, ["Coven 4", "Vanguard 2"]);
  assert.strictEqual(r.carry_text, "Elise (2-cost)");
  assert.deepStrictEqual(r.three_star, ["Leona"]);
  const empty = compBookViewModel(payload(), "lobby").rows[3];
  assert.deepStrictEqual(empty.traits, []);
  const p = payload();
  p.book.comps[0].boards.early = [];
  assert.deepStrictEqual(compBookViewModel(p, "lobby").rows[0].stages.early, ["-"]);
});

// S144-U-846: the sources folded into a comp read as words, never as the
// badge codes (which are filter-chip names and would read as "shows under
// that filter"); book order kept, an unknown origin left out.
test("view model: merged origins read as words, never badge codes", () => {
  const r = compBookViewModel(payload(), "lobby").rows[1];
  assert.strictEqual(r.merged_text, "Also found in: past lobbies");
  const p = payload();
  p.book.comps[0].merged = ["own", "lobby", "solver"];
  assert.strictEqual(compBookViewModel(p, "lobby").rows[0].merged_text,
    "Also found in: your own games, past lobbies, untested set-data comps");
  p.book.comps[0].merged = ["operator", "bogus"];
  assert.strictEqual(compBookViewModel(p, "lobby").rows[0].merged_text,
    "Also found in: your pinned comps");
  p.book.comps[0].merged = ["bogus", "constructor", "__proto__", 7, null];
  assert.strictEqual(compBookViewModel(p, "lobby").rows[0].merged_text, "");
  p.book.comps[0].merged = "own";
  assert.strictEqual(compBookViewModel(p, "lobby").rows[0].merged_text, "");
  for (const code of Object.values(SOURCE_LABELS)) {
    assert.ok(!r.merged_text.includes(code), code);
  }
});

test("view model: S144-U-847 each source code says what it means in words", () => {
  const vm = compBookViewModel(payload(), "lobby");
  const byLabel = Object.fromEntries(vm.rows.map((r) => [r.source_label, r.source_title]));
  assert.deepStrictEqual(byLabel, {
    PINNED: "Pinned by you",
    "OWN-HISTORY": "From your own games",
    CLUSTER: "From past lobbies",
    UNTESTED: "From set data, not played yet",
  });
  assert.strictEqual(vm.filters.all_title, "Show every comp");
  // a row of an unknown source has no code, so nothing to explain
  const p = payload();
  p.book.comps[0].origin = "bogus";
  p.book.comps[0].source_label = "";
  const odd = compBookViewModel(p, "lobby").rows.find((r) => r.source_label === "-");
  assert.ok(odd);
  assert.strictEqual(odd.source_title, "");
  // an empty source: the chip says there is nothing to show, never "Show only"
  const solo = payload();
  solo.book.comps = solo.book.comps.filter((c) => c.origin === "own");
  const origins = compBookViewModel(solo, "lobby").filters.origins;
  assert.deepStrictEqual(origins.map((o) => o.title), [
    "No comps pinned by you", "Show only comps from your own games",
    "No comps from past lobbies", "No comps from set data, not played yet",
  ]);
  // words only: no title repeats a code
  for (const t of [...Object.values(byLabel), ...origins.map((o) => o.title)]) {
    for (const code of Object.values(SOURCE_LABELS)) assert.ok(!t.includes(code), t);
  }
});

test("view model: selection marks exactly one row and leads with it (S5)", () => {
  const p = payload();
  p.book.selected_comp_id = "c-own1";
  const vm = compBookViewModel(p, "lobby");
  assert.strictEqual(vm.selected_comp_id, "c-own1");
  // s182 C5 S5: the picked comp leads the list, so it is the only is_selected row
  // and sits at index 0.
  assert.strictEqual(vm.rows[0].comp_id, "c-own1");
  assert.deepStrictEqual(vm.rows.map((r) => r.is_selected), [true, false, false, false]);
  assert.strictEqual(compBookViewModel(payload(), "lobby").selected_comp_id, null);
});

test("view model: show_fit is post-game only, even when the payload carries a fit", () => {
  const p = payload({ last_match_fit: { match_id: "5692957969", comp_id: "c-own1", score: 0.62 } });
  for (const phase of ["match", "lobby", "", undefined, null, "other"]) {
    const vm = compBookViewModel(p, phase);
    assert.strictEqual(vm.show_fit, false, String(phase));
    assert.strictEqual(vm.fit_text, "", String(phase));
  }
  const post = compBookViewModel(p, "post");
  assert.strictEqual(post.show_fit, true);
  assert.strictEqual(post.fit_text, "Nearest to Hecarim line (fit 0.62)");
  assert.strictEqual(compBookViewModel(payload(), "post").show_fit, false);
});

test("view model: filters count rows per label; chips are off while a game is live", () => {
  const vm = compBookViewModel(payload(), "lobby");
  assert.deepStrictEqual(vm.filters.origins, [
    { label: "PINNED", count: 1, title: "Show only comps pinned by you" },
    { label: "OWN-HISTORY", count: 1, title: "Show only comps from your own games" },
    { label: "CLUSTER", count: 1, title: "Show only comps from past lobbies" },
    { label: "UNTESTED", count: 1, title: "Show only comps from set data, not played yet" },
  ]);
  assert.strictEqual(vm.show_filters, true);
  assert.strictEqual(compBookViewModel(payload(), "match").show_filters, false);
  assert.strictEqual(compBookViewModel(payload(), "post").show_filters, true);
});

test("view model: status texts (warming, set_not_ingested, empty, null)", () => {
  assert.strictEqual(compBookViewModel({ status: "warming", book: null }, "match").status_text, "Comp Book loading");
  const miss = compBookViewModel({ status: "set_not_ingested", live_set: 19, book: null }, "match");
  assert.strictEqual(miss.status_text, "Set 19 data missing");
  assert.deepStrictEqual(miss.rows, []);
  assert.strictEqual(compBookViewModel({ status: "empty", book: { comps: [] } }, "lobby").status_text, "No comps yet");
  assert.strictEqual(compBookViewModel(null, "match").status_text, "Comp Book unavailable - will retry");
  assert.strictEqual(compBookViewModel("junk", "match").rows.length, 0);
});

test("view model: set_not_ingested never shows another set's comps", () => {
  const p = payload({ status: "set_not_ingested", live_set: 19 });
  const vm = compBookViewModel(p, "match");
  assert.strictEqual(vm.rows.length, 0);
  assert.strictEqual(vm.selected_comp_id, null);
  assert.strictEqual(vm.status_text, "Set 19 data missing");
});

test("view model: junk rows and fields degrade to '-', never throw", () => {
  const p = { status: "ready", book: { version: "x", comps: [null, 7, { comp_id: "op-x" }, { comp_id: "op-y", carry: "bad", boards: 3, sample: "bad" }] } };
  const vm = compBookViewModel(p, "lobby");
  assert.strictEqual(vm.rows.length, 2);
  for (const r of vm.rows) {
    assert.strictEqual(r.label, "-");
    assert.strictEqual(r.carry_text, "-");
    assert.deepStrictEqual(r.items, ["-", "-", "-"]);
    assert.deepStrictEqual(r.stages.late, ["-"]);
    assert.strictEqual(r.sample_text, "UNTESTED");
  }
});

test("view model never reads the engine field into any string", () => {
  const p = payload({ engine: ENGINE_NAME });
  p.book.engine = ENGINE_NAME;
  const text = JSON.stringify(compBookViewModel(p, "post"));
  assert.ok(!text.toLowerCase().includes(ENGINE_NAME.toLowerCase()));
});

// ----- DOM: render, focus, select ------------------------------------------

test("mount: constants and first paint (loading state, then the list)", async () => {
  assert.strictEqual(COMPBOOK_URL, "/api/tft/engine/compbook");
  assert.strictEqual(COMPBOOK_SELECT_URL, "/api/tft/engine/compbook/select");
  assert.strictEqual(COMPBOOK_MOCK_URL, "/data/ui_mock/tft_compbook.json");
  assert.strictEqual(COMPBOOK_REFRESH_MS, 60000);
  const f = fakeFetch({ [COMPBOOK_URL]: { body: payload() } });
  const m = mount(f, "match");
  // before the fetch lands: the reserved list region says loading
  assert.strictEqual(m.sec.byClass("tcb-empty")[0].textContent, "Comp Book loading");
  assert.strictEqual(m.sec.byClass("tcb-row").length, 0);
  await flush();
  assert.strictEqual(f.calls.length, 1);
  assert.strictEqual(f.calls[0].url, COMPBOOK_URL);
  const rows = m.sec.byClass("tcb-row");
  assert.strictEqual(rows.length, 4);
  assert.strictEqual(m.sec.byClass("tcb-empty")[0].hidden, true);
  assert.strictEqual(m.sec.byClass("tcb-meta")[0].textContent, "4 comps - Set 18");
  assert.strictEqual(m.timers.handlers.length, 1);
  assert.strictEqual(m.timers.handlers[0].ms, COMPBOOK_REFRESH_MS);
});

test("mount: rows show badge, sample, carry, items, stages, traits", async () => {
  const m = mount(fakeFetch({ [COMPBOOK_URL]: { body: payload() } }), "match");
  await flush();
  const row = m.sec.byClass("tcb-row")[1];
  assert.strictEqual(row.byClass("tcb-badge")[0].textContent, "OWN-HISTORY");
  assert.strictEqual(row.byClass("tcb-badge")[0].getAttribute("data-src"), "OWN-HISTORY");
  assert.strictEqual(row.byClass("tcb-sample")[0].textContent, "6 games, average place 3.2 - top 4 rate 83%");
  assert.strictEqual(row.byClass("tcb-label")[0].textContent, "Hecarim line");
  const vals = row.byClass("tcb-v").map((e) => e.textContent);
  assert.ok(vals.includes("Elise (2-cost)"));
  assert.ok(vals.includes("Rabadon's Deathcap, Blue Buff, Jeweled Gauntlet (most seen on this carry)"));
  assert.ok(vals.includes("Leona, Caitlyn"));
  assert.ok(vals.includes("Coven 4, Vanguard 2"));
  const untested = m.sec.byClass("tcb-row")[3];
  assert.strictEqual(untested.byClass("tcb-badge")[0].getAttribute("data-src"), "UNTESTED");
  assert.strictEqual(untested.byClass("tcb-sample")[0].textContent, "UNTESTED");
  assert.strictEqual(untested.byClass("tcb-sample")[0].getAttribute("data-untested"), "1");
});

test("mount: a name and its comma are one span, and no item at all reads as words (S144-U-1020 / -1021)", async () => {
  const p1 = payload();
  const p2 = payload();
  p2.book.comps[3].carry = p2.book.comps[0].carry;
  p2.book.comps[0].carry = p1.book.comps[3].carry;
  let body = p1;
  const m = mount(fakeFetch({ [COMPBOOK_URL]: () => ({ body }) }), "match");
  await flush();
  const row = (id) => m.sec.byClass("tcb-row").find((r) => r.dataset.compId === id);
  const items = (id) => row(id).byClass("tcb-carry")[0].byClass("tcb-v")[1];
  // [the item list is hidden, the note the eye reads]
  const read = (id) => [items(id).byClass("tcb-items")[0].hidden === true,
    items(id).byClass("tcb-items-note")[0].textContent];
  const traits = row("op-coven").byClass("tcb-traits")[0].byClass("tcb-v")[0];
  assert.deepStrictEqual(traits.byClass("tcb-seg").map((e) => e.textContent), ["Coven 4,", "Vanguard 2"]);
  assert.deepStrictEqual(items("op-coven").byClass("tcb-seg").map((e) => e.textContent),
    ["Rabadon's Deathcap,", "Blue Buff,", "Jeweled Gauntlet"]);
  const none = [true, "No item data yet"], seen = [false, " (most seen on this carry)"];
  assert.deepStrictEqual([read("op-coven"), read("s-9f8e7d6c5b")], [seen, none]);
  // in place, both ways: items that arrive show, items that go read as words
  body = p2;
  m.timers.handlers[0].fn();
  await flush();
  assert.deepStrictEqual([read("op-coven"), read("s-9f8e7d6c5b")], [none, seen]);
});

test("mount: a sample line paints one span per part, the dash ending the part before it (S144-U-839)", async () => {
  const p1 = payload();
  const p2 = payload();
  p2.book.version = "ffff000022";
  p2.book.comps[1].sample.games = 7;
  let which = p1;
  const m = mount(fakeFetch({ [COMPBOOK_URL]: () => ({ body: which }) }), "match");
  await flush();
  const segs = (i) => m.sec.byClass("tcb-row")[i].byClass("tcb-sample")[0].byClass("tcb-seg")
    .map((e) => e.textContent);
  assert.deepStrictEqual(segs(2),
    ["2 games, average place 4.5 -", "top 4 rate 50% -", "insufficient sample"]);
  assert.strictEqual(m.sec.byClass("tcb-row")[2].byClass("tcb-sample")[0].textContent,
    "2 games, average place 4.5 - top 4 rate 50% - insufficient sample");
  assert.deepStrictEqual(segs(1), ["6 games, average place 3.2 -", "top 4 rate 83%"]);
  assert.deepStrictEqual(segs(3), ["UNTESTED"]);
  // A changed book repaints row 1's line; row 2's unchanged line keeps its nodes.
  const first = m.sec.byClass("tcb-row")[2].byClass("tcb-seg")[0];
  which = p2;
  m.timers.handlers[0].fn();
  await flush();
  assert.deepStrictEqual(segs(1), ["7 games, average place 3.2 -", "top 4 rate 83%"]);
  assert.strictEqual(m.sec.byClass("tcb-row")[2].byClass("tcb-seg")[0], first);
});

test("mount: every select control is a native button with a name and pressed state", async () => {
  const m = mount(fakeFetch({ [COMPBOOK_URL]: { body: payload() } }), "match");
  await flush();
  const picks = m.sec.byClass("tcb-pick");
  assert.strictEqual(picks.length, 4);
  for (const b of picks) {
    assert.strictEqual(b.tagName, "BUTTON");
    assert.strictEqual(b.type, "button");
    assert.strictEqual(b.getAttribute("aria-pressed"), "false");
    assert.ok(/^Select comp: /.test(b.getAttribute("aria-label")));
    assert.strictEqual(b.textContent, "Select");
  }
});

test("idempotent repaint: unchanged book keeps every node and the focused button", async () => {
  const f = fakeFetch({ [COMPBOOK_URL]: { body: payload() } });
  const m = mount(f, "match");
  await flush();
  const before = m.sec.all();
  const btn = m.sec.byClass("tcb-pick")[2];
  btn.focus();
  assert.strictEqual(m.doc.activeElement, btn);
  // The state tick calls mount again every 2 s with the same phase.
  for (let i = 0; i < 5; i += 1) mountTftCompBook(m.host, m.state, { doc: m.doc });
  // and the 60 s schedule refetches the same book
  m.timers.handlers[0].fn();
  await flush();
  assert.strictEqual(f.calls.length, 2);
  const after = m.sec.all();
  assert.strictEqual(after.length, before.length);
  after.forEach((n, i) => assert.strictEqual(n, before[i], "node " + i + " was replaced"));
  assert.strictEqual(m.doc.activeElement, btn);
});

test("a changed book updates text in place and keeps the focused select node", async () => {
  const p1 = payload();
  const p2 = payload();
  p2.book.version = "ffff000011";
  p2.book.comps[1].sample.games = 7;
  let which = p1;
  const f = fakeFetch({ [COMPBOOK_URL]: () => ({ body: which }) });
  const m = mount(f, "match");
  await flush();
  const btn = m.sec.byClass("tcb-pick")[1];
  btn.focus();
  const rowNode = m.sec.byClass("tcb-row")[1];
  which = p2;
  m.timers.handlers[0].fn();
  await flush();
  assert.strictEqual(m.sec.byClass("tcb-row")[1], rowNode);
  assert.strictEqual(m.sec.byClass("tcb-pick")[1], btn);
  assert.strictEqual(m.doc.activeElement, btn);
  assert.ok(rowNode.byClass("tcb-sample")[0].textContent.startsWith("7 games, average place"));
});

test("selecting posts the choice, refetches, and marks the picked row", async () => {
  let selected = null;
  const f = fakeFetch({
    [COMPBOOK_URL]: () => {
      const p = payload();
      p.book.selected_comp_id = selected;
      return { body: p };
    },
    [COMPBOOK_SELECT_URL]: (init) => {
      selected = JSON.parse(init.body).comp_id;
      return { body: { ok: true, set_id: 18, selected_comp_id: selected, version: "x" } };
    },
  });
  const m = mount(f, "match");
  await flush();
  const btn = m.sec.byClass("tcb-pick")[1];
  btn.focus();
  btn.click();
  await flush();
  const post = f.calls.find((c) => c.url === COMPBOOK_SELECT_URL);
  assert.ok(post, "no select POST");
  assert.strictEqual(post.init.method, "POST");
  assert.strictEqual(post.init.headers["Content-Type"], "application/json");
  assert.deepStrictEqual(JSON.parse(post.init.body), { comp_id: "c-own1", set: 18 });
  const rows = m.sec.byClass("tcb-row");
  // s182 C5 S5: the picked comp (c-own1) now leads the list; the picked node is
  // reused and keeps focus through the move.
  assert.deepStrictEqual(rows.map((r) => r.getAttribute("data-selected")), ["1", "0", "0", "0"]);
  assert.strictEqual(rows[0].dataset.compId, "c-own1");
  assert.strictEqual(btn.textContent, "Selected");
  assert.strictEqual(btn.getAttribute("aria-pressed"), "true");
  assert.strictEqual(m.sec.byClass("tcb-clear")[0].getAttribute("aria-disabled"), "false");
  assert.strictEqual(m.doc.activeElement, btn, "focus must survive a select");
});

test("s182 C5 S5: rows collapse by default, the toggle expands a row, the picked comp is open and leads", async () => {
  let selected = null;
  const f = fakeFetch({
    [COMPBOOK_URL]: () => {
      const p = payload();
      p.book.selected_comp_id = selected;
      return { body: p };
    },
    [COMPBOOK_SELECT_URL]: (init) => {
      selected = JSON.parse(init.body).comp_id;
      return { body: { ok: true, set_id: 18, selected_comp_id: selected, version: "x" } };
    },
  });
  const m = mount(f, "lobby");
  await flush();
  const rows = m.sec.byClass("tcb-row");
  // no pick yet: every row is collapsed (detail hidden, carry snippet shown)
  for (const r of rows) {
    assert.strictEqual(r.getAttribute("data-open"), "0");
    assert.strictEqual(r.byClass("tcb-detail")[0].hidden, true);
    assert.strictEqual(r.byClass("tcb-snip")[0].hidden, false);
    assert.strictEqual(r.byClass("tcb-toggle")[0].getAttribute("aria-expanded"), "false");
  }
  // the player expands one row: its detail opens, the snippet hides, the rest stay collapsed
  rows[2].byClass("tcb-toggle")[0].click();
  await flush();
  const opened = m.sec.byClass("tcb-row").find((r) => r.getAttribute("data-open") === "1");
  assert.ok(opened, "a row opened");
  assert.strictEqual(opened.byClass("tcb-detail")[0].hidden, false);
  assert.strictEqual(opened.byClass("tcb-toggle")[0].getAttribute("aria-expanded"), "true");
  assert.strictEqual(m.sec.byClass("tcb-row").filter((r) => r.getAttribute("data-open") === "1").length, 1);
  // picking a comp: it leads the list AND is open automatically
  m.sec.byClass("tcb-pick").find((b) => b.dataset.compId === "c-own1").click();
  await flush();
  const after = m.sec.byClass("tcb-row");
  assert.strictEqual(after[0].dataset.compId, "c-own1");
  assert.strictEqual(after[0].getAttribute("data-open"), "1");
  assert.strictEqual(after[0].getAttribute("data-selected"), "1");
});

test("S144-U-861: Hide on the picked row hides it, and a hidden pick stays hidden once the pick moves on", async () => {
  let selected = "c-own1";
  const f = fakeFetch({
    [COMPBOOK_URL]: () => {
      const p = payload();
      p.book.selected_comp_id = selected;
      return { body: p };
    },
    [COMPBOOK_SELECT_URL]: (init) => {
      selected = JSON.parse(init.body).comp_id;
      return { body: { ok: true } };
    },
  });
  const m = mount(f, "lobby");
  await flush();
  const rowOf = (id) => m.sec.byClass("tcb-row").find((r) => r.dataset.compId === id);
  const toggleOf = (id) => rowOf(id).byClass("tcb-toggle")[0];
  assert.strictEqual(rowOf("c-own1").getAttribute("data-open"), "1");
  toggleOf("c-own1").click(); // Hide
  await flush();
  assert.strictEqual(rowOf("c-own1").getAttribute("data-selected"), "1");
  assert.strictEqual(rowOf("c-own1").getAttribute("data-open"), "0");
  assert.strictEqual(rowOf("c-own1").byClass("tcb-detail")[0].hidden, true);
  assert.strictEqual(toggleOf("c-own1").textContent, "Details");
  assert.strictEqual(toggleOf("c-own1").getAttribute("aria-expanded"), "false");
  toggleOf("c-own1").click(); // Details
  await flush();
  assert.strictEqual(rowOf("c-own1").getAttribute("data-open"), "1");
  // Details only undid the Hide: the row is not hand-expanded, so it
  // collapses when the pick moves on (as a fresh paint of the new pick)
  m.sec.byClass("tcb-pick").find((b) => b.dataset.compId === "op-coven").click();
  await flush();
  assert.strictEqual(selected, "op-coven");
  assert.strictEqual(rowOf("c-own1").getAttribute("data-open"), "0");
  m.sec.byClass("tcb-pick").find((b) => b.dataset.compId === "c-own1").click();
  await flush();
  assert.strictEqual(rowOf("c-own1").getAttribute("data-open"), "1");
  toggleOf("c-own1").click(); // Hide again, then clear the pick
  await flush();
  m.sec.byClass("tcb-clear")[0].click();
  await flush();
  assert.strictEqual(selected, null);
  assert.strictEqual(rowOf("c-own1").getAttribute("data-open"), "0");
  // picked again later, the comp opens again
  m.sec.byClass("tcb-pick").find((b) => b.dataset.compId === "c-own1").click();
  await flush();
  assert.strictEqual(selected, "c-own1");
  assert.strictEqual(rowOf("c-own1").getAttribute("data-open"), "1");
});

test("clear control and a second press on the selected row clear the selection", async () => {
  let selected = "c-own1";
  const f = fakeFetch({
    [COMPBOOK_URL]: () => {
      const p = payload();
      p.book.selected_comp_id = selected;
      return { body: p };
    },
    [COMPBOOK_SELECT_URL]: (init) => {
      selected = JSON.parse(init.body).comp_id;
      return { body: { ok: true } };
    },
  });
  const m = mount(f, "lobby");
  await flush();
  m.sec.byClass("tcb-clear")[0].click();
  await flush();
  assert.strictEqual(selected, null);
  assert.deepStrictEqual(m.sec.byClass("tcb-row").map((r) => r.getAttribute("data-selected")), ["0", "0", "0", "0"]);
  assert.strictEqual(m.sec.byClass("tcb-clear")[0].getAttribute("aria-disabled"), "true");
  const posts = f.calls.filter((c) => c.url === COMPBOOK_SELECT_URL).length;
  m.sec.byClass("tcb-clear")[0].click(); // disabled: no POST
  await flush();
  assert.strictEqual(f.calls.filter((c) => c.url === COMPBOOK_SELECT_URL).length, posts);
  m.sec.byClass("tcb-pick")[0].click();
  await flush();
  assert.strictEqual(selected, "op-coven");
  m.sec.byClass("tcb-pick")[0].click(); // toggle off
  await flush();
  assert.strictEqual(selected, null);
});

test("a failed select draws a friendly line; the raw error goes to the console only", async () => {
  const warn = console.warn;
  const logged = [];
  console.warn = (...a) => logged.push(a.map(String).join(" "));
  try {
    const f = fakeFetch({
      [COMPBOOK_URL]: { body: payload() },
      [COMPBOOK_SELECT_URL]: { ok: false, status: 400, body: { ok: false, error: "bad_comp_id" } },
    });
    const m = mount(f, "match");
    await flush();
    m.sec.byClass("tcb-pick")[0].click();
    await flush();
    const status = m.sec.byClass("tcb-status")[0];
    assert.strictEqual(status.hidden, false);
    assert.strictEqual(status.textContent, "Could not save the selection");
    const text = renderedStrings(m.sec).join("\n");
    assert.ok(!/bad_comp_id|HTTP 400|Error/.test(text), "raw error leaked to the panel");
    assert.ok(logged.some((l) => /HTTP 400/.test(l)), "raw error not logged");
    assert.strictEqual(m.sec.byClass("tcb-row").length, 4, "list must stay");
  } finally {
    console.warn = warn;
  }
});

// ----- DOM: states ----------------------------------------------------------

test("fetch error with no list: friendly text, raw error to the console only", async () => {
  const warn = console.warn;
  const logged = [];
  console.warn = (...a) => logged.push(a.map(String).join(" "));
  try {
    const m = mount(fakeFetch({ [COMPBOOK_URL]: new Error("ECONNRESET 127.0.0.1:8888") }), "match");
    await flush();
    const empty = m.sec.byClass("tcb-empty")[0];
    assert.strictEqual(empty.hidden, false);
    assert.strictEqual(empty.textContent, "Comp Book unavailable - will retry");
    assert.ok(!renderedStrings(m.sec).join("\n").includes("ECONNRESET"));
    assert.ok(logged.some((l) => l.includes("ECONNRESET")));
  } finally {
    console.warn = warn;
  }
});

test("a later fetch error keeps the last good list and says so", async () => {
  const warn = console.warn;
  console.warn = () => {};
  try {
    let fail = false;
    const f = fakeFetch({ [COMPBOOK_URL]: () => (fail ? new Error("boom") : { body: payload() }) });
    const m = mount(f, "match");
    await flush();
    fail = true;
    m.timers.handlers[0].fn();
    await flush();
    assert.strictEqual(m.sec.byClass("tcb-row").length, 4);
    assert.strictEqual(m.sec.byClass("tcb-status")[0].textContent, "Comp Book update failed - showing the last list");
    fail = false;
    m.timers.handlers[0].fn();
    await flush();
    assert.strictEqual(m.sec.byClass("tcb-status")[0].hidden, true);
  } finally {
    console.warn = warn;
  }
});

test("set_not_ingested, empty and warming draw their text inside the reserved list region", async () => {
  const cases = [
    [{ status: "set_not_ingested", live_set: 19, set_id: null, book: null }, "Set 19 data missing"],
    [{ status: "empty", set_id: 18, book: { version: "v", selected_comp_id: null, comps: [] } }, "No comps yet"],
    [{ status: "warming", set_id: null, book: null }, "Comp Book loading"],
  ];
  for (const [body, want] of cases) {
    const m = mount(fakeFetch({ [COMPBOOK_URL]: { body } }), "match");
    await flush();
    const empty = m.sec.byClass("tcb-empty")[0];
    assert.strictEqual(empty.textContent, want, body.status);
    assert.strictEqual(empty.hidden, false);
    assert.strictEqual(m.sec.byClass("tcb-row").length, 0);
    assert.strictEqual(m.sec.byClass("tcb-status")[0].hidden, true, "no duplicate status line");
    assert.strictEqual(m.sec.byClass("tcb-list").length, 1, "list region stays mounted");
  }
});

// ----- DOM: phases ----------------------------------------------------------

test("match phase: no fit line, no filter chips, even with a fit in the payload", async () => {
  const body = payload({ last_match_fit: { match_id: "1", comp_id: "c-own1", score: 0.62 } });
  const m = mount(fakeFetch({ [COMPBOOK_URL]: { body } }), "match");
  await flush();
  assert.strictEqual(m.sec.byClass("tcb-fit")[0].hidden, true);
  assert.strictEqual(m.sec.byClass("tcb-chips")[0].hidden, true);
  assert.ok(!renderedStrings(m.sec).join("\n").includes("Nearest"));
  assert.ok(!renderedStrings(m.sec).join("\n").includes("fit 0.62"));
});

test("post phase: fit line and chips are shown; chips filter by source", async () => {
  const body = payload({ last_match_fit: { match_id: "1", comp_id: "c-own1", score: 0.62 } });
  const m = mount(fakeFetch({ [COMPBOOK_URL]: { body } }), "post");
  await flush();
  const fit = m.sec.byClass("tcb-fit")[0];
  assert.strictEqual(fit.hidden, false);
  assert.strictEqual(fit.textContent, "Nearest to Hecarim line (fit 0.62)");
  const chips = m.sec.byClass("tcb-chip");
  assert.strictEqual(chips.length, 5);
  assert.deepStrictEqual(chips.map((c) => c.textContent),
    ["All 4", "PINNED 1", "OWN-HISTORY 1", "CLUSTER 1", "UNTESTED 1"]);
  chips[4].focus();
  chips[4].click();
  const rows = m.sec.byClass("tcb-row");
  assert.deepStrictEqual(rows.map((r) => r.hidden), [true, true, true, false]);
  assert.strictEqual(chips[4].getAttribute("aria-pressed"), "true");
  assert.strictEqual(m.doc.activeElement, chips[4]);
  chips[0].click();
  assert.deepStrictEqual(m.sec.byClass("tcb-row").map((r) => r.hidden), [false, false, false, false]);
});

test("a source chip with zero comps does nothing when pressed", async () => {
  const body = payload();
  body.book.comps = body.book.comps.filter((c) => c.origin !== "lobby");
  const m = mount(fakeFetch({ [COMPBOOK_URL]: { body } }), "lobby");
  await flush();
  const chips = m.sec.byClass("tcb-chip");
  assert.strictEqual(chips[3].textContent, "CLUSTER 0");
  assert.strictEqual(chips[3].getAttribute("aria-disabled"), "true");
  chips[3].click();
  assert.deepStrictEqual(m.sec.byClass("tcb-row").map((r) => r.hidden), [false, false, false]);
  assert.strictEqual(chips[0].getAttribute("aria-pressed"), "true");
});

test("S144-U-847: badges and chips carry a title naming the source in words", async () => {
  const body = payload();
  body.book.comps = body.book.comps.filter((c) => c.origin !== "lobby");
  const m = mount(fakeFetch({ [COMPBOOK_URL]: { body } }), "lobby");
  await flush();
  assert.deepStrictEqual(m.sec.byClass("tcb-chip").map((c) => c.getAttribute("title")), [
    "Show every comp", "Show only comps pinned by you",
    "Show only comps from your own games", "No comps from past lobbies",
    "Show only comps from set data, not played yet",
  ]);
  assert.deepStrictEqual(m.sec.byClass("tcb-badge").map((b) => b.getAttribute("title")),
    ["Pinned by you", "From your own games", "From set data, not played yet"]);
  // the visible chip and badge text is unchanged: the code stays the label
  assert.deepStrictEqual(m.sec.byClass("tcb-badge").map((b) => b.textContent),
    ["PINNED", "OWN-HISTORY", "UNTESTED"]);
  // a hover moved the title to data-tt (web/js/main.js initTooltips); the
  // source then turns unknown: the "-" badge keeps neither copy
  const b0 = m.sec.byClass("tcb-badge")[0];
  b0.setAttribute("data-tt", b0.getAttribute("title"));
  b0.removeAttribute("title");
  body.book.comps[0].origin = "bogus";
  body.book.comps[0].source_label = "";
  mountTftCompBook(m.host, { tft_context: { phase: "post" } }, { doc: m.doc });
  await flush();
  const odd = m.sec.byClass("tcb-badge")[0];
  assert.strictEqual(odd.textContent, "-");
  assert.strictEqual(odd.getAttribute("title"), null);
  assert.strictEqual(odd.getAttribute("data-tt"), null);
});

test("S144-U-848: each row speaks its source words to a screen reader and to its buttons", async () => {
  const body = payload();
  body.book.comps = body.book.comps.filter((c) => c.origin !== "lobby");
  const m = mount(fakeFetch({ [COMPBOOK_URL]: { body } }), "lobby");
  await flush();
  const rows = m.sec.byClass("tcb-row");
  assert.strictEqual(rows.length, 3);
  const ids = new Set();
  for (const li of rows) {
    const [badge] = li.byClass("tcb-badge");
    const [sr] = li.byClass("tcb-src-sr");
    assert.ok(sr, "row has no screen-reader source words");
    // the words sit right after the badge, so a reader hears "CLUSTER, From past lobbies"
    const top = badge.parentNode;
    assert.strictEqual(top.children[top.children.indexOf(badge) + 1], sr);
    assert.strictEqual(sr.hidden, false);
    assert.strictEqual(sr.textContent, badge.getAttribute("title"));
    const id = sr.getAttribute("id");
    assert.match(id, /^tcb-src-\d+$/);
    ids.add(id);
    for (const cls of ["tcb-pick", "tcb-toggle"]) {
      assert.strictEqual(li.byClass(cls)[0].getAttribute("aria-describedby"), id, cls);
    }
  }
  assert.strictEqual(ids.size, 3, "source-word ids repeat");
  assert.deepStrictEqual(m.sec.byClass("tcb-src-sr").map((s) => s.textContent),
    ["Pinned by you", "From your own games", "From set data, not played yet"]);
  // a hover strips the badge title (initTooltips); the words a reader hears stay
  const b0 = rows[0].byClass("tcb-badge")[0];
  b0.setAttribute("data-tt", b0.getAttribute("title"));
  b0.removeAttribute("title");
  mountTftCompBook(m.host, { tft_context: { phase: "lobby" } }, { doc: m.doc });
  await flush();
  assert.strictEqual(rows[0].byClass("tcb-src-sr")[0].textContent, "Pinned by you");
  // the source turns unknown: no words, no description, nothing stale
  body.book.comps[0].origin = "bogus";
  body.book.comps[0].source_label = "";
  mountTftCompBook(m.host, { tft_context: { phase: "post" } }, { doc: m.doc });
  await flush();
  const odd = m.sec.byClass("tcb-row").find((li) => li.dataset.compId === body.book.comps[0].comp_id);
  const oddSr = odd.byClass("tcb-src-sr")[0];
  assert.strictEqual(oddSr.textContent, "");
  assert.strictEqual(oddSr.hidden, true);
  for (const cls of ["tcb-pick", "tcb-toggle"]) {
    assert.strictEqual(odd.byClass(cls)[0].getAttribute("aria-describedby"), null, cls);
  }
  // and back: a known source restores both
  body.book.comps[0].origin = "operator";
  body.book.comps[0].source_label = "PINNED";
  mountTftCompBook(m.host, { tft_context: { phase: "lobby" } }, { doc: m.doc });
  await flush();
  assert.strictEqual(oddSr.textContent, "Pinned by you");
  assert.strictEqual(oddSr.hidden, false);
  assert.strictEqual(odd.byClass("tcb-pick")[0].getAttribute("aria-describedby"), oddSr.getAttribute("id"));
});

test("S144-U-850: each row button carries its source words as the app tooltip, never a title", async () => {
  const body = payload();
  body.book.comps = body.book.comps.filter((c) => c.origin !== "lobby");
  const m = mount(fakeFetch({ [COMPBOOK_URL]: { body } }), "lobby");
  await flush();
  const rows = m.sec.byClass("tcb-row");
  assert.strictEqual(rows.length, 3);
  const want = ["Pinned by you", "From your own games", "From set data, not played yet"];
  rows.forEach((li, i) => {
    for (const cls of ["tcb-pick", "tcb-toggle"]) {
      const b = li.byClass(cls)[0];
      assert.strictEqual(b.getAttribute("data-tt"), want[i], cls);
      assert.strictEqual(b.getAttribute("title"), null, cls);
    }
  });
  // the source turns unknown: no tooltip words left behind
  body.book.comps[0].origin = "bogus";
  body.book.comps[0].source_label = "";
  mountTftCompBook(m.host, { tft_context: { phase: "post" } }, { doc: m.doc });
  await flush();
  const odd = m.sec.byClass("tcb-row").find((li) => li.dataset.compId === body.book.comps[0].comp_id);
  for (const cls of ["tcb-pick", "tcb-toggle"]) {
    assert.strictEqual(odd.byClass(cls)[0].getAttribute("data-tt"), null, cls);
  }
  // and back: a known source restores them
  body.book.comps[0].origin = "operator";
  body.book.comps[0].source_label = "PINNED";
  mountTftCompBook(m.host, { tft_context: { phase: "lobby" } }, { doc: m.doc });
  await flush();
  for (const cls of ["tcb-pick", "tcb-toggle"]) {
    assert.strictEqual(odd.byClass(cls)[0].getAttribute("data-tt"), "Pinned by you", cls);
  }
});

test("css: S144-U-848 the source words are visually hidden, out of flow", () => {
  // S144-U-889: the rule's selector list also names .tcb-sr (the computed
  // item words share the box)
  const m = CSS.match(/\.tft-compbook \.tcb-src-sr,\s*\.tft-compbook \.tcb-sr\s*\{([^}]*)\}/);
  assert.ok(m, "no .tcb-src-sr / .tcb-sr rule");
  for (const decl of ["position: absolute", "width: 1px", "height: 1px", "overflow: hidden",
    "clip-path: inset(50%)", "white-space: nowrap"]) {
    assert.ok(m[1].includes(decl), decl);
  }
  assert.ok(!/display\s*:/.test(m[1]), "a display value would beat [hidden]");
});

test("a phase change refetches; the same phase does not", async () => {
  const f = fakeFetch({ [COMPBOOK_URL]: { body: payload() } });
  const m = mount(f, "lobby");
  await flush();
  assert.strictEqual(f.calls.length, 1);
  mountTftCompBook(m.host, { tft_context: { phase: "lobby" } }, { doc: m.doc });
  await flush();
  assert.strictEqual(f.calls.length, 1);
  mountTftCompBook(m.host, { tft_context: { phase: "match" } }, { doc: m.doc });
  await flush();
  assert.strictEqual(f.calls.length, 2);
  assert.strictEqual(m.sec.getAttribute("data-phase"), "match");
});

test("phase defaults to match when the state carries none", async () => {
  const doc = makeDoc();
  const host = doc.createElement("div");
  mountTftCompBook(host, {}, { doc, fetchImpl: fakeFetch({ [COMPBOOK_URL]: { body: payload() } }), timers: fakeTimers() });
  await flush();
  assert.strictEqual(host.children[0].getAttribute("data-phase"), "match");
});

test("mock page fetches the mock URL and applies a select locally", async () => {
  const f = fakeFetch({ [COMPBOOK_MOCK_URL]: { body: payload() } });
  const m = mount(f, "lobby", { mock: true });
  await flush();
  assert.strictEqual(f.calls[0].url, COMPBOOK_MOCK_URL);
  const want = m.sec.byClass("tcb-pick")[2].dataset.compId;
  m.sec.byClass("tcb-pick")[2].click();
  await flush();
  assert.ok(!f.calls.some((c) => c.url === COMPBOOK_SELECT_URL), "mock must not POST");
  // s182 C5 S5: the picked comp leads the list, so it is row 0 after the select.
  assert.strictEqual(m.sec.byClass("tcb-row")[0].dataset.compId, want);
  assert.strictEqual(m.sec.byClass("tcb-row")[0].getAttribute("data-selected"), "1");
  // a refresh keeps the local choice
  m.timers.handlers[0].fn();
  await flush();
  assert.strictEqual(m.sec.byClass("tcb-row")[0].getAttribute("data-selected"), "1");
});

test("unmount stops the schedule and hides the host; a new mount starts clean", async () => {
  const f = fakeFetch({ [COMPBOOK_URL]: { body: payload() } });
  const m = mount(f, "match");
  await flush();
  unmountTftCompBook(m.host);
  assert.strictEqual(m.timers.cleared, 1);
  assert.strictEqual(m.host.hidden, true);
  assert.strictEqual(m.host.children.length, 0);
  m.timers.handlers[0].fn(); // a stray tick after unmount does nothing
  await flush();
  assert.strictEqual(f.calls.length, 1);
  mountTftCompBook(m.host, m.state, { doc: m.doc, fetchImpl: f, timers: m.timers });
  await flush();
  assert.strictEqual(m.host.hidden, false);
  assert.strictEqual(m.host.children[0].byClass("tcb-row").length, 4);
});

test("default timers survive a browser that rejects a detached setInterval", async () => {
  // MEASURED in headless Chromium: window.setInterval throws "Illegal
  // invocation" when called as timers.setInterval(...). Model that here.
  const realSet = globalThis.setInterval;
  const realClear = globalThis.clearInterval;
  const ids = [];
  const strict = (fn) => function guarded(...a) {
    if (this !== undefined && this !== globalThis) throw new TypeError("Illegal invocation");
    return fn(...a);
  };
  globalThis.setInterval = strict((f, ms) => { ids.push(ms); return realSet(() => {}, 1e9); });
  globalThis.clearInterval = strict((id) => { realClear(id); });
  try {
    const doc = makeDoc();
    const host = doc.createElement("div");
    const f = fakeFetch({ [COMPBOOK_URL]: { body: payload() } });
    const ctl = mountTftCompBook(host, {}, { doc, fetchImpl: f });
    await flush();
    assert.ok(ctl && host.children[0].byClass("tcb-row").length === 4);
    assert.deepStrictEqual(ids, [COMPBOOK_REFRESH_MS]);
    unmountTftCompBook(host);
  } finally {
    globalThis.setInterval = realSet;
    globalThis.clearInterval = realClear;
  }
});

test("no schedule tick fetches while the page is hidden", async () => {
  const f = fakeFetch({ [COMPBOOK_URL]: { body: payload() } });
  const m = mount(f, "match");
  await flush();
  m.doc.hidden = true;
  m.timers.handlers[0].fn();
  await flush();
  assert.strictEqual(f.calls.length, 1);
});

// ----- wording, names, ASCII -------------------------------------------------

// Same imperative-verb ban as the overlay card (s182 R1: a static reference
// never tells the player what to do).
const BANNED = /\b(buy|roll|level up|slam|go|force|must|should|now)\b/i;

test("no imperative verb in any rendered string, in any state", async () => {
  const bodies = [
    payload({ last_match_fit: { match_id: "1", comp_id: "c-own1", score: 0.62 } }),
    { status: "set_not_ingested", live_set: 19, book: null },
    { status: "empty", book: { comps: [] } },
    { status: "warming", book: null },
  ];
  for (const phase of ["lobby", "match", "post"]) {
    for (const body of bodies) {
      const m = mount(fakeFetch({ [COMPBOOK_URL]: { body } }), phase);
      await flush();
      for (const s of renderedStrings(m.sec)) assert.ok(!BANNED.test(s), `${phase}: "${s}"`);
    }
  }
  // the failure lines too
  for (const s of ["Could not save the selection", "Comp Book update failed - showing the last list",
    "Comp Book unavailable - will retry"]) assert.ok(!BANNED.test(s), s);
});

test("no rendered string spells the engine name, even when the payload does", async () => {
  const body = payload({ engine: ENGINE_NAME });
  body.book.engine = ENGINE_NAME;
  const m = mount(fakeFetch({ [COMPBOOK_URL]: { body } }), "post");
  await flush();
  const text = renderedStrings(m.sec).join("\n").toLowerCase();
  assert.ok(!text.includes(ENGINE_NAME.toLowerCase()));
  assert.ok(!SRC.toLowerCase().includes(ENGINE_NAME.toLowerCase()), "module spells the engine name");
  assert.ok(!CSS.toLowerCase().includes(ENGINE_NAME.toLowerCase()), "css spells the engine name");
});

test("module, css and this test are 7-bit ASCII with LF endings", () => {
  const own = readFileSync(fileURLToPath(import.meta.url), "utf8");
  for (const [name, text] of [["tft_comps.js", SRC], ["tft_comps.css", CSS], ["tft_comps.test.mjs", own]]) {
    assert.ok(text.length > 200, name);
    // eslint-disable-next-line no-control-regex
    assert.ok(!/[^\x00-\x7f]/.test(text), name + " has a non-ASCII byte");
    assert.ok(!text.includes("\r"), name + " has CR");
  }
});

test("the card carries no data-rc-zone (dashboard surface, not the overlay)", () => {
  assert.ok(!SRC.includes("data-rc-zone"));
  assert.ok(!SRC.includes("rcZone"));
});

// ----- css: tokens, hit target, focus ----------------------------------------

test("css: every var(--x) is defined in the repo's own token files", () => {
  const cssDir = join(HERE, "..", "..", "css");
  const defs = new Set();
  for (const f of ["tokens.css", join("panels", "base.css"), "themes.css", "hextech.css"]) {
    const t = readFileSync(join(cssDir, f), "utf8");
    for (const m of t.matchAll(/^\s*(--[a-z0-9-]+)\s*:/gm)) defs.add(m[1]);
  }
  assert.ok(defs.size > 60, "token enumeration collapsed: " + defs.size);
  const used = [...CSS.matchAll(/var\(\s*(--[a-z0-9-]+)/g)].map((m) => m[1]);
  assert.ok(used.length > 10, "css uses no vars?");
  const undef = [...new Set(used)].filter((v) => !defs.has(v));
  assert.deepStrictEqual(undef, []);
});

test("css: buttons meet the hit floor, show a focus ring, no raw dark literals", () => {
  // One shared rule block carries the floor for every button class (s182 C5
  // adds the per-row expand toggle, tcb-toggle).
  const floor = CSS.match(/((?:\.tft-compbook \.tcb-(?:pick|clear|toggle|chip)[,\s]*)+)\{[^}]*min-height:\s*var\(--hit-min\)/);
  assert.ok(floor, "no hit-floor rule");
  for (const sel of ["tcb-pick", "tcb-clear", "tcb-toggle", "tcb-chip"]) assert.ok(floor[1].includes(sel), sel);
  assert.ok(/:focus-visible/.test(CSS));
  assert.ok(/box-shadow:\s*var\(--focus-ring\)/.test(CSS));
  assert.ok(!/outline:\s*var\(--focus-ring\)/.test(CSS), "--focus-ring is a box-shadow value");
  assert.ok(!/#[0-2][0-9a-fA-F]{5}\b|#[0-2][0-9a-fA-F]{2}\b/.test(CSS), "dark hex literal");
  assert.ok(!/100vh/.test(CSS));
  assert.ok(/data-shell="overlay"/.test(CSS), "overlay shell must hide the dashboard card");
});

// --- s182 C4c: INFERRED tag and the computed-item marker ---------------------------------

function c4cPayload() {
  return payload({
    book: {
      engine: "ZQ9-NOT-THE-ENGINE", set_id: 19, version: "c4c0000001", selected_comp_id: null,
      data_basis: ["riot-patch-notes"],
      comps: [
        comp("op-a", "operator", { inferred: false, data_basis: [] }),
        comp("s-inf", "solver", {
          inferred: true, data_basis: ["riot-patch-notes", "inferred-own-matches"],
          carry: {
            unit_api: "DA_18_Elise", name: "Elise", cost: 2,
            items: ["DA_RabadonsDeathcap", "DA_BlueBuff"],
            item_names: ["Rabadon's Deathcap", "Blue Buff"],
            items_source: "computed", item_sources: ["computed", "computed"], items_basis: "cost",
          },
        }),
        comp("l-borrow", "lobby", {
          carry: {
            unit_api: "DA_18_Elise", name: "Elise", cost: 2,
            items: ["DA_BlueBuff"], item_names: ["Blue Buff"],
            items_source: "trait", item_sources: ["borrowed-recipe"], items_basis: null,
          },
        }),
      ],
    },
  });
}

test("model: inferred comps read inferred + a 'Trait data:' line; plain and old-book comps do not", () => {
  const vm = compBookViewModel(c4cPayload(), "lobby");
  const [plain, inf, borrow] = vm.rows;
  assert.strictEqual(plain.inferred, false);
  assert.strictEqual(plain.basis_text, "");
  assert.strictEqual(inf.inferred, true);
  assert.strictEqual(inf.basis_text, "Trait data: Riot patch notes, inferred from your matches");
  assert.strictEqual(borrow.inferred, false, "a comp with no inferred key (an old book) is plain");
});

test("model: computed items carry the '*' marker and the computed note; borrowed-recipe items stay bare", () => {
  const vm = compBookViewModel(c4cPayload(), "lobby");
  assert.deepStrictEqual(vm.rows[1].items, ["Rabadon's Deathcap*", "Blue Buff*", "-"]);
  assert.ok(vm.rows[1].items_note.startsWith(COMPUTED_MARK), vm.rows[1].items_note);
  assert.deepStrictEqual(vm.rows[2].items, ["Blue Buff", "-", "-"]);
  assert.deepStrictEqual(vm.rows[0].items, ["Rabadon's Deathcap", "Blue Buff", "Jeweled Gauntlet"]);
});

test("mount: the INFERRED tag shows only on inferred rows, and the foot names the trait data source", async () => {
  const m = mount(fakeFetch({ [COMPBOOK_URL]: { body: c4cPayload() } }), "lobby");
  await flush();
  const rows = m.sec.byClass("tcb-row");
  assert.strictEqual(rows.length, 3);
  const tags = rows.map((r) => r.byClass("tcb-inf")[0]);
  assert.deepStrictEqual(tags.map((t) => t.hidden), [true, false, true]);
  assert.strictEqual(tags[1].textContent, INFERRED_TEXT);
  assert.ok(/patch notes/.test(tags[1].getAttribute("title")));
  assert.ok(rows[1].byClass("tcb-foot")[0].textContent.includes("Trait data: Riot patch notes"));
  assert.ok(!rows[0].byClass("tcb-foot")[0].textContent.includes("Trait data"));
  // the sample line is still its own node (S5 tests read it)
  assert.strictEqual(rows[1].byClass("tcb-sample")[0].textContent, "UNTESTED");
  const items = rows[1].byClass("tcb-v").map((e) => e.textContent).find((t) => t.includes("Blue Buff"));
  // S144-U-889: textContent also holds the clipped " computed" words
  assert.ok(items.includes("Rabadon's Deathcap* computed, Blue Buff* computed, -"), items);
  assert.ok(items.includes("computed from component data"), items);
});

// S144-U-889: the eye's text of a value - text outside .tcb-sr and [hidden].
function eyeText(el) {
  if (el.hidden || String(el.className || "").split(/\s+/).includes("tcb-sr")) return "";
  if (!el.children || !el.children.length) return el.textContent;
  return el.children.map(eyeText).join("");
}

test("mount: S144-U-889 a computed item's star is aria-hidden and the item says 'computed'; observed items are bare", async () => {
  const m = mount(fakeFetch({ [COMPBOOK_URL]: { body: c4cPayload() } }), "lobby");
  await flush();
  const rows = m.sec.byClass("tcb-row");
  const value = (row) => row.byClass("tcb-carry")[0].byClass("tcb-v")[1];
  // the eye reads exactly what it read before
  assert.strictEqual(eyeText(value(rows[1])),
    "Rabadon's Deathcap*, Blue Buff*, - (* computed from component data, not seen yet)");
  const marks = value(rows[1]).byClass("tcb-item-mark");
  const words = value(rows[1]).byClass("tcb-item-words");
  assert.deepStrictEqual(marks.map((e) => [e.textContent, e.getAttribute("aria-hidden"), e.hidden]),
    [["*", "true", false], ["*", "true", false], ["", "true", true]]);
  assert.deepStrictEqual(words.map((e) => [e.textContent, e.hidden]),
    [[" " + COMPUTED_ITEM_WORD, false], [" " + COMPUTED_ITEM_WORD, false], ["", true]]);
  const noteMark = value(rows[1]).byClass("tcb-items-note-mark")[0];
  assert.deepStrictEqual([noteMark.textContent, noteMark.getAttribute("aria-hidden"), noteMark.hidden],
    [COMPUTED_MARK, "true", false]);
  // an observed / borrowed-recipe row: no star, no words, text as before
  for (const i of [0, 2]) {
    const v = value(rows[i]);
    assert.ok(v.byClass("tcb-item-mark").every((e) => e.hidden && e.textContent === ""), i);
    assert.ok(v.byClass("tcb-item-words").every((e) => e.hidden && e.textContent === ""), i);
    assert.strictEqual(v.textContent, eyeText(v), i);
    assert.ok(!v.textContent.includes(COMPUTED_MARK), v.textContent);
  }
  assert.strictEqual(COMPUTED_ITEM_WORD, "computed");
});

// S144-U-891: the S144-U-889 slots are painted in place, so ONE row node must
// lose every star, "computed" word and note key when the same comp's carry
// turns observed on a refresh, and gain them back when it turns computed.
// The S144-U-889 test reads each state on a fresh row only.
test("mount: S144-U-891 one row repaints computed -> observed -> computed in place, stars and words follow", async () => {
  const computed = c4cPayload();
  const observed = c4cPayload();
  observed.book.version = "c4c0000002";
  observed.book.comps[1].carry = {
    unit_api: "DA_18_Elise", name: "Elise", cost: 2,
    items: ["DA_RabadonsDeathcap", "DA_BlueBuff", "DA_JeweledGauntlet"],
    item_names: ["Rabadon's Deathcap", "Blue Buff", "Jeweled Gauntlet"],
    items_source: "unit", item_sources: ["observed", "observed", "observed"], items_basis: null,
  };
  let which = computed;
  const f = fakeFetch({ [COMPBOOK_URL]: () => ({ body: which }) });
  const m = mount(f, "lobby");
  await flush();
  const rowNode = m.sec.byClass("tcb-row")[1];
  const value = () => rowNode.byClass("tcb-carry")[0].byClass("tcb-v")[1];
  const nodes = () => value().all();
  const before = nodes();
  const calcText = "Rabadon's Deathcap*, Blue Buff*, - (* computed from component data, not seen yet)";
  assert.strictEqual(eyeText(value()), calcText);
  assert.strictEqual(value().byClass("tcb-item-mark").filter((e) => !e.hidden).length, 2);

  which = observed;
  m.timers.handlers[0].fn();
  await flush();
  assert.strictEqual(f.calls.length, 2, "the refresh read the second book");
  assert.strictEqual(m.sec.byClass("tcb-row")[1], rowNode, "the row node is kept");
  const mid = nodes();
  assert.strictEqual(mid.length, before.length, "no item node was added or dropped");
  mid.forEach((n, i) => assert.strictEqual(n, before[i], "item node " + i + " was replaced"));
  const seenText = "Rabadon's Deathcap, Blue Buff, Jeweled Gauntlet (most seen on this carry)";
  assert.strictEqual(eyeText(value()), seenText);
  // nothing clipped or hidden is left holding a star or a word
  assert.strictEqual(value().textContent, seenText);
  assert.ok(value().byClass("tcb-item-mark").every((e) => e.hidden && e.textContent === ""));
  assert.ok(value().byClass("tcb-item-words").every((e) => e.hidden && e.textContent === ""));
  const noteMark = value().byClass("tcb-items-note-mark")[0];
  assert.deepStrictEqual([noteMark.textContent, noteMark.hidden], ["", true]);

  which = computed;
  m.timers.handlers[0].fn();
  await flush();
  assert.strictEqual(m.sec.byClass("tcb-row")[1], rowNode);
  nodes().forEach((n, i) => assert.strictEqual(n, before[i], "item node " + i + " was replaced"));
  assert.strictEqual(eyeText(value()), calcText);
  assert.deepStrictEqual(value().byClass("tcb-item-words").map((e) => [e.textContent, e.hidden]),
    [[" " + COMPUTED_ITEM_WORD, false], [" " + COMPUTED_ITEM_WORD, false], ["", true]]);
  assert.deepStrictEqual([noteMark.textContent, noteMark.hidden], [COMPUTED_MARK, false]);
});

test("css: the INFERRED tag is styled and is not colour alone (the word carries it)", () => {
  assert.ok(/\.tft-compbook \.tcb-inf\s*\{/.test(CSS));
  assert.ok(/\.tft-compbook \.tcb-sub\s*\{/.test(CSS));
  assert.ok(/^[\x00-\x7f]*$/.test(INFERRED_TEXT + COMPUTED_MARK));
});

// --- s189 S3: keyboard row navigation, focus across the refresh, no reflow ---

// Dispatch a keydown at the focused node and bubble it up the shim tree.
function press(doc, key) {
  const target = doc.activeElement;
  const ev = {
    key, target, defaultPrevented: false,
    preventDefault() { this.defaultPrevented = true; },
  };
  for (let n = target; n; n = n.parentNode) {
    for (const fn of (n._listeners && n._listeners.keydown) || []) fn(ev);
  }
  return ev;
}

const tabStops = (sec, cls) => sec.byClass(cls).map((b) => b.getAttribute("tabindex"));

// Identity check WITHOUT assert.strictEqual: its failure diff walks the shim's
// circular node graph (ownerDocument / parentNode) and runs node out of heap.
function focused(doc, el, msg) {
  const a = doc.activeElement;
  const name = (n) => (n ? n.className + "[" + (n.dataset.compId || n.dataset.toggleId || "") + "]" : "null");
  assert.ok(a === el, (msg ? msg + ": " : "") + "focus is on " + name(a) + ", want " + name(el));
}

test("s189 S3: rows use a roving tabindex - one row's controls are in the tab order", async () => {
  const m = mount(fakeFetch({ [COMPBOOK_URL]: { body: payload() } }), "match");
  await flush();
  assert.deepStrictEqual(tabStops(m.sec, "tcb-pick"), ["0", "-1", "-1", "-1"]);
  assert.deepStrictEqual(tabStops(m.sec, "tcb-toggle"), ["0", "-1", "-1", "-1"]);
  for (const b of m.sec.byClass("tcb-pick")) {
    assert.strictEqual(b.getAttribute("aria-keyshortcuts"), "ArrowUp ArrowDown Home End");
  }
  const list = m.sec.byClass("tcb-list")[0];
  assert.ok(/arrow keys/i.test(list.getAttribute("aria-description") || ""), "list names the keys");
});

test("s189 S3: ArrowDown / ArrowUp / Home / End move focus between row pick buttons", async () => {
  const m = mount(fakeFetch({ [COMPBOOK_URL]: { body: payload() } }), "match");
  await flush();
  const picks = m.sec.byClass("tcb-pick");
  picks[0].focus();
  let ev = press(m.doc, "ArrowDown");
  focused(m.doc, picks[1]);
  assert.strictEqual(ev.defaultPrevented, true, "the page must not scroll on an arrow");
  assert.deepStrictEqual(tabStops(m.sec, "tcb-pick"), ["-1", "0", "-1", "-1"]);
  press(m.doc, "End");
  focused(m.doc, picks[3]);
  press(m.doc, "ArrowDown"); // the last row stays put (no wrap)
  focused(m.doc, picks[3]);
  press(m.doc, "ArrowUp");
  focused(m.doc, picks[2]);
  press(m.doc, "Home");
  focused(m.doc, picks[0]);
  press(m.doc, "ArrowUp"); // the first row stays put
  focused(m.doc, picks[0]);
  assert.deepStrictEqual(tabStops(m.sec, "tcb-pick"), ["0", "-1", "-1", "-1"]);
  ev = press(m.doc, "a");
  assert.strictEqual(ev.defaultPrevented, false, "other keys pass through");
});

test("s189 S3: from a Details toggle the arrows keep to the toggle column", async () => {
  const m = mount(fakeFetch({ [COMPBOOK_URL]: { body: payload() } }), "match");
  await flush();
  const toggles = m.sec.byClass("tcb-toggle");
  toggles[1].focus();
  press(m.doc, "ArrowDown");
  focused(m.doc, toggles[2]);
  assert.deepStrictEqual(tabStops(m.sec, "tcb-toggle"), ["-1", "-1", "0", "-1"]);
  assert.deepStrictEqual(tabStops(m.sec, "tcb-pick"), ["-1", "-1", "0", "-1"]);
});

test("s189 S3: rows hidden by a source filter are skipped by the arrows", async () => {
  const body = payload();
  body.book.comps.push(comp("s-second", "solver", { label: "Second untested" }));
  const m = mount(fakeFetch({ [COMPBOOK_URL]: { body } }), "post");
  await flush();
  const chip = m.sec.byClass("tcb-chip").find((c) => c.dataset.filter === "UNTESTED");
  chip.click();
  const picks = m.sec.byClass("tcb-pick");
  assert.deepStrictEqual(m.sec.byClass("tcb-row").map((r) => r.hidden), [true, true, true, false, false]);
  // the roving stop moved onto the first visible row
  assert.deepStrictEqual(tabStops(m.sec, "tcb-pick"), ["-1", "-1", "-1", "0", "-1"]);
  picks[3].focus();
  press(m.doc, "Home");
  focused(m.doc, picks[3]);
  press(m.doc, "End");
  focused(m.doc, picks[4]);
});

test("s189 S3: keyboard focus and the roving stop survive the 60 s refresh", async () => {
  const f = fakeFetch({ [COMPBOOK_URL]: () => ({ body: payload() }) });
  const m = mount(f, "match");
  await flush();
  const picks = m.sec.byClass("tcb-pick");
  picks[0].focus();
  press(m.doc, "ArrowDown");
  press(m.doc, "ArrowDown");
  focused(m.doc, picks[2]);
  m.timers.handlers[0].fn(); // the 60 s schedule, same book
  await flush();
  focused(m.doc, picks[2]);
  assert.deepStrictEqual(tabStops(m.sec, "tcb-pick"), ["-1", "-1", "0", "-1"]);
});

test("s189 S3: a refresh that drops the focused comp moves focus to its neighbour, never to body", async () => {
  let body = payload();
  const f = fakeFetch({ [COMPBOOK_URL]: () => ({ body }) });
  const m = mount(f, "match");
  await flush();
  const picks = m.sec.byClass("tcb-pick");
  picks[1].focus(); // c-own1
  body = payload();
  body.book.comps = body.book.comps.filter((c) => c.comp_id !== "c-own1");
  m.timers.handlers[0].fn();
  await flush();
  const now = m.sec.byClass("tcb-pick");
  assert.strictEqual(now.length, 3);
  assert.ok(m.doc.activeElement, "focus fell out of the card");
  focused(m.doc, now[1], "focus lands on the row that took its place");
  assert.deepStrictEqual(tabStops(m.sec, "tcb-pick"), ["-1", "0", "-1"]);
});

test("s189 S3: a refresh that re-orders rows (selection made elsewhere) keeps the focused node", async () => {
  let body = payload();
  const f = fakeFetch({ [COMPBOOK_URL]: () => ({ body }) });
  const m = mount(f, "match");
  await flush();
  const target = m.sec.byClass("tcb-pick")[2]; // l-1a2b3c4d5e
  target.focus();
  body = payload();
  body.book.selected_comp_id = "s-9f8e7d6c5b"; // moves to the lead, shifts the rest
  m.timers.handlers[0].fn();
  await flush();
  focused(m.doc, target);
  const ids = m.sec.byClass("tcb-row").map((r) => r.dataset.compId);
  assert.strictEqual(ids[0], "s-9f8e7d6c5b");
  assert.strictEqual(target.getAttribute("tabindex"), "0");
});

test("s189 S3: empty, loading and error keep one shell - the status slot stays reserved", async () => {
  const warn = console.warn;
  console.warn = () => {};
  const release = [];
  try {
    const cases = [
      ["loading", null],
      ["error", new Error("boom")],
      ["empty", { body: { status: "empty", set_id: 18, book: { version: "v", selected_comp_id: null, comps: [] } } }],
      ["missing", { body: { status: "set_not_ingested", live_set: 19, set_id: null, book: null } }],
    ];
    const shapes = {};
    for (const [name, route] of cases) {
      // loading: a reply that is still in flight when the shell is read
      const routes = route === null
        ? { [COMPBOOK_URL]: () => new Promise((resolve) => { release.push(() => resolve({ body: payload() })); }) }
        : { [COMPBOOK_URL]: route };
      const m = mount(fakeFetch(routes), "match");
      await flush();
      // in flow: every shell child the CSS keeps a box for
      shapes[name] = m.sec.children.map((c) => {
        const cls = c.className;
        const reserved = cls === "tcb-status"; // [hidden] keeps its box (css below)
        return cls + ":" + (c.hidden && !reserved ? "out" : "in");
      }).join(" ");
      assert.strictEqual(m.sec.byClass("tcb-empty")[0].hidden, false, name);
      assert.strictEqual(m.sec.byClass("tcb-row").length, 0, name);
    }
    const want = shapes.loading;
    for (const k of Object.keys(shapes)) assert.strictEqual(shapes[k], want, k);
  } finally {
    console.warn = warn;
    for (const r of release) r();
  }
  // The css half: the status line keeps its one-line box while hidden, so a
  // notice landing (a failed refresh over a good list) never pushes the list.
  const hiddenGroup = CSS.match(/((?:\.tft-compbook \.tcb-[a-z]+\[hidden\][,\s]*)+)\{\s*display:\s*none/);
  assert.ok(hiddenGroup, "no [hidden] group");
  assert.ok(!hiddenGroup[1].includes("tcb-status"), "a hidden status line must keep its box");
  const rule = CSS.match(/\.tft-compbook \.tcb-status\[hidden\]\s*\{([^}]*)\}/);
  assert.ok(rule, "no reserved-status rule");
  assert.ok(/visibility:\s*hidden/.test(rule[1]), rule[1]);
  const base = CSS.match(/\.tft-compbook \.tcb-status\s*\{([^}]*)\}/);
  assert.ok(base && /min-height:/.test(base[1]), "the status slot needs a fixed min-height");
  assert.ok(/\.tft-compbook \.tcb-empty\s*\{[^}]*min-height:\s*168px/.test(CSS), "list region floor");
});

test("s189 S3: a collapsed row gives its label its own line (no mid-word wrap beside the buttons)", () => {
  const rule = CSS.match(/@container[^{]*\{([\s\S]*?)\n\}/);
  assert.ok(rule, "no container rule for the narrow row head");
  assert.ok(/"label\s+label\s+label"/.test(rule[1]), rule[1]);
  assert.ok(/\.tft-compbook \.tcb-row\s*\{[^}]*container-type:\s*inline-size/.test(CSS));
});

// S144-U-844: the head meta names the count in a word that agrees with it
// ("1 comp", as the overlay twin's "Comp Book - 1 comp") and the set as the
// game and the Post Game Review name it ("Set 19", never "set 19"); an empty
// book with a known set reads "Set 18", never "- - Set 18". The missing-set
// notice names the set once: "Set 19 data missing", never "Set data missing
// for this set (set 19)"; with no live set it keeps the overlay twin's words.
test("S144-U-844: head meta and missing-set notice read as words", () => {
  const one = payload();
  one.book.comps = one.book.comps.slice(0, 1);
  assert.strictEqual(compBookViewModel(payload(), "match").meta_text, "4 comps - Set 18");
  assert.strictEqual(compBookViewModel(one, "match").meta_text, "1 comp - Set 18");
  assert.strictEqual(compBookViewModel(payload({ set_id: null }), "match").meta_text, "4 comps");
  const empty = payload({ status: "empty" });
  empty.book.comps = [];
  assert.strictEqual(compBookViewModel(empty, "match").meta_text, "Set 18");
  assert.strictEqual(compBookViewModel(null, "match").meta_text, "-");
  assert.strictEqual(compBookViewModel({ status: "set_not_ingested", live_set: 19, set_id: null, book: null }, "match").meta_text, "-");
  assert.strictEqual(compBookViewModel({ status: "set_not_ingested", live_set: 19, book: null }, "match").status_text, "Set 19 data missing");
  assert.strictEqual(compBookViewModel({ status: "set_not_ingested", live_set: null, book: null }, "match").status_text, "Set data missing for this set");
  for (const vm of [compBookViewModel(payload(), "match"), compBookViewModel(one, "lobby"), compBookViewModel(empty, "post")]) {
    assert.ok(!/\bset \d/.test(vm.meta_text), vm.meta_text);
    assert.ok(!/\b1 comps\b/.test(vm.meta_text), vm.meta_text);
    assert.ok(!/^- -/.test(vm.meta_text), vm.meta_text);
  }
});

test("S144-U-844: the painted head reads 1 comp - Set 18 for a one-comp book", async () => {
  const body = payload();
  body.book.comps = body.book.comps.slice(0, 1);
  const m = mount(fakeFetch({ [COMPBOOK_URL]: { body } }), "match");
  await flush();
  assert.strictEqual(m.sec.byClass("tcb-meta")[0].textContent, "1 comp - Set 18");
});

// S144-U-862: the read after a pick never trusts a book fetch that was already
// on the wire when the POST landed. The 60 s refresh (or a phase change) can
// start a GET just before the pick; the post-pick refresh used to JOIN that
// in-flight GET, whose reply was read before the server stored the pick, so
// the card snapped back to the old pick (Selected on the wrong row, Clear
// selection disabled) until the next 60 s refresh.
test("S144-U-862: a pick that lands while a refresh is in flight reads a fresh book, not the stale one", async () => {
  let selected = null;
  const held = [];
  const f = fakeFetch({
    [COMPBOOK_URL]: () => {
      // the server reads its state when the request arrives
      const p = payload();
      p.book.selected_comp_id = selected;
      if (held.length === 0 && f.holdNext) {
        f.holdNext = false;
        return new Promise((resolve) => held.push(() => resolve({ body: p })));
      }
      return { body: p };
    },
    [COMPBOOK_SELECT_URL]: (init) => {
      selected = JSON.parse(init.body).comp_id;
      return { body: { ok: true, set_id: 18, selected_comp_id: selected, version: "x" } };
    },
  });
  const m = mount(f, "match");
  await flush();
  const rowOf = (id) => m.sec.byClass("tcb-row").find((r) => r.dataset.compId === id);
  assert.strictEqual(rowOf("c-own1").getAttribute("data-selected"), "0");
  // the 60 s refresh starts a GET that the server answers with the pre-pick book
  f.holdNext = true;
  m.timers.handlers[0].fn();
  await flush();
  assert.strictEqual(held.length, 1, "the refresh GET is on the wire");
  const getsBefore = f.calls.filter((c) => c.url === COMPBOOK_URL).length;
  rowOf("c-own1").byClass("tcb-pick")[0].click();
  await flush();
  assert.ok(f.calls.some((c) => c.url === COMPBOOK_SELECT_URL), "no select POST");
  held[0](); // the stale reply (read before the POST) lands now
  await flush();
  const getsAfter = f.calls.filter((c) => c.url === COMPBOOK_URL).length;
  assert.ok(getsAfter > getsBefore, "the post-pick read must be a fresh GET, not the in-flight one");
  assert.strictEqual(rowOf("c-own1").getAttribute("data-selected"), "1", "the picked row must read Selected");
  assert.strictEqual(rowOf("c-own1").byClass("tcb-pick")[0].textContent, "Selected");
  assert.strictEqual(m.sec.byClass("tcb-clear")[0].getAttribute("aria-disabled"), "false");
  assert.strictEqual(m.sec.getAttribute("aria-busy"), "false");
  assert.notStrictEqual(m.sec.byClass("tcb-status")[0].textContent, "Could not save the selection");
});

test("S144-U-862: after a pick has landed, two refreshes in a row still share one book read", async () => {
  let selected = null;
  const held = [];
  const f = fakeFetch({
    [COMPBOOK_URL]: () => {
      const p = payload();
      p.book.selected_comp_id = selected;
      if (f.holdNext) {
        f.holdNext = false;
        return new Promise((resolve) => held.push(() => resolve({ body: p })));
      }
      return { body: p };
    },
    [COMPBOOK_SELECT_URL]: (init) => {
      selected = JSON.parse(init.body).comp_id;
      return { body: { ok: true, set_id: 18, selected_comp_id: selected, version: "x" } };
    },
  });
  const m = mount(f, "match");
  await flush();
  m.sec.byClass("tcb-row").find((r) => r.dataset.compId === "c-own1").byClass("tcb-pick")[0].click();
  await flush();
  const gets = () => f.calls.filter((c) => c.url === COMPBOOK_URL).length;
  const before = gets();
  f.holdNext = true;
  m.timers.handlers[0].fn();
  m.timers.handlers[0].fn();
  await flush();
  assert.strictEqual(held.length, 1);
  assert.strictEqual(gets(), before + 1, "a read started after the pick is shared, not repeated");
  held[0]();
  await flush();
  assert.strictEqual(gets(), before + 1);
  assert.strictEqual(m.sec.byClass("tcb-row")[0].getAttribute("data-selected"), "1");
});
