// web/js/lib/guarded_fetch.test.mjs
//
// S144-U-633: the shared guarded GET used by draft_score.js and
// draft_elo.js. Run with `node --test`. fetch and the clock are stubbed;
// nothing touches the network.

import test from "node:test";
import assert from "node:assert";

import {
  createGuardedFetch, GUARDED_TIMEOUT_MS, GUARDED_FAIL_TTL_MS, GUARDED_RETRY_MAX,
} from "./guarded_fetch.js";

const OK = { ok: true, score: 54.4 };

function stubFetch(impl) {
  const calls = [];
  const saved = globalThis.fetch;
  globalThis.fetch = (url, opts) => {
    calls.push({ url, opts });
    return impl(url, opts, calls.length);
  };
  return { calls, restore: () => { globalThis.fetch = saved; } };
}

const answer = (body, ok = true) =>
  Promise.resolve({ ok, json: () => Promise.resolve(body) });

async function flush() {
  for (let i = 0; i < 6; i += 1) await Promise.resolve();
}

function counters() {
  const c = { good: [], retry: 0 };
  return {
    c,
    isGood: (b) => b.ok === true,
    onGood: (b) => { c.good.push(b); },
    onRetry: () => { c.retry += 1; },
  };
}

test("defaults: 15 s timeout, 15 s back-off, 3 retries", () => {
  assert.strictEqual(GUARDED_TIMEOUT_MS, 15000);
  assert.strictEqual(GUARDED_FAIL_TTL_MS, 15000);
  assert.strictEqual(GUARDED_RETRY_MAX, 3);
});

test("a good answer is handed to onGood once and the key is free again", async (t) => {
  t.mock.timers.enable({ apis: ["setTimeout", "Date"] });
  const f = stubFetch(() => answer(OK));
  try {
    const g = createGuardedFetch();
    const k = counters();
    assert.strictEqual(g.get("a", "/api/x?a=1", k.isGood, k.onGood, k.onRetry), true);
    assert.strictEqual(f.calls[0].url, "/api/x?a=1");
    assert.strictEqual(f.calls[0].opts.cache, "no-store");
    assert.ok(f.calls[0].opts.signal, "the request carries an abort signal");
    assert.strictEqual(g.busy("a"), true, "in flight");
    assert.strictEqual(g.get("a", "/api/x?a=1", k.isGood, k.onGood, k.onRetry), false);
    await flush();
    assert.deepStrictEqual(k.c.good, [OK]);
    assert.strictEqual(g.busy("a"), false);
    t.mock.timers.tick(GUARDED_TIMEOUT_MS + GUARDED_FAIL_TTL_MS + 1000);
    assert.strictEqual(k.c.retry, 0, "no retry after a good answer");
    assert.strictEqual(f.calls[0].opts.signal.aborted, false, "a settled request is not aborted later");
  } finally {
    f.restore();
  }
});

test("a request that never answers is aborted, held off, then nudges a retry", async (t) => {
  t.mock.timers.enable({ apis: ["setTimeout", "Date"] });
  const f = stubFetch(() => new Promise(() => {}));
  try {
    const g = createGuardedFetch();
    const k = counters();
    g.get("a", "/api/x", k.isGood, k.onGood, k.onRetry);
    t.mock.timers.tick(GUARDED_TIMEOUT_MS - 1);
    assert.strictEqual(g.busy("a"), true, "still in flight before the timeout");
    t.mock.timers.tick(2);
    assert.strictEqual(f.calls[0].opts.signal.aborted, true);
    assert.strictEqual(g.busy("a"), true, "held off after the timeout");
    assert.strictEqual(g.get("a", "/api/x", k.isGood, k.onGood, k.onRetry), false);
    t.mock.timers.tick(GUARDED_FAIL_TTL_MS + 101);
    assert.strictEqual(k.c.retry, 1, "one retry nudge after the back-off");
    assert.strictEqual(g.busy("a"), false);
    assert.strictEqual(g.get("a", "/api/x", k.isGood, k.onGood, k.onRetry), true);
    assert.strictEqual(f.calls.length, 2);
  } finally {
    f.restore();
  }
});

test("a non-2xx, a rejected body, an array, bad JSON, a network error and a throwing fetch are failures", async (t) => {
  t.mock.timers.enable({ apis: ["setTimeout", "Date"] });
  const impls = [
    () => answer({ ok: false }, false),
    () => answer({ ok: false }),
    () => answer([1, 2]),
    () => answer(null),
    () => Promise.resolve({ ok: true, json: () => Promise.reject(new SyntaxError("bad")) }),
    () => Promise.reject(new TypeError("network")),
    () => { throw new TypeError("no fetch"); },
  ];
  for (const impl of impls) {
    const f = stubFetch(impl);
    try {
      const g = createGuardedFetch();
      const k = counters();
      assert.doesNotThrow(() => g.get("a", "/api/x", k.isGood, k.onGood, k.onRetry));
      await flush();
      assert.deepStrictEqual(k.c.good, []);
      assert.strictEqual(g.busy("a"), true, "held off");
      t.mock.timers.tick(GUARDED_FAIL_TTL_MS + 101);
      assert.strictEqual(k.c.retry, 1);
      assert.strictEqual(g.busy("a"), false);
    } finally {
      f.restore();
    }
  }
});

test("an isGood that throws counts as a failure, never escapes", async (t) => {
  t.mock.timers.enable({ apis: ["setTimeout", "Date"] });
  const f = stubFetch(() => answer(OK));
  try {
    const g = createGuardedFetch();
    let retried = 0;
    g.get("a", "/api/x", () => { throw new Error("boom"); }, () => {}, () => { retried += 1; });
    await flush();
    assert.strictEqual(g.busy("a"), true);
    t.mock.timers.tick(GUARDED_FAIL_TTL_MS + 101);
    assert.strictEqual(retried, 1);
  } finally {
    f.restore();
  }
});

test("the retry nudge stops after retryMax failures in a row; the key stays askable", async (t) => {
  t.mock.timers.enable({ apis: ["setTimeout", "Date"] });
  const f = stubFetch(() => answer({ ok: false }, false));
  try {
    const g = createGuardedFetch();
    const k = counters();
    for (let i = 0; i < GUARDED_RETRY_MAX + 2; i += 1) {
      assert.strictEqual(g.get("a", "/api/x", k.isGood, k.onGood, k.onRetry), true);
      await flush();
      t.mock.timers.tick(GUARDED_FAIL_TTL_MS + 101);
    }
    assert.strictEqual(k.c.retry, GUARDED_RETRY_MAX);
    assert.strictEqual(f.calls.length, GUARDED_RETRY_MAX + 2);
  } finally {
    f.restore();
  }
});

test("a good answer resets the failure run", async (t) => {
  t.mock.timers.enable({ apis: ["setTimeout", "Date"] });
  let mode = "fail";
  const f = stubFetch(() => (mode === "fail" ? answer({ ok: false }, false) : answer(OK)));
  try {
    const g = createGuardedFetch({ retryMax: 1 });
    const k = counters();
    g.get("a", "/api/x", k.isGood, k.onGood, k.onRetry);
    await flush();
    t.mock.timers.tick(GUARDED_FAIL_TTL_MS + 101);
    assert.strictEqual(k.c.retry, 1);
    mode = "ok";
    g.get("a", "/api/x", k.isGood, k.onGood, k.onRetry);
    await flush();
    assert.strictEqual(k.c.good.length, 1);
    mode = "fail";
    g.get("a", "/api/x", k.isGood, k.onGood, k.onRetry);
    await flush();
    t.mock.timers.tick(GUARDED_FAIL_TTL_MS + 101);
    assert.strictEqual(k.c.retry, 2, "the run restarted after the good answer");
  } finally {
    f.restore();
  }
});

test("a superseded request's late answer is dropped", async (t) => {
  t.mock.timers.enable({ apis: ["setTimeout", "Date"] });
  const pending = [];
  const f = stubFetch(() => new Promise((resolve) => { pending.push(resolve); }));
  try {
    const g = createGuardedFetch();
    const k = counters();
    g.get("a", "/api/x", k.isGood, k.onGood, k.onRetry);
    t.mock.timers.tick(GUARDED_TIMEOUT_MS + 1);
    t.mock.timers.tick(GUARDED_FAIL_TTL_MS + 101);
    assert.strictEqual(k.c.retry, 1);
    assert.strictEqual(g.get("a", "/api/x", k.isGood, k.onGood, k.onRetry), true);
    // The first (timed-out) request answers late, then the second answers.
    pending[0]({ ok: true, json: () => Promise.resolve({ ok: true, which: 1 }) });
    await flush();
    assert.deepStrictEqual(k.c.good, [], "the late first answer is dropped");
    assert.strictEqual(g.busy("a"), true, "the second request still owns the key");
    pending[1]({ ok: true, json: () => Promise.resolve({ ok: true, which: 2 }) });
    await flush();
    assert.deepStrictEqual(k.c.good, [{ ok: true, which: 2 }]);
  } finally {
    f.restore();
  }
});

test("keys are independent", async (t) => {
  t.mock.timers.enable({ apis: ["setTimeout", "Date"] });
  const f = stubFetch(() => new Promise(() => {}));
  try {
    const g = createGuardedFetch();
    const k = counters();
    assert.strictEqual(g.get("a", "/api/x?a", k.isGood, k.onGood, k.onRetry), true);
    assert.strictEqual(g.get("b", "/api/x?b", k.isGood, k.onGood, k.onRetry), true);
    assert.strictEqual(f.calls.length, 2);
  } finally {
    f.restore();
  }
});

test("reset frees every key and a pending retry nudge does nothing", async (t) => {
  t.mock.timers.enable({ apis: ["setTimeout", "Date"] });
  const f = stubFetch(() => answer({ ok: false }, false));
  try {
    const g = createGuardedFetch();
    const k = counters();
    g.get("a", "/api/x", k.isGood, k.onGood, k.onRetry);
    await flush();
    assert.strictEqual(g.busy("a"), true);
    g.reset();
    assert.strictEqual(g.busy("a"), false);
    t.mock.timers.tick(GUARDED_FAIL_TTL_MS + 101);
    assert.strictEqual(k.c.retry, 0);
  } finally {
    f.restore();
  }
});

test("S144-U-634: onFail runs once per failed settle, before the back-off, never on a good answer", async (t) => {
  t.mock.timers.enable({ apis: ["setTimeout", "Date"] });
  let n = 0;
  const f = stubFetch(() => {
    n += 1;
    if (n === 1) return answer({ ok: false }, false);
    if (n === 2) return new Promise(() => {});
    return answer(OK);
  });
  try {
    const g = createGuardedFetch();
    const k = counters();
    let fails = 0;
    const onFail = () => { fails += 1; };
    g.get("a", "/api/x", k.isGood, k.onGood, k.onRetry, onFail);
    await flush();
    assert.strictEqual(fails, 1, "a non-2xx settles as failed at once");
    assert.strictEqual(k.c.retry, 0, "onFail runs before the back-off nudge");
    t.mock.timers.tick(GUARDED_FAIL_TTL_MS + 101);
    assert.strictEqual(k.c.retry, 1);
    g.get("a", "/api/x", k.isGood, k.onGood, k.onRetry, onFail);
    await flush();
    assert.strictEqual(fails, 1, "a hung request is not failed before its timeout");
    t.mock.timers.tick(GUARDED_TIMEOUT_MS);
    await flush();
    assert.strictEqual(fails, 2, "the timeout settles it as failed");
    t.mock.timers.tick(GUARDED_FAIL_TTL_MS + 101);
    g.get("a", "/api/x", k.isGood, k.onGood, k.onRetry, onFail);
    await flush();
    assert.strictEqual(fails, 2, "a good answer never calls onFail");
    assert.deepStrictEqual(k.c.good, [OK]);
  } finally {
    f.restore();
  }
});

test("S144-U-634: an onFail that throws neither escapes nor stops the retry nudge", async (t) => {
  t.mock.timers.enable({ apis: ["setTimeout", "Date"] });
  const f = stubFetch(() => answer({ ok: false }, false));
  try {
    const g = createGuardedFetch();
    const k = counters();
    g.get("a", "/api/x", k.isGood, k.onGood, k.onRetry,
      () => { throw new Error("painter"); });
    await flush();
    assert.strictEqual(g.busy("a"), true, "held off");
    t.mock.timers.tick(GUARDED_FAIL_TTL_MS + 101);
    assert.strictEqual(k.c.retry, 1);
  } finally {
    f.restore();
  }
});

test("a non-2xx answer's body is released, not dropped unread (RM-2174)", async () => {
  const bad = new Response('{"ok":false}', { status: 502 });
  const f = stubFetch(() => Promise.resolve(bad));
  try {
    const g = createGuardedFetch();
    const fails = [];
    assert.strictEqual(g.get("k", "/api/x", () => true, () => {}, null,
      () => fails.push(1)), true);
    await flush();
    await new Promise((res) => setTimeout(res, 0));
    assert.strictEqual(bad.bodyUsed, true, "the 502 body is still held unread");
    assert.deepStrictEqual(fails, [1], "the 502 still settles as a failure");
    assert.strictEqual(g.busy("k"), true, "and still backs off");
  } finally {
    f.restore();
  }
});
