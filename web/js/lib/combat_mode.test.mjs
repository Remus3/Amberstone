// web/js/lib/combat_mode.test.mjs
//
// QA9 overlay combat-mode declutter - pure-logic tests. Run with `node --test`.
// The DOM stamp (body[data-fight]) lives in right_now.js and is exercised in
// the overlay at runtime; these pin the conservative trigger + the hysteresis
// hold that keeps the declutter from strobing mid-fight.

import test from "node:test";
import assert from "node:assert";

import { isFightCue, makeCombatLatch, DEFAULT_HOLD_MS } from "./combat_mode.js";

test("isFightCue: the emergency tier is always a fight", () => {
  for (const cue of ["lethal", "objective_steal", "urgent_headline"]) {
    assert.strictEqual(isFightCue({ cue, tier: "emergency" }), true, cue);
  }
});

test("isFightCue: an explicit fight-band headline is a fight", () => {
  assert.strictEqual(isFightCue({ cue: "fight", tier: "urgent" }), true);
});

test("isFightCue: non-combat cues keep the full HUD", () => {
  assert.strictEqual(isFightCue({ cue: "spike", tier: "urgent" }), false);
  assert.strictEqual(isFightCue({ cue: "choices", tier: "urgent" }), false);
  assert.strictEqual(isFightCue({ cue: "good", tier: "ambient" }), false);
  assert.strictEqual(isFightCue({ cue: "none", tier: "empty" }), false);
});

test("isFightCue: null / garbage never throws and is not a fight", () => {
  assert.strictEqual(isFightCue(null), false);
  assert.strictEqual(isFightCue(undefined), false);
  assert.strictEqual(isFightCue("fight"), false);
  assert.strictEqual(isFightCue({}), false);
});

test("makeCombatLatch: engages immediately on a fight", () => {
  const latch = makeCombatLatch({ holdMs: 1000 });
  assert.strictEqual(latch.update(false, 0), false);
  assert.strictEqual(latch.update(true, 100), true);
});

test("makeCombatLatch: holds through the configured window after the trigger clears", () => {
  const latch = makeCombatLatch({ holdMs: 1000 });
  latch.update(true, 100); // until = 1100
  assert.strictEqual(latch.update(false, 500), true, "within hold");
  assert.strictEqual(latch.update(false, 1099), true, "edge of hold");
  assert.strictEqual(latch.update(false, 1100), false, "hold expired");
});

test("makeCombatLatch: a re-trigger extends the hold", () => {
  const latch = makeCombatLatch({ holdMs: 1000 });
  latch.update(true, 100);   // until = 1100
  latch.update(true, 2000);  // re-engage, until = 3000
  assert.strictEqual(latch.active(2999), true);
  assert.strictEqual(latch.active(3000), false);
});

test("makeCombatLatch: reset clears the hold", () => {
  const latch = makeCombatLatch({ holdMs: 1000 });
  latch.update(true, 100);
  latch.reset();
  assert.strictEqual(latch.active(150), false);
});

test("makeCombatLatch: a never-fight stream is never active", () => {
  const latch = makeCombatLatch({ holdMs: 1000 });
  assert.strictEqual(latch.update(false, 0), false);
  assert.strictEqual(latch.update(false, 5000), false);
  assert.strictEqual(latch.active(10000), false);
});

test("DEFAULT_HOLD_MS is a sane couple-of-ticks value", () => {
  assert.ok(DEFAULT_HOLD_MS >= 2000 && DEFAULT_HOLD_MS <= 6000);
});

// S144-T-1224: a backward clock step after a fight must never stretch the
// hold. The old latch kept `until = trigger + holdMs` and answered `t < until`,
// so a clock stepped back by an hour kept the overlay decluttered (the
// non-urgent panes shed) for that hour plus the hold.
test("makeCombatLatch: an injected clock stepped back after the trigger is not in the hold", () => {
  const latch = makeCombatLatch({ holdMs: 1000 });
  assert.strictEqual(latch.update(true, 1_000_000), true);
  assert.strictEqual(latch.update(false, 1_000_000 - 3_600_000), false, "update after an hour back-step");
  assert.strictEqual(latch.active(1_000_000 - 1), false, "1 ms before the trigger instant");
  assert.strictEqual(latch.active(1_000_000), true, "the trigger instant itself is held");
  assert.strictEqual(latch.active(1_000_999), true, "the hold itself is unchanged");
  assert.strictEqual(latch.active(1_001_000), false);
});

test("makeCombatLatch: an injected now() stepped back after the trigger is not in the hold", () => {
  const times = [5_000_000, 5_000_000 - 60_000];
  let i = 0;
  const latch = makeCombatLatch({ holdMs: 3500, now: () => times[Math.min(i++, times.length - 1)] });
  assert.strictEqual(latch.update(true), true);
  assert.strictEqual(latch.update(false), false, "a minute back-step is not a minute of hold");
});

test("makeCombatLatch: a re-trigger at an earlier instant re-anchors the hold there", () => {
  const latch = makeCombatLatch({ holdMs: 1000 });
  latch.update(true, 10_000);
  latch.update(true, 5_000);
  assert.strictEqual(latch.active(5_999), true);
  assert.strictEqual(latch.active(6_000), false);
  assert.strictEqual(latch.active(10_500), false, "the earlier window is the only one");
});

// Swap a global for the body of fn, restoring the exact descriptor after.
function withGlobal(name, value, fn) {
  const desc = Object.getOwnPropertyDescriptor(globalThis, name);
  Object.defineProperty(globalThis, name, { value, configurable: true, writable: true });
  try {
    return fn();
  } finally {
    if (desc) {
      Object.defineProperty(globalThis, name, desc);
    } else {
      delete globalThis[name];
    }
  }
}

function withDateNow(fnNow, fn) {
  const real = Date.now;
  Date.now = fnNow;
  try {
    return fn();
  } finally {
    Date.now = real;
  }
}

test("makeCombatLatch: the default clock is the monotonic performance.now, not the wall clock", () => {
  let mono = 100;
  let wall = 1_700_000_000_000;
  withGlobal("performance", { now: () => mono }, () => {
    withDateNow(() => wall, () => {
      const latch = makeCombatLatch({});
      assert.strictEqual(latch.update(true), true);
      mono = 200;
      wall += 3_600_000; // wall clock jumps an hour forward mid-hold
      assert.strictEqual(latch.update(false), true, "a wall-clock jump forward does not end the hold");
      wall -= 7_200_000; // and an hour back
      assert.strictEqual(latch.active(), true);
      mono = 100 + DEFAULT_HOLD_MS;
      assert.strictEqual(latch.update(false), false, "the hold ends on the monotonic clock");
    });
  });
});

test("makeCombatLatch: with no performance.now the default clock falls back to Date.now", () => {
  let wall = 1_700_000_000_000;
  for (const perf of [undefined, null, {}, { now: 5 }]) {
    withGlobal("performance", perf, () => {
      withDateNow(() => wall, () => {
        const latch = makeCombatLatch({});
        assert.strictEqual(latch.update(true), true, String(perf));
        wall += DEFAULT_HOLD_MS - 1;
        assert.strictEqual(latch.active(), true, String(perf));
        wall += 1;
        assert.strictEqual(latch.active(), false, String(perf));
        wall -= 3_600_000;
        assert.strictEqual(latch.active(), false, "a back-stepped wall clock is not in the hold");
      });
    });
  }
});

test("makeCombatLatch: a performance.now that returns a non-finite value falls back to Date.now", () => {
  const wall = 1_700_000_000_000;
  for (const bad of [NaN, Infinity, undefined, "123"]) {
    withGlobal("performance", { now: () => bad }, () => {
      withDateNow(() => wall, () => {
        const latch = makeCombatLatch({ holdMs: 1000 });
        assert.strictEqual(latch.update(true), true);
        assert.strictEqual(latch.active(), true, String(bad));
        assert.strictEqual(latch.active(wall + 1000), false, String(bad));
      });
    });
  }
});

test("makeCombatLatch: a never-fight latch is not active at any instant, negative included", () => {
  const latch = makeCombatLatch({ holdMs: 1000 });
  for (const t of [-1e15, -1, 0, 1, 1e15]) {
    assert.strictEqual(latch.active(t), false, String(t));
  }
  latch.update(true, 0);
  latch.reset();
  for (const t of [-1e15, -1, 0, 1, 1e15]) {
    assert.strictEqual(latch.active(t), false, "after reset " + String(t));
  }
});
