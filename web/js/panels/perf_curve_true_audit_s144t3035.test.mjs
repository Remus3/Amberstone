// web/js/panels/perf_curve_true_audit_s144t3035.test.mjs
//
// s144 true-audit of the Build Insights Game Flow tab (perf_curve.js).
// Drives the exported render function with a stubbed page, fetch, clock and
// timers. Synthetic payloads only (RM-906).
//
// S144-T-3035: a body without ok: true was kept for 5 minutes as an answer
//   and read "Not enough ARAM games with timeline data tracked yet."
// S144-T-3036: an answer stamped in the future (the wall clock stepped back)
//   was not asked again until the clock caught up.
// S144-T-3037: an answer naming another mode or metric was painted and kept
//   for 5 minutes under the caption of the pair on screen (a CS curve read as
//   gold), over a good curve too.
// S144-T-3038: a minute sent twice was drawn and read out twice, so a line
//   doubled back on itself.

import test from "node:test";
import assert from "node:assert";

// Four minutes ending at 5; top is the win line's last value.
function body(over, top = 2000) {
  return { ok: true, mode: "aram", metric: "gold", champion: null,
    n_games: 40, min_games_n: 5,
    minutes: [0, 1, 2, 5].map((minute) => ({
      minute, win_avg: (top * minute) / 5, win_n: 20,
      loss_avg: (top * minute) / 10, loss_n: 20 })),
    ...over };
}

let seq = 0;

// A fresh module instance on a stubbed page. answer(n, url) gives request n's
// body; timers never fire, so no back-off outlives a test.
async function withPage(answer, run) {
  const ctl = { on: {}, querySelector: () => null,
    addEventListener(kind, fn) { this.on[kind] = fn; } };
  const mount = {
    innerHTML: "",
    get firstChild() { return this.innerHTML || null; },
    contains: () => false,
    // Each swap rebuilds the controls, so they are wired afresh.
    querySelector: (s) => {
      if (s !== ".pf-controls") return null;
      ctl._wired = false;
      return ctl;
    },
  };
  const p = { mount, urls: [], now: 1_000_000_000 };
  const names = ["document", "fetch", "setTimeout", "clearTimeout"];
  const saved = Object.fromEntries(names.map((k) => [k, globalThis[k]]));
  const savedNow = Date.now;
  globalThis.document = {
    getElementById: (id) => (id === "bi-flow-mount" ? mount : null),
  };
  globalThis.fetch = (url) => {
    p.urls.push(String(url));
    const j = answer(p.urls.length, String(url));
    return Promise.resolve({ ok: true, json: () => Promise.resolve(j) });
  };
  globalThis.setTimeout = () => 0;
  globalThis.clearTimeout = () => {};
  Date.now = () => p.now;
  try {
    seq += 1;
    const mod = await import(`./perf_curve.js?audit=${seq}`);
    p.settle = async () => {
      for (let i = 0; i < 12; i += 1) await Promise.resolve();
      return mount.innerHTML;
    };
    p.render = () => { mod.renderPerfCurve(); return p.settle(); };
    p.press = (kind, value) => {
      const btn = { getAttribute: () => value };
      ctl.on.click({ target: {
        closest: (s) => (s === `.pf-${kind}-btn` ? btn : null) } });
    };
    return await run(p);
  } finally {
    Date.now = savedNow;
    Object.assign(globalThis, saved);
  }
}

const paint = (payload) => withPage(() => payload, (p) => p.render());
const items = (html) => [...html.matchAll(/<li>([^<]*)<\/li>/g)].map((m) => m[1]);
const points = (html, side) =>
  ((html.match(new RegExp(`pf-line-${side}" points="([^"]*)"`)) || [])[1] || "")
    .split(" ").filter(Boolean);

const GOOD = ["5 minutes: wins 2,000 gold, losses 1,000 gold"];

test("control: a full answer draws both lines", async () => {
  const html = await paint(body());
  assert.deepStrictEqual(items(html), GOOD);
  assert.strictEqual(points(html, "win").length, 4);
  assert.strictEqual(points(html, "loss").length, 4);
});

for (const ok of [undefined, null, 0, "true", 1]) {
  test(`T-3035: ok ${JSON.stringify(ok)} is a failed answer, not an empty corpus`, () =>
    withPage((n) => (n === 1 ? { ok } : body()), async (p) => {
      const html = await p.render();
      assert.match(html, /Game-flow stats unavailable\./);
      assert.doesNotMatch(html, /Not enough/);
      p.now += 16_000;
      assert.deepStrictEqual(items(await p.render()), GOOD);
      assert.strictEqual(p.urls.length, 2);
    }));
}

test("T-3035: a real empty corpus still says so", async () => {
  assert.match(await paint(body({ n_games: 0, minutes: [] })),
    /Not enough ARAM games with timeline data tracked yet\./);
});

test("T-3036: an answer stamped in the future is asked again", () =>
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
    assert.deepStrictEqual(items(html), GOOD);
  }));

for (const wrong of [{ mode: "sr" }, { mode: "ARAM" }, { mode: null },
  { metric: "cs" }, { metric: "GOLD" }, { metric: 7 }]) {
  test(`T-3037: an answer for ${JSON.stringify(wrong)} is asked again, not kept`, () =>
    withPage((n) => body(n === 1 ? wrong : {}), async (p) => {
      assert.match(await p.render(), /Game-flow stats unavailable\./);
      p.now += 16_000;
      assert.deepStrictEqual(items(await p.render()), GOOD);
      assert.strictEqual(p.urls.length, 2);
    }));
}

test("T-3037: a wrong answer never replaces a good curve", () =>
  withPage((n) => (n === 1 ? body() : body({ metric: "cs" }, 90)), async (p) => {
    await p.render();
    p.now += 300_000;
    const html = await p.render();
    assert.strictEqual(p.urls.length, 2);
    assert.deepStrictEqual(items(html), GOOD);
    assert.doesNotMatch(html, /unavailable/);
  }));

for (const [kind, left, other] of [["mode", "aram", "sr"], ["metric", "gold", "cs"]]) {
  test(`T-3037: an answer is judged by its own ${kind}, not by the one on screen`, () =>
    withPage((_n, url) => (url.includes(`${kind}=${other}`)
      ? body({ [kind]: other }, 3000) : body()), async (p) => {
      // The first answer lands after the other button is already pressed.
      const first = p.render();
      p.press(kind, other);
      await first;
      assert.match(items(p.mount.innerHTML)[0], /^5 minutes: wins 3,000 /);
      p.press(kind, left);
      assert.deepStrictEqual(items(await p.settle()), GOOD);
      assert.strictEqual(p.urls.length, 2, "the left pair's answer was kept");
    }));
}

test("T-3037: an answer that names no mode or metric is taken as is", async () => {
  for (const k of ["mode", "metric"]) {
    const old = body();
    delete old[k];
    assert.deepStrictEqual(items(await paint(old)), GOOD, k);
  }
});

test("T-3038: a minute sent twice is drawn and read once, the first row kept", async () => {
  const twice = body();
  twice.minutes[2].minute = "2";
  twice.minutes.push({ minute: 5, win_avg: 10, loss_avg: 10 },
    { minute: 2, win_avg: 1900, loss_avg: 1900 },
    { minute: "1", win_avg: 1900, loss_avg: 1900 });
  const html = await paint(twice);
  assert.deepStrictEqual(items(html), GOOD);
  assert.strictEqual(html, await paint(body()));
});

test("T-3038: one minute sent twice is still one minute, too few to draw", async () => {
  const row = { minute: 3, win_avg: 900, loss_avg: 800 };
  assert.match(await paint(body({ minutes: [row, { ...row }] })), /Not enough ARAM/);
});
