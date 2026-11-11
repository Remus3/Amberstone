// web/js/lib/champ_display_name.test.mjs
//
// S144-U-318 (a): champions_index.json carries nameById (DDragon id ->
// display name) and items_index.js exposes champDisplayName(id), so text a
// person reads can say "Wukong" / "Lee Sin" / "Kai'Sa" instead of
// "MonkeyKing" / "LeeSin" / "Kaisa". This slice only adds the data and the
// lookup; no view calls it yet.
//
// The loader is a module-level IIFE, so the loader tests import a FRESH
// module instance (a unique query string) with fetch / document stubbed
// before the import. ASCII only. Run with `node --test`.

import test from "node:test";
import assert from "node:assert";

import { CHAMPS, champDisplayName } from "./items_index.js";

// Real rows out of data/meta/ddragon_champions.json (id -> name).
const NAMES = {
  MonkeyKing: "Wukong",
  LeeSin: "Lee Sin",
  Kaisa: "Kai'Sa",
  Nunu: "Nunu & Willump",
  Jinx: "Jinx",
};

test("champDisplayName: an id the index names reads its display name", () => {
  const saved = CHAMPS.nameById;
  CHAMPS.nameById = { ...NAMES };
  try {
    assert.strictEqual(champDisplayName("MonkeyKing"), "Wukong");
    assert.strictEqual(champDisplayName("LeeSin"), "Lee Sin");
    assert.strictEqual(champDisplayName("Kaisa"), "Kai'Sa");
    assert.strictEqual(champDisplayName("Nunu"), "Nunu & Willump");
    assert.strictEqual(champDisplayName("Jinx"), "Jinx");
  } finally {
    CHAMPS.nameById = saved;
  }
});

test("champDisplayName: an id the index does not hold reads as the id", () => {
  const saved = CHAMPS.nameById;
  CHAMPS.nameById = { ...NAMES };
  try {
    assert.strictEqual(champDisplayName("Zaahen"), "Zaahen");
  } finally {
    CHAMPS.nameById = saved;
  }
});

test("champDisplayName: before the index lands every id reads as itself", () => {
  const saved = CHAMPS.nameById;
  CHAMPS.nameById = {};
  try {
    assert.strictEqual(champDisplayName("MonkeyKing"), "MonkeyKing");
  } finally {
    CHAMPS.nameById = saved;
  }
});

test("champDisplayName: no id reads as an empty string, never 'undefined'", () => {
  assert.strictEqual(champDisplayName(undefined), "");
  assert.strictEqual(champDisplayName(null), "");
  assert.strictEqual(champDisplayName(""), "");
});

test("champDisplayName: never resolves through the prototype chain", () => {
  const saved = CHAMPS.nameById;
  CHAMPS.nameById = { ...NAMES };
  try {
    assert.strictEqual(champDisplayName("constructor"), "constructor");
    assert.strictEqual(champDisplayName("toString"), "toString");
    assert.strictEqual(champDisplayName("__proto__"), "__proto__");
  } finally {
    CHAMPS.nameById = saved;
  }
});

test("champDisplayName: a non-text or empty entry reads as the id", () => {
  const saved = CHAMPS.nameById;
  CHAMPS.nameById = { Annie: 1, Jinx: { name: "Jinx" }, Kaisa: "", Zed: null };
  try {
    assert.strictEqual(champDisplayName("Annie"), "Annie");
    assert.strictEqual(champDisplayName("Jinx"), "Jinx");
    assert.strictEqual(champDisplayName("Kaisa"), "Kaisa");
    assert.strictEqual(champDisplayName("Zed"), "Zed");
  } finally {
    CHAMPS.nameById = saved;
  }
});

// ---- loader ---------------------------------------------------------------

async function loadWith(indexBody, tag) {
  const seen = [];
  const events = [];
  const prevFetch = globalThis.fetch;
  const prevDoc = globalThis.document;
  globalThis.fetch = async (url) => {
    seen.push(String(url));
    if (String(url).startsWith("/data/champions_index.json")) {
      return { ok: true, json: async () => indexBody };
    }
    return { ok: false, json: async () => ({}) };
  };
  globalThis.document = { dispatchEvent: (ev) => { events.push(ev.type); } };
  try {
    const mod = await import(`./items_index.js?loader=${tag}`);
    // Let the loader IIFEs settle.
    for (let i = 0; i < 20 && !mod.CHAMPS.ready; i++) {
      await new Promise((r) => setTimeout(r, 0));
    }
    return { mod, seen, events };
  } finally {
    globalThis.fetch = prevFetch;
    globalThis.document = prevDoc;
  }
}

test("loader: the index's nameById reaches CHAMPS and champDisplayName", async () => {
  const { mod, seen, events } = await loadWith({
    version: "16.22.1",
    byId: { "62": "MonkeyKing" },
    byName: { monkeyking: "MonkeyKing" },
    nameById: { MonkeyKing: "Wukong" },
  }, "with-names");
  assert.strictEqual(mod.CHAMPS.ready, true);
  assert.deepStrictEqual(mod.CHAMPS.nameById, { MonkeyKing: "Wukong" });
  assert.strictEqual(mod.champDisplayName("MonkeyKing"), "Wukong");
  assert.ok(events.includes("rc:champs-ready"));
  // The cache-buster moved with the new field, so a copy cached before
  // nameById existed is not served in its place.
  const url = seen.find((u) => u.startsWith("/data/champions_index.json"));
  assert.ok(url && !url.includes("v=2026-04-26"), url);
});

test("loader: an index without nameById falls back to ids, never throws", async () => {
  const { mod } = await loadWith({
    version: "16.22.1",
    byId: { "62": "MonkeyKing" },
    byName: { monkeyking: "MonkeyKing" },
  }, "without-names");
  assert.strictEqual(mod.CHAMPS.ready, true);
  assert.deepStrictEqual(mod.CHAMPS.nameById, {});
  assert.strictEqual(mod.champDisplayName("MonkeyKing"), "MonkeyKing");
});
