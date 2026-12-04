// web/js/panels/spike_curve.test.mjs
//
// R81 F1 - early/mid/late phase-strength strip on the active-match sparkline.
// Pure-logic + render tests for the phase strip added beneath the spike-curve
// sparkline. Run with `node --test`.
//
// renderSpikeCurve only touches parentEl.{id, clientWidth, dataset, innerHTML}
// so a minimal fake element (no jsdom) exercises the full innerHTML write. The
// key contract pinned here: the strip paints in the SAME innerHTML assignment
// as the SVG, and a missing / malformed ctx.phases appends NOTHING (fail-soft,
// sparkline byte-identical to the pre-R81 render). ASCII only.

import test from "node:test";
import assert from "node:assert";

import {
  renderSpikeCurve,
  fetchSpikeCurve,
  getCachedSpikeCurve,
  _resetSpikeCurve,
  __test,
} from "./spike_curve.js";

const { _phaseStrip, _validPhaseSide } = __test;

// Minimal DOM stand-in: renderSpikeCurve writes id/clientWidth/dataset/innerHTML.
function fakeEl(id) {
  return { id: id || "am-spike-curve", clientWidth: 320, dataset: {}, innerHTML: "" };
}

// Two non-degenerate curves so the render takes the SVG (not empty) branch.
function curve() {
  const out = [];
  for (let m = 0; m <= 40; m++) out.push({ minute: m, power: 100 + m });
  return out;
}

const PHASES = {
  ally: { early: "green", mid: "yellow", late: "red" },
  enemy: { early: "red", mid: "yellow", late: "green" },
};

test("_validPhaseSide: accepts a full valid color triple", () => {
  assert.strictEqual(_validPhaseSide({ early: "green", mid: "yellow", late: "red" }), true);
});

test("_validPhaseSide: rejects missing / bad / non-object sides", () => {
  assert.strictEqual(_validPhaseSide(null), false);
  assert.strictEqual(_validPhaseSide(undefined), false);
  assert.strictEqual(_validPhaseSide({ early: "green", mid: "yellow" }), false); // missing late
  assert.strictEqual(_validPhaseSide({ early: "blue", mid: "yellow", late: "red" }), false); // bad color
  assert.strictEqual(_validPhaseSide("green"), false);
});

test("_phaseStrip: null / malformed -> empty string (append nothing)", () => {
  assert.strictEqual(_phaseStrip(null), "");
  assert.strictEqual(_phaseStrip(undefined), "");
  assert.strictEqual(_phaseStrip({}), "");
  assert.strictEqual(_phaseStrip({ ally: PHASES.ally }), ""); // enemy missing
  assert.strictEqual(_phaseStrip({ ally: { early: "green" }, enemy: PHASES.enemy }), "");
});

test("_phaseStrip: valid phases -> 2 rows, right color classes on right cells", () => {
  const html = _phaseStrip(PHASES);
  assert.ok(html.includes("spk-phases"));
  assert.ok(html.includes("You"));
  assert.ok(html.includes("Enemy"));
  // ally early = green, late = red; enemy early = red, late = green.
  assert.ok(html.includes("spk-phase-green"));
  assert.ok(html.includes("spk-phase-yellow"));
  assert.ok(html.includes("spk-phase-red"));
  // Cell labels E / M / L present.
  assert.ok(html.includes(">E</span>"));
  assert.ok(html.includes(">M</span>"));
  assert.ok(html.includes(">L</span>"));
  // Hover titles map color -> word.
  assert.ok(html.includes('title="early: strong"')); // ally early green
  assert.ok(html.includes('title="late: weak"'));     // ally late red
  assert.ok(html.includes('title="mid: even"'));       // yellow
});

test("_phaseStrip: exactly two rows rendered (You then Enemy)", () => {
  const html = _phaseStrip(PHASES);
  const rows = html.split("spk-phase-row").length - 1;
  assert.strictEqual(rows, 2);
  assert.ok(html.indexOf("You") < html.indexOf("Enemy"), "You row before Enemy row");
});

test("render: phases present -> sparkline AND strip in one innerHTML write", () => {
  const el = fakeEl();
  renderSpikeCurve(el, curve(), curve(), { ally: 20, enemy: 20 }, 15, {
    item_minutes: [],
    phases: PHASES,
  });
  assert.ok(el.innerHTML.includes("<svg"), "sparkline SVG present");
  assert.ok(el.innerHTML.includes("spk-phases"), "phase strip present");
  assert.strictEqual(el.dataset.spkState, "ready");
});

test("render: phases ABSENT -> byte-identical to no-phases; NO .spk-phases", () => {
  const withoutKey = fakeEl();
  renderSpikeCurve(withoutKey, curve(), curve(), { ally: 20, enemy: 20 }, 15, {
    item_minutes: [],
  });
  const nullPhases = fakeEl();
  renderSpikeCurve(nullPhases, curve(), curve(), { ally: 20, enemy: 20 }, 15, {
    item_minutes: [],
    phases: null,
  });
  // Fail-soft: no strip at all.
  assert.ok(!withoutKey.innerHTML.includes("spk-phases"), "no strip when phases absent");
  assert.ok(!nullPhases.innerHTML.includes("spk-phases"), "no strip when phases null");
  // And the two absent-phase renders are byte-identical to each other.
  assert.strictEqual(withoutKey.innerHTML, nullPhases.innerHTML);
});

test("render: malformed phases -> fail-soft, no strip, sparkline intact", () => {
  const el = fakeEl();
  renderSpikeCurve(el, curve(), curve(), { ally: 20, enemy: 20 }, 15, {
    item_minutes: [],
    phases: { ally: { early: "green" }, enemy: PHASES.enemy }, // ally incomplete
  });
  assert.ok(el.innerHTML.includes("<svg"), "sparkline still renders");
  assert.ok(!el.innerHTML.includes("spk-phases"), "malformed phases append nothing");
});

test("render: phases-present vs phases-absent produce different innerHTML (repaint)", () => {
  const absent = fakeEl();
  renderSpikeCurve(absent, curve(), curve(), { ally: 20, enemy: 20 }, 15, { item_minutes: [] });
  const present = fakeEl();
  renderSpikeCurve(present, curve(), curve(), { ally: 20, enemy: 20 }, 15, {
    item_minutes: [],
    phases: PHASES,
  });
  assert.notStrictEqual(absent.innerHTML, present.innerHTML);
});

// ------------------------------------------------------------------------
// S144-T-864..871 - true-audit hardening. The payload is server-authored but
// arrives over HTTP as JSON: every field is treated as untrusted shape.

const IDS_A = [1, 2, 3, 4, 5];
const IDS_E = [6, 7, 8, 9, 10];

function svgNumbersClean(html) {
  return !/NaN|Infinity|undefined/.test(html);
}

function polyPoints(html, cls) {
  const m = new RegExp(`class="${cls}" points="([^"]*)"`).exec(html);
  return m ? m[1].split(" ").filter(Boolean).map((p) => p.split(",").map(Number)) : null;
}

function countOf(html, re) {
  return (html.match(re) || []).length;
}

test("S144-T-864: a null / non-object curve entry never throws; the rest still plots", () => {
  _resetSpikeCurve();
  const el = fakeEl("t864");
  const ally = curve();
  ally[5] = null;
  ally[6] = "x";
  ally[7] = 42;
  assert.doesNotThrow(() => renderSpikeCurve(el, ally, curve(), { ally: 20, enemy: 20 }, 15, {}));
  assert.strictEqual(el.dataset.spkState, "ready");
  assert.strictEqual(polyPoints(el.innerHTML, "spk-ally").length, 38);
  const only = fakeEl("t864b");
  assert.doesNotThrow(() => renderSpikeCurve(only, [null, null], [undefined], null, null, {}));
  assert.strictEqual(only.dataset.spkState, "empty");
});

test("S144-T-865: junk power / minute never writes NaN or Infinity and never flattens the scale", () => {
  _resetSpikeCurve();
  const el = fakeEl("t865");
  const ally = curve();
  ally[3] = { minute: 3, power: Infinity };
  ally[4] = { minute: 4, power: NaN };
  ally[8] = { minute: 8, power: "abc" };
  ally[9] = { minute: "nine", power: 50 };
  ally[10] = { minute: 10, power: -500 };
  renderSpikeCurve(el, ally, curve(), { ally: 20, enemy: 20 }, 15, {});
  assert.ok(svgNumbersClean(el.innerHTML), "no NaN / Infinity in the SVG");
  const ys = new Set(polyPoints(el.innerHTML, "spk-enemy").map((p) => p[1]));
  assert.ok(ys.size > 5, "a single Infinity must not collapse the Y scale");
  for (const [x, y] of polyPoints(el.innerHTML, "spk-ally")) {
    assert.ok(y <= 40 && y >= 0, `y ${y} inside the 40px box`);
    assert.ok(x >= 0 && x <= 320, `x ${x} inside the box`);
  }
});

test("S144-T-866: peaks coerce to an integer minute 0..40; markup in a peak never reaches the DOM", () => {
  _resetSpikeCurve();
  const el = fakeEl("t866");
  const evil = "\"><img src=x onerror=alert(1)>";
  renderSpikeCurve(el, curve(), curve(), { ally: evil, enemy: NaN }, 15, {});
  assert.ok(!el.innerHTML.includes("<img"), "peak markup must not be interpolated");
  assert.ok(!el.innerHTML.includes("onerror"), "peak markup must not be interpolated");
  assert.ok(el.innerHTML.includes("ally spike ~m?"));
  assert.ok(el.innerHTML.includes("enemy spike ~m?"));
  assert.strictEqual(countOf(el.innerHTML, /<polygon/g), 0, "no triangle for a junk peak");
  const ok = fakeEl("t866b");
  renderSpikeCurve(ok, curve(), curve(), { ally: 12.6, enemy: 99 }, 15, {});
  assert.ok(ok.innerHTML.includes("ally spike ~m13"));
  assert.ok(ok.innerHTML.includes("enemy spike ~m?"), "out-of-range peak reads as unknown");
  assert.strictEqual(countOf(ok.innerHTML, /<polygon/g), 1);
  assert.ok(svgNumbersClean(ok.innerHTML));
});

test("S144-T-867: item_minutes and now_minute junk is dropped, never drawn as NaN or off the box", () => {
  _resetSpikeCurve();
  const el = fakeEl("t867");
  renderSpikeCurve(el, curve(), curve(), null, "abc", {
    item_minutes: [8, "x", null, NaN, -3, 99, Infinity, 20],
  });
  assert.ok(svgNumbersClean(el.innerHTML));
  assert.strictEqual(countOf(el.innerHTML, /<line /g), 2, "only the two valid item ticks");
  const el2 = fakeEl("t867b");
  renderSpikeCurve(el2, curve(), curve(), null, 15, { item_minutes: "8,16" });
  assert.strictEqual(countOf(el2.innerHTML, /<line /g), 1, "only the now marker");
});

test("S144-T-868: the repaint gate covers the phase strip and a null-vs-zero peak", () => {
  _resetSpikeCurve();
  const el = fakeEl("t868");
  renderSpikeCurve(el, curve(), curve(), { ally: 20, enemy: 20 }, 15, { item_minutes: [] });
  assert.ok(!el.innerHTML.includes("spk-phases"));
  renderSpikeCurve(el, curve(), curve(), { ally: 20, enemy: 20 }, 15, { item_minutes: [], phases: PHASES });
  assert.ok(el.innerHTML.includes("spk-phases"), "a newly arrived phase strip must repaint");
  const flipped = { ally: PHASES.enemy, enemy: PHASES.ally };
  const before = el.innerHTML;
  renderSpikeCurve(el, curve(), curve(), { ally: 20, enemy: 20 }, 15, { item_minutes: [], phases: flipped });
  assert.notStrictEqual(el.innerHTML, before, "a changed phase verdict must repaint");
  const pk = fakeEl("t868b");
  renderSpikeCurve(pk, curve(), curve(), null, 15, {});
  assert.strictEqual(countOf(pk.innerHTML, /<polygon/g), 0);
  renderSpikeCurve(pk, curve(), curve(), { ally: 0, enemy: 0 }, 15, {});
  assert.strictEqual(countOf(pk.innerHTML, /<polygon/g), 2, "peaks at minute 0 must repaint");
});

test("S144-T-869: a peak minute absent from the curve marks the curve's highest power, as documented", () => {
  _resetSpikeCurve();
  const el = fakeEl("t869");
  const sparse = [{ minute: 0, power: 1 }, { minute: 10, power: 5 }, { minute: 40, power: 2 }];
  renderSpikeCurve(el, sparse, sparse, { ally: 20, enemy: null }, null, {});
  const m = /<polygon points="([^"]*)"/.exec(el.innerHTML);
  assert.ok(m, "triangle drawn");
  const tipY = Number(m[1].split(" ")[2].split(",")[1]);
  // Highest power 5 sits near the top of the box (PAD_TOP 3); zero power sits at 36.
  assert.ok(tipY < 15, `triangle tip y ${tipY} must sit at the highest power, not at zero`);
});

function stubFetch(responder) {
  const calls = [];
  const saved = globalThis.fetch;
  globalThis.fetch = (url, opts) => {
    const call = { url, opts };
    calls.push(call);
    return responder(call);
  };
  return { calls, restore: () => { globalThis.fetch = saved; } };
}

function stubTimers() {
  const timeouts = [];
  const saved = { setTimeout: globalThis.setTimeout, clearTimeout: globalThis.clearTimeout };
  globalThis.setTimeout = (fn, ms) => { timeouts.push({ fn, ms, live: true }); return timeouts.length; };
  globalThis.clearTimeout = (h) => { if (timeouts[h - 1]) timeouts[h - 1].live = false; };
  return { timeouts, restore: () => Object.assign(globalThis, saved) };
}

function okBody() {
  return { ok: true, ally: curve(), enemy: curve(), peaks: { ally: 20, enemy: 20 } };
}

const settle = () => new Promise((r) => setImmediate(r));

test("S144-T-870: a hung fetch is aborted by a timeout and the key can fetch again after the backoff", async () => {
  _resetSpikeCurve();
  const t = stubTimers();
  const savedNow = Date.now;
  let now = 5000000;
  Date.now = () => now;
  const f = stubFetch((call) => new Promise((resolve, reject) => {
    call.opts.signal.addEventListener("abort", () => {
      const e = new Error("aborted");
      e.name = "AbortError";
      reject(e);
    });
  }));
  try {
    fetchSpikeCurve(IDS_A, IDS_E, "SR", null);
    assert.strictEqual(f.calls.length, 1);
    assert.ok(f.calls[0].opts && f.calls[0].opts.signal, "fetch carries an abort signal");
    fetchSpikeCurve(IDS_A, IDS_E, "SR", null);
    assert.strictEqual(f.calls.length, 1, "in flight: not stacked");
    const live = t.timeouts.filter((x) => x.live);
    assert.strictEqual(live.length, 1, "one timeout armed");
    assert.ok(live[0].ms > 0 && live[0].ms <= 30000);
    live[0].fn();
    await settle();
    await settle();
    now += __test._FAIL_BACKOFF_MS + 1;
    fetchSpikeCurve(IDS_A, IDS_E, "SR", null);
    assert.strictEqual(f.calls.length, 2, "after the abort the key fetches again");
  } finally {
    f.restore();
    t.restore();
    Date.now = savedNow;
    _resetSpikeCurve();
  }
});

test("S144-T-870: a landed fetch clears its timeout; a non-true ok is never cached", async () => {
  _resetSpikeCurve();
  const t = stubTimers();
  const savedNow = Date.now;
  let now = 5000000;
  Date.now = () => now;
  let body = { ok: "yes", ally: curve(), enemy: curve() };
  const f = stubFetch(() => Promise.resolve({ ok: true, json: () => Promise.resolve(body) }));
  try {
    fetchSpikeCurve(IDS_A, IDS_E, "SR", null);
    await settle();
    await settle();
    assert.strictEqual(t.timeouts.filter((x) => x.live).length, 0, "timer cleared after landing");
    assert.strictEqual(getCachedSpikeCurve(IDS_A, IDS_E, "SR"), null, "ok must be literally true");
    now += __test._FAIL_BACKOFF_MS + 1;
    body = okBody();
    let landed = 0;
    fetchSpikeCurve(IDS_A, IDS_E, "SR", () => { landed += 1; });
    await settle();
    await settle();
    assert.strictEqual(landed, 1);
    assert.ok(getCachedSpikeCurve(IDS_A, IDS_E, "SR"));
    assert.strictEqual(t.timeouts.filter((x) => x.live).length, 0);
  } finally {
    f.restore();
    t.restore();
    Date.now = savedNow;
    _resetSpikeCurve();
  }
});

test("S144-T-873: an ok:false / HTTP-error / network-error reply backs off instead of refetching every tick", async () => {
  _resetSpikeCurve();
  const savedNow = Date.now;
  let now = 7000000;
  Date.now = () => now;
  const replies = [
    () => Promise.resolve({ ok: true, json: () => Promise.resolve({ ok: false, error: "DS engine unavailable" }) }),
    () => Promise.resolve({ ok: false, status: 503, json: () => Promise.resolve({}) }),
    () => Promise.reject(new TypeError("network")),
  ];
  let i = 0;
  const f = stubFetch(() => replies[i]());
  try {
    for (i = 0; i < replies.length; i++) {
      const before = f.calls.length;
      fetchSpikeCurve(IDS_A, IDS_E, "SR", null);
      await settle();
      await settle();
      assert.strictEqual(f.calls.length, before + 1, `reply ${i}: first fetch fires`);
      for (let tickN = 0; tickN < 5; tickN++) {
        fetchSpikeCurve(IDS_A, IDS_E, "SR", null);
        now += 1000;
      }
      assert.strictEqual(f.calls.length, before + 1, `reply ${i}: 1 s ticks inside the backoff do not refetch`);
      now += __test._FAIL_BACKOFF_MS;
      if (i === replies.length - 1) {
        fetchSpikeCurve(IDS_A, IDS_E, "SR", null);
        assert.strictEqual(f.calls.length, before + 2, "after the backoff the key fetches again");
      }
    }
    assert.ok(__test._FAIL_BACKOFF_MS >= 5000 && __test._FAIL_BACKOFF_MS <= __test._CURVE_TTL_MS);
  } finally {
    f.restore();
    Date.now = savedNow;
    _resetSpikeCurve();
  }
});

test("S144-T-872: data -> placeholder -> same data repaints the curve; a cleared placeholder is rewritten", () => {
  _resetSpikeCurve();
  const el = fakeEl("t872");
  renderSpikeCurve(el, curve(), curve(), { ally: 20, enemy: 20 }, 15, {});
  assert.ok(el.innerHTML.includes("<svg"));
  renderSpikeCurve(el, null, null, null, 15, {});
  assert.strictEqual(el.dataset.spkState, "empty");
  renderSpikeCurve(el, curve(), curve(), { ally: 20, enemy: 20 }, 15, {});
  assert.ok(el.innerHTML.includes("<svg"), "identical data after a placeholder tick must repaint the curve");
  assert.strictEqual(el.dataset.spkState, "ready");
  const ph = fakeEl("t872b");
  renderSpikeCurve(ph, null, null, null, null, {});
  ph.innerHTML = "";
  renderSpikeCurve(ph, null, null, null, null, {});
  assert.ok(ph.innerHTML.includes("spk-empty"), "an externally cleared placeholder is rewritten");
});

test("S144-T-871: the 5-minute TTL is live - a stale entry is served and revalidated once", async () => {
  _resetSpikeCurve();
  const savedNow = Date.now;
  let now = 1000000;
  Date.now = () => now;
  const f = stubFetch(() => Promise.resolve({ ok: true, json: () => Promise.resolve(okBody()) }));
  try {
    fetchSpikeCurve(IDS_A, IDS_E, "SR", null);
    await settle();
    await settle();
    assert.strictEqual(f.calls.length, 1);
    assert.strictEqual(getCachedSpikeCurve(IDS_E, IDS_A, "SR"), null, "a different lineup misses");
    assert.ok(getCachedSpikeCurve(IDS_A.slice().reverse(), IDS_E, "sr"), "order / case insensitive hit");
    assert.strictEqual(f.calls.length, 1, "a fresh hit does not refetch");
    now += __test._CURVE_TTL_MS + 1;
    assert.ok(getCachedSpikeCurve(IDS_A, IDS_E, "SR"), "a stale entry is still served (no flash)");
    assert.strictEqual(f.calls.length, 2, "a stale hit revalidates");
    getCachedSpikeCurve(IDS_A, IDS_E, "SR");
    assert.strictEqual(f.calls.length, 2, "revalidation is not stacked");
  } finally {
    f.restore();
    Date.now = savedNow;
    _resetSpikeCurve();
  }
});

test("S144-T-871: the client cache is bounded and junk ids / mode never throw", async () => {
  _resetSpikeCurve();
  const f = stubFetch(() => Promise.resolve({ ok: true, json: () => Promise.resolve(okBody()) }));
  try {
    assert.doesNotThrow(() => getCachedSpikeCurve("1,2,3,4,5", IDS_E, "SR"));
    assert.strictEqual(getCachedSpikeCurve("1,2,3,4,5", IDS_E, "SR"), null);
    assert.doesNotThrow(() => getCachedSpikeCurve(IDS_A, IDS_E, 7));
    assert.doesNotThrow(() => fetchSpikeCurve(IDS_A, IDS_E, 7, null));
    const before = f.calls.length;
    fetchSpikeCurve([1, 2, 3, 4], IDS_E, "SR", null);
    fetchSpikeCurve(["Ahri", 2, 3, 4, 5], IDS_E, "SR", null);
    fetchSpikeCurve([0, 2, 3, 4, 5], IDS_E, "SR", null);
    fetchSpikeCurve(IDS_A, [6, 7, 8, 9, "10&mode=TFT"], "SR", null);
    fetchSpikeCurve(IDS_A, [6, 7, 8, 9, 1.5], "SR", null);
    assert.strictEqual(f.calls.length, before, "a malformed team never reaches the network");
    const cap = __test._CURVE_MAX_KEYS;
    assert.ok(typeof cap === "number" && cap >= 4, "a numeric key cap is exported");
    for (let i = 0; i < cap + 5; i++) {
      fetchSpikeCurve([i, 2, 3, 4, 5], IDS_E, "SR", null);
      await settle();
      await settle();
    }
    assert.ok(__test._cacheSize() <= cap, `cache holds ${__test._cacheSize()} > cap ${cap}`);
    assert.ok(getCachedSpikeCurve([cap + 4, 2, 3, 4, 5], IDS_E, "SR"), "the newest entry survives");
  } finally {
    f.restore();
    _resetSpikeCurve();
  }
});

// S144-U-614: getCachedSpikeCurve's stale-while-revalidate fetch used to pass
// onLand=null, so the fresh reply sat in the cache until some LATER render
// tick asked again (a quiet stream or the ui_mock page sends none). The
// optional 4th argument is now the revalidation's onLand.
test("S144-U-614: a stale hit's revalidation calls the caller's onLand once the fresh reply lands", async () => {
  _resetSpikeCurve();
  const savedNow = Date.now;
  let now = 2000000;
  Date.now = () => now;
  let body = okBody();
  let fail = false;
  const f = stubFetch(() => Promise.resolve(fail
    ? { ok: false, json: () => Promise.resolve(null) }
    : { ok: true, json: () => Promise.resolve(body) }));
  try {
    fetchSpikeCurve(IDS_A, IDS_E, "SR", null);
    await settle();
    await settle();
    const first = getCachedSpikeCurve(IDS_A, IDS_E, "SR");
    assert.ok(first, "premise: the first reply is cached");
    let landed = 0;
    const onLand = () => { landed += 1; };
    // A fresh hit neither refetches nor calls onLand.
    assert.strictEqual(getCachedSpikeCurve(IDS_A, IDS_E, "SR", onLand), first);
    await settle();
    await settle();
    assert.strictEqual(f.calls.length, 1, "a fresh hit does not refetch");
    assert.strictEqual(landed, 0, "a fresh hit does not call onLand");
    // Stale: the old reply is served and the revalidation carries onLand.
    now += __test._CURVE_TTL_MS + 1;
    body = { ...okBody(), peaks: { ally: 31, enemy: 12 } };
    assert.strictEqual(getCachedSpikeCurve(IDS_A, IDS_E, "SR", onLand), first,
      "the stale reply is still served (no flash)");
    assert.strictEqual(f.calls.length, 2, "premise: the stale hit revalidated");
    assert.strictEqual(landed, 0, "onLand waits for the reply");
    await settle();
    await settle();
    assert.strictEqual(landed, 1, "the fresh reply calls onLand");
    const fresh = getCachedSpikeCurve(IDS_A, IDS_E, "SR", onLand);
    assert.deepStrictEqual(fresh.peaks, { ally: 31, enemy: 12 }, "the fresh reply is cached");
    await settle();
    assert.strictEqual(landed, 1, "a fresh hit after the landing does not call onLand again");
    // A failed revalidation keeps the stale reply and does not call onLand.
    now += __test._CURVE_TTL_MS + 1;
    fail = true;
    assert.strictEqual(getCachedSpikeCurve(IDS_A, IDS_E, "SR", onLand), fresh);
    assert.strictEqual(f.calls.length, 3);
    await settle();
    await settle();
    assert.strictEqual(landed, 1, "a failed revalidation does not call onLand");
    assert.strictEqual(getCachedSpikeCurve(IDS_A, IDS_E, "SR", onLand), fresh, "the stale reply survives a failure");
    // The 3-argument form still works (no onLand, no throw).
    assert.doesNotThrow(() => getCachedSpikeCurve(IDS_A, IDS_E, "SR"));
  } finally {
    f.restore();
    Date.now = savedNow;
    _resetSpikeCurve();
  }
});
