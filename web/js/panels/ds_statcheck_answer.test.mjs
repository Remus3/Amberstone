// web/js/panels/ds_statcheck_answer.test.mjs
//
// S144-T-2987 (true-audit): what the stat sandbox takes for an answer, what a
// failed refresh leaves on the card, how long a stamp is trusted, and what a
// champion swap shows while the new reply is on its way.
//
//   - any 200 plain object was cached as an answer for _CACHE_TTL_MS, so a
//     junk one replaced a good readout with dashes or "No stat readout";
//   - a failed refresh painted "No stat readout" over a good readout;
//   - an answer or a failure stamped after now (the wall clock stepped back)
//     counted as current until the clock caught up;
//   - a champion swap kept the previous champion's figures on the card until
//     the new reply landed.
//
// fetch and Date.now are stubbed; nothing touches the network.

import test from "node:test";
import assert from "node:assert";

import { CHAMPS } from "../lib/items_index.js";

CHAMPS.byId = { "22": "Ashe", "222": "Jinx" };
for (let i = 300; i < 400; i += 1) CHAMPS.byId[String(i)] = "Champ" + i;

const TTL_MS = 300000;
const BACKOFF_MS = 30000;
const CACHE_MAX = 64;
const HOUR_MS = 3_600_000;
const EMPTY = '<div class="dss-empty">No stat readout available.</div>';

let _n = 0;
async function fresh() {
  _n += 1;
  return import(`./ds_statcheck.js?answer=${_n}`);
}

// The mounts the panel builds, by class name; the strip has no inputs.
function fakeEl(cls = "") {
  let html = "";
  const el = {
    cls, hidden: false, dataset: {}, kids: [],
    get innerHTML() { return html; },
    set innerHTML(v) {
      html = String(v);
      el.kids = [];
      if (html.includes('class="dss-host"')) {
        const host = fakeEl("dss-host");
        host.kids.push(fakeEl("dss-strip-mount"), fakeEl("dss-readout-mount"));
        el.kids.push(host);
      } else if (html.includes('class="dss-strip"')) {
        el.kids.push(fakeEl("dss-strip"));
      }
    },
    querySelector(sel) {
      for (const k of el.kids) {
        if (k.cls === sel.slice(1)) return k;
        const deep = k.querySelector(sel);
        if (deep) return deep;
      }
      return null;
    },
    querySelectorAll() { return []; },
  };
  return el;
}

const readout = (b) => b.querySelector(".dss-readout-mount").innerHTML;
const settle = async () => {
  for (let i = 0; i < 8; i += 1) await new Promise((r) => setImmediate(r));
};

// Route-shaped (dashboard/routes_ds_statcheck.py), synthetic values.
const GOOD = {
  ok: true, champion: "Jinx", dps: 412.5, phase: "mid",
  stats: { ad: 110, ap: 0, attack_speed: 1.25, crit_chance: 0.5, hp: 1850,
           mp: 600, armor: 55, mr: 38, avg_attack_dmg: 95, raw_attack_dps: 380,
           per_attack_on_hit_damage: 15, mode_multiplier: 1 },
  inputs: { target_armor: 95, target_mr: 63, target_hp: 0, target_bonus_hp: 0,
            level: 11, mode: "SR", items: [], armor_source: "auto",
            mr_source: "auto" },
  count: 12, elapsed_ms: 2, cached: false,
};
const MISS = { ok: false, error: "unknown champion",
               detail: "engine lookup failed - see logs" };

const JUNK = {
  "an empty object": {},
  "a list": [GOOD],
  "an error object": { ok: false, error: "DS engine compute failed" },
  "ok false with no error": { ok: false },
  "ok true with nothing else": { ok: true },
  "ok true with no figure in it": { ...GOOD, dps: "412", stats: { ad: "110", hp: null } },
  "ok true with stats that are not an object": { ...GOOD, dps: null, stats: [110] },
  "ok true with only a stat the card does not show": { ...GOOD, dps: null, stats: { mp: 600 } },
  "a truthy ok that is not true": { ...GOOD, ok: 1 },
};

// Serve ``env.body`` with a 200 (an Error rejects) under a hand-set clock.
async function withStubs(body, run) {
  const saved = { fetch: globalThis.fetch, now: Date.now };
  const env = { now: 1_000_000_000, calls: 0, body };
  Date.now = () => env.now;
  globalThis.fetch = () => {
    env.calls += 1;
    const b = env.body;
    if (b instanceof Error) return Promise.reject(b);
    if (b instanceof Promise) return b;
    return Promise.resolve({ ok: true, status: 200, json: async () => b });
  };
  try {
    const m = await fresh();
    env.show = async (el, id = 222) => {
      m.renderDsStatcheck(el, { my_champion: id, queue_id: 420 });
      await settle();
    };
    await run(m, env);
  } finally {
    globalThis.fetch = saved.fetch;
    Date.now = saved.now;
  }
}

for (const [name, junk] of Object.entries(JUNK)) {
  test(`${name} is a failure: never cached, and it backs off`, async () => {
    await withStubs(junk, async (m, env) => {
      const b = fakeEl();
      await env.show(b);
      assert.strictEqual(m.getDsStatcheckCacheCount(), 0);
      assert.strictEqual(readout(b), EMPTY);
      env.now += BACKOFF_MS - 1;
      await env.show(b);
      assert.strictEqual(env.calls, 1, "refetched inside the backoff");
      env.now += 1;
      await env.show(b);
      assert.strictEqual(env.calls, 2, "never retried after the backoff");
    });
  });

  test(`${name} never replaces a good readout`, async () => {
    await withStubs(GOOD, async (m, env) => {
      const b = fakeEl();
      await env.show(b);
      const good = readout(b);
      assert.ok(good.includes("412.5"), good);
      env.now += TTL_MS;
      env.body = junk;
      await env.show(b);
      assert.strictEqual(env.calls, 2);
      assert.strictEqual(readout(b), good);
    });
  });
}

test("a failed refresh keeps the good readout, in the backoff too, then recovers", async () => {
  await withStubs(GOOD, async (m, env) => {
    const b = fakeEl();
    await env.show(b);
    const good = readout(b);
    env.now += TTL_MS;
    env.body = new Error("net down");
    await env.show(b);
    assert.strictEqual(readout(b), good, "the failure blanked it");
    await env.show(b);
    assert.strictEqual(env.calls, 2, "no backoff");
    assert.strictEqual(readout(b), good, "the backoff blanked it");
    env.now += BACKOFF_MS;
    env.body = { ...GOOD, dps: 500 };
    await env.show(b);
    assert.ok(readout(b).includes("500.0"), readout(b));
  });
});

for (const [name, body] of Object.entries({
  "a full readout": GOOD,
  "a readout with a null DPS": { ...GOOD, dps: null },
  "a readout with a DPS and no stats": { ...GOOD, stats: {} },
  "a DPS of zero": { ...GOOD, dps: 0, stats: {} },
  "the route's unknown champion": MISS,
  "the route's unknown item": { ...MISS, error: "unknown item" },
})) {
  test(`${name} is an answer, held for the TTL`, async () => {
    await withStubs(body, async (m, env) => {
      const b = fakeEl();
      await env.show(b);
      assert.strictEqual(m.getDsStatcheckCacheCount(), 1);
      assert.strictEqual(readout(b) === EMPTY, body.ok === false);
      env.now += TTL_MS - 1;
      await env.show(b);
      assert.strictEqual(env.calls, 1, "refetched inside the TTL");
      env.now += 1;
      await env.show(b);
      assert.strictEqual(env.calls, 2, "not refetched after the TTL");
    });
  });
}

test("an answer stamped after now is refetched, and stays shown meanwhile", async () => {
  await withStubs(GOOD, async (m, env) => {
    const b = fakeEl();
    await env.show(b);
    const good = readout(b);
    env.now -= HOUR_MS;
    env.body = new Promise(() => {});
    const saved = globalThis.setTimeout;
    globalThis.setTimeout = () => 0;   // the pending fetch arms no real timer
    try {
      await env.show(b);
    } finally { globalThis.setTimeout = saved; }
    assert.strictEqual(env.calls, 2);
    assert.strictEqual(readout(b), good);
  });
});

test("a refetch after a clock step is stamped with the new clock and trusted", async () => {
  await withStubs(GOOD, async (m, env) => {
    const b = fakeEl();
    await env.show(b);
    env.now -= HOUR_MS;
    await env.show(b);
    await env.show(b);
    assert.strictEqual(env.calls, 2);
  });
});

test("a failure stamped after now does not hold the key", async () => {
  await withStubs(new Error("net down"), async (m, env) => {
    const b = fakeEl();
    await env.show(b);
    env.now -= HOUR_MS;
    await env.show(b);
    assert.strictEqual(env.calls, 2);
    await env.show(b);
    assert.strictEqual(env.calls, 2, "the new failure did not back off");
  });
});

test("a full cache keeps the answer that just landed after the clock steps back", async () => {
  await withStubs(GOOD, async (m, env) => {
    for (let i = 0; i < CACHE_MAX; i += 1) await env.show(fakeEl(), 300 + i);
    env.now -= HOUR_MS;
    await env.show(fakeEl());
    assert.strictEqual(m.getDsStatcheckCacheCount(), CACHE_MAX);
    await env.show(fakeEl());
    assert.strictEqual(env.calls, CACHE_MAX + 1, "refetched what had just landed");
  });
});

test("a refreshed answer is the newest, not the first to be dropped", async () => {
  await withStubs(GOOD, async (m, env) => {
    for (let i = 0; i < CACHE_MAX; i += 1) await env.show(fakeEl(), 300 + i);
    env.now += TTL_MS;
    await env.show(fakeEl(), 300);
    await env.show(fakeEl());
    const calls = env.calls;
    await env.show(fakeEl(), 300);
    assert.strictEqual(env.calls, calls, "the refreshed one was dropped");
  });
});

test("an answer clears the key's old failure", async () => {
  await withStubs(new Error("net down"), async (m, env) => {
    const b = fakeEl();
    await env.show(b);
    env.now -= HOUR_MS;
    env.body = GOOD;
    await env.show(b);
    env.now += HOUR_MS;                // the answer expired, the failure is "now"
    await env.show(b);
    assert.strictEqual(env.calls, 3, "held by a failure from before the answer");
  });
});

test("a champion swap drops the old figures at once, then paints the new ones", async () => {
  await withStubs(GOOD, async (m, env) => {
    const b = fakeEl();
    await env.show(b);
    let land;
    env.body = new Promise((res) => { land = res; });
    await env.show(b, 22);
    assert.strictEqual(readout(b), "", "Jinx's figures sit under Ashe's knobs");
    land({ ok: true, status: 200, json: async () => ({ ...GOOD, dps: 222.2 }) });
    await settle();
    assert.ok(readout(b).includes("222.2"), readout(b));
  });
});

test("a swap to a champion with the same figures still paints them", async () => {
  await withStubs(GOOD, async (m, env) => {
    const b = fakeEl();
    await env.show(b);
    const good = readout(b);
    await env.show(b, 22);
    assert.strictEqual(readout(b), good);
  });
});

test("a repaint for the same champion never blanks the readout", async () => {
  await withStubs(GOOD, async (m, env) => {
    const b = fakeEl();
    await env.show(b);
    const good = readout(b);
    m.renderDsStatcheck(b, { my_champion: 222, queue_id: 420 });
    assert.strictEqual(readout(b), good);
    await settle();
  });
});
