// web/js/lib/items_index_own_key.test.mjs
//
// S144-U-625 (closes S144-T-1846 and the cycle 577 FUTURE): the name
// resolvers in lib/items_index.js read only OWN keys of their index maps,
// and only the value shape each map holds.
//
// The defect: CHAMPS.byName, ITEMS.byName, SPELLS.byName and the champion
// alias map are plain objects (parsed JSON or a `{}` literal), so they
// inherit Object.prototype. Every resolver strips a name to lowercase
// alphanumerics, and "constructor" is the one prototype member that form
// can spell. MEASURED on the prior module (this file, red):
//   - _resolveChampId("constructor") returned the Object function, which
//     every caller uses as a DDragon id: an icon URL of
//     /img/champion/function Object() { [native code] }.png, or the text;
//   - _resolveItemId("constructor") returned the same function (and cached
//     it), which callers turn into /img/item/<id>.png;
//   - _resolveSpell("constructor") returned the function too; main.js reads
//     spell.img and spell.name off it.
// A hand-written name, a coach line or an LCU display name can carry the
// word, so the input is not trusted.
//
// Now: a key the map does not own reads as a miss, and so does an own value
// of the wrong shape (champion: non-empty text; item: non-empty text or a
// finite number; spell: a plain object). The real web/data indexes are
// loaded through the module's own loaders, so the positive controls are the
// names the page resolves. ASCII only. Run with `node --test`.

import test from "node:test";
import assert from "node:assert";
import fs from "node:fs";

const DATA = new URL("../../data/", import.meta.url);
const readJson = (name) => JSON.parse(fs.readFileSync(new URL(name, DATA), "utf8"));

const BODIES = {
  "/data/items_index.json": readJson("items_index.json"),
  "/data/champions_index.json": readJson("champions_index.json"),
  "/data/spells_index.json": readJson("spells_index.json"),
  "/data/champion_aliases.json": readJson("champion_aliases.json"),
};

const EVENTS = [];
globalThis.document = {
  createElement: () => ({ textContent: "", innerHTML: "" }),
  getElementById: () => null,
  addEventListener: () => {},
  dispatchEvent: (ev) => { EVENTS.push(ev && ev.type); },
};
globalThis.CustomEvent = class CustomEvent {
  constructor(type, init) { this.type = type; this.detail = init && init.detail; }
};
// Index files answer from web/data; every other request (the item
// dictionary) never answers, so it cannot land mid-test.
globalThis.fetch = (url) => {
  const path = String(url).split("?")[0];
  if (!Object.hasOwn(BODIES, path)) return new Promise(() => {});
  const body = BODIES[path];
  return Promise.resolve({ ok: true, status: 200, json: async () => body });
};

async function settle() {
  for (let i = 0; i < 8; i++) await new Promise((r) => setTimeout(r, 0));
}

let instance = 0;
async function load() {
  instance += 1;
  EVENTS.length = 0;
  const mod = await import(`./items_index.js?ownkey=${instance}`);
  await settle();
  return mod;
}

test("premise: the loaders landed the real indexes and the alias map", async () => {
  const m = await load();
  assert.ok(m.CHAMPS.ready && m.ITEMS.ready && m.SPELLS.ready);
  assert.ok(EVENTS.includes("rc:champ-aliases-ready"));
  // Positive controls: the resolvers still answer the names the page reads.
  assert.strictEqual(m._resolveChampId("Kai'Sa"), "Kaisa");
  assert.strictEqual(m._resolveChampId("Wukong"), "MonkeyKing");
  assert.strictEqual(m._resolveChampId("Renata Glasc"), "Renata");
  assert.strictEqual(String(m._resolveItemId("Infinity Edge")), "3031");
  assert.strictEqual(String(m._resolveItemId("Rabadon's")), "3089");
  assert.strictEqual(m._resolveSpell("Flash").img, "SummonerFlash.png");
  assert.strictEqual(m._resolveSpell("Cleanse").name, "Cleanse");
});

test("premise: no index owns a 'constructor' key", () => {
  for (const [path, body] of Object.entries(BODIES)) {
    const map = body.byName || body;
    assert.strictEqual(Object.hasOwn(map, "constructor"), false, path);
  }
});

test("_resolveChampId: a prototype member is not a champion", async () => {
  const m = await load();
  for (const s of ["constructor", "Constructor", "con-structor", "CONSTRUCTOR"]) {
    assert.strictEqual(m._resolveChampId(s), null, s);
  }
});

test("_resolveItemId: a prototype member is not an item, and the miss is cached as a miss", async () => {
  const m = await load();
  m._itemResolveCache.clear();
  assert.strictEqual(m._resolveItemId("constructor"), null);
  assert.strictEqual(m._itemResolveCache.get("constructor"), null);
  assert.strictEqual(m._resolveItemId("Constructor"), null);
});

test("_resolveSpell: a prototype member is not a summoner spell", async () => {
  const m = await load();
  assert.strictEqual(m._resolveSpell("constructor"), null);
});

test("an own value of the wrong shape reads as a miss", async () => {
  const m = await load();
  const saved = {
    champs: m.CHAMPS.byName, items: m.ITEMS.byName, spells: m.SPELLS.byName,
  };
  try {
    m.CHAMPS.byName = { ahri: "Ahri", bad: 7, blank: "", obj: { id: "X" } };
    assert.strictEqual(m._resolveChampId("Ahri"), "Ahri");
    assert.strictEqual(m._resolveChampId("bad"), null);
    assert.strictEqual(m._resolveChampId("blank"), null);
    assert.strictEqual(m._resolveChampId("obj"), null);

    m.ITEMS.byName = { boots: "1001", numeric: 3031, nan: NaN, blank: "", obj: {} };
    m._itemResolveCache.clear();
    assert.strictEqual(m._resolveItemId("Boots"), "1001");
    assert.strictEqual(m._resolveItemId("numeric"), 3031);
    assert.strictEqual(m._resolveItemId("nan"), null);
    assert.strictEqual(m._resolveItemId("blank"), null);
    assert.strictEqual(m._resolveItemId("obj"), null);

    m.SPELLS.byName = { flash: { img: "SummonerFlash.png", name: "Flash" },
      text: "SummonerFlash", list: ["x"], nul: null };
    assert.strictEqual(m._resolveSpell("Flash").name, "Flash");
    assert.strictEqual(m._resolveSpell("text"), null);
    assert.strictEqual(m._resolveSpell("list"), null);
    assert.strictEqual(m._resolveSpell("nul"), null);
  } finally {
    m.CHAMPS.byName = saved.champs;
    m.ITEMS.byName = saved.items;
    m.SPELLS.byName = saved.spells;
    m._itemResolveCache.clear();
  }
});

test("a byName map that is not an object reads as a miss, never a throw", async () => {
  const m = await load();
  const saved = { champs: m.CHAMPS.byName, spells: m.SPELLS.byName };
  try {
    m.CHAMPS.byName = null;
    m.SPELLS.byName = "x";
    assert.strictEqual(m._resolveChampId("Ahri"), null);
    assert.strictEqual(m._resolveSpell("Flash"), null);
  } finally {
    m.CHAMPS.byName = saved.champs;
    m.SPELLS.byName = saved.spells;
  }
});
