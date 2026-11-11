// web/js/panels/ds_combo.test.mjs
//
// DS action-queue combo timeline card (ds_combo.js) - payload shape checks,
// the repaint gate, the request built from the host opts, and the fetch
// lifetime (timeout, failure backoff, bounded cache). Run with `node --test`;
// the gated suite runs it through tests/test_web_panels_node_suite.py.
//
// Every test imports a FRESH module instance (a distinct ?t= query), so the
// module-level caches and repaint signatures never leak between tests. The
// block element is a minimal fake that knows the three child classes the
// panel looks up (input, keystone select, table). No test sets
// globalThis.document, so the keystone fallback reads no rune.

import test from "node:test";
import assert from "node:assert";

let _n = 0;
async function fresh() {
  _n += 1;
  return import(`./ds_combo.js?t=${_n}`);
}

const KIDS = ["dscombo-input", "dscombo-keystone", "dscombo-table"];

function fakeChild() {
  return {
    innerHTML: "", value: "", listeners: {},
    addEventListener(type, fn) { (this.listeners[type] ||= []).push(fn); },
    dispatchEvent(ev) { for (const fn of this.listeners[ev.type] || []) fn(ev); return true; },
  };
}

function fakeBlock(id = "csv-sugg-ds-combo") {
  const kids = {};
  let html = "";
  const el = {
    id, kids, writes: 0,
    get innerHTML() { return html; },
    set innerHTML(v) {
      html = String(v);
      el.writes += 1;
      for (const k of Object.keys(kids)) delete kids[k];
      for (const cls of KIDS) if (html.includes(`class="${cls}"`)) kids[cls] = fakeChild();
    },
    querySelector(sel) { return kids[String(sel).replace(/^\./, "")] || null; },
  };
  return el;
}

const table = (block) => (block.kids["dscombo-table"] || { innerHTML: "" }).innerHTML;

function stubFetch(responder) {
  const calls = [];
  const saved = globalThis.fetch;
  globalThis.fetch = (url, opts) => {
    const call = { url: String(url), opts };
    calls.push(call);
    return responder(call, calls.length);
  };
  return {
    calls,
    query: (i) => new URL(calls[i].url, "https://rc-host").searchParams,
    restore: () => { globalThis.fetch = saved; },
  };
}

function stubTimers() {
  const timeouts = [];
  const saved = { setTimeout: globalThis.setTimeout, clearTimeout: globalThis.clearTimeout };
  globalThis.setTimeout = (fn, ms) => { timeouts.push({ fn, ms, live: true }); return timeouts.length; };
  globalThis.clearTimeout = (h) => { if (timeouts[h - 1]) timeouts[h - 1].live = false; };
  return { timeouts, restore: () => Object.assign(globalThis, saved) };
}

function stubClock(start = 1_000_000) {
  const saved = Date.now;
  let now = start;
  Date.now = () => now;
  return { advance: (ms) => { now += ms; }, restore: () => { Date.now = saved; } };
}

function reply(body) {
  return Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve(body) });
}

function fail(code) {
  return Promise.resolve({ ok: false, status: code,
    json: () => Promise.resolve({ ok: false, error: "DS engine unavailable" }) });
}

const settle = async () => {
  for (let i = 0; i < 8; i += 1) await new Promise((r) => setImmediate(r));
};

function hit(over = {}) {
  return { index: 0, action: "Q", ability_key: "Q", is_ability: true,
    form_name: "Light Binding", rank: 3, t: 0.25, cast_time: 0.25, cooldown_s: 8,
    damage_type: "magic", raw: 200, mitigated: 150, cumulative: 150, status: "ok",
    note: "", ...over };
}

function autoHit(over = {}) {
  return hit({ index: 1, action: "AA", ability_key: "", is_ability: false,
    form_name: "Auto", t: 0.75, raw: 60, mitigated: 40, cumulative: 190, ...over });
}

function ttk(over = {}) {
  return { available: true, target_hp: 1000, combo_mitigated: 190, dps: 253.3,
    rotations_to_kill: 6, ttk_s: 3.95, lethal: false, ...over };
}

function payload(over = {}) {
  return { ok: true, champion: "Lux", champion_name: "Lux", level: 11, mode: "SR",
    sequence: ["Q", "AA"], hits: [hit(), autoHit()],
    totals: { total_raw: 260, total_mitigated: 190, duration_s: 0.75 },
    ttk: ttk(), notes: [], count: 2, elapsed_ms: 3, cached: false, ...over };
}

function opts(over = {}) {
  return { champion: "Lux", level: 11, items: [], seq: ["Q", "AA"],
    target_armor: 80, target_mr: 60, mode: "SR", ...over };
}

// Characterization: valid payloads render the shipped markup.

test("valid payload renders the shipped row, foot and TTK markup", async () => {
  const m = await fresh();
  const b = fakeBlock();
  m.renderDsCombo(b, payload(), { champion: "Lux" });
  const html = table(b);
  assert.ok(html.includes(
    '<div class="dscombo-row"><span class="dscombo-t">0.25s</span>'
    + '<span class="dscombo-act"><span class="dscombo-slot">Q</span>'
    + '<span class="dscombo-name">Light Binding</span></span>'
    + '<span class="dscombo-raw">200</span><span class="dscombo-mit">150</span>'
    + '<span class="dscombo-cum">150</span></div>'), html);
  assert.ok(html.includes('<span class="dscombo-slot">AA</span></span>'), html);
  assert.ok(html.includes('<span class="dscombo-foot-dur">0.75s</span>'), html);
  assert.ok(html.includes('190 dmg <span class="dscombo-foot-raw">(260 raw)</span>'), html);
  assert.ok(html.includes('<span class="dscombo-ttk-verdict">TTK 4.0s</span>'), html);
  assert.ok(html.includes("6 rotations vs 1000 HP (253 DPS)"), html);
});

test("an on-cooldown hit carries the CD badge and the row flag", async () => {
  const m = await fresh();
  const b = fakeBlock();
  m.renderDsCombo(b, payload({ hits: [hit({ status: "on_cooldown" })] }), {});
  assert.ok(table(b).includes('data-dscombo-cd="1"'));
  assert.ok(table(b).includes('<span class="dscombo-badge">CD</span>'));
});

test("a lethal combo reads LETHAL with the target HP", async () => {
  const m = await fresh();
  const b = fakeBlock();
  m.renderDsCombo(b, payload({ ttk: ttk({ lethal: true, target_hp: 150 }) }), {});
  assert.ok(table(b).includes("LETHAL"));
  assert.ok(table(b).includes("one combo kills 150 HP (253 DPS)"));
});

test("an identical payload is not rewritten (dedup gate kept)", async () => {
  const m = await fresh();
  const b = fakeBlock();
  m.renderDsCombo(b, payload(), {});
  b.kids["dscombo-table"].innerHTML = "SENTINEL";
  m.renderDsCombo(b, payload(), {});
  assert.strictEqual(table(b), "SENTINEL");
});

test("the keystone select nudges the input so the host refetches", async () => {
  const m = await fresh();
  const b = fakeBlock();
  m.renderDsCombo(b, null, { champion: "Lux" });
  let seen = 0;
  b.kids["dscombo-input"].addEventListener("input", () => { seen += 1; });
  b.kids["dscombo-keystone"].dispatchEvent(new Event("change"));
  assert.strictEqual(seen, 1);
});

// S144-T-920: a junk hit no longer throws, and the repaint signature covers
// every rendered field.

test("S144-T-920 a null or non-object hit is skipped, never thrown", async () => {
  const m = await fresh();
  const b = fakeBlock();
  assert.doesNotThrow(() => m.renderDsCombo(b, payload({ hits: [null, 7, "x", [1], hit()] }), {}));
  assert.ok(table(b).includes("Light Binding"));
  assert.strictEqual((table(b).match(/class="dscombo-row"/g) || []).length, 1);
});

test("S144-T-920 a change in only the hit clock repaints", async () => {
  const m = await fresh();
  const b = fakeBlock();
  m.renderDsCombo(b, payload(), {});
  m.renderDsCombo(b, payload({ hits: [hit({ t: 0.5 }), autoHit()] }), {});
  assert.ok(table(b).includes("0.50s"), table(b));
});

test("S144-T-920 a change in only raw, form name or totals repaints", async () => {
  const m = await fresh();
  const b = fakeBlock();
  m.renderDsCombo(b, payload(), {});
  m.renderDsCombo(b, payload({ hits: [hit({ raw: 321, form_name: "Lucent" }), autoHit()],
    totals: { total_raw: 381, total_mitigated: 190, duration_s: 1.25 } }), {});
  const html = table(b);
  assert.ok(html.includes('<span class="dscombo-raw">321</span>'), html);
  assert.ok(html.includes("Lucent"), html);
  assert.ok(html.includes("1.25s"), html);
  assert.ok(html.includes("(381 raw)"), html);
});

test("S144-T-920 a table write that threw is retried, not deduped", async () => {
  const m = await fresh();
  const b = fakeBlock();
  m.renderDsCombo(b, null, { champion: "Lux" });
  const tbl = b.kids["dscombo-table"];
  let html = "";
  let throwOnce = true;
  Object.defineProperty(tbl, "innerHTML", {
    get: () => html,
    set: (v) => { if (throwOnce) { throwOnce = false; throw new Error("dom"); } html = String(v); },
  });
  assert.throws(() => m.renderDsCombo(b, payload(), {}));
  m.renderDsCombo(b, payload(), {});
  assert.ok(html.includes("Light Binding"), "same payload deduped after a failed write");
});

// S144-T-921: junk numbers, text and flags never render as data.

test("S144-T-921 a non-finite, huge or non-number figure renders '-'", async () => {
  const m = await fresh();
  const b = fakeBlock();
  m.renderDsCombo(b, payload({ hits: [hit({ raw: Infinity, mitigated: 1e21, cumulative: "abc", t: {} })],
    totals: { total_raw: NaN, total_mitigated: "9", duration_s: true } }), {});
  const html = table(b);
  assert.ok(!html.includes("Infinity"), html);
  assert.ok(!html.includes("e+"), html);
  assert.ok(!html.includes("NaN"), html);
  assert.ok(html.includes('<span class="dscombo-raw">-</span>'), html);
  assert.ok(html.includes('<span class="dscombo-cum">-</span>'), html);
  assert.ok(html.includes('<span class="dscombo-t">-</span>'), html);
  assert.ok(html.includes('<span class="dscombo-foot-dur">-</span>'), html);
});

test("S144-T-921 a non-text action or form name never renders object text", async () => {
  const m = await fresh();
  const b = fakeBlock();
  m.renderDsCombo(b, payload({ hits: [hit({ action: { a: 1 }, form_name: [1, 2] })] }), {});
  const html = table(b);
  assert.ok(!html.includes("[object Object]"), html);
  assert.ok(!html.includes("1,2"), html);
});

test("S144-T-921 an over-long action is capped", async () => {
  const m = await fresh();
  const b = fakeBlock();
  m.renderDsCombo(b, payload({ hits: [hit({ action: "Q".repeat(500) })] }), {});
  assert.ok(!table(b).includes("Q".repeat(41)), "action not capped");
});

test("S144-T-921 only the boolean true reads LETHAL", async () => {
  const m = await fresh();
  const b = fakeBlock();
  m.renderDsCombo(b, payload({ ttk: ttk({ lethal: "false" }) }), {});
  assert.ok(!table(b).includes("LETHAL"), table(b));
  assert.ok(table(b).includes("TTK 4.0s"), table(b));
});

test("S144-T-921 a junk available flag or junk TTK figures draw no headline", async () => {
  for (const bad of [
    { available: "yes" },
    { available: true, target_hp: null },
    { available: true, ttk_s: Infinity },
    { available: true, rotations_to_kill: "abc" },
    { available: true, rotations_to_kill: 0 },
    { available: true, dps: "x" },
  ]) {
    const m = await fresh();
    const b = fakeBlock();
    m.renderDsCombo(b, payload({ ttk: ttk(bad) }), {});
    assert.ok(!table(b).includes("dscombo-ttk"), JSON.stringify(bad) + " -> " + table(b));
  }
});

test("S144-T-921 a truthy non-true ok is not a timeline", async () => {
  const m = await fresh();
  const b = fakeBlock();
  m.renderDsCombo(b, payload({ ok: 1 }), {});
  assert.ok(!table(b).includes("dscombo-row"), table(b));
});

// S144-T-922: the fetch lifetime.

test("S144-T-922 a hung fetch is aborted after 15 s and the key is not pinned", async () => {
  const clock = stubClock();
  const timers = stubTimers();
  const f = stubFetch((call) => new Promise((_, rej) => {
    call.opts.signal.addEventListener("abort", () => rej(new Error("aborted")));
  }));
  try {
    const m = await fresh();
    m.fetchDsCombo(opts());
    assert.strictEqual(f.calls.length, 1);
    const t = timers.timeouts.find((x) => x.ms === 15000);
    assert.ok(t, "no 15 s abort timer");
    t.fn();
    await settle();
    clock.advance(31_000);
    m.fetchDsCombo(opts());
    assert.strictEqual(f.calls.length, 2, "key stayed pinned in flight");
  } finally { f.restore(); timers.restore(); clock.restore(); }
});

test("S144-T-922 a successful fetch clears its abort timer", async () => {
  const timers = stubTimers();
  const f = stubFetch(() => reply(payload()));
  try {
    const m = await fresh();
    m.fetchDsCombo(opts());
    await settle();
    assert.strictEqual(timers.timeouts.filter((x) => x.live).length, 0);
  } finally { f.restore(); timers.restore(); }
});

test("S144-T-922 a failed fetch backs off 30 s instead of refetching every tick", async () => {
  const clock = stubClock();
  const f = stubFetch(() => fail(503));
  try {
    const m = await fresh();
    m.fetchDsCombo(opts());
    await settle();
    m.fetchDsCombo(opts());
    m.fetchDsCombo(opts());
    assert.strictEqual(f.calls.length, 1, "refetched inside the backoff");
    clock.advance(31_000);
    m.fetchDsCombo(opts());
    assert.strictEqual(f.calls.length, 2, "never retried after the backoff");
  } finally { f.restore(); clock.restore(); }
});

test("S144-T-922 a failed fetch shows a degraded line and repaints the host", async () => {
  const f = stubFetch(() => fail(503));
  try {
    const m = await fresh();
    let landed = 0;
    m.fetchDsCombo(opts(), () => { landed += 1; });
    await settle();
    assert.strictEqual(landed, 1, "host not told the fetch ended");
    const b = fakeBlock();
    m.renderDsCombo(b, m.getCachedDsCombo(opts()), {});
    assert.ok(table(b).includes("combo timeline unavailable - retrying"), table(b));
    assert.ok(!table(b).includes("DS engine unavailable"), "raw error surfaced");
  } finally { f.restore(); }
});

test("S144-T-922 a network error or a non-object JSON body is a failure, never cached", async () => {
  for (const responder of [
    () => Promise.reject(new Error("net down")),
    () => reply(null), () => reply([1, 2]), () => reply("x"), () => reply(5),
  ]) {
    const f = stubFetch(responder);
    try {
      const m = await fresh();
      m.fetchDsCombo(opts());
      await settle();
      assert.strictEqual(m.getDsComboCacheCount(), 0);
      const got = m.getCachedDsCombo(opts());
      assert.ok(got && got.ok === false && got.reason === "unavailable", JSON.stringify(got));
    } finally { f.restore(); }
  }
});

test("S144-T-922 a throwing fetch call does not escape or pin the key", async () => {
  const clock = stubClock();
  const saved = globalThis.fetch;
  let n = 0;
  globalThis.fetch = () => { n += 1; throw new TypeError("bad"); };
  try {
    const m = await fresh();
    assert.doesNotThrow(() => m.fetchDsCombo(opts()));
    clock.advance(31_000);
    m.fetchDsCombo(opts());
    assert.strictEqual(n, 2);
  } finally { globalThis.fetch = saved; clock.restore(); }
});

// S144-T-923: the cache key and the cache bound.

test("S144-T-923 a different target max HP is its own request, not another's TTK", async () => {
  const f = stubFetch(() => reply(payload()));
  try {
    const m = await fresh();
    m.fetchDsCombo(opts({ target_max_hp: 1000 }));
    await settle();
    assert.strictEqual(m.getCachedDsCombo(opts({ target_max_hp: 2500 })), null);
    m.fetchDsCombo(opts({ target_max_hp: 2500 }));
    m.fetchDsCombo(opts({ target_bonus_hp: 300 }));
    assert.strictEqual(f.calls.length, 3);
    assert.strictEqual(f.query(1).get("target_max_hp"), "2500");
    assert.strictEqual(f.query(2).get("target_bonus_hp"), "300");
  } finally { f.restore(); }
});

test("S144-T-923 the cache key is unambiguous", async () => {
  const m = await fresh();
  const k = m.__test._cacheKey;
  const n = m.__test._normOpts;
  const a = k(n(opts({ seq: ["Q|0"], target_armor: 0, target_mr: 0, mode: "SR" })));
  const b = k(n(opts({ seq: ["Q"], target_armor: 0, target_mr: 0, mode: "0|SR" })));
  assert.strictEqual(typeof a, "string");
  assert.notStrictEqual(a, b);
});

test("S144-T-923 the response cache is bounded", async () => {
  const clock = stubClock();
  const f = stubFetch(() => reply(payload()));
  try {
    const m = await fresh();
    for (let i = 0; i < 150; i += 1) {
      clock.advance(10);
      m.fetchDsCombo(opts({ seq: ["Q", "AA", `W${i}`] }));
      await settle();
    }
    assert.strictEqual(f.calls.length, 150);
    assert.ok(m.getDsComboCacheCount() <= 64, `cache grew to ${m.getDsComboCacheCount()}`);
    // The newest entry survives the eviction.
    assert.ok(m.getCachedDsCombo(opts({ seq: ["Q", "AA", "W149"] })));
  } finally { f.restore(); clock.restore(); }
});

// S144-T-924: junk host opts never reach the query.

test("S144-T-924 a non-text or blank champion sends nothing", async () => {
  const f = stubFetch(() => reply(payload()));
  try {
    const m = await fresh();
    for (const c of [{}, ["Lux"], "   ", 5, true]) m.fetchDsCombo(opts({ champion: c }));
    assert.strictEqual(f.calls.length, 0);
    assert.strictEqual(m.getCachedDsCombo(opts({ champion: {} })), null);
  } finally { f.restore(); }
});

test("S144-T-924 a junk level, armor or MR is coerced before the query", async () => {
  const f = stubFetch(() => reply(payload()));
  try {
    const m = await fresh();
    m.fetchDsCombo(opts({ level: "abc", target_armor: Infinity, target_mr: -5 }));
    m.fetchDsCombo(opts({ level: 40, target_armor: "55", target_mr: {} }));
    assert.strictEqual(f.query(0).get("level"), "11");
    assert.strictEqual(f.query(0).get("target_armor"), "0");
    assert.strictEqual(f.query(0).get("target_mr"), "0");
    assert.strictEqual(f.query(1).get("level"), "18");
    assert.strictEqual(f.query(1).get("target_armor"), "55");
    assert.strictEqual(f.query(1).get("target_mr"), "0");
  } finally { f.restore(); }
});

test("S144-T-924 junk rune, item and seq entries are dropped", async () => {
  const f = stubFetch(() => reply(payload()));
  try {
    const m = await fresh();
    m.fetchDsCombo(opts({ runes: [null, {}, " 8112 ", "abc", 8005],
      items: [null, {}, 3078, " 3153 ", "a,b"], seq: [null, {}, "Q", " AA "] }));
    assert.strictEqual(f.calls.length, 1);
    assert.strictEqual(f.query(0).get("runes"), "8112,8005");
    assert.strictEqual(f.query(0).get("items"), "3078,3153");
    assert.strictEqual(f.query(0).get("seq"), "Q,AA");
  } finally { f.restore(); }
});

test("S144-T-924 a junk mode falls back to SR, a text mode is upper-cased", async () => {
  const f = stubFetch(() => reply(payload()));
  try {
    const m = await fresh();
    m.fetchDsCombo(opts({ mode: {} }));
    m.fetchDsCombo(opts({ mode: " aram " }));
    assert.strictEqual(f.query(0).get("mode"), "SR");
    assert.strictEqual(f.query(1).get("mode"), "ARAM");
  } finally { f.restore(); }
});

test("S144-T-924 parseSeqInput reads text only", async () => {
  const m = await fresh();
  assert.deepStrictEqual(m.parseSeqInput(" q, aa ,,w "), ["Q", "AA", "W"]);
  assert.deepStrictEqual(m.parseSeqInput({}), []);
  assert.deepStrictEqual(m.parseSeqInput(["Q"]), []);
  assert.deepStrictEqual(m.parseSeqInput(null), []);
});

// S144-T-925: the input row.

test("S144-T-925 an inherited champion key never seeds the input with a function body", async () => {
  const m = await fresh();
  assert.strictEqual(m.__test.defaultComboFor("constructor"), "Q,AA,W,E,R");
  assert.strictEqual(m.__test.defaultComboFor("toString"), "Q,AA,W,E,R");
  assert.strictEqual(m.__test.defaultComboFor("Lux"), "Q,AA,E,R");
  const b = fakeBlock();
  m.renderDsCombo(b, null, { champion: "constructor" });
  assert.ok(!b.innerHTML.includes("native code"), b.innerHTML);
});

test("S144-T-925 a non-text seqStr never seeds the input with object text", async () => {
  const m = await fresh();
  const b = fakeBlock();
  m.renderDsCombo(b, null, { champion: "Lux", seqStr: { a: 1 } });
  assert.ok(!b.innerHTML.includes("[object Object]"), b.innerHTML);
  assert.ok(b.innerHTML.includes('value="Q,AA,E,R"'), b.innerHTML);
});

test("S144-T-925 the block id is escaped in the id attributes", async () => {
  const m = await fresh();
  const b = fakeBlock('x"><img src=y>');
  m.renderDsCombo(b, null, {});
  assert.ok(!b.innerHTML.includes("<img"), b.innerHTML);
});

test("S144-T-925 a wiped block rebuilds its input row and paints the timeline", async () => {
  const m = await fresh();
  const b = fakeBlock();
  m.renderDsCombo(b, null, { champion: "Lux" });
  b.innerHTML = "";
  m.renderDsCombo(b, payload(), { champion: "Lux" });
  assert.ok(b.kids["dscombo-input"], "input row not rebuilt");
  assert.ok(table(b).includes("Light Binding"), "timeline not painted");
});

// S144-T-926: an empty sequence reads as a prompt, not as loading.

test("S144-T-926 a cleared action queue prompts for input", async () => {
  const f = stubFetch(() => reply(payload()));
  try {
    const m = await fresh();
    m.fetchDsCombo(opts({ seq: [] }));
    assert.strictEqual(f.calls.length, 0);
    const b = fakeBlock();
    m.renderDsCombo(b, m.getCachedDsCombo(opts({ seq: [] })), {});
    assert.ok(table(b).includes("enter an action queue above"), table(b));
  } finally { f.restore(); }
});

test("S144-T-926 a cold key still reads 'no timeline yet'", async () => {
  const m = await fresh();
  assert.strictEqual(m.getCachedDsCombo(opts()), null);
  const b = fakeBlock();
  m.renderDsCombo(b, null, {});
  assert.ok(table(b).includes("no timeline yet"));
});
