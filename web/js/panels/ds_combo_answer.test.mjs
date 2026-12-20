// web/js/panels/ds_combo_answer.test.mjs
//
// S144-T-2987 (true-audit): what the combo timeline fetch takes for an
// answer, how long it trusts a stamp, and which entry a full cache drops.
//
//   - any 200 plain object was cached as an answer for _COMBO_TTL_MS, so a
//     junk one replaced a good timeline with "no timeline yet" for five
//     minutes;
//   - an answer or a failure stamped after now (the wall clock stepped back)
//     counted as current until the clock caught up;
//   - a full cache dropped the lowest stamp, so after a step back it dropped
//     the answer that had just landed, and each repaint fetched it again.
//
// fetch and Date.now are stubbed; nothing touches the network.

import test from "node:test";
import assert from "node:assert";

let _n = 0;
async function fresh() {
  _n += 1;
  return import(`./ds_combo.js?answer=${_n}`);
}

const TTL_MS = 5 * 60 * 1000;
const BACKOFF_MS = 30 * 1000;
const CACHE_MAX = 64;

// Route-shaped (dashboard/routes_ds_combo.py _compute), synthetic values.
const HIT = { index: 0, action: "Q", ability_key: "Q", is_ability: true,
              form_name: "Light Binding", rank: 4, t: 0, cast_time: 0.25,
              cooldown_s: 9, damage_type: "MAGIC", raw: 240, mitigated: 150,
              cumulative: 150, status: "ok", note: "" };
const NO_TTK = { available: false, target_hp: 0, combo_mitigated: 0, dps: null,
                 rotations_to_kill: null, ttk_s: null, lethal: false };
const GOOD = { ok: true, champion: "Lux", champion_name: "Lux", level: 11,
               mode: "SR", sequence: ["Q"], hits: [HIT],
               totals: { total_raw: 240, total_mitigated: 150, duration_s: 0.25 },
               ttk: NO_TTK, notes: [], count: 1, elapsed_ms: 2, cached: false };
const ZERO = { total_raw: 0, total_mitigated: 0, duration_s: 0 };
const NO_HITS = { ...GOOD, hits: [], totals: ZERO, count: 0 };
// The route sends no level, mode, sequence or notes with this one.
const EMPTY_SEQ = { ok: false, reason: "empty_sequence", champion: "Lux",
                    hits: [], totals: ZERO, ttk: NO_TTK, count: 0,
                    elapsed_ms: 0, cached: false };
const OPTS = { champion: "Lux", level: 11, items: [], seq: ["Q"],
               target_armor: 80, target_mr: 60, mode: "SR" };

const JUNK = {
  "an empty object": {},
  "an error object": { ok: false, error: "DS engine compute failed" },
  "ok false with an unknown reason": { ok: false, reason: "weird", hits: [] },
  "ok true with no hits key": { ok: true },
  "ok true with hits null": { ...GOOD, hits: null },
  "ok true with hits that are not a list": { ...GOOD, hits: { 0: HIT } },
  "ok true with only non-object hits": { ...GOOD, hits: [null, 7, "x", [1]] },
  "ok true with only hits that carry no damage figure":
    { ...GOOD, hits: [{}, { action: "Q", mitigated: "150" }] },
  "a truthy ok that is not true": { ...GOOD, ok: 1 },
};

const settle = async () => {
  for (let i = 0; i < 8; i += 1) await new Promise((r) => setImmediate(r));
};

// Serve ``body()`` with a 200 (an Error rejects) under a hand-set clock.
async function withStubs(body, run) {
  const saved = { fetch: globalThis.fetch, now: Date.now };
  const env = { now: 1_000_000_000, calls: 0 };
  Date.now = () => env.now;
  globalThis.fetch = () => {
    env.calls += 1;
    const b = body();
    if (b instanceof Error) return Promise.reject(b);
    return Promise.resolve({ ok: true, status: 200, json: async () => b });
  };
  try {
    await run(await fresh(), env);
  } finally {
    globalThis.fetch = saved.fetch;
    Date.now = saved.now;
  }
}

const unavailable = { ok: false, reason: "unavailable" };

for (const [name, junk] of Object.entries(JUNK)) {
  test(`${name} is a failure: never cached, and it backs off`, async () => {
    await withStubs(() => junk, async (m, env) => {
      m.fetchDsCombo(OPTS);
      await settle();
      assert.strictEqual(m.getDsComboCacheCount(), 0);
      assert.deepStrictEqual(m.getCachedDsCombo(OPTS), unavailable);
      env.now += BACKOFF_MS - 1;
      m.fetchDsCombo(OPTS);
      assert.strictEqual(env.calls, 1, "refetched inside the backoff");
      env.now += 1;
      m.fetchDsCombo(OPTS);
      assert.strictEqual(env.calls, 2, "never retried after the backoff");
      await settle();
    });
  });

  test(`${name} never replaces a good timeline`, async () => {
    let body = GOOD;
    await withStubs(() => body, async (m, env) => {
      m.fetchDsCombo(OPTS);
      await settle();
      env.now += TTL_MS;
      body = junk;
      m.fetchDsCombo(OPTS);
      await settle();
      assert.strictEqual(env.calls, 2);
      assert.strictEqual(m.getCachedDsCombo(OPTS), GOOD);
    });
  });
}

for (const [name, body] of Object.entries({
  "a timeline": GOOD,
  "a timeline with one junk hit among good ones": { ...GOOD, hits: [null, {}, HIT] },
  "a timeline whose only hit deals zero": { ...GOOD, hits: [{ ...HIT, mitigated: 0 }] },
  "a timeline with no hits": NO_HITS,
  "the route's empty_sequence": EMPTY_SEQ,
})) {
  test(`${name} is an answer, held for the TTL`, async () => {
    await withStubs(() => body, async (m, env) => {
      m.fetchDsCombo(OPTS);
      await settle();
      assert.strictEqual(m.getCachedDsCombo(OPTS), body);
      env.now += TTL_MS - 1;
      m.fetchDsCombo(OPTS);
      assert.strictEqual(env.calls, 1, "refetched inside the TTL");
      env.now += 1;
      m.fetchDsCombo(OPTS);
      assert.strictEqual(env.calls, 2, "not refetched after the TTL");
      await settle();
    });
  });
}

test("an answer stamped after now is refetched, and stays shown meanwhile", async () => {
  await withStubs(() => GOOD, async (m, env) => {
    m.fetchDsCombo(OPTS);
    await settle();
    env.now -= 3_600_000;
    m.fetchDsCombo(OPTS);
    assert.strictEqual(env.calls, 2);
    assert.strictEqual(m.getCachedDsCombo(OPTS), GOOD);
    await settle();
    m.fetchDsCombo(OPTS);
    assert.strictEqual(env.calls, 2, "the new stamp was not trusted");
  });
});

test("a failure stamped after now does not hold the key", async () => {
  await withStubs(() => new Error("net down"), async (m, env) => {
    m.fetchDsCombo(OPTS);
    await settle();
    env.now -= 3_600_000;
    m.fetchDsCombo(OPTS);
    assert.strictEqual(env.calls, 2);
    await settle();
    m.fetchDsCombo(OPTS);
    assert.strictEqual(env.calls, 2, "the new failure did not back off");
  });
});

const nth = (i) => ({ ...OPTS, seq: ["Q", `W${i}`] });

async function fill(m, env, count) {
  for (let i = 0; i < count; i += 1) {
    env.now += 10;
    m.fetchDsCombo(nth(i));
    await settle();
  }
}

test("a full cache keeps the answer that just landed after the clock steps back", async () => {
  await withStubs(() => GOOD, async (m, env) => {
    await fill(m, env, CACHE_MAX);
    env.now -= 3_600_000;
    m.fetchDsCombo(OPTS);
    await settle();
    assert.strictEqual(m.getCachedDsCombo(OPTS), GOOD, "the new answer was dropped");
    assert.strictEqual(m.getCachedDsCombo(nth(0)), null, "the oldest was kept");
    assert.strictEqual(m.getDsComboCacheCount(), CACHE_MAX);
    m.fetchDsCombo(OPTS);
    assert.strictEqual(env.calls, CACHE_MAX + 1, "refetched what had just landed");
  });
});

test("a refreshed answer is the newest, not the first to be dropped", async () => {
  await withStubs(() => GOOD, async (m, env) => {
    await fill(m, env, CACHE_MAX);
    env.now += TTL_MS;
    m.fetchDsCombo(nth(0));
    await settle();
    m.fetchDsCombo(OPTS);
    await settle();
    assert.strictEqual(m.getCachedDsCombo(nth(0)), GOOD, "the refreshed one was dropped");
    assert.strictEqual(m.getCachedDsCombo(nth(1)), null);
  });
});

test("a full failure list keeps the newest failure after the clock steps back", async () => {
  await withStubs(() => new Error("net down"), async (m, env) => {
    await fill(m, env, CACHE_MAX);
    env.now -= 3_600_000;
    m.fetchDsCombo(OPTS);
    await settle();
    m.fetchDsCombo(OPTS);
    assert.strictEqual(env.calls, CACHE_MAX + 1, "the failure was dropped: no backoff");
  });
});

test("the failure list is bounded", async () => {
  await withStubs(() => new Error("net down"), async (m, env) => {
    await fill(m, env, CACHE_MAX + 1);
    assert.strictEqual(m.getCachedDsCombo(nth(0)), null, "the oldest was kept");
    assert.deepStrictEqual(m.getCachedDsCombo(nth(1)), unavailable);
  });
});

test("a key already in flight is not fetched again", async () => {
  await withStubs(() => GOOD, async (m, env) => {
    m.fetchDsCombo(OPTS);
    m.fetchDsCombo(OPTS);
    assert.strictEqual(env.calls, 1);
    await settle();
  });
});

test("an answer clears the key's old failure", async () => {
  let body = new Error("net down");
  await withStubs(() => body, async (m, env) => {
    m.fetchDsCombo(OPTS);
    await settle();
    env.now += BACKOFF_MS;
    body = GOOD;
    m.fetchDsCombo(OPTS);
    await settle();
    await fill(m, env, CACHE_MAX);
    assert.strictEqual(m.getCachedDsCombo(OPTS), null, "still reads unavailable");
  });
});

test("a new failure drops the expired and the future-stamped ones", async () => {
  for (const step of [BACKOFF_MS, -3_600_000]) {
    await withStubs(() => new Error("net down"), async (m, env) => {
      m.fetchDsCombo(nth(0));
      await settle();
      env.now += step;
      m.fetchDsCombo(nth(1));
      await settle();
      assert.strictEqual(m.getCachedDsCombo(nth(0)), null, `step ${step}`);
      assert.deepStrictEqual(m.getCachedDsCombo(nth(1)), unavailable);
    });
  }
});
