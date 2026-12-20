// web/js/panels/playstyle_labels_true_audit_s144t3051.test.mjs
//
// s144 true-audit of the Session view PLAYSTYLE card (playstyle_labels.js).
// Drives the exported render function with a stubbed page, fetch, clock and
// timers. Synthetic payloads only (RM-906).
//
// S144-T-3051: a body without ok: true was kept for 5 minutes as an answer
//   and read "No champion stands out from your own norm yet".
// S144-T-3052: an answer stamped in the future (the wall clock stepped back)
//   was not asked again until the clock caught up.
// S144-T-3053: a failed refresh replaced a good card with "Playstyle labels
//   unavailable." The card is a long-run fingerprint, so it stays up.
// S144-T-3054: a negative average painted as "your norm: -3.0/...".

import test from "node:test";
import assert from "node:assert";

import { __test } from "./playstyle_labels.js";

const BASE = { kills: 10.7, deaths: 9.7, assists: 18.4, kp: 61, kda_ratio: 3.41 };

function body(over) {
  return {
    ok: true, n: 120, baseline: BASE,
    champions: [{ champion_id: 18, champion_name: "Tristana", games: 51,
      wr: 0.5948, labels: [{ tag: "kill-focused", verdict: "more kills" }] }],
    ...over,
  };
}

let seq = 0;

// A fresh module instance on a stubbed page. answer(n) gives request n's
// body, or null for a 503; timers are recorded and never fire.
async function withPage(answer, run) {
  const mount = { innerHTML: "", hidden: true };
  const p = { mount, asks: 0, urls: [], now: 1_000_000_000, timers: [] };
  const names = ["document", "fetch", "setTimeout", "clearTimeout"];
  const saved = Object.fromEntries(names.map((k) => [k, globalThis[k]]));
  const savedNow = Date.now;
  globalThis.document = {
    getElementById: (id) => (id === "playstyle-labels-card" ? mount : null),
  };
  globalThis.fetch = (url) => {
    p.asks += 1;
    p.urls.push(url);
    const j = answer(p.asks);
    return Promise.resolve({ ok: j !== null, json: () => Promise.resolve(j) });
  };
  globalThis.setTimeout = (fn, ms) => p.timers.push({ fn, ms });
  globalThis.clearTimeout = (id) => { if (id) p.timers[id - 1] = null; };
  Date.now = () => p.now;
  try {
    seq += 1;
    const mod = await import(`./playstyle_labels.js?audit=${seq}`);
    p.render = async () => {
      mod.renderPlaystyleLabels();
      for (let i = 0; i < 12; i += 1) await Promise.resolve();
      return mount.innerHTML;
    };
    return await run(p);
  } finally {
    Date.now = savedNow;
    Object.assign(globalThis, saved);
  }
}

const GOOD = /pl-champ">Tristana</;
const GONE = /Playstyle labels unavailable\./;

test("control: a full answer paints and is asked once in 5 minutes", () =>
  withPage(() => body(), async (p) => {
    assert.match(await p.render(), GOOD);
    assert.strictEqual(p.mount.hidden, false);
    assert.deepStrictEqual(p.urls, ["/api/playstyle-labels"]);
    p.now += 299_999;
    await p.render();
    assert.strictEqual(p.asks, 1);
    p.now += 1;
    assert.match(await p.render(), GOOD);
    assert.strictEqual(p.asks, 2);
  }));

for (const ok of [undefined, null, 0, "true", 1]) {
  test(`T-3051: ok ${JSON.stringify(ok)} is a failed answer, not a thin corpus`, () =>
    withPage((n) => (n === 1 ? { ok } : body()), async (p) => {
      const html = await p.render();
      assert.match(html, GONE);
      assert.doesNotMatch(html, /stands out/);
      p.now += 16_000;
      assert.match(await p.render(), GOOD);
      assert.strictEqual(p.asks, 2);
    }));
}

test("T-3051: an ok: true answer with no champion is an answer", () =>
  withPage(() => body({ n: 0, champions: [] }), async (p) => {
    assert.match(await p.render(), /No champion stands out/);
    await p.render();
    assert.strictEqual(p.asks, 1);
  }));

test("T-3052: an answer stamped in the future is asked again", () =>
  withPage((n) => body({ n: 100 + n }), async (p) => {
    await p.render();
    await p.render();
    assert.strictEqual(p.asks, 1, "an answer stamped now is fresh");
    p.now -= 3_600_000;
    assert.match(await p.render(), /\(n=102\)/);
    assert.strictEqual(p.asks, 2, "one stamped an hour ahead is asked again");
  }));

for (const [what, bad] of [["a 503", null], ["ok: false", { ok: false }],
  ["a body without ok", {}]]) {
  test(`T-3053: ${what} on a refresh leaves the good card up, and is retried`, () =>
    withPage((n) => (n === 2 ? bad : body({ n: 100 + n })), async (p) => {
      await p.render();
      p.now += 7_200_000;
      const html = await p.render();
      assert.strictEqual(p.asks, 2);
      assert.match(html, GOOD);
      assert.doesNotMatch(html, GONE);
      assert.ok(p.timers.some((t) => t && t.ms === 15_100), "a retry is booked");
      p.now += 16_000;
      assert.match(await p.render(), /\(n=103\)/);
      assert.strictEqual(p.asks, 3);
    }));
}

test("T-3053: with no good card the failure still says unavailable", () =>
  withPage((n) => (n === 1 ? null : body()), async (p) => {
    assert.match(await p.render(), GONE);
    assert.strictEqual(p.mount.hidden, false);
    p.now += 16_000;
    assert.match(await p.render(), GOOD);
  }));

test("T-3054: a negative average shows no norm chip; zero is an average", () => {
  for (const k of ["kills", "deaths", "assists", "kda_ratio"]) {
    const bad = __test.playstyleLabelsHtml(
      body({ baseline: { ...BASE, [k]: -3 } }));
    assert.match(bad, GOOD);
    assert.doesNotMatch(bad, /your norm:/, k);
    assert.match(__test.playstyleLabelsHtml(
      body({ baseline: { ...BASE, [k]: 0 } })), /your norm:/, k);
  }
});
