// web/js/panels/personal_build.test.mjs
//
// S144-T-2955..2959: true-audit of the Champ Select "Your best build" card
// (web/js/panels/personal_build.js, GET /api/personal-build).
// tests/test_personal_build_panel_dom.py greps the wiring and
// tests/snapshot_panels/test_personal_build_retry_s144u639.py drives the
// retry path in a browser; these drive renderPersonalBuild and the cache
// under node, so the repaint gate, the advice line and the junk handling are
// pinned by behaviour. Synthetic payloads only (RM-906).
//
// The module keeps module state, so every test imports a fresh instance
// through a query string.
//
// ASCII only. Run with `node --test`.

import test from "node:test";
import assert from "node:assert";

// items_index.js loads its tables at import; nothing is served here.
globalThis.window = globalThis.window || { dispatchEvent() {} };
globalThis.fetch = async () => ({ ok: false, body: null });

const { ITEMS } = await import("../lib/items_index.js");

let _n = 0;
async function freshModule() {
  _n += 1;
  return import(`./personal_build.js?case=${_n}`);
}

class FakeBlock {
  constructor(id = "csv-personal-build") {
    this.id = id;
    this.hidden = true;
    this.writes = 0;
    this._html = "";
  }
  set innerHTML(v) { this.writes += 1; this._html = String(v); }
  get innerHTML() { return this._html; }
}

function item(id, name, lift, extra) {
  return Object.assign({
    item_id: id, name, games: 20, wins: 11, win_rate: 0.55,
    adj_win_rate: 0.5 + lift, lift, is_boots: false,
  }, extra || {});
}

function payload(extra) {
  return Object.assign({
    champion: "Jinx", champion_id: 222, mode: "sr", games: 42,
    win_rate: 0.5, baseline_win_rate: 0.5, confidence: "ok",
    items: [item(3031, "Infinity Edge", 0.08), item(3094, "Rapid Firecannon", 0.02)],
    most_common_build: [3031], source: "rewind_history.db",
  }, extra || {});
}

const insightOf = (html) => {
  const m = /<div class="pbw-insight" data-kind="([^"]*)">([^<]*)<\/div>/.exec(html);
  return m ? { kind: m[1], text: m[2] } : null;
};
const rowNames = (html) =>
  [...html.matchAll(/pbw-row-name">([^<]*)</g)].map((m) => m[1]);
// The usual line's text: each name is its own pbw-usual-item part carrying
// its comma (S144-U-1022), so the markup is dropped before the compare.
const usualOf = (html) => {
  const m = /pbw-usual-label">Usual<\/span> (.*?)<\/div>/.exec(html);
  return m ? m[1].replace(/<[^>]*>/g, "") : null;
};

// ---------------------------------------------------------------- characterization

test("a good payload paints head, rows, usual line and insight", async () => {
  const m = await freshModule();
  const b = new FakeBlock();
  m.renderPersonalBuild(b, payload());
  assert.strictEqual(b.hidden, false);
  assert.match(b.innerHTML, /Jinx: items you win with \(baseline 50% \/ 42g\)/);
  assert.deepStrictEqual(rowNames(b.innerHTML), ["Infinity Edge", "Rapid Firecannon"]);
  assert.strictEqual(usualOf(b.innerHTML), "Infinity Edge");
  assert.deepStrictEqual(insightOf(b.innerHTML), {
    kind: "winner",
    text: "Underused: Rapid Firecannon (+2) wins but is not your usual build",
  });
});

test("an unchanged payload is not repainted; a re-hidden card comes back", async () => {
  const m = await freshModule();
  const b = new FakeBlock();
  m.renderPersonalBuild(b, payload());
  m.renderPersonalBuild(b, payload());
  assert.strictEqual(b.writes, 1);
  b.hidden = true;
  m.renderPersonalBuild(b, payload());
  assert.strictEqual(b.hidden, false);
});

test("no payload or no items hides the card", async () => {
  const m = await freshModule();
  const b = new FakeBlock();
  m.renderPersonalBuild(b, payload());
  m.renderPersonalBuild(b, payload({ items: [], confidence: "insufficient" }));
  assert.strictEqual(b.hidden, true);
  m.renderPersonalBuild(b, payload());
  assert.strictEqual(b.hidden, false);
  m.renderPersonalBuild(b, null);
  assert.strictEqual(b.hidden, true);
});

test("names are escaped", async () => {
  const m = await freshModule();
  const b = new FakeBlock();
  m.renderPersonalBuild(b, payload({
    champion: "<b>x", items: [item(1, "<img src=x>", 0.05)], most_common_build: [1],
  }));
  assert.ok(!b.innerHTML.includes("<img") && !b.innerHTML.includes("<b>"));
});

// ---------------------------------------------------------------- S144-T-2955

const REFRESHES = {
  "games played": [{ games: 43 }, /\/ 43g\)/],
  "baseline": [{ baseline_win_rate: 0.52 }, /baseline 52%/],
  "confidence turns thin": [{ confidence: "thin" }, /thin sample/],
  "item games": [
    { items: [item(3031, "Infinity Edge", 0.08, { games: 21 }), item(3094, "Rapid Firecannon", 0.02)] },
    /pbw-games">21g</],
  "item win rate": [
    { items: [item(3031, "Infinity Edge", 0.08, { adj_win_rate: 0.61 }), item(3094, "Rapid Firecannon", 0.02)] },
    /width:61%/],
  "item name": [
    { items: [item(3031, "Infinity Edge II", 0.08), item(3094, "Rapid Firecannon", 0.02)] },
    /Infinity Edge II</],
};
for (const [what, [change, want]] of Object.entries(REFRESHES)) {
  test(`S144-T-2955: a refresh that changes only the ${what} repaints`, async () => {
    const m = await freshModule();
    const b = new FakeBlock();
    m.renderPersonalBuild(b, payload());
    assert.doesNotMatch(b.innerHTML, want);
    m.renderPersonalBuild(b, payload(change));
    assert.match(b.innerHTML, want);
  });
}

// ---------------------------------------------------------------- S144-T-2956

const boots = (id, name, lift) => item(id, name, lift, { is_boots: true });

test("S144-T-2956: boots are never offered in place of a usual non-boots item", async () => {
  const m = await freshModule();
  const b = new FakeBlock();
  m.renderPersonalBuild(b, payload({
    items: [boots(3020, "Sorcerer's Shoes", 0.09), item(3036, "Lord Dominik's Regards", -0.04)],
    most_common_build: [3036],
  }));
  assert.deepStrictEqual(insightOf(b.innerHTML), {
    kind: "winner",
    text: "Underused: Sorcerer's Shoes (+9) wins but is not your usual build",
  });
});

test("S144-T-2956: a non-boots winner is never offered in place of usual boots", async () => {
  const m = await freshModule();
  const b = new FakeBlock();
  m.renderPersonalBuild(b, payload({
    items: [item(3031, "Infinity Edge", 0.09), boots(3006, "Berserker's Greaves", -0.04)],
    most_common_build: [3006],
  }));
  assert.strictEqual(insightOf(b.innerHTML).kind, "winner");
});

test("S144-T-2956: the swap pairs like with like, widest gap first", async () => {
  const m = await freshModule();
  const b = new FakeBlock();
  const items = [
    boots(3020, "Sorcerer's Shoes", 0.09), item(3031, "Infinity Edge", 0.05),
    item(3036, "Lord Dominik's Regards", -0.03), boots(3006, "Berserker's Greaves", -0.06),
  ];
  m.renderPersonalBuild(b, payload({ items, most_common_build: [3006, 3036] }));
  assert.deepStrictEqual(insightOf(b.innerHTML), {
    kind: "swap",
    text: "Try Sorcerer's Shoes (+9) over your usual Berserker's Greaves (-6)",
  });
  // The top winner is boots but only a non-boots pair exists.
  m.renderPersonalBuild(b, payload({ items: items.slice(0, 3), most_common_build: [3036] }));
  assert.deepStrictEqual(insightOf(b.innerHTML), {
    kind: "swap",
    text: "Try Infinity Edge (+5) over your usual Lord Dominik's Regards (-3)",
  });
});

// ---------------------------------------------------------------- S144-T-2957

test("S144-T-2957: junk rows are skipped, the good ones still paint", async () => {
  const m = await freshModule();
  const b = new FakeBlock();
  m.renderPersonalBuild(b, payload({
    items: [null, 7, "x", [], {}, item(3031, "Infinity Edge", 0.08)],
  }));
  assert.deepStrictEqual(rowNames(b.innerHTML), ["Infinity Edge"]);
});

test("S144-T-2957: a list of junk rows only hides the card", async () => {
  const m = await freshModule();
  const b = new FakeBlock();
  m.renderPersonalBuild(b, payload({ items: [null, {}] }));
  assert.strictEqual(b.hidden, true);
});

for (const junk of ["3031,3094", 3031, { a: 1 }, null]) {
  test(`S144-T-2957: most_common_build ${JSON.stringify(junk)} reads as no usual build`, async () => {
    const m = await freshModule();
    const b = new FakeBlock();
    m.renderPersonalBuild(b, payload({ most_common_build: junk }));
    assert.strictEqual(usualOf(b.innerHTML), null);
    assert.strictEqual(rowNames(b.innerHTML).length, 2);
  });
}

test("S144-T-2957: a number field that is no number never paints NaN or Infinity", async () => {
  const m = await freshModule();
  const b = new FakeBlock();
  m.renderPersonalBuild(b, payload({
    baseline_win_rate: "high", games: "many",
    items: [item(3031, "Infinity Edge", Infinity, { games: Infinity, adj_win_rate: {} })],
  }));
  assert.doesNotMatch(b.innerHTML, /NaN|Infinity(?! Edge)/);
  assert.doesNotMatch(b.innerHTML, /baseline/);
});

// ---------------------------------------------------------------- S144-T-2958

test("S144-T-2958: a usual item outside the ranked list reads its name, not its id", async () => {
  const m = await freshModule();
  const b = new FakeBlock();
  ITEMS.byId = { 3006: "Berserker's Greaves" };
  try {
    m.renderPersonalBuild(b, payload({ most_common_build: [3031, 3006, 999999] }));
    assert.strictEqual(usualOf(b.innerHTML),
      "Infinity Edge, Berserker's Greaves, 999999");
  } finally {
    ITEMS.byId = {};
  }
});

// ---------------------------------------------------------------- S144-T-2959

test("S144-T-2959: a clock stepped back does not keep an old answer fresh", async (t) => {
  const m = await freshModule();
  let asks = 0;
  const realFetch = globalThis.fetch;
  globalThis.fetch = async () => {
    asks += 1;
    return { ok: true, json: async () => payload() };
  };
  t.mock.timers.enable({ apis: ["Date"], now: 10_000_000_000 });
  t.after(() => { globalThis.fetch = realFetch; });
  const ask = async () => {
    await new Promise((resolve) => {
      m.fetchPersonalBuild("Jinx", "sr", resolve);
      setTimeout(resolve, 20);
    });
  };
  await ask();
  assert.strictEqual(asks, 1);
  await ask();
  assert.strictEqual(asks, 1, "inside the TTL the cached answer serves");
  t.mock.timers.setTime(10_000_000_000 + m.__test._PBW_TTL_MS);
  await ask();
  assert.strictEqual(asks, 2, "past the TTL it asks again");
  t.mock.timers.setTime(10_000_000_000 - 3_600_000);
  await ask();
  assert.strictEqual(asks, 3);
  assert.ok(m.getCachedPersonalBuild("Jinx", "sr"));
});
