// web/js/panels/minimap_rect.test.mjs
//
// RC Overlay Doctrine w-mmrect placement - pure-logic tests. Run with
// `node --test`.
//
// Regression guard for the 2026-06-29 minimap-misalignment bug: the box was
// positioned in raw 1920x1080 design px and inherited the body zoom (ovscale - a
// DPI/readability knob clamped [0.8,1.6], NOT the design->native ratio), so on a
// 2560x1440 game it rendered up-and-left of + smaller than the real minimap, and
// the dots/ZOI rode the misplaced box. The fix places the box by WINDOW FRACTION
// and cancels the inherited zoom (zoom=1/ovscale) so it lands pixel-exact on the
// native minimap at ANY ovscale. These pin that placement math.

import test from "node:test";
import assert from "node:assert";

import { __test } from "./minimap_rect.js";

const { normRect, _applyTrim, _placement, DESIGN_W, DESIGN_H, TRIM_LEFT_PX, TRIM_TOP_PX } = __test;

// The live-measured calibration rect at MinimapScale=1.62 on the 1920x1080
// design canvas (core/minimap_geometry): a 312px square at (1600, 761).
const CAL = { x: 1600, y: 761, w: 312, h: 312, flip: false };

function approx(a, b, eps = 0.6) {
  assert.ok(Math.abs(a - b) <= eps, `expected ~${b}, got ${a}`);
}

test("identity when the window equals the design canvas (1920x1080, zoom 1)", () => {
  const p = _placement(CAL, DESIGN_W, DESIGN_H, 1);
  approx(p.left, 1600);
  approx(p.top, 761);
  approx(p.width, 312);
  approx(p.height, 312);
  assert.strictEqual(p.zoom, 1);
});

test("2560x1440 native: box lands on the real bottom-right minimap", () => {
  // x/1920*2560 = 2133.3, y/1080*1440 = 1014.7, 312/1920*2560 = 416.
  const p = _placement(CAL, 2560, 1440, 1);
  approx(p.left, 2133.3);
  approx(p.top, 1014.7);
  approx(p.width, 416);
  approx(p.height, 416);
});

test("placement is INVARIANT to ovscale (the core bug): only zoom changes", () => {
  // The whole bug was the box scaling with ovscale. Across the full [0.8,1.6]
  // band the on-screen left/top/width/height must NOT move; only the cancelling
  // zoom factor (1/ovscale) changes.
  const base = _placement(CAL, 2560, 1440, 1);
  for (const ov of [0.8, 1.0, 1.25, 1.6]) {
    const p = _placement(CAL, 2560, 1440, ov);
    approx(p.left, base.left);
    approx(p.top, base.top);
    approx(p.width, base.width);
    approx(p.height, base.height);
    approx(p.zoom, 1 / ov, 1e-9);
  }
});

test("a bad/zero zoom degrades to 1 (never NaN/Infinity placement)", () => {
  for (const bad of [0, -1, NaN, undefined]) {
    const p = _placement(CAL, 2560, 1440, bad);
    assert.strictEqual(p.zoom, 1);
    assert.ok(Number.isFinite(p.left) && Number.isFinite(p.width));
  }
});

test("_applyTrim shrinks from the top-left and holds the bottom-right corner", () => {
  const t = _applyTrim(CAL);
  // top-left pushed IN by the trim amounts
  assert.strictEqual(t.x, CAL.x + TRIM_LEFT_PX);
  assert.strictEqual(t.y, CAL.y + TRIM_TOP_PX);
  // bottom-right corner is invariant (the whole point: box only shrinks up+left)
  assert.strictEqual(t.x + t.w, CAL.x + CAL.w);
  assert.strictEqual(t.y + t.h, CAL.y + CAL.h);
  assert.strictEqual(t.flip, CAL.flip);
});

test("_applyTrim passes null through (no game / unreadable game.cfg)", () => {
  assert.strictEqual(_applyTrim(null), null);
});

test("normRect still coerces a clean rect and rejects garbage", () => {
  assert.deepStrictEqual(normRect({ x: 1600, y: 761, w: 312, h: 312, flip: false }),
    { x: 1600, y: 761, w: 312, h: 312, flip: false });
  assert.strictEqual(normRect(null), null);
  assert.strictEqual(normRect({ x: -1, y: 0, w: 10, h: 10 }), null);
  assert.strictEqual(normRect({ x: 0, y: 0, w: 0, h: 10 }), null);
});

// ---------------------------------------------------------------------------
// S144-T-895..897 (lane 8 true-audit): junk / off-canvas / sub-trim rects.
// The server (core/minimap_geometry.compute_minimap_rect) only ever emits an
// integer square of side 0.15..0.45 * 1080 that lies wholly on the 1920x1080
// design canvas, so anything else reaching the overlay is junk and must HIDE
// the box rather than paint a fabricated one.

const { renderMinimapRect, _resetMinimapRect } = await import("./minimap_rect.js");

// Minimal DOM stand-in: one mount, an overlay-shell body, a 1920x1080 window
// at body zoom 1. renderMinimapRect reads these globals at call time.
function withDom(fn) {
  const saved = {
    document: globalThis.document,
    window: globalThis.window,
    getComputedStyle: globalThis.getComputedStyle,
  };
  const mount = {
    hidden: true,
    style: {},
    dataset: {},
    classList: { add() {} },
  };
  globalThis.document = {
    body: { dataset: { shell: "overlay" } },
    getElementById: (id) => (id === "am-mmrect" ? mount : null),
  };
  globalThis.window = { innerWidth: 1920, innerHeight: 1080 };
  globalThis.getComputedStyle = () => ({ zoom: "1" });
  _resetMinimapRect();
  try {
    return fn(mount);
  } finally {
    globalThis.document = saved.document;
    globalThis.window = saved.window;
    globalThis.getComputedStyle = saved.getComputedStyle;
    _resetMinimapRect();
  }
}

test("S144-T-895: a null / blank / bool / array / hex field is never a coordinate", () => {
  const junk = [null, "", "   ", false, true, [], [1600], "0x640", "1e3", {}, undefined];
  for (const v of junk) {
    for (const k of ["x", "y", "w", "h"]) {
      const r = { ...CAL, [k]: v };
      assert.strictEqual(normRect(r), null, `${k}=${JSON.stringify(v)} must reject`);
    }
  }
});

test("S144-T-895: a plain decimal numeric string is still read (tolerant feed)", () => {
  assert.deepStrictEqual(
    normRect({ x: "1600", y: " 761 ", w: "312", h: "312.0", flip: false }),
    { x: 1600, y: 761, w: 312, h: 312, flip: false },
  );
});

test("S144-T-895: a junk-field rect hides the box instead of painting at 0,0", () => {
  withDom((mount) => {
    renderMinimapRect({ x: null, y: null, w: 312, h: 312, flip: false });
    assert.strictEqual(mount.hidden, true);
    assert.strictEqual(mount.style.left, undefined);
  });
});

test("S144-T-896: a rect that is not wholly on the 1920x1080 canvas is rejected", () => {
  const off = [
    { x: 1700, y: 761, w: 312, h: 312 }, // right edge 2012 > 1920
    { x: 1600, y: 900, w: 312, h: 312 }, // bottom edge 1212 > 1080
    { x: 0, y: 0, w: 1e9, h: 1e9 },      // a giant box over the whole overlay
    { x: 1e9, y: 761, w: 312, h: 312 },  // far off-screen
  ];
  for (const r of off) {
    assert.strictEqual(normRect({ ...r, flip: false }), null, JSON.stringify(r));
  }
  // The edge itself is on the canvas.
  assert.ok(normRect({ x: 1608, y: 768, w: 312, h: 312, flip: false }));
});

test("S144-T-896: an off-canvas rect hides the box", () => {
  withDom((mount) => {
    renderMinimapRect({ x: 0, y: 0, w: 1e9, h: 1e9, flip: false });
    assert.strictEqual(mount.hidden, true);
  });
});

test("S144-T-897: a sub-pixel side that rounds to 0 is rejected", () => {
  assert.strictEqual(normRect({ x: 1600, y: 761, w: 0.4, h: 312 }), null);
  assert.strictEqual(normRect({ x: 1600, y: 761, w: 312, h: 0.4 }), null);
});

test("S144-T-897: a rect no larger than the trim cannot be trimmed - null, never a shifted 1px box", () => {
  // Holding the bottom-right corner is impossible once the trim eats the side:
  // the old Math.max(1, ...) floor moved the corner right / down of the rect.
  assert.strictEqual(_applyTrim({ x: 100, y: 100, w: TRIM_LEFT_PX, h: 312, flip: false }), null);
  assert.strictEqual(_applyTrim({ x: 100, y: 100, w: 312, h: TRIM_TOP_PX, flip: false }), null);
  assert.strictEqual(_applyTrim({ x: 100, y: 100, w: 10, h: 10, flip: false }), null);
  const t = _applyTrim({ x: 100, y: 100, w: TRIM_LEFT_PX + 1, h: TRIM_TOP_PX + 1, flip: false });
  assert.deepStrictEqual(t, { x: 100 + TRIM_LEFT_PX, y: 100 + TRIM_TOP_PX, w: 1, h: 1, flip: false });
});

test("S144-T-897: a sub-trim rect hides the box", () => {
  withDom((mount) => {
    renderMinimapRect({ x: 100, y: 100, w: 10, h: 10, flip: false });
    assert.strictEqual(mount.hidden, true);
  });
});

test("a valid rect still paints at the trimmed, nudged placement (characterization)", () => {
  withDom((mount) => {
    renderMinimapRect(CAL);
    assert.strictEqual(mount.hidden, false);
    assert.strictEqual(mount.style.left, `${1600 + TRIM_LEFT_PX + 6}px`);
    assert.strictEqual(mount.style.top, `${761 + TRIM_TOP_PX + 2}px`);
    assert.strictEqual(mount.style.width, `${312 - TRIM_LEFT_PX}px`);
    assert.strictEqual(mount.style.height, `${312 - TRIM_TOP_PX}px`);
    assert.strictEqual(mount.style.zoom, "1");
    // A junk tick after a paint hides it (sig differs from the painted one).
    renderMinimapRect({ ...CAL, w: "  " });
    assert.strictEqual(mount.hidden, true);
  });
});
