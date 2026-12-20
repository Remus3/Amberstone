// web/js/lib/overlay_layout.test.mjs
//
// Pure-logic tests for the widget placement clamp + the tall-only bottom-snap
// (operator 2026-06-29: panels dragged near the minimap flung to the bottom and
// became un-retrievable). Run with `node --test`. The DOM-applying paths
// (_applyPos / the drag handlers) are exercised by the Playwright overlay tests;
// here we pin the pure clamp math + the tall-widget registry flag.

import test from "node:test";
import assert from "node:assert";

import { _internals } from "./overlay_layout.js";

const { _clampXY, MIN_VISIBLE, TALL_IDS, WIDGETS } = _internals;

test("_clampXY keeps the top-left on-screen (within [0, dim - MIN_VISIBLE])", () => {
  const W = 1920;
  const H = 1080;
  // Way off the bottom-right (the minimap corner) - must be pulled back so the
  // handle stays grabbable.
  const c = _clampXY(5000, 5000, W, H);
  assert.strictEqual(c.x, W - MIN_VISIBLE);
  assert.strictEqual(c.y, H - MIN_VISIBLE);
});

test("_clampXY pulls negative coords back to the origin edge", () => {
  const c = _clampXY(-300, -50, 1920, 1080);
  assert.strictEqual(c.x, 0);
  assert.strictEqual(c.y, 0);
});

test("_clampXY leaves an in-bounds position untouched", () => {
  const c = _clampXY(400, 300, 1920, 1080);
  assert.strictEqual(c.x, 400);
  assert.strictEqual(c.y, 300);
});

test("_clampXY coerces non-finite input to 0", () => {
  const c = _clampXY(NaN, undefined, 1920, 1080);
  assert.strictEqual(c.x, 0);
  assert.strictEqual(c.y, 0);
});

test("_clampXY never lets the max bound go negative on a tiny viewport", () => {
  const c = _clampXY(10, 10, 20, 20); // W,H < MIN_VISIBLE
  assert.strictEqual(c.x, 0);
  assert.strictEqual(c.y, 0);
});

test("only the tall BUILD panel carries the bottom-snap flag", () => {
  assert.ok(TALL_IDS.has("w-build"), "BUILD must keep the bottom-corner snap");
  // Sibling panels are free-placed - they must NOT be in the tall set.
  for (const id of ["w-call", "w-callouts", "w-lead", "w-stats"]) {
    assert.ok(!TALL_IDS.has(id), `${id} should be free-placed, not bottom-snapped`);
  }
  // The flag is sourced from the registry, so the set must match it exactly.
  const flagged = WIDGETS.filter((w) => w.tall).map((w) => w.id);
  assert.deepStrictEqual([...TALL_IDS].sort(), flagged.sort());
});

// S144-U-283: the floor a bottom-anchored tall widget stops at, under a visible
// primary widget (w-call) sharing its column. Boxes are design px.
test("_tallFloorTop stops the grown box TALL_FLOOR_GAP below a primary widget in its column", () => {
  const { _tallFloorTop, TALL_FLOOR_GAP } = _internals;
  assert.strictEqual(TALL_FLOOR_GAP, 12);
  // w-build x 70..482, bottom anchor 1064; w-call x 180..390, y 130..320.
  const call = { left: 180, right: 390, top: 130, bottom: 320 };
  assert.strictEqual(_tallFloorTop(70, 482, 1064, [call]), 332);
  // The lowest of several primary boxes wins.
  const lower = { left: 100, right: 200, top: 300, bottom: 400 };
  assert.strictEqual(_tallFloorTop(70, 482, 1064, [call, lower]), 412);
});

test("_tallFloorTop ignores a primary widget outside the column, below the anchor, or too low to leave room", () => {
  const { _tallFloorTop, TALL_MIN_H } = _internals;
  // Another column (w-call dragged right of w-build's 482 edge).
  assert.strictEqual(_tallFloorTop(70, 482, 1064, [{ left: 482, right: 692, top: 130, bottom: 320 }]), null);
  // Starts below the anchor.
  assert.strictEqual(_tallFloorTop(70, 482, 1064, [{ left: 180, right: 390, top: 1070, bottom: 1075 }]), null);
  // Leaves less than TALL_MIN_H of room: the operator put it there, ignore it.
  const low = { left: 180, right: 390, top: 700, bottom: 1064 - TALL_MIN_H - 12 + 1 };
  assert.strictEqual(_tallFloorTop(70, 482, 1064, [low]), null);
  // Exactly TALL_MIN_H of room still counts.
  const edge = { left: 180, right: 390, top: 700, bottom: 1064 - TALL_MIN_H - 12 };
  assert.strictEqual(_tallFloorTop(70, 482, 1064, [edge]), 1064 - TALL_MIN_H);
  // No boxes / junk entries: no floor.
  assert.strictEqual(_tallFloorTop(70, 482, 1064, []), null);
  assert.strictEqual(_tallFloorTop(70, 482, 1064, [null, undefined]), null);
});

// S144-U-284: the tall-widget watcher. Its observer behaviour is pinned in
// headless Chromium (tests/snapshot_panels/test_overlay_build_refit_live.py);
// here, the two pure parts.
test("_tallTargets observes the widget, its rows and their rows, nothing deeper", () => {
  const { _tallTargets } = _internals;
  const leaf = { children: [] };
  const row = { children: [leaf] };
  const body = { children: [row, { children: [] }] };
  const head = { children: [] };
  const el = { children: [head, body] };
  const got = _tallTargets(el);
  assert.deepStrictEqual(got, [el, head, body, row, body.children[1]]);
  assert.ok(!got.includes(leaf), "a third-level node is not a row");
});

test("_watchTall is a no-op without MutationObserver and ResizeObserver", () => {
  const { _watchTall, _tallWatch } = _internals;
  assert.strictEqual(typeof globalThis.MutationObserver, "undefined");
  assert.strictEqual(typeof globalThis.ResizeObserver, "undefined");
  _watchTall({ children: [] }, { id: "w-build" });
  assert.strictEqual(_tallWatch.size, 0);
});

// S144-U-377: a section marked to drop first at the pinned edge goes before
// the S144-U-283 last-first order; unmarked keys keep that order.
test("_dropOrder puts the drop-first keys before the last-in-document-order-first rest", () => {
  const { _dropOrder } = _internals;
  const keys = ["capgap", "defense", "counter", "threats"];
  assert.deepStrictEqual(_dropOrder(keys, new Set()), ["threats", "counter", "defense", "capgap"]);
  assert.deepStrictEqual(_dropOrder(keys, new Set(["capgap"])), ["capgap", "threats", "counter", "defense"]);
  assert.deepStrictEqual(_dropOrder(keys, null), ["threats", "counter", "defense", "capgap"]);
  assert.deepStrictEqual(_dropOrder([], new Set(["capgap"])), []);
});

test("_dropsFirstAt matches the widget's pinned edge against data-ovx-drop-first", () => {
  const { _dropsFirstAt } = _internals;
  const node = (v) => ({ dataset: v === undefined ? {} : { ovxDropFirst: v } });
  assert.strictEqual(_dropsFirstAt(node("bottom"), "bottom"), true);
  assert.strictEqual(_dropsFirstAt(node("bottom"), "top"), false);
  assert.strictEqual(_dropsFirstAt(node("top bottom"), "top"), true);
  assert.strictEqual(_dropsFirstAt(node(undefined), "bottom"), false);
  assert.strictEqual(_dropsFirstAt(node("bottom"), ""), false);
  assert.strictEqual(_dropsFirstAt(null, "bottom"), false);
});

// S144-U-378: only a drop-first section dropped before the last drop is tried
// again, in drop order; the last drop is what made the fit, so it never fits.
test("_giveBackOrder tries the drop-first keys a later drop made room for", () => {
  const { _giveBackOrder } = _internals;
  const first = new Set(["capgap"]);
  assert.deepStrictEqual(_giveBackOrder(["capgap", "threats", "counter"], first), ["capgap"]);
  assert.deepStrictEqual(_giveBackOrder(["capgap"], first), []);
  assert.deepStrictEqual(_giveBackOrder(["threats", "counter"], first), []);
  assert.deepStrictEqual(_giveBackOrder(["capgap", "threats"], new Set()), []);
  assert.deepStrictEqual(_giveBackOrder(["capgap", "threats"], null), []);
  assert.deepStrictEqual(_giveBackOrder([], first), []);
});

// S144-U-819: a DEFAULT place on a field smaller than the 1920x1080 design
// field keeps its gap to the far edge when the box sits in the far half.
test("_fitDefault keeps a far-half default's gap to the far edge on a small field", () => {
  const { _fitDefault } = _internals;
  // TFT board (x 1476, w 428) on a 1366x768 screen at ovscale 0.8 (W 1707.5).
  assert.strictEqual(_fitDefault(1476, 428, 1920, 1707.5), 1264);
  // Its 16 px gap to the right edge is kept (to within the 0.5 px rounding).
  assert.ok(_fitDefault(1476, 428, 1920, 1707.5) + 428 <= 1707.5 - 15.5);
  // Bottom half on H 960: 864 -> 744.
  assert.strictEqual(_fitDefault(864, 0, 1080, 960), 744);
  // Near half (left / top) is never moved.
  assert.strictEqual(_fitDefault(70, 296, 1920, 1707.5), 70);
  assert.strictEqual(_fitDefault(10, 0, 1080, 960), 10);
  // A field at or above design is never touched (2560x1440 at 1.333, 16:10).
  assert.strictEqual(_fitDefault(1476, 428, 1920, 1920.48), 1476);
  assert.strictEqual(_fitDefault(864, 0, 1080, 1200), 864);
  // Garbage in: the value is returned as is; the result never goes negative.
  assert.strictEqual(_fitDefault(1476, 428, 1920, NaN), 1476);
  assert.strictEqual(_fitDefault(1900, 0, 1920, 100), 80);
  assert.strictEqual(_fitDefault(1500, 0, 1920, 10), 0);
});

// S144-U-820: the field is cut into thirds by the box centre. A middle-third
// box keeps its offset from the field's centre (half the shift), so a row of
// middle cues moves together and keeps its gaps exactly.
test("_fitDefault keeps a middle-third default's offset from the centre on a small field", () => {
  const { _fitDefault } = _internals;
  // w-nextbuy (x 990, w 350, centre 1165) on W 1707.5: 990 - 106.25 -> 884.
  assert.strictEqual(_fitDefault(990, 350, 1920, 1707.5), 884);
  // w-choices (x 760, w 210, centre 865) -> 654; it ends at 864, the design
  // gap of 20 to next buy kept.
  assert.strictEqual(_fitDefault(760, 210, 1920, 1707.5), 654);
  // w-callouts (x 1486, w 210, centre 1591) is far-third: keeps its right gap.
  assert.strictEqual(_fitDefault(1486, 210, 1920, 1707.5), 1274);
  // w-arambalance (x 1050, w 620, centre 1360) is far-third too, so it moves
  // with w-stats (x 1670), which it abuts at design.
  assert.strictEqual(_fitDefault(1050, 620, 1920, 1707.5), 838);
  assert.strictEqual(_fitDefault(1670, 240, 1920, 1707.5), 1458);
  // The third boundaries: centre 640 is near, centre 1280 is far.
  assert.strictEqual(_fitDefault(535, 210, 1920, 1600), 535);
  assert.strictEqual(_fitDefault(1175, 210, 1920, 1600), 855);
  // Never negative in the middle zone either.
  assert.strictEqual(_fitDefault(700, 400, 1920, 10), 0);
});

// S144-U-821: an entry with a registry `h` is classed on the y axis by its
// box centre. The ARAM grid (y 290, h 320, centre 450) is middle third, so on
// a short field it keeps its offset from the centre; classed by its top it
// was near third and never moved.
test("_fitDefault classes the ARAM grid's y by its centre on a short field", () => {
  const { _fitDefault, WIDGETS } = _internals;
  const grid = WIDGETS.find((w) => w.id === "w-arambalance");
  assert.strictEqual(grid.h, 320);
  // 1280x720 at ovscale 0.8 (H 900): 290 - 90 -> 200; it ends at 520, above
  // w-callouts (780 -> 600) and w-nextbuy (790 -> 610).
  assert.strictEqual(_fitDefault(grid.y, grid.h, 1080, 900), 200);
  assert.ok(_fitDefault(grid.y, grid.h, 1080, 900) + grid.h <= _fitDefault(780, 0, 1080, 900));
  // 1366x768 at 0.8 (H 960): 290 -> 230. 1920x920: 290 -> 210.
  assert.strictEqual(_fitDefault(grid.y, grid.h, 1080, 960), 230);
  assert.strictEqual(_fitDefault(grid.y, grid.h, 1080, 920), 210);
  // At or above design it stays at 290; with no height it was never moved.
  assert.strictEqual(_fitDefault(grid.y, grid.h, 1080, 1080), 290);
  assert.strictEqual(_fitDefault(grid.y, 0, 1080, 900), 290);
  // Only the grid carries `h`: every other League y keeps the top-edge class.
  assert.deepStrictEqual(WIDGETS.filter((w) => w.h !== undefined).map((w) => w.id), ["w-arambalance"]);
});

// S144-U-820: _posFor fits every registry default (League and TFT alike) by
// its registry width, so every League entry carries one.
test("League registry entries carry the width _fitDefault reads", () => {
  for (const w of _internals.WIDGETS) {
    assert.ok(Number.isFinite(w.w) && w.w > 0, `${w.id} has no registry width`);
  }
});

// S144-U-1024: the slot between a default's `minX` and its right edge.
test("_floorDefault narrows the ARAM grid to its slot, and only when the slot holds minW", () => {
  const { _floorDefault, WIDGETS } = _internals;
  const grid = WIDGETS.find((w) => w.id === "w-arambalance");
  // A 1600 px field fits the grid at x 730: 750..1350 is left.
  assert.deepStrictEqual(_floorDefault(grid, 730, 1, 1600), { x: 750, w: 600 });
  // Partway: a 1610 px field needs only 10 px back.
  assert.deepStrictEqual(_floorDefault(grid, 740, 1, 1610), { x: 750, w: 610 });
  // At or right of the floor nothing changes.
  assert.deepStrictEqual(_floorDefault(grid, 750, 1, 1620), { x: 750, w: 620 });
  assert.deepStrictEqual(_floorDefault(grid, 1050, 1, 1920), { x: 1050, w: 620 });
  // A smaller panel scale fits the slot at full width, so it only slides.
  assert.deepStrictEqual(_floorDefault(grid, 730, 0.9, 1600), { x: 750, w: 620 });
  // A slot under minW (a bigger scale, a narrower field) leaves it as fitted.
  assert.deepStrictEqual(_floorDefault(grid, 730, 1.1, 1600), { x: 730, w: 620 });
  assert.deepStrictEqual(_floorDefault(grid, 729, 1, 1599), { x: 729, w: 620 });
});

test("_floorDefault with no minW slides to minX and never off the field (S144-U-1023)", () => {
  const { _floorDefault, WIDGETS } = _internals;
  const choices = WIDGETS.find((w) => w.id === "w-choices");
  assert.deepStrictEqual(_floorDefault(choices, 600, 1, 1600), { x: 760, w: 210 });
  assert.deepStrictEqual(_floorDefault(choices, 100, 1, 900), { x: 690, w: 210 });
  assert.deepStrictEqual(_floorDefault({ x: 5, w: 210 }, 5, 1, 900), { x: 5, w: 210 });
  assert.deepStrictEqual(WIDGETS.filter((w) => w.minW !== undefined).map((w) => w.id), ["w-arambalance"]);
});

// S144-U-822: the overlay room cap of a registry entry with an `h`.
test("_roomBelow is the gap-less distance to the nearest box below in the column", () => {
  const { _roomBelow, TALL_FLOOR_GAP } = _internals;
  // The ARAM grid at design: x 1050..1670 from y 290; callouts 1486..1696 at
  // 780, next buy 990..1340 at 790, choices 760..970 at 815 (outside).
  const boxes = [
    { left: 1486, right: 1696, top: 780 },
    { left: 990, right: 1340, top: 790 },
    { left: 760, right: 970, top: 815 },
  ];
  assert.strictEqual(_roomBelow(1050, 1670, 290, boxes), 780 - TALL_FLOOR_GAP - 290);
  // Next buy alone (callouts hidden): 790.
  assert.strictEqual(_roomBelow(1050, 1670, 290, boxes.slice(1)), 790 - TALL_FLOOR_GAP - 290);
});

test("_roomBelow ignores boxes outside the column, edge-touching, or at or above the top", () => {
  const { _roomBelow } = _internals;
  assert.strictEqual(_roomBelow(1050, 1670, 290, [{ left: 760, right: 970, top: 815 }]), null);
  // w-stats at x 1670 only touches the grid's right edge.
  assert.strictEqual(_roomBelow(1050, 1670, 290, [{ left: 1670, right: 1910, top: 500 }]), null);
  assert.strictEqual(_roomBelow(1050, 1670, 290, [{ left: 1100, right: 1300, top: 290 }]), null);
  assert.strictEqual(_roomBelow(1050, 1670, 290, [{ left: 1100, right: 1300, top: 100 }]), null);
  assert.strictEqual(_roomBelow(1050, 1670, 290, []), null);
});

test("only the ARAM grid is a room-capped widget", () => {
  const { ROOM_IDS } = _internals;
  assert.deepStrictEqual([...ROOM_IDS], ["w-arambalance"]);
});

// S144-U-1025: compact rows only while the full rows run past the room cap.
test("_fitTight marks a box whose full content runs past its cap, and only then", () => {
  const { _fitTight } = _internals;
  const box = (full, cap, { hidden = false, tight = false } = {}) => {
    const attrs = new Set(tight ? ["data-ovx-tight"] : []);
    return {
      attrs,
      classList: { contains: (c) => hidden && c === "ovx-hidden" },
      setAttribute: (k) => attrs.add(k),
      removeAttribute: (k) => attrs.delete(k),
      clientHeight: cap,
      // Compact rows take less room, so a fit read while they are on is not
      // the question: the mark must come off before the measure.
      get scrollHeight() { return attrs.has("data-ovx-tight") ? cap : full; },
    };
  };
  const run = (...a) => { const b = box(...a); return [_fitTight(b), b.attrs.size]; };
  assert.deepStrictEqual(run(568, 477), [true, 1]);
  assert.deepStrictEqual(run(568, 477, { tight: true }), [true, 1]);
  assert.deepStrictEqual(run(435, 435, { tight: true }), [false, 0]);
  assert.deepStrictEqual(run(436, 435), [false, 0]); // rounding, not overflow
  assert.deepStrictEqual(run(568, 477, { hidden: true, tight: true }), [false, 0]);
});

test("S144-U-977: only a record that adds or removes an element schedules a re-place", () => {
  const { _recordMovesElements } = _internals;
  const text = { nodeType: 3 };
  const comment = { nodeType: 8 };
  const el = { nodeType: 1 };
  // A staleness label tick: one text node out, one in.
  assert.strictEqual(_recordMovesElements({ addedNodes: [text], removedNodes: [text] }), false);
  assert.strictEqual(_recordMovesElements({ addedNodes: [comment], removedNodes: [] }), false);
  assert.strictEqual(_recordMovesElements({ addedNodes: [], removedNodes: [] }), false);
  // A rebuild drops element children (a handle); a late mount adds one.
  assert.strictEqual(_recordMovesElements({ addedNodes: [text], removedNodes: [el] }), true);
  assert.strictEqual(_recordMovesElements({ addedNodes: [el], removedNodes: [] }), true);
  // Defensive: a malformed record schedules nothing and never throws.
  assert.strictEqual(_recordMovesElements(null), false);
  assert.strictEqual(_recordMovesElements({}), false);
});

test("S144-U-1116: the menu opens on the side with room and stays inside the window", () => {
  const { _menuSide, _menuShift } = _internals;
  const sq = (top) => ({ top, bottom: top + 34 });
  // It fits under the square: under it, whatever the room above.
  assert.deepStrictEqual(_menuSide(sq(24), 700, 1080), { up: false, room: 1007 });
  assert.deepStrictEqual(_menuSide(sq(540), 491, 1080), { up: false, room: 491 });
  // It does not fit under: above when there is more room there, else capped under.
  assert.deepStrictEqual(_menuSide(sq(540), 492, 1080), { up: true, room: 525 });
  assert.deepStrictEqual(_menuSide(sq(1032), 700, 1080), { up: true, room: 1017 });
  assert.deepStrictEqual(_menuSide(sq(400), 900, 1080), { up: false, room: 631 });
  // A window smaller than the square gives no room, never a negative height.
  assert.strictEqual(_menuSide(sq(0), 700, 30).room, 0);
  assert.strictEqual(_menuShift(24, 256, 1920), 0);
  assert.strictEqual(_menuShift(1872, 256, 1920), -216);
  assert.strictEqual(_menuShift(2, 256, 1920), 6);
  assert.strictEqual(_menuShift(50, 400, 300), -42); // wider than the window: left edge
});
