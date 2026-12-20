// web/js/lib/escape_layers.test.mjs
//
// RM-1070 - the pure topmost-layer choice behind the one Escape
// dispatcher, and (RM-1074) the stacking-context rules it ranks by. Run
// with `node --test`. The DOM half (computed styles, tree order, the top
// layer, the capture listener) is pinned in headless Chromium against
// elementsFromPoint by tests/snapshot_panels/test_escape_one_action.py.

import test from "node:test";
import assert from "node:assert";

import {
  armScrollAway, compareStacking, dismissStrandedLayers, isLayerOpen,
  layerOpened, modalClosing, modalLayerRendered, modalOpened, modalShowing,
  onLayerOpen, openEntries, pickTopmost, registerEscapeLayer, scrolledAway,
  stackingZ, strandedLayers, trapIndex, visibleArea,
} from "./escape_layers.js";

// Nodes are tree positions; `follows(a, b)` = a comes after b.
const follows = (a, b) => a > b;
// A layer alone in the root context: its path is itself at z.
const e = (name, z, node) => ({ layer: { name }, node, path: [{ el: node, z }] });

test("pickTopmost: nothing open picks nothing", () => {
  assert.strictEqual(pickTopmost([], follows), null);
});

test("pickTopmost: the highest z wins whatever the registration order", () => {
  // Registration order of the page: draft-elo, modal, menu, picker (the
  // digest popover, once registered first, was retired by RM-1427).
  const open = [e("task-modal", 200, 3), e("view-menu", 9100, 1)];
  assert.strictEqual(pickTopmost(open, follows).layer.name, "view-menu");
  open.reverse();
  assert.strictEqual(pickTopmost(open, follows).layer.name, "view-menu");
});

test("pickTopmost: equal z goes to the later node in tree order", () => {
  const open = [e("later", 9100, 7), e("earlier", 9100, 2)];
  assert.strictEqual(pickTopmost(open, follows).layer.name, "later");
  open.reverse();
  assert.strictEqual(pickTopmost(open, follows).layer.name, "later");
});

test("pickTopmost: a layer with no node ranks at z 0", () => {
  const open = [e("nodeless", 0, null), e("modal", 200, 3)];
  assert.strictEqual(pickTopmost(open, () => false).layer.name, "modal");
});

// RM-1074 - the stacking-context creation rules and the path comparison.
// Computed styles are plain objects holding only the keys a case sets.
const FLEX = { display: "flex" };
const BLOCK = { display: "block" };

test("stackingZ: positioned z-index, fixed and sticky create a context", () => {
  assert.strictEqual(stackingZ({ position: "static", zIndex: "auto" }, BLOCK), null);
  assert.strictEqual(stackingZ({ position: "relative", zIndex: "auto" }, BLOCK), null);
  assert.strictEqual(stackingZ({ position: "absolute", zIndex: "5" }, BLOCK), 5);
  assert.strictEqual(stackingZ({ position: "relative", zIndex: "-2" }, BLOCK), -2);
  assert.strictEqual(stackingZ({ position: "fixed", zIndex: "auto" }, BLOCK), 0);
  assert.strictEqual(stackingZ({ position: "sticky", zIndex: "auto" }, BLOCK), 0);
});

test("stackingZ: z-index on a static flex or grid item counts, elsewhere not", () => {
  assert.strictEqual(stackingZ({ position: "static", zIndex: "60" }, FLEX), 60);
  assert.strictEqual(stackingZ({ position: "static", zIndex: "60" }, { display: "inline-grid" }), 60);
  assert.strictEqual(stackingZ({ position: "static", zIndex: "60" }, BLOCK), null);
  assert.strictEqual(stackingZ({ position: "static", zIndex: "60" }, null), null);
});

test("stackingZ: non-position creators paint at their z, 0 when it does not apply", () => {
  const made = [
    { transform: "matrix(1, 0, 0, 1, 0, 0)" }, { translate: "1px" },
    { rotate: "1deg" }, { scale: "2" }, { opacity: "0.99" },
    { filter: "blur(1px)" }, { backdropFilter: "blur(1px)" },
    { perspective: "10px" }, { clipPath: "inset(0px)" },
    { maskImage: "linear-gradient(red, red)" }, { mixBlendMode: "multiply" },
    { isolation: "isolate" }, { contain: "paint" }, { contain: "strict" },
    { contain: "layout" }, { willChange: "transform" },
    { willChange: "scroll-position, opacity" },
    // RM-1075: measured in headless Chromium 147.
    { viewTransitionName: "u48" }, { contentVisibility: "auto" },
    { contentVisibility: "hidden" }, { webkitBoxReflect: "below" },
    { offsetPath: 'path("M0,0")' },
  ];
  for (const extra of made) {
    const cs = { position: "static", zIndex: "auto", ...extra };
    assert.strictEqual(stackingZ(cs, BLOCK), 0, JSON.stringify(extra));
    assert.strictEqual(stackingZ({ ...cs, zIndex: "7" }, BLOCK), 0, JSON.stringify(extra));
    assert.strictEqual(stackingZ({ ...cs, zIndex: "7" }, FLEX), 7, JSON.stringify(extra));
  }
  const inert = [
    { transform: "none" }, { opacity: "1" }, { filter: "none" },
    { mixBlendMode: "normal" }, { isolation: "auto" }, { contain: "size" },
    { containerType: "size" }, { containerType: "inline-size" },
    { willChange: "auto" },
    { willChange: "scroll-position" },
    { viewTransitionName: "none" }, { contentVisibility: "visible" },
    { webkitBoxReflect: "none" }, { offsetPath: "none" },
  ];
  for (const extra of inert) {
    const cs = { position: "static", zIndex: "auto", ...extra };
    assert.strictEqual(stackingZ(cs, BLOCK), null, JSON.stringify(extra));
  }
});

test("stackingZ: a display:contents element has no box and makes no context", () => {
  for (const extra of [
    { opacity: "0.5" }, { transform: "matrix(1, 0, 0, 1, 0, 0)" },
    { position: "fixed" }, { isolation: "isolate" },
    { position: "relative", zIndex: "9" },
  ]) {
    const cs = { display: "contents", position: "static", zIndex: "auto", ...extra };
    assert.strictEqual(stackingZ(cs, BLOCK), null, JSON.stringify(extra));
    assert.strictEqual(stackingZ({ ...cs, zIndex: "9" }, FLEX), null, JSON.stringify(extra));
  }
});

// Paths are [{ el, z }] outermost first; els are tree positions.
const s = (node, ...path) => ({ node, path: path.map(([el, z]) => ({ el, z })) });

test("compareStacking: a z-index trapped in a z 0 context loses to a z 50 layer", () => {
  // wrapper (transform, el 1) > child (z 9999, el 2); sibling (z 50, el 3).
  const trapped = s(2, [1, 0], [2, 9999]);
  const sibling = s(3, [3, 50]);
  assert.ok(compareStacking(sibling, trapped, follows) > 0);
  assert.ok(compareStacking(trapped, sibling, follows) < 0);
  // A sibling EARLIER in tree order still wins on z.
  assert.ok(compareStacking(s(0, [0, 50]), trapped, follows) > 0);
});

test("compareStacking: an equal-z context goes to tree order", () => {
  assert.ok(compareStacking(s(5, [4, 0], [5, 1]), s(3, [3, 0]), follows) > 0);
  assert.ok(compareStacking(s(5, [2, 0], [5, 1]), s(3, [3, 0]), follows) < 0);
});

test("compareStacking: inside one context the inner z decides", () => {
  const low = s(3, [1, 0], [3, 10]);
  const high = s(2, [1, 0], [2, 20]);
  assert.ok(compareStacking(high, low, follows) > 0);
  assert.ok(compareStacking(low, high, follows) < 0);
});

test("compareStacking: a layer inside another layer's context paints over it", () => {
  const outer = s(1, [1, 5]);
  const inner = s(2, [1, 5], [2, 1]);
  assert.ok(compareStacking(inner, outer, follows) > 0);
  assert.ok(compareStacking(outer, inner, follows) < 0);
});

test("compareStacking: the top layer ranks over any z-index", () => {
  assert.ok(compareStacking(s(1, [1, Infinity]), s(9, [9, 2147483647]), follows) > 0);
});

// RM-1075: top-layer entries carry their open stamp `seq`.
const t = (node, seq) => ({ node, path: [seq === undefined
  ? { el: node, z: Infinity } : { el: node, z: Infinity, seq }] });

test("compareStacking: two top-layer layers go to the one opened last", () => {
  // Tree order 1 < 2; 2 was opened first (seq 4), 1 second (seq 9).
  assert.ok(compareStacking(t(1, 9), t(2, 4), follows) > 0);
  assert.ok(compareStacking(t(2, 4), t(1, 9), follows) < 0);
});

test("compareStacking: a stamped top-layer layer beats an unstamped one", () => {
  // The unstamped one was opened before the listener bound, so earlier.
  assert.ok(compareStacking(t(1, 1), t(2), follows) > 0);
  assert.ok(compareStacking(t(2), t(1, 1), follows) < 0);
});

test("compareStacking: two unstamped top-layer layers fall back to tree order", () => {
  assert.ok(compareStacking(t(2), t(1), follows) > 0);
  assert.ok(compareStacking(t(1), t(2), follows) < 0);
});

test("compareStacking: open stamps never outrank a z difference", () => {
  // seq is only ever set on top-layer entries; a stray one below is inert.
  const low = { node: 2, path: [{ el: 2, z: 10, seq: 99 }] };
  const high = { node: 1, path: [{ el: 1, z: 20 }] };
  assert.ok(compareStacking(high, low, follows) > 0);
});

test("pickTopmost: picks by stacking path, not by the deepest z-index", () => {
  const open = [
    { layer: { name: "trapped" }, ...s(2, [1, 0], [2, 9999]) },
    { layer: { name: "sibling" }, ...s(3, [3, 50]) },
  ];
  assert.strictEqual(pickTopmost(open, follows).layer.name, "sibling");
  open.reverse();
  assert.strictEqual(pickTopmost(open, follows).layer.name, "sibling");
});

// RM-1365: a layer open by class but rendered nowhere takes no press.
const lay = (name, open, node) => ({
  name, el: () => node, isOpen: () => open, close: () => {},
});
const names = (entries) => entries.map((x) => x.layer.name);

test("openEntries: an open layer with no box takes no press", () => {
  const boxes = new Set(["shown"]);
  const got = openEntries(
    [lay("stranded", true, "hidden-node"), lay("view", true, "shown")],
    (n) => boxes.has(n),
  );
  assert.deepStrictEqual(names(got), ["view"]);
});

test("openEntries: a rendered open layer still takes part, a closed one never", () => {
  const got = openEntries(
    [lay("closed", false, "a"), lay("open", true, "b")],
    () => true,
  );
  assert.deepStrictEqual(names(got), ["open"]);
  assert.strictEqual(got[0].node, "b");
});

test("openEntries: no element keeps the old z 0 entry; hasBox is not asked", () => {
  let asked = 0;
  const got = openEntries([lay("bare", true, null)], () => { asked += 1; return false; });
  assert.deepStrictEqual(names(got), ["bare"]);
  assert.strictEqual(asked, 0);
});

test("openEntries: an isOpen that throws reads as closed", () => {
  const bad = { name: "bad", el: () => "x", isOpen: () => { throw new Error("x"); } };
  assert.deepStrictEqual(names(openEntries([bad], () => true)), []);
});

test("openEntries: only stranded layers open leaves nothing to pick", () => {
  const got = openEntries([lay("stranded", true, "n")], () => false);
  assert.strictEqual(pickTopmost(got.map((x) => ({ ...x, path: [] })), (a, b) => a > b), null);
});

// RM-1368: a view change dismisses the layers it left open with no box.
test("strandedLayers: only an open layer with an unrendered element", () => {
  const boxes = new Set(["shown"]);
  const got = strandedLayers(
    [
      lay("stranded", true, "hidden-node"),
      lay("rendered", true, "shown"),
      lay("closed", false, "hidden-node"),
      lay("bare", true, null),
    ],
    (n) => boxes.has(n),
  );
  assert.deepStrictEqual(got.map((l) => l.name), ["stranded"]);
});

test("strandedLayers: an isOpen that throws reads as closed", () => {
  const bad = { name: "bad", el: () => "x", isOpen: () => { throw new Error("x"); } };
  assert.deepStrictEqual(strandedLayers([bad], () => false), []);
});

test("strandedLayers: no element means hasBox is never asked", () => {
  let asked = 0;
  strandedLayers([lay("bare", true, null)], () => { asked += 1; return false; });
  assert.strictEqual(asked, 0);
});

// S144-U-363: a layer mounted outside the views is stranded by its anchor.
test("strandedLayers: a rendered layer whose anchor has no box is stranded", () => {
  const boxes = new Set(["ring", "icon-shown"]);
  const anchored = (name, anchor) => ({ ...lay(name, true, "ring"), anchor: () => anchor });
  const got = strandedLayers(
    [
      anchored("left-behind", "icon-hidden"),
      anchored("on-view", "icon-shown"),
      anchored("no-anchor", null),
      { ...lay("closed", false, "ring"), anchor: () => "icon-hidden" },
    ],
    (n) => boxes.has(n),
  );
  assert.deepStrictEqual(got.map((l) => l.name), ["left-behind"]);
});

test("strandedLayers: an anchor() that throws adds nothing; an unboxed el is enough", () => {
  const boxes = new Set(["ring"]);
  const bad = { ...lay("bad", true, "ring"), anchor: () => { throw new Error("x"); } };
  let asked = 0;
  const elGone = { ...lay("el-gone", true, "gone"), anchor: () => { asked += 1; return "ring"; } };
  const got = strandedLayers([bad, elGone], (n) => boxes.has(n));
  assert.deepStrictEqual(got.map((l) => l.name), ["el-gone"]);
  assert.strictEqual(asked, 0);
});

test("openEntries: an anchor never drops a rendered layer from the Escape pick", () => {
  const got = openEntries(
    [{ ...lay("ring", true, "ring"), anchor: () => "icon-hidden" }],
    (n) => n === "ring",
  );
  assert.deepStrictEqual(names(got), ["ring"]);
});

test("dismissStrandedLayers: no document (node) dismisses nothing and never throws", () => {
  assert.deepStrictEqual(dismissStrandedLayers(), []);
});

test("registerEscapeLayer: no document (node) binds nothing and never throws", () => {
  assert.doesNotThrow(() => registerEscapeLayer({
    name: "t", el: () => null, isOpen: () => false, close: () => {},
  }));
});

// RM-1364: a page shortcut stands down behind a modal (main.js
// _letterShortcutsYield, review_player.js modalOpen). Rendered is what counts,
// as for the Escape: a modal with no box is over nothing.
const modal = (name, open, node) => ({ ...lay(name, open, node), modal: true });

test("modalShowing: an open, rendered modal layer", () => {
  const boxes = new Set(["shown"]);
  const has = (n) => boxes.has(n);
  assert.strictEqual(modalShowing([modal("task-modal", true, "shown")], has), true);
  assert.strictEqual(modalShowing([modal("task-modal", false, "shown")], has), false);
  assert.strictEqual(modalShowing([modal("task-modal", true, "hidden-node")], has), false);
  // A menu or popover is not a modal: its own rule (role="menu") covers it.
  assert.strictEqual(modalShowing([lay("view-menu", true, "shown")], has), false);
  assert.strictEqual(modalShowing([], has), false);
  assert.strictEqual(modalShowing(
    [lay("view-menu", true, "shown"), modal("digest-popover", true, "shown")], has,
  ), true);
});

test("modalShowing: only modal === true counts, and a throw reads as closed", () => {
  const has = () => true;
  assert.strictEqual(modalShowing([{ ...lay("x", true, "n"), modal: "yes" }], has), false);
  const bad = { ...modal("bad", true, "n"), isOpen: () => { throw new Error("x"); } };
  assert.strictEqual(modalShowing([bad], has), false);
});

test("modalLayerRendered: no document (node) is false and never throws", () => {
  assert.strictEqual(modalLayerRendered(), false);
});

// RM-1424: the Tab cycle inside a topmost modal. The DOM half (focus on
// open, the opener on close, the capture listener) is pinned in headless
// Chromium by tests/snapshot_panels/test_modal_focus_open_close.py.
test("trapIndex: Tab and Shift+Tab wrap at both ends", () => {
  assert.strictEqual(trapIndex(3, 0, false), 1);
  assert.strictEqual(trapIndex(3, 2, false), 0);
  assert.strictEqual(trapIndex(3, 0, true), 2);
  assert.strictEqual(trapIndex(3, 2, true), 1);
  assert.strictEqual(trapIndex(1, 0, false), 0);
  assert.strictEqual(trapIndex(1, 0, true), 0);
});

test("trapIndex: from outside the modal Tab enters first, Shift+Tab last", () => {
  assert.strictEqual(trapIndex(3, -1, false), 0);
  assert.strictEqual(trapIndex(3, -1, true), 2);
  assert.strictEqual(trapIndex(3, 7, false), 0);
});

test("trapIndex: nothing to focus is -1", () => {
  assert.strictEqual(trapIndex(0, -1, false), -1);
  assert.strictEqual(trapIndex(0, 0, true), -1);
  assert.strictEqual(trapIndex(undefined, 0, false), -1);
});

test("modalOpened / modalClosing: no root or no document never throws", () => {
  assert.doesNotThrow(() => modalOpened(null, null));
  assert.doesNotThrow(() => modalClosing(null, true));
  assert.doesNotThrow(() => modalOpened({ contains: () => false }, null));
  assert.doesNotThrow(() => modalClosing({ contains: () => false }, true));
});

// RM-1422: the scroll-away rule. The DOM half (the capture listener, the
// clip rects, the Lobby openers) is pinned in headless Chromium by
// tests/snapshot_panels/test_lobby_popup_closes_on_scroll.py.
const box = (left, top, right, bottom) => ({ left, top, right, bottom });

test("visibleArea: a rect inside every clip keeps its whole area", () => {
  assert.strictEqual(visibleArea(box(10, 20, 110, 70), []), 5000);
  assert.strictEqual(visibleArea(box(10, 20, 110, 70), [box(0, 0, 1280, 720)]), 5000);
});

test("visibleArea: every clip cuts, on both axes", () => {
  // The measured 1280x720 case: popup -90..8 under a view whose top is 57.
  const popup = box(480, -90, 800, 8);
  assert.strictEqual(visibleArea(popup, [box(0, 0, 1280, 720)]), 320 * 8);
  assert.strictEqual(visibleArea(popup, [box(0, 0, 1280, 720), box(18, 57, 1262, 676)]), 0);
  assert.strictEqual(visibleArea(box(0, 0, 100, 100), [box(50, 0, 1000, 1000)]), 5000);
});

test("visibleArea: a rect wholly outside a clip shows nothing, never negative", () => {
  assert.strictEqual(visibleArea(box(0, 800, 100, 900), [box(0, 0, 1280, 720)]), 0);
  assert.strictEqual(visibleArea(box(2000, 0, 2100, 50), [box(0, 0, 1280, 720)]), 0);
});

test("scrolledAway: showing less than the most shown closes", () => {
  assert.strictEqual(scrolledAway(31000, 0), true);
  assert.strictEqual(scrolledAway(31000, 30000), true);
});

test("scrolledAway: showing as much or more stays open, with 1 px^2 of slack", () => {
  assert.strictEqual(scrolledAway(31000, 31000), false);
  assert.strictEqual(scrolledAway(31000, 40000), false);
  assert.strictEqual(scrolledAway(31000, 30999.5), false);
});

test("scrolledAway: nothing measured yet never closes", () => {
  assert.strictEqual(scrolledAway(undefined, 0), false);
  assert.strictEqual(scrolledAway(null, 0), false);
});

test("armScrollAway: no document or an unknown layer never throws", () => {
  assert.doesNotThrow(() => armScrollAway("no-such-layer"));
});

// S144-U-366: the open announcement the item card stands down on.
test("layerOpened: every listener hears the name, a throwing one never stops the rest", () => {
  const heard = [];
  onLayerOpen(() => { throw new Error("bad listener"); });
  onLayerOpen((name) => heard.push(name));
  onLayerOpen("not a function");
  assert.doesNotThrow(() => layerOpened("u366-ring"));
  assert.deepStrictEqual(heard, ["u366-ring"]);
});

test("isLayerOpen: asks only the layers of that name, a throwing isOpen reads closed", () => {
  let open = false;
  registerEscapeLayer({ name: "u366-a", el: () => null, isOpen: () => open, close() {} });
  registerEscapeLayer({ name: "u366-b", el: () => null, isOpen: () => { throw new Error("x"); }, close() {} });
  assert.strictEqual(isLayerOpen("u366-a"), false);
  open = true;
  assert.strictEqual(isLayerOpen("u366-a"), true);
  assert.strictEqual(isLayerOpen("u366-b"), false);
  assert.strictEqual(isLayerOpen("u366-none"), false);
});

// S144-T-3129: a layer whose el() throws, or gives something hasBox cannot
// measure, reads as closed; it never stops the layers after it.
test("openEntries / strandedLayers / modalShowing: a throwing el or hasBox skips that layer only", () => {
  const badEl = { ...modal("bad-el", true, "n"), el: () => { throw new Error("x"); } };
  const badBox = modal("bad-box", true, "no-rects");
  const shown = (n) => { if (n === "no-rects") throw new TypeError("x"); return n === "shown"; };
  const good = modal("good", true, "shown");
  const gone = lay("gone", true, "hidden-node");
  assert.deepStrictEqual(names(openEntries([badEl, badBox, good], shown)), ["good"]);
  assert.deepStrictEqual(strandedLayers([badEl, badBox, good, gone], shown).map((l) => l.name), ["gone"]);
  assert.strictEqual(modalShowing([badEl, badBox], shown), false);
  assert.strictEqual(modalShowing([badEl, badBox, good], shown), true);
  const badAnchor = { ...lay("bad-anchor", true, "shown"), anchor: () => "no-rects" };
  assert.deepStrictEqual(strandedLayers([badAnchor, gone], shown).map((l) => l.name), ["gone"]);
});
