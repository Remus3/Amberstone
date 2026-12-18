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
  assert.match(list.innerHTML, />0\.612</);
  assert.match(list.innerHTML, /n=7/);
  assert.match(list.innerHTML, /57%<span class="ar-sep">\/<\/span>53%/);
  assert.match(list.innerHTML, /class="ar-syn pos" role="cell">\+1\.3</);
  assert.match(list.innerHTML, /class="ar-syn neg" role="cell">-1\.0</);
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
  assert.match(text(list.innerHTML), /^1 Pursuit of Haste Gold - - \/ - n=\?$/);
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
    assert.match(first, /<span class="ar-syn" role="cell"><\/span>/, `${String(syn)}: ${first}`);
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

// --- s189-S4: column header, table semantics, visible sample size ----------

const INDEX = readFileSync(new URL("../../index.html", import.meta.url), "utf8");

function block() {
  const at = INDEX.indexOf('id="ib-aug-reco-block"');
  const start = INDEX.lastIndexOf("<div", at);
  // The block ends with the meta line's </div> and then its own </div>.
  const meta = INDEX.indexOf('id="ib-aug-reco-meta"', at);
  const end = INDEX.indexOf("</div>", INDEX.indexOf("</div>", meta) + 6) + 6;
  return INDEX.slice(start, end);
}

function cells(rowHtml) {
  return (rowHtml.match(/role="cell"/g) || []).length;
}

test("s189-S4: the block carries a visible column header row with table roles", () => {
  const b = block();
  assert.match(b, /role="table"[^>]*aria-label="[^"]+"/, b);
  const head = b.match(/<div class="ar-head" role="row">([\s\S]*?)<\/div>/);
  assert.ok(head, "no .ar-head role=row header");
  const cols = [...head[1].matchAll(/role="columnheader"[^>]*>([^<]*)</g)].map((m) => m[1].trim());
  assert.deepStrictEqual(cols, ["#", "Augment", "Score", "You / prior", "Games", "Synergy"]);
  // Every header has a spoken name that says what the column means.
  for (const m of head[1].matchAll(/<span [^>]*role="columnheader"[^>]*>/g)) {
    if (!/aria-label="/.test(m[0])) {
      assert.match(m[0], /class="ar-(name|score)"/, `unnamed abbreviated header: ${m[0]}`);
    }
  }
  assert.match(b, /id="ib-aug-reco-list"[^>]*role="rowgroup"|role="rowgroup"[^>]*id="ib-aug-reco-list"/);
});

test("s189-S4: the augment block markup is 7-bit ASCII", () => {
  const b = block();
  const bad = [...b].findIndex((c) => c.charCodeAt(0) > 0x7e);
  assert.strictEqual(bad, -1, `non-ASCII char in the block at ${bad}: ${b.slice(bad - 20, bad + 5)}`);
});

test("s189-S4: every row is role=row with one role=cell per header column", async () => {
  const { m, list } = await setup();
  m.renderAugmentReco(payload());
  const parts = list.innerHTML.split('<div class="ar-row').slice(1);
  assert.strictEqual(parts.length, 2);
  for (const p of parts) {
    assert.match(p, /^[^>]*role="row"/, p);
    assert.strictEqual(cells(p), 6, p);
  }
});

test("s189-S4: the own sample size is visible text on every row", async () => {
  const { m, list } = await setup();
  m.renderAugmentReco(payload({ aug_reco: [ROW, { ...ROW, id: 3, name: "B", n_own: 12 }] }));
  const t = text(list.innerHTML);
  assert.match(t, /^1 Pursuit of Haste Gold 0\.612 57% \/ 53% n=7 \+1\.3 /, t);
  assert.match(t, / 2 B Gold 0\.612 57% \/ 53% n=12 \+1\.3$/, t);
  // The sample size is cell text, not a hover-only title attribute.
  assert.doesNotMatch(list.innerHTML, /title="[^"]*n=/);
});

test("s189-S4: a low-sample row is marked in text, not colour alone", async () => {
  const { m, list } = await setup();
  assert.strictEqual(m.LOW_SAMPLE_N, 5);
  m.renderAugmentReco(payload({
    aug_reco: [{ ...ROW, n_own: 0 }, { ...ROW, id: 2, n_own: 4 }, { ...ROW, id: 3, n_own: 5 }, { ...ROW, id: 4, n_own: [1] }],
  }));
  const parts = list.innerHTML.split('<div class="ar-row').slice(1).map(text);
  assert.match(parts[0], /n=0 low sample/, parts[0]);
  assert.match(parts[1], /n=4 low sample/, parts[1]);
  assert.doesNotMatch(parts[2], /low/, parts[2]);
  // An unknown sample size says so; it is not claimed low or high.
  assert.match(parts[3], /n=\?/, parts[3]);
  assert.doesNotMatch(parts[3], /low/, parts[3]);
  const raw = list.innerHTML.split('<div class="ar-row').slice(1);
  assert.match(raw[0], /^ is-top is-low"/);
  assert.match(raw[1], /^ is-low"/);
});

test("s189-S4: a sample-size-only change repaints; an identical payload does not", async () => {
  const { m, list } = await setup();
  m.renderAugmentReco(payload());
  const w0 = list.writes;
  m.renderAugmentReco(payload());
  assert.strictEqual(list.writes, w0, "identical payload rewrote the rows");
  m.renderAugmentReco(payload({ aug_reco: [{ ...ROW, n_own: 8 }, payload().aug_reco[1]] }));
  assert.strictEqual(list.writes, w0 + 1, "n_own 7 -> 8 did not repaint");
  assert.match(text(list.innerHTML), /n=8/);
  m.renderAugmentReco(payload({ aug_reco: [{ ...ROW, n_own: 8 }, payload().aug_reco[1]] }));
  assert.strictEqual(list.writes, w0 + 1, "identical payload after the change rewrote the rows");
});

// --- RM-2190: rarity in words, one score precision --------------------------

const RARITY_WORDS = {
  kSilver: "Silver", silver: "Silver", kGold: "Gold", gold: "Gold",
  kPrismatic: "Prismatic", prismatic: "Prismatic", kBronze: "Bronze", bronze: "Bronze",
  kEventChoice: "Event", EventChoice: "Event", event: "Event",
};

test("RM-2190: every known rarity is a visible word in the name cell, not colour alone", async () => {
  for (const [rarity, word] of Object.entries(RARITY_WORDS)) {
    const { m, list } = await setup();
    m.renderAugmentReco(payload({ aug_reco: [{ ...ROW, rarity }] }));
    const cell = list.innerHTML.match(/<span class="ar-name" role="cell"[\s\S]*?(?=<span class="ar-score")/)[0];
    assert.strictEqual(text(cell), `Pursuit of Haste ${word}`, rarity);
    // Visible text: never the screen-reader-only class or a hover title.
    assert.match(cell, new RegExp(`<span class="ar-rar-word">${word}</span>`), cell);
  }
});

test("RM-2190: a null or unknown rarity claims no tier word", async () => {
  for (const rarity of [null, undefined, "", "kPlatinum", "is-top hidden", 3, { a: 1 }, "constructor"]) {
    const { m, list } = await setup();
    m.renderAugmentReco(payload({ aug_reco: [{ ...ROW, rarity }] }));
    assert.doesNotMatch(list.innerHTML, /ar-rar-word/, `${String(rarity)}: ${list.innerHTML}`);
  }
});

test("RM-2190: every score prints three decimals", async () => {
  const cases = [[0.6234, "0.623"], [0.5, "0.500"], [0.57, "0.570"], [1, "1.000"], [0, "0.000"],
    [0.6239, "0.624"], [-0.0001, "0.000"], [-0.012, "-0.012"]];
  for (const [score, want] of cases) {
    const { m, list } = await setup();
    m.renderAugmentReco(payload({ aug_reco: [{ ...ROW, score }] }));
    const got = list.innerHTML.match(/class="ar-score" role="cell">([^<]*)</)[1];
    assert.strictEqual(got, want, String(score));
  }
});

test("RM-2190: a score change too small to print does not repaint; a printed one does", async () => {
  const { m, list } = await setup();
  m.renderAugmentReco(payload({ aug_reco: [{ ...ROW, score: 0.6121 }] }));
  const w = list.writes;
  m.renderAugmentReco(payload({ aug_reco: [{ ...ROW, score: 0.6123 }] }));
  assert.strictEqual(list.writes, w);
  m.renderAugmentReco(payload({ aug_reco: [{ ...ROW, score: 0.6133 }] }));
  assert.strictEqual(list.writes, w + 1);
});

// --- S144-T-1874: the module source is 7-bit ASCII -------------------------

test("S144-T-1874: augment_reco.js is 7-bit ASCII (the separator is an escape)", () => {
  const src = readFileSync(new URL("./augment_reco.js", import.meta.url));
  const bad = [...src].findIndex((b) => b > 0x7e || (b < 0x20 && b !== 0x0a));
  assert.strictEqual(bad, -1, `non-ASCII byte at offset ${bad}`);
});
