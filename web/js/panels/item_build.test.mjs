// web/js/panels/item_build.test.mjs
//
// ITEM BUILD panel (item_build.js) - owned / recommended tiles, the DS picks
// strip, the header variant label and the in-game build chooser. Run with
// `node --test`; the gated suite runs it through
// tests/test_web_panels_node_suite.py.
//
// Why it matters: main.js calls renderItemBuild(p) on every state envelope,
// BEFORE renderAugmentReco, renderMinimap and the Active Match feed, so a
// throw out of it aborts the rest of that tick. Every field it reads arrives
// over the WebSocket (coach payload) or from /api/loadout/list (variant files),
// so the page must not trust their shape.
//
// Every test imports a FRESH module instance (a distinct ?t= query) so the
// module-level caches (chooser state, header label cache) never leak between
// tests. The DOM is a minimal fake: enough of Element for what the panel
// builds (createElement / appendChild / insertBefore / remove / classList /
// dataset / innerHTML / textContent / querySelectorAll by class). ASCII only.

import test from "node:test";
import assert from "node:assert";
import { readFileSync } from "node:fs";

import { state } from "../lib/state.js";
import { ITEMS, ITEM_COSTS } from "../lib/items_index.js";
import { _dedupInflightClear } from "../lib/dedup_fetch.js";

ITEMS.version = "16.22.1";
ITEMS.byName = { infinityedge: "3031", bloodthirster: "3072", zhonyashourglass: "3157" };
ITEM_COSTS.byId = { "3031": 3400, "3072": 3400, "3157": 3250 };

// ---------------------------------------------------------------- fake DOM

class FakeEl {
  constructor(doc, tag = "div") {
    this._doc = doc;
    this.tagName = String(tag).toUpperCase();
    this.children = [];
    this.parentNode = null;
    this._id = "";
    this.className = "";
    this.dataset = {};
    this.title = "";
    this.hidden = false;
    this.src = "";
    this.alt = "";
    this.onerror = null;
    this.style = { props: {}, setProperty(k, v) { this.props[k] = v; } };
    this.listeners = {};
    this._text = "";
    this._html = "";
    this.htmlWrites = 0;
    const self = this;
    this.classList = {
      _set() { return new Set(String(self.className).split(/\s+/).filter(Boolean)); },
      add(c) { const s = this._set(); s.add(c); self.className = [...s].join(" "); },
      remove(c) { const s = this._set(); s.delete(c); self.className = [...s].join(" "); },
      contains(c) { return this._set().has(c); },
    };
  }
  get id() { return this._id; }
  set id(v) { this._id = String(v); this._doc.byId.set(this._id, this); }
  get textContent() {
    return this._text + this.children.map((c) => c.textContent).join("");
  }
  set textContent(v) { this.children = []; this._html = ""; this._text = String(v); }
  get innerHTML() { return this._html; }
  set innerHTML(v) {
    this.children = []; this._text = ""; this._html = String(v); this.htmlWrites += 1;
  }
  appendChild(c) {
    if (c.parentNode) c.remove();
    c.parentNode = this;
    this.children.push(c);
    return c;
  }
  insertBefore(c, ref) {
    if (c.parentNode) c.remove();
    c.parentNode = this;
    const i = ref ? this.children.indexOf(ref) : -1;
    if (i < 0) this.children.push(c); else this.children.splice(i, 0, c);
    return c;
  }
  get nextSibling() {
    if (!this.parentNode) return null;
    const sib = this.parentNode.children;
    return sib[sib.indexOf(this) + 1] || null;
  }
  remove() {
    if (this.parentNode) {
      const sib = this.parentNode.children;
      sib.splice(sib.indexOf(this), 1);
      this.parentNode = null;
    }
    if (this._id && this._doc.byId.get(this._id) === this) this._doc.byId.delete(this._id);
  }
  addEventListener(type, fn) { (this.listeners[type] ||= []).push(fn); }
  click() { for (const fn of this.listeners.click || []) fn({ type: "click" }); }
  descendants() {
    const out = [];
    for (const c of this.children) { out.push(c); out.push(...c.descendants()); }
    return out;
  }
  querySelectorAll(sel) {
    const want = String(sel).replace(/^\./, "");
    return this.descendants().filter((d) => d.classList.contains(want));
  }
}

// Every string the subtree would show or load: text, html, titles, srcs.
function allStrings(node) {
  const out = [node._text, node._html, node.title, node.src, node.alt];
  for (const d of node.descendants()) out.push(d._text, d._html, d.title, d.src, d.alt);
  return out.join(" | ");
}

const IDS = [
  "item-build", "ib-owned", "ib-recommended", "ib-ds-block", "ib-ds-picks",
  "ib-build-label", "ib-builds-block", "ib-build-list", "ib-builds-status",
];

function fakeDom() {
  const doc = {
    byId: new Map(),
    listeners: {},
    getElementById(id) { return this.byId.get(id) || null; },
    querySelector() { return null; },
    createElement(tag) { return new FakeEl(doc, tag); },
    addEventListener(type, fn) { (this.listeners[type] ||= []).push(fn); },
    dispatchEvent(ev) { for (const fn of this.listeners[ev.type] || []) fn(ev); },
  };
  const section = new FakeEl(doc, "section");
  const els = {};
  for (const id of IDS) {
    const e = new FakeEl(doc);
    e.id = id;
    els[id] = e;
  }
  section.appendChild(els["ib-recommended"]);
  globalThis.document = doc;
  const store = new Map();
  globalThis.localStorage = {
    getItem: (k) => (store.has(k) ? store.get(k) : null),
    setItem: (k, v) => { store.set(k, String(v)); },
  };
  return { doc, els, store };
}

// ------------------------------------------------------------ fake fetch

function resp(data, ok = true) {
  const r = { ok, json: async () => data, clone() { return r; } };
  return r;
}

function deferred() {
  let resolve, reject;
  const promise = new Promise((res, rej) => { resolve = res; reject = rej; });
  return { promise, resolve, reject };
}

function installFetch(handler) {
  const calls = [];
  globalThis.fetch = (url, init) => {
    let body = null;
    try { body = JSON.parse(init && init.body); } catch (_) { body = null; }
    const call = { url, init, body };
    calls.push(call);
    return handler(call);
  };
  return calls;
}

const flush = async () => {
  for (let i = 0; i < 8; i += 1) await new Promise((r) => setImmediate(r));
};

let _n = 0;
async function setup(fetchHandler) {
  _dedupInflightClear();
  const dom = fakeDom();
  const calls = installFetch(fetchHandler || (() => new Promise(() => {})));
  state.mode = "sr";
  _n += 1;
  const m = await import(`./item_build.js?t=${_n}`);
  return { ...dom, calls, m };
}

const LIST_TWO = {
  default: "sr-collapsed",
  variants: [{
    key: "sr-collapsed", label: "Collapsed", keystone: "Lethal Tempo",
    build_paths: [
      { key: "crit", label: "Crit", item_ids: [3031, 3072], items: ["Infinity Edge", "Bloodthirster"] },
      { key: "onhit", label: "On-Hit", item_ids: [3153, 3124], items: ["Botrk", "Rageblade"] },
    ],
  }],
};

const listCalls = (calls) => calls.filter((c) => c.url === "/api/loadout/list");
const applyCalls = (calls) => calls.filter((c) => c.url === "/api/loadout/apply");
const rowsOf = (els) => els["ib-build-list"].children;

// ------------------------------------------------------------ F1 chooser

test("F1: two loadout rows render (CHAMPS was never imported - every render threw)", async () => {
  const { els, m } = await setup(() => Promise.resolve(resp(LIST_TWO)));
  m.renderItemBuild({ champion: "Jinx" });
  await flush();
  const rows = rowsOf(els);
  assert.strictEqual(rows.length, 2);
  assert.deepStrictEqual(rows.map((r) => r.dataset.variant),
    ["sr-collapsed:crit", "sr-collapsed:onhit"]);
  assert.strictEqual(els["ib-builds-block"].hidden, false);
  assert.match(els["ib-builds-status"].textContent, /^ready - 2 builds$/);
  const imgs = rows[0].descendants().filter((d) => d.tagName === "IMG");
  assert.strictEqual(imgs.length, 2);
  assert.strictEqual(imgs[0].src, "/data/ddragon/16.22.1/img/item/3031.png");
});

// ------------------------------------------------------------ F2 injection

test("F2: a loadout item id never reaches innerHTML; a non-numeric id gets no image", async () => {
  const evil = {
    variants: [
      { key: "a", label: "A", item_ids: ['1" onerror="alert(1)', 3031] },
      { key: "b", label: "B", item_ids: [3072, "../../x"] },
    ],
  };
  const { els, m } = await setup(() => Promise.resolve(resp(evil)));
  m.renderItemBuild({ champion: "Jinx" });
  await flush();
  const rows = rowsOf(els);
  assert.strictEqual(rows.length, 2);
  const s = allStrings(els["ib-build-list"]);
  assert.ok(!/onerror/i.test(s), s);
  assert.ok(!s.includes(".."), s);
  const srcs = els["ib-build-list"].descendants().filter((d) => d.tagName === "IMG").map((d) => d.src);
  assert.deepStrictEqual(srcs, [
    "/data/ddragon/16.22.1/img/item/3031.png",
    "/data/ddragon/16.22.1/img/item/3072.png",
  ]);
});

test("F2: junk variant rows (null, no key, duplicate key, object label) are skipped or degraded", async () => {
  const junk = {
    variants: [
      null, "str", { label: "nokey" }, { key: { x: 1 } },
      { key: "a", label: { x: 1 }, keystone: 42, item_ids: "3031", item_names: "x" },
      { key: "a", label: "dup" },
      { key: "b", label: "B", build_paths: [null, { key: "p", label: ["x"] }] },
    ],
  };
  const { els, m } = await setup(() => Promise.resolve(resp(junk)));
  m.renderItemBuild({ champion: "Jinx" });
  await flush();
  const rows = rowsOf(els);
  assert.deepStrictEqual(rows.map((r) => r.dataset.variant), ["a", "b:p"]);
  const s = allStrings(els["ib-build-list"]);
  assert.ok(!s.includes("[object"), s);
  assert.ok(!s.includes("42"), s);
});

// ------------------------------------------------------------ F3 refetch storm

test("F3: a champion with fewer than 2 builds is fetched once, not on every tick", async () => {
  const one = { variants: [{ key: "only", label: "Only" }] };
  const { els, calls, m } = await setup(() => Promise.resolve(resp(one)));
  for (let i = 0; i < 6; i += 1) {
    _dedupInflightClear();
    m.renderItemBuild({ champion: "Jinx" });
    await flush();
  }
  assert.strictEqual(listCalls(calls).filter((c) => c.body && c.body.mode === "sr").length, 1);
  assert.strictEqual(els["ib-builds-block"].hidden, true);
});

test("F3: a failed list fetch retries after the backoff, not on every tick", async (t) => {
  let now = 1_000_000;
  t.mock.method(Date, "now", () => now);
  let fail = true;
  const { els, calls, m } = await setup(() => (fail
    ? Promise.reject(new Error("net"))
    : Promise.resolve(resp(LIST_TWO))));
  const chooserCalls = () => listCalls(calls).filter((c) => c.body && c.body.mode === "sr").length;
  for (let i = 0; i < 5; i += 1) {
    _dedupInflightClear();
    m.renderItemBuild({ champion: "Jinx" });
    await flush();
  }
  assert.strictEqual(chooserCalls(), 1);
  assert.strictEqual(els["ib-builds-block"].hidden, true);
  now += 31_000;
  fail = false;
  m.renderItemBuild({ champion: "Jinx" });
  await flush();
  assert.strictEqual(chooserCalls(), 2);
  assert.strictEqual(rowsOf(els).length, 2);
});

// ------------------------------------------------------------ F4 stale answers

test("F4: a list answer for the previous champion never paints over the current one", async () => {
  const pending = {};
  const { els, m } = await setup((c) => {
    if (c.body && c.body.mode === "sr") {
      pending[c.body.champion] = deferred();
      return pending[c.body.champion].promise;
    }
    return new Promise(() => {});
  });
  m.renderItemBuild({ champion: "Jinx" });
  await flush();
  m.renderItemBuild({ champion: "Ashe" });
  await flush();
  pending.Ashe.resolve(resp({ variants: [{ key: "ashe1", label: "A1" }, { key: "ashe2", label: "A2" }] }));
  await flush();
  pending.Jinx.resolve(resp(LIST_TWO));
  await flush();
  assert.deepStrictEqual(rowsOf(els).map((r) => r.dataset.variant), ["ashe1", "ashe2"]);
});

test("F4: a header label answer for the previous champion never overwrites the current label", async () => {
  const pending = {};
  const { els, m } = await setup((c) => {
    if (c.url === "/api/loadout/list" && c.body && c.body.mode === "aram") {
      pending[c.body.champion] = deferred();
      return pending[c.body.champion].promise;
    }
    return new Promise(() => {});
  });
  state.mode = "";
  m._updateItemBuildHeader("Jinx", "");
  m._updateItemBuildHeader("Ashe", "");
  pending.Ashe.resolve(resp({ default: "x", variants: [{ key: "x", label: "Ashe Build" }] }));
  await flush();
  pending.Jinx.resolve(resp({ default: "y", variants: [{ key: "y", label: "Jinx Build" }] }));
  await flush();
  assert.strictEqual(els["ib-build-label"].textContent, "Ashe \u00b7 Ashe Build");
});

test("F10: a header label that is not a string reads Build, and a failed label fetch is retried", async (t) => {
  let now = 5_000_000;
  t.mock.method(Date, "now", () => now);
  let mode = "fail";
  const { els, calls, m } = await setup((c) => {
    if (c.url !== "/api/loadout/list") return new Promise(() => {});
    if (mode === "fail") return Promise.reject(new Error("net"));
    if (mode === "obj") return Promise.resolve(resp({ variants: [{ key: "k", label: { x: 1 } }] }));
    return Promise.resolve(resp({ variants: [{ key: "k", label: "Crit" }] }));
  });
  m._updateItemBuildHeader("Jinx", "aram");
  await flush();
  assert.strictEqual(els["ib-build-label"].textContent, "Jinx \u00b7 Build");
  m._updateItemBuildHeader("Jinx", "aram");
  await flush();
  assert.strictEqual(listCalls(calls).length, 1);
  now += 31_000;
  mode = "ok";
  m._updateItemBuildHeader("Jinx", "aram");
  await flush();
  assert.strictEqual(listCalls(calls).length, 2);
  assert.strictEqual(els["ib-build-label"].textContent, "Jinx \u00b7 Crit");
  mode = "obj";
  m._updateItemBuildHeader("Kaisa", "aram");
  await flush();
  assert.strictEqual(els["ib-build-label"].textContent, "Kaisa \u00b7 Build");
  m._updateItemBuildHeader({ toString: () => "x" }, "aram");
  assert.strictEqual(els["ib-build-label"].textContent, "Recommended \u00b7 next to buy");
});

// ------------------------------------------------------------ F5 push

test("F5: a row click during an in-flight push is pushed after it, and wins the highlight", async () => {
  const applies = [];
  const { els, calls, m } = await setup((c) => {
    if (c.url === "/api/loadout/apply") { const d = deferred(); applies.push(d); return d.promise; }
    return Promise.resolve(resp(LIST_TWO));
  });
  m.renderItemBuild({ champion: "Jinx" });
  await flush();
  const [crit, onhit] = rowsOf(els);
  crit.click();
  await flush();
  onhit.click();
  await flush();
  assert.strictEqual(applyCalls(calls).length, 1);
  applies[0].resolve(resp({ ok: true, label: "Crit" }));
  await flush();
  assert.strictEqual(applyCalls(calls).length, 2);
  assert.strictEqual(applyCalls(calls)[1].body.variant, "sr-collapsed:onhit");
  applies[1].resolve(resp({ ok: true, label: { x: 1 } }));
  await flush();
  assert.ok(onhit.classList.contains("selected"));
  assert.ok(!crit.classList.contains("selected"));
  assert.strictEqual(els["ib-builds-status"].textContent, "\u2713 sr-collapsed:onhit");
});

test("F5: a hung push is given up after the timeout instead of pinning 'pushing...'", async (t) => {
  t.mock.timers.enable({ apis: ["setTimeout"] });
  const { els, calls, m } = await setup((c) => {
    if (c.url === "/api/loadout/apply") {
      return new Promise((_, rej) => {
        const sig = c.init && c.init.signal;
        if (sig) sig.addEventListener("abort", () => rej(new Error("abort")));
      });
    }
    return new Promise(() => {});
  });
  m._ibPushItems("Jinx", "v1", "sr");
  assert.strictEqual(els["ib-builds-status"].textContent, "pushing...");
  t.mock.timers.tick(m.IB_PUSH_TIMEOUT_MS + 1);
  await flush();
  assert.strictEqual(els["ib-builds-status"].textContent, "push failed");
  m._ibPushItems("Jinx", "v2", "sr");
  assert.strictEqual(applyCalls(calls).length, 2);
});

test("F5: a push answer without ok === true is a failure", async () => {
  const { els, m } = await setup(() => Promise.resolve(resp({ ok: "yes" })));
  m._ibPushItems("Jinx", "v1", "sr");
  await flush();
  assert.strictEqual(els["ib-builds-status"].textContent, "push failed");
});

// ------------------------------------------------------------ F6 tiles

test("F6: inherited-key item names render as themselves, never as Object.prototype members", async () => {
  const { els, m } = await setup();
  m.renderItemTiles(els["ib-owned"], ["constructor", "toString", "__proto__"], { reasons: {} });
  const s = allStrings(els["ib-owned"]);
  assert.ok(!/function|native code|\[object/.test(s), s);
  const names = els["ib-owned"].querySelectorAll(".item-name").map((n) => n.textContent);
  assert.deepStrictEqual(names, ["constructor", "toString", "__proto__"]);
});

test("F6: a non-finite or negative gold count prints no NaN / Infinity caption", async () => {
  const { els, m } = await setup();
  for (const gold of [NaN, Infinity, -Infinity, -500]) {
    m.renderItemTiles(els["ib-recommended"], ["Infinity Edge"], { withArrows: true, currentGold: gold });
    const s = allStrings(els["ib-recommended"]);
    assert.ok(!/NaN|need -|need Infinity/.test(s), `${gold}: ${s}`);
    const tile = els["ib-recommended"].children[0];
    assert.ok(!/NaN/.test(String(tile.style.props["--buy-pct"])), String(gold));
  }
  m.renderItemTiles(els["ib-recommended"], ["Infinity Edge"], { withArrows: true, currentGold: 1400 });
  assert.match(allStrings(els["ib-recommended"]), /need 2000/);
});

test("F6: a non-string reason is not a tooltip part", async () => {
  const { els, m } = await setup();
  m.renderItemTiles(els["ib-recommended"], ["Infinity Edge"], {
    withArrows: true, reasons: { "Infinity Edge": { x: 1 } },
  });
  assert.ok(!allStrings(els["ib-recommended"]).includes("[object"));
});

// ------------------------------------------------------------ F7 payload lists

test("F7: non-string names in sr_items / item_build never become tiles", async () => {
  const { els, m } = await setup();
  m.renderItemBuild({
    sr_items: [{ next: true, name: { x: 1 } }, { next: true, name: null },
      { next: true, name: "Infinity Edge" }, null, 5],
  });
  const names = els["ib-recommended"].querySelectorAll(".item-name").map((n) => n.textContent);
  assert.deepStrictEqual(names, ["Infinity Edge"]);
  m.renderItemBuild({ item_build: [{ x: 1 }, "Bloodthirster"], items_display: [{ y: 2 }] });
  const s = allStrings(els["ib-recommended"]) + allStrings(els["ib-owned"]);
  assert.ok(!s.includes("[object"), s);
});

test("F7: a null / non-object payload never throws", async () => {
  const { m } = await setup();
  for (const p of [null, undefined, "x", 5, []]) m.renderItemBuild(p);
});

// ------------------------------------------------------------ F8 DS picks

test("F8: junk DS pick rows are skipped, a non-finite gold is not printed, and no repaint on a same payload", async () => {
  const { els, m } = await setup();
  const picks = [null, "str", { name: { x: 1 } },
    { name: "Infinity Edge", delta_dps: 42, gold: "1e400" }];
  m.renderItemBuild({ daemon_slayer_picks: picks });
  const html = els["ib-ds-picks"].innerHTML;
  assert.strictEqual((html.match(/ds-chip/g) || []).length, 1, html);
  assert.ok(!/Infinityg|NaN|\[object/.test(html), html);
  assert.strictEqual(els["ib-ds-block"].hidden, false);
  const w = els["ib-ds-picks"].htmlWrites;
  m.renderItemBuild({ daemon_slayer_picks: picks });
  assert.strictEqual(els["ib-ds-picks"].htmlWrites, w);
  m.renderItemBuild({ daemon_slayer_picks: [null] });
  assert.strictEqual(els["ib-ds-block"].hidden, true);
});

// ------------------------------------------------------------ F11 cue line

test("F11: a non-string cue or provenance never prints [object Object]", async () => {
  const { els, m } = await setup();
  m.renderItemBuild({
    item_build: "Infinity Edge",
    item_interaction_cues: { "Infinity Edge": { x: 1 } },
    item_interaction_provenance: { y: 2 },
  });
  const line = els["ib-recommended"].nextSibling;
  assert.ok(line && line.id === "ib-next-cue");
  assert.ok(!allStrings(line).includes("[object"), allStrings(line));
});

// ------------------------------------------------------------ F13 source

test("F13: the module source is 7-bit ASCII and imports nothing it does not use", () => {
  const src = readFileSync(new URL("./item_build.js", import.meta.url), "utf8");
  assert.ok(/^[\x00-\x7f]*$/.test(src), "non-ASCII byte in item_build.js");
  assert.ok(!src.includes("isArenaPayload"), "dead isArenaPayload import / call");
});

test("F13: the rendered glyphs are unchanged by the escape rewrite", async () => {
  const { els, m } = await setup();
  m.renderItemTiles(els["ib-recommended"], ["Infinity Edge", "Bloodthirster"], { withArrows: true });
  const arrows = els["ib-recommended"].querySelectorAll(".item-arrow").map((a) => a.textContent);
  assert.deepStrictEqual(arrows, ["\u2192"]);
  m._updateItemBuildHeader("", "sr");
  assert.strictEqual(els["ib-build-label"].textContent, "Recommended \u00b7 next to buy");
});

// ------------------------------------------------------------ F9 late costs

test("F9: a cost that lands after the first render repaints the gold caption", async () => {
  const { els, m } = await setup();
  const saved = ITEM_COSTS.byId;
  ITEM_COSTS.byId = {};
  try {
    m.renderItemTiles(els["ib-recommended"], ["Infinity Edge"], { withArrows: true, currentGold: 400 });
    assert.ok(!/need/.test(allStrings(els["ib-recommended"])));
    ITEM_COSTS.byId = { "3031": 3400 };
    m.renderItemTiles(els["ib-recommended"], ["Infinity Edge"], { withArrows: true, currentGold: 400 });
    assert.match(allStrings(els["ib-recommended"]), /need 3000/);
  } finally {
    ITEM_COSTS.byId = saved;
  }
});

test("F2: a dropped junk id never shifts the next item's name onto the wrong icon", async () => {
  const list = {
    variants: [
      { key: "a", label: "A", item_ids: ["bad", 3031], item_names: ["Junk", "Infinity Edge"] },
      { key: "b", label: "B", item_ids: [3072], item_names: ["Bloodthirster"] },
    ],
  };
  const { els, m } = await setup(() => Promise.resolve(resp(list)));
  m.renderItemBuild({ champion: "Jinx" });
  await flush();
  const cells = rowsOf(els)[0].querySelectorAll(".cs-build-item");
  assert.strictEqual(cells.length, 1);
  assert.match(cells[0].title, /^Infinity Edge/);
});

test("F3: rows hidden by a tick in another mode come back without a refetch", async () => {
  const { els, calls, m } = await setup(() => Promise.resolve(resp(LIST_TWO)));
  m.renderItemBuild({ champion: "Jinx" });
  await flush();
  assert.strictEqual(els["ib-builds-block"].hidden, false);
  state.mode = "client";
  m.renderItemBuild({ champion: "Jinx" });
  assert.strictEqual(els["ib-builds-block"].hidden, true);
  state.mode = "sr";
  _dedupInflightClear();
  const before = listCalls(calls).filter((c) => c.body && c.body.mode === "sr").length;
  m.renderItemBuild({ champion: "Jinx" });
  await flush();
  assert.strictEqual(els["ib-builds-block"].hidden, false);
  assert.strictEqual(listCalls(calls).filter((c) => c.body && c.body.mode === "sr").length, before);
  assert.strictEqual(rowsOf(els).length, 2);
});

test("F2: _ibRenderRows called directly never puts a raw id into an image URL", async () => {
  const { els, m } = await setup();
  m._ibRenderRows([
    { key: "a", item_ids: ['1" onerror="x', "../y", 3031], item_names: ["J1", "J2", "IE"] },
    null,
    { key: "b", item_ids: [3072] },
  ], "a");
  const rows = rowsOf(els);
  assert.deepStrictEqual(rows.map((r) => r.dataset.variant), ["a", "b"]);
  const srcs = els["ib-build-list"].descendants().filter((d) => d.tagName === "IMG").map((d) => d.src);
  assert.deepStrictEqual(srcs, [
    "/data/ddragon/16.22.1/img/item/3031.png",
    "/data/ddragon/16.22.1/img/item/3072.png",
  ]);
});

test("F2: junk ids never use up the four icon slots of a row", async () => {
  const list = {
    variants: [
      { key: "a", label: "A", item_ids: ["w", "x", "y", "z", 3031] },
      { key: "b", label: "B", item_ids: [3072] },
    ],
  };
  const { els, m } = await setup(() => Promise.resolve(resp(list)));
  m.renderItemBuild({ champion: "Jinx" });
  await flush();
  assert.strictEqual(rowsOf(els)[0].querySelectorAll(".cs-build-item").length, 1);
});

test("F7: an over-long sr_items name is not a tile", async () => {
  const { els, m } = await setup();
  m.renderItemBuild({
    sr_items: [{ next: true, name: "x".repeat(100) }, { next: true, name: "Bloodthirster" }],
  });
  const names = els["ib-recommended"].querySelectorAll(".item-name").map((n) => n.textContent);
  assert.deepStrictEqual(names, ["Bloodthirster"]);
});

test("S144-U-632: a hung list request does not pin the header label's retry", async (t) => {
  t.mock.timers.enable({ apis: ["setTimeout", "Date"], now: 5_000_000 });
  let hang = true;
  const { els, calls, m } = await setup((c) => {
    if (c.url !== "/api/loadout/list" || hang) return new Promise(() => {});
    return Promise.resolve(resp({ variants: [{ key: "k", label: "Crit" }] }));
  });
  m._updateItemBuildHeader("Jinx", "aram");
  await flush();
  assert.strictEqual(listCalls(calls).length, 1);
  t.mock.timers.tick(8000);  // LIST_TIMEOUT_MS: the label fetch gives up
  await flush();
  assert.strictEqual(els["ib-build-label"].textContent, "Jinx \u00b7 Build");
  t.mock.timers.tick(31_000);  // past LIST_RETRY_MS
  hang = false;
  m._updateItemBuildHeader("Jinx", "aram");
  await flush();
  assert.strictEqual(listCalls(calls).length, 2,
    "the retry joined the still-pending hung request instead of asking again");
  assert.strictEqual(els["ib-build-label"].textContent, "Jinx \u00b7 Crit");
});

test("S144-U-660: a TFT coach's items advice never becomes owned tiles, and clears a League strip", async () => {
  const { els, m } = await setup();
  m.renderItemBuild({ items_display: "Infinity Edge, Bloodthirster" });
  assert.strictEqual(els["ib-owned"].querySelectorAll(".item-tile").length, 2);
  // The real TFT row's `items` field (session 134 QA recorder, stage 3-5).
  m.renderItemBuild({
    mode: "tft",
    items: "BF Sword+Guinsoos on Yunara (AP carry), Bramble on Diana (tank), Guinsoos on Karma (support)",
    item_build: ["Infinity Edge"],
  });
  assert.strictEqual(els["ib-owned"].querySelectorAll(".item-tile").length, 0);
  assert.strictEqual(els["ib-recommended"].querySelectorAll(".item-tile").length, 0);
  const s = allStrings(els["ib-owned"]) + allStrings(els["ib-recommended"]);
  assert.ok(!/Yunara|Diana|Karma|carry|tank|support/.test(s), s);
  // A League payload after it still paints (the gate reads the payload, not a latch).
  m.renderItemBuild({ items_display: "Zhonya's Hourglass" });
  assert.strictEqual(els["ib-owned"].querySelectorAll(".item-tile").length, 1);
});
