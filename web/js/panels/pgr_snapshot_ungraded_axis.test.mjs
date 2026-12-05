// web/js/panels/pgr_snapshot_ungraded_axis.test.mjs
//
// S144-U-729: the Post Game Review player-snapshot card builds its four bars
// from /api/post-game-rubric components{} + weights_used{} (last_match.js
// _pgrSaturation). An axis the rubric did not grade - its weight is 0 (the
// documented data/post_game_rubric_weights.json override floors a negative
// weight to 0 and takes a 0 as given) or its component is absent - used to
// read 0, so the bar painted a measured "0" and the axis could be named the
// "weak" tag ("Visionless") of a game it never judged. An ungraded axis now
// reads "-" with no fill, never names a strong or weak tag, and COMBAT
// averages only the halves (KDA, DPM) that were graded.
//
// Run by tests/test_web_panels_node_suite.py (node --test over this dir).
// last_match.js imports items_index.js, whose loaders touch the DOM once
// their fetch settles, so a MINIMAL globalThis.document shim goes first (as
// in pgr_cdn_fallback.test.mjs).

import test from "node:test";
import assert from "node:assert";

globalThis.document = {
  createElement: () => ({ dataset: {}, style: {}, children: [],
    appendChild() {}, addEventListener() {}, setAttribute() {} }),
  getElementById: () => null,
  querySelector: () => null,
  querySelectorAll: () => [],
  addEventListener: () => {},
  dispatchEvent: () => {},
};

const lastMatch = await import("./last_match.js");
const snapshot = await import("./player_snapshot.js");

const WEIGHTS = {
  kda: 1.5, cs_per_min: 1.2, obj_participation: 0.8,
  vision_score: 0.5, damage_per_min: 1.0,
};
const COMPS = {
  kda: 3.0, cs_per_min: 1.2, obj_participation: 0.8, vision: 0.5, dpm: 2.0,
};

function rubric(comps, weights) {
  return {
    ok: true, role: "BOTTOM", total_score: 72.0, percentile_grade: "A",
    components: comps, weights_used: weights,
  };
}

function build(comps, weights) {
  return lastMatch.__test._buildPgrSnapshotModel({ id: 9003 }, rubric(comps, weights));
}

function bar(model, key) {
  return model.bars.find((b) => b.key === key);
}

test("last_match.js exposes the snapshot adapter for tests", () => {
  assert.strictEqual(typeof lastMatch.__test._buildPgrSnapshotModel, "function");
  assert.strictEqual(typeof lastMatch.__test._pgrSaturation, "function");
  assert.strictEqual(typeof snapshot.__test._barHtml, "function");
});

test("a fully graded rubric keeps its bar scores and tags", () => {
  const m = build(COMPS, WEIGHTS);
  assert.strictEqual(bar(m, "income").score, 50);
  assert.strictEqual(bar(m, "combat").score, 100);
  assert.strictEqual(bar(m, "objectives").score, 50);
  assert.strictEqual(bar(m, "vision").score, 50);
  assert.deepStrictEqual(m.tags.map((t) => t.tone), ["strong", "neutral", "weak"]);
  assert.strictEqual(m.tags[0].label, "Sharp Combat");
  assert.strictEqual(m.tags[2].label, "Farm Behind");
});

test("a weight-0 axis is ungraded: null score, never a measured 0", () => {
  const m = build(COMPS, { ...WEIGHTS, vision_score: 0 });
  assert.strictEqual(bar(m, "vision").score, null);
  assert.strictEqual(lastMatch.__test._pgrSaturation(COMPS, { vision_score: 0 },
    "vision", "vision_score"), null);
});

test("an absent component is ungraded: null score", () => {
  const { obj_participation: _drop, ...comps } = COMPS;
  const m = build(comps, WEIGHTS);
  assert.strictEqual(bar(m, "objectives").score, null);
});

test("a 0 component on a weighted axis stays a measured 0", () => {
  const m = build({ ...COMPS, vision: 0 }, WEIGHTS);
  assert.strictEqual(bar(m, "vision").score, 0);
  assert.strictEqual(m.tags[2].label, "Visionless");
});

test("an ungraded axis never names the weak tag", () => {
  // vision ungraded; of the graded axes cs/obj tie at 50 below kda/dpm 100.
  const m = build({ ...COMPS, vision: 0 }, { ...WEIGHTS, vision_score: 0 });
  assert.notStrictEqual(m.tags[2].label, "Visionless");
  assert.strictEqual(m.tags[2].label, "Farm Behind");
});

test("an ungraded axis never names the strong tag", () => {
  const m = build({ ...COMPS, kda: 0, dpm: 0 },
    { ...WEIGHTS, kda: 0, damage_per_min: 0 });
  assert.notStrictEqual(m.tags[0].label, "Sharp Combat");
  assert.notStrictEqual(m.tags[0].label, "High Damage");
});

test("COMBAT averages only its graded halves", () => {
  // DPM ungraded: COMBAT is the KDA saturation (100), not (100 + 0) / 2.
  const m = build(COMPS, { ...WEIGHTS, damage_per_min: 0 });
  assert.strictEqual(bar(m, "combat").score, 100);
  // Both halves ungraded: COMBAT is ungraded too.
  const n = build(COMPS, { ...WEIGHTS, kda: 0, damage_per_min: 0 });
  assert.strictEqual(bar(n, "combat").score, null);
});

test("no graded axis at all: the strong and weak slots are omitted", () => {
  const m = build({}, {});
  assert.ok(m.bars.every((b) => b.score === null));
  assert.deepStrictEqual(m.tags.map((t) => t.tone), ["neutral"]);
});

test("the card paints an ungraded bar as '-' with no fill", () => {
  const html = snapshot.__test._barHtml({ key: "vision", label: "VISION", score: null });
  assert.match(html, /<span class="ps-bar-value">-<\/span>/);
  assert.match(html, /class="ps-bar-fill" style="width:0%"/);
  assert.match(html, /data-ungraded="true"/);
});

test("the card still paints a measured 0 as '0'", () => {
  const html = snapshot.__test._barHtml({ key: "vision", label: "VISION", score: 0 });
  assert.match(html, /<span class="ps-bar-value">0<\/span>/);
  assert.doesNotMatch(html, /data-ungraded/);
});
