// web/js/lib/combat_mode.js
//
// QA9 (RC2 overlay): auto-declutter "combat mode". When the overlay's S0
// arbitration (lib/overlay_priority.selectPrimary) flags a high-stakes combat
// moment, right_now.js stamps body[data-fight="1"] and overlay.css sheds the
// non-urgent panes so the critical call + the A+B decision own the screen.
//
// Two pure pieces, both node-testable (no DOM, no electron):
//   - isFightCue(sel): the CONSERVATIVE trigger. The overlay's own emergency
//     tier (lethal / objective-steal / coach-urgent headline) OR an explicit
//     fight-band headline counts as combat; spike / choices / good / none keep
//     the full HUD. Reusing the existing arbitration means the declutter and
//     the S0 pop-out can never disagree about "is this a fight".
//   - makeCombatLatch(): a hysteresis hold (mirrors overlay_state.makeActive
//     Revert). A multi-exchange fight briefly drops its emergency headline
//     between coach ticks; without a hold the panes would strobe in and out
//     every ~2s. The latch keeps the decluttered state for holdMs after the
//     trigger clears so the HUD stays stable through the fight.
//
// Clock (S144-T-1224): the hold is the half-open window [trigger, trigger +
// holdMs) on ONE clock, and a reading before the trigger instant is outside
// it. The old latch answered `t < trigger + holdMs` on the wall clock, so a
// wall clock stepped back after a fight (a time sync, a manual change) kept
// the overlay decluttered for the size of the step plus the hold. The default
// clock is now the monotonic performance.now (Date.now only where that is
// missing or not a finite number); an injected clock that steps back simply
// ends the hold - the next fight tick re-engages it, and the full HUD is the
// safe direction.

// The conservative fight trigger over a selectPrimary() result.
function isFightCue(sel) {
  if (!sel || typeof sel !== "object") {
    return false;
  }
  if (sel.tier === "emergency") {
    return true;
  }
  return sel.cue === "fight";
}

// Default hold: ~2 coach ticks, long enough to bridge a brief headline change
// mid-fight without overstaying once the fight truly ends.
const DEFAULT_HOLD_MS = 3500;

// The default clock: monotonic performance.now when the host has one that
// answers a finite number, else the wall clock. Read per call so a page that
// gains or loses `performance` is still served.
function defaultNow() {
  const perf = typeof performance !== "undefined" ? performance : undefined;
  if (perf && typeof perf.now === "function") {
    const t = perf.now();
    if (Number.isFinite(t)) {
      return t;
    }
  }
  return Date.now();
}

// Hysteresis latch. update(isFight, nowMs) returns the EFFECTIVE combat state:
// true while the instantaneous trigger holds, and for holdMs after it clears
// (the window [trigger, trigger + holdMs) - see "Clock" above). nowMs is for
// tests; without it the latch reads opts.now, else defaultNow(). The caller
// must use ONE clock per latch: mixing an injected nowMs with the default
// clock compares two unrelated timelines. Pure - the caller owns the body
// attribute.
function makeCombatLatch(opts) {
  const o = opts && typeof opts === "object" ? opts : {};
  const holdMs = Number.isFinite(o.holdMs) && o.holdMs >= 0 ? o.holdMs : DEFAULT_HOLD_MS;
  const now = typeof o.now === "function" ? o.now : defaultNow;
  // The instant of the latest trigger; -Infinity = never triggered (or reset),
  // which no finite reading is inside the hold of.
  let since = -Infinity;
  const read = (nowMs) => (Number.isFinite(nowMs) ? nowMs : now());
  const held = (t) => t >= since && t - since < holdMs;
  return {
    update(isFight, nowMs) {
      const t = read(nowMs);
      if (isFight === true) {
        since = t;
        return true;
      }
      return held(t);
    },
    active(nowMs) {
      return held(read(nowMs));
    },
    reset() {
      since = -Infinity;
    },
  };
}

// Dual export: ES module for the browser overlay AND CommonJS for a node-run
// test, matching lib/overlay_priority.js (the module this pairs with).
if (typeof module !== "undefined" && module.exports) {
  module.exports = { isFightCue, makeCombatLatch, DEFAULT_HOLD_MS };
}
export { isFightCue, makeCombatLatch, DEFAULT_HOLD_MS };
