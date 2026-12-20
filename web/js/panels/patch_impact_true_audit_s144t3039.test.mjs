// web/js/panels/patch_impact_true_audit_s144t3039.test.mjs
//
// s144 true-audit of the Session view PATCH card (patch_impact.js). Drives
// the exported render function with a stubbed page, fetch, clock and timers.
// Synthetic payloads only (RM-906).
//
// S144-T-3039: a body without ok: true was kept for 5 minutes as an answer
//   and read "No played champion has enough games yet".
// S144-T-3040: an answer stamped in the future (the wall clock stepped back)
//   was not asked again until the clock caught up.
// S144-T-3041: a failed refresh replaced a good card with "Patch impact
//   unavailable."
// S144-T-3042: an answer that states why it has nothing (the diff failed, no
//   readable history) was kept for 5 minutes, replaced a good card, and was
//   worded as too few games.
// S144-T-3043: a win rate outside 0..100 was painted and spoken.

import test from "node:test";
import assert from "node:assert";

const CHAMP = {
  champion_id: 222, champion: "Jinx", name: "Jinx", games: 81, wins: 53,
  winrate: 65.1, play_share: 4.0, change_count: 1,
  champion_changes: [{ field: "stats.attackdamage", old: 59, new: 57 }],
  ability_changes: [], build_changes: [], item_changes: [],
};

function body(over) {
  return { ok: true, mode: "aram", old_patch: "16.13.1", new_patch: "16.14.1",
    n_matches: 2044, changed_items: 8, reason: null, champions: [CHAMP],
    ...over };
}

const FAILED = "patch diff failed - see logs";
const reasoned = (over) => body({ n_matches: 0, changed_items: 0,
  champions: [], reason: FAILED, ...over });

let seq = 0;

// A fresh module instance on a stubbed page. answer(n) gives request n's
// body, or null for a 503; timers are recorded and never fire.
async function withPage(answer, run) {
  const mount = { innerHTML: "", hidden: true };
  const p = { mount, asks: 0, now: 1_000_000_000, timers: [] };
  const names = ["document", "fetch", "setTimeout", "clearTimeout"];
  const saved = Object.fromEntries(names.map((k) => [k, globalThis[k]]));
  const savedNow = Date.now;
  globalThis.document = {
    getElementById: (id) => (id === "patch-impact-card" ? mount : null),
  };
  globalThis.fetch = () => {
    p.asks += 1;
    const j = answer(p.asks);
    return Promise.resolve({ ok: j !== null, json: () => Promise.resolve(j) });
  };
  globalThis.setTimeout = (fn, ms) => p.timers.push({ fn, ms });
  globalThis.clearTimeout = (id) => { if (id) p.timers[id - 1] = null; };
  Date.now = () => p.now;
  try {
    seq += 1;
    const mod = await import(`./patch_impact.js?audit=${seq}`);
    p.render = async () => {
      mod.renderPatchImpact();
      for (let i = 0; i < 12; i += 1) await Promise.resolve();
      return mount.innerHTML;
    };
    return await run(p);
  } finally {
    Date.now = savedNow;
    Object.assign(globalThis, saved);
  }
}

const paint = (payload) => withPage(() => payload, (p) => p.render());
const GOOD = /Jinx, 81 games, 4% of your games this mode, 65% win rate, 1 stat change/;

test("control: a full answer paints and is asked once in 5 minutes", () =>
  withPage(() => body(), async (p) => {
    assert.match(await p.render(), GOOD);
    assert.strictEqual(p.mount.hidden, false);
    p.now += 299_999;
    await p.render();
    assert.strictEqual(p.asks, 1);
    p.now += 1;
    assert.match(await p.render(), GOOD);
    assert.strictEqual(p.asks, 2);
  }));

for (const ok of [undefined, null, 0, "true", 1]) {
  test(`T-3039: ok ${JSON.stringify(ok)} is a failed answer, not an empty corpus`, () =>
    withPage((n) => (n === 1 ? { ok } : body()), async (p) => {
      const html = await p.render();
      assert.match(html, /Patch impact unavailable\./);
      assert.doesNotMatch(html, /enough games/);
      p.now += 16_000;
      assert.match(await p.render(), GOOD);
      assert.strictEqual(p.asks, 2);
    }));
}

test("T-3039: a real empty corpus still says so, and is kept", () =>
  withPage(() => body({ champions: [] }), async (p) => {
    assert.match(await p.render(), /No played champion has enough games yet/);
    await p.render();
    assert.strictEqual(p.asks, 1);
  }));

test("T-3040: an answer stamped in the future is asked again", () =>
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
  test(`T-3041: ${what} on a refresh leaves the good card up, and is retried`, () =>
    withPage((n) => (n === 2 ? bad : body({ new_patch: `16.14.${n}` })), async (p) => {
      await p.render();
      p.now += 300_000;
      const html = await p.render();
      assert.strictEqual(p.asks, 2);
      assert.match(html, GOOD);
      assert.doesNotMatch(html, /unavailable/);
      assert.ok(p.timers.some((t) => t && t.ms === 15_100), "a retry is booked");
      p.now += 16_000;
      assert.match(await p.render(), /PATCH 16\.14\.3/);
      assert.strictEqual(p.asks, 3);
    }));
}

test("T-3041: with no good card the failure still says unavailable", async () => {
  assert.match(await paint(null), /Patch impact unavailable\./);
});

test("T-3042: a stated reason is told as the reason, not as too few games", async () => {
  const html = await paint(reasoned());
  assert.match(html, /Nothing to compare yet \(patch diff failed - see logs\)/);
  assert.doesNotMatch(html, /enough games/);
  assert.match(await paint(reasoned({ reason: "<b>x</b>" })), /&lt;b&gt;x/);
});

test("T-3042: a stated reason is asked again on the next visit", () =>
  withPage((n) => (n === 1 ? reasoned() : body()), async (p) => {
    await p.render();
    assert.match(await p.render(), GOOD);
    assert.strictEqual(p.asks, 2);
  }));

test("T-3042: a stated reason never replaces a good card", () =>
  withPage((n) => (n === 2 ? reasoned() : body({ new_patch: `16.14.${n}` })), async (p) => {
    await p.render();
    p.now += 300_000;
    assert.match(await p.render(), GOOD);
    assert.strictEqual(p.asks, 2);
    assert.match(await p.render(), /PATCH 16\.14\.3/);
    assert.strictEqual(p.asks, 3);
  }));

test("T-3042: rows beside a reason are still an answer", () =>
  withPage(() => body({ reason: FAILED }), async (p) => {
    assert.match(await p.render(), GOOD);
    await p.render();
    assert.strictEqual(p.asks, 1);
  }));

test("T-3043: a win rate outside 0..100 is not available", async () => {
  for (const winrate of [-0.1, -5, 100.1, 650, "650"]) {
    const html = await paint(body({ champions: [{ ...CHAMP, winrate }] }));
    assert.match(html, /pi-wr pi-dim" aria-hidden="true">-</, String(winrate));
    assert.match(html, /win rate not available/, String(winrate));
  }
  for (const [winrate, cls] of [[0, "bad"], [100, "good"]]) {
    const html = await paint(body({ champions: [{ ...CHAMP, winrate }] }));
    assert.ok(html.includes(`pi-wr pi-${cls}" aria-hidden="true">${winrate}%<`));
  }
});
