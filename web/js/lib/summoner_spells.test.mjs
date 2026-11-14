// web/js/lib/summoner_spells.test.mjs
//
// Summoner spell id -> icon slug / display name. Run with `node --test`
// (tests/test_summoner_spells_node_suite.py runs it in the gated suite).
// The table is shared by the champ-select spell chooser and the post-game
// loadout row (pgr_loadout.js), so a missing id renders a blank slot and a
// wrong slug renders a 404 that the img onerror hides.

import test from "node:test";
import assert from "node:assert";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

import { SUM_SPELLS, SUM_NAMES, sumImg, sumName } from "./summoner_spells.js";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const ROOT = path.resolve(HERE, "..", "..", "..");
const ICON_DIR = path.join(ROOT, "data", "icons", "spells");
const DDRAGON_DIR = path.join(ROOT, "data", "meta_build", "ddragon");

// Display names that deliberately differ from DDragon's: the Ultimate
// Spellbook slots are named "Placeholder" there, which reads as a bug in a
// tooltip.
const NAME_OVERRIDES = { 54: "Spellbook", 55: "Spellbook Smite" };

function newestSummonerJson() {
  const vers = fs.readdirSync(DDRAGON_DIR)
    .filter((d) => /^\d+(\.\d+)+$/.test(d))
    .filter((d) => fs.existsSync(path.join(DDRAGON_DIR, d, "summoner.json")))
    .sort((a, b) => {
      const pa = a.split(".").map(Number);
      const pb = b.split(".").map(Number);
      for (let i = 0; i < Math.max(pa.length, pb.length); i++) {
        const d = (pa[i] || 0) - (pb[i] || 0);
        if (d) return d;
      }
      return 0;
    });
  assert.ok(vers.length > 0, "no data/meta_build/ddragon/<ver>/summoner.json");
  const file = path.join(DDRAGON_DIR, vers[vers.length - 1], "summoner.json");
  return JSON.parse(fs.readFileSync(file, "utf8")).data;
}

test("characterization: the SR / ARAM set keeps its icon and name", () => {
  const want = {
    1: ["SummonerBoost", "Cleanse"], 3: ["SummonerExhaust", "Exhaust"],
    4: ["SummonerFlash", "Flash"], 6: ["SummonerHaste", "Ghost"],
    7: ["SummonerHeal", "Heal"], 11: ["SummonerSmite", "Smite"],
    12: ["SummonerTeleport", "Teleport"], 13: ["SummonerMana", "Clarity"],
    14: ["SummonerDot", "Ignite"], 21: ["SummonerBarrier", "Barrier"],
    32: ["SummonerSnowball", "Mark"],
  };
  for (const [id, [slug, name]] of Object.entries(want)) {
    assert.strictEqual(sumImg(Number(id)), `/icons/spells/${slug}.png`, id);
    assert.strictEqual(sumName(Number(id)), name, id);
  }
});

test("characterization: a canonical decimal string id still resolves", () => {
  assert.strictEqual(sumImg("4"), "/icons/spells/SummonerFlash.png");
  assert.strictEqual(sumName("14"), "Ignite");
  assert.strictEqual(sumName(" 4 "), "Flash");
  assert.strictEqual(sumName(4.0), "Flash");
});

test("S144-T-1635: Arena (CHERRY) spells resolve instead of a blank slot", () => {
  assert.strictEqual(sumImg(2201), "/icons/spells/SummonerCherryHold.png");
  assert.strictEqual(sumName(2201), "Flee");
  assert.strictEqual(sumImg(2202), "/icons/spells/SummonerCherryFlash.png");
  assert.strictEqual(sumName(2202), "Flash");
  assert.strictEqual(sumName("2202"), "Flash");
});

test("S144-T-1635: event-mode spells with a tracked icon resolve", () => {
  assert.strictEqual(sumImg(30), "/icons/spells/SummonerPoroRecall.png");
  assert.strictEqual(sumImg(31), "/icons/spells/SummonerPoroThrow.png");
  assert.strictEqual(sumImg(39), "/icons/spells/SummonerSnowURFSnowball_Mark.png");
  assert.strictEqual(sumName(39), "Mark");
  assert.strictEqual(sumImg(54), "/icons/spells/Summoner_UltBookPlaceholder.png");
  assert.strictEqual(sumImg(55), "/icons/spells/Summoner_UltBookSmitePlaceholder.png");
});

test("S144-T-1635: every table slug has an icon file (no hidden 404)", () => {
  for (const [id, slug] of Object.entries(SUM_SPELLS)) {
    assert.ok(fs.existsSync(path.join(ICON_DIR, `${slug}.png`)), `${id} -> ${slug}.png missing`);
  }
});

test("S144-T-1635: the table matches DDragon and covers every non-JADE spell", () => {
  const dd = newestSummonerJson();
  const byKey = {};
  for (const row of Object.values(dd)) byKey[Number(row.key)] = row;
  for (const [id, slug] of Object.entries(SUM_SPELLS)) {
    const row = byKey[Number(id)];
    assert.ok(row, `table id ${id} is not a DDragon spell`);
    assert.strictEqual(`${slug}.png`, row.image.full, `slug for ${id}`);
    const name = NAME_OVERRIDES[id] || row.name;
    assert.strictEqual(SUM_NAMES[id], name, `name for ${id}`);
  }
  // JADE-only spells carry no tracked icon and no RC mode route yet.
  for (const row of Object.values(dd)) {
    const modes = Array.isArray(row.modes) ? row.modes : [];
    if (modes.length && modes.every((m) => m === "JADE")) continue;
    assert.ok(Object.hasOwn(SUM_SPELLS, row.key), `DDragon spell ${row.key} ${row.id} missing`);
  }
});

test("characterization: the two exported tables share one key set", () => {
  assert.deepStrictEqual(Object.keys(SUM_SPELLS).sort(), Object.keys(SUM_NAMES).sort());
});

test("S144-T-1636: a non-integer or junk id is never coerced onto a real spell", () => {
  const junk = [true, 1.5, 4.5, 2 ** 32 + 4, [4], ["4"], "0x4", "4e0", "4.0", "+4",
    "4abc", "", "  ", null, undefined, NaN, Infinity, -4, 0, "0", -0,
    { valueOf: () => 4 }, "constructor", "__proto__", "toString"];
  for (const v of junk) {
    assert.strictEqual(sumImg(v), "", `sumImg(${String(v)})`);
    assert.strictEqual(sumName(v), "", `sumName(${String(v)})`);
  }
});

test("characterization: an integer id that is not a spell is blank, never an undefined slug", () => {
  for (const v of [2, 99, 2203, "99", 9007199254740993]) {
    assert.strictEqual(sumImg(v), "", `sumImg(${String(v)})`);
    assert.strictEqual(sumName(v), "", `sumName(${String(v)})`);
  }
});

test("S144-T-1636: a BigInt, Symbol or throwing object never throws", () => {
  const bad = [4n, Symbol("x"), { valueOf() { throw new Error("boom"); } },
    Object.create(null)];
  for (const v of bad) {
    assert.doesNotThrow(() => sumImg(v));
    assert.doesNotThrow(() => sumName(v));
    assert.strictEqual(sumImg(v), "");
    assert.strictEqual(sumName(v), "");
  }
});

test("S144-T-1637: the exported tables are frozen, so a caller cannot repoint a spell", () => {
  assert.ok(Object.isFrozen(SUM_SPELLS));
  assert.ok(Object.isFrozen(SUM_NAMES));
  try { SUM_SPELLS[4] = "../../evil"; } catch (_) { /* strict-mode TypeError is fine */ }
  try { SUM_NAMES[4] = "<img>"; } catch (_) { /* strict-mode TypeError is fine */ }
  assert.strictEqual(sumImg(4), "/icons/spells/SummonerFlash.png");
  assert.strictEqual(sumName(4), "Flash");
});
