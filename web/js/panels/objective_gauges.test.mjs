// web/js/panels/objective_gauges.test.mjs
//
// OQ16 objective gauge cluster - pure-logic tests. Run with `node --test`.
// The DOM render (renderObjectiveGauges) is exercised by the rendered
// Chromium harness (tests/snapshot_panels/test_objective_gauges_view.py);
// these pin the schedule mirror of core/event_callouts.py (drake soul
// suppression, kill-anchored respawns, the static cadence + active window,
// the soul-driven Elder, s156 RM-518) and the honest no-data gates - the same
// discipline as objective_chips.test.mjs.

import test from "node:test";
import assert from "node:assert";

import {
  __test, renderObjectiveGauges, _resetObjectiveGauges,
} from "./objective_gauges.js";

const {
  OG_SCHED, computeGauges, _alertTier, _drakeDial, fmtEta, dialHtml, gaugesSig,
  gaugesHtml,
} = __test;

function byKey(dials, key) {
  return dials.find((d) => d.key === key);
}

test("OG_SCHED mirrors the core/event_callouts.py constants", () => {
  assert.strictEqual(OG_SCHED.drakeFirstS, 300);
  assert.strictEqual(OG_SCHED.drakeRespawnS, 300);
  assert.strictEqual(OG_SCHED.baronFirstS, 1200);
  assert.strictEqual(OG_SCHED.baronRespawnS, 360);
  assert.strictEqual(OG_SCHED.elderAfterSoulS, 360);
  assert.strictEqual(OG_SCHED.elderRespawnS, 360);
  assert.strictEqual(OG_SCHED.elderNominalS, undefined); // invented 35:00 marker gone
  assert.strictEqual(OG_SCHED.activeWindowS, 30);
  assert.strictEqual(OG_SCHED.soulSecuredStacks, 4);
});

test("computeGauges: honest no-data whole-widget gates", () => {
  // Not SR -> null (ARAM/Arena have no epic objectives).
  assert.strictEqual(computeGauges("aram", { game_time_s: 300 }, null), null);
  assert.strictEqual(computeGauges("", { game_time_s: 300 }, null), null);
  // SR but no live game clock -> null.
  assert.strictEqual(computeGauges("sr", null, null), null);
  assert.strictEqual(computeGauges("sr", {}, null), null);
  assert.strictEqual(computeGauges("sr", { game_time_s: "x" }, null), null);
});

test("computeGauges: early SR game - static first-spawn countdowns", () => {
  const dials = computeGauges("sr", { game_time_s: 60, objective_events: [] });
  assert.strictEqual(dials.length, 3);
  const drake = byKey(dials, "drake");
  assert.strictEqual(drake.state, "eta");
  assert.strictEqual(drake.etaS, 240); // 300 - 60
  const baron = byKey(dials, "baron");
  assert.strictEqual(baron.state, "eta");
  assert.strictEqual(baron.etaS, 1140); // 1200 - 60
  // No soul yet -> Elder cannot exist -> "-" (s156: no invented 35:00 marker).
  const elder = byKey(dials, "elder");
  assert.strictEqual(elder.state, "none");
});

test("drake: kill-anchored respawn = last elemental kill + 300", () => {
  const ev = [{ name: "dragon", killer_team: "ally", down_at_s: 300, dragon_type: "Fire" }];
  const dials = computeGauges("sr", { game_time_s: 360, objective_events: ev }, null);
  const drake = byKey(dials, "drake");
  assert.strictEqual(drake.state, "eta");
  assert.strictEqual(drake.etaS, 240); // 300 + 300 - 360
  // Once past the anchor the pit really is up - UP until the next kill event.
  const up = computeGauges("sr", { game_time_s: 700, objective_events: ev }, null);
  assert.strictEqual(byKey(up, "drake").state, "up");
  assert.strictEqual(byKey(up, "drake").frac, 1);
});

test("drake: an Elder kill is NOT an elemental respawn anchor", () => {
  // Mirror of _last_kill_t(elemental_only=True) - the Elder take must not move
  // the elemental drake timer. Tested on _drakeDial directly: computeGauges now
  // suppresses the whole drake dial once Elder is taken (the redundant-pit rule),
  // which would otherwise mask this internal property.
  const ev = [
    { name: "dragon", killer_team: "ally", down_at_s: 300, dragon_type: "Fire" },
    { name: "dragon", killer_team: "enemy", down_at_s: 900, dragon_type: "Elder" },
  ];
  assert.strictEqual(_drakeDial(ev, 910).state, "up"); // 300+300=600 < 910
});

test("drake: soul secured (4 elemental) suppresses the dial to '-'", () => {
  const ev = [];
  for (let i = 0; i < 4; i++) {
    ev.push({ name: "dragon", killer_team: "ally", down_at_s: 300 + i * 320,
              dragon_type: "Fire" });
  }
  const dials = computeGauges("sr", { game_time_s: 1600, objective_events: ev }, null);
  assert.strictEqual(byKey(dials, "drake").state, "none");
  assert.strictEqual(byKey(dials, "drake").frac, 0);
});

test("drake static, event data present: UP from 5:00 until a take (S144-T-874)", () => {
  // Mirror of core/event_callouts._objective_callouts RM-308(b): a list (even
  // []) is event DATA, and drakes respawn 5:00 after a TAKE, never on a
  // game-start grid - so with no take on record the first drake is STILL
  // STANDING. The old JS counted down to a fabricated 10:00 grid spawn.
  const inWin = computeGauges("sr", { game_time_s: 310, objective_events: [] }, null);
  assert.strictEqual(byKey(inWin, "drake").state, "up");
  for (const gt of [340, 360, 599, 600, 610, 900, 1500]) {
    const d = byKey(computeGauges("sr", { game_time_s: gt, objective_events: [] }), "drake");
    assert.strictEqual(d.state, "up", `gt ${gt}`);
    assert.strictEqual(d.frac, 1, `gt ${gt}`);
    assert.strictEqual(d.alert, "", `gt ${gt}`);
  }
  // A Baron or Herald take is event data too, and still no drake take.
  const ev = [{ name: "baron", killer_team: "ally", down_at_s: 1300 }];
  assert.strictEqual(
    byKey(computeGauges("sr", { game_time_s: 1400, objective_events: ev }), "drake").state,
    "up");
});

test("drake static, NO event data: only the 30s spawn window is a fact (S144-T-874)", () => {
  // objective_events null / absent / not a list = NO DATA (RM-308(b)): before
  // 5:00 the first-spawn countdown is a fact, inside the 30s window UP is a
  // fact, after it whether the drake was taken is unknowable -> "-" (Python
  // emits no row), never the old 5:00-grid guess.
  for (const events of [null, undefined, "x", 7, { a: 1 }]) {
    const lc = { game_time_s: 60 };
    if (events !== undefined) lc.objective_events = events;
    assert.strictEqual(byKey(computeGauges("sr", lc), "drake").state, "eta");
    assert.strictEqual(byKey(computeGauges("sr", lc), "drake").etaS, 240);
    lc.game_time_s = 330;
    assert.strictEqual(byKey(computeGauges("sr", lc), "drake").state, "up");
    for (const gt of [331, 340, 600, 900]) {
      lc.game_time_s = gt;
      const d = byKey(computeGauges("sr", lc), "drake");
      assert.strictEqual(d.state, "none", `events ${String(events)} gt ${gt}`);
      assert.strictEqual(d.frac, 0);
    }
  }
});

test("baron: kill-anchored respawn = last take + 360", () => {
  const ev = [{ name: "baron", killer_team: "enemy", down_at_s: 1300 }];
  const dials = computeGauges("sr", { game_time_s: 1400, objective_events: ev }, null);
  assert.strictEqual(byKey(dials, "baron").etaS, 260); // 1300 + 360 - 1400
  const up = computeGauges("sr", { game_time_s: 1700, objective_events: ev }, null);
  assert.strictEqual(byKey(up, "baron").state, "up");
});

test("baron static: UP from 20:00 until a take, never dropped to '-' (S144-T-875)", () => {
  // Mirror of _objective_callouts RM-305: Baron is in _PERSISTENT_UNTIL_S with
  // no despawn, so an untaken Baron stays active - with or without event data.
  // The old JS dropped it to "-" 30s after 20:00 while Baron stood in the pit.
  for (const events of [[], null, undefined]) {
    for (const gt of [1200, 1210, 1230, 1231, 1300, 1700, 3000]) {
      const lc = { game_time_s: gt };
      if (events !== undefined) lc.objective_events = events;
      const b = byKey(computeGauges("sr", lc), "baron");
      assert.strictEqual(b.state, "up", `events ${String(events)} gt ${gt}`);
      assert.strictEqual(b.frac, 1);
    }
  }
});

const SOUL = [
  { name: "dragon", killer_team: "ally", down_at_s: 300, dragon_type: "Fire" },
  { name: "dragon", killer_team: "ally", down_at_s: 650, dragon_type: "Water" },
  { name: "dragon", killer_team: "enemy", down_at_s: 1000, dragon_type: "Air" },
  { name: "dragon", killer_team: "ally", down_at_s: 1300, dragon_type: "Earth" },
  { name: "dragon", killer_team: "ally", down_at_s: 1600, dragon_type: "Hextech" },
];

test("elder: no soul -> '-'; soul secured -> soul_time + 360 countdown", () => {
  const none = computeGauges("sr", { game_time_s: 2000, objective_events: [] }, null);
  assert.strictEqual(byKey(none, "elder").state, "none");
  // Ally takes the 4th elemental at 1600 -> soul secured -> Elder at 1960.
  const pre = computeGauges("sr", { game_time_s: 1700, objective_events: SOUL }, null);
  assert.strictEqual(byKey(pre, "elder").state, "eta");
  assert.strictEqual(byKey(pre, "elder").etaS, 260); // 1600 + 360 - 1700
  const up = computeGauges("sr", { game_time_s: 2000, objective_events: SOUL }, null);
  assert.strictEqual(byKey(up, "elder").state, "up");
});

test("elder: after an Elder take the respawn anchors on the kill (+360)", () => {
  const ev = SOUL.concat([{ name: "dragon", killer_team: "ally", down_at_s: 2000,
                            dragon_type: "Elder" }]);
  const after = computeGauges("sr", { game_time_s: 2100, objective_events: ev }, null);
  assert.strictEqual(byKey(after, "elder").state, "eta");
  assert.strictEqual(byKey(after, "elder").etaS, 260); // 2000 + 360 - 2100
});

test("_soulSecuredAt mirrors _soul_secured_at (sided 4th; unresolved fallback)", () => {
  assert.strictEqual(__test._soulSecuredAt(SOUL), 1600);
  assert.strictEqual(__test._soulSecuredAt([]), null);
  // 3 ally + 1 enemy: nobody has 4 -> no soul.
  assert.strictEqual(__test._soulSecuredAt(SOUL.slice(0, 4)), null);
  // Unresolved killers: the 4th elemental overall counts (RM-307 fallback).
  const unk = SOUL.slice(0, 4).map((e) => ({ ...e, killer_team: "unknown" }));
  assert.strictEqual(__test._soulSecuredAt(unk), 1300);
});

test("drake dial suppressed to '-' once Elder is up or taken (redundant pit)", () => {
  // Soul secured and Elder spawned -> the drake pit is Elder, so the
  // elemental dial is redundant (operator 2026-07-05).
  const elderUp = computeGauges("sr", { game_time_s: 2000, objective_events: SOUL });
  assert.strictEqual(byKey(elderUp, "elder").state, "up");
  assert.strictEqual(byKey(elderUp, "drake").state, "none");
  // Elder taken -> drake stays suppressed after the kill.
  const ev = [{ name: "dragon", killer_team: "ally", down_at_s: 2200,
                dragon_type: "Elder" }];
  const elderDead = computeGauges("sr", { game_time_s: 2300, objective_events: ev });
  assert.strictEqual(byKey(elderDead, "drake").state, "none");
  // Early game (no Elder yet) -> the drake dial is NOT suppressed.
  const early = computeGauges("sr", { game_time_s: 60, objective_events: [] });
  assert.notStrictEqual(byKey(early, "drake").state, "none");
});

test("fmtEta: M:SS rounded up (S144-U-619), never negative", () => {
  assert.strictEqual(fmtEta(240), "4:00");
  assert.strictEqual(fmtEta(90.7), "1:31");
  assert.strictEqual(fmtEta(0), "0:00");
  assert.strictEqual(fmtEta(-12), "0:00");
});

test("fmtEta: an absurd or junk eta is the '-' sentinel, never exponent text (S144-T-877)", () => {
  // A junk down_at_s (1e300) gave "16666...67e+298:00" - unreadable and not
  // a clock. Anything past 99:59 or non-numeric renders the approved "-".
  assert.strictEqual(fmtEta(5999), "99:59");
  assert.strictEqual(fmtEta(6000), "-");
  assert.strictEqual(fmtEta(1e300), "-");
  assert.strictEqual(fmtEta(Infinity), "-");
  assert.strictEqual(fmtEta(NaN), "-");
  assert.strictEqual(fmtEta("x"), "-");
  assert.ok(!/e/i.test(fmtEta(1e21)));
});

// --- numeric coercion mirrors core/event_callouts._finite (S144-T-876) -------

test("computeGauges: a null / empty / bool / array clock is NO clock -> hidden", () => {
  // Number(null) === 0, Number("") === 0, Number(true) === 1 and
  // Number([]) === 0 are all FINITE, so the old gate painted a live widget at
  // a fabricated 0:00 game time. Python _finite rejects every one of these.
  for (const gt of [null, "", "  ", true, false, [], [300], {}, "0x10", -1, -0.5]) {
    assert.strictEqual(computeGauges("sr", { game_time_s: gt, objective_events: [] }),
      null, `game_time_s ${JSON.stringify(gt)}`);
  }
  // A real number or a decimal numeric string (float() accepts it) is a clock.
  assert.notStrictEqual(computeGauges("sr", { game_time_s: 0, objective_events: [] }), null);
  assert.strictEqual(
    byKey(computeGauges("sr", { game_time_s: "60", objective_events: [] }), "drake").etaS, 240);
  assert.strictEqual(
    byKey(computeGauges("sr", { game_time_s: " 6e1 ", objective_events: [] }), "drake").etaS,
    240);
});

test("a null / empty / bool / array down_at_s is skipped, never a kill at 0:00 or 1s", () => {
  // The old Number() read each of these as a take at t=0 (or t=1 for true),
  // anchoring a drake / Baron respawn on a kill that never happened.
  for (const t of [null, "", " ", true, false, [], [400], {}, "0x10"]) {
    const drake = [{ name: "dragon", killer_team: "ally", down_at_s: t, dragon_type: "Fire" }];
    const d = byKey(computeGauges("sr", { game_time_s: 120, objective_events: drake }), "drake");
    assert.strictEqual(d.state, "eta", `drake down_at_s ${JSON.stringify(t)}`);
    assert.strictEqual(d.etaS, 180, `drake down_at_s ${JSON.stringify(t)}`); // 300 - 120
    const baron = [{ name: "baron", killer_team: "ally", down_at_s: t }];
    const b = byKey(computeGauges("sr", { game_time_s: 120, objective_events: baron }), "baron");
    assert.strictEqual(b.etaS, 1080, `baron down_at_s ${JSON.stringify(t)}`); // 1200 - 120
  }
  // Four null-timed elemental drakes give no soul TIME, so no Elder countdown
  // anchored at 0:00 (the old Number(null) put Elder UP at 6:00). The drake
  // lock still holds: _elemental_drake_counts counts the take, not its time.
  const ghosts = [0, 1, 2, 3].map(() => ({ name: "dragon", killer_team: "ally",
                                           down_at_s: null, dragon_type: "Fire" }));
  assert.strictEqual(__test._soulSecuredAt(ghosts), null);
  const g = computeGauges("sr", { game_time_s: 400, objective_events: ghosts });
  assert.strictEqual(byKey(g, "elder").state, "none");
  assert.strictEqual(byKey(g, "drake").state, "none");
  // A numeric-string take time is accepted (Python float() accepts it).
  const s = [{ name: "baron", killer_team: "ally", down_at_s: "1300" }];
  assert.strictEqual(
    byKey(computeGauges("sr", { game_time_s: 1400, objective_events: s }), "baron").etaS, 260);
});

test("_finite mirrors core/event_callouts._finite", () => {
  const { _finite } = __test;
  assert.strictEqual(_finite(3), 3);
  assert.strictEqual(_finite(-2.5), -2.5);
  assert.strictEqual(_finite("12.5"), 12.5);
  assert.strictEqual(_finite(" 1e3 "), 1000);
  assert.strictEqual(_finite(".5"), 0.5);
  assert.strictEqual(_finite("5."), 5);
  for (const v of [null, undefined, "", " ", true, false, [], [1], {}, NaN, Infinity,
                   -Infinity, "nan", "inf", "Infinity", "0x10", "1,000", "12abc", 10n]) {
    assert.strictEqual(_finite(v), null, `_finite(${String(v)})`);
  }
});

test("dialHtml: states render UP / '-' / M:SS with the state attribute", () => {
  const up = dialHtml({ key: "drake", label: "DRAKE", state: "up", etaS: 0, frac: 1 });
  assert.ok(up.includes('data-og-state="up"'));
  assert.ok(up.includes(">UP<"));
  const none = dialHtml({ key: "elder", label: "ELDER", state: "none", etaS: 0, frac: 0 });
  assert.ok(none.includes(">-<"));
  // S144-U-1064: no timer, no arc (a zero-length one paints a dot).
  assert.ok(none.includes("og-track") && !none.includes("og-arc"));
  const junk = dialHtml({ key: "baron", label: "BARON", state: "eta", etaS: 1e9, frac: 0 });
  assert.ok(junk.includes(">-<") && !junk.includes("og-arc"));
  const start = dialHtml({ key: "drake", label: "DRAKE", state: "eta", etaS: 300, frac: 0 });
  assert.ok(start.includes(">5:00<") && start.includes("og-arc"));
  assert.ok(up.includes('stroke-dasharray="226.2 226.19"'));
  const eta = dialHtml({ key: "baron", label: "BARON", state: "eta", etaS: 192, frac: 0.5 });
  assert.ok(eta.includes(">3:12<"));
  assert.ok(eta.includes('stroke-dasharray="113.1 226.19"'));
});

test("gaugesSig: stable for an unchanged tick", () => {
  const dials = computeGauges("sr", { game_time_s: 60, objective_events: [] }, null);
  assert.strictEqual(gaugesSig(dials), gaugesSig(dials.map((d) => ({ ...d }))));
});

// --- double-alert cadence (BACKLOG "Overlay HUD micro-lifts") -----------------

test("OG_SCHED carries the 90s / 10s double-alert thresholds", () => {
  assert.strictEqual(OG_SCHED.alertSoonS, 90);
  assert.strictEqual(OG_SCHED.alertImminentS, 10);
});

test("_alertTier: two escalations, inclusive at each boundary", () => {
  assert.strictEqual(_alertTier("eta", 300), "");
  assert.strictEqual(_alertTier("eta", 91), "");
  assert.strictEqual(_alertTier("eta", 90), "soon");
  assert.strictEqual(_alertTier("eta", 11), "soon");
  assert.strictEqual(_alertTier("eta", 10), "imminent");
  assert.strictEqual(_alertTier("eta", 0.5), "imminent");
});

test("_alertTier: only a counting-down dial alerts", () => {
  // UP is already the loud green state; "-" has no clock. Neither escalates.
  assert.strictEqual(_alertTier("up", 0), "");
  assert.strictEqual(_alertTier("none", 0), "");
  // A non-positive or junk eta never alerts (no fabricated urgency).
  assert.strictEqual(_alertTier("eta", 0), "");
  assert.strictEqual(_alertTier("eta", -5), "");
  assert.strictEqual(_alertTier("eta", "x"), "");
});

test("computeGauges: the alert tier rides the live dials", () => {
  // Baron static one-shot at 1200: at 1150 the eta is 50s -> "soon".
  const soon = computeGauges("sr", { game_time_s: 1150, objective_events: [] });
  assert.strictEqual(byKey(soon, "baron").state, "eta");
  assert.strictEqual(byKey(soon, "baron").alert, "soon");
  // At 1195 the eta is 5s -> "imminent".
  const imm = computeGauges("sr", { game_time_s: 1195, objective_events: [] });
  assert.strictEqual(byKey(imm, "baron").alert, "imminent");
  // Far out -> quiet.
  const quiet = computeGauges("sr", { game_time_s: 60, objective_events: [] });
  assert.strictEqual(byKey(quiet, "baron").alert, "");
  // An UP dial never carries an alert.
  const up = computeGauges("sr", { game_time_s: 1210, objective_events: [] });
  assert.strictEqual(byKey(up, "baron").state, "up");
  assert.strictEqual(byKey(up, "baron").alert, "");
});

test("dialHtml emits data-og-alert; gaugesSig separates the tiers", () => {
  const d = (alert) => ({
    key: "baron", label: "BARON", state: "eta", etaS: 50, frac: 0.9, alert,
  });
  assert.ok(dialHtml(d("soon")).includes('data-og-alert="soon"'));
  assert.ok(dialHtml(d("imminent")).includes('data-og-alert="imminent"'));
  assert.ok(dialHtml(d("")).includes('data-og-alert=""'));
  // A dial descriptor with no alert key at all still renders (defensive).
  const bare = dialHtml({ key: "drake", label: "DRAKE", state: "up", etaS: 0, frac: 1 });
  assert.ok(bare.includes('data-og-alert=""'));
  // The sig must change when only the tier changes, or the DOM would keep a
  // stale alert class through a threshold crossing.
  assert.notStrictEqual(gaugesSig([d("soon")]), gaugesSig([d("imminent")]));
});

// --- S144-U-616: the repaint signature is the painted dial --------------------
// The dial paints its ETA in whole seconds (fmtEta; floored then, rounded up
// since S144-U-619) and its ring arc at 0.1 of OG_RING_C, but the signature
// used to ROUND the ETA and cut frac to 0.01. A tick that crossed a painted
// second without crossing a round second (45.4 s -> 44.6 s left) matched the
// old signature, so the dial kept its old reading for a second, then skipped
// one. Painted values below are the rounded-up ones (0:46 -> 0:45).

const _FIRE_TAKE = [
  { name: "dragon", killer_team: "ally", down_at_s: 300, dragon_type: "Fire" },
];

function fakeGaugeDom() {
  const mount = { innerHTML: "", hidden: true };
  globalThis.document = {
    body: { dataset: { shell: "overlay" } },
    getElementById: (id) => (id === "am-obj-gauges" ? mount : null),
  };
  return mount;
}

test("S144-U-616: premise - the two ticks paint different ETAs", () => {
  const a = computeGauges("sr", { game_time_s: 554.6, objective_events: _FIRE_TAKE });
  const b = computeGauges("sr", { game_time_s: 555.4, objective_events: _FIRE_TAKE });
  assert.ok(dialHtml(byKey(a, "drake")).includes(">0:46<"));
  assert.ok(dialHtml(byKey(b, "drake")).includes(">0:45<"));
  assert.ok(dialHtml(byKey(a, "baron")).includes(">10:46<"));
  assert.ok(dialHtml(byKey(b, "baron")).includes(">10:45<"));
  // Same rounded second and alert tier on both ticks: the old key matched.
  assert.strictEqual(Math.round(byKey(a, "drake").etaS), Math.round(byKey(b, "drake").etaS));
  assert.strictEqual(byKey(a, "drake").alert, byKey(b, "drake").alert);
});

test("S144-U-616: gaugesSig moves whenever the painted markup moves", () => {
  const a = computeGauges("sr", { game_time_s: 554.6, objective_events: _FIRE_TAKE });
  const b = computeGauges("sr", { game_time_s: 555.4, objective_events: _FIRE_TAKE });
  assert.notStrictEqual(gaugesSig(a), gaugesSig(b));
  assert.strictEqual(gaugesSig(a), gaugesHtml(a));
});

test("S144-U-616: a tick that paints a new second repaints the dial", () => {
  _resetObjectiveGauges();
  const mount = fakeGaugeDom();
  renderObjectiveGauges({ mode: "sr", liveclient: { game_time_s: 554.6, objective_events: _FIRE_TAKE } });
  assert.strictEqual(mount.hidden, false);
  assert.ok(mount.innerHTML.includes(">0:46<"));
  renderObjectiveGauges({ mode: "sr", liveclient: { game_time_s: 555.4, objective_events: _FIRE_TAKE } });
  assert.ok(mount.innerHTML.includes(">0:45<"), "drake dial must read 0:45");
  assert.ok(mount.innerHTML.includes(">10:45<"), "baron dial must read 10:45");
  assert.ok(!mount.innerHTML.includes(">0:46<"));
  delete globalThis.document;
  _resetObjectiveGauges();
});

test("S144-U-616: an unchanged painted tick still skips the DOM write", () => {
  _resetObjectiveGauges();
  const mount = fakeGaugeDom();
  const lc = { game_time_s: 554.6, objective_events: _FIRE_TAKE };
  renderObjectiveGauges({ mode: "sr", liveclient: lc });
  let writes = 0;
  let html = mount.innerHTML;
  Object.defineProperty(mount, "innerHTML", {
    get: () => html,
    set: (v) => { writes += 1; html = v; },
  });
  renderObjectiveGauges({ mode: "sr", liveclient: { ...lc } });
  assert.strictEqual(writes, 0);
  delete globalThis.document;
  _resetObjectiveGauges();
});

test("S144-U-616: leaving and re-entering the overlay repaints an unchanged tick", () => {
  _resetObjectiveGauges();
  const mount = fakeGaugeDom();
  const lc = { game_time_s: 554.6, objective_events: _FIRE_TAKE };
  renderObjectiveGauges({ mode: "sr", liveclient: lc });
  assert.strictEqual(mount.hidden, false);
  document.body.dataset.shell = "dashboard";
  renderObjectiveGauges({ mode: "sr", liveclient: lc });
  assert.strictEqual(mount.hidden, true);
  document.body.dataset.shell = "overlay";
  renderObjectiveGauges({ mode: "sr", liveclient: lc });
  assert.strictEqual(mount.hidden, false, "same sig must not leave the dials hidden");
  delete globalThis.document;
  _resetObjectiveGauges();
});

// --- S144-U-619: one pending-ETA rounding rule for the dials and the chips ----
// The overlay shows the same objective twice: a dial here and a respawn chip
// in objective_chips.js. The chips round a pending ETA UP (S144-T-1856), so a
// countdown never reads 0:00 while the objective is still down. The dials
// FLOORED it, so the two surfaces read a second apart on every non-whole tick
// (44.6 s left: dial 0:44, chip 0:45) and a dial 0.4 s from the spawn read
// 0:00 while still counting. Ruling: both round a pending ETA UP.

import { __test as chipsTest } from "./objective_chips.js";

const _DIAL_ETA_RE = /class="og-eta[^"]*">([^<]*)</;

function _dialText(dial) {
  return dialHtml(dial).match(_DIAL_ETA_RE)[1];
}

function _chipText(chips, name) {
  const c = chips.find((x) => x.name === name);
  return c.up ? "UP" : chipsTest.fmtEta(c.etaS);
}

test("S144-U-619: fmtEta rounds a pending ETA up and never reads 0:00 while counting", () => {
  assert.strictEqual(fmtEta(0.4), "0:01");
  assert.strictEqual(fmtEta(44.6), "0:45");
  assert.strictEqual(fmtEta(59.2), "1:00");
  assert.strictEqual(fmtEta(90.7), "1:31");
  assert.strictEqual(fmtEta(45), "0:45");
  assert.strictEqual(fmtEta(5998.5), "99:59");
  assert.strictEqual(fmtEta(5999.5), "-");
});

test("S144-U-619: a drake dial and the drake chip read the same text on every tick", () => {
  const events = [
    { name: "dragon", killer_team: "ally", down_at_s: 300, dragon_type: "Fire" },
  ];
  let compared = 0;
  for (let i = 3000; i <= 6050; i += 1) {
    const gt = i / 10;
    const dial = byKey(computeGauges("sr", { game_time_s: gt, objective_events: events }), "drake");
    const chips = chipsTest.objectiveEtas(events, gt);
    const want = _chipText(chips, "dragon");
    assert.strictEqual(_dialText(dial), want, `gt ${gt}: dial vs chip`);
    if (dial.state === "eta") assert.notStrictEqual(_dialText(dial), "0:00", `gt ${gt}`);
    compared += 1;
  }
  assert.ok(compared > 3000);
});

test("S144-U-619: a Baron dial and the Baron chip read the same text on every tick", () => {
  const events = [{ name: "baron", killer_team: "enemy", down_at_s: 1300 }];
  for (let i = 13000; i <= 16700; i += 1) {
    const gt = i / 10;
    const dial = byKey(computeGauges("sr", { game_time_s: gt, objective_events: events }), "baron");
    const chips = chipsTest.objectiveEtas(events, gt);
    assert.strictEqual(_dialText(dial), _chipText(chips, "baron"), `gt ${gt}`);
  }
});

test("S144-U-619: a dial reads 0:10 or less exactly when it is imminent", () => {
  // The alert tiers compare the raw ETA against 10 s / 90 s; with the ETA
  // rounded up, the painted number crosses each threshold on the same tick.
  for (let i = 1; i <= 1200; i += 1) {
    const eta = i / 10;
    const d = _drakeDial([], OG_SCHED.drakeFirstS - eta);
    const [m, s] = _dialText(d).split(":").map(Number);
    const shown = m * 60 + s;
    assert.strictEqual(d.alert === "imminent", shown <= OG_SCHED.alertImminentS, `eta ${eta}`);
    assert.strictEqual(d.alert !== "", shown <= OG_SCHED.alertSoonS, `eta ${eta}`);
  }
});

// S144-U-740: every dial names its objective and its state in words, on the
// same whole second the ring paints; the "-" sentinel reads "no timer".
test("S144-U-740: spokenEta words the painted second; dialName names each state", () => {
  const { spokenEta, dialName } = __test;
  assert.strictEqual(spokenEta(240), "4 minutes");
  assert.strictEqual(spokenEta(61), "1 minute 1 second");
  assert.strictEqual(spokenEta(60), "1 minute");
  assert.strictEqual(spokenEta(8.5), "9 seconds");
  assert.strictEqual(spokenEta(0.4), "1 second");
  assert.strictEqual(spokenEta(Number.NaN), null);
  assert.strictEqual(spokenEta(__test.OG_MAX_ETA_S + 1), null);
  for (let i = 1; i <= 7200; i += 1) {
    const eta = i / 10;
    const [m, s] = fmtEta(eta).split(":").map(Number);
    const words = spokenEta(eta);
    const mm = /(\d+) minutes?/.exec(words);
    const ss = /(\d+) seconds?/.exec(words);
    assert.strictEqual((mm ? Number(mm[1]) : 0) * 60 + (ss ? Number(ss[1]) : 0),
      m * 60 + s, `eta ${eta}`);
  }
  const d = (key, state, etaS) => ({ key, label: key.toUpperCase(), state, etaS, frac: 0 });
  assert.strictEqual(dialName(d("drake", "up", 0)), "Drake up");
  assert.strictEqual(dialName(d("baron", "eta", 78)), "Baron up in 1 minute 18 seconds");
  assert.strictEqual(dialName(d("elder", "none", 0)), "Elder no timer");
  assert.strictEqual(dialName(d("baron", "eta", Number.NaN)), "Baron no timer");
  const html = gaugesHtml([d("drake", "up", 0)]);
  assert.ok(html.includes('role="group" aria-label="Objective timers"'), html);
  assert.ok(html.includes('role="img" aria-label="Drake up"'), html);
});
