// web/js/panels/objective_chips.test.mjs
//
// QA4 overlay objective respawn chips - pure-logic tests. Run with `node --test`.
// The DOM render (renderObjectiveChips) is exercised in the overlay at runtime;
// these pin the ETA math (latest kill + spawn cycle), the formatting, and the
// up-now edge so a glance chip can never show a stale "in 0:30" once it is up.
//
// Live Client carries neutral-objective KILL events (dashboard/_liveclient.py
// objective_events: {name, killer_team, down_at_s}); it carries NO jungle-camp
// events, so QA4 is objective-only (camps are infeasible from this feed, same
// gap as wards). Pre-first-kill there is no chip - the cue appears once an
// objective has been taken and a respawn is pending.

import test from "node:test";
import assert from "node:assert";

import { __test } from "./objective_chips.js";

const { OBJ_CYCLE, objectiveEtas, fmtEta, objectiveChipsHtml } = __test;

test("OBJ_CYCLE matches the codebase spawn-cycle constants", () => {
  assert.strictEqual(OBJ_CYCLE.dragon, 300);
  assert.strictEqual(OBJ_CYCLE.baron, 360);
  assert.strictEqual(OBJ_CYCLE.elder, 360);
});

test("objectiveEtas: empty / garbage / no game clock -> no chips", () => {
  assert.deepStrictEqual(objectiveEtas([], 600), []);
  assert.deepStrictEqual(objectiveEtas(null, 600), []);
  assert.deepStrictEqual(objectiveEtas("nope", 600), []);
  assert.deepStrictEqual(objectiveEtas([{ name: "dragon", down_at_s: 300 }], NaN), []);
});

test("objectiveEtas: a dragon kill yields a respawn ETA = kill + 300", () => {
  // killed at 5:00 (300s); now 6:00 (360s) -> respawn at 600s -> 240s out
  const out = objectiveEtas([{ name: "dragon", down_at_s: 300 }], 360);
  assert.strictEqual(out.length, 1);
  assert.strictEqual(out[0].name, "dragon");
  assert.strictEqual(out[0].etaS, 240);
  assert.strictEqual(out[0].up, false);
});

test("objectiveEtas: an objective already respawned reads UP (eta clamped to 0)", () => {
  // baron killed at 600s, cycle 360 -> respawn 960s; now 1000s -> past due
  const out = objectiveEtas([{ name: "baron", down_at_s: 600 }], 1000);
  assert.strictEqual(out[0].up, true);
  assert.strictEqual(out[0].etaS, 0);
});

test("objectiveEtas: uses the LATEST kill of an objective", () => {
  const events = [
    { name: "dragon", down_at_s: 300 },
    { name: "dragon", down_at_s: 700 }, // most recent
  ];
  // latest 700 + 300 = 1000; now 800 -> 200 out
  const out = objectiveEtas(events, 800);
  assert.strictEqual(out.length, 1);
  assert.strictEqual(out[0].etaS, 200);
});

test("objectiveEtas: orders baron, dragon and includes only taken objectives", () => {
  const events = [
    { name: "dragon", down_at_s: 300 },
    { name: "baron", down_at_s: 400 },
  ];
  const out = objectiveEtas(events, 500);
  assert.deepStrictEqual(out.map((c) => c.name), ["baron", "dragon"]);
  // herald never taken -> absent
  assert.ok(!out.some((c) => c.name === "herald"));
});

test("objectiveEtas: unknown objective names + non-numeric times are ignored", () => {
  const events = [
    { name: "voidgrub", down_at_s: 300 },     // not a tracked objective
    { name: "dragon", down_at_s: "later" },   // non-numeric time
    { name: "baron", down_at_s: 400 },        // the one good event
  ];
  const out = objectiveEtas(events, 450);
  assert.deepStrictEqual(out.map((c) => c.name), ["baron"]);
});

test("fmtEta: M:SS with zero-padded seconds, rounded up, never negative", () => {
  assert.strictEqual(fmtEta(0), "0:00");
  assert.strictEqual(fmtEta(65), "1:05");
  assert.strictEqual(fmtEta(125.9), "2:06");
  assert.strictEqual(fmtEta(0.4), "0:01"); // S144-U-619: never 0:00 while down
  assert.strictEqual(fmtEta(-10), "0:00");
});

test("objectiveChipsHtml: empty list -> empty string", () => {
  assert.strictEqual(objectiveChipsHtml([]), "");
  assert.strictEqual(objectiveChipsHtml(null), "");
});

test("objectiveChipsHtml: renders label + ETA, and UP for a respawned objective", () => {
  const html = objectiveChipsHtml([
    { name: "baron", label: "BARON", etaS: 90, up: false },
    { name: "dragon", label: "DRAKE", etaS: 0, up: true },
  ]);
  assert.ok(html.includes("obj-chip"));
  assert.ok(html.includes("baron"));
  assert.ok(html.includes("BARON"));
  assert.ok(html.includes("1:30"));
  assert.ok(html.includes("DRAKE"));
  assert.ok(html.includes("UP"));
  assert.ok(html.includes("is-up"));
});

// --- s144 true-audit (S144-T-1852..1856) -------------------------------------
// Ground truth: core/sr_schedule.py (herald_first 900 official, no herald
// respawn row, herald_despawn 1200; elder_after_soul / elder_respawn 360) and
// the hardened sibling web/js/panels/objective_gauges.js (S144-T-876 _finite,
// the soul / Elder rules), whose literals tests/test_sr_schedule_s156.py pins.

import { __test as gaugesTest } from "./objective_gauges.js";
import { renderObjectiveChips, _resetObjectiveChips } from "./objective_chips.js";

const drake = (t, team = "ally", type = "Fire") =>
  ({ name: "dragon", killer_team: team, down_at_s: t, dragon_type: type });

test("S144-T-1852: Rift Herald never respawns, so a herald take is no chip", () => {
  // Herald spawns once (15:00) and is gone by Baron (20:00): a take at 16:00
  // used to count to a 22:00 'respawn' and then read HERALD UP all game.
  assert.deepStrictEqual(objectiveEtas([{ name: "herald", down_at_s: 960 }], 1000), []);
  assert.deepStrictEqual(objectiveEtas([{ name: "herald", down_at_s: 960 }], 2400), []);
  assert.ok(!Object.hasOwn(OBJ_CYCLE, "herald"));
});

test("S144-T-1852: the chip cycles equal the pinned schedule mirror", () => {
  const S = gaugesTest.OG_SCHED;
  assert.strictEqual(OBJ_CYCLE.dragon, S.drakeRespawnS);
  assert.strictEqual(OBJ_CYCLE.baron, S.baronRespawnS);
  assert.strictEqual(OBJ_CYCLE.elder, S.elderRespawnS);
  assert.strictEqual(OBJ_CYCLE.elderAfterSoul, S.elderAfterSoulS);
  assert.strictEqual(OBJ_CYCLE.soulStacks, S.soulSecuredStacks);
});

test("S144-T-1853: after a soul the pit's next spawn is ELDER at soul + 360", () => {
  const ev = [drake(300), drake(700), drake(1100), drake(1500)];
  const out = objectiveEtas(ev, 1600);
  assert.strictEqual(out.length, 1);
  assert.strictEqual(out[0].name, "dragon");
  assert.strictEqual(out[0].label, "ELDER");
  assert.strictEqual(out[0].etaS, 260); // 1500 + 360 - 1600, not 200
  assert.strictEqual(out[0].up, false);
  // 4 drakes split 2/2 is no soul: still the elemental 300 s respawn.
  const split = [drake(300), drake(700, "enemy"), drake(1100), drake(1500, "enemy")];
  assert.deepStrictEqual(objectiveEtas(split, 1600)[0],
    { name: "dragon", label: "DRAKE", etaS: 200, up: false });
});

test("S144-T-1853: an Elder take counts to the next Elder at + 360", () => {
  const ev = [drake(300), drake(700), drake(1100), drake(1500), drake(1900, "enemy", "Elder")];
  const out = objectiveEtas(ev, 2000);
  assert.deepStrictEqual(out[0], { name: "dragon", label: "ELDER", etaS: 260, up: false });
  // A lone Elder-typed take (case / space tolerant) is still an Elder.
  const lone = objectiveEtas([drake(1900, "ally", " elder ")], 2300);
  assert.deepStrictEqual(lone[0], { name: "dragon", label: "ELDER", etaS: 0, up: true });
});

test("S144-T-1853: the soul rule agrees with the gauges sibling on unresolved killers", () => {
  // 4 elemental drakes with one unknown killer: a possible soul -> Elder.
  const ev = [drake(300), drake(700), drake(1100, "unknown"), drake(1500)];
  assert.strictEqual(gaugesTest._soulSecuredAt(ev), 1500);
  assert.strictEqual(objectiveEtas(ev, 1600)[0].label, "ELDER");
});

test("S144-T-1854: a null / blank / bool / array clock is no clock, not 0:00", () => {
  const ev = [{ name: "baron", down_at_s: 1500 }];
  for (const gt of [null, "", " ", false, true, [], [1600], {}, -5, Infinity]) {
    assert.deepStrictEqual(objectiveEtas(ev, gt), [], String(gt));
  }
  // A plain decimal string clock is read (the server may stringify).
  assert.strictEqual(objectiveEtas(ev, "1600")[0].etaS, 260);
});

test("S144-T-1854: a null / blank / bool / negative take time is no take", () => {
  for (const t of [null, "", " ", false, true, [], [100], -1, "1e999"]) {
    assert.deepStrictEqual(objectiveEtas([{ name: "baron", down_at_s: t }], 1600), [], String(t));
  }
  assert.strictEqual(objectiveEtas([{ name: "baron", down_at_s: "1500" }], 1600)[0].etaS, 260);
});

test("S144-T-1855: only an own string objective name is tracked", () => {
  for (const name of [["dragon"], ["baron"], "toString", "constructor", "__proto__",
                      "elder", "soulStacks", "Dragon", null]) {
    assert.deepStrictEqual(objectiveEtas([{ name, down_at_s: 1500 }], 1600), [], String(name));
  }
});

test("S144-T-1856: a pending chip never reads 0:00 and the ETA is whole seconds up", () => {
  const near = objectiveEtas([{ name: "baron", down_at_s: 1000 }], 1359.6);
  assert.deepStrictEqual(near[0], { name: "baron", label: "BARON", etaS: 1, up: false });
  assert.notStrictEqual(objectiveChipsHtml(near).includes(">0:00<"), true);
  const frac = objectiveEtas([{ name: "baron", down_at_s: 1000 }], 1300.2);
  assert.strictEqual(frac[0].etaS, 60); // 59.8 s left reads 1:00, not 0:59
});

function fakeDom(shell) {
  const mount = { innerHTML: "", hidden: true };
  globalThis.document = {
    body: { dataset: { shell } },
    getElementById: (id) => (id === "am-obj-chips" ? mount : null),
  };
  return mount;
}

test("S144-T-1856: leaving and re-entering the overlay repaints an unchanged tick", () => {
  _resetObjectiveChips();
  const mount = fakeDom("overlay");
  const lc = { game_time_s: 1600, objective_events: [{ name: "baron", down_at_s: 1500 }] };
  renderObjectiveChips(lc);
  assert.strictEqual(mount.hidden, false);
  assert.ok(mount.innerHTML.includes("4:20"));
  document.body.dataset.shell = "dashboard";
  renderObjectiveChips(lc);
  assert.strictEqual(mount.hidden, true);
  document.body.dataset.shell = "overlay";
  renderObjectiveChips(lc);
  assert.strictEqual(mount.hidden, false, "same sig must not leave the chips hidden");
  delete globalThis.document;
  _resetObjectiveChips();
});

test("S144-T-1854: a junk liveclient block hides the chips, never throws", () => {
  _resetObjectiveChips();
  const mount = fakeDom("overlay");
  for (const lc of [null, 5, "x", [], { game_time_s: null, objective_events: [{ name: "baron", down_at_s: 1 }] }]) {
    renderObjectiveChips(lc);
    assert.strictEqual(mount.hidden, true);
    assert.strictEqual(mount.innerHTML, "");
  }
  delete globalThis.document;
  _resetObjectiveChips();
});

test("S144-T-1855: the schedule and label tables are frozen", () => {
  assert.ok(Object.isFrozen(OBJ_CYCLE));
  assert.ok(Object.isFrozen(__test.OBJ_LABEL));
});
