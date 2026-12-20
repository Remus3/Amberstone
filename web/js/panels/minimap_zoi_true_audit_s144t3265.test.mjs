// web/js/panels/minimap_zoi_true_audit_s144t3265.test.mjs
//
// s144 true-audit of minimap_zoi.js, the overlay minimap shading. Each case
// drives renderMinimapZoi against a recording canvas:
//
// - S144-T-3265: bubbles arrive sorted by confidence across both teams
//   (core/minimap_blob_detect.py detect_team_dots), so a list index names a
//   rank, not a champion. Smoothing by index dragged a bubble toward another
//   champion's place, even one on the other team.
// - S144-T-3266: a null / "" / false / [] coordinate read as 0 and painted a
//   marker in the map's corner.
// - S144-T-3267: the scene was marked painted before the paint, so a paint that
//   failed once was never tried again; it also left ctx.save unbalanced.
// - S144-T-3268: an unknown ally side flooded the right half of the map.

import test from "node:test";
import assert from "node:assert";

import { __test, renderMinimapZoi, _resetMinimapZoi } from "./minimap_zoi.js";

const { normZoi } = __test;
const SIZE = 1000;

function makeCtx(log, name) {
  const ctx = {
    depth: 0,
    failNext: null, // a method name that throws once
    save() { ctx.depth += 1; },
    restore() { ctx.depth -= 1; },
    createRadialGradient() {
      const g = { color: "", addColorStop(at, c) { if (at === 0) g.color = c; } };
      return g;
    },
  };
  for (const m of ["clearRect", "beginPath", "closePath", "moveTo", "lineTo",
    "arc", "fill", "stroke", "fillText", "setLineDash", "drawImage"]) {
    ctx[m] = (...args) => {
      if (ctx.failNext === m) {
        ctx.failNext = null;
        throw new Error(`${m} failed`);
      }
      log.push({ on: name, m, args, fill: ctx.fillStyle });
    };
  }
  return ctx;
}

// Install a minimal overlay document; returns the handles a case needs.
function overlay() {
  const log = [];
  const main = makeCtx(log, "main");
  const off = makeCtx(log, "off");
  const h = { log, main, off, mainCtx: main, offCtx: off };
  const parent = { style: { width: `${SIZE}px`, height: `${SIZE}px` } };
  const canvas = { style: {}, parentElement: parent, getContext: () => h.mainCtx };
  globalThis.document = {
    body: { dataset: { shell: "overlay" } },
    getElementById: (id) => (id === "am-zoi-canvas" ? canvas : null),
    createElement: () => ({ getContext: () => h.offCtx }),
  };
  _resetMinimapZoi();
  return h;
}

// The presence bubbles of one render: [team, x px, y px].
function bubblesOf(h, zoi) {
  h.log.length = 0;
  renderMinimapZoi(zoi);
  return h.log.filter((e) => e.on === "off" && e.m === "fill" && e.fill && e.fill.color)
    .map((e) => {
      const arc = h.log.slice(0, h.log.indexOf(e)).reverse().find((x) => x.m === "arc");
      return [e.fill.color.startsWith("rgba(64") ? "blue" : "red",
        Math.round(arc.args[0]), Math.round(arc.args[1])];
    })
    .sort((a, b) => a[0].localeCompare(b[0]) || a[1] - b[1]);
}

const B = (team, cx, cy) => ({ team, cx, cy, r_frac: 0.1, weight: 1 });
const paints = (h) => h.log.filter((e) => e.on === "main" && e.m === "clearRect").length;

// The module caches its offscreen canvas on first use, so every case shares one
// document whose contexts are swapped by the handles below.
const H = overlay();
function fresh() {
  H.log.length = 0;
  H.mainCtx = H.main;
  H.offCtx = H.off;
  H.main.depth = 0;
  H.main.failNext = null;
  H.off.failNext = null;
  _resetMinimapZoi();
  return H;
}

test("S144-T-3265: a reordered list with nobody moving keeps every bubble in place", () => {
  const h = fresh();
  const a = [B("blue", 0.1, 0.9), B("red", 0.9, 0.1), B("blue", 0.5, 0.5), B("red", 0.6, 0.2)];
  const want = [["blue", 100, 900], ["blue", 500, 500], ["red", 600, 200], ["red", 900, 100]];
  assert.deepStrictEqual(bubblesOf(h, { bubbles: a }), want);
  // Same champions, new confidence order: teams swap slots, and so do allies.
  const order = [a[3], a[2], a[1], a[0]];
  assert.deepStrictEqual(bubblesOf(h, { bubbles: order }), want);
});

test("S144-T-3265: a champion leaving the list never moves the others", () => {
  const h = fresh();
  const a = [B("blue", 0.1, 0.9), B("red", 0.9, 0.1), B("red", 0.5, 0.5)];
  bubblesOf(h, { bubbles: a });
  assert.deepStrictEqual(bubblesOf(h, { bubbles: a.slice(1) }),
    [["red", 500, 500], ["red", 900, 100]]);
});

test("S144-T-3265: a champion that appears far away starts there, with no glide", () => {
  const h = fresh();
  bubblesOf(h, { bubbles: [B("red", 0.1, 0.1)] });
  assert.deepStrictEqual(bubblesOf(h, { bubbles: [B("red", 0.9, 0.9)] }), [["red", 900, 900]]);
});

test("S144-T-3265: a small move is still smoothed, each bubble from its own place", () => {
  const h = fresh();
  bubblesOf(h, { bubbles: [B("blue", 0.2, 0.2), B("blue", 0.8, 0.8)] });
  const got = bubblesOf(h, { bubbles: [B("blue", 0.9, 0.8), B("blue", 0.3, 0.2)] });
  assert.deepStrictEqual(got, [["blue", 235, 200], ["blue", 835, 800]]);
});

test("S144-T-3265: two bubbles never take one starting place; the nearer one keeps it", () => {
  const h = fresh();
  bubblesOf(h, { bubbles: [B("blue", 0.5, 0.5)] });
  const got = bubblesOf(h, { bubbles: [B("blue", 0.6, 0.5), B("blue", 0.52, 0.5)] });
  assert.deepStrictEqual(got, [["blue", 507, 500], ["blue", 600, 500]]);
});

test("S144-T-3265: a bubble with two possible starting places takes the nearer one", () => {
  const h = fresh();
  bubblesOf(h, { bubbles: [B("blue", 0.5, 0.5), B("blue", 0.6, 0.5)] });
  assert.deepStrictEqual(bubblesOf(h, { bubbles: [B("blue", 0.52, 0.5)] }), [["blue", 507, 500]]);
});

test("S144-T-3265: a bubble never starts from the other team's place", () => {
  const h = fresh();
  bubblesOf(h, { bubbles: [B("blue", 0.5, 0.5)] });
  assert.deepStrictEqual(bubblesOf(h, { bubbles: [B("red", 0.6, 0.5)] }), [["red", 600, 500]]);
});

test("S144-T-3265: a settled scene is still not repainted, even reordered within a team", () => {
  const h = fresh();
  const a = [B("blue", 0.1, 0.9), B("blue", 0.5, 0.5)];
  renderMinimapZoi({ bubbles: a });
  renderMinimapZoi({ bubbles: a });
  const before = paints(h);
  renderMinimapZoi({ bubbles: a });
  renderMinimapZoi({ bubbles: [a[1], a[0]] });
  assert.strictEqual(paints(h), before);
});

for (const junk of [null, "", false, true, [], "0.5"]) {
  test(`S144-T-3266: a ${JSON.stringify(junk)} coordinate drops the marker`, () => {
    const ok = { bubbles: [B("red", 0.4, 0.4)] };
    for (const key of ["cx", "cy", "r_frac"]) {
      const z = normZoi({ bubbles: [{ ...B("blue", 0.2, 0.2), [key]: junk }, ok.bubbles[0]] });
      assert.deepStrictEqual(z.bubbles.map((b) => b.team), ["red"], key);
      const ring = { cx: 0.5, cy: 0.5, r_frac: 0.2, confidence: 1, [key]: junk };
      assert.strictEqual(normZoi({ ...ok, mia: { rings: [ring] } }).mia, null, key);
    }
    for (const key of ["x1", "y1", "x2", "y2"]) {
      const d = { x1: 0.1, y1: 0.2, x2: 0.3, y2: 0.4, ally_side: "top", [key]: junk };
      assert.strictEqual(normZoi({ ...ok, demarcation: d }).demarcation, null, key);
    }
    for (const key of ["x_frac", "y_frac"]) {
      const d = { team: "red", champion: "Zed", x_frac: 0.5, y_frac: 0.5, [key]: junk };
      assert.strictEqual(normZoi({ ...ok, champion_dots: [d] }).championDots, null, key);
    }
    const path = [[0.1, 0.1], [junk, 0.5], [0.5, junk], [0.9, 0.9]];
    assert.deepStrictEqual(normZoi({ ...ok, dmz: { path } }).dmz.path, [[0.1, 0.1], [0.9, 0.9]]);
  });
}

test("S144-T-3266: a real 0 coordinate is kept", () => {
  const z = normZoi({ bubbles: [B("blue", 0, 0)],
    demarcation: { x1: 0, y1: 0, x2: 1, y2: 1, ally_side: "top" } });
  assert.strictEqual(z.bubbles.length, 1);
  assert.strictEqual(z.demarcation.x1, 0);
});

test("S144-T-3267: a paint that failed is tried again on the next unchanged tick", () => {
  const h = fresh();
  const zoi = { bubbles: [B("blue", 0.5, 0.5)] };
  renderMinimapZoi(zoi);
  renderMinimapZoi(zoi); // settled
  const moved = { ...zoi, champion_dots: [
    { team: "red", champion: "Zed", x_frac: 0.5, y_frac: 0.5, confidence: 1 }] };
  h.main.failNext = "fillText";
  assert.throws(() => renderMinimapZoi(moved), /fillText failed/);
  assert.strictEqual(h.main.depth, 0, "ctx.save left open by the failed paint");
  h.log.length = 0;
  renderMinimapZoi(moved);
  assert.ok(h.log.some((e) => e.m === "fillText"), "the failed scene was never repainted");
});

test("S144-T-3267: a canvas with no 2d context yet is painted once it has one", () => {
  const h = fresh();
  const zoi = { bubbles: [B("blue", 0.5, 0.5)] };
  h.mainCtx = null;
  renderMinimapZoi(zoi);
  renderMinimapZoi(zoi);
  h.mainCtx = h.main;
  renderMinimapZoi(zoi);
  assert.strictEqual(paints(h), 1);
});

test("S144-T-3267: no offscreen 2d context falls back to the direct, capped draw", () => {
  const h = fresh();
  h.offCtx = null;
  renderMinimapZoi({ bubbles: [B("blue", 0.5, 0.5)] });
  const arcs = h.log.filter((e) => e.on === "main" && e.m === "arc");
  assert.strictEqual(arcs.length, 1);
  assert.strictEqual(h.main.depth, 0);
});

test("S144-T-3268: an unknown ally side draws the line but floods nothing", () => {
  const h = fresh();
  const dem = { x1: 0.5, y1: 0, x2: 0.5, y2: 1 };
  renderMinimapZoi({ demarcation: { ...dem, ally_side: "middle" } });
  assert.strictEqual(h.log.filter((e) => e.on === "off" && e.m === "fill").length, 0);
  assert.strictEqual(h.log.filter((e) => e.on === "main" && e.m === "stroke").length, 1);
  for (const side of ["left", "right", "top", "bottom"]) {
    fresh();
    renderMinimapZoi({ demarcation: { ...dem, ally_side: side } });
    assert.strictEqual(h.log.filter((e) => e.on === "off" && e.m === "fill").length, 1, side);
  }
});
