// web/js/panels/ds_sweep.test.mjs
//
// S144-U-430: the DS "DPS scaling" sweep card never paints a false point, a
// false headline or a thrown render from a /api/ds-sweep value that is not a
// number or not text.
//
// MEASURED on the prior module (this file, red):
//   - a null point threw a TypeError out of renderDsSweep (and so out of
//     active_match.js _amRenderDsCluster, which calls it unguarded);
//   - a point whose x or dps is null / NaN / "abc" was plotted as a real
//     point at 0 (`+p.x || 0`), so one good point plus one junk point painted
//     a card reading "812 down to 0";
//   - an Infinity dps painted "Infinity" and NaN coordinates into the SVG;
//   - a negative dps was plotted below the chart floor and painted "-50";
//   - ok: "false" (a truthy string) painted;
//   - a champion that is not text painted "[object Object] DPS";
//   - a rising curve (the route's level axis) read "120 down to 480";
//   - the route's "mr" axis alias was labelled "enemy armor";
//   - unsorted points drew a zigzag and headlined the wrong ends.
//
// Every value now goes through one exported reader, dsSweepView(payload):
// only ok === true paints, a point is kept only when it is an object with a
// finite x and a finite dps >= 0, points are ordered by x, fewer than two
// kept points (or a zero / overflowing span) hide the card, the champion is text or nothing, the axis label
// is read by own key, and the headline says down / up / flat by the painted
// ends. The painted view keys the repaint.

import test from "node:test";
import assert from "node:assert";

import { renderDsSweep, dsSweepView, _resetDsSweep } from "./ds_sweep.js";

function el(id) {
  return { id, hidden: true, innerHTML: "", dataset: {}, clientWidth: 320 };
}

function paint(payload) {
  _resetDsSweep();
  const b = el("csv-sugg-ds-sweep");
  renderDsSweep(b, payload);
  return b;
}

function text(b) {
  // Visible text only: the SVG <title> is the tooltip, read separately.
  return b.innerHTML.replace(/<svg[\s\S]*<\/svg>/, " ")
    .replace(/<[^>]*>/g, " ").replace(/\s+/g, " ").trim();
}

function polyNums(b) {
  const m = /points="([^"]*)"/.exec(b.innerHTML);
  assert.ok(m, "polyline points attribute present");
  return m[1].split(/[ ,]/).filter((s) => s !== "").map(Number);
}

const GOOD = [
  { x: 0, dps: 812.4 }, { x: 60, dps: 604.1 }, { x: 120, dps: 486.9 },
];

function sweep(points, extra) {
  return Object.assign(
    { ok: true, champion: "Jinx", axis: "target_armor", points }, extra || {});
}

test("route-shaped payload paints the three points and the falling headline", () => {
  const b = paint(sweep(GOOD));
  assert.strictEqual(b.hidden, false);
  const t = text(b);
  assert.match(t, /DPS scaling/);
  assert.match(t, /vs enemy armor 0-120/);
  assert.match(b.innerHTML, /Jinx DPS vs enemy armor 0-120: 812 down to 487/);
  assert.strictEqual(polyNums(b).length, 6);
});

test("a null or scalar point is skipped, never thrown", () => {
  let b;
  assert.doesNotThrow(() => {
    b = paint(sweep([null, ...GOOD, 7, "x", [1, 2]]));
  });
  assert.strictEqual(b.hidden, false);
  assert.strictEqual(polyNums(b).length, 6);
  assert.match(b.innerHTML, /812 down to 487/);
});

test("a point with a junk x or dps is skipped, not plotted at zero", () => {
  for (const bad of [
    { x: null, dps: 300 }, { x: 30, dps: null }, { x: "abc", dps: 300 },
    { x: 30, dps: NaN }, { x: 30, dps: "fast" }, { x: 30 }, { dps: 300 },
    { x: 30, dps: true }, { x: true, dps: 300 }, { x: 30, dps: {} },
  ]) {
    const b = paint(sweep([{ x: 0, dps: 812.4 }, bad]));
    assert.strictEqual(b.hidden, true, JSON.stringify(bad));
    assert.strictEqual(b.innerHTML, "", JSON.stringify(bad));
  }
});

test("an infinite or negative value never reaches the card", () => {
  for (const bad of [
    { x: 30, dps: Infinity }, { x: Infinity, dps: 300 },
    { x: -Infinity, dps: 300 }, { x: 30, dps: -50 },
  ]) {
    const b = paint(sweep([...GOOD, bad]));
    assert.strictEqual(b.hidden, false);
    const t = b.innerHTML;
    assert.doesNotMatch(t, /Infinity|NaN|-50/, JSON.stringify(bad));
    assert.match(t, /812 down to 487/, JSON.stringify(bad));
    for (const n of polyNums(b)) assert.ok(Number.isFinite(n), t);
    // Every plotted y sits inside the 44 px chart.
    const ys = polyNums(b).filter((_, i) => i % 2 === 1);
    for (const y of ys) assert.ok(y >= 0 && y <= 44, `y=${y}`);
  }
});

test("only ok === true paints", () => {
  for (const ok of ["false", 1, "true", {}, [1]]) {
    const b = paint(sweep(GOOD, { ok }));
    assert.strictEqual(b.hidden, true, String(ok));
  }
  assert.strictEqual(paint(null).hidden, true);
  assert.strictEqual(paint("ok").hidden, true);
  assert.strictEqual(paint([GOOD]).hidden, true);
  assert.strictEqual(paint(sweep("pts")).hidden, true);
});

test("a champion that is not text is left out of the label", () => {
  for (const champion of [{}, ["Jinx"], 42, null, true, "   "]) {
    const b = paint(sweep(GOOD, { champion }));
    assert.strictEqual(b.hidden, false);
    assert.doesNotMatch(b.innerHTML, /object Object|42 DPS|true DPS|null/);
    assert.match(b.innerHTML, /aria-label="DPS vs enemy armor 0-120: 812 down to 487"/);
  }
  const esc = paint(sweep(GOOD, { champion: '<b>"x"' }));
  assert.match(esc.innerHTML, /&lt;b&gt;&quot;x&quot; DPS/);
});

test("the axis label is read by own key, aliases included", () => {
  const cases = [
    ["target_armor", "enemy armor"], ["armor", "enemy armor"],
    ["target_mr", "enemy MR"], ["mr", "enemy MR"], ["level", "level"],
    ["constructor", "enemy armor"], [{}, "enemy armor"], [null, "enemy armor"],
  ];
  for (const [axis, label] of cases) {
    const v = dsSweepView(sweep(GOOD, { axis }));
    assert.strictEqual(v.axisName, label, String(axis));
  }
});

test("the headline names the direction the painted ends move", () => {
  const up = paint(sweep(
    [{ x: 1, dps: 120 }, { x: 9, dps: 300 }, { x: 18, dps: 480 }],
    { axis: "level" }));
  assert.match(up.innerHTML, /DPS vs level 1-18: 120 up to 480/);
  const flat = paint(sweep([{ x: 0, dps: 400.2 }, { x: 300, dps: 399.8 }]));
  assert.match(flat.innerHTML, /DPS vs enemy armor 0-300: flat at 400/);
});

test("points are ordered by x before they are drawn or headlined", () => {
  const b = paint(sweep([GOOD[2], GOOD[0], GOOD[1]]));
  const xs = polyNums(b).filter((_, i) => i % 2 === 0);
  assert.deepStrictEqual([...xs].sort((a, c) => a - c), xs);
  assert.match(b.innerHTML, /812 down to 487/);
  assert.match(text(b), /^DPS scaling vs enemy armor 0-120 812 enemy armor 487$/);
});

test("the painted view keys the repaint", () => {
  _resetDsSweep();
  const b = el("csv-sugg-ds-sweep");
  renderDsSweep(b, sweep(GOOD));
  b.innerHTML = "SENTINEL";
  // A junk point added by a refetch paints the same view: no repaint.
  renderDsSweep(b, sweep([...GOOD, null, { x: "q", dps: 1 }]));
  assert.strictEqual(b.innerHTML, "SENTINEL");
  // A moved painted value repaints.
  renderDsSweep(b, sweep([{ x: 0, dps: 900 }, GOOD[1], GOOD[2]]));
  assert.match(b.innerHTML, /900 down to 487/);
});

test("finite extremes whose span or scale overflows hide the card", () => {
  for (const pts of [
    [{ x: -1e308, dps: 1 }, { x: 1e308, dps: 2 }],
    [{ x: 0, dps: 1e308 }, { x: 10, dps: Number.MAX_VALUE }],
    [{ x: 5, dps: 300 }, { x: 5, dps: 200 }],
  ]) {
    const b = paint(sweep(pts));
    assert.strictEqual(b.hidden, true, JSON.stringify(pts));
    assert.strictEqual(b.innerHTML, "", JSON.stringify(pts));
  }
  // The honest rest still paints when only the kept span is sane.
  const ok = paint(sweep([...GOOD, { x: 60, dps: 1e3 }]));
  assert.strictEqual(ok.hidden, false);
  for (const n of polyNums(ok)) assert.ok(Number.isFinite(n));
});

test("dsSweepView returns null for an unpaintable payload", () => {
  assert.strictEqual(dsSweepView(undefined), null);
  assert.strictEqual(dsSweepView(sweep([GOOD[0]])), null);
  assert.strictEqual(dsSweepView(sweep([GOOD[0], { x: 5, dps: -1 }])), null);
  const v = dsSweepView(sweep(GOOD));
  assert.strictEqual(v.firstDps, 812);
  assert.strictEqual(v.lastDps, 487);
  assert.strictEqual(v.xMin, 0);
  assert.strictEqual(v.xMax, 120);
  assert.strictEqual(v.points.length, 3);
});
