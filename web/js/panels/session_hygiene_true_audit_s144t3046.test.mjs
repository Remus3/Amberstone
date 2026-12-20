// web/js/panels/session_hygiene_true_audit_s144t3046.test.mjs
//
// s144 true-audit of the Session view SHOULD I QUEUE card
// (session_hygiene.js). Drives the exported render function with a stubbed
// page, fetch, clock and timers. Synthetic payloads only (RM-906).
//
// S144-T-3046: a body without ok: true was kept for 5 minutes as an answer
//   and read "Unknown: not enough games in any context bucket yet."
// S144-T-3047: an answer stamped in the future (the wall clock stepped back)
//   was not asked again until the clock caught up.
// S144-T-3048: a failed refresh replaced a recent good card with "Session
//   readiness unavailable." The card advises on queueing now, so it outlives
//   a failed refresh only while the answer is under 15 minutes old.
// S144-T-3049: with no games the caption claimed a "50.0% baseline" (the
//   core's smoothed rate over 0 games is 0.5, not a measured win rate).

import test from "node:test";
import assert from "node:assert";

function body(over) {
  return {
    ok: true, n: 120, overall_wr: 0.5157, min_games: 5,
    readiness: {
      score: 62, confidence: "HIGH", state: "green", flags: [],
      basis: "Based on 1 of 1 context factors with >= 5 games.",
      factors: [{ factor: "hour", n: 40, delta_pts: 12, contributed: true,
        note: "local hour 20" }],
    },
    wr_by_session_position: [{ position: 1, label: "1", wr: 0.6, games: 30 }],
    ...over,
  };
}

let seq = 0;

// A fresh module instance on a stubbed page. answer(n) gives request n's
// body, or null for a 503; timers are recorded and never fire.
async function withPage(answer, run, mock = false) {
  const mount = { innerHTML: "", hidden: true, attrs: {},
    setAttribute(k, v) { this.attrs[k] = String(v); },
    removeAttribute(k) { delete this.attrs[k]; } };
  const p = { mount, asks: 0, urls: [], now: 1_000_000_000, timers: [] };
  const names = ["document", "fetch", "setTimeout", "clearTimeout"];
  const saved = Object.fromEntries(names.map((k) => [k, globalThis[k]]));
  const savedNow = Date.now;
  globalThis.document = {
    body: { dataset: mock ? { uiMock: "1" } : {} },
    getElementById: (id) => (id === "session-hygiene-card" ? mount : null),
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
    const mod = await import(`./session_hygiene.js?audit=${seq}`);
    p.render = async () => {
      mod.renderSessionHygiene();
      for (let i = 0; i < 12; i += 1) await Promise.resolve();
      return mount.innerHTML;
    };
    return await run(p);
  } finally {
    Date.now = savedNow;
    Object.assign(globalThis, saved);
  }
}

const GOOD = /sh-score sh-good">62</;
const GONE = /Session readiness unavailable\./;

test("control: a full answer paints and is asked once in 5 minutes", () =>
  withPage(() => body(), async (p) => {
    assert.match(await p.render(), GOOD);
    assert.strictEqual(p.mount.hidden, false);
    assert.deepStrictEqual(p.urls, ["/api/session-hygiene"]);
    p.now += 299_999;
    await p.render();
    assert.strictEqual(p.asks, 1);
    p.now += 1;
    assert.match(await p.render(), GOOD);
    assert.strictEqual(p.asks, 2);
  }));

for (const ok of [undefined, null, 0, "true", 1]) {
  test(`T-3046: ok ${JSON.stringify(ok)} is a failed answer, not a thin corpus`, () =>
    withPage((n) => (n === 1 ? { ok } : body()), async (p) => {
      const html = await p.render();
      assert.match(html, GONE);
      assert.doesNotMatch(html, /not enough games/);
      p.now += 16_000;
      assert.match(await p.render(), GOOD);
      assert.strictEqual(p.asks, 2);
    }));
}

test("T-3046: the mock fixture's own block needs ok: true as well", async () => {
  await withPage(() => ({ session_hygiene: body() }), async (p) => {
    assert.match(await p.render(), GOOD);
    assert.deepStrictEqual(p.urls, ["/data/ui_mock/session.json"]);
  }, true);
  for (const bad of [{ ok: true }, { ok: true, session_hygiene: {} }]) {
    await withPage(() => bad, async (p) => {
      assert.match(await p.render(), GONE);
    }, true);
  }
});

test("T-3047: an answer stamped in the future is asked again", () =>
  withPage(() => body(), async (p) => {
    await p.render();
    await p.render();
    assert.strictEqual(p.asks, 1, "an answer stamped now is fresh");
    p.now -= 3_600_000;
    assert.match(await p.render(), GOOD);
    assert.strictEqual(p.asks, 2, "one stamped an hour ahead is asked again");
  }));

for (const [what, bad] of [["a 503", null], ["ok: false", { ok: false }],
  ["a body without ok", {}]]) {
  test(`T-3048: ${what} on a refresh leaves the recent card up, and is retried`, () =>
    withPage((n) => (n === 2 ? bad : body({ n: 100 + n })), async (p) => {
      await p.render();
      p.now += 300_000;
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

test("T-3048: a readiness read of 15 minutes or more is not left up", async () => {
  for (const [age, want] of [[899_999, GOOD], [900_000, GONE], [7_200_000, GONE],
    [-3_600_000, GONE]]) {
    await withPage((n) => (n === 1 ? body() : null), async (p) => {
      await p.render();
      p.now += age;
      assert.match(await p.render(), want, `age ${age}`);
      assert.strictEqual(p.asks, 2);
    });
  }
});

test("T-3048: the same answer repaints after the card degraded", () =>
  withPage((n) => (n === 2 ? null : body()), async (p) => {
    await p.render();
    p.now += 900_000;
    assert.match(await p.render(), GONE);
    p.now += 16_000;
    assert.match(await p.render(), GOOD);
  }));

test("T-3048: with no good card the failure still says unavailable", () =>
  withPage(() => null, async (p) => {
    assert.match(await p.render(), GONE);
    assert.strictEqual(p.mount.hidden, false);
  }));

test("T-3049: no games means no baseline percent in the caption", async () => {
  const paint = (over) => withPage(() => body(over), (p) => p.render());
  const none = await paint({ n: 0, overall_wr: 0.5 });
  assert.match(none, /off your baseline over your own games \(n=0\)/);
  assert.doesNotMatch(none, /50\.0%/);
  assert.match(await paint({ n: 1, overall_wr: 0.6667 }),
    /off your 66\.7% baseline over your own games \(n=1\)/);
  assert.match(await paint({ n: null }),
    /off your 51\.6% baseline over your own games -/);
});
