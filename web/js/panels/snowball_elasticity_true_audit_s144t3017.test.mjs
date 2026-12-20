// web/js/panels/snowball_elasticity_true_audit_s144t3017.test.mjs
//
// s144 true-audit of the Build Insights Snowball tab (snowball_elasticity.js).
// Drives the exported render function with a stubbed page, fetch, clock and
// timers. Synthetic payloads only (RM-906).
//
// S144-T-3017: the chip named a lean ("snowball-prone") from one game on
//   each side, while the caption calls buckets that small too thin to trust.
// S144-T-3018: a player who wins clearly MORE from behind was told they win
//   those games "nearly as often".
// S144-T-3019: a win rate outside 0..100 was painted ("250.0%") and leaned
//   the chip.
// S144-T-3020: a body without ok: true was kept for 5 minutes as an answer
//   and read "Not enough SR games tracked yet."
// S144-T-3021: an answer stamped in the future (the wall clock stepped back)
//   was not asked again until the clock caught up.
// S144-T-3022: a bucket label or checkpoint key that is not text, or that
//   names an Object.prototype member, painted function or object text.

import test from "node:test";
import assert from "node:assert";

const BOUNDS = [["behind_big", null, -2500], ["behind", -2500, -800],
  ["even", -800, 800], ["ahead", 800, 2500], ["ahead_big", 2500, null]];

// rows: [games, winrate, winrate_smoothed] for the five buckets.
function cp(rows, over) {
  return {
    key: "10min", target_ms: 600000,
    n: rows.reduce((s, r) => s + r[0], 0),
    buckets: rows.map(([games, winrate, sm], i) => ({
      label: BOUNDS[i][0], lo: BOUNDS[i][1], hi: BOUNDS[i][2],
      games, winrate, winrate_smoothed: sm,
    })),
    ...over,
  };
}

const body = (cps, over) => ({
  ok: true, mode: "sr", min_bucket_n: 5, checkpoints: cps, ...over,
});

const FULL = [[20, 20.0, 22.7], [20, 30.0, 31.8], [20, 50.0, 50.0],
  [20, 70.0, 68.2], [20, 80.0, 77.3]];

let seq = 0;

// A fresh module instance on a stubbed page. answers() gives each request's
// body; timers never fire, so no back-off outlives a test.
async function page(answers) {
  const mount = { innerHTML: "", get firstChild() { return this.innerHTML || null; } };
  const p = { mount, asked: 0, now: 1_000_000_000 };
  const saved = {
    document: globalThis.document, fetch: globalThis.fetch,
    setTimeout: globalThis.setTimeout, clearTimeout: globalThis.clearTimeout,
    now: Date.now,
  };
  globalThis.document = { getElementById: (id) => (id === "bi-snowball-mount" ? mount : null) };
  globalThis.fetch = () => {
    p.asked += 1;
    return Promise.resolve({ ok: true, json: () => Promise.resolve(answers(p.asked)) });
  };
  globalThis.setTimeout = () => 0;
  globalThis.clearTimeout = () => {};
  Date.now = () => p.now;
  p.restore = () => {
    Date.now = saved.now;
    for (const k of ["document", "fetch", "setTimeout", "clearTimeout"]) globalThis[k] = saved[k];
  };
  seq += 1;
  const mod = await import(`./snowball_elasticity.js?audit=${seq}`);
  p.render = async () => {
    mod.renderSnowballElasticity();
    for (let i = 0; i < 12; i += 1) await Promise.resolve();
    return mount.innerHTML;
  };
  return p;
}

async function paint(payload) {
  const p = await page(() => payload);
  try { return await p.render(); } finally { p.restore(); }
}

const chip = (html) => (html.match(/Gold lead elasticity: ([^<]*)</) || [])[1] || null;
const vals = (html) => [...html.matchAll(/class="se-val [^"]*"><span aria-hidden="true">([^<]*)</g)]
  .map((m) => m[1]);

test("control: a full answer paints its rows and its chip", async () => {
  const html = await paint(body([cp(FULL)]));
  assert.deepStrictEqual(vals(html), ["20.0%", "30.0%", "50.0%", "70.0%", "80.0%"]);
  assert.match(chip(html), /^snowball-prone, you win far more/);
  assert.match(html, /10 min</);
});

test("T-3017: one game on each side names no lean", async () => {
  const html = await paint(body([cp([
    [0, null, null], [1, null, 33.3], [0, null, null], [1, null, 66.7], [0, null, null]])]));
  assert.strictEqual(chip(html), null);
  assert.doesNotMatch(html, /se-chip/);
  assert.deepStrictEqual(vals(html), ["-", "~33%", "-", "~67%", "-"]);
});

test("T-3017: each side alone must reach the threshold, over both its buckets", async () => {
  const lean = async (b1, b2, a1, a2, min) => chip(await paint(body([cp([
    [b1, null, 20], [b2, null, 20], [0, null, null], [a1, null, 80], [a2, null, 80]])],
  { min_bucket_n: min })));
  assert.strictEqual(await lean(2, 2, 20, 20, 5), null);
  assert.strictEqual(await lean(20, 20, 2, 2, 5), null);
  assert.match(await lean(2, 3, 3, 2, 5), /^snowball-prone/);
  assert.strictEqual(await lean(3, 3, 3, 3, 9), null);
  assert.match(await lean(1, 0, 0, 1, 0), /^snowball-prone/);
  assert.strictEqual(await lean(0, 0, 9, 9, 0), null);
  assert.strictEqual(await lean(2, 2, 2, 2, "junk"), null);
});

test("T-3018: winning more from behind is said so", async () => {
  const at = async (behind, ahead) => chip(await paint(body([cp([
    [20, behind, behind], [20, behind, behind], [0, null, null],
    [20, ahead, ahead], [20, ahead, ahead]])])));
  assert.strictEqual(await at(70, 40),
    "comeback-prone, you win more of the games you trail than the games you lead");
  assert.match(await at(58, 50), /^comeback-prone, you win more of the games you trail/);
  for (const [b, a] of [[57, 50], [50, 50], [50, 58]]) {
    assert.match(await at(b, a), /^comeback-prone, .*nearly as often/);
  }
  assert.match(await at(50, 59), /^elastic/);
});

test("T-3019: a win rate outside 0..100 is not a win rate", async () => {
  const rows = FULL.map((r) => [...r]);
  rows[0] = [20, 250, 22.7];
  rows[1] = [20, -5, -5];
  rows[3] = [20, 100, 100];
  rows[4] = [20, 0, 0];
  const html = await paint(body([cp(rows)]));
  assert.deepStrictEqual(vals(html), ["~23%", "-", "50.0%", "100.0%", "0.0%"]);
  // The out-of-range smoothed value leaves the behind side at 22.7.
  const lean = FULL.map((r) => [...r]);
  lean[4] = [20, 80, 9000];
  lean[3] = [20, 30, 30];
  assert.match(chip(await paint(body([cp(lean)]))), /^comeback-prone/);
});

for (const ok of [undefined, null, 0, "true", 1]) {
  test(`T-3020: ok ${JSON.stringify(ok)} is a failed answer, not an empty corpus`, async () => {
    const p = await page(() => ({ ok }));
    try {
      const html = await p.render();
      assert.match(html, /Snowball stats unavailable\./);
      assert.doesNotMatch(html, /Not enough SR games/);
      p.now += 16_000;
      await p.render();
      assert.strictEqual(p.asked, 2);
    } finally { p.restore(); }
  });
}

test("T-3020: a real empty corpus still says so", async () => {
  assert.match(await paint(body([cp(FULL.map(() => [0, null, null]))])),
    /Not enough SR games tracked yet\./);
});

test("T-3021: an answer stamped in the future is asked again", async () => {
  const p = await page(() => body([cp(FULL)]));
  try {
    await p.render();
    p.now += 299_000;
    await p.render();
    assert.strictEqual(p.asked, 1, "a fresh answer is not asked again");
    p.now += 1_000;
    await p.render();
    assert.strictEqual(p.asked, 2, "an answer 5 minutes old is");
    p.now -= 3_600_000;
    const html = await p.render();
    assert.strictEqual(p.asked, 3, "so is one stamped an hour ahead");
    assert.match(html, /20\.0%/);
  } finally { p.restore(); }
});

for (const junk of ["constructor", "toString", "__proto__", { a: 1 }, { toString: 1 }, ["x"], true]) {
  test(`T-3022: label and key ${JSON.stringify(junk)} never paint code or object text`, async () => {
    const c = cp(FULL, { key: junk });
    c.buckets[2].label = junk;
    c.buckets[2].lo = "x";
    const html = await paint(body([c]));
    assert.strictEqual(vals(html).length, 5);
    assert.doesNotMatch(html, /native code|\[object|function|undefined/);
    const want = typeof junk === "string" ? junk : "";
    assert.ok(html.includes(`<div class="se-label">${want}</div>`), html);
    assert.ok(html.includes(`<div class="se-cp-title">${want}</div>`), html);
  });
}
