// web/js/panels/champ_benchmarks_true_audit_s144t3031.test.mjs
//
// s144 true-audit of the Build Insights Benchmarks tab (champ_benchmarks.js).
// Drives the exported render function with a stubbed page, fetch, clock and
// timers. Synthetic payloads only (RM-906).
//
// S144-T-3031: a body without ok: true was kept for 5 minutes as an answer
//   and read "No SR benchmark data yet."
// S144-T-3032: an answer stamped in the future (the wall clock stepped back)
//   was not asked again until the clock caught up.
// S144-T-3033: an answer naming another mode was painted and kept for 5
//   minutes as the mode on screen ("Your own per-champion SR baselines" over
//   another mode's rows), over a good table too.
// S144-T-3034: a stat no game can hold was painted: a negative CS, gold or
//   level, a kill participation over 100, a spread that runs backwards.

import test from "node:test";
import assert from "node:assert";

const KEYS = ["cs_at_10", "gold_at_10", "gold_at_15", "kill_participation_pct",
  "level_at_10"];

function body(cells, over) {
  const stats = {};
  for (const k of KEYS) stats[k] = { p25: 10, p50: 20, p75: 30, avg: 20, n: 9 };
  for (const [k, v] of Object.entries(cells || {})) Object.assign(stats[k], v);
  return { ok: true, mode: "sr", n: 1, min_games: 3, metrics: KEYS,
    rows: [{ champion: "Ahri", games: 9, stats }], ...over };
}

let seq = 0;

// A fresh module instance on a stubbed page. answer(n, url) gives request n's
// body; timers never fire, so no back-off outlives a test.
async function withPage(answer, run) {
  const bar = { on: {}, addEventListener(kind, fn) { this.on[kind] = fn; } };
  const mount = {
    innerHTML: "",
    get firstChild() { return this.innerHTML || null; },
    contains: () => false,
    addEventListener: () => {},
    // Each swap rebuilds the bar, so it is wired afresh.
    querySelector: (s) => {
      if (s !== ".cb-modes") return null;
      bar._wired = false;
      return bar;
    },
  };
  const p = { mount, urls: [], now: 1_000_000_000 };
  const names = ["document", "fetch", "setTimeout", "clearTimeout"];
  const saved = Object.fromEntries(names.map((k) => [k, globalThis[k]]));
  const savedNow = Date.now;
  globalThis.document = {
    getElementById: (id) => (id === "bi-bench-mount" ? mount : null),
    addEventListener: () => {}, dispatchEvent: () => {},
  };
  globalThis.fetch = (url) => {
    if (!String(url).includes("/api/champ-benchmarks")) return Promise.reject(new Error("offline"));
    p.urls.push(String(url));
    const j = answer(p.urls.length, String(url));
    return Promise.resolve({ ok: true, json: () => Promise.resolve(j) });
  };
  globalThis.setTimeout = () => 0;
  globalThis.clearTimeout = () => {};
  Date.now = () => p.now;
  try {
    seq += 1;
    const mod = await import(`./champ_benchmarks.js?audit=${seq}`);
    p.settle = async () => {
      for (let i = 0; i < 12; i += 1) await Promise.resolve();
      return mount.innerHTML;
    };
    p.render = () => { mod.renderChampBenchmarks(); return p.settle(); };
    p.press = (mode) => {
      const btn = { getAttribute: () => mode };
      bar.on.click({ target: { closest: () => btn } });
    };
    return await run(p);
  } finally {
    Date.now = savedNow;
    Object.assign(globalThis, saved);
  }
}

const paint = (payload) => withPage(() => payload, (p) => p.render());

// [median, spread words or the tooltip] per stat cell, in column order.
function cells(html) {
  return [...html.matchAll(/<td class="cb-stat[^"]*"(?: title="([^"]*)")?>(.*?)<\/td>/g)]
    .map((m) => {
      const p50 = (m[2].match(/class="cb-p50">([^<]*)</) || [])[1];
      if (p50 === undefined) return "not available";
      const s = (m[2].match(/spread ([^<]*)</) || [])[1];
      return s ? `${p50} (${s})` : `${p50} ${m[1]}`;
    });
}

test("control: a full answer paints its five cells", async () => {
  assert.deepStrictEqual(cells(await paint(body())), Array(5).fill("20 (10 to 30)"));
});

for (const ok of [undefined, null, 0, "true", 1]) {
  test(`T-3031: ok ${JSON.stringify(ok)} is a failed answer, not an empty corpus`, () =>
    withPage((n) => (n === 1 ? { ok } : body()), async (p) => {
      const html = await p.render();
      assert.match(html, /Benchmark stats unavailable\./);
      assert.doesNotMatch(html, /benchmark data yet/);
      p.now += 16_000;
      assert.strictEqual(cells(await p.render()).length, 5);
      assert.strictEqual(p.urls.length, 2);
    }));
}

test("T-3031: a real empty corpus still says so", async () => {
  assert.match(await paint(body({}, { n: 0, rows: [] })), /No SR benchmark data yet\./);
});

test("T-3032: an answer stamped in the future is asked again", () =>
  withPage(() => body(), async (p) => {
    await p.render();
    p.now += 299_000;
    await p.render();
    assert.strictEqual(p.urls.length, 1, "a fresh answer is not asked again");
    p.now += 1_000;
    await p.render();
    assert.strictEqual(p.urls.length, 2, "an answer 5 minutes old is");
    await p.render();
    assert.strictEqual(p.urls.length, 2, "an answer stamped now is fresh");
    p.now -= 3_600_000;
    const html = await p.render();
    assert.strictEqual(p.urls.length, 3, "one stamped an hour ahead is asked again");
    assert.strictEqual(cells(html).length, 5);
  }));

for (const mode of ["aram", "SR", null, 7]) {
  test(`T-3033: an answer for mode ${JSON.stringify(mode)} is asked again, not kept`, () =>
    withPage((n) => body({}, n === 1 ? { mode } : {}), async (p) => {
      assert.match(await p.render(), /Benchmark stats unavailable\./);
      p.now += 16_000;
      assert.strictEqual(cells(await p.render()).length, 5);
      assert.strictEqual(p.urls.length, 2);
    }));
}

test("T-3033: a wrong answer never replaces a good table", () =>
  withPage((n) => (n === 1 ? body() : body({ cs_at_10: { p50: 29 } }, { mode: "aram" })),
    async (p) => {
      await p.render();
      p.now += 300_000;
      const html = await p.render();
      assert.strictEqual(p.urls.length, 2);
      assert.strictEqual(cells(html)[0], "20 (10 to 30)");
      assert.doesNotMatch(html, /unavailable/);
    }));

test("T-3033: each answer is judged by its own request, not by the tab on screen", () =>
  withPage((_n, url) => (url.includes("mode=aram")
    ? body({ cs_at_10: { p50: 25 } }, { mode: "aram" }) : body()), async (p) => {
    // SR's answer lands after ARAM is already the mode on screen.
    const first = p.render();
    p.press("aram");
    await first;
    assert.match(p.mount.innerHTML, /per-champion ARAM baselines/);
    assert.strictEqual(cells(p.mount.innerHTML)[0], "25 (10 to 30)");
    p.press("sr");
    assert.strictEqual(cells(await p.settle())[0], "20 (10 to 30)");
    assert.strictEqual(p.urls.length, 2, "SR's answer was kept");
  }));

test("T-3033: an answer that names no mode is taken as is", async () => {
  const old = body();
  delete old.mode;
  assert.strictEqual(cells(await paint(old)).length, 5);
});

test("T-3034: a median no game can hold is not available", async () => {
  const neg = Object.fromEntries(KEYS.map((k) => [k, { p50: -1 }]));
  assert.deepStrictEqual(cells(await paint(body(neg))), Array(5).fill("not available"));
  const high = Object.fromEntries(KEYS.map((k) => [k, { p50: 100.1, p75: 200 }]));
  const got = cells(await paint(body(high)));
  // Kill participation is a percent; CS, gold and level have no such ceiling.
  assert.deepStrictEqual(got, ["100.1 (10 to 200)", "100 (10 to 200)",
    "100 (10 to 200)", "not available", "100.1 (10 to 200)"]);
});

test("T-3034: the ends of the range are real values", async () => {
  const got = cells(await paint(body({
    cs_at_10: { p25: 0, p50: 0, p75: 0 },
    kill_participation_pct: { p25: 0, p50: 100, p75: 100 },
  })));
  assert.strictEqual(got[0], "0 (0 to 0)");
  assert.strictEqual(got[3], "100 (0 to 100)");
});

test("T-3034: a bound no game can hold, or a backwards spread, is no spread", async () => {
  const got = cells(await paint(body({
    cs_at_10: { p25: -5 },
    gold_at_10: { p25: 30, p75: 10 },
    kill_participation_pct: { p75: 130 },
  })));
  assert.deepStrictEqual(got, ["20 spread not available, n=9",
    "20 spread not available, n=9", "20 (10 to 30)",
    "20 spread not available, n=9", "20 (10 to 30)"]);
});
