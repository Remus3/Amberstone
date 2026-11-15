// web/js/panels/augment_reco.test.mjs
//
// In-game Arena / Mayhem augment recommendation block (#ib-aug-reco-block) -
// payload shape checks and the repaint gate. Run with `node --test`; the
// gated suite runs it through tests/test_web_panels_node_suite.py.
//
// Why it matters: main.js calls renderAugmentReco(p) in the middle of its
// state handler, after renderItemBuild and BEFORE renderMinimap and the
// Active Match feed. A throw out of this renderer aborts everything after it
// on that tick, so a junk row must degrade to "not shown", never throw. The
// payload is stamped by coaches/arena_coach.py _augment_recommendation and by
// the ARAM coach in a Mayhem game; it reaches the page over the WebSocket like
// every other field, so the page must not trust its shape.
//
// Every test imports a FRESH module instance (a distinct ?t= query) so the
// module-level repaint signature never leaks between tests.

import test from "node:test";
import assert from "node:assert";
import { readFileSync } from "node:fs";

let _n = 0;
async function fresh() {
  _n += 1;
  return import(`./augment_reco.js?t=${_n}`);
}

class StubEl {
  constructor() {
    this.hidden = true;
    this.textContent = "";
    this.writes = 0;
    let html = "";
    Object.defineProperty(this, "innerHTML", {
      configurable: true,
      get: () => html,
      set: (v) => { html = String(v); this.writes += 1; },
    });
    const set = new Set();
    this.classList = {
      add: (c) => set.add(c),
      remove: (c) => set.delete(c),
      toggle: (c, on) => (on ? set.add(c) : set.delete(c)),
      contains: (c) => set.has(c),
    };
  }
}

const IDS = ["ib-aug-reco-block", "ib-aug-reco-top", "ib-aug-reco-list", "ib-aug-reco-meta"];

function fakeDom(omit = []) {
  const els = {};
  for (const id of IDS) if (!omit.includes(id)) els[id] = new StubEl();
  globalThis.document = { getElementById: (id) => els[id] || null };
  return {
    block: els["ib-aug-reco-block"],
    top: els["ib-aug-reco-top"],
    list: els["ib-aug-reco-list"],
    meta: els["ib-aug-reco-meta"],
  };
}

async function setup(omit = []) {
  const dom = fakeDom(omit);
  const m = await fresh();
  return { ...dom, m };
}

const ROW = {
  id: 101, name: "Pursuit of Haste", rarity: "kGold", score: 0.6123,
  conf: 0.4, n_own: 7, ext_wr: 0.531, own_wr: 0.571, syn: 0.0125,
};

function payload(over = {}) {
  return {
    aug_reco: [ROW, { ...ROW, id: 102, name: "Second", score: 0.5, syn: -0.01 }],
    aug_reco_top: "Pursuit of Haste",
    aug_reco_conf: 0.4,
    aug_reco_mode: "mayhem",
    aug_reco_stage: 2,
    aug_reco_n_matches: 7,
    aug_reco_external: true,
    augment_select: true,
    ...over,
  };
}

function text(html) {
  return html.replace(/<[^>]+>/g, " ").replace(/\s+/g, " ").trim();
}

function rows(html) {
  return (html.match(/class="ar-row/g) || []).length;
}

const JUNK = /NaN|Infinity|undefined|\[object |null/;

// --- characterization (behaviour that must survive the rewrite) -----------

test("a well-formed payload renders the headline, rows and meta line", async () => {
  const { m, block, top, list, meta } = await setup();
  m.renderAugmentReco(payload());
  assert.strictEqual(block.hidden, false);
  assert.ok(block.classList.contains("is-active"));
  assert.match(top.innerHTML, /PICK NOW/);
  assert.match(top.innerHTML, /Pursuit of Haste/);
  assert.match(top.innerHTML, /conf 40%/);
  assert.strictEqual(rows(list.innerHTML), 2);
  assert.match(list.innerHTML, /class="ar-rar gold"/);
  assert.match(list.innerHTML, />0\.6123</);
  assert.match(list.innerHTML, /n=7/);
  assert.match(list.innerHTML, /57%<span class="ar-sep">\/<\/span>53%/);
  assert.match(list.innerHTML, /class="ar-syn pos">\+1\.3</);
  assert.match(list.innerHTML, /class="ar-syn neg">-1\.0</);
  assert.strictEqual(meta.textContent,
    "mayhem \u00b7 stage 2 \u00b7 7 own games \u00b7 external prior");
});

test("no aug_reco hides the block; not-selecting reads TOP PICK", async () => {
  const { m, block, top } = await setup();
  m.renderAugmentReco(payload({ augment_select: false }));
  assert.match(top.innerHTML, /TOP PICK/);
  assert.ok(!block.classList.contains("is-active"));
  m.renderAugmentReco({ aug_reco: [] });
  assert.strictEqual(block.hidden, true);
  m.renderAugmentReco(null);
  assert.strictEqual(block.hidden, true);
});

test("an identical payload does not rewrite the rows (repaint gate)", async () => {
  const { m, list } = await setup();
  m.renderAugmentReco(payload());
  const w = list.writes;
  m.renderAugmentReco(payload());
  assert.strictEqual(list.writes, w);
});

test("at most five rows render, the first flagged is-top", async () => {
  const { m, list } = await setup();
  const many = Array.from({ length: 8 }, (_, i) => ({ ...ROW, id: i + 1, name: `A${i}` }));
  m.renderAugmentReco(payload({ aug_reco: many }));
  assert.strictEqual(rows(list.innerHTML), 5);
  assert.strictEqual((list.innerHTML.match(/is-top/g) || []).length, 1);
});

test("a null rarity renders no pip", async () => {
  const { m, list } = await setup();
  m.renderAugmentReco(payload({ aug_reco: [{ ...ROW, rarity: null }] }));
  assert.ok(!list.innerHTML.includes("ar-rar"), list.innerHTML);
});

// --- S144-T-1868: one junk row must not throw the whole state tick ---------

test("S144-T-1868: a null / non-object row never throws and is skipped", async () => {
  const { m, block, list } = await setup();
  assert.doesNotThrow(() => m.renderAugmentReco(payload({ aug_reco: [null, ROW, "str", 42, [1]] })));
  assert.strictEqual(block.hidden, false);
  assert.strictEqual(rows(list.innerHTML), 1);
  assert.match(list.innerHTML, /Pursuit of Haste/);
});

test("S144-T-1868: an all-junk row list hides the block instead of a row of ?", async () => {
  const { m, block } = await setup();
  m.renderAugmentReco(payload());
  assert.strictEqual(block.hidden, false);
  assert.doesNotThrow(() => m.renderAugmentReco(payload({ aug_reco: [null, "x", 3] })));
  assert.strictEqual(block.hidden, true);
});

test("S144-T-1868: junk rows do not use up the five-row cap", async () => {
  const { m, block, list } = await setup();
  const good = Array.from({ length: 6 }, (_, i) => ({ ...ROW, id: i + 1, name: `G${i}` }));
  m.renderAugmentReco(payload({ aug_reco: [null, null, null, null, null, ...good] }));
  assert.strictEqual(block.hidden, false);
  assert.strictEqual(rows(list.innerHTML), 5);
  assert.match(text(list.innerHTML), /^1 G0 /);
});

test("S144-T-1868: a missing sub-element never throws", async () => {
  for (const id of ["ib-aug-reco-top", "ib-aug-reco-list", "ib-aug-reco-meta"]) {
    const { m } = await setup([id]);
    assert.doesNotThrow(() => m.renderAugmentReco(payload()), id);
  }
});

// --- S144-T-1869: the repaint gate must cover every rendered field ---------

test("S144-T-1869: a changed win-rate / sample / rarity / name repaints the rows", async () => {
  const cases = [
    { own_wr: 0.1 }, { ext_wr: 0.2 }, { n_own: 99 }, { rarity: "kSilver" },
  ];
  for (const change of cases) {
    const { m, list } = await setup();
    m.renderAugmentReco(payload());
    const before = list.innerHTML;
    m.renderAugmentReco(payload({ aug_reco: [{ ...ROW, ...change }, payload().aug_reco[1]] }));
    assert.notStrictEqual(list.innerHTML, before, JSON.stringify(change));
  }
  // A non-top row's name is not in the headline, so only the row sig catches it.
  const { m, list } = await setup();
  m.renderAugmentReco(payload());
  m.renderAugmentReco(payload({ aug_reco: [ROW, { ...payload().aug_reco[1], name: "Renamed" }] }));
  assert.match(list.innerHTML, /Renamed/);
});

// --- S144-T-1870: junk numbers never print NaN / Infinity / [object] -------

test("S144-T-1870: junk row numbers read '-', never NaN% / Infinity% / [object Object]", async () => {
  const { m, list } = await setup();
  m.renderAugmentReco(payload({
    aug_reco: [{ ...ROW, own_wr: "x", ext_wr: Infinity, score: {}, n_own: [1], syn: "abc" }],
  }));
  assert.doesNotMatch(list.innerHTML, JUNK, list.innerHTML);
  assert.match(text(list.innerHTML), /^1 Pursuit of Haste - - \/ -$/);
  assert.match(list.innerHTML, /n=\?/);
});

test("S144-T-1870: an out-of-range win-rate reads '-', not 150% or -20%", async () => {
  const { m, list } = await setup();
  m.renderAugmentReco(payload({ aug_reco: [{ ...ROW, own_wr: 1.5, ext_wr: -0.2 }] }));
  assert.doesNotMatch(list.innerHTML, /150%|-20%/);
  assert.match(list.innerHTML, /-<span class="ar-sep">\/<\/span>-/);
});

test("S144-T-1870: a bool or numeric-string win-rate is not a number", async () => {
  const { m, list } = await setup();
  m.renderAugmentReco(payload({ aug_reco: [{ ...ROW, own_wr: true, ext_wr: "0.5" }] }));
  assert.doesNotMatch(list.innerHTML, /100%|50%/);
});

test("S144-T-1870: junk confidence reads 'conf -', never NaN% or 350%", async () => {
  for (const conf of ["z", 3.5, -1, {}, Infinity, true]) {
    const { m, top } = await setup();
    m.renderAugmentReco(payload({ aug_reco_conf: conf }));
    assert.match(top.innerHTML, /conf -</, `${String(conf)} -> ${top.innerHTML}`);
  }
  const { m, top } = await setup();
  m.renderAugmentReco(payload({ aug_reco_conf: undefined }));
  assert.match(top.innerHTML, /conf -</);
});

test("S144-T-1870: junk meta fields are dropped, never [object Object] / -2 own games", async () => {
  const { m, meta } = await setup();
  m.renderAugmentReco(payload({
    aug_reco_mode: {}, aug_reco_stage: { a: 1 }, aug_reco_n_matches: -2,
  }));
  assert.doesNotMatch(meta.textContent, JUNK, meta.textContent);
  assert.doesNotMatch(meta.textContent, /-2|stage/);
  assert.strictEqual(meta.textContent, "? \u00b7 external prior");
  for (const stage of [0, 2.5, "3", true, NaN]) {
    const r = await setup();
    r.m.renderAugmentReco(payload({ aug_reco_stage: stage }));
    assert.doesNotMatch(r.meta.textContent, /stage/, String(stage));
  }
  for (const n of [1.5, "3", {}, NaN]) {
    const r = await setup();
    r.m.renderAugmentReco(payload({ aug_reco_n_matches: n }));
    assert.doesNotMatch(r.meta.textContent, /own game/, String(n));
  }
  const one = await setup();
  one.m.renderAugmentReco(payload({ aug_reco_n_matches: 1, aug_reco_external: false }));
  assert.strictEqual(one.meta.textContent, "mayhem \u00b7 stage 2 \u00b7 1 own game \u00b7 own-only");
  const zero = await setup();
  zero.m.renderAugmentReco(payload({ aug_reco_n_matches: 0 }));
  assert.match(zero.meta.textContent, /0 own games/);
});

// --- S144-T-1871: the synergy cell -----------------------------------------

test("S144-T-1871: junk synergy renders blank, never NaN / +Infinity", async () => {
  for (const syn of ["abc", Infinity, -Infinity, {}, true, "0.05"]) {
    const { m, list } = await setup();
    m.renderAugmentReco(payload({ aug_reco: [{ ...ROW, syn }, { ...ROW, id: 7, syn: 0.02 }] }));
    assert.doesNotMatch(list.innerHTML, JUNK, String(syn));
    const first = list.innerHTML.split('class="ar-row')[1];
    assert.match(first, /<span class="ar-syn"><\/span>/, `${String(syn)}: ${first}`);
  }
});

test("S144-T-1871: a synergy that rounds to 0.0 renders blank, not +0.0 / -0.0", async () => {
  const { m, list } = await setup();
  m.renderAugmentReco(payload({
    aug_reco: [{ ...ROW, syn: -0.0004 }, { ...ROW, id: 5, syn: 0.0004 }, { ...ROW, id: 6, syn: 0.02 }],
  }));
  assert.doesNotMatch(list.innerHTML, /[+-]0\.0</, list.innerHTML);
  assert.match(list.innerHTML, /\+2\.0</);
});

test("the synergy column only shows signed cells for non-zero synergy", async () => {
  const { m, list } = await setup();
  const r = Array.from({ length: 6 }, (_, i) => ({ ...ROW, id: i + 1, syn: i === 5 ? 0.05 : 0 }));
  m.renderAugmentReco(payload({ aug_reco: r }));
  assert.doesNotMatch(list.innerHTML, /ar-syn (pos|neg)/);
});

// --- S144-T-1872: names --------------------------------------------------

test("S144-T-1872: a non-string name falls back to the id, never [object Object]", async () => {
  const { m, list, top } = await setup();
  m.renderAugmentReco(payload({
    aug_reco: [{ ...ROW, name: { x: 1 } }, { ...ROW, id: { y: 2 }, name: ["a"] }, { ...ROW, id: 9, name: "  " }],
    aug_reco_top: ["a"],
  }));
  assert.doesNotMatch(list.innerHTML + top.innerHTML, JUNK, list.innerHTML);
  assert.match(text(list.innerHTML), /^1 101 /);
  assert.match(text(list.innerHTML), / 2 \? /);
  assert.match(text(list.innerHTML), / 3 9 /);
  assert.match(top.innerHTML, /ar-top-name">101</);
});

test("S144-T-1872: a blank / junk aug_reco_top falls back to the first shown row", async () => {
  for (const t of ["", "   ", null, 5, {}]) {
    const { m, top } = await setup();
    m.renderAugmentReco(payload({ aug_reco: [null, ROW], aug_reco_top: t }));
    assert.match(top.innerHTML, /ar-top-name">Pursuit of Haste</, String(t));
  }
});

test("S144-T-1872: names are still HTML-escaped", async () => {
  const { m, list, top } = await setup();
  const xss = '<img src=x onerror=alert(1)>"';
  m.renderAugmentReco(payload({ aug_reco: [{ ...ROW, name: xss }], aug_reco_top: xss }));
  assert.doesNotMatch(list.innerHTML + top.innerHTML, /<img/);
  assert.match(list.innerHTML, /title="&lt;img src=x onerror=alert\(1\)&gt;&quot;"/);
});

// --- S144-T-1873: rarity class ---------------------------------------------

test("S144-T-1873: an unknown rarity keeps the neutral pip, never a raw class token", async () => {
  for (const rarity of ["is-top hidden", "kPlatinum", 3, { a: 1 }]) {
    const { m, list } = await setup();
    m.renderAugmentReco(payload({ aug_reco: [{ ...ROW, rarity }] }));
    assert.match(list.innerHTML, /<i class="ar-rar"><\/i>/, `${String(rarity)}: ${list.innerHTML}`);
    assert.doesNotMatch(list.innerHTML, /ar-rar (is-top|hidden|kplatinum|3|\[object)/);
  }
});

// --- S144-T-1874: the module source is 7-bit ASCII -------------------------

test("S144-T-1874: augment_reco.js is 7-bit ASCII (the separator is an escape)", () => {
  const src = readFileSync(new URL("./augment_reco.js", import.meta.url));
  const bad = [...src].findIndex((b) => b > 0x7e || (b < 0x20 && b !== 0x0a));
  assert.strictEqual(bad, -1, `non-ASCII byte at offset ${bad}`);
});
