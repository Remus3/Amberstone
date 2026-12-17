// web/js/panels/active_match_build_policy_off.test.mjs
//
// S144-U-679 (lane uiux, s144): the Active Match BUILD pane's empty line on a
// row whose live coaching is off by policy. Run with `node --test`.
//
// The pane's picks and orders are keyed on the coach row's champion. A row the
// server marks coaching_disabled (dashboard/_state_builder.py
// _mark_policy_disabled) is the neutral placeholder with no champion, so the
// old "waiting for live data..." line was false for the whole game. The browser
// half is tests/snapshot_panels/test_policy_disabled_build_pane_s144u679.py.

import test from "node:test";
import assert from "node:assert";

import {
  _amBuildEmptyKind, _amBuildEmptyLine, _amBuildRetainable,
} from "./active_match.js";

const OFF = ["BUILD", "off - live coaching is disabled", "off"];
const WAITING = ["BUILD", "waiting for live data...", "waiting"];
const NOT_LITERAL = [{}, null, undefined, { coaching_disabled: false },
                     { coaching_disabled: "true" }, { coaching_disabled: 1 }];

function pane(empty) {
  const dataset = { amBuildSig: "{}" };
  if (empty) dataset.amBuildEmpty = empty;
  return { innerHTML: "<div></div>", dataset };
}

test("only the literal true is an off row", () => {
  assert.strictEqual(_amBuildEmptyKind({ coaching_disabled: true }), "off");
  for (const p of NOT_LITERAL) {
    assert.strictEqual(_amBuildEmptyKind(p), "waiting", JSON.stringify(p));
  }
});

test("a marked row reads off whenever the module is not drawn", () => {
  const p = { coaching_disabled: true };
  // Owned items alone draw nothing in the pane, so they do not hide the line.
  assert.deepStrictEqual(_amBuildEmptyLine(p, false, false), OFF);
  assert.deepStrictEqual(_amBuildEmptyLine(p, false, true), OFF);
  // A drawn module (picks, orders or a champion) is the pane's content.
  assert.strictEqual(_amBuildEmptyLine(p, true, true), null);
  assert.strictEqual(_amBuildEmptyLine(p, true, false), null);
});

test("an unmarked row waits whenever the module is not drawn (S144-U-680)", () => {
  for (const p of NOT_LITERAL) {
    assert.deepStrictEqual(_amBuildEmptyLine(p, false, false), WAITING, JSON.stringify(p));
    // Owned items alone draw nothing, so once their names resolve the line
    // stays (it used to drop, leaving a status-less pane).
    assert.deepStrictEqual(_amBuildEmptyLine(p, false, true), WAITING, JSON.stringify(p));
    // With a drawn module the old condition holds: no picks and no owned.
    assert.deepStrictEqual(_amBuildEmptyLine(p, true, false), WAITING, JSON.stringify(p));
    assert.strictEqual(_amBuildEmptyLine(p, true, true), null, JSON.stringify(p));
  }
});

test("an unpainted pane is never retainable", () => {
  assert.strictEqual(_amBuildRetainable(null, {}), false);
  assert.strictEqual(_amBuildRetainable({ innerHTML: "", dataset: { amBuildSig: "{}" } }, {}), false);
  assert.strictEqual(_amBuildRetainable({ innerHTML: "<b></b>", dataset: {} }, {}), false);
});

test("a real paint (no empty stamp) is retained on any row", () => {
  assert.strictEqual(_amBuildRetainable(pane(null), {}), true);
  assert.strictEqual(_amBuildRetainable(pane(null), { coaching_disabled: true }), true);
});

test("an empty line is retained only while it is still the right one", () => {
  assert.strictEqual(_amBuildRetainable(pane("waiting"), {}), true);
  assert.strictEqual(_amBuildRetainable(pane("off"), { coaching_disabled: true }), true);
  // A policy flip either way repaints instead of keeping the stale line.
  assert.strictEqual(_amBuildRetainable(pane("waiting"), { coaching_disabled: true }), false);
  assert.strictEqual(_amBuildRetainable(pane("off"), {}), false);
});
