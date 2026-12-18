// web/js/panels/branch_review.test.mjs
//
// Post-game DECISION BRANCHES card (branch_review.js) - payload shape checks,
// the repaint gate and the fetch lifetime. Run with `node --test`; the gated
// suite runs it through tests/test_web_panels_node_suite.py.
//
// Every test imports a FRESH module instance (a distinct ?t= query), so the
// module-level signature and fetch sequence never leak between tests. The DOM
// is a minimal fake: the five mounts the panel looks up by id.

import test from "node:test";
import assert from "node:assert";

let _n = 0;
async function fresh() {
  _n += 1;
  return import(`./branch_review.js?t=${_n}`);
}

const IDS = ["lm-branch-review", "lm-br-list", "lm-br-meta", "lm-br-note", "lm-br-empty"];

function fakeDom() {
  const m = {};
  for (const id of IDS) m[id] = { id, innerHTML: "", textContent: "", hidden: true };
  const saved = globalThis.document;
  globalThis.document = { getElementById: (id) => m[id] || null };
  return {
    html: () => m["lm-br-list"].innerHTML,
    meta: () => m["lm-br-meta"].textContent,
    note: () => m["lm-br-note"].textContent,
    noteHidden: () => m["lm-br-note"].hidden,
    wrapHidden: () => m["lm-branch-review"].hidden,
    emptyHidden: () => m["lm-br-empty"].hidden,
    listHidden: () => m["lm-br-list"].hidden,
    restore: () => { globalThis.document = saved; },
  };
}

function stubFetch(responder) {
  const calls = [];
  const saved = globalThis.fetch;
  globalThis.fetch = (url, opts) => {
    const call = { url, opts };
    calls.push(call);
    return responder(call, calls.length);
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

function reply(body) {
  return Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve(body) });
}

const settle = async () => {
  for (let i = 0; i < 8; i += 1) await new Promise((r) => setImmediate(r));
};

function choice(over = {}) {
  return { key: "A", label: "Force a short trade", expected_outcome: "net swing +0.25",
    confidence: "high", ...over };
}

function branch(over = {}) {
  return { game_time_s: 125, band: "L6", level: 6, item_count: 1,
    choices: [choice()], native_action: "POKE PHASE", cv_override: null,
    covered: true, precompute_excluded: false, ...over };
}

function payload(over = {}) {
  return { game_run_id: "run-one", game_id: "1000000001", mode: "aram",
    my_champion: "Annie", enemy: "Caitlyn", branches: [branch()],
    branch_count: 1, ticks_total: 3, legacy_rows_skipped: 0,
    precompute_excluded: false, truncated: false, reason: null, ...over };
}

// S144-T-905: the repaint signature.

test("S144-T-905 a render that threw does not dedup the next identical-id render", async () => {
  const dom = fakeDom();
  try {
    const m = await fresh();
    try { m.renderBranchReview(payload({ branches: [null] })); } catch (_) { /* HEAD threw */ }
    m.renderBranchReview(payload());
    assert.match(dom.html(), /Force a short trade/);
    assert.strictEqual(dom.wrapHidden(), false);
  } finally { dom.restore(); }
});

test("S144-T-905 same run id and branch count but a new enemy repaints the meta", async () => {
  const dom = fakeDom();
  try {
    const m = await fresh();
    m.renderBranchReview(payload({ enemy: null }));
    m.renderBranchReview(payload({ enemy: "Caitlyn" }));
    assert.match(dom.meta(), /Annie vs Caitlyn/);
  } finally { dom.restore(); }
});

test("S144-T-905 same run id and count but a changed legacy count repaints the note", async () => {
  const dom = fakeDom();
  try {
    const m = await fresh();
    m.renderBranchReview(payload());
    m.renderBranchReview(payload({ legacy_rows_skipped: 40 }));
    assert.strictEqual(dom.noteHidden(), false);
    assert.match(dom.note(), /40 older records/);
  } finally { dom.restore(); }
});

test("S144-T-905 same run id and count but changed branch content repaints the list", async () => {
  const dom = fakeDom();
  try {
    const m = await fresh();
    m.renderBranchReview(payload());
    m.renderBranchReview(payload({ branches: [branch({ choices: [choice({ label: "Hold the wave" })] })] }));
    assert.match(dom.html(), /Hold the wave/);
  } finally { dom.restore(); }
});

test("S144-T-905 a DOM write that threw is retried by the next identical render", async () => {
  const dom = fakeDom();
  try {
    const m = await fresh();
    const list = globalThis.document.getElementById("lm-br-list");
    let boom = true;
    let stored = "";
    Object.defineProperty(list, "innerHTML", {
      get() { return stored; },
      set(v) { if (boom) { boom = false; throw new Error("detached"); } stored = v; },
    });
    assert.throws(() => m.renderBranchReview(payload()));
    m.renderBranchReview(payload());
    assert.match(dom.html(), /Force a short trade/);
  } finally { dom.restore(); }
});

test("S144-T-905 an identical payload is still deduped (no rewrite)", async () => {
  const dom = fakeDom();
  try {
    const m = await fresh();
    m.renderBranchReview(payload());
    globalThis.document.getElementById("lm-br-list").innerHTML = "SENTINEL";
    m.renderBranchReview(payload());
    assert.strictEqual(dom.html(), "SENTINEL");
  } finally { dom.restore(); }
});

// S144-T-906: junk elements never throw.

test("S144-T-906 null / non-object branch and choice elements are skipped, never thrown", async () => {
  const dom = fakeDom();
  try {
    const m = await fresh();
    const p = payload({ branches: [null, 7, "x", [], branch({ choices: [null, 3, "y", choice()] })] });
    assert.doesNotThrow(() => m.renderBranchReview(p));
    assert.match(dom.html(), /Force a short trade/);
    assert.strictEqual((dom.html().match(/lm-br-row/g) || []).length, 1);
    assert.strictEqual((dom.html().match(/lm-br-choice"/g) || []).length, 1);
    assert.match(dom.meta(), /1 branches/);
  } finally { dom.restore(); }
});

test("S144-T-906 only junk branches show the empty state", async () => {
  const dom = fakeDom();
  try {
    const m = await fresh();
    m.renderBranchReview(payload({ branches: [null, 5] }));
    assert.strictEqual(dom.emptyHidden(), false);
    assert.strictEqual(dom.html(), "");
  } finally { dom.restore(); }
});

// S144-T-907: non-text fields never render as data.

test("S144-T-907 object / array / bool text fields never render as object text", async () => {
  const dom = fakeDom();
  try {
    const m = await fresh();
    const junk = [{}, [], [1, 2], true];
    let k = 0;
    for (const j of junk) {
      k += 1;
      m.renderBranchReview(payload({ game_run_id: `run-${k}`, branches: [branch({
        band: j, native_action: j,
        choices: [choice({ key: j, label: j, expected_outcome: j, confidence: j }), choice({ label: "ok" })],
      })] }));
      const html = dom.html();
      assert.doesNotMatch(html, /\[object|function|true|1,2/i, `junk ${JSON.stringify(j)}: ${html}`);
    }
  } finally { dom.restore(); }
});

test("S144-T-907 meta never reads 'null vs' or object text", async () => {
  const dom = fakeDom();
  try {
    const m = await fresh();
    m.renderBranchReview(payload({ my_champion: null, enemy: "Caitlyn" }));
    assert.doesNotMatch(dom.meta(), /null|undefined/);
    assert.match(dom.meta(), /Caitlyn/);
    m.renderBranchReview(payload({ mode: {}, my_champion: [], enemy: {} }));
    assert.doesNotMatch(dom.meta(), /OBJECT|object|null/);
    assert.match(dom.meta(), /1 branches/);
  } finally { dom.restore(); }
});

test("S144-T-907 a junk item count is omitted, a real one renders", async () => {
  const dom = fakeDom();
  try {
    const m = await fresh();
    let k = 0;
    for (const j of ["abc", -3, 1.5, true, {}, "2"]) {
      k += 1;
      m.renderBranchReview(payload({ game_run_id: `r${k}`, branches: [branch({ item_count: j })] }));
      assert.doesNotMatch(dom.html(), /items/, `item_count ${JSON.stringify(j)}`);
    }
    m.renderBranchReview(payload({ game_run_id: "good", branches: [branch({ item_count: 2 })] }));
    assert.match(dom.html(), /2 items/);
  } finally { dom.restore(); }
});

test("S144-T-907 a junk legacy count or a non-bool truncated flag is never disclosed", async () => {
  const dom = fakeDom();
  try {
    const m = await fresh();
    let k = 0;
    for (const j of ["abc", -3, 1.5, true, {}, "40"]) {
      k += 1;
      m.renderBranchReview(payload({ game_run_id: `l${k}`, legacy_rows_skipped: j }));
      assert.strictEqual(dom.noteHidden(), true, `legacy ${JSON.stringify(j)}: ${dom.note()}`);
    }
    for (const j of ["false", 1, {}, "true"]) {
      k += 1;
      m.renderBranchReview(payload({ game_run_id: `t${k}`, truncated: j }));
      assert.strictEqual(dom.noteHidden(), true, `truncated ${JSON.stringify(j)}: ${dom.note()}`);
    }
  } finally { dom.restore(); }
});

test("S144-T-907 free-text fields are capped", async () => {
  const dom = fakeDom();
  try {
    const m = await fresh();
    const long = "x".repeat(5000);
    m.renderBranchReview(payload({ branches: [branch({ band: long, native_action: long,
      choices: [choice({ confidence: long })] })] }));
    assert.ok(dom.html().length < 2000, `html length ${dom.html().length}`);
  } finally { dom.restore(); }
});

test("S144-T-907 a single quote is escaped as well", async () => {
  const m = await fresh();
  assert.strictEqual(m._internals._esc("a'b"), "a&#39;b");
});

// S144-T-908: inherited keys never tint.

test("S144-T-908 an inherited-key confidence never writes a function body into the class", async () => {
  const dom = fakeDom();
  try {
    const m = await fresh();
    let k = 0;
    for (const conf of ["constructor", "__proto__", "toString", "hasOwnProperty", "valueOf"]) {
      k += 1;
      m.renderBranchReview(payload({ game_run_id: `c${k}`, branches: [branch({ choices: [choice({ confidence: conf })] })] }));
      assert.doesNotMatch(dom.html(), /native code|function|\[object/, conf);
      assert.doesNotMatch(dom.html(), /is-(high|mid|low)/, conf);
    }
    m.renderBranchReview(payload({ game_run_id: "hi", branches: [branch({ choices: [choice({ confidence: "HIGH" })] })] }));
    assert.match(dom.html(), /lm-br-conf is-high/);
  } finally { dom.restore(); }
});

// S144-T-909: an unknown clock is "-", never a fabricated 0:00.

test("S144-T-909 fmtClock reads only a real finite non-negative number", async () => {
  const m = await fresh();
  const f = m._internals.fmtClock;
  for (const j of [null, undefined, "", " ", true, false, [], [5], {}, "abc", "125", -1, NaN, Infinity, 1e30]) {
    assert.strictEqual(f(j), "-", `fmtClock(${String(j)})`);
  }
  assert.strictEqual(f(0), "0:00");
  assert.strictEqual(f(59.9), "0:59");
  assert.strictEqual(f(125), "2:05");
  assert.strictEqual(f(3599), "59:59");
  assert.strictEqual(f(3600), "60:00");
});

test("S144-T-909 a null clock renders '-' in the row", async () => {
  const dom = fakeDom();
  try {
    const m = await fresh();
    m.renderBranchReview(payload({ branches: [branch({ game_time_s: null })] }));
    assert.match(dom.html(), /lm-br-clock">-</);
  } finally { dom.restore(); }
});

// S144-T-910: the fetch lifetime.

test("S144-T-910 a hung fetch is aborted on a timer, and the timer is cleared on success", async () => {
  const dom = fakeDom();
  const t = stubTimers();
  const f = stubFetch((call) => new Promise((_res, rej) => {
    call.opts.signal.addEventListener("abort", () => rej(new Error("aborted")));
  }));
  try {
    const m = await fresh();
    const done = m.refreshBranchReview(undefined);
    assert.ok(f.calls[0].opts && f.calls[0].opts.signal, "fetch carries an AbortSignal");
    const live = t.timeouts.filter((x) => x.live);
    assert.strictEqual(live.length, 1, "one abort timer armed");
    assert.ok(live[0].ms > 0 && live[0].ms <= 30000, `timeout ${live[0].ms}`);
    live[0].fn();
    await done;
    assert.strictEqual(f.calls[0].opts.signal.aborted, true);
    assert.strictEqual(dom.wrapHidden(), true);
  } finally { f.restore(); t.restore(); dom.restore(); }
});

test("S144-T-910 a successful fetch clears its abort timer", async () => {
  const dom = fakeDom();
  const t = stubTimers();
  const f = stubFetch(() => reply(payload()));
  try {
    const m = await fresh();
    await m.refreshBranchReview(undefined);
    assert.strictEqual(t.timeouts.filter((x) => x.live).length, 0);
    assert.match(dom.html(), /Force a short trade/);
  } finally { f.restore(); t.restore(); dom.restore(); }
});

test("S144-T-910 an older response never paints over a newer one", async () => {
  const dom = fakeDom();
  let releaseFirst;
  const f = stubFetch((_call, n) => (n === 1
    ? new Promise((res) => { releaseFirst = () => res({ ok: true, json: () => Promise.resolve(payload({ game_run_id: "old", branches: [branch({ choices: [choice({ label: "OLD PATH" })] })] })) }); })
    : reply(payload({ game_run_id: "new", branches: [branch({ choices: [choice({ label: "NEW PATH" })] })] }))));
  try {
    const m = await fresh();
    const a = m.refreshBranchReview(undefined);
    const b = m.refreshBranchReview(undefined);
    await b;
    assert.match(dom.html(), /NEW PATH/);
    releaseFirst();
    await a;
    await settle();
    assert.match(dom.html(), /NEW PATH/);
    assert.doesNotMatch(dom.html(), /OLD PATH/);
  } finally { f.restore(); dom.restore(); }
});

test("S144-T-910 starting a refresh aborts the request it supersedes", async () => {
  const dom = fakeDom();
  const t = stubTimers();
  const f = stubFetch((_call, n) => (n === 1 ? new Promise(() => {}) : reply(payload())));
  try {
    const m = await fresh();
    m.refreshBranchReview(undefined);
    assert.strictEqual(f.calls[0].opts.signal.aborted, false);
    await m.refreshBranchReview(undefined);
    assert.strictEqual(f.calls[0].opts.signal.aborted, true);
    assert.strictEqual(f.calls[1].opts.signal.aborted, false);
  } finally { f.restore(); t.restore(); dom.restore(); }
});

test("S144-T-910 a non-object JSON body hides the card like a dead route", async () => {
  for (const body of [[], "x", 5, true]) {
    const dom = fakeDom();
    const f = stubFetch(() => reply(body));
    try {
      const m = await fresh();
      await m.refreshBranchReview(undefined);
      assert.strictEqual(dom.wrapHidden(), true, `body ${JSON.stringify(body)}`);
    } finally { f.restore(); dom.restore(); }
  }
});

test("S144-T-910 only a text or integer run id reaches the query", async () => {
  const dom = fakeDom();
  const f = stubFetch(() => reply(payload()));
  try {
    const m = await fresh();
    await m.refreshBranchReview(undefined, {});
    await m.refreshBranchReview(undefined, ["a"]);
    await m.refreshBranchReview(undefined, "  ");
    await m.refreshBranchReview(undefined, true);
    await m.refreshBranchReview(undefined, 1.5);
    await m.refreshBranchReview(undefined, " run 1 ");
    await m.refreshBranchReview(undefined, 1000000001);
    const urls = f.calls.map((c) => c.url);
    assert.deepStrictEqual(urls.slice(0, 5), Array(5).fill("/api/branch-review"));
    assert.strictEqual(urls[5], "/api/branch-review?run=run%201");
    assert.strictEqual(urls[6], "/api/branch-review?run=1000000001");
  } finally { f.restore(); dom.restore(); }
});

test("live gate still blanks the card for a live envelope", async () => {
  const dom = fakeDom();
  try {
    const m = await fresh();
    m.renderBranchReview(payload(), { mode_key: "aram", liveclient: { champion: "Annie" } });
    assert.strictEqual(dom.wrapHidden(), true);
    assert.strictEqual(dom.html(), "");
  } finally { dom.restore(); }
});

// S144-U-774: an empty series exposes no list, only the empty line.

test("S144-U-774 the list hides with no rows and shows with rows", async () => {
  const dom = fakeDom();
  try {
    const m = await fresh();
    m.renderBranchReview(payload({ branches: [] }));
    assert.strictEqual(dom.wrapHidden(), false);
    assert.strictEqual(dom.emptyHidden(), false);
    assert.strictEqual(dom.listHidden(), true);
    m.renderBranchReview(payload());
    assert.strictEqual(dom.emptyHidden(), true);
    assert.strictEqual(dom.listHidden(), false);
    m.renderBranchReview(payload({ branches: [null, 7] }));
    assert.strictEqual(dom.emptyHidden(), false);
    assert.strictEqual(dom.listHidden(), true);
  } finally { dom.restore(); }
});

test("S144-U-1028 one item reads '1 item', never '1 items'", async () => {
  const dom = fakeDom();
  try {
    const m = await fresh();
    for (const [n, words] of [[0, "0 items"], [1, "1 item"], [2, "2 items"]]) {
      m.renderBranchReview(payload({ game_run_id: `u1028-${n}`, branches: [branch({ item_count: n })] }));
      assert.match(dom.html(), new RegExp(`\\b${words}\\b(?!s)`), words);
    }
  } finally { dom.restore(); }
});
