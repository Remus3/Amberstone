// web/js/panels/ds_statcheck.test.mjs
//
// DS stat-sandbox card (ds_statcheck.js) - the queue -> DS mode fold, the
// readout built from the /api/ds-statcheck reply, the knob values, the
// champion gate, and the fetch lifetime (superseded replies, timeout,
// failure backoff, bounded cache, repaint signature). Run with `node --test`;
// the gated suite runs it through tests/test_web_panels_node_suite.py.
//
// Every test imports a FRESH module instance (a distinct ?t= query), so the
// module-level caches and repaint signatures never leak between tests. The
// block element is a minimal fake that knows the four mount classes the
// panel builds (host, strip mount, readout mount, strip) and the four knob
// inputs. CHAMPS.byId is the shared items_index map resolveChampNames reads.
// ASCII only.

import test from "node:test";
import assert from "node:assert";

import { CHAMPS } from "../lib/items_index.js";

CHAMPS.byId = { "1": "Annie", "22": "Ashe", "222": "Jinx" };
for (let i = 300; i < 500; i += 1) CHAMPS.byId[String(i)] = "Champ" + i;

let _n = 0;
async function fresh() {
  _n += 1;
  return import(`./ds_statcheck.js?t=${_n}`);
}

function fakeInput(knob, value) {
  return {
    dataset: { knob }, value, listeners: {},
    addEventListener(type, fn) { (this.listeners[type] ||= []).push(fn); },
    fire(type) { for (const fn of this.listeners[type] || []) fn({ type }); },
  };
}

function fakeEl(cls = "") {
  let html = "";
  const el = {
    cls, hidden: false, dataset: {}, kids: [], inputs: [], writes: 0,
    get innerHTML() { return html; },
    set innerHTML(v) {
      html = String(v);
      el.writes += 1;
      el.kids = [];
      el.inputs = [];
      if (html.includes('class="dss-host"')) {
        const host = fakeEl("dss-host");
        for (const k of ["dss-strip-mount", "dss-readout-mount"]) {
          if (html.includes(`class="${k}"`)) host.kids.push(fakeEl(k));
        }
        el.kids.push(host);
      } else if (html.includes('class="dss-strip"')) {
        const strip = fakeEl("dss-strip");
        const re = /data-knob="([a-z_]+)" value="([^"]*)"/g;
        let m;
        while ((m = re.exec(html)) !== null) strip.inputs.push(fakeInput(m[1], m[2]));
        el.kids.push(strip);
      }
    },
    querySelector(sel) {
      const want = String(sel).replace(/^\./, "");
      for (const k of el.kids) {
        if (k.cls === want) return k;
        const deep = k.querySelector(sel);
        if (deep) return deep;
      }
      return null;
    },
    querySelectorAll() { return el.inputs; },
  };
  return el;
}

const readout = (b) => {
  const r = b.querySelector(".dss-readout-mount");
  return r ? r.innerHTML : "";
};
const strip = (b) => b.querySelector(".dss-strip");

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
  return {
    timeouts,
    fire: (ms) => {
      for (const t of timeouts) if (t.live && t.ms === ms) { t.live = false; t.fn(); }
    },
    restore: () => Object.assign(globalThis, saved),
  };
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
  for (let i = 0; i < 10; i += 1) await new Promise((r) => setImmediate(r));
};

function payload(over = {}) {
  return {
    ok: true, champion: "Jinx", dps: 412.5, phase: "mid",
    stats: {
      ad: 110.0, attack_speed: 1.25, crit_chance: 0.5, ap: 0.0,
      hp: 1850.0, armor: 55.0, mr: 38.0, avg_attack_dmg: 95.0,
      raw_attack_dps: 380.0, per_attack_on_hit_damage: 15.0,
    },
    inputs: {
      target_armor: 95, target_mr: 63, target_hp: 0, target_bonus_hp: 0,
      level: 11, mode: "SR", armor_source: "auto", mr_source: "auto",
    },
    count: 10, ...over,
  };
}

const UNAVAILABLE = '<div class="dss-empty">No stat readout available.</div>';

// --- characterization: the shipped markup for a valid reply ----------------

test("valid reply renders the shipped DPS, target and stat-row markup", async () => {
  const m = await fresh();
  const html = m.__test._readoutHtml(payload());
  assert.ok(html.startsWith(
    '<div class="dss-dps"><span class="dss-dps-label">DPS</span>'
    + '<span class="dss-dps-value">412.5</span><span class="dss-phase">mid</span></div>'
    + '<div class="dss-target">vs Armor 95 (auto) / MR 63 (auto)</div>'
    + '<div class="dss-rows">'), html);
  assert.ok(html.includes(
    '<div class="dss-row"><span class="dss-name">Attack Damage</span>'
    + '<span class="dss-val">110.0</span></div>'), html);
  assert.ok(html.includes('<span class="dss-val">1.250</span>'), html);
  assert.ok(html.includes('<span class="dss-name">Crit Chance</span><span class="dss-val">50%</span>'), html);
  assert.ok(html.includes('<span class="dss-name">Health</span><span class="dss-val">1850</span>'), html);
  assert.ok(html.includes('<span class="dss-name">Ability Power</span><span class="dss-val">0.0</span>'), html);
  assert.strictEqual(html.match(/class="dss-row"/g).length, 10);
});

test("a user-set target reads without the (auto) tag; a missing stat row is skipped", async () => {
  const m = await fresh();
  const html = m.__test._readoutHtml(payload({
    inputs: { target_armor: 120, target_mr: 40, armor_source: "user", mr_source: "user" },
    stats: { ad: 70 },
  }));
  assert.ok(html.includes('<div class="dss-target">vs Armor 120 / MR 40</div>'), html);
  assert.strictEqual(html.match(/class="dss-row"/g).length, 1);
});

test("the strip renders four empty knobs with their placeholders", async () => {
  const m = await fresh();
  const html = m.__test._stripHtml({});
  for (const k of ["target_armor", "target_mr", "target_hp", "target_bonus_hp"]) {
    assert.ok(html.includes(`data-knob="${k}" value=""`), k);
  }
  assert.ok(html.includes('placeholder="auto"'));
});

test("an ok:false reply paints the friendly unavailable line, never the error text", async () => {
  const m = await fresh();
  const f = stubFetch(() => reply({ ok: false, error: "unknown champion", detail: "x" }));
  try {
    const b = fakeEl();
    m.renderDsStatcheck(b, { my_champion: 222, queue_id: 420 });
    await settle();
    assert.strictEqual(readout(b), UNAVAILABLE);
    assert.strictEqual(b.hidden, false);
  } finally { f.restore(); }
});

// --- F1: queue -> DS mode ---------------------------------------------------

test("F1: the live Arena queue 1750 (the active-match mount's) folds to ARENA", async () => {
  const m = await fresh();
  assert.strictEqual(m.__test._modeFromQueue(1750), "ARENA");
  assert.strictEqual(m.__test._modeFromQueue(1700), "ARENA");
  assert.strictEqual(m.__test._modeFromQueue(1710), "ARENA");
});

test("F1: ARAM Mayhem 2400 and 920 fold to ARAM; ARURF 900 (a Rift queue) to SR", async () => {
  const m = await fresh();
  assert.strictEqual(m.__test._modeFromQueue(2400), "ARAM");
  assert.strictEqual(m.__test._modeFromQueue(920), "ARAM");
  assert.strictEqual(m.__test._modeFromQueue(450), "ARAM");
  assert.strictEqual(m.__test._modeFromQueue(900), "SR");
  for (const q of [420, 440, 400, null, undefined, "zz", 0, -5]) {
    assert.strictEqual(m.__test._modeFromQueue(q), "SR", String(q));
  }
});

test("F1: an Arena live mount sends mode=ARENA on the wire", async () => {
  const m = await fresh();
  const f = stubFetch(() => reply(payload()));
  try {
    m.renderDsStatcheck(fakeEl(), { my_champion: 222, queue_id: 1750 });
    await settle();
    assert.strictEqual(f.query(0).get("mode"), "ARENA");
  } finally { f.restore(); }
});

// --- F6: junk reply fields never render as data or markup -------------------

test("F6: a junk DPS reads '-', never NaN or a boolean's 1.0", async () => {
  const m = await fresh();
  for (const dps of ["abc", true, {}, [], "", "12"]) {
    const html = m.__test._readoutHtml(payload({ dps }));
    assert.ok(html.includes('<span class="dss-dps-value">-</span>'), `${JSON.stringify(dps)}: ${html}`);
    assert.ok(!html.includes("NaN"), html);
  }
});

test("F6: a phase is text only - markup is escaped, a non-string phase is dropped", async () => {
  const m = await fresh();
  const evil = m.__test._readoutHtml(payload({ phase: "<img src=x onerror=alert(1)>" }));
  assert.ok(!evil.includes("<img"), evil);
  assert.ok(evil.includes("&lt;img"), evil);
  for (const phase of [{}, ["mid"], 7, true, "   "]) {
    const html = m.__test._readoutHtml(payload({ phase }));
    assert.ok(!html.includes("dss-phase"), `${JSON.stringify(phase)}: ${html}`);
    assert.ok(!html.includes("[object Object]"), html);
  }
});

test("F6: a junk target armor / MR reads '-', never NaN", async () => {
  const m = await fresh();
  const html = m.__test._readoutHtml(payload({
    inputs: { target_armor: "abc", target_mr: {}, armor_source: "auto", mr_source: "auto" },
  }));
  assert.ok(!html.includes("NaN"), html);
  assert.ok(html.includes('<div class="dss-target">vs Armor - / MR -</div>'), html);
  const junk = m.__test._readoutHtml(payload({ inputs: "zz" }));
  assert.ok(junk.includes('<div class="dss-target">vs Armor - / MR -</div>'), junk);
});

test("F6: a non-number stat (bool, string, list) is skipped, not shown as 1.0 / 0.0", async () => {
  const m = await fresh();
  const html = m.__test._readoutHtml(payload({
    stats: { ad: true, hp: "", ap: [5], armor: "40", mr: 38 },
  }));
  assert.strictEqual(html.match(/class="dss-row"/g).length, 1, html);
  assert.ok(html.includes('<span class="dss-name">Magic Resist</span><span class="dss-val">38.0</span>'), html);
  const none = m.__test._readoutHtml(payload({ stats: "zz" }));
  assert.ok(!none.includes('class="dss-row"'), none);
});

test("F6: a truthy non-true ok is not a reply to render", async () => {
  const m = await fresh();
  const f = stubFetch(() => reply(payload({ ok: "yes" })));
  try {
    const b = fakeEl();
    m.renderDsStatcheck(b, { my_champion: 222, queue_id: 420 });
    await settle();
    assert.strictEqual(readout(b), UNAVAILABLE);
  } finally { f.restore(); }
});

// --- F8: knob values --------------------------------------------------------

test("F8: a knob value never writes markup into the input attribute", async () => {
  const m = await fresh();
  const html = m.__test._stripHtml({ target_armor: '"><script>alert(1)</script>' });
  assert.ok(!html.includes("<script"), html);
  assert.ok(html.includes('data-knob="target_armor" value=""'), html);
});

test("F8: a negative or non-numeric typed knob never reaches the query", async () => {
  const m = await fresh();
  const t = stubTimers();
  const f = stubFetch(() => reply(payload()));
  try {
    const b = fakeEl();
    m.setDsStatcheckScheduler(() => m.renderDsStatcheck(b, { my_champion: 222, queue_id: 420 }));
    m.renderDsStatcheck(b, { my_champion: 222, queue_id: 420 });
    await settle();
    const [armor, mr, hp] = strip(b).inputs;
    armor.value = "-50";
    mr.value = "1e999";
    hp.value = "2500";
    armor.fire("input");
    t.fire(280);
    await settle();
    const q = f.query(f.calls.length - 1);
    assert.strictEqual(q.get("target_armor"), null, f.calls.map((c) => c.url).join(" "));
    assert.strictEqual(q.get("target_mr"), null);
    assert.strictEqual(q.get("target_hp"), "2500");
  } finally { f.restore(); t.restore(); }
});

// --- F9: champion gate ------------------------------------------------------

test("F9: a non-integer champion id (true, 222.5, '1x') never fetches", async () => {
  const m = await fresh();
  const f = stubFetch(() => reply(payload()));
  try {
    for (const my_champion of [true, 222.5, "1x", [222], -22, 0, null]) {
      const b = fakeEl();
      m.renderDsStatcheck(b, { my_champion, queue_id: 420 });
      assert.strictEqual(b.hidden, true, JSON.stringify(my_champion));
    }
    await settle();
    assert.strictEqual(f.calls.length, 0, f.calls.map((c) => c.url).join(" "));
  } finally { f.restore(); }
});

test("F9: a numeric-string champion id still resolves", async () => {
  const m = await fresh();
  const f = stubFetch(() => reply(payload()));
  try {
    const b = fakeEl();
    m.renderDsStatcheck(b, { my_champion: "222", queue_id: 420 });
    await settle();
    assert.strictEqual(f.query(0).get("champion"), "Jinx");
    assert.ok(readout(b).includes("412.5"));
  } finally { f.restore(); }
});

// --- F2: a superseded reply never paints ------------------------------------

test("F2: a slow reply for the previous champion never paints over the current one", async () => {
  const m = await fresh();
  let releaseJinx;
  const f = stubFetch((call) => {
    if (call.url.includes("champion=Jinx")) {
      return new Promise((res) => { releaseJinx = () => res({ ok: true, status: 200,
        json: () => Promise.resolve(payload({ dps: 111.1 })) }); });
    }
    return reply(payload({ champion: "Ashe", dps: 222.2 }));
  });
  try {
    const b = fakeEl();
    m.renderDsStatcheck(b, { my_champion: 222, queue_id: 420 });
    m.renderDsStatcheck(b, { my_champion: 22, queue_id: 420 });
    await settle();
    assert.ok(readout(b).includes("222.2"), readout(b));
    releaseJinx();
    await settle();
    assert.ok(readout(b).includes("222.2"), `stale Jinx reply painted: ${readout(b)}`);
    assert.ok(!readout(b).includes("111.1"), readout(b));
  } finally { f.restore(); }
});

test("F2: a reply landing after the card was cleared never paints", async () => {
  const m = await fresh();
  let release;
  const f = stubFetch(() => new Promise((res) => { release = () => res({ ok: true,
    status: 200, json: () => Promise.resolve(payload()) }); }));
  try {
    const b = fakeEl();
    m.renderDsStatcheck(b, { my_champion: 222, queue_id: 420 });
    const oldReadout = b.querySelector(".dss-readout-mount");
    m.renderDsStatcheck(b, { my_champion: 0, queue_id: 420 });
    release();
    await settle();
    assert.strictEqual(oldReadout.innerHTML, "", oldReadout.innerHTML);
    assert.strictEqual(b.innerHTML, "");
  } finally { f.restore(); }
});

// --- F3: a hung fetch is aborted --------------------------------------------

test("F3: a hung fetch is aborted on a timeout and the card says unavailable", async () => {
  const m = await fresh();
  const t = stubTimers();
  const f = stubFetch((call) => new Promise((_res, rej) => {
    const sig = call.opts && call.opts.signal;
    if (sig) sig.addEventListener("abort", () => rej(new Error("aborted")));
  }));
  try {
    const b = fakeEl();
    m.renderDsStatcheck(b, { my_champion: 222, queue_id: 420 });
    await settle();
    assert.ok(f.calls[0].opts && f.calls[0].opts.signal, "fetch carries no abort signal");
    const timer = t.timeouts.find((x) => x.live && x.ms >= 1000);
    assert.ok(timer, "no fetch timeout armed");
    t.fire(timer.ms);
    await settle();
    assert.strictEqual(f.calls[0].opts.signal.aborted, true);
    assert.strictEqual(readout(b), UNAVAILABLE);
  } finally { f.restore(); t.restore(); }
});

test("F3: a fetch that ignores the abort still releases the card after the timeout", async () => {
  const m = await fresh();
  const t = stubTimers();
  const f = stubFetch(() => new Promise(() => {}));
  try {
    const b = fakeEl();
    m.renderDsStatcheck(b, { my_champion: 222, queue_id: 420 });
    await settle();
    const timer = t.timeouts.find((x) => x.live && x.ms >= 1000);
    assert.ok(timer, "no fetch timeout armed");
    t.fire(timer.ms);
    await settle();
    assert.strictEqual(readout(b), UNAVAILABLE);
  } finally { f.restore(); t.restore(); }
});

// --- F4: a failing route is not re-fetched on every render ------------------

test("F4: a 503 backs off instead of re-fetching on every cluster render", async () => {
  const m = await fresh();
  const c = stubClock();
  const f = stubFetch(() => fail(503));
  try {
    const b = fakeEl();
    for (let i = 0; i < 4; i += 1) {
      m.renderDsStatcheck(b, { my_champion: 222, queue_id: 420 });
      await settle();
      c.advance(2000);
    }
    assert.strictEqual(f.calls.length, 1, `fetched ${f.calls.length} times`);
    assert.strictEqual(readout(b), UNAVAILABLE);
    c.advance(60000);
    m.renderDsStatcheck(b, { my_champion: 222, queue_id: 420 });
    await settle();
    assert.strictEqual(f.calls.length, 2, "never retried after the backoff");
  } finally { f.restore(); c.restore(); }
});

test("F4: a network error backs off too", async () => {
  const m = await fresh();
  const c = stubClock();
  const f = stubFetch(() => Promise.reject(new Error("net down")));
  try {
    const b = fakeEl();
    m.renderDsStatcheck(b, { my_champion: 222, queue_id: 420 });
    await settle();
    m.renderDsStatcheck(b, { my_champion: 222, queue_id: 420 });
    await settle();
    assert.strictEqual(f.calls.length, 1);
    assert.strictEqual(readout(b), UNAVAILABLE);
  } finally { f.restore(); c.restore(); }
});

// --- F5: the reply cache is bounded -----------------------------------------

test("F5: the reply cache stays bounded across many champions", async () => {
  const m = await fresh();
  const f = stubFetch(() => reply(payload()));
  try {
    for (let id = 300; id < 500; id += 1) {
      m.renderDsStatcheck(fakeEl(), { my_champion: id, queue_id: 420 });
    }
    await settle();
    assert.strictEqual(f.calls.length, 200);
    assert.ok(m.getDsStatcheckCacheCount() <= 64, `cache holds ${m.getDsStatcheckCacheCount()}`);
    assert.ok(m.getDsStatcheckCacheCount() > 0);
  } finally { f.restore(); }
});

test("F5: a fresh cached reply is served without a second fetch", async () => {
  const m = await fresh();
  const f = stubFetch(() => reply(payload()));
  try {
    const b = fakeEl();
    m.renderDsStatcheck(b, { my_champion: 222, queue_id: 420 });
    await settle();
    m.renderDsStatcheck(b, { my_champion: 222, queue_id: 420 });
    await settle();
    assert.strictEqual(f.calls.length, 1);
  } finally { f.restore(); }
});

// --- F7: the repaint signature is the markup --------------------------------

test("F7: a changed stat with the same DPS and count repaints", async () => {
  const m = await fresh();
  const c = stubClock();
  let n = 0;
  const f = stubFetch(() => {
    n += 1;
    return reply(payload({ stats: { ad: n === 1 ? 50 : 60, ap: 10 }, count: 2, dps: 100 }));
  });
  try {
    const b = fakeEl();
    m.renderDsStatcheck(b, { my_champion: 222, queue_id: 420 });
    await settle();
    assert.ok(readout(b).includes("50.0"), readout(b));
    c.advance(301000);
    m.renderDsStatcheck(b, { my_champion: 222, queue_id: 420 });
    await settle();
    assert.strictEqual(f.calls.length, 2);
    assert.ok(readout(b).includes("60.0"), `stale stat kept: ${readout(b)}`);
  } finally { f.restore(); c.restore(); }
});

test("F7: the same reply never rewrites the readout", async () => {
  const m = await fresh();
  const f = stubFetch(() => reply(payload()));
  try {
    const b = fakeEl();
    m.renderDsStatcheck(b, { my_champion: 222, queue_id: 420 });
    await settle();
    const r = b.querySelector(".dss-readout-mount");
    const writes = r.writes;
    m.renderDsStatcheck(b, { my_champion: 222, queue_id: 420 });
    await settle();
    assert.strictEqual(r.writes, writes);
  } finally { f.restore(); }
});

// --- F10: a rebuilt card repaints its readout --------------------------------

test("F10: a card cleared and re-shown for the same champion repaints its readout", async () => {
  const m = await fresh();
  const f = stubFetch(() => reply(payload()));
  try {
    const b = fakeEl();
    m.renderDsStatcheck(b, { my_champion: 222, queue_id: 420 });
    await settle();
    assert.ok(readout(b).includes("412.5"));
    m.renderDsStatcheck(b, { my_champion: 0, queue_id: 420 });
    m.renderDsStatcheck(b, { my_champion: 222, queue_id: 420 });
    await settle();
    assert.ok(readout(b).includes("412.5"), `rebuilt readout left empty: ${JSON.stringify(readout(b))}`);
  } finally { f.restore(); }
});
