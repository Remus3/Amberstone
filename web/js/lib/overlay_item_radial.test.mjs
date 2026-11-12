// web/js/lib/overlay_item_radial.test.mjs
//
// S144-U-361 - the pure half of the build-order ring's focus hand-back:
// which radial icon a key lands on after the row is rebuilt. Run with
// `node --test`. The DOM half (opening keys, arrows, Tab wrap, Escape, the
// repaint carry) is pinned in headless Chromium by
// tests/snapshot_panels/test_item_radial_keyboard.py.

import test from "node:test";
import assert from "node:assert";

import { radialFocusKey, radialRestoreIndex, restoreRadialFocus } from "./overlay_item_radial.js";

test("radialRestoreIndex: the same item wins wherever it moved", () => {
  const ids = ["3031", "3036", "3046", "3072"];
  assert.strictEqual(radialRestoreIndex(ids, { id: "3046", index: 1 }), 2);
  assert.strictEqual(radialRestoreIndex(ids, { id: 3031, index: 3 }), 0);
});

test("radialRestoreIndex: a dropped item falls to its position, clamped", () => {
  const ids = ["3046", "3036", "3072"];
  assert.strictEqual(radialRestoreIndex(ids, { id: "3031", index: 0 }), 0);
  assert.strictEqual(radialRestoreIndex(ids, { id: "3094", index: 4 }), 2);
  assert.strictEqual(radialRestoreIndex(ids, { id: "3094", index: -2 }), 0);
  assert.strictEqual(radialRestoreIndex(ids, { id: "3094" }), 0);
});

test("radialRestoreIndex: no key or no icons is -1", () => {
  assert.strictEqual(radialRestoreIndex(["3031"], null), -1);
  assert.strictEqual(radialRestoreIndex([], { id: "3031", index: 0 }), -1);
  assert.strictEqual(radialRestoreIndex(null, { id: "3031", index: 0 }), -1);
});

test("radialFocusKey: focus off a radial icon, or outside the root, is null", () => {
  const icon = { hasAttribute: (n) => n === "data-radial-item" };
  const other = { hasAttribute: () => false };
  const inside = { contains: () => true, querySelectorAll: () => [] };
  const outside = { contains: () => false, querySelectorAll: () => [] };
  assert.strictEqual(radialFocusKey(inside, { activeElement: other }), null);
  assert.strictEqual(radialFocusKey(inside, { activeElement: null }), null);
  assert.strictEqual(radialFocusKey(outside, { activeElement: icon }), null);
  assert.strictEqual(radialFocusKey(null, { activeElement: icon }), null);
});

test("radialFocusKey: a focused icon keys by item id and row position", () => {
  const mk = (id) => ({
    hasAttribute: (n) => n === "data-radial-item",
    getAttribute: (n) => (n === "data-radial-item" ? id : null),
  });
  const row = [mk("3031"), mk("3046"), mk("3036")];
  const root = { contains: () => true, querySelectorAll: () => row };
  assert.deepStrictEqual(radialFocusKey(root, { activeElement: row[1] }), { id: "3046", index: 1 });
});

test("restoreRadialFocus: focuses the landed icon without scrolling, else nothing", () => {
  const calls = [];
  const mk = (id) => ({
    getAttribute: (n) => (n === "data-radial-item" ? id : null),
    focus: (opts) => calls.push([id, opts]),
  });
  const root = { querySelectorAll: () => [mk("3046"), mk("3036")] };
  restoreRadialFocus(root, { id: "3036", index: 0 });
  restoreRadialFocus(root, null);
  restoreRadialFocus({ querySelectorAll: () => [] }, { id: "3036", index: 0 });
  assert.deepStrictEqual(calls, [["3036", { preventScroll: true }]]);
});
