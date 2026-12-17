// web/js/lib/ds_queue_mode.test.mjs
//
// S144-U-677: dsModeForQueue is the queue_id -> DS mode table the sweep,
// matchup and profile cards now read. It must answer what the relscore, knobs
// and statcheck cards answer for the same queue, or the cards in one Active
// Match pane would ask their routes for different modes. S144-U-682: those
// three now import this function, so the pin is identity plus agreement on
// junk input. Run with `node --test`. ASCII only.

import test from "node:test";
import assert from "node:assert";

import { dsModeForQueue } from "./ds_queue_mode.js";
import { CS_ADAPT_MODE } from "./cs_adaptation.js";
import { queueIdOf } from "./queue_names.js";
import { __test as relscore } from "../panels/ds_relscore.js";
import { __test as knobs } from "../panels/ds_knobs.js";
import { __test as statcheck } from "../panels/ds_statcheck.js";

// The core-pinned family table's keys (S144-U-907), plus integer queues
// outside it: 0 (none), 900 ARURF, 1020 One for All, 1400 Ultimate
// Spellbook, 1900 URF, 1090 TFT, 2300 Brawl, a negative.
const QUEUES = [
  ...Object.keys(CS_ADAPT_MODE).map(Number),
  0, 900, 1020, 1400, 1900, 1090, 2300, -1,
];

test("the three queues Active Match sends map to SR / ARAM / ARENA", () => {
  // active_match.js _amDsSyntheticCs: sr -> 420, aram -> 450, arena -> 1750.
  assert.strictEqual(dsModeForQueue(420), "SR");
  assert.strictEqual(dsModeForQueue(450), "ARAM");
  assert.strictEqual(dsModeForQueue(1750), "ARENA");
  assert.strictEqual(dsModeForQueue(2400), "ARAM");
});

test("every answer is one the DS routes accept", () => {
  for (const q of QUEUES) {
    assert.ok(["SR", "ARAM", "ARENA"].includes(dsModeForQueue(q)), String(q));
  }
});

// S144-U-682: junk a queue_id can hold. relscore and knobs used to read
// `queueId | 0`, which turned 450.5, "450.5", [450] and [1750] into a real
// queue (ARAM / ARENA) while statcheck and this table answered SR.
const JUNK = [
  450.5, "450.5", 1750.9, "1750.9", [450], [1750], ["450"], true, false,
  undefined, null, "", "abc", NaN, Infinity, -Infinity, {}, [],
  { valueOf: () => 450 }, { toString: () => "1750" },
];

test("it agrees with the relscore, knobs and statcheck cards", () => {
  for (const q of [...QUEUES, ...JUNK]) {
    const want = dsModeForQueue(q);
    assert.strictEqual(relscore._modeForQueue(q), want, `relscore ${String(q)}`);
    assert.strictEqual(knobs._modeForQueue(q), want, `knobs ${String(q)}`);
    assert.strictEqual(statcheck._modeFromQueue(q), want, `statcheck ${String(q)}`);
  }
});

test("S144-U-682: the three cards read this one table, not a copy", () => {
  // The same function object, so a queue added here reaches every card.
  assert.strictEqual(relscore._modeForQueue, dsModeForQueue);
  assert.strictEqual(knobs._modeForQueue, dsModeForQueue);
  assert.strictEqual(statcheck._modeFromQueue, dsModeForQueue);
  for (const m of [relscore, knobs, statcheck]) {
    for (const k of Object.keys(m)) {
      assert.ok(!/MODE_MAP/.test(k), `a card still exports its own table ${k}`);
    }
  }
});

test("S144-U-682: a non-integer queue is SR on every card", () => {
  for (const q of [450.5, "450.5", 1750.9, [450], [1750], ["450"], true]) {
    assert.strictEqual(dsModeForQueue(q), "SR", String(q));
    assert.strictEqual(relscore._modeForQueue(q), "SR", `relscore ${String(q)}`);
    assert.strictEqual(knobs._modeForQueue(q), "SR", `knobs ${String(q)}`);
  }
});

test("a digit string reads as its number; anything else is SR", () => {
  assert.strictEqual(dsModeForQueue("450"), "ARAM");
  assert.strictEqual(dsModeForQueue("1750"), "ARENA");
  for (const v of [undefined, null, "", "abc", NaN, 450.5, {}, [], true]) {
    assert.strictEqual(dsModeForQueue(v), "SR", String(v));
  }
});

// S144-U-907: the DS mode is the queue's family in the core-pinned table
// (lib/cs_adaptation.js CS_ADAPT_MODE, held equal to core/queue_modes.py by
// tests/test_cs_adaptation_queue_parity_true_audit_s144t508.py), not a
// hand-kept subset. The old copy held ARAM for 450 / 920 / 2400 only, so 720
// ARAM Clash and the ARAM Mayhem variants asked the DS routes for SR.
const FAMILY_TO_DS = { sr: "SR", aram: "ARAM", arena: "ARENA" };

test("S144-U-907: every queue in the family table asks its family's DS mode", () => {
  const keys = Object.keys(CS_ADAPT_MODE);
  assert.ok(keys.length >= 20, `family table has only ${keys.length} ids`);
  for (const k of keys) {
    const want = FAMILY_TO_DS[CS_ADAPT_MODE[k]];
    assert.ok(want, `unknown family ${CS_ADAPT_MODE[k]} for ${k}`);
    assert.strictEqual(dsModeForQueue(Number(k)), want, `queue ${k}`);
    assert.strictEqual(dsModeForQueue(k), want, `queue "${k}"`);
  }
});

test("S144-U-907: 720 ARAM Clash and every ARAM Mayhem id ask ARAM", () => {
  for (const q of [450, 720, 920, 2400, 2401, 2403, 2405, 2410, 2450]) {
    assert.strictEqual(dsModeForQueue(q), "ARAM", String(q));
    assert.strictEqual(relscore._modeForQueue(q), "ARAM", `relscore ${q}`);
    assert.strictEqual(knobs._modeForQueue(q), "ARAM", `knobs ${q}`);
    assert.strictEqual(statcheck._modeFromQueue(q), "ARAM", `statcheck ${q}`);
  }
});

test("S144-U-907: the rotating Rift queues and unknown ids stay SR", () => {
  // 900 / 1020 / 1400 / 1900 route to MODE_BRAWL in game and are absent from
  // the family table on purpose; every DS route accepts SR.
  for (const q of [900, 1020, 1400, 1900, 1090, 2300, 0, -1, 999999]) {
    assert.strictEqual(dsModeForQueue(q), "SR", String(q));
  }
});

test("S144-U-907: an id is read the way lib/queue_names.js queueIdOf reads it", () => {
  // Number() read these as a real queue: a leading zero or sign, padding, a
  // decimal point, an exponent, hex. queueIdOf (and so champ select's
  // family read) answers none of them, so neither does the DS mode.
  const odd = ["0450", "+450", " 450", "450 ", "450.0", "4.5e2", "0x1c2",
    "01750", "1750.0", "2401.", "1.75e3"];
  for (const v of odd) {
    assert.strictEqual(queueIdOf(v), null, `queueIdOf ${JSON.stringify(v)}`);
    assert.strictEqual(dsModeForQueue(v), "SR", JSON.stringify(v));
  }
  // 450.0 the NUMBER is the integer 450.
  assert.strictEqual(dsModeForQueue(450.0), "ARAM");
  assert.strictEqual(dsModeForQueue(Number.MAX_SAFE_INTEGER + 1), "SR");
});

test("S144-U-907: no inherited key on the table reads as a mode", () => {
  for (const v of ["constructor", "__proto__", "toString", "hasOwnProperty",
    "valueOf", "sr", "aram", "arena"]) {
    assert.strictEqual(dsModeForQueue(v), "SR", v);
  }
});
