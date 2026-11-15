// web/js/lib/items_resolve.test.mjs
//
// S144-U-551 (closes S144-U-550): the tier order of _resolveItemId, the one
// name -> item id resolver behind the Builds page user-build icons
// (main.js _ubItemIconId), the in-game build tiles (item_build.js), the
// Active Match owned-item fallback (active_match.js _amOwnedItemIds), the
// next-buy model (next_buy.js) and the DS knob item csv
// (overlay_ds_controls.js _itemIds).
//
// The defect: tier 2 accepted a key the query merely STARTS WITH and let the
// SHORTEST key win, so a name that begins with a short item name resolved
// to that short item: "Boots of Lucidity" (the shipped user-build mock)
// drew 1001 Boots, not 3158 Ionian Boots of Lucidity.
//
// Pinned order: (1) exact; (2) a key the query is a prefix of, shortest
// wins ("Rabadon's"); (3) a key ENDING with the query, query at least 5
// chars, shortest wins ("Boots of Lucidity", "Deathcap"); (4) a key the
// query starts with, LONGEST wins (the most specific item the query
// names); (5) the 6-char stem, query at least 5 chars.
//
// The real web/data/items_index.json byName map is loaded, so the pins are
// the names the page resolves. ASCII only. Run with `node --test`.

import test from "node:test";
import assert from "node:assert";
import fs from "node:fs";

import { ITEMS, _itemResolveCache, _normItemName, _resolveItemId } from "./items_index.js";

const INDEX = JSON.parse(
  fs.readFileSync(new URL("../../data/items_index.json", import.meta.url), "utf8"));

function withIndex(fn) {
  const savedName = ITEMS.byName;
  const savedId = ITEMS.byId;
  ITEMS.byName = INDEX.byName;
  ITEMS.byId = INDEX.byId;
  _itemResolveCache.clear();
  try {
    fn();
  } finally {
    ITEMS.byName = savedName;
    ITEMS.byId = savedId;
    _itemResolveCache.clear();
  }
}

const r = (s) => {
  const id = _resolveItemId(s);
  return id == null ? null : String(id);
};

test("premise: the index holds the items these pins name", () => {
  const want = {
    boots: "1001",
    bootsofswiftness: "3009",
    ionianbootsoflucidity: "3158",
    rabadonsdeathcap: "3089",
    jakshotheprotean: "6665",
    infinityedge: "3031",
  };
  for (const [k, id] of Object.entries(want)) {
    assert.strictEqual(String(INDEX.byName[k]), id, k);
  }
});

test("every indexed display name resolves to an item of that name", () => {
  withIndex(() => {
    for (const [id, name] of Object.entries(INDEX.byId)) {
      const got = r(name);
      assert.ok(got, `${id} ${name} did not resolve`);
      assert.strictEqual(_normItemName(INDEX.byId[got]), _normItemName(name),
        `${name} resolved to ${got} ${INDEX.byId[got]}`);
    }
  });
});

test("a name that ends an item's name resolves to that item, not a short prefix", () => {
  withIndex(() => {
    assert.strictEqual(r("Boots of Lucidity"), "3158");
    assert.strictEqual(r("boots of lucidity"), "3158");
    assert.strictEqual(r("Deathcap"), "3089");
    assert.strictEqual(r("The Protean"), "6665");
  });
});

test("a query that runs past an item's name resolves to the longest such item", () => {
  withIndex(() => {
    assert.strictEqual(r("Boots of Swiftness (extra)"), "3009");
    assert.strictEqual(r("Infinity Edge x2"), "3031");
  });
});

test("the casual-prefix and stem tiers still resolve", () => {
  withIndex(() => {
    assert.strictEqual(r("Rabadon's"), "3089");
    assert.strictEqual(r("Ionian Boots"), "3158");
    assert.strictEqual(r("Infinite Edge"), "3031");
    assert.strictEqual(r("Boots"), "1001");
  });
});

test("a short query never takes the ends-with tier, and empty input is null", () => {
  withIndex(() => {
    assert.strictEqual(r("Ring"), null);
    assert.strictEqual(r(""), null);
    assert.strictEqual(r(null), null);
    assert.strictEqual(r("???"), null);
  });
});

test("a resolution is cached per normalised name and cleared with the cache", () => {
  withIndex(() => {
    assert.strictEqual(r("Boots of Lucidity"), "3158");
    assert.ok(_itemResolveCache.has("bootsoflucidity"));
    assert.strictEqual(r("BOOTS-of-lucidity"), "3158");
  });
});
