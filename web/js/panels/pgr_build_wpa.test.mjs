// web/js/panels/pgr_build_wpa.test.mjs
//
// S144-T-2961..2966: true-audit of the Post Game Review strip "YOUR BUILD -
// GRADED BY YOUR CAREER" (web/js/panels/pgr_build_wpa.js, GET /api/item-wpa
// and GET /api/skill-wpa). tests/test_pgr_build_wpa_panel_dom.py greps the
// wiring and tests/snapshot_panels/ drives the painted strip in a browser;
// these drive the career fetch, the late-answer rule and the junk handling
// under node. Synthetic payloads only (RM-906).
//
// The module keeps module state, so every test imports a fresh instance
// through a query string. Timers and the clock are node's mock timers.
//
// ASCII only. Run with `node --test`.

import test from "node:test";
import assert from "node:assert";

const mount = { hidden: true, innerHTML: "", attrs: {},
  setAttribute(k, v) { this.attrs[k] = String(v); },
  removeAttribute(k) { delete this.attrs[k]; } };
const docListeners = {};
globalThis.document = {
  body: { dataset: {} },
  createElement: () => {
    let text = "";
    return {
      set textContent(v) { text = String(v); },
      get innerHTML() {
        return text.replace(/&/g, "&amp;").replace(/</g, "&lt;")
          .replace(/>/g, "&gt;");
      },
    };
  },
  getElementById: (id) => (id === "pgr-build-wpa-mount" ? mount : null),
  addEventListener: (k, fn) => { (docListeners[k] = docListeners[k] || []).push(fn); },
  dispatchEvent: () => true,
};
globalThis.window = globalThis.window || { dispatchEvent() {}, addEventListener() {} };
globalThis.fetch = async () => ({ ok: false, body: null });

await import("../lib/items_index.js");

const flush = async () => { for (let i = 0; i < 30; i++) await Promise.resolve(); };
const HOLD_MS = 15 * 1000 + 100;   // guarded_fetch.js back-off + its slack

const ITEM_ROWS = [{ item_id: 3031, name: "Infinity Edge", wpa: 0.031, n: 60 }];
const SKILL_ROWS = [
  { champion_id: 103, skill: "Q", wpa: 0.02, n: 40 },
  { champion_id: 103, skill: "W", wpa: -0.01, n: 25 },
];
const good = (items) => async () => ({ ok: true, json: async () => ({ ok: true, items }) });
const bad = async () => ({ ok: false, status: 503, body: null });
const hung = () => new Promise(() => {});

function review(extra) {
  return {
    found: true,
    match: {
      champion: "Ahri",
      enriched: Object.assign(
        { items: [3031, 3072, 0, 0, 0, 0, 3340], champion_id: 103 }, extra || {}),
    },
  };
}

let _n = 0;
// A fresh module on a fresh mount; net.item / net.skill answer the routes.
async function setup(t, net) {
  t.mock.timers.enable({ apis: ["setTimeout", "Date"], now: 1_000_000 });
  mount.hidden = true;
  mount.innerHTML = "";
  const asked = { item: 0, skill: 0 };
  globalThis.fetch = (url, opts) => {
    const k = String(url).startsWith("/api/item-wpa") ? "item" : "skill";
    asked[k] += 1;
    return net[k](url, opts);
  };
  _n += 1;
  const mod = await import(`./pgr_build_wpa.js?case=${_n}`);
  return { mod, asked };
}

test("both answers paint the item and the skill chips", async (t) => {
  const { mod, asked } = await setup(t, { item: good(ITEM_ROWS), skill: good(SKILL_ROWS) });
  mod.renderPgrBuildWpa(review());
  await flush();
  assert.strictEqual(mount.hidden, false);
  assert.match(mount.innerHTML, /\+3\.1/);
  assert.match(mount.innerHTML, /no data/);
  assert.match(mount.innerHTML, /Max order/);
  assert.deepStrictEqual(asked, { item: 1, skill: 1 });
});

// --- S144-T-2961: a failed or hung career answer ------------------------

test("a failed career answer is asked again and the strip then paints", async (t) => {
  const net = { item: bad, skill: bad };
  const { mod, asked } = await setup(t, net);
  mod.renderPgrBuildWpa(review());
  await flush();
  // Not "no data": that reads as "under 20 career buys", which is not known.
  assert.strictEqual(mount.hidden, true);
  assert.strictEqual(mount.innerHTML, "");
  net.item = good(ITEM_ROWS);
  net.skill = good(SKILL_ROWS);
  t.mock.timers.tick(HOLD_MS);
  await flush();
  assert.deepStrictEqual(asked, { item: 2, skill: 2 });
  assert.strictEqual(mount.hidden, false);
  assert.match(mount.innerHTML, /\+3\.1/);
});

test("an ok:false or list-less body is a failure, not an empty career", async (t) => {
  const net = {
    item: async () => ({ ok: true, json: async () => ({ ok: false, items: [] }) }),
    skill: async () => ({ ok: true, json: async () => ({ ok: true }) }),
  };
  const { mod, asked } = await setup(t, net);
  mod.renderPgrBuildWpa(review());
  await flush();
  assert.strictEqual(mount.hidden, true);
  t.mock.timers.tick(HOLD_MS);
  await flush();
  assert.deepStrictEqual(asked, { item: 2, skill: 2 });
});

test("the strip waits for both routes, so it paints once", async (t) => {
  const { mod } = await setup(t, { item: good(ITEM_ROWS), skill: hung });
  mod.renderPgrBuildWpa(review());
  await flush();
  assert.strictEqual(mount.hidden, true);
  assert.strictEqual(mount.innerHTML, "");
});

test("one failed source leaves its row out and keeps the other", async (t) => {
  const { mod } = await setup(t, { item: bad, skill: good(SKILL_ROWS) });
  mod.renderPgrBuildWpa(review());
  await flush();
  assert.strictEqual(mount.hidden, false);
  assert.match(mount.innerHTML, /Max order/);
  assert.doesNotMatch(mount.innerHTML, /no data|pbw-item-row/);
});

test("a source that never answers is given up and the other one paints", async (t) => {
  const { mod } = await setup(t, { item: good(ITEM_ROWS), skill: hung });
  mod.renderPgrBuildWpa(review());
  await flush();
  t.mock.timers.tick(15 * 1000);
  await flush();
  assert.strictEqual(mount.hidden, false);
  assert.match(mount.innerHTML, /\+3\.1/);
  assert.doesNotMatch(mount.innerHTML, /Max order/);
});

test("an empty career is an answer: the cells read no data", async (t) => {
  const { mod, asked } = await setup(t, { item: good([]), skill: good([]) });
  mod.renderPgrBuildWpa(review());
  await flush();
  assert.strictEqual(mount.hidden, false);
  // two item cells plus the always-drawn Max order row (S144-U-1100)
  assert.strictEqual(mount.innerHTML.match(/no data/g).length, 3);
  t.mock.timers.tick(HOLD_MS);
  await flush();
  assert.deepStrictEqual(asked, { item: 1, skill: 1 });
});

// --- S144-T-2962: the career is refreshed -------------------------------

test("a career older than five minutes is asked again, a fresh one is not", async (t) => {
  const net = { item: good(ITEM_ROWS), skill: good(SKILL_ROWS) };
  const { mod, asked } = await setup(t, net);
  mod.renderPgrBuildWpa(review());
  await flush();
  t.mock.timers.tick(5 * 60 * 1000 - 1);
  mod.renderPgrBuildWpa(review());
  await flush();
  assert.deepStrictEqual(asked, { item: 1, skill: 1 });
  net.item = good([{ item_id: 3031, name: "Infinity Edge", wpa: 0.052, n: 61 }]);
  t.mock.timers.tick(1);
  mod.renderPgrBuildWpa(review());
  // The last good career stays painted while the new one is asked for.
  assert.match(mount.innerHTML, /\+3\.1/);
  await flush();
  assert.deepStrictEqual(asked, { item: 2, skill: 2 });
  assert.match(mount.innerHTML, /\+5\.2/);
});

test("a failed refresh keeps the last good career", async (t) => {
  const net = { item: good(ITEM_ROWS), skill: good(SKILL_ROWS) };
  const { mod } = await setup(t, net);
  mod.renderPgrBuildWpa(review());
  await flush();
  net.item = bad;
  net.skill = bad;
  t.mock.timers.tick(5 * 60 * 1000);
  mod.renderPgrBuildWpa(review());
  await flush();
  assert.match(mount.innerHTML, /\+3\.1/);
  assert.match(mount.innerHTML, /Max order/);
});

test("a career stamped after now is stale", async (t) => {
  const { mod, asked } = await setup(t, { item: good(ITEM_ROWS), skill: good(SKILL_ROWS) });
  mod.renderPgrBuildWpa(review());
  await flush();
  t.mock.timers.setTime(1);
  mod.renderPgrBuildWpa(review());
  await flush();
  assert.deepStrictEqual(asked, { item: 2, skill: 2 });
});

// --- S144-T-2963: a late answer paints the current review only ----------

test("an answer that lands after the review was cleared stays hidden", async (t) => {
  let release;
  const gate = new Promise((r) => { release = r; });
  const { mod } = await setup(t, {
    item: async () => { await gate; return good(ITEM_ROWS)(); },
    skill: good(SKILL_ROWS),
  });
  mod.renderPgrBuildWpa(review());
  await flush();
  mod.renderPgrBuildWpa({ found: false });
  release();
  await flush();
  assert.strictEqual(mount.hidden, true);
  assert.strictEqual(mount.innerHTML, "");
});

// --- S144-T-2964: junk rows and ids --------------------------------------

test("a career row with no readable WPA is no data, never NaN or a false +0.0", async (t) => {
  for (const wpa of [NaN, null, "", true, Infinity, {}, 7, "x"]) {
    const { mod } = await setup(t, {
      item: good([null, 5, { item_id: 3031, wpa, n: 60 }]),
      skill: good([null, { champion_id: 103, skill: "Q", wpa, n: 60 }]),
    });
    mod.renderPgrBuildWpa(review());
    await flush();
    assert.strictEqual(mount.hidden, false, String(wpa));
    assert.doesNotMatch(mount.innerHTML, /NaN|Infinity|\+0\.0|pbw-chip-val/, String(wpa));
    // the junk skill row is dropped, so Max order reads no data (S144-U-1100)
    assert.match(mount.innerHTML,
      /Max order<\/span><div class="pbw-skill"><span class="pbw-chip pbw-na">no data/,
      String(wpa));
    t.mock.timers.reset();
  }
});

test("an unreadable sample lights no confidence segment and claims no count", async (t) => {
  const { mod } = await setup(t, {
    item: good([{ item_id: 3031, wpa: 0.03, n: null }]), skill: good([]),
  });
  mod.renderPgrBuildWpa(review());
  await flush();
  assert.match(mount.innerHTML, /\+3\.0/);
  assert.doesNotMatch(mount.innerHTML, /is-on|over 0/);
  assert.match(mount.innerHTML, /title="career WPA"/);
});

test("only a basic's letter heads a skill cell", async (t) => {
  const { mod } = await setup(t, {
    item: good([]),
    skill: good([
      { champion_id: 103, skill: "<img src=x>", wpa: 0.5, n: 40 },
      { champion_id: 103, skill: "R", wpa: 0.4, n: 40 },
      ...SKILL_ROWS,
    ]),
  });
  mod.renderPgrBuildWpa(review());
  await flush();
  const keys = [...mount.innerHTML.matchAll(/pbw-skill-key">([^<]*)</g)].map((m) => m[1]);
  assert.deepStrictEqual(keys, ["Q", "W"]);
  // The highlight goes to the best painted basic, not to a dropped row.
  assert.match(mount.innerHTML, /pbw-skill is-best"><span class="pbw-skill-key">Q</);
});

test("an inventory entry that is not an item id draws no cell", async (t) => {
  const { mod } = await setup(t, { item: good(ITEM_ROWS), skill: good([]) });
  mod.renderPgrBuildWpa(review({
    items: ["3031", "3340", '"><img src=x>', {}, -5, 30.5],
  }));
  await flush();
  assert.strictEqual(mount.innerHTML.match(/class="pbw-item"/g).length, 1);
  assert.match(mount.innerHTML, /img\/item\/3031\.png/);
  assert.match(mount.innerHTML, /\+3\.1/);
});

// --- S144-T-2965: wording and sign ---------------------------------------

test("a skill chip counts games, an item chip counts buys", async (t) => {
  const { mod } = await setup(t, { item: good(ITEM_ROWS), skill: good(SKILL_ROWS) });
  mod.renderPgrBuildWpa(review());
  await flush();
  assert.match(mount.innerHTML, /title="career WPA over 60 buys"/);
  assert.match(mount.innerHTML, /title="career WPA over 40 games"/);
  assert.doesNotMatch(mount.innerHTML, /over 40 buys/);
});

test("a WPA that rounds to zero never reads -0.0 in red", async (t) => {
  const { mod } = await setup(t, {
    item: good([{ item_id: 3031, wpa: -0.0003, n: 60 }]), skill: good([]),
  });
  mod.renderPgrBuildWpa(review());
  await flush();
  assert.match(mount.innerHTML, />\+0\.0</);
  assert.doesNotMatch(mount.innerHTML, /-0\.0|pbw-neg/);
});

// --- S144-T-2966: nothing to grade ---------------------------------------

test("no build item and no graded max order hides the strip", async (t) => {
  const { mod } = await setup(t, { item: good(ITEM_ROWS), skill: good([]) });
  mod.renderPgrBuildWpa(review({ items: [0, 0, 0, 0, 0, 0, 3340] }));
  await flush();
  assert.strictEqual(mount.hidden, true);
  assert.strictEqual(mount.innerHTML, "");
});

test("no build item still shows the graded max order, without an empty row", async (t) => {
  const { mod } = await setup(t, { item: good(ITEM_ROWS), skill: good(SKILL_ROWS) });
  mod.renderPgrBuildWpa(review({ items: [] }));
  await flush();
  assert.strictEqual(mount.hidden, false);
  assert.match(mount.innerHTML, /Max order/);
  assert.doesNotMatch(mount.innerHTML, /pbw-item-row/);
});
