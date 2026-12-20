// web/js/panels/draft_score_true_audit_s144t3008.test.mjs
//
// s144 true-audit of the champ-select DRAFT SCORE card (draft_score.js).
// Drives the exported fetch / cache / render functions with a stubbed fetch
// and clock, the way champ_select.js _csvRenderDraftScore calls them.
// Synthetic champion ids and payloads only (RM-906).
//
// S144-T-3008: the fifth enemy pick changes the cache key, so the card on
//   screen was hidden until the new answer landed, and stayed hidden when
//   that request failed.
// S144-T-3009: a 2xx body that never said ok: true was cached for 5 minutes
//   and painted as a "-" card with "0 of 0 layers".
// S144-T-3010: an answer stamped in the future (the wall clock stepped back)
//   was never asked again until the clock caught up.
// S144-T-3011: an enemy list that is not a full five is not sent, but each
//   such list had its own cache key, so the same request was asked again.

import test from "node:test";
import assert from "node:assert";

import {
  fetchDraftScore, getCachedDraftScore, getDraftScoreCacheCount,
  renderDraftScore, _resetDraftScore,
} from "./draft_score.js";

const ALLY = [11, 12, 13, 14, 15];
const ENEMY = [21, 22, 23, 24, 25];

function body(score, matchup) {
  return {
    ok: true, score, confidence: "MED", band: [42, 58],
    contributing: matchup ? 2 : 1,
    layers: [
      { name: "matchup", weight: 0.3, sub_score: matchup ? 0.53 : null,
        n: matchup ? 45 : 0, contributed: !!matchup },
      { name: "base_wr", weight: 0.25, sub_score: 0.55, n: 13,
        contributed: true },
    ],
  };
}

// Runs fn with fetch answered by `answer(url)` ({status, json} or a throw),
// and Date.now under the test's control. Timers are unref'd, so the 15 s
// retry of a failed request does not keep the node process alive.
async function harness(answer, fn) {
  const realFetch = globalThis.fetch;
  const realNow = Date.now;
  const realTimeout = globalThis.setTimeout;
  globalThis.setTimeout = (...a) => realTimeout(...a).unref();
  const clock = { now: 1_000_000_000_000 };
  const urls = [];
  globalThis.fetch = async (url) => {
    urls.push(String(url));
    const a = answer(String(url));
    return { ok: a.status === 200, status: a.status, json: async () => a.json };
  };
  Date.now = () => clock.now;
  _resetDraftScore();
  try {
    await fn({ urls, clock });
  } finally {
    _resetDraftScore();
    globalThis.fetch = realFetch;
    Date.now = realNow;
    globalThis.setTimeout = realTimeout;
  }
}

const settle = () => new Promise((r) => setImmediate(r));

// One champ-select render: ask, read the cache, paint.
function paint(el, enemy) {
  fetchDraftScore(ALLY, enemy, null, null);
  renderDraftScore(el, getCachedDraftScore(ALLY, enemy, null));
}

const card = () => ({ id: "csv-draft-score", hidden: true, innerHTML: "" });

test("T-3008: the fifth enemy pick keeps the card up, then repaints it", async () => {
  await harness(
    (url) => ({ status: 200, json: url.includes("enemy=") ? body(55.5, true) : body(51.5, false) }),
    async ({ urls }) => {
      const el = card();
      paint(el, null);
      await settle();
      paint(el, null);
      assert.strictEqual(el.hidden, false);
      assert.match(el.innerHTML, />51\.5</);

      paint(el, ENEMY);
      assert.strictEqual(urls.length, 2, "the full draft is still asked for");
      assert.strictEqual(el.hidden, false, "the card vanished on the fifth enemy pick");
      assert.match(el.innerHTML, />51\.5</);
      assert.match(el.innerHTML, /no data/, "the matchup row must not claim an answer");

      await settle();
      paint(el, ENEMY);
      assert.match(el.innerHTML, />55\.5</);
      assert.strictEqual(urls.length, 2);
    });
});

test("T-3008: a failed full-draft request leaves the ally-only card up", async () => {
  await harness(
    (url) => (url.includes("enemy=") ? { status: 503, json: {} } : { status: 200, json: body(51.5, false) }),
    async () => {
      const el = card();
      paint(el, null);
      await settle();
      paint(el, ENEMY);
      await settle();
      paint(el, ENEMY);
      assert.strictEqual(el.hidden, false);
      assert.match(el.innerHTML, />51\.5</);
    });
});

test("T-3008 control: another ally comp never borrows this one's card", async () => {
  await harness(() => ({ status: 200, json: body(51.5, false) }), async () => {
    fetchDraftScore(ALLY, null, null, null);
    await settle();
    assert.ok(getCachedDraftScore(ALLY, null, null));
    const other = [11, 12, 13, 14, 16];
    assert.strictEqual(getCachedDraftScore(other, ENEMY, null), null);
    assert.strictEqual(getCachedDraftScore(other, null, null), null);
    assert.strictEqual(getCachedDraftScore(ALLY, ENEMY, [420]), null,
      "another queue filter is another answer");
  });
});

test("T-3008 control: an ally-only draft never borrows a full draft's card", async () => {
  await harness(() => ({ status: 200, json: body(55.5, true) }), async () => {
    fetchDraftScore(ALLY, ENEMY, null, null);
    await settle();
    assert.strictEqual(getCachedDraftScore(ALLY, null, null), null);
  });
});

for (const [name, junk] of [
  ["an empty object", {}],
  ["ok missing", { score: 50 }],
  ["ok null", { ok: null, score: 50 }],
  ["ok as text", { ok: "false", score: 50 }],
]) {
  test(`T-3009: a 2xx body with ${name} is a failure, not an answer`, async () => {
    await harness(() => ({ status: 200, json: junk }), async () => {
      const el = card();
      paint(el, null);
      await settle();
      paint(el, null);
      assert.strictEqual(getDraftScoreCacheCount(), 0);
      assert.strictEqual(el.hidden, true);
    });
  });
}

test("T-3009: a junk refresh never replaces a good card", async () => {
  let n = 0;
  await harness(() => ({ status: 200, json: ++n === 1 ? body(51.5, false) : {} }),
    async ({ urls, clock }) => {
      const el = card();
      paint(el, null);
      await settle();
      clock.now += 6 * 60 * 1000;
      paint(el, null);
      await settle();
      paint(el, null);
      assert.strictEqual(urls.length, 2);
      assert.match(el.innerHTML, />51\.5</);
    });
});

test("T-3010: an answer stamped in the future is asked again", async () => {
  await harness(() => ({ status: 200, json: body(51.5, false) }),
    async ({ urls, clock }) => {
      fetchDraftScore(ALLY, null, null, null);
      await settle();
      clock.now -= 60 * 60 * 1000;
      fetchDraftScore(ALLY, null, null, null);
      await settle();
      assert.strictEqual(urls.length, 2);
      fetchDraftScore(ALLY, null, null, null);
      assert.strictEqual(urls.length, 2, "the fresh stamp holds");
    });
});

test("T-3010 control: a fresh answer is held, an expired one is asked again", async () => {
  await harness(() => ({ status: 200, json: body(51.5, false) }),
    async ({ urls, clock }) => {
      fetchDraftScore(ALLY, null, null, null);
      await settle();
      clock.now += 5 * 60 * 1000 - 1;
      fetchDraftScore(ALLY, null, null, null);
      assert.strictEqual(urls.length, 1);
      clock.now += 1;
      fetchDraftScore(ALLY, null, null, null);
      assert.strictEqual(urls.length, 2);
    });
});

test("T-3011: a partial enemy list shares the ally-only request and card", async () => {
  await harness(() => ({ status: 200, json: body(51.5, false) }), async ({ urls }) => {
    for (const enemy of [null, [], [21], [21, 22, 23], "21,22"]) {
      fetchDraftScore(ALLY, enemy, null, null);
      await settle();
      assert.ok(getCachedDraftScore(ALLY, enemy, null), String(enemy));
    }
    assert.strictEqual(urls.length, 1, urls.join(" "));
    assert.doesNotMatch(urls[0], /enemy=/);
    assert.strictEqual(getDraftScoreCacheCount(), 1);
  });
});
