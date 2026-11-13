// web/js/panels/cc_blended_ehp_threat.test.mjs
//
// Lane-8 true-audit tests (S144-T-1341..1348) for the champ-select CC-chain
// chip. Run with `node --test`. The renderer is driven with a plain stub
// element (id / hidden / dataset / innerHTML), the same shape the G3-11
// grader harness uses, and fetch is stubbed on globalThis, so no document
// and no live route are needed. These pin:
//   - the characterized render (tier attribute + label, both rows, verdict);
//   - S144-T-1341: the verdict compares the RAW seconds, so it agrees with
//     the TEAM ANALYSIS header verdict in champ_select.js (which reads the
//     raw payload) instead of re-reading the 1-decimal display strings;
//   - S144-T-1342: an element champ_select.js hid directly is repainted when
//     the same payload comes back, and two id-less blocks never share one
//     signature slot;
//   - S144-T-1343: an unknown or non-string tier reads as "warn", so the
//     tier attribute and the label always agree;
//   - S144-T-1344: a bool / negative / non-number / non-finite seconds or
//     EHP field renders as 0, never "1.0s", "-2.0s" or "Infinity";
//   - S144-T-1345: resolveChampNames drops a bool, a fraction and an id that
//     only wraps onto a real champion through `| 0`;
//   - S144-T-1346: a non-string mode or a non-array roster never throws;
//   - S144-T-1347: a request that never settles is aborted after the fetch
//     timeout, so its roster is not pinned "in flight" for the session;
//   - S144-T-1348: a failed request (non-ok status, junk body, network or
//     synchronous fetch error) backs off instead of refetching on every
//     render tick, and junk is never cached.

import test from "node:test";
import assert from "node:assert";

import { CHAMPS } from "../lib/items_index.js";
import {
  fetchCcBlendedEhpThreat,
  getCachedCcBlendedEhpThreat,
  getCcBlendedEhpThreatCacheCount,
  renderCcBlendedEhpThreat,
  resolveChampNames,
  _resetCcBlendedEhpThreat,
  __test,
} from "./cc_blended_ehp_threat.js";

const OK = {
  ok: true, mode: "SR", tier: "good", ratio: 1.2,
  ally_avg_cc_blended_ehp: 2500.4, enemy_avg_cc_blended_ehp: 2083.5,
  ally_total_cc_seconds: 3.2, enemy_total_cc_seconds: 1.1,
};

function el(id = "csv-sugg-cc-blended-ehp-threat") {
  return { id, hidden: true, dataset: { ccTier: "warn" }, innerHTML: "" };
}

function verdictOf(html) {
  const m = /cc-blended-ehp-threat-verdict">([^<]*)</.exec(html);
  return m ? m[1] : null;
}

function rowValues(html) {
  return [...html.matchAll(/row-value">([^<]*)</g)].map((m) => m[1]);
}

function rowEhp(html) {
  return [...html.matchAll(/row-cc"[^>]*>([^<]*)</g)].map((m) => m[1]);
}

const tick = () => new Promise((r) => setImmediate(r));

test.beforeEach(() => {
  _resetCcBlendedEhpThreat();
});

// --- characterization ----------------------------------------------------

test("an ok payload paints tier attribute, label, both rows and a verdict", () => {
  const b = el();
  renderCcBlendedEhpThreat(b, OK);
  assert.strictEqual(b.hidden, false);
  assert.strictEqual(b.dataset.ccTier, "good");
  assert.match(b.innerHTML, /threat-tier">FAVORABLE</);
  assert.deepStrictEqual(rowValues(b.innerHTML), ["1.1s", "3.2s"]);
  assert.deepStrictEqual(rowEhp(b.innerHTML), ["(your EHP 2500)", "(enemy EHP 2084)"]);
  assert.match(verdictOf(b.innerHTML), /^You out-chain them 3\.2s vs 1\.1s/);
});

test("a cold (null) or non-ok payload keeps the chip hidden", () => {
  const b = el();
  b.hidden = false;
  renderCcBlendedEhpThreat(b, null);
  assert.strictEqual(b.hidden, true);
  const c = el();
  c.hidden = false;
  renderCcBlendedEhpThreat(c, { ok: false, reason: "no_champions" });
  assert.strictEqual(c.hidden, true);
});

test("the same payload on the same visible element is not repainted", () => {
  const b = el();
  renderCcBlendedEhpThreat(b, OK);
  b.innerHTML = "SENTINEL";
  renderCcBlendedEhpThreat(b, { ...OK });
  assert.strictEqual(b.innerHTML, "SENTINEL");
});

test("the cache key ignores roster order and upper-cases the mode", () => {
  const { _cacheKey } = __test;
  assert.strictEqual(_cacheKey(["Jinx", "Leona"], ["Morgana"], "sr"),
                     _cacheKey(["Leona", "Jinx"], ["Morgana"], "SR"));
});

test("the even and enemy-ahead verdicts keep their advice", () => {
  const b = el();
  renderCcBlendedEhpThreat(b, { ...OK, tier: "bad", ally_total_cc_seconds: 0,
                                enemy_total_cc_seconds: 2.25 });
  assert.match(verdictOf(b.innerHTML), /^Enemy out-chains you 2\.3s vs 0\.0s/);
  assert.match(verdictOf(b.innerHTML), /Cleanse \/ QSS/);
  const c = el("c");
  renderCcBlendedEhpThreat(c, { ...OK, ally_total_cc_seconds: 0,
                                enemy_total_cc_seconds: 0 });
  assert.strictEqual(verdictOf(c.innerHTML),
                     "Neither team has meaningful hard CC to chain.");
});

// --- S144-T-1341: verdict from raw seconds ---------------------------------

test("S144-T-1341 verdict compares raw seconds, not the 1-decimal strings", () => {
  // Raw: 1.58 > 1.06 + 0.5, so champ_select.js's header says "CC deficit".
  // The display strings are 1.1 / 1.6, and 1.6 > 1.1 + 0.5 is false.
  const b = el();
  renderCcBlendedEhpThreat(b, { ...OK, tier: "warn", ally_total_cc_seconds: 1.06,
                                enemy_total_cc_seconds: 1.58 });
  assert.match(verdictOf(b.innerHTML), /^Enemy out-chains you 1\.6s vs 1\.1s/);
  assert.deepStrictEqual(rowValues(b.innerHTML), ["1.6s", "1.1s"]);
});

// --- S144-T-1342: signature vs an external hide ----------------------------

test("S144-T-1342 a chip hidden by the caller is repainted on the same payload", () => {
  const b = el();
  renderCcBlendedEhpThreat(b, OK);
  assert.strictEqual(b.hidden, false);
  b.hidden = true;              // champ_select.js hides the block directly
  renderCcBlendedEhpThreat(b, OK);
  assert.strictEqual(b.hidden, false);
});

test("S144-T-1342 two id-less blocks never share one signature slot", () => {
  const a = el("");
  const b = el("");
  b.hidden = false;             // visible, so the hidden re-check cannot rescue it
  renderCcBlendedEhpThreat(a, OK);
  renderCcBlendedEhpThreat(b, OK);
  assert.strictEqual(b.hidden, false);
  assert.match(b.innerHTML, /FAVORABLE/);
});

test("S144-T-1342 a fresh element with a reused id is painted", () => {
  const a = el();
  renderCcBlendedEhpThreat(a, OK);
  const b = el();               // same id, new node (e.g. a re-mounted card)
  b.hidden = false;
  renderCcBlendedEhpThreat(b, OK);
  assert.match(b.innerHTML, /FAVORABLE/);
});

// --- S144-T-1343: tier normalization --------------------------------------

test("S144-T-1343 an unknown or non-string tier reads as warn", () => {
  for (const tier of ["excellent", { a: 1 }, 5, "", "constructor", "__proto__"]) {
    _resetCcBlendedEhpThreat();
    const b = el();
    renderCcBlendedEhpThreat(b, { ...OK, tier });
    assert.strictEqual(b.dataset.ccTier, "warn", `tier ${String(tier)}`);
    assert.match(b.innerHTML, /threat-tier">EVEN</);
  }
  assert.strictEqual(__test._tierLabel("bad"), "AT RISK");
  assert.strictEqual(__test._tierLabel("constructor"), "EVEN");
});

// --- S144-T-1344: numeric fields ------------------------------------------

test("S144-T-1344 bool / negative / string / non-finite fields render as 0", () => {
  const b = el();
  renderCcBlendedEhpThreat(b, {
    ok: true, tier: "warn",
    ally_total_cc_seconds: true, enemy_total_cc_seconds: -2,
    ally_avg_cc_blended_ehp: "1e999", enemy_avg_cc_blended_ehp: true,
  });
  assert.deepStrictEqual(rowValues(b.innerHTML), ["0.0s", "0.0s"]);
  assert.deepStrictEqual(rowEhp(b.innerHTML), ["(your EHP 0)", "(enemy EHP 0)"]);
  assert.doesNotMatch(b.innerHTML, /Infinity|NaN|-2\.0/);
  assert.strictEqual(verdictOf(b.innerHTML),
                     "Neither team has meaningful hard CC to chain.");
});

// --- S144-T-1345: champion ids --------------------------------------------

test("S144-T-1345 resolveChampNames keeps real ids and drops junk", () => {
  const saved = CHAMPS.byId;
  CHAMPS.byId = { 1: "Annie", 103: "Ahri" };
  try {
    assert.deepStrictEqual(resolveChampNames([1, 103, "103", 0, -1, 999]),
                           ["Annie", "Ahri", "Ahri"]);
    // true | 0 === 1, (2 ** 32 + 1) | 0 === 1, 1.5 | 0 === 1: none is Annie.
    assert.deepStrictEqual(resolveChampNames([true, 2 ** 32 + 1, 1.5, "1.5", null]), []);
    assert.deepStrictEqual(resolveChampNames("1"), []);
  } finally {
    CHAMPS.byId = saved;
  }
});

// --- S144-T-1346: non-string mode / non-array roster -----------------------

test("S144-T-1346 a non-string mode or roster never throws", () => {
  assert.strictEqual(getCachedCcBlendedEhpThreat(["Annie"], ["Ahri"], 5), null);
  assert.strictEqual(getCachedCcBlendedEhpThreat("Annie", { a: 1 }, "SR"), null);
  assert.strictEqual(__test._cacheKey(["A"], ["B"], 5), __test._cacheKey(["A"], ["B"], "ARAM"));
});

// --- S144-T-1347 / 1348: fetch lifetime and failure backoff ----------------

function stubFetch(impl) {
  const calls = [];
  const saved = globalThis.fetch;
  globalThis.fetch = (url, opts) => {
    calls.push({ url, opts });
    return impl(url, opts);
  };
  return { calls, restore: () => { globalThis.fetch = saved; } };
}

test("a successful fetch caches the body and calls onLand once", async () => {
  const f = stubFetch(() => Promise.resolve({ ok: true, json: () => Promise.resolve(OK) }));
  try {
    let landed = 0;
    fetchCcBlendedEhpThreat(["Leona", "Jinx"], ["Morgana"], "sr", () => { landed += 1; });
    await tick();
    assert.strictEqual(landed, 1);
    assert.strictEqual(f.calls.length, 1);
    assert.match(f.calls[0].url, /^\/api\/cc-blended-ehp-threat\?ally=Leona%2CJinx&enemy=Morgana&mode=SR$/);
    assert.deepStrictEqual(getCachedCcBlendedEhpThreat(["Jinx", "Leona"], ["Morgana"], "SR"), OK);
    assert.strictEqual(getCcBlendedEhpThreatCacheCount(), 1);
    fetchCcBlendedEhpThreat(["Leona", "Jinx"], ["Morgana"], "SR");
    assert.strictEqual(f.calls.length, 1, "a fresh entry is not refetched");
  } finally {
    f.restore();
  }
});

test("S144-T-1347 a request that never settles is aborted after the timeout", async (t) => {
  t.mock.timers.enable({ apis: ["setTimeout", "Date"] });
  const f = stubFetch((url, opts) => new Promise((resolve, reject) => {
    opts.signal.addEventListener("abort", () => reject(new Error("aborted")));
  }));
  try {
    fetchCcBlendedEhpThreat(["Annie"], ["Ahri"], "SR");
    assert.strictEqual(f.calls.length, 1);
    assert.ok(f.calls[0].opts.signal, "the request carries an abort signal");
    t.mock.timers.tick(__test._CC_FETCH_TIMEOUT_MS + 1);
    await tick();
    assert.strictEqual(f.calls[0].opts.signal.aborted, true);
    t.mock.timers.tick(__test._CC_FAIL_BACKOFF_MS + 1);
    fetchCcBlendedEhpThreat(["Annie"], ["Ahri"], "SR");
    assert.strictEqual(f.calls.length, 2, "the roster is no longer pinned in flight");
  } finally {
    f.restore();
  }
});

test("S144-T-1348 a failed request backs off instead of refetching every tick", async (t) => {
  t.mock.timers.enable({ apis: ["setTimeout", "Date"] });
  const bodies = [
    { ok: false, status: 503, json: () => Promise.resolve({ ok: false }) },
    { ok: true, json: () => Promise.resolve([1, 2]) },
    { ok: true, json: () => Promise.reject(new SyntaxError("bad json")) },
  ];
  for (const body of bodies) {
    _resetCcBlendedEhpThreat();
    const f = stubFetch(() => Promise.resolve(body));
    try {
      let landed = 0;
      fetchCcBlendedEhpThreat(["Annie"], ["Ahri"], "SR", () => { landed += 1; });
      await tick();
      await tick();
      assert.strictEqual(landed, 0);
      assert.strictEqual(getCachedCcBlendedEhpThreat(["Annie"], ["Ahri"], "SR"), null);
      assert.strictEqual(getCcBlendedEhpThreatCacheCount(), 0);
      fetchCcBlendedEhpThreat(["Annie"], ["Ahri"], "SR");
      assert.strictEqual(f.calls.length, 1, "no refetch inside the backoff window");
      t.mock.timers.tick(__test._CC_FAIL_BACKOFF_MS + 1);
      fetchCcBlendedEhpThreat(["Annie"], ["Ahri"], "SR");
      assert.strictEqual(f.calls.length, 2, "a refetch once the backoff elapses");
    } finally {
      f.restore();
    }
  }
});

test("S144-T-1348 a synchronously throwing fetch does not pin the roster", (t) => {
  t.mock.timers.enable({ apis: ["setTimeout", "Date"] });
  const f = stubFetch(() => { throw new TypeError("fetch unavailable"); });
  try {
    assert.doesNotThrow(() => fetchCcBlendedEhpThreat(["Annie"], ["Ahri"], "SR"));
    t.mock.timers.tick(__test._CC_FAIL_BACKOFF_MS + 1);
    fetchCcBlendedEhpThreat(["Annie"], ["Ahri"], "SR");
    assert.strictEqual(f.calls.length, 2);
  } finally {
    f.restore();
  }
});
