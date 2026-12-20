// web/js/lib/overlay_tft_comps.test.mjs
//
// s182 S4: the in-game TFT Comp Book card (web/js/lib/overlay_tft_comps.js), run
// with `node --test` (tests/test_web_lib_node_suite.py globs this directory).
//
// Fixture: web/data/ui_mock/tft_compbook.json, the route response of
// GET /api/tft/engine/compbook as slice S3 serves it (pinned by
// tests/test_tft_compbook_mock_contract_s182.py), built from the operator's own
// Set 19 boards. Zero-dep posture (like overlay_idle.test.mjs): a hand-rolled DOM
// stub, and every network / clock / mode input of the module is injected.
//
// What this pins (rulings R1, R4, section 3.4):
//   - the pure model strings for a selected comp, no pick, and every status;
//   - "-" padding, the four source labels, UNTESTED never carrying a number;
//   - PASSIVE DOM carries no [data-rc-zone]; ACTIVE rows and the clear control do;
//   - R1: the card never reads game state (no fit, highlight, contest, reorder);
//   - no imperative word and no engine name in any rendered string;
//   - R4: the fetch schedule, and a repaint that leaves the focused row's node
//     identical (memory reference_innerhtml_repaint_destroys_focus).

import test from "node:test";
import assert from "node:assert";
import fs from "node:fs";
import path from "node:path";
import url from "node:url";

const HERE = path.dirname(url.fileURLToPath(import.meta.url));
const ROOT = path.join(HERE, "..", "..", "..");
const MOCK_FILE = path.join(ROOT, "web", "data", "ui_mock", "tft_compbook.json");
const MODULE_FILE = path.join(HERE, "overlay_tft_comps.js");
const readMock = () => JSON.parse(fs.readFileSync(MOCK_FILE, "utf8"));

// The engine's display name is spelled in exactly one tracked code file
// (tests/test_tft_engine_guards.py guard 1), so this file builds it from parts.
const ENGINE = ["Au", "gur"].join("");

// --- mini DOM -------------------------------------------------------------------

class El {
  constructor(tag, doc) {
    this.tagName = String(tag).toUpperCase();
    this.ownerDocument = doc;
    this.children = [];
    this.parentNode = null;
    this._attrs = new Map();
    this._classes = new Set();
    this._text = "";
    this._listeners = {};
    this.hidden = false;
    this.id = "";
    this.scrollTop = 0;
    const self = this;
    this.classList = {
      add: (...cs) => cs.forEach((c) => self._classes.add(c)),
      remove: (...cs) => cs.forEach((c) => self._classes.delete(c)),
      contains: (c) => self._classes.has(c),
      toggle: (c, on) => {
        const want = on === undefined ? !self._classes.has(c) : !!on;
        if (want) self._classes.add(c);
        else self._classes.delete(c);
        return want;
      },
    };
  }
  get className() { return [...this._classes].join(" "); }
  set className(v) { this._classes = new Set(String(v).split(/\s+/).filter(Boolean)); }
  get textContent() { return this._text + this.children.map((c) => c.textContent).join(""); }
  set textContent(v) {
    for (const c of this.children) c.parentNode = null;
    this.children = [];
    this._text = String(v);
  }
  get type() { return this._attrs.get("type") || ""; }
  set type(v) { this._attrs.set("type", String(v)); }
  appendChild(ch) {
    if (ch.parentNode) ch.parentNode.removeChild(ch);
    ch.parentNode = this;
    this.children.push(ch);
    this.ownerDocument._mutations += 1;
    return ch;
  }
  insertBefore(ch, ref) {
    if (ch.parentNode) ch.parentNode.removeChild(ch);
    ch.parentNode = this;
    const i = ref ? this.children.indexOf(ref) : -1;
    if (i < 0) this.children.push(ch);
    else this.children.splice(i, 0, ch);
    this.ownerDocument._mutations += 1;
    return ch;
  }
  removeChild(ch) {
    const i = this.children.indexOf(ch);
    if (i >= 0) this.children.splice(i, 1);
    ch.parentNode = null;
    this.ownerDocument._mutations += 1;
    return ch;
  }
  setAttribute(name, val) {
    if (name === "id") this.id = String(val);
    else if (name === "class") this.className = val;
    else this._attrs.set(name, String(val));
  }
  getAttribute(name) {
    if (name === "id") return this.id || null;
    if (name === "class") return this.className;
    return this._attrs.has(name) ? this._attrs.get(name) : null;
  }
  hasAttribute(name) { return this.getAttribute(name) !== null; }
  removeAttribute(name) { this._attrs.delete(name); }
  addEventListener(type, fn) { (this._listeners[type] || (this._listeners[type] = [])).push(fn); }
  click() { for (const fn of this._listeners.click || []) fn({ target: this, preventDefault() {} }); }
  focus() { this.ownerDocument.activeElement = this; }
  contains(n) { return n === this || this._all().includes(n); }
  _all(out = []) {
    for (const c of this.children) { out.push(c); c._all(out); }
    return out;
  }
  _matches(sel) {
    const m = /^([a-z0-9]+)?((?:\.[\w-]+)*)((?:\[[\w-]+(?:="[^"]*")?\])*)$/i.exec(sel);
    if (!m) throw new Error("mini DOM: unsupported selector " + sel);
    if (m[1] && this.tagName !== m[1].toUpperCase()) return false;
    for (const c of m[2].split(".").filter(Boolean)) if (!this._classes.has(c)) return false;
    for (const a of m[3].match(/\[[^\]]+\]/g) || []) {
      const [, k, v] = /^\[([\w-]+)(?:="([^"]*)")?\]$/.exec(a);
      const got = this.getAttribute(k);
      if (got === null || (v !== undefined && got !== v)) return false;
    }
    return true;
  }
  querySelectorAll(sel) {
    return this._all().filter((e) => sel.split(",").some((s) => e._matches(s.trim())));
  }
  querySelector(sel) { return this.querySelectorAll(sel)[0] || null; }
}

function makeDoc() {
  const doc = { _mutations: 0 };
  const root = new El("html", doc);
  const body = new El("body", doc);
  root.appendChild(body);
  Object.assign(doc, {
    documentElement: root,
    body,
    activeElement: body,
    createElement: (tag) => new El(tag, doc),
  });
  return doc;
}

// --- a controlled fetch -------------------------------------------------------------

function makeFetch(handler) {
  const calls = [];
  const fn = async (u, init) => {
    calls.push({ url: u, init: init || null });
    const r = await handler(u, init || {}, calls.length);
    return {
      ok: r.ok !== false,
      status: r.status || 200,
      json: async () => {
        if (r.throwJson) throw new Error("bad json");
        return r.body;
      },
    };
  };
  fn.calls = calls;
  return fn;
}

const flush = () => new Promise((r) => setImmediate(r));

const mod = await import(url.pathToFileURL(MODULE_FILE).href);
const {
  compCardModel, finalDropOrder, createCompsController, registerTftCompsPanel,
  COMPBOOK_URL, COMPBOOK_MOCK_URL, COMPBOOK_SELECT_URL, COMPBOOK_REFRESH_MS,
  INFERRED_TEXT, COMPUTED_MARK, COMPUTED_NOTE, COMPUTED_WORDS, COMPUTED_ITEM_WORD,
} = mod;
const layout = await import(url.pathToFileURL(path.join(HERE, "overlay_layout.js")).href);
const tftMod = await import(url.pathToFileURL(path.join(HERE, "overlay_tft.js")).href);

// Imperative words banned from every rendered string (B4 / R1: a static reference,
// never an instruction). Whole words, case-insensitive.
const IMPERATIVE = /\b(buy|roll|level up|slam|go|force|must|should|now)\b/i;

function allStrings(node, out = []) {
  if (typeof node === "string") out.push(node);
  else if (Array.isArray(node)) node.forEach((n) => allStrings(n, out));
  else if (node && typeof node === "object") Object.values(node).forEach((n) => allStrings(n, out));
  return out;
}

function withSelected(payload, id) {
  const p = structuredClone(payload);
  p.book.selected_comp_id = id;
  return p;
}

function bigBook(n) {
  const p = readMock();
  const base = p.book.comps;
  const comps = [];
  for (let i = 0; i < n; i += 1) {
    const c = structuredClone(base[i % base.length]);
    c.comp_id = `s-${String(i).padStart(10, "0")}`;
    comps.push(c);
  }
  p.book.comps = comps;
  p.book.selected_comp_id = null;
  return p;
}

// --- constants + registration -----------------------------------------------------------

test("constants carry the contract URLs and the 60 s refresh", () => {
  assert.strictEqual(COMPBOOK_URL, "/api/tft/engine/compbook");
  assert.strictEqual(COMPBOOK_MOCK_URL, "/data/ui_mock/tft_compbook.json");
  assert.strictEqual(COMPBOOK_SELECT_URL, "/api/tft/engine/compbook/select");
  assert.strictEqual(COMPBOOK_REFRESH_MS, 60000);
});

test("registerTftCompsPanel joins the reserved planner slot, keyed to the active hotkey", () => {
  assert.strictEqual(registerTftCompsPanel(), true);
  const slot = tftMod.TFT_PLANNER_SLOT;
  const entry = layout._internals._registry().find((w) => w.id === slot.id);
  assert.ok(entry, "the slot id is in the widget registry");
  assert.strictEqual(entry.game, "tft");
  assert.strictEqual(entry.sel, "#" + slot.mountId);
  assert.deepStrictEqual([entry.x, entry.y, entry.w], [slot.x, slot.y, slot.w]);
  assert.strictEqual(entry.hotkey, "active");
  assert.strictEqual(entry.label, "Comp Book");
});

test("the registered panel throws the hide signal while it has nothing to show, then paints", async () => {
  const doc = makeDoc();
  const body = doc.createElement("div");
  doc.body.appendChild(body);
  const prevDoc = globalThis.document;
  const prevFetch = globalThis.fetch;
  globalThis.document = doc;
  globalThis.fetch = async () => ({ ok: true, status: 200, json: async () => readMock() });
  try {
    assert.strictEqual(registerTftCompsPanel(), true);
    const panel = tftMod._internals._extraPanels.get(tftMod.TFT_PLANNER_SLOT.id);
    assert.ok(panel, "the slot panel is registered");
    assert.throws(() => panel.render(body, {}, { mode_key: "tft" }), /idle/, "first tick: no book yet, passive");
    await flush();
    assert.doesNotThrow(() => panel.render(body, {}, { mode_key: "tft" }));
    assert.ok(body.textContent.includes("Ahri line (own games)"));
  } finally {
    globalThis.document = prevDoc;
    globalThis.fetch = prevFetch;
  }
});

// --- pure model -------------------------------------------------------------------------

test("model: the selected comp reads label, badge, sample, carry, items, stages, traits", () => {
  const m = compCardModel(readMock(), { active: false });
  assert.strictEqual(m.visible, true);
  assert.strictEqual(m.status_text, "");
  const s = m.selected;
  assert.ok(s, "a pick resolves");
  assert.strictEqual(s.comp_id, "op-ahri-line");
  assert.strictEqual(s.label, "Ahri line (own games)");
  assert.strictEqual(s.source_label, "PINNED");
  assert.strictEqual(s.sample_text, "6 games, avg place 3.2");
  assert.strictEqual(s.carry.name, "Ahri");
  assert.strictEqual(s.carry.cost, 4);
  assert.deepStrictEqual(s.carry.items, ["Rabadon's Deathcap", "Blue Buff", "Jeweled Gauntlet"]);
  assert.deepStrictEqual(s.stages.early, ["Lillia", "Neeko", "Gragas", "Annie"]);
  assert.strictEqual(s.stages.mid.length, 6);
  assert.strictEqual(s.stages.late.length, 9);
  assert.ok(s.stages.late.includes("Akali KDA"));
  assert.deepStrictEqual(s.traits, ["Arcanist 4", "Bodyguard 2"]);
});

test("model: no pick -> selected null, head 'Comp Book - N comps', list in payload order", () => {
  const p = withSelected(readMock(), null);
  const m = compCardModel(p, { active: false });
  assert.strictEqual(m.selected, null);
  assert.strictEqual(m.head_text, `Comp Book - ${p.book.comps.length} comps`);
  assert.deepStrictEqual(m.list.map((r) => r.comp_id), p.book.comps.slice(0, 8).map((c) => c.comp_id));
  assert.ok(m.list.every((r) => r.is_selected === false));
  assert.strictEqual(m.brief.length, 3, "up to 3 labels with badges");
  assert.deepStrictEqual(m.brief.map((r) => r.comp_id), p.book.comps.slice(0, 3).map((c) => c.comp_id));
});

test("model: one comp reads '1 comp'", () => {
  const p = withSelected(readMock(), null);
  p.book.comps = p.book.comps.slice(0, 1);
  assert.strictEqual(compCardModel(p, {}).head_text, "Comp Book - 1 comp");
});

test("model: a pick marks exactly one list row, leads with it (S1), rest keep book order", () => {
  const p = withSelected(readMock(), "s-92d4a6c801"); // the LAST comp
  const m = compCardModel(p, {});
  // s182 C5 S1: the picked comp leads the ACTIVE list so it is reachable without
  // scrolling; the rest keep book order.
  assert.strictEqual(m.list[0].comp_id, "s-92d4a6c801");
  assert.strictEqual(m.list[0].is_selected, true);
  assert.deepStrictEqual(m.list.filter((r) => r.is_selected).map((r) => r.comp_id), ["s-92d4a6c801"]);
  const order = p.book.comps.map((c) => c.comp_id);
  const rest = m.list.slice(1).map((r) => r.comp_id);
  assert.deepStrictEqual(rest, order.filter((id) => id !== "s-92d4a6c801"));
});

test("model: a pick that is not in the book resolves to no pick", () => {
  const m = compCardModel(withSelected(readMock(), "op-gone"), {});
  assert.strictEqual(m.selected, null);
  assert.ok(m.list.every((r) => !r.is_selected));
});

test("model: the four source labels, and UNTESTED never carries a number", () => {
  const m = compCardModel(withSelected(readMock(), null), {});
  const byLabel = {};
  for (const r of m.list) byLabel[r.source_label] = byLabel[r.source_label] || r; // first of each
  assert.deepStrictEqual(Object.keys(byLabel).sort(), ["CLUSTER", "OWN-HISTORY", "PINNED", "UNTESTED"]);
  assert.strictEqual(byLabel.PINNED.sample_text, "6 games, avg place 3.2");
  assert.strictEqual(byLabel.CLUSTER.sample_text, "9 games, avg place 3.9");
  assert.strictEqual(byLabel.UNTESTED.sample_text, "UNTESTED");
  for (const r of m.list.filter((x) => x.source_label === "UNTESTED")) {
    assert.ok(!/\d/.test(r.sample_text), "no digit on an untested row");
  }
});

test("model: a thin sample is shown plainly as low, never hidden", () => {
  const m = compCardModel(withSelected(readMock(), null), {});
  const row = m.list.find((r) => r.comp_id === "c-5d21e8a0b4");
  assert.strictEqual(row.sample_text, "only 2 games, avg place 4.5");
});

// S144-U-835: games and place in words; "6g avg 3.2" named neither, "(low)"
// named nothing, and a missing average painted "6g avg -".
test("model: the sample says games and average place in words, singular and partial", () => {
  const p = withSelected(readMock(), null);
  const c = p.book.comps.find((x) => x.comp_id === "op-ahri-line");
  const say = (sample) => {
    c.sample = sample;
    return compCardModel(p, {}).list.find((r) => r.comp_id === "op-ahri-line").sample_text;
  };
  assert.strictEqual(say({ games: 1, avg_placement: 4, insufficient: true }), "only 1 game, avg place 4.0");
  assert.strictEqual(say({ games: 1, avg_placement: 2.25 }), "1 game, avg place 2.3");
  assert.strictEqual(say({ games: 6 }), "6 games");
  assert.strictEqual(say({ games: 6, avg_placement: null, insufficient: true }), "only 6 games");
  assert.strictEqual(say({ games: 0, avg_placement: Number.NaN }), "0 games");
  assert.strictEqual(say({}), "-", "no games count stays the dash");
  // S144-U-838: the PASSIVE pick card paints the same whole line as the ACTIVE
  // row; the games-only short form (S144-U-835) is gone
  c.sample = { games: 2, avg_placement: 4.5, insufficient: true };
  const sel = compCardModel(withSelected(p, "op-ahri-line"), {}).selected;
  assert.strictEqual(sel.sample_text, "only 2 games, avg place 4.5");
  assert.ok(!("card_sample_text" in sel), "the short-form field is gone");
  for (const r of compCardModel(withSelected(readMock(), null), {}).list) {
    assert.ok(!/\b\d+g\b/.test(r.sample_text), r.sample_text);
    assert.ok(!r.sample_text.includes("(low)") && !r.sample_text.endsWith(" -"), r.sample_text);
  }
});

test("model: a solver comp that arrives WITH a sample is still UNTESTED, and an unknown label degrades to UNTESTED", () => {
  const p = withSelected(readMock(), null);
  const solver = p.book.comps.find((c) => c.origin === "solver");
  solver.sample = { games: 4, top4_games: 4, avg_placement: 1.5, top4_rate: 1, insufficient: false };
  const odd = p.book.comps.find((c) => c.origin === "lobby");
  odd.source_label = "TOP TIER";
  const m = compCardModel(p, {});
  assert.strictEqual(m.list.find((r) => r.comp_id === solver.comp_id).sample_text, "UNTESTED");
  assert.strictEqual(m.list.find((r) => r.comp_id === odd.comp_id).source_label, "UNTESTED");
});

test("model: '-' pads to three items, and an empty carry reads '-' everywhere", () => {
  const p = withSelected(readMock(), "s-92d4a6c801");
  const two = compCardModel(p, {}).selected;
  assert.deepStrictEqual(two.carry.items, ["Gargoyle Stoneplate", "Warmog's Armor", "-"]);
  const q = withSelected(readMock(), "s-92d4a6c801");
  const c = q.book.comps.find((x) => x.comp_id === "s-92d4a6c801");
  c.carry = { unit_api: "DA_DrMundo19" };
  c.boards.early = [];
  c.trait_targets = [];
  delete c.units;
  const none = compCardModel(q, {}).selected;
  assert.deepStrictEqual(none.carry.items, ["-", "-", "-"]);
  assert.strictEqual(none.carry.name, "-");
  assert.deepStrictEqual(none.stages.early, []);
  assert.strictEqual(none.stage_text.early, "-");
  assert.deepStrictEqual(none.traits, []);
  assert.strictEqual(none.traits_text, "-");
});

test("model: a comp with no label reads its top trait targets, else the carry, else '-'", () => {
  const p = withSelected(readMock(), null);
  const c = p.book.comps[4];
  delete c.label;
  assert.strictEqual(compCardModel(p, {}).list[4].label, "Arcanist 4 + Bodyguard 2");
  c.trait_targets = [];
  assert.strictEqual(compCardModel(p, {}).list[4].label, "Ahri");
  c.carry = {};
  assert.strictEqual(compCardModel(p, {}).list[4].label, "-");
});

test("model: the ACTIVE list carries EVERY comp (S1), so comps past 8 are pickable in game", () => {
  const m = compCardModel(bigBook(12), {});
  // s182 C5 S1: no LIST_MAX cap - all 12 comps are listed (the .ovc-list
  // scrolls), and nothing is hidden behind a "+N" count.
  assert.strictEqual(m.list.length, 12);
  assert.strictEqual(m.more, 0);
  assert.strictEqual(m.head_text, "Comp Book - 12 comps");
  assert.strictEqual(compCardModel(bigBook(8), {}).list.length, 8);
});

test("model: every backend status has its friendly text, and none shows a list", () => {
  const base = readMock();
  // S144-U-845: the mock serves live_set 19, so the missing-set line names it.
  const want = {
    warming: "Comp Book loading",
    set_not_ingested: "Set 19 data missing",
    empty: "No comps yet",
  };
  for (const [status, text] of Object.entries(want)) {
    const p = { ...base, status, book: status === "warming" ? base.book : null };
    const m = compCardModel(p, { active: false });
    assert.strictEqual(m.visible, true, status);
    assert.strictEqual(m.status_text, text, status);
    assert.strictEqual(m.selected, null, status);
    assert.deepStrictEqual(m.list, [], status);
  }
  // a ready book with no comps reads as empty
  const none = { ...base, book: { ...base.book, comps: [] } };
  assert.strictEqual(compCardModel(none, {}).status_text, "No comps yet");
});

// S144-U-845: the missing-set line names the set the route serves as
// live_set, as the dashboard twin does since S144-U-844 ("Set 19 data
// missing"), never "Set data missing for this set". With no usable live set
// (absent, null, a string, a fraction, zero) it keeps the generic words.
test("S144-U-845: the missing-set line names the live set", () => {
  const miss = (live_set) => compCardModel(
    { ok: true, status: "set_not_ingested", set_id: null, live_set, book: null }, { active: false });
  assert.strictEqual(miss(19).status_text, "Set 19 data missing");
  assert.strictEqual(miss(20).status_text, "Set 20 data missing");
  assert.strictEqual(miss(19).visible, true);
  assert.strictEqual(miss(19).status, "set_not_ingested");
  assert.deepStrictEqual(miss(19).list, []);
  assert.strictEqual(miss(19).selected, null);
  for (const bad of [undefined, null, "19", 19.5, 0, -3, NaN]) {
    assert.strictEqual(miss(bad).status_text, "Set data missing for this set", String(bad));
  }
  assert.strictEqual(compCardModel({ ok: true, status: "set_not_ingested", book: null }, {}).status_text,
    "Set data missing for this set");
  // the shared table keeps the generic words for the no-live-set case
  assert.strictEqual(mod.STATUS_TEXT.set_not_ingested, "Set data missing for this set");
  // ACTIVE says the same words
  assert.strictEqual(compCardModel(
    { ok: true, status: "set_not_ingested", live_set: 19, book: null }, { active: true }).status_text,
  "Set 19 data missing");
});

test("model: no payload -> hidden while passive, friendly text only once ACTIVE", () => {
  for (const o of [{ loading: true }, { error: true }, {}]) {
    assert.strictEqual(compCardModel(null, { ...o, active: false }).visible, false, JSON.stringify(o));
  }
  assert.strictEqual(compCardModel(null, { loading: true, active: true }).status_text, "Comp Book loading");
  assert.strictEqual(compCardModel(null, { error: true, active: true }).status_text, "Comp Book unavailable");
  assert.strictEqual(compCardModel(null, { error: true, active: true }).visible, true);
  // the unstubbed route of the audit mock server answers {} - not a book
  assert.strictEqual(compCardModel({}, { active: false }).visible, false);
  assert.strictEqual(compCardModel({ ok: false }, { active: true }).status_text, "Comp Book unavailable");
});

test("model: never reads the engine name into a visible string, and every string is ASCII", () => {
  const base = readMock();
  for (const payload of [base, withSelected(base, null), bigBook(12), { ...base, status: "empty", book: null }]) {
    const m = compCardModel(payload, { active: true });
    const text = allStrings(m).join("\n");
    assert.ok(!text.toLowerCase().includes(ENGINE.toLowerCase()), "engine name leaked");
    assert.ok(/^[\x20-\x7e\n]*$/.test(text), "non-ASCII in the model");
  }
  // a hostile payload: non-ASCII and the engine name in comp text is scrubbed of the non-ASCII
  const p = withSelected(readMock(), "op-ahri-line");
  const DASH = String.fromCharCode(0x2014);
  const LQ = String.fromCharCode(0x201c);
  const RQ = String.fromCharCode(0x201d);
  p.book.comps[0].label = `Ahri${DASH}line ${LQ}q${RQ}`;
  assert.ok(/^[\x20-\x7e]*$/.test(compCardModel(p, {}).selected.label));
});

test("model: no imperative word in any string of any state", () => {
  const base = readMock();
  const states = [
    compCardModel(base, { active: true }),
    compCardModel(withSelected(base, null), { active: true }),
    compCardModel(bigBook(12), { active: true }),
    compCardModel({ ...base, status: "warming" }, {}),
    compCardModel({ ...base, status: "set_not_ingested", book: null }, {}),
    compCardModel({ ...base, status: "empty", book: null }, {}),
    compCardModel(null, { error: true, active: true }),
    compCardModel(null, { loading: true, active: true }),
  ];
  for (const m of states) {
    for (const s of allStrings(m)) assert.ok(!IMPERATIVE.test(s), `imperative word in "${s}"`);
  }
});

test("model: the module source is ASCII and never spells the engine name", () => {
  const src = fs.readFileSync(MODULE_FILE, "utf8");
  assert.ok(/^[\x00-\x7f]*$/.test(src), "non-ASCII byte in overlay_tft_comps.js");
  assert.ok(!src.toLowerCase().includes(ENGINE.toLowerCase()), "engine name spelled in the module");
  assert.ok(!src.includes("\r"), "CR in the module");
});

// --- DOM: passive / active ----------------------------------------------------------------

function mountCtl(opts = {}) {
  const doc = makeDoc();
  const body = doc.createElement("div");
  doc.body.appendChild(body);
  let active = !!opts.active;
  let t = 1_000_000;
  const fetchFn = opts.fetchFn || makeFetch(async () => ({ body: opts.payload || readMock() }));
  const ctl = createCompsController({
    doc,
    fetchFn,
    now: () => t,
    isActive: () => active,
    isMock: () => !!opts.mock,
    rerender: opts.rerender,
  });
  const api = {
    doc, body, ctl, fetchFn,
    setActive: (v) => { active = v; },
    advance: (ms) => { t += ms; },
    render: (state = { mode_key: "tft" }) => ctl.render(body, {}, state),
  };
  return api;
}

const zones = (body) => body.querySelectorAll("[data-rc-zone]");
const allText = (body) => body.textContent;

test("passive card with a pick: label, badge, sample, carry, items, Start / Final boards, traits - and NO zone", async () => {
  const t = mountCtl();
  t.render();
  await flush();
  t.render();
  const text = allText(t.body);
  // s182 C5 M1: the compact card paints the opener ("Start") and the FINAL board
  // ("Final") only - Mid is dropped to free the height the 13 px text needs.
  for (const want of ["Ahri line (own games)", "PINNED", "6 games", "Ahri", "Rabadon's Deathcap",
    "Blue Buff", "Jeweled Gauntlet", "Start", "Final", "Lillia, Neeko, Gragas, Annie",
    "Akali KDA", "Arcanist 4", "Bodyguard 2"]) {
    assert.ok(text.includes(want), `missing "${want}" in: ${text}`);
  }
  // S144-U-838: the pick card's metadata row says games AND average place
  assert.strictEqual(t.body.querySelector(".ovc-card").querySelector(".ovc-sample").textContent,
    "6 games, avg place 3.2");
  assert.strictEqual(zones(t.body).length, 0, "the passive card is fully click-through");
  assert.ok(!IMPERATIVE.test(text));
  assert.ok(!text.toLowerCase().includes(ENGINE.toLowerCase()));
});

test("passive without a pick: 'Comp Book - N comps' and three labels with badges, no zone", async () => {
  const t = mountCtl({ payload: withSelected(readMock(), null) });
  t.render();
  await flush();
  t.render();
  const text = allText(t.body);
  assert.ok(text.includes("Comp Book - 7 comps"), text);
  assert.ok(text.includes("Ahri line (own games)") && text.includes("KDA 4 + Arcanist 2"));
  assert.ok(text.includes("PINNED") && text.includes("OWN-HISTORY"));
  assert.strictEqual(zones(t.body).length, 0);
});

test("passive card hides the list; ACTIVE shows EVERY row (S1) plus the clear control as zones", async () => {
  const big = bigBook(12);
  big.book.selected_comp_id = big.book.comps[1].comp_id;
  const t = mountCtl({ payload: big, active: false });
  t.render();
  await flush();
  t.render();
  assert.strictEqual(zones(t.body).length, 0, "passive: no zone node exists at all");
  const list = t.body.querySelector(".ovc-list");
  assert.ok(list, "the list node exists");
  assert.strictEqual(list.hidden, true, "passive: list hidden");
  t.setActive(true);
  t.render();
  assert.strictEqual(list.hidden, false, "active: list shown");
  const rows = t.body.querySelectorAll(".ovc-row");
  // s182 C5 S1: all 12 comps are reachable (the list scrolls), none hidden.
  assert.strictEqual(rows.length, 12);
  for (const r of rows) {
    assert.strictEqual(r.tagName, "BUTTON");
    assert.ok(r.hasAttribute("data-rc-zone"), "row is a zone");
    assert.ok(/(PINNED|OWN-HISTORY|CLUSTER|UNTESTED)/.test(r.textContent), "row shows its badge");
  }
  const clear = t.body.querySelector(".ovc-clear");
  assert.ok(clear && clear.hasAttribute("data-rc-zone"), "clear control is a zone");
  assert.ok(!allText(t.body).includes("more not shown"), "no comp is hidden behind a +N");
  // back to passive: the list leaves, the zones leave with it
  t.setActive(false);
  t.render();
  assert.strictEqual(list.hidden, true);
  assert.strictEqual(zones(t.body).length, 0, "back to passive: the zones left with the list");
});

test("ACTIVE with no pick: the clear control is hidden and is not a zone", async () => {
  const t = mountCtl({ payload: withSelected(readMock(), null), active: true });
  t.render();
  await flush();
  t.render();
  const clear = t.body.querySelector(".ovc-clear");
  assert.strictEqual(clear.hidden, true);
  assert.strictEqual(clear.hasAttribute("data-rc-zone"), false);
});

test("ACTIVE: each row names its badge, sample and label; the pick is marked", async () => {
  const t = mountCtl({ active: true });
  t.render();
  await flush();
  t.render();
  const rows = t.body.querySelectorAll(".ovc-row");
  assert.strictEqual(rows.length, 7);
  const picked = rows.filter((r) => r.getAttribute("aria-pressed") === "true");
  assert.strictEqual(picked.length, 1);
  assert.ok(picked[0].textContent.includes("Ahri line (own games)"));
  assert.ok(picked[0].textContent.includes("6 games, avg place 3.2"));
  const untested = rows.find((r) => r.querySelector(".ovc-label").textContent === "Bodyguard 4");
  assert.ok(untested.textContent.includes("UNTESTED"));
  assert.ok(!/\d/.test(untested.querySelector(".ovc-row-sample").textContent.replace(/Bodyguard 4/, "")));
});

test("clicking a row POSTs the pick, then refetches the book", async () => {
  const picks = [];
  const fetchFn = makeFetch(async (u, init) => {
    if (init.method === "POST") {
      picks.push(JSON.parse(init.body));
      return { body: { ok: true, set_id: 19, selected_comp_id: picks.at(-1).comp_id, version: "aaaaaaaaaa" } };
    }
    const p = readMock();
    p.book.selected_comp_id = picks.length ? picks.at(-1).comp_id : "op-ahri-line";
    return { body: p };
  });
  const t = mountCtl({ active: true, fetchFn });
  t.render();
  await flush();
  t.render();
  const row = t.body.querySelectorAll(".ovc-row").find((r) => r.textContent.includes("Yone line"));
  row.click();
  await flush();
  await flush();
  assert.deepStrictEqual(picks, [{ comp_id: "l-0be63f1a98" }]);
  const post = fetchFn.calls.find((c) => c.init && c.init.method === "POST");
  assert.strictEqual(post.url, COMPBOOK_SELECT_URL);
  assert.strictEqual(post.init.headers["Content-Type"], "application/json");
  const gets = fetchFn.calls.filter((c) => !(c.init && c.init.method === "POST"));
  assert.strictEqual(gets.length, 2, "first load + the refetch after the select (R4 d)");
  t.render();
  const nowPicked = t.body.querySelectorAll(".ovc-row").filter((r) => r.getAttribute("aria-pressed") === "true");
  assert.strictEqual(nowPicked.length, 1);
  assert.ok(nowPicked[0].textContent.includes("Yone line"));
});

test("pressing the picked row again clears the pick (toggle button)", async () => {
  const picks = [];
  const fetchFn = makeFetch(async (u, init) => {
    if (init.method === "POST") {
      picks.push(JSON.parse(init.body));
      return { body: { ok: true, set_id: 19, selected_comp_id: null, version: "cccccccccc" } };
    }
    return { body: picks.length ? withSelected(readMock(), null) : readMock() };
  });
  const t = mountCtl({ active: true, fetchFn });
  t.render();
  await flush();
  t.render();
  const picked = t.body.querySelectorAll(".ovc-row").find((r) => r.getAttribute("aria-pressed") === "true");
  picked.click();
  await flush();
  await flush();
  assert.deepStrictEqual(picks, [{ comp_id: null }]);
});

test("the clear control leads the list, above the rows (S2)", async () => {
  const t = mountCtl({ active: true });
  t.render();
  await flush();
  t.render();
  const list = t.body.querySelector(".ovc-list");
  // s182 C5 S2: the Clear control is the FIRST child so it never falls below the
  // scroll fold; the scrolling rows follow it.
  assert.strictEqual(list.children[0].className, "ovc-clear");
});

test("the clear control POSTs a null pick", async () => {
  const picks = [];
  const fetchFn = makeFetch(async (u, init) => {
    if (init.method === "POST") {
      picks.push(JSON.parse(init.body));
      return { body: { ok: true, set_id: 19, selected_comp_id: null, version: "bbbbbbbbbb" } };
    }
    return { body: picks.length ? withSelected(readMock(), null) : readMock() };
  });
  const t = mountCtl({ active: true, fetchFn });
  t.render();
  await flush();
  t.render();
  t.body.querySelector(".ovc-clear").click();
  await flush();
  await flush();
  assert.deepStrictEqual(picks, [{ comp_id: null }]);
  t.render();
  assert.strictEqual(t.body.querySelectorAll(".ovc-row").filter((r) => r.getAttribute("aria-pressed") === "true").length, 0);
});

test("a failed select POST keeps the book and says nothing raw", async () => {
  const fetchFn = makeFetch(async (u, init) => {
    if (init.method === "POST") return { ok: false, status: 400, body: { ok: false, error: "bad_comp_id" } };
    return { body: readMock() };
  });
  const t = mountCtl({ active: true, fetchFn });
  t.render();
  await flush();
  t.render();
  t.body.querySelectorAll(".ovc-row")[2].click();
  await flush();
  await flush();
  t.render();
  const text = allText(t.body);
  assert.ok(!/bad_comp_id|400|error|undefined|null|NaN/i.test(text), text);
  assert.ok(text.includes("Ahri line (own games)"), "the book is still painted");
});

test("mock mode applies a pick locally and never POSTs", async () => {
  const fetchFn = makeFetch(async () => ({ body: readMock() }));
  const t = mountCtl({ active: true, mock: true, fetchFn });
  t.render();
  await flush();
  t.render();
  assert.strictEqual(fetchFn.calls[0].url, COMPBOOK_MOCK_URL);
  t.body.querySelectorAll(".ovc-row").find((r) => r.textContent.includes("Yone line")).click();
  await flush();
  t.render();
  assert.strictEqual(fetchFn.calls.filter((c) => c.init && c.init.method === "POST").length, 0);
  const picked = t.body.querySelectorAll(".ovc-row").filter((r) => r.getAttribute("aria-pressed") === "true");
  assert.ok(picked.length === 1 && picked[0].textContent.includes("Yone line"));
});

// --- R1: static, never game-state driven --------------------------------------------------

test("R1: the card text is identical for any game state (no fit, highlight, contest or reorder)", async () => {
  const quiet = { mode_key: "tft", coach: {}, liveclient: {} };
  const busy = {
    mode_key: "tft",
    tft_context: { phase: "match" },
    coach: { level: 8, gold: 52, tft_board: [{ name: "Ahri", star: 2 }, { name: "Leona", star: 1 }] },
    liveclient: {
      board: [{ name: "Ahri", star: 3 }, { name: "Neeko", star: 2 }],
      players: [{ health: 12, you: false }, { health: 80, you: true }],
      hp: 80,
    },
  };
  const a = mountCtl({ active: true });
  const b = mountCtl({ active: true });
  a.render(quiet);
  b.render(quiet);
  await flush();
  a.render(quiet);
  b.render(busy);
  assert.strictEqual(allText(a.body), allText(b.body));
  assert.deepStrictEqual(
    a.body.querySelectorAll(".ovc-row").map((r) => r.className),
    b.body.querySelectorAll(".ovc-row").map((r) => r.className));
  // and no board-derived word is in the DOM text or its classes
  const text = allText(b.body);
  assert.ok(!/fit|nearest|contest|owned|you have|missing/i.test(text), text);
});

test("R1: a frozen-book payload paints like any other (live / frozen flags change nothing visible)", async () => {
  const live = { ...readMock(), live: true, frozen: true, suppressed: "live_game" };
  const a = mountCtl({ payload: live, active: true });
  const b = mountCtl({ active: true });
  a.render();
  b.render();
  await flush();
  a.render();
  b.render();
  assert.strictEqual(allText(a.body), allText(b.body));
});

// --- DOM: statuses, errors, degraded ------------------------------------------------------

test("status payloads paint their friendly text in the same card", async () => {
  const base = readMock();
  // S144-U-845: the mock serves live_set 19, so the missing-set line names it.
  const want = {
    set_not_ingested: "Set 19 data missing",
    empty: "No comps yet",
    warming: "Comp Book loading",
  };
  for (const [status, text] of Object.entries(want)) {
    const t = mountCtl({ payload: { ...base, status, book: null } });
    t.render();
    await flush();
    t.render();
    assert.ok(allText(t.body).includes(text), `${status}: ${allText(t.body)}`);
    assert.strictEqual(zones(t.body).length, 0, status);
    assert.ok(!allText(t.body).includes("Ahri line"), status);
  }
});

test("a fetch error stays hidden while passive and reads 'Comp Book unavailable' while ACTIVE - never raw", async () => {
  const boom = makeFetch(async () => { throw new TypeError("NetworkError when attempting to fetch resource"); });
  const t = mountCtl({ fetchFn: boom });
  assert.strictEqual(t.render(), false, "no payload yet, passive: nothing to show");
  await flush();
  assert.strictEqual(t.render(), false, "fetch failed, still passive: stays hidden");
  t.setActive(true);
  assert.strictEqual(t.render(), true);
  const text = allText(t.body);
  assert.ok(text.includes("Comp Book unavailable"), text);
  assert.ok(!/TypeError|NetworkError|fetch|resource|http|500/i.test(text), text);
});

test("a non-200, a bad JSON body and a body that is not a book all read as unavailable", async () => {
  const cases = [
    makeFetch(async () => ({ ok: false, status: 500, body: { detail: "Traceback (most recent call last)" } })),
    makeFetch(async () => ({ throwJson: true, body: null })),
    makeFetch(async () => ({ body: {} })),
    makeFetch(async () => ({ body: { ok: false, error: "no_fixture" } })),
  ];
  for (const fetchFn of cases) {
    const t = mountCtl({ fetchFn, active: true });
    t.render();
    await flush();
    t.render();
    const text = allText(t.body);
    assert.ok(text.includes("Comp Book unavailable"), text);
    assert.ok(!/Traceback|no_fixture|detail|Error|500/.test(text), text);
  }
});

test("a later failed fetch keeps painting the last good book", async () => {
  let n = 0;
  const fetchFn = makeFetch(async () => {
    n += 1;
    if (n === 1) return { body: readMock() };
    throw new Error("down");
  });
  const t = mountCtl({ fetchFn });
  t.render();
  await flush();
  t.render();
  assert.ok(allText(t.body).includes("Ahri line (own games)"));
  t.advance(COMPBOOK_REFRESH_MS + 1);
  t.render();
  await flush();
  t.render();
  assert.ok(allText(t.body).includes("Ahri line (own games)"), "the frozen book survives an outage");
  assert.ok(!allText(t.body).includes("unavailable"));
});

// --- R4: fetch schedule ---------------------------------------------------------------------

test("R4: first render fetches the live route; a ui_mock page fetches the mock URL", async () => {
  const live = mountCtl();
  live.render();
  await flush();
  assert.strictEqual(live.fetchFn.calls.length, 1);
  assert.strictEqual(live.fetchFn.calls[0].url, COMPBOOK_URL);
  const mock = mountCtl({ mock: true });
  mock.render();
  await flush();
  assert.strictEqual(mock.fetchFn.calls[0].url, COMPBOOK_MOCK_URL);
});

test("R4: renders inside 60 s do not refetch; one past 60 s does; a phase change does; one in flight at a time", async () => {
  const t = mountCtl();
  t.render({ mode_key: "tft", tft_context: { phase: "lobby" } });
  t.render({ mode_key: "tft", tft_context: { phase: "lobby" } }); // in flight: no second fetch
  await flush();
  assert.strictEqual(t.fetchFn.calls.length, 1, "single flight");
  t.advance(30_000);
  t.render({ mode_key: "tft", tft_context: { phase: "lobby" } });
  await flush();
  assert.strictEqual(t.fetchFn.calls.length, 1, "inside the 60 s window");
  t.render({ mode_key: "tft", tft_context: { phase: "match" } });
  await flush();
  assert.strictEqual(t.fetchFn.calls.length, 2, "phase change");
  t.advance(COMPBOOK_REFRESH_MS - 1);
  t.render({ mode_key: "tft", tft_context: { phase: "match" } });
  await flush();
  assert.strictEqual(t.fetchFn.calls.length, 2, "59.999 s");
  t.advance(2);
  t.render({ mode_key: "tft", tft_context: { phase: "match" } });
  await flush();
  assert.strictEqual(t.fetchFn.calls.length, 3, "60 s");
});

test("R4: after a failed fetch the retry is short, not a full minute", async () => {
  let n = 0;
  const fetchFn = makeFetch(async () => {
    n += 1;
    if (n === 1) return { ok: false, status: 503, body: {} };
    return { body: readMock() };
  });
  const t = mountCtl({ fetchFn });
  t.render();
  await flush();
  t.advance(11_000);
  t.render();
  await flush();
  assert.strictEqual(fetchFn.calls.length, 2);
  t.render();
  assert.ok(allText(t.body).includes("Ahri line (own games)"));
});

test("a book that lands while the panel is idle re-runs the render pass once, with the last state", async () => {
  const seen = [];
  const t = mountCtl({ rerender: (st) => seen.push(st) });
  const state = { mode_key: "tft", tft_context: { phase: "lobby" } };
  assert.strictEqual(t.render(state), false, "first tick: idle");
  await flush();
  assert.deepStrictEqual(seen, [state], "the pass is re-run, not left waiting for the next tick");
  assert.strictEqual(t.render(state), true);
  t.advance(COMPBOOK_REFRESH_MS + 1);
  t.render(state); // visible now: a refresh needs no re-run
  await flush();
  assert.strictEqual(seen.length, 1);
});

test("flipping PASSIVE <-> ACTIVE between ticks paints at once, and un-hides an idle panel", async () => {
  const seen = [];
  const t = mountCtl({
    rerender: (st) => seen.push(st),
    fetchFn: makeFetch(async () => ({ ok: false, status: 500, body: {} })),
  });
  const state = { mode_key: "tft" };
  t.render(state);
  await flush();
  assert.deepStrictEqual(seen, [], "error + passive: nothing to show, no re-run");
  t.setActive(true);
  t.ctl.notifyActive();
  assert.strictEqual(seen.length, 0, "no DOM yet: nothing mounted to repaint");
  // a mounted card flips its sections at once
  const u = mountCtl({ rerender: (st) => seen.push(st) });
  u.render(state);
  await flush();
  u.render(state);
  const list = u.body.querySelector(".ovc-list");
  assert.strictEqual(list.hidden, true);
  u.setActive(true);
  u.ctl.notifyActive();
  assert.strictEqual(list.hidden, false, "the picker appears without waiting for a tick");
  assert.strictEqual(u.body.querySelectorAll(".ovc-row").length, 7);
  assert.strictEqual(seen.length, 1, "visibility did not move, so only the earlier idle re-run happened");
  u.setActive(false);
  u.ctl.notifyActive();
  assert.strictEqual(list.hidden, true);
  assert.strictEqual(u.body.querySelectorAll("[data-rc-zone]").length, 0);
});

test("an error with nothing to show never re-runs the pass", async () => {
  const seen = [];
  const t = mountCtl({
    rerender: (st) => seen.push(st),
    fetchFn: makeFetch(async () => ({ ok: false, status: 500, body: {} })),
  });
  t.render({ mode_key: "tft" });
  await flush();
  assert.deepStrictEqual(seen, []);
});

// --- focus survival (memory: innerHTML repaint kills keyboard focus) ---------------------------

test("a repaint with an unchanged book leaves the focused row's node identical and focused", async () => {
  const t = mountCtl({ active: true });
  t.render();
  await flush();
  t.render();
  const rows = t.body.querySelectorAll(".ovc-row");
  const focus = rows[3];
  focus.focus();
  const before = t.body.querySelectorAll(".ovc-row");
  const mutBefore = t.doc._mutations;
  for (let i = 0; i < 5; i += 1) t.render();
  const after = t.body.querySelectorAll(".ovc-row");
  assert.strictEqual(after.length, before.length);
  after.forEach((n, i) => assert.strictEqual(n, before[i], `row ${i} is the same node`));
  assert.strictEqual(t.doc.activeElement, focus, "focus stayed on the row");
  assert.strictEqual(t.doc._mutations, mutBefore, "an unchanged repaint touches no DOM structure");
});

test("a new version (a pick changed) still reuses every row node by comp_id", async () => {
  let ver = 0;
  const fetchFn = makeFetch(async () => {
    ver += 1;
    const p = withSelected(readMock(), ver === 1 ? "op-ahri-line" : "l-0be63f1a98");
    p.book.version = ver === 1 ? "3f9a1c7e5b" : "ffffffffff";
    return { body: p };
  });
  const t = mountCtl({ active: true, fetchFn });
  t.render();
  await flush();
  t.render();
  const before = t.body.querySelectorAll(".ovc-row");
  const focused = before[1];
  focused.focus();
  t.advance(COMPBOOK_REFRESH_MS + 1);
  t.render();
  await flush();
  t.render();
  const after = t.body.querySelectorAll(".ovc-row");
  assert.strictEqual(after.length, before.length);
  // s182 C5 S1: the picked comp leads the list, so the version change REORDERS
  // the rows; every node is still REUSED (kept by comp_id), never rebuilt, and
  // the focused node stays focused through the move.
  assert.deepStrictEqual(new Set(after), new Set(before), "every row node is reused by comp_id");
  assert.strictEqual(t.doc.activeElement, focused, "focus followed the moved node");
  assert.strictEqual(after.filter((r) => r.getAttribute("aria-pressed") === "true").length, 1);
  const picked = after.find((r) => r.getAttribute("aria-pressed") === "true");
  assert.ok(picked.textContent.includes("Yone line"));
  assert.strictEqual(after[0], picked, "the picked comp now leads the list");
});

test("passive <-> active flips toggle nodes, never rebuild them", async () => {
  const t = mountCtl({ active: false });
  t.render();
  await flush();
  t.render();
  const card = t.body.querySelector(".ovc-card");
  const list = t.body.querySelector(".ovc-list");
  t.setActive(true);
  t.render();
  t.setActive(false);
  t.render();
  assert.strictEqual(t.body.querySelector(".ovc-card"), card);
  assert.strictEqual(t.body.querySelector(".ovc-list"), list);
});

test("the card paints a fixed Start / Final pair (S1), so a thin comp never reflows it", async () => {
  const p = withSelected(readMock(), "s-92d4a6c801");
  const c = p.book.comps.find((x) => x.comp_id === "s-92d4a6c801");
  c.boards.early = [];
  const t = mountCtl({ payload: p });
  t.render();
  await flush();
  t.render();
  // s182 C5 M1: two stage rows (Start = early, Final = late); Mid is not painted.
  assert.strictEqual(t.body.querySelectorAll(".ovc-stage").length, 2);
  const text = allText(t.body);
  assert.ok(text.includes("Start") && text.includes("Final"));
  assert.strictEqual(t.body.querySelectorAll(".ovc-item").length, 3);
});

test("S144-U-1017: Final gives up the units the card names elsewhere first, cheapest first", () => {
  const names = ["Ahri", "Lillia", "Leona", "Annie", "Mel", "Rell"];
  const costs = [4, 1, 4, 2, 4, 5];
  const order = finalDropOrder(names, costs, new Set(["Lillia", "Annie", "Ahri"]));
  assert.deepStrictEqual(order.map((i) => names[i]), ["Lillia", "Annie", "Ahri", "Mel", "Leona", "Rell"]);
  assert.deepStrictEqual(finalDropOrder([], [], new Set()), []);
});

test("S144-U-1017: the model keeps every trait and the cost beside each Final unit", () => {
  const p = withSelected(readMock(), "op-ahri-line");
  const c = p.book.comps.find((x) => x.comp_id === "op-ahri-line");
  c.trait_targets = ["A", "B", "C", "D", "E"].map((trait) => ({ trait, count: 2 }));
  const s = compCardModel(p, {}).selected;
  assert.strictEqual(s.traits_text, "A 2, B 2, C 2, D 2, E 2");
  assert.deepStrictEqual(s.late_costs, c.boards.late.map((api) => c.units[api].cost));
});

// --- s182 C4c: INFERRED badge and the computed-item marker ---------------------------------

const visText = (el) => (el.hidden ? "" : el._text + el.children.map(visText).join(""));

test("model: inferred comps carry inferred=true in list, brief and selected; others false", () => {
  const p = withSelected(readMock(), "s-7c5e90b2f1");
  const m = compCardModel(p, {});
  assert.strictEqual(m.selected.inferred, true);
  const byId = Object.fromEntries(m.list.map((r) => [r.comp_id, r.inferred]));
  assert.strictEqual(byId["s-7c5e90b2f1"], true);
  assert.strictEqual(byId["op-ahri-line"], false);
  const q = compCardModel(withSelected(readMock(), null), {});
  assert.deepStrictEqual(q.brief.map((r) => r.inferred), [false, true, false]);
  const r = withSelected(readMock(), "s-7c5e90b2f1");
  delete r.book.comps.find((c) => c.comp_id === "s-7c5e90b2f1").inferred; // an old book
  assert.strictEqual(compCardModel(r, {}).selected.inferred, false);
});

test("model: a computed item reads '<name>*' and flags the carry; observed items stay bare", () => {
  const comp = compCardModel(withSelected(readMock(), "s-92d4a6c801"), {}).selected;
  assert.strictEqual(comp.carry.computed, true);
  assert.deepStrictEqual(comp.carry.item_text, ["Gargoyle Stoneplate*", "Warmog's Armor*", "-"]);
  assert.deepStrictEqual(comp.carry.items, ["Gargoyle Stoneplate", "Warmog's Armor", "-"]);
  const seen = compCardModel(withSelected(readMock(), "c-5d21e8a0b4"), {}).selected;
  assert.strictEqual(seen.carry.computed, false);
  assert.ok(seen.carry.item_text.every((t) => !t.endsWith(COMPUTED_MARK)), "borrowed-recipe is observed, not computed");
  // an old book without item_sources but items_source "computed" still marks
  const p = withSelected(readMock(), "s-92d4a6c801");
  delete p.book.comps.find((c) => c.comp_id === "s-92d4a6c801").carry.item_sources;
  assert.strictEqual(compCardModel(p, {}).selected.carry.computed, true);
});

test("DOM: the INFERRED word shows on the pick card for an inferred pick and hides for a plain one", async () => {
  const inf = mountCtl({ payload: withSelected(readMock(), "s-7c5e90b2f1") });
  inf.render();
  await flush();
  inf.render();
  // s182 C5 N5/M1: the in-card title head is dropped on the pick card, so
  // INFERRED rides the card's own metadata line (.ovc-card .ovc-id).
  const idRow = inf.body.querySelector(".ovc-card").querySelector(".ovc-id");
  assert.ok(visText(idRow).includes(INFERRED_TEXT), visText(idRow));
  // S144-U-854: the badge is aria-hidden; the clipped words span says it
  const badge = idRow.querySelector(".ovc-inf");
  assert.strictEqual(badge.getAttribute("aria-hidden"), "true");
  assert.strictEqual(idRow.querySelector(".ovc-sr").textContent, "from set data, not played yet, inferred");
  assert.strictEqual(inf.body.querySelector(".ovt-head").hidden, true, "the duplicate title head is hidden");
  const plain = mountCtl();
  plain.render();
  await flush();
  plain.render();
  assert.ok(!visText(plain.body).includes(INFERRED_TEXT), "a plain pick paints no INFERRED anywhere");
});

test("DOM: brief and list rows show INFERRED beside the badge only for inferred comps", async () => {
  const t = mountCtl({ payload: withSelected(readMock(), null), active: true });
  t.render();
  await flush();
  t.render();
  const rows = t.body.querySelectorAll(".ovc-row");
  assert.ok(rows.length >= 3, "an empty list would pass the loop below");
  for (const row of rows) {
    const inf = /KDA/.test(row.textContent);
    assert.strictEqual(visText(row).includes(INFERRED_TEXT), inf, row.textContent);
    assert.strictEqual(/inferred/.test(row.getAttribute("aria-label")), inf);
  }
  const p = mountCtl({ payload: withSelected(readMock(), null) });
  p.render();
  await flush();
  p.render();
  const brief = p.body.querySelectorAll(".ovc-brief-row").filter((r) => !r.hidden);
  assert.deepStrictEqual(brief.map((r) => visText(r).includes(INFERRED_TEXT)), [false, true, false]);
});

test("DOM: a computed carry paints 'name*' items and the '*calc' note; an observed one paints neither", async () => {
  const t = mountCtl({ payload: withSelected(readMock(), "s-92d4a6c801") });
  t.render();
  await flush();
  t.render();
  const items = t.body.querySelectorAll(".ovc-item").map((e) => e.textContent);
  assert.deepStrictEqual(items, ["Gargoyle Stoneplate*", "Warmog's Armor*", "-"]);
  assert.ok(visText(t.body).includes(COMPUTED_NOTE));
  const note = t.body.querySelector(".ovc-carry-note");
  // S144-U-855: the key is aria-hidden; a clipped words span says its meaning
  assert.strictEqual(note.getAttribute("aria-hidden"), "true");
  const words = t.body.querySelector(".ovc-calc-words");
  assert.ok(words && !words.hidden && words.textContent === COMPUTED_WORDS);
  assert.ok(/^starred items computed/.test(COMPUTED_WORDS));
  const o = mountCtl();
  o.render();
  await flush();
  o.render();
  assert.ok(!visText(o.body).includes(COMPUTED_NOTE));
  assert.ok(o.body.querySelector(".ovc-calc-words").hidden);
  assert.ok(o.body.querySelectorAll(".ovc-item").every((e) => !e.textContent.endsWith("*")));
  assert.ok(/^[\x00-\x7f]*$/.test(INFERRED_TEXT + COMPUTED_MARK + COMPUTED_NOTE));
});

test("S144-U-888: a computed item's star is aria-hidden and a words span after it says 'computed'", async () => {
  const t = mountCtl({ payload: withSelected(readMock(), "s-92d4a6c801") });
  t.render();
  await flush();
  t.render();
  const items = t.body.querySelectorAll(".ovc-item");
  assert.strictEqual(items.length, 3, "an empty items row would pass the loop below");
  const sib = (e) => e.parentNode.children[e.parentNode.children.indexOf(e) + 1];
  for (const [i, calc] of [[0, true], [1, true], [2, false]]) {
    const mark = items[i].querySelector(".ovc-item-mark");
    const words = sib(items[i]);
    assert.strictEqual(mark.getAttribute("aria-hidden"), "true");
    assert.strictEqual(mark.hidden, !calc);
    assert.strictEqual(mark.textContent, calc ? COMPUTED_MARK : "");
    assert.ok(words.classList.contains("ovc-sr") && words.classList.contains("ovc-item-words"));
    assert.strictEqual(words.hidden, !calc);
    assert.strictEqual(words.textContent, COMPUTED_ITEM_WORD);
  }
  assert.strictEqual(COMPUTED_ITEM_WORD, "computed");
  // a switch to an observed pick takes every star and word away
  const o = mountCtl();
  o.render();
  await flush();
  o.render();
  const seen = o.body.querySelectorAll(".ovc-item");
  assert.strictEqual(seen.length, 3);
  assert.ok(seen.every((e) => e.querySelector(".ovc-item-mark").hidden));
  assert.ok(o.body.querySelectorAll(".ovc-item-words").every((w) => w.hidden));
  assert.ok(seen.every((e) => !e.textContent.endsWith(COMPUTED_MARK)));
});

// S144-U-891: the S144-U-888 test reads the computed and the observed pick on
// two separate mounts. The card's item slots are painted in place, so ONE
// mount must drop every star and "computed" word when the pick moves to an
// observed comp, and bring them back when it moves to a computed one.
test("S144-U-891: one card repaints a computed pick -> an observed pick -> computed in place", async () => {
  const picks = ["s-92d4a6c801", "op-ahri-line", "s-92d4a6c801"];
  let ver = 0;
  const fetchFn = makeFetch(async () => {
    const i = Math.min(ver, picks.length - 1);
    ver += 1;
    const p = withSelected(readMock(), picks[i]);
    p.book.version = "u891000" + i;
    return { body: p };
  });
  const t = mountCtl({ fetchFn });
  const step = async () => {
    t.render();
    await flush();
    t.render();
  };
  const read = () => {
    const items = t.body.querySelectorAll(".ovc-item");
    const sib = (e) => e.parentNode.children[e.parentNode.children.indexOf(e) + 1];
    return {
      items,
      text: items.map((e) => e.textContent),
      marks: items.map((e) => [e.querySelector(".ovc-item-mark").textContent, e.querySelector(".ovc-item-mark").hidden]),
      words: items.map((e) => sib(e)).map((w) => [w.classList.contains("ovc-item-words"), w.hidden]),
      note: t.body.querySelector(".ovc-carry-note").hidden,
      calcWords: t.body.querySelector(".ovc-calc-words").hidden,
    };
  };
  await step();
  const a = read();
  assert.strictEqual(a.items.length, 3, "an empty items row would pass every check below");
  assert.deepStrictEqual(a.text, ["Gargoyle Stoneplate*", "Warmog's Armor*", "-"]);
  assert.deepStrictEqual(a.marks, [[COMPUTED_MARK, false], [COMPUTED_MARK, false], ["", true]]);
  assert.deepStrictEqual(a.words, [[true, false], [true, false], [true, true]]);
  assert.deepStrictEqual([a.note, a.calcWords], [false, false]);

  t.advance(COMPBOOK_REFRESH_MS + 1);
  await step();
  assert.strictEqual(fetchFn.calls.length, 2, "the refresh read the second book");
  const b = read();
  b.items.forEach((n, i) => assert.strictEqual(n, a.items[i], "item " + i + " is the same node"));
  assert.deepStrictEqual(b.text, ["Rabadon's Deathcap", "Blue Buff", "Jeweled Gauntlet"]);
  assert.deepStrictEqual(b.marks, [["", true], ["", true], ["", true]]);
  assert.deepStrictEqual(b.words, [[true, true], [true, true], [true, true]]);
  assert.deepStrictEqual([b.note, b.calcWords], [true, true]);
  assert.ok(!visText(t.body).includes(COMPUTED_NOTE));

  t.advance(COMPBOOK_REFRESH_MS + 1);
  await step();
  const c = read();
  c.items.forEach((n, i) => assert.strictEqual(n, a.items[i], "item " + i + " is the same node"));
  assert.deepStrictEqual(c.text, a.text);
  assert.deepStrictEqual(c.marks, a.marks);
  assert.deepStrictEqual(c.words, a.words);
  assert.deepStrictEqual([c.note, c.calcWords], [false, false]);
});

test("S144-U-853: a row's name says its source in words, never the badge code, and no '-' sample", async () => {
  const { compRowName } = mod;
  const words = {
    PINNED: "pinned by you",
    "OWN-HISTORY": "from your own games",
    CLUSTER: "from past lobbies",
    UNTESTED: "from set data, not played yet",
  };
  assert.strictEqual(
    compRowName({ label: "Yone line", source_label: "CLUSTER", inferred: false, sample_text: "9 games, avg place 3.9" }),
    "Yone line, from past lobbies, 9 games, avg place 3.9");
  assert.strictEqual(
    compRowName({ label: "KDA 4", source_label: "OWN-HISTORY", inferred: true, sample_text: "only 2 games, avg place 4.5" }),
    "KDA 4, from your own games, inferred, only 2 games, avg place 4.5");
  // an UNTESTED row's sample is the code itself; it adds no segment
  assert.strictEqual(
    compRowName({ label: "KDA 6", source_label: "UNTESTED", inferred: false, sample_text: "UNTESTED" }),
    "KDA 6, from set data, not played yet");
  // a measured comp with no readable sample says nothing for it, never "-"
  assert.strictEqual(
    compRowName({ label: "Ahri line", source_label: "PINNED", inferred: false, sample_text: "-" }),
    "Ahri line, pinned by you");
  // the painted rows, every source in the mock
  const p = readMock();
  p.book.comps[3].sample = null;
  const t = mountCtl({ payload: withSelected(p, null), active: true });
  t.render();
  await flush();
  t.render();
  const rows = t.body.querySelectorAll(".ovc-row");
  const srcs = new Set();
  for (const row of rows) {
    const src = row.querySelector(".ovc-badge").getAttribute("data-src");
    srcs.add(src);
    const aria = row.getAttribute("aria-label");
    assert.ok(aria.includes(words[src]), aria);
    assert.ok(!/\b(PINNED|OWN-HISTORY|CLUSTER|UNTESTED)\b/.test(aria), aria);
    assert.ok(!aria.split(", ").includes("-"), aria);
  }
  assert.deepStrictEqual([...srcs].sort(), Object.keys(words).sort(), "every source is painted");
});

test("S144-U-854: the PASSIVE card and brief badges are aria-hidden; a clipped span says the source in words", async () => {
  const { compSourceWords } = mod;
  assert.strictEqual(compSourceWords({ source_label: "CLUSTER", inferred: false }), "from past lobbies");
  assert.strictEqual(compSourceWords({ source_label: "OWN-HISTORY", inferred: true }), "from your own games, inferred");
  // an unknown code reads as untested, never as the code
  assert.strictEqual(compSourceWords({ source_label: "NEW-THING", inferred: false }), "from set data, not played yet");
  // the brief: every shown row hides its badges and says its words after the label
  const b = mountCtl({ payload: withSelected(readMock(), null) });
  b.render();
  await flush();
  b.render();
  const shown = b.body.querySelectorAll(".ovc-brief-row").filter((r) => !r.hidden);
  assert.strictEqual(shown.length, 3, "an empty brief would pass the loop below");
  const said = [];
  for (const row of shown) {
    for (const badge of row.querySelectorAll(".ovc-badge")) {
      assert.strictEqual(badge.getAttribute("aria-hidden"), "true", badge.className);
    }
    const last = row.children[row.children.length - 1];
    assert.strictEqual(last.className, "ovc-sr", "the words follow the label");
    said.push(last.textContent);
  }
  assert.deepStrictEqual(said, ["pinned by you", "from your own games, inferred", "from past lobbies"]);
  // the pick card: the words sit between the badges and the sample
  const c = mountCtl({ payload: withSelected(readMock(), "l-a41c09d7e2") });
  c.render();
  await flush();
  c.render();
  const id = c.body.querySelector(".ovc-card").querySelector(".ovc-id");
  assert.deepStrictEqual(id.children.map((e) => e.className),
    ["ovc-badge", "ovc-badge ovc-inf", "ovc-sr", "ovc-sample"]);
  assert.strictEqual(id.querySelector(".ovc-sr").textContent, "from past lobbies");
  assert.strictEqual(id.querySelector(".ovc-badge").textContent, "CLUSTER", "the eye still reads the code");
});

// --- S144-U-863: a book read in flight at pick time never repaints the old pick ----------

// A fetch whose every call waits until the test lets it go. The server state is
// the stored pick, read when the call is MADE (that is what a real GET answers).
function gatedServer(initialPick) {
  const srv = { pick: initialPick, pending: [], posts: [] };
  srv.fetchFn = makeFetch((u, init) => {
    if (init.method === "POST") {
      const id = JSON.parse(init.body).comp_id;
      srv.posts.push(id);
      return new Promise((resolve) => {
        srv.pending.push({
          kind: "POST",
          go: () => { srv.pick = id; resolve({ body: { ok: true, selected_comp_id: id } }); },
          // S144-U-864: the server refuses this pick; the stored pick stays
          no: () => resolve({ ok: false, status: 500, body: { ok: false } }),
        });
      });
    }
    const body = withSelected(readMock(), srv.pick);
    return new Promise((resolve) => {
      srv.pending.push({ kind: "GET", go: () => resolve({ body }) });
    });
  });
  srv.release = async (kind, refuse = false) => {
    const i = srv.pending.findIndex((p) => p.kind === kind);
    assert.ok(i >= 0, `no ${kind} in flight`);
    const p = srv.pending.splice(i, 1)[0];
    if (refuse) p.no(); else p.go();
    await flush();
    await flush();
  };
  return srv;
}

const pickedNames = (body) => body.querySelectorAll(".ovc-row")
  .filter((r) => r.getAttribute("aria-pressed") === "true")
  .map((r) => r.textContent);

async function mountGated() {
  const srv = gatedServer("op-ahri-line");
  const t = mountCtl({ active: true, fetchFn: srv.fetchFn });
  t.render();
  await srv.release("GET");
  t.render();
  assert.ok(pickedNames(t.body)[0].includes("Ahri line"), "starts on the stored pick");
  return { srv, t };
}

test("S144-U-863: a refresh read in flight at pick time lands AFTER the POST and never repaints the old pick", async () => {
  const { srv, t } = await mountGated();
  t.advance(COMPBOOK_REFRESH_MS + 1);
  t.render(); // the 60 s refresh starts reading the pre-pick book
  t.body.querySelectorAll(".ovc-row").find((r) => r.textContent.includes("Yone line")).click();
  await flush();
  assert.ok(pickedNames(t.body)[0].includes("Yone line"), "optimistic pick painted");
  await srv.release("POST"); // stored; the post-pick reload queues behind the stale read
  assert.ok(pickedNames(t.body)[0].includes("Yone line"), "still the pick after the POST");
  await srv.release("GET"); // the read made before the pick lands
  const seen = pickedNames(t.body);
  assert.strictEqual(seen.length, 1);
  assert.ok(seen[0].includes("Yone line"), `the stale read repainted the old pick: ${seen[0]}`);
  await srv.release("GET"); // the queued read after the pick
  assert.ok(pickedNames(t.body)[0].includes("Yone line"));
  assert.strictEqual(srv.pending.length, 0, "no read left in flight");
  assert.deepStrictEqual(srv.posts, ["l-0be63f1a98"]);
});

test("S144-U-863: a read that lands BEFORE the POST is stored keeps the pick, and a read after it is trusted again", async () => {
  const { srv, t } = await mountGated();
  t.body.querySelectorAll(".ovc-row").find((r) => r.textContent.includes("Yone line")).click();
  await flush();
  // a phase change starts a read while the POST is still out
  t.render({ mode_key: "tft", tft_context: { phase: "match" } });
  await srv.release("GET");
  assert.ok(pickedNames(t.body)[0].includes("Yone line"), "a read made while the POST was out kept the pick");
  await srv.release("POST");
  await srv.release("GET"); // the post-pick read: the stored pick
  assert.ok(pickedNames(t.body)[0].includes("Yone line"));
  // the book changed elsewhere (the dashboard picked another comp): a later read is the truth
  srv.pick = "c-5d21e8a0b4";
  t.advance(COMPBOOK_REFRESH_MS + 1);
  t.render({ mode_key: "tft", tft_context: { phase: "match" } });
  await srv.release("GET");
  assert.strictEqual(srv.pending.length, 0, "no read left in flight");
  const seen = pickedNames(t.body);
  assert.strictEqual(seen.length, 1);
  assert.ok(!seen[0].includes("Yone line") && !seen[0].includes("Ahri line"), `a clean read was not adopted: ${seen[0]}`);
});

test("S144-U-863: a failed POST with a read in flight shows the stored pick, never the failed one", async () => {
  const srv = gatedServer("op-ahri-line");
  const fetchFn = makeFetch((u, init) => {
    if (init.method === "POST") return Promise.resolve({ ok: false, status: 400, body: { ok: false } });
    return srv.fetchFn(u, init).then((r) => r.json().then((body) => ({ body })));
  });
  const t = mountCtl({ active: true, fetchFn });
  t.render();
  await srv.release("GET");
  t.render();
  t.advance(COMPBOOK_REFRESH_MS + 1);
  t.render();
  t.body.querySelectorAll(".ovc-row").find((r) => r.textContent.includes("Yone line")).click();
  await flush();
  await flush();
  assert.ok(pickedNames(t.body)[0].includes("Ahri line"), "the failed pick rolled back");
  await srv.release("GET");
  assert.ok(pickedNames(t.body)[0].includes("Ahri line"));
  await srv.release("GET");
  assert.ok(pickedNames(t.body)[0].includes("Ahri line"));
  assert.strictEqual(srv.pending.length, 0);
});

// --- S144-U-864: a refused pick never undoes a newer pick, nor shows a refused one ----------

const clickRow = (t, name) => t.body.querySelectorAll(".ovc-row").find((r) => r.textContent.includes(name)).click();

test("S144-U-864: two quick picks where the FIRST is refused keep the second pick on the card at every step", async () => {
  const { srv, t } = await mountGated();
  clickRow(t, "Yone line");
  await flush();
  clickRow(t, "KDA 4 + Arcanist 2");
  await flush();
  assert.ok(pickedNames(t.body)[0].includes("KDA 4"), "the newest pick painted");
  await srv.release("POST", true); // the first pick is refused while the second is out
  let seen = pickedNames(t.body);
  assert.strictEqual(seen.length, 1);
  assert.ok(seen[0].includes("KDA 4"), `a refused older pick rolled the card back: ${seen[0]}`);
  await srv.release("POST"); // the second pick is stored
  assert.ok(pickedNames(t.body)[0].includes("KDA 4"), "still the newest pick after it is stored");
  await srv.release("GET"); // the read made while the second POST was out
  assert.ok(pickedNames(t.body)[0].includes("KDA 4"));
  await srv.release("GET"); // the read after it: the stored pick
  seen = pickedNames(t.body);
  assert.strictEqual(seen.length, 1);
  assert.ok(seen[0].includes("KDA 4"), `the stored pick is not shown: ${seen[0]}`);
  assert.strictEqual(srv.pending.length, 0, "no call left in flight");
  assert.deepStrictEqual(srv.posts, ["l-0be63f1a98", "c-5d21e8a0b4"]);
});

test("S144-U-864: two quick picks both refused end on the STORED pick, never on the refused first one", async () => {
  const { srv, t } = await mountGated();
  clickRow(t, "Yone line");
  await flush();
  clickRow(t, "KDA 4 + Arcanist 2");
  await flush();
  await srv.release("POST", true);
  assert.ok(pickedNames(t.body)[0].includes("KDA 4"), "the newest pick is still pending");
  await srv.release("POST", true); // the newest is refused too
  let seen = pickedNames(t.body);
  assert.strictEqual(seen.length, 1);
  assert.ok(seen[0].includes("Ahri line"), `a refused pick shows as Selected: ${seen[0]}`);
  while (srv.pending.length) {
    await srv.release("GET");
    seen = pickedNames(t.body);
    assert.ok(seen[0].includes("Ahri line"), `a read moved the card off the stored pick: ${seen[0]}`);
  }
  assert.strictEqual(srv.pending.length, 0);
});

test("S144-U-864: the newest pick refused while an older one is out shows the stored pick, then the older one once stored", async () => {
  const { srv, t } = await mountGated();
  clickRow(t, "Yone line");
  await flush();
  clickRow(t, "KDA 4 + Arcanist 2");
  await flush();
  // the newest POST is refused first; the older one is still on the wire
  const i = srv.pending.findIndex((p) => p.kind === "POST");
  const older = srv.pending.splice(i, 1)[0];
  await srv.release("POST", true);
  let seen = pickedNames(t.body);
  assert.strictEqual(seen.length, 1);
  assert.ok(seen[0].includes("Ahri line"), `the refused newest pick rolled back to an unstored pick: ${seen[0]}`);
  older.go(); // the older pick is stored
  await flush();
  await flush();
  while (srv.pending.length) await srv.release("GET");
  seen = pickedNames(t.body);
  assert.strictEqual(seen.length, 1);
  assert.ok(seen[0].includes("Yone line"), `the stored older pick is not shown: ${seen[0]}`);
});

test("S144-U-864: an older pick stored, then the newest refused, shows the stored older pick at once", async () => {
  const { srv, t } = await mountGated();
  clickRow(t, "Yone line");
  await flush();
  clickRow(t, "KDA 4 + Arcanist 2");
  await flush();
  await srv.release("POST"); // the older pick is stored
  assert.ok(pickedNames(t.body)[0].includes("KDA 4"), "the newest pick is still pending");
  await srv.release("POST", true); // the newest is refused
  let seen = pickedNames(t.body);
  assert.strictEqual(seen.length, 1);
  assert.ok(seen[0].includes("Yone line"), `the refused pick did not fall back to the stored one: ${seen[0]}`);
  while (srv.pending.length) {
    await srv.release("GET");
    seen = pickedNames(t.body);
    assert.ok(seen[0].includes("Yone line"), `a read moved the card off the stored pick: ${seen[0]}`);
  }
});

// --- S144-U-865: an older pick stored after the newest was refused shows at once ----------

test("S144-U-865: the newest pick refused, then an older one stored, shows the older pick at once, before any read lands", async () => {
  const { srv, t } = await mountGated();
  clickRow(t, "Yone line");
  await flush();
  clickRow(t, "KDA 4 + Arcanist 2");
  await flush();
  const i = srv.pending.findIndex((p) => p.kind === "POST");
  const older = srv.pending.splice(i, 1)[0];
  await srv.release("POST", true); // the newest is refused; the card rolls back to the stored pick
  assert.ok(pickedNames(t.body)[0].includes("Ahri line"), "rolled back to the stored pick");
  older.go(); // the older pick is stored
  await flush();
  await flush();
  assert.ok(srv.pending.some((p) => p.kind === "GET"), "a read is still in flight");
  let seen = pickedNames(t.body);
  assert.strictEqual(seen.length, 1);
  assert.ok(seen[0].includes("Yone line"), `the card still shows a pick the server no longer holds: ${seen[0]}`);
  while (srv.pending.length) {
    await srv.release("GET");
    seen = pickedNames(t.body);
    assert.strictEqual(seen.length, 1);
    assert.ok(seen[0].includes("Yone line"), `a read moved the card off the stored pick: ${seen[0]}`);
  }
});

test("S144-U-865: an older pick stored after a rollback never repaints over a pick made since", async () => {
  const { srv, t } = await mountGated();
  clickRow(t, "Yone line");
  await flush();
  clickRow(t, "KDA 4 + Arcanist 2");
  await flush();
  const i = srv.pending.findIndex((p) => p.kind === "POST");
  const older = srv.pending.splice(i, 1)[0];
  await srv.release("POST", true); // the newest is refused; rolled back to the stored pick
  assert.ok(pickedNames(t.body)[0].includes("Ahri line"));
  clickRow(t, "Yone line"); // the player picks again before the older POST answers
  await flush();
  const before = pickedNames(t.body);
  older.go();
  await flush();
  await flush();
  const seen = pickedNames(t.body);
  assert.strictEqual(seen.length, 1);
  assert.strictEqual(seen[0], before[0], "the card moved off the pick made since the rollback");
  // the third pick is now the card's owner: its refusal rolls back to the stored older pick
  await srv.release("POST", true);
  assert.ok(pickedNames(t.body)[0].includes("Yone line"), "rolled back to the stored older pick");
});

test("S144-U-865: a pick made after a rollback, then a third, keeps the newest when an older POST is stored", async () => {
  const { srv, t } = await mountGated();
  clickRow(t, "Yone line");
  await flush();
  clickRow(t, "KDA 4 + Arcanist 2");
  await flush();
  const i = srv.pending.findIndex((p) => p.kind === "POST");
  const older = srv.pending.splice(i, 1)[0];
  await srv.release("POST", true); // rollback to the stored pick
  clickRow(t, "KDA 4 + Arcanist 2"); // a new pick since the rollback, still out
  await flush();
  assert.ok(pickedNames(t.body)[0].includes("KDA 4"));
  older.go();
  await flush();
  await flush();
  const seen = pickedNames(t.body);
  assert.strictEqual(seen.length, 1);
  assert.ok(seen[0].includes("KDA 4"), `an older stored pick repainted over a pending newer pick: ${seen[0]}`);
});

// --- S144-U-866: a read that STARTS while a pick's POST is out, and the POST is then refused ----------
// (the cycle-808 verifier's unpinned interleaving: the S144-U-863 failed-POST test starts its read
// BEFORE the pick). The card shows exactly one pick at every step, never the refused one, and ends on
// the pick the server holds.

const onePick = (t, msg) => {
  const seen = pickedNames(t.body);
  assert.strictEqual(seen.length, 1, `${msg}: ${seen.length} rows pressed`);
  return seen[0];
};

test("S144-U-866: a read started during a POST that is then refused lands after the refusal on the stored pick", async () => {
  const { srv, t } = await mountGated();
  clickRow(t, "Yone line");
  await flush();
  t.render({ mode_key: "tft", tft_context: { phase: "match" } }); // a read starts while the POST is out
  assert.ok(onePick(t, "pending").includes("Yone line"), "the optimistic pick is painted");
  await srv.release("POST", true); // refused; the post-pick reload queues behind the read
  assert.ok(onePick(t, "after refusal").includes("Ahri line"), "rolled back to the stored pick");
  await srv.release("GET"); // the read made while the POST was out
  assert.ok(onePick(t, "after the in-flight read").includes("Ahri line"));
  await srv.release("GET"); // the queued read after the refusal
  assert.ok(onePick(t, "after the follow-up read").includes("Ahri line"));
  assert.strictEqual(srv.pending.length, 0, "no read left in flight");
  assert.deepStrictEqual(srv.posts, ["l-0be63f1a98"]);
  assert.strictEqual(srv.pick, "op-ahri-line", "the server never stored the refused pick");
});

test("S144-U-866: a read started during a POST that lands BEFORE the refusal keeps the pick, then the refusal rolls back", async () => {
  const { srv, t } = await mountGated();
  clickRow(t, "Yone line");
  await flush();
  t.render({ mode_key: "tft", tft_context: { phase: "match" } });
  await srv.release("GET"); // the read lands while the POST is still out: not trusted over the pick
  assert.ok(onePick(t, "read before refusal").includes("Yone line"), "a read made during the POST kept the pick");
  await srv.release("POST", true);
  assert.ok(onePick(t, "after refusal").includes("Ahri line"), "rolled back to the stored pick");
  await srv.release("GET"); // the post-pick read: the stored pick
  assert.ok(onePick(t, "after the follow-up read").includes("Ahri line"));
  assert.strictEqual(srv.pending.length, 0, "no read left in flight");
});

test("S144-U-866: a pick changed elsewhere while the refused POST was out is the card's pick once a read after it lands", async () => {
  const { srv, t } = await mountGated();
  clickRow(t, "Yone line");
  await flush();
  srv.pick = "c-5d21e8a0b4"; // the dashboard picks another comp while the overlay POST is out
  t.render({ mode_key: "tft", tft_context: { phase: "match" } }); // this read already carries it
  await srv.release("POST", true);
  assert.ok(!onePick(t, "after refusal").includes("Yone line"), "the refused pick is never shown as Selected");
  await srv.release("GET"); // the read made while the POST was out
  assert.ok(!onePick(t, "after the in-flight read").includes("Yone line"));
  await srv.release("GET"); // a clean read after the refusal is the truth
  assert.ok(onePick(t, "after the follow-up read").includes("KDA 4 + Arcanist 2"), "the clean read was not adopted");
  assert.strictEqual(srv.pending.length, 0, "no read left in flight");
});
