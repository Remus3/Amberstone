// web/js/lib/match_family.test.mjs
//
// S144-U-911: matchFamily(queueId, gameMode) is the one read the Post Game
// Review and the archived review make of a finished game's family (sr / aram
// / arena). The queue id is read from the core-pinned family table
// (lib/cs_adaptation.js CS_ADAPT_MODE, held equal to core/queue_modes.py), the
// stored gameMode text is the fallback. Run with `node --test`. ASCII only.

import test from "node:test";
import assert from "node:assert";

import { matchFamily } from "./match_family.js";
import { CS_ADAPT_MODE } from "./cs_adaptation.js";

test("every queue the core-pinned table holds reads its own family", () => {
  for (const [q, fam] of Object.entries(CS_ADAPT_MODE)) {
    assert.strictEqual(matchFamily(Number(q), ""), fam, `queue ${q}`);
    assert.strictEqual(matchFamily(q, null), fam, `queue "${q}"`);
  }
});

test("the ARAM queues the hand-rolled checks missed read aram with no game mode", () => {
  // 720 ARAM Clash, 920 Poro King and the ARAM Mayhem variants: the old
  // checks held 450 / 2400 only, so a blank game_mode read them as SR.
  for (const q of [720, 920, 2401, 2403, 2405, 2410, 2450]) {
    assert.strictEqual(matchFamily(q, ""), "aram", String(q));
    assert.strictEqual(matchFamily(q, undefined), "aram", String(q));
  }
});

test("the stored game mode decides when the queue says nothing", () => {
  assert.strictEqual(matchFamily(0, "ARAM"), "aram");
  assert.strictEqual(matchFamily(null, "KIWI"), "aram");
  assert.strictEqual(matchFamily(undefined, " kiwi "), "aram");
  assert.strictEqual(matchFamily(0, "CHERRY"), "arena");
  assert.strictEqual(matchFamily(null, "cherry"), "arena");
  assert.strictEqual(matchFamily(0, "CLASSIC"), "sr");
  assert.strictEqual(matchFamily(0, ""), "sr");
});

test("the store row's ARENA mode word reads arena", () => {
  // S144-U-912: core/match_db.py stores mode SR / ARAM / ARENA / BRAWL / TFT
  // (data/match_history.db holds 28 ARENA rows), and last_match.js
  // _pgrInferMode falls back to that word when the enriched game mode is
  // blank. dashboard/builders_last_match.py _is_arena_game already reads
  // ARENA as Arena; the old read here called it "sr".
  assert.strictEqual(matchFamily(0, "ARENA"), "arena");
  assert.strictEqual(matchFamily(null, " arena "), "arena");
  assert.strictEqual(matchFamily(undefined, "Arena"), "arena");
  // The other store words keep their family.
  assert.strictEqual(matchFamily(null, "SR"), "sr");
  assert.strictEqual(matchFamily(null, "BRAWL"), "sr");
  assert.strictEqual(matchFamily(null, "TFT"), "sr");
  // An ARAM queue still wins over a stray ARENA word, as ARAM did before.
  assert.strictEqual(matchFamily(450, "ARENA"), "aram");
});

test("an ARAM or Arena game mode wins over a Rift or unknown queue", () => {
  // The old checks were an OR of queue and game mode; that stays.
  assert.strictEqual(matchFamily(420, "ARAM"), "aram");
  assert.strictEqual(matchFamily(830, "CHERRY"), "arena");
  assert.strictEqual(matchFamily(3140, "KIWI"), "aram");
});

test("rotating and unknown queues with a Rift game mode stay sr", () => {
  for (const [q, gm] of [[900, "URF"], [1020, "ONEFORALL"], [1300, "NEXUSBLITZ"],
    [1400, "ULTBOOK"], [1900, "URF"], [3140, "PRACTICETOOL"], [480, "SWIFTPLAY"]]) {
    assert.strictEqual(matchFamily(q, gm), "sr", `${q} ${gm}`);
  }
});

test("junk never throws and never names a family the table does not", () => {
  const JUNK = [
    450.5, "450.5", "0450", " 450", "450.0", "0x1c2", [450], [1750], true,
    false, NaN, Infinity, -1, {}, [], { valueOf: () => 450 },
    { toString: () => "1750" }, "constructor", "__proto__",
  ];
  const GM = [undefined, null, 5, true, {}, ["ARAM"], { toString: () => "ARAM" }, "", "   "];
  for (const q of JUNK) {
    for (const gm of GM) {
      assert.strictEqual(matchFamily(q, gm), "sr", `${String(q)} / ${String(gm)}`);
    }
  }
});
