// web/js/panels/duration_winrate_true_audit_s144t3024.test.mjs
//
// s144 true-audit of the Build Insights Game Length tab
// (duration_winrate.js). Drives the exported render function with a stubbed
// page, fetch, clock and timers. Synthetic payloads only (RM-906).
//
// S144-T-3024: a win rate outside 0..100 was painted ("250.0%") and leaned
//   the tendency chip.
// S144-T-3025: a body without ok: true was kept for 5 minutes as an answer
//   and read "Not enough ARAM games tracked yet."
// S144-T-3026: an answer stamped in the future (the wall clock stepped back)
//   was not asked again until the clock caught up.
// S144-T-3027: an answer naming another mode or champion was kept for 5
//   minutes: the tab read "unavailable" with no retry, over a good chart too.
// S144-T-3028: a bucket label that is not text painted "[object Object]", or
//   threw out of the render.
// S144-T-3029: the champion box kept text that is not the filter in force:
//   an unknown name stayed over the old chart, and ALL did not clear it.

import test from "node:test";
import assert from "node:assert";

const BOUNDS = [["<15m", 0, 900], ["15-20m", 900, 1200], ["20-25m", 1200, 1500],
  ["25-30m", 1500, 1800], ["30-35m", 1800, 2100], ["35m+", 2100, null]];
const RISING = [40, 42, 50, 50, 58, 60];

function body(rates, over) {
  return {
    ok: true, mode: "aram", champion: null, n: rates.length * 20, min_bucket_n: 5,
    buckets: rates.map((winrate, i) => ({
      label: BOUNDS[i][0], lo_s: BOUNDS[i][1], hi_s: BOUNDS[i][2],
      wins: 0, games: 20, winrate,
    })),
    ...over,
  };
}

function control() {
  return {
    on: {}, value: "",
    addEventListener(kind, fn) { this.on[kind] = fn; },
  };
}

let seq = 0;

// A fresh module instance on a stubbed page. answer(n, url) gives request n's
// body; timers never fire, so no back-off outlives a test. The mount has no
// head to keep, so every repaint is a whole swap.
async function page(answer) {
  const input = control();
  const clear = control();
  const bar = control();
  const mount = {
    innerHTML: "",
    get firstChild() { return this.innerHTML || null; },
    contains: () => false,
    querySelector: (s) => ({ ".dw-modes": bar, ".dw-champ-input": input,
      "[data-dw-champ-clear]": clear }[s] || null),
  };
  const p = { mount, input, clear, bar, urls: [], now: 1_000_000_000 };
  const names = ["document", "fetch", "setTimeout", "clearTimeout"];
  const saved = Object.fromEntries(names.map((k) => [k, globalThis[k]]));
  const savedNow = Date.now;
  p.restore = () => { Date.now = savedNow; Object.assign(globalThis, saved); };
  globalThis.document = {
    getElementById: (id) => (id === "bi-duration-mount" ? mount : null),
    addEventListener: () => {}, dispatchEvent: () => {},
  };
  globalThis.fetch = (url) => {
    if (!String(url).includes("/api/duration-winrate")) return Promise.reject(new Error("offline"));
    p.urls.push(String(url));
    const j = answer(p.urls.length, String(url));
    return Promise.resolve({ ok: true, json: () => Promise.resolve(j) });
  };
  globalThis.setTimeout = () => 0;
  globalThis.clearTimeout = () => {};
  Date.now = () => p.now;
  const { CHAMPS } = await import("../lib/items_index.js");
  p.CHAMPS = CHAMPS;
  CHAMPS.byId = { 103: "Ahri", 62: "MonkeyKing" };
  CHAMPS.byName = { ahri: "Ahri", monkeyking: "MonkeyKing" };
  CHAMPS.nameById = { Ahri: "Ahri", MonkeyKing: "Wukong" };
  seq += 1;
  const mod = await import(`./duration_winrate.js?audit=${seq}`);
  p.settle = async () => {
    for (let i = 0; i < 12; i += 1) await Promise.resolve();
    return mount.innerHTML;
  };
  p.render = () => { mod.renderDurationWinrate(); return p.settle(); };
  p.type = (text) => { input.value = text; input.on.change(); return p.settle(); };
  return p;
}

async function withPage(answer, run) {
  const p = await page(answer);
  try { return await run(p); } finally { p.restore(); }
}

const paint = (payload) => withPage(() => payload, (p) => p.render());
const chip = (html) => (html.match(/Game length tendency: ([a-z-]+),/) || [])[1] || null;
const vals = (html) => [...html.matchAll(/class="dw-val [^"]*"><span aria-hidden="true">([^<]*)</g)]
  .map((m) => m[1]);

test("control: a full answer paints its rows and its chip", async () => {
  const html = await paint(body(RISING));
  assert.deepStrictEqual(vals(html), ["40.0%", "42.0%", "50.0%", "50.0%", "58.0%", "60.0%"]);
  assert.strictEqual(chip(html), "late-leaning");
});

test("T-3024: a win rate outside 0..100 is not a win rate", async () => {
  const html = await paint(body([250, -5, 0, 100, 50, 100.1]));
  assert.deepStrictEqual(vals(html), ["-", "-", "0.0%", "100.0%", "50.0%", "-"]);
  assert.match(html, /not available, 20 games/);
});

test("T-3024: nor does it lean the chip", async () => {
  // Without the 9000 the readable rows are level: 50 50 | 50 50.
  assert.strictEqual(chip(await paint(body([50, 50, 50, 50, 9000]))), "flat");
});

for (const ok of [undefined, null, 0, "true", 1]) {
  test(`T-3025: ok ${JSON.stringify(ok)} is a failed answer, not an empty corpus`, () =>
    withPage(() => ({ ok }), async (p) => {
      const html = await p.render();
      assert.match(html, /Game-length stats unavailable\./);
      assert.doesNotMatch(html, /Not enough/);
      p.now += 16_000;
      await p.render();
      assert.strictEqual(p.urls.length, 2);
    }));
}

test("T-3025: a real empty corpus still says so", async () => {
  assert.match(await paint(body([null, null], { n: 0 })),
    /Not enough ARAM games tracked yet\./);
});

test("T-3026: an answer stamped in the future is asked again", () =>
  withPage(() => body(RISING), async (p) => {
    await p.render();
    p.now += 299_000;
    await p.render();
    assert.strictEqual(p.urls.length, 1, "a fresh answer is not asked again");
    p.now += 1_000;
    await p.render();
    assert.strictEqual(p.urls.length, 2, "an answer 5 minutes old is");
    p.now -= 3_600_000;
    const html = await p.render();
    assert.strictEqual(p.urls.length, 3, "so is one stamped an hour ahead");
    assert.match(html, /40\.0%/);
  }));

for (const over of [{ mode: "sr" }, { champion: 103 }, { champion: "x" }]) {
  test(`T-3027: an answer for ${JSON.stringify(over)} is asked again, not kept`, () =>
    withPage((n) => body(RISING, n === 1 ? over : {}), async (p) => {
      assert.match(await p.render(), /Game-length stats unavailable\./);
      p.now += 16_000;
      assert.match(await p.render(), /40\.0%/);
      assert.strictEqual(p.urls.length, 2);
    }));
}

test("T-3027: a wrong answer never replaces a good chart", () =>
  withPage((n) => (n === 1 ? body(RISING) : body([9, 9], { mode: "sr" })), async (p) => {
    await p.render();
    p.now += 300_000;
    const html = await p.render();
    assert.strictEqual(p.urls.length, 2);
    assert.match(html, /40\.0%/);
    assert.doesNotMatch(html, /unavailable/);
  }));

test("T-3027: each answer is judged by its own request, not by the tab on screen", () =>
  withPage((n, url) => (url.includes("champion=103")
    ? body([70, 70], { champion: 103 }) : body(RISING)), async (p) => {
    // ALL's answer lands after Ahri is already the filter in force.
    const first = p.render();
    await p.type("ahri");
    await first;
    assert.match(p.mount.innerHTML, /your own Ahri ARAM games/);
    p.clear.on.click();
    assert.match(await p.settle(), /40\.0%/);
    assert.strictEqual(p.urls.length, 2, "ALL's answer was kept");
  }));

test("T-3027: an answer that names no mode or champion is taken as is", async () => {
  const old = body(RISING);
  delete old.mode;
  delete old.champion;
  assert.match(await paint(old), /40\.0%/);
});

for (const label of [{ a: 1 }, { toString: 1 }, ["x"], true, 7, null]) {
  test(`T-3028: label ${JSON.stringify(label)} never paints object text`, async () => {
    const b = body(RISING);
    b.buckets[2].label = label;
    b.buckets[2].lo_s = "x";
    const html = await paint(b);
    assert.strictEqual(vals(html).length, 6);
    assert.ok(html.includes('<div class="dw-label"></div>'), html);
  });
}

const byChamp = (_n, url) => body(RISING,
  { champion: Number((url.match(/champion=(\d+)/) || [])[1]) || null });

test("T-3029: ALL clears a name that matched nothing", () =>
  withPage(byChamp, async (p) => {
    await p.render();
    p.input.value = "Notachampion";
    p.clear.on.click();
    assert.strictEqual(p.input.value, "");
    assert.strictEqual(p.urls.length, 1);
  }));

test("T-3029: an unknown name gives way to the filter in force", () =>
  withPage(byChamp, async (p) => {
    await p.render();
    await p.type("Notachampion");
    assert.strictEqual(p.input.value, "");
    await p.type("ahri");
    const asked = p.urls.length;
    await p.type("Notachampion");
    assert.strictEqual(p.input.value, "Ahri");
    assert.strictEqual(p.urls.length, asked);
    await p.type("AHRI");
    assert.strictEqual(p.input.value, "Ahri");
    // The box shows the name a person reads, never the DDragon id.
    await p.type("monkeyking");
    await p.type("Notachampion");
    assert.strictEqual(p.input.value, "Wukong");
  }));

test("T-3029: a name typed before the champion index lands is kept", () =>
  withPage(byChamp, async (p) => {
    await p.render();
    p.CHAMPS.byId = {};
    p.CHAMPS.byName = {};
    await p.type("Ahri");
    assert.strictEqual(p.input.value, "Ahri");
  }));
