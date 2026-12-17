// web/js/panels/ds_live_level_s144u675.test.mjs
//
// S144-U-675: the Active Match relative item power card (ds_relscore.js) and
// fight model card (ds_knobs.js) ask the DS engine at the operator's live
// champion level. active_match.js _amDsSyntheticCs carries it as live_level
// (coach row level, else the liveclient summary level); each card reads it
// when it is an integer 1..18 and keeps its old 11 otherwise (champ select,
// a missing or junk level). The headless render pin is
// tests/snapshot_panels/test_am_ds_cards_live_level_s144u675.py.
// Run with `node --test`. ASCII only.

import test from "node:test";
import assert from "node:assert";

import { CHAMPS } from "../lib/items_index.js";
import { __test as am } from "./active_match.js";
import { __test as rel } from "./ds_relscore.js";
import { __test as knobs } from "./ds_knobs.js";

function seedChamps() {
  CHAMPS.byId = { "235": "Senna", "157": "Yasuo" };
  CHAMPS.byName = { senna: "Senna", yasuo: "Yasuo" };
  CHAMPS.version = "16.23.1";
  CHAMPS.ready = true;
}

test("_amLiveLevel: the coach row's level wins", () => {
  assert.strictEqual(am._amLiveLevel({ level: 13 }, { level: 9 }), 13);
  assert.strictEqual(am._amLiveLevel({ level: "16" }, null), 16);
});

test("_amLiveLevel: the liveclient level stands in for a missing coach level", () => {
  assert.strictEqual(am._amLiveLevel({}, { level: 9 }), 9);
  assert.strictEqual(am._amLiveLevel({ level: 0 }, { level: 7 }), 7);
  assert.strictEqual(am._amLiveLevel(null, { level: 18 }), 18);
});

test("_amLiveLevel: no integer 1..18 anywhere is 0", () => {
  for (const bad of [undefined, null, 0, -1, 19, 12.5, "", "abc", true, [13], NaN]) {
    assert.strictEqual(am._amLiveLevel({ level: bad }, { level: bad }), 0, String(bad));
  }
  assert.strictEqual(am._amLiveLevel(null, null), 0);
});

test("_amDsSyntheticCs carries live_level", () => {
  seedChamps();
  const cs = am._amDsSyntheticCs({ champion: "Senna", level: 13 },
                                 { mode: "aram", liveclient: { level: 13 } });
  assert.ok(cs);
  assert.strictEqual(cs.live_level, 13);
  assert.strictEqual(cs.queue_id, 450);
  const none = am._amDsSyntheticCs({ champion: "Senna" }, { mode: "sr" });
  assert.strictEqual(none.live_level, 0);
});

for (const [name, mod] of [["ds_relscore", rel], ["ds_knobs", knobs]]) {
  test(`${name} _levelFor: a live level 1..18 is used`, () => {
    for (const lv of [1, 9, 11, 13, 18]) {
      assert.strictEqual(mod._levelFor({ live_level: lv }), lv);
    }
  });

  test(`${name} _levelFor: champ select and junk keep 11`, () => {
    for (const cs of [null, undefined, {}, { live_level: 0 },
      { live_level: 19 }, { live_level: 12.5 }, { live_level: "13" },
      { live_level: null }]) {
      assert.strictEqual(mod._levelFor(cs), 11, JSON.stringify(cs));
    }
  });
}
