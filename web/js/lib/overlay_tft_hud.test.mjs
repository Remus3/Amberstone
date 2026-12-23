// web/js/lib/overlay_tft_hud.test.mjs
//
// RM-2244: the overlay's STAGE / LEVEL / GOLD cells read /api/state tft_hud
// (tft/hud/publish.py) before the coach file's copy, and mark a value the
// server calls stale. Run with `node --test`. ASCII only.

import test from "node:test";
import assert from "node:assert";

import { tftOverlayModel } from "./overlay_tft.js";

const field = (value, stale = false) => ({ value, src: "ocr", captured_at: 1797800000, stale });

function state(fields) {
  const s = {
    mode_key: "tft",
    liveclient: { source: "tft_standalone", live_api: false, game_time_s: 700, standing: 2, hp: 61,
      board: [{ name: "Yorick", star: 2 }] },
    coach: { stage_round: "3-1", stage: 3, round: 1, level: 5, gold: 12, health: 61 },
  };
  if (fields) s.tft_hud = { fresh: true, captured_at: 1797800000, stale_after_s: 15, fields };
  return s;
}

const cells = (st) => Object.fromEntries(tftOverlayModel(st).vitals.map((v) => [v.key, v.text]));

test("a fresh HUD read wins over the older coach copy", () => {
  const c = cells(state({ stage: field("3-2"), level: field(6), gold: field(0) }));
  assert.deepEqual([c.stage, c.level, c.gold], ["3-2", "6", "0"]);
  assert.equal(tftOverlayModel(state({ level: field(6) })).board.count, "1/6");
});

const marks = (st) => tftOverlayModel(st).vitals.filter((v) => v.stale).map((v) => v.key);

test("an old HUD read is held and marked, and the older coach copy never replaces it", () => {
  const st = state({ stage: field("3-2", true), level: field(6, true), gold: field(40, true) });
  const c = cells(st);
  assert.deepEqual([c.stage, c.level, c.gold], ["3-2", "6", "40"]);
  assert.deepEqual(marks(st), ["stage", "level", "gold"]);
  assert.equal(tftOverlayModel(st).board.count, "1", "the board head has no mark, so it takes no old level");
  assert.deepEqual(marks(state({ stage: field("3-2"), gold: field(40, true) })), ["gold"]);
});

test("past the hold the server sends null: '-', unmarked, and not the coach copy", () => {
  const st = state({ stage: field(null, true), level: field(null, true), gold: field(null, true) });
  const c = cells(st);
  assert.deepEqual([c.stage, c.level, c.gold], ["-", "-", "-"]);
  assert.deepEqual(marks(st), []);
});

test("a scalar the HUD never read keeps the coach copy, each on its own", () => {
  const c = cells(state({ stage: field("3-2") }));
  assert.deepEqual([c.stage, c.level, c.gold], ["3-2", "5", "12"]);
  for (const st of [state(null), { ...state(null), tft_hud: null }, { ...state(null), tft_hud: { fields: [1] } }]) {
    const old = cells(st);
    assert.deepEqual([old.stage, old.level, old.gold], ["3-1", "5", "12"]);
  }
});

test("a malformed HUD value is never painted, and a missing stale flag is not fresh", () => {
  const c = cells(state({ stage: field("9-9"), level: field("6"), gold: field(-1) }));
  assert.deepEqual([c.stage, c.level, c.gold], ["-", "-", "-"]);
  assert.deepEqual(marks(state({ gold: { value: 40 } })), ["gold"]);
});

test("a HUD HP read wins over the round file, and placement stays on the file", () => {
  const c = cells(state({ hp: field(20) }));
  assert.equal(c.hp, "20");
  assert.equal(c.place, "#2");
  assert.equal(cells(state({ stage: field("3-2") })).hp, "61", "with no HP read the file is all there is");
});
