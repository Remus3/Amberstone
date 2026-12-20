// web/js/lib/items_index_true_audit.test.mjs
//
// true-audit pass over lib/items_index.js (S144-T-2996, S144-T-2998, and the
// items_index share of S144-T-2997). MEASURED on the prior module, over the
// tracked DDragon 16.24.1 items:
//   - the overlay item card ran list lines and glued effect names together
//     ("every 5 seconds.Undaunted:", "to champions.Pledge"), painted Riot's
//     unfilled {{ placeholders }}, printed the Gangplank upgrades' raw name
//     markup, and stayed empty for an item with only a plaintext;
//   - the five index files (items, costs, champions, spells, aliases) were
//     each asked once: a failed, hung or wrong-shaped answer left the page
//     without them, or with an empty "ready" index, until a reload;
//   - the items dictionary request used force-cache.
// ASCII only. Run with `node --test`.

import test from "node:test";
import assert from "node:assert";
import fs from "node:fs";

const EVENTS = [];
globalThis.document = {
  createElement: () => ({ textContent: "", innerHTML: "" }),
  getElementById: () => null,
  addEventListener: () => {},
  dispatchEvent: (ev) => { EVENTS.push(ev && ev.type); },
};
globalThis.CustomEvent = class CustomEvent {
  constructor(type) { this.type = type; }
};

const RETRY_MS = 30 * 1000;
const TIMEOUT_MS = 20 * 1000;
const realSetTimeout = globalThis.setTimeout;
const realClearTimeout = globalThis.clearTimeout;
let timers = [];
globalThis.setTimeout = (cb, ms, ...a) => {
  if (ms !== RETRY_MS && ms !== TIMEOUT_MS) return realSetTimeout(cb, ms, ...a);
  const t = { cb, ms, live: true };
  timers.push(t);
  return t;
};
globalThis.clearTimeout = (t) => {
  if (t && typeof t === "object" && "live" in t) t.live = false;
  else realClearTimeout(t);
};
function fire(ms) {
  const due = timers.filter((t) => t.live && t.ms === ms);
  due.forEach((t) => { t.live = false; t.cb(); });
  return due.length;
}

let CALLS = [];
let answer = null;
globalThis.fetch = (url, opts) => {
  const path = String(url).split("?")[0];
  CALLS.push({ path, opts });
  return answer(path);
};
const hang = () => new Promise(() => {});
const ok = (body) => Promise.resolve({ ok: true, status: 200, json: async () => body });

async function settle() {
  for (let i = 0; i < 8; i++) await new Promise((r) => realSetTimeout(r, 0));
}
let instance = 0;
async function load(fn) {
  instance += 1;
  timers = [];
  CALLS = [];
  EVENTS.length = 0;
  answer = fn;
  const m = await import(`./items_index.js?trueaudit=${instance}`);
  await settle();
  return m;
}

const DICT = JSON.parse(fs.readFileSync(
  new URL("../../../data/meta/ddragon_items.json", import.meta.url), "utf8")).data;
const mod = await load(hang);
const LOAD_CALLS = CALLS;
const tip = (id) => mod.parseItemTooltip(DICT[id]);
const prose = (description) => mod.parseItemTooltip({ name: "X", description }).passive;

// -- The overlay item card ----------------------------------------------------

test("a list entry starts its own line (Guardian's Horn)", () => {
  const lines = tip("2051").passive.split("\n");
  assert.strictEqual(lines.length, 2);
  assert.ok(lines[0].startsWith("- Recovery:"), lines[0]);
  assert.ok(lines[1].startsWith("- Undaunted:"), lines[1]);
});

test("an effect name glued to a full stop starts its own line (Knight's Vow)", () => {
  const { passive } = tip("3109");
  assert.ok(!/champions\.Pledge/.test(passive), passive);
  assert.ok(passive.split("\n").some((l) => l.startsWith("Pledge")), passive);
});

test("no tracked item paints a placeholder, a raw tag or a line with no word", () => {
  for (const [id, it] of Object.entries(DICT)) {
    const t = mod.parseItemTooltip(it);
    const all = [t.name, ...t.stats, ...(t.passive ? t.passive.split("\n") : [])];
    for (const line of all) {
      assert.ok(!/\{\{|\}\}|<\/?[a-z]/i.test(line), `${id}: ${line}`);
      assert.ok(!line || /[A-Za-z0-9]/.test(line), `${id}: ${JSON.stringify(line)}`);
      assert.strictEqual(line, line.replace(/\s+/g, " ").trim(), id);
    }
  }
});

test("a line that held only a placeholder is gone", () => {
  assert.strictEqual(prose("<li>{{ Gone }}<li>Kept."), "- Kept.");
  assert.strictEqual(prose("Heal @Amount@.<br>{{ Gone }}."), "Heal.");
});

test("a name is LoL markup too (Gangplank upgrade)", () => {
  assert.strictEqual(tip("3901").name, "Fire at Will - 500 Silver Serpents");
  assert.strictEqual(tip("3031").name, "Infinity Edge");
});

test("an item with no description shows its plaintext, from the landed dictionary", async () => {
  const m = await load((p) => (p === "/api/dictionary/items" ? ok({ data: DICT }) : hang()));
  assert.ok(m.ITEM_DETAILS.ready);
  assert.strictEqual(m.parseItemTooltip(m.ITEM_DETAILS.byId["3117"]).passive,
    DICT["3117"].plaintext);
});

test("the plaintext never replaces or joins real text", () => {
  const p = (description) => mod.parseItemTooltip({ name: "X", description, plaintext: "PT" });
  assert.strictEqual(p("Real.").passive, "Real.");
  assert.deepStrictEqual(p("<stats>5 Armor</stats>"), { name: "X", stats: ["5 Armor"], passive: "" });
});

test("text before and after the stats block stays on separate lines", () => {
  const t = mod.parseItemTooltip({ name: "X", description: "Before<stats>5 Armor</stats>After" });
  assert.deepStrictEqual(t, { name: "X", stats: ["5 Armor"], passive: "Before\nAfter" });
});

test("entities decode once, &amp; last", () => {
  assert.strictEqual(prose("a &lt; b &amp;lt; &#39;c&#39; &quot;d&quot;"), "a < b &lt; 'c' \"d\"");
});

test("a non-text field or detail reads as blank", () => {
  const blank = { name: "", stats: [], passive: "" };
  for (const d of [null, undefined, 5, "x", [], {}, { name: {}, description: {}, plaintext: [] },
    { name: 7, description: 7, plaintext: 7 }]) {
    assert.deepStrictEqual(mod.parseItemTooltip(d), blank, JSON.stringify(d));
  }
});

// -- The items dictionary -----------------------------------------------------

test("the dictionary request honours the route's max-age", () => {
  const call = LOAD_CALLS.find((c) => c.path === "/api/dictionary/items");
  assert.strictEqual(call.opts.cache, "default");
});

test("bad recipe, price and text fields are dropped; a prototype name is no item", async () => {
  const m = await load((p) => (p === "/api/dictionary/items" ? ok({ data: {
    1: { name: {}, description: 5, from: ["1001", null, {}, 1004, ""], gold: { total: "300" } },
    2: { name: "Y", from: "1001", gold: { total: -5 }, plaintext: 4 },
  } }) : hang()));
  assert.deepStrictEqual(m.ITEM_RECIPES.byId["1"], { from: ["1001", "1004"], gold: 0 });
  assert.deepStrictEqual(m.ITEM_DETAILS.byId["1"], { name: "", description: "" });
  assert.deepStrictEqual(m.ITEM_RECIPES.byId["2"], { from: [], gold: 0 });
  assert.deepStrictEqual(m.ITEM_DETAILS.byId["2"], { name: "Y", description: "" });
  assert.strictEqual(m.ITEM_DETAILS.byId.constructor, undefined);
  assert.strictEqual(m.ITEM_RECIPES.byId.constructor, undefined);
});

// -- The index files ----------------------------------------------------------

const readJson = (n) => JSON.parse(fs.readFileSync(new URL(`../../data/${n}`, import.meta.url), "utf8"));
const INDEXES = {
  "/data/items_index.json": ["rc:items-ready", (m) => m._resolveItemId("Infinity Edge") === "3031"],
  "/data/items_costs.json": ["rc:item-costs-ready", (m) => m.ITEM_COSTS.ready && m.ITEM_COSTS.byId["1001"] > 0],
  "/data/champions_index.json": ["rc:champs-ready",
    (m) => m._resolveChampId("Kai'Sa") === "Kaisa" && m.champDisplayName("MonkeyKing") === "Wukong"],
  "/data/spells_index.json": ["rc:spells-ready", (m) => !!m._resolveSpell("Flash")],
  "/data/champion_aliases.json": ["rc:champ-aliases-ready", (m) => m._resolveChampId("Nunu & Willump") === "Nunu"],
};
const FAILURES = {
  "503": () => Promise.resolve({ ok: false, status: 503 }),
  "network error": () => Promise.reject(new TypeError("Failed to fetch")),
  "synchronous throw": () => { throw new TypeError("fetch threw"); },
  "not JSON": () => Promise.resolve({ ok: true, json: async () => { throw new SyntaxError("x"); } }),
  "JSON null": () => ok(null),
  "JSON list": () => ok(["x"]),
  "empty object": () => ok({}),
  "wrong-shaped maps": () => ok({ byName: "x", byId: [1] }),
  "empty maps": () => ok({ byName: {}, byId: {} }),
};

for (const [path, [event, lands]] of Object.entries(INDEXES)) {
  const good = () => ok(readJson(path.split("/").pop()));
  const asked = () => CALLS.filter((c) => c.path === path).length;
  const fired = () => EVENTS.filter((e) => e === event).length;

  test(`${path}: a failed load is asked again and lands once`, async () => {
    for (const [label, bad] of Object.entries(FAILURES)) {
      // "x" / [1] values: the alias file's own wrong shape has no text value.
      const isAlias = path.includes("aliases");
      const body = isAlias && label === "wrong-shaped maps" ? () => ok({ a: 1, b: {} }) : bad;
      const m = await load((p) => (p === path ? body() : hang()));
      assert.strictEqual(asked(), 1, label);
      assert.strictEqual(fired(), 0, `${label}: no event on a failure`);
      assert.ok(!lands(m), `${label}: nothing landed`);
      for (const ix of [m.ITEMS, m.ITEM_COSTS, m.CHAMPS, m.SPELLS]) {
        assert.strictEqual(ix.ready, false, `${label}: not marked ready`);
      }
      answer = (p) => (p === path ? good() : hang());
      assert.strictEqual(fire(RETRY_MS), 1, `${label}: one retry armed`);
      await settle();
      assert.strictEqual(asked(), 2, label);
      assert.ok(lands(m), `${label}: lands on the retry`);
      assert.strictEqual(fired(), 1, label);
      assert.strictEqual(fire(RETRY_MS), 0, `${label}: a landed index is not asked again`);
    }
  });

  test(`${path}: a hung request is aborted, its late answer is ignored, and it is asked again`, async () => {
    let late = null;
    const m = await load((p) => (p === path ? new Promise((r) => { late = r; }) : goodAny(p)));
    const sig = CALLS.find((c) => c.path === path).opts.signal;
    assert.strictEqual(fire(TIMEOUT_MS), 1, "only the open request still has a timeout");
    assert.strictEqual(sig.aborted, true);
    late({ ok: true, status: 200, json: async () => readJson(path.split("/").pop()) });
    await settle();
    assert.strictEqual(fired(), 0, "a late answer does not land");
    answer = (p) => (p === path ? good() : hang());
    assert.strictEqual(fire(RETRY_MS), 1);
    await settle();
    assert.ok(lands(m));
    assert.strictEqual(fired(), 1);
  });
}
// The other index files land; the dictionary (its own timer contract) hangs.
function goodAny(p) {
  return Object.hasOwn(INDEXES, p) ? ok(readJson(p.split("/").pop())) : hang();
}

test("a landed name map is kept when a side map or the version is bad", async () => {
  const m = await load((p) => {
    if (p === "/data/items_index.json") return ok({ version: {}, byName: { boots: "1001" }, byId: "x" });
    if (p === "/data/champions_index.json") {
      return ok({ version: 16, byName: { ahri: "Ahri" }, byId: null, nameById: [] });
    }
    return hang();
  });
  assert.strictEqual(m.ITEMS.version, m.DDRAGON_FALLBACK_VERSION);
  assert.strictEqual(m.CHAMPS.version, m.DDRAGON_FALLBACK_VERSION);
  assert.deepStrictEqual([m.ITEMS.byId, m.CHAMPS.byId, m.CHAMPS.nameById], [{}, {}, {}]);
  assert.strictEqual(m._resolveItemId("Boots"), "1001");
  assert.strictEqual(m._resolveChampId("Ahri"), "Ahri");
});

test("a good version is taken from the index", async () => {
  const m = await load((p) => (p === "/data/items_index.json"
    ? ok({ version: "99.1.1", byName: { boots: "1001" } }) : hang()));
  assert.strictEqual(m.ITEMS.version, "99.1.1");
});

test("a miss cached before the index landed is asked again after it", async () => {
  let land = null;
  const m = await load((p) => (p === "/data/items_index.json"
    ? new Promise((r) => { land = r; }) : hang()));
  assert.strictEqual(m._resolveItemId("Boots"), null);
  land({ ok: true, json: async () => ({ byName: { boots: "1001" } }) });
  await settle();
  assert.strictEqual(m._resolveItemId("Boots"), "1001");
});

// -- diffVariantItemIds -------------------------------------------------------

test("diffVariantItemIds skips a bad variant row instead of throwing", () => {
  const a = { item_ids: [1, 2] };
  const b = { item_ids: ["1", "3"] };
  const ids = (v) => [...mod.diffVariantItemIds(v)].sort();
  assert.deepStrictEqual(ids([a, b]), ["2", "3"]);
  assert.deepStrictEqual(ids([a, null, b]), ["2", "3"]);
  assert.deepStrictEqual(ids([a, null]), []);
  assert.deepStrictEqual(ids([a, { item_ids: "12" }]), ["1", "2"]);
  for (const v of [null, undefined, "ab", {}, [a]]) assert.deepStrictEqual(ids(v), []);
});
