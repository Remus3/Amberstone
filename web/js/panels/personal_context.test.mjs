// web/js/panels/personal_context.test.mjs
//
// S144-T-858..863: true-audit of the PERSONAL CONTEXT panel
// (web/js/panels/personal_context.js), the top-3 recurring death patterns
// plus the role-grade card inside the Right Now panel, fed by
// GET /api/personal-context every 60 s. tests/test_personal_context_panel_dom.py
// greps the source and the mounts; these drive renderPersonalContext and the
// poll under node against a minimal fake DOM so the render, the repaint gate
// and the fetch lifetime are pinned by behaviour.
//
// The panel keeps module state (the repaint signature, the poll timer, the
// in-flight fetch), so every test imports a FRESH module instance through a
// query string.
//
// ASCII only. Run with `node --test`.

import test from "node:test";
import assert from "node:assert";

let _n = 0;
async function freshModule() {
  _n += 1;
  return import(`./personal_context.js?case=${_n}`);
}

// ---------------------------------------------------------------- fake DOM

// Tag strip for the fake textContent (CodeQL alert 115). The old
// .replace(/<[^>]*>/g, "") left an UNTERMINATED tag in place ("x<script"
// stayed "x<script"). A one-pass scanner drops everything from a "<" to the
// next ">" - or to the end when no ">" follows - so no "<" survives. On the
// well-formed markup the panel renders it yields exactly what the regex did.
function stripTags(html) {
  let out = "";
  let inTag = false;
  for (const ch of String(html)) {
    if (inTag) {
      if (ch === ">") inTag = false;
    } else if (ch === "<") {
      inTag = true;
    } else {
      out += ch;
    }
  }
  return out;
}

test("fake DOM stripTags leaves no tag opener behind", () => {
  assert.strictEqual(stripTags("<p>x</p>"), "x");
  assert.strictEqual(stripTags("<<b>b>"), "b>");
  assert.strictEqual(stripTags("x<script"), "x");
  assert.strictEqual(stripTags("a<scr<b>ipt>b"), "aipt>b");
});

class FakeEl {
  constructor(id) {
    this.id = id;
    this.hidden = true;
    this.attrs = {};
    this._html = "";
    this._text = "";
    this.throwOnHtml = 0;
  }
  set innerHTML(v) {
    if (this.throwOnHtml > 0) {
      this.throwOnHtml -= 1;
      throw new Error("synthetic DOM failure");
    }
    this._text = "";
    this._html = String(v);
  }
  get innerHTML() { return this._html; }
  set textContent(v) { this._html = ""; this._text = String(v); }
  get textContent() { return this._html ? stripTags(this._html) : this._text; }
  setAttribute(k, v) { this.attrs[k] = String(v); }
  getAttribute(k) { return k in this.attrs ? this.attrs[k] : null; }
}

const ALL_IDS = [
  "personal-context-section",
  "personal-context-list",
  "personal-context-empty",
  "personal-context-rolegrade",
  "personal-context-rolegrade-score",
  "personal-context-rolegrade-count",
  "personal-context-rolegrade-tiers",
  "personal-context-rolegrade-byrole",
];

function installDom(omit = []) {
  const ids = {};
  for (const id of ALL_IDS) {
    if (!omit.includes(id)) ids[id] = new FakeEl(id);
  }
  globalThis.document = { getElementById: (id) => ids[id] || null };
  return ids;
}

// Each rendered card as {kind, key, title, label, count, rate, desc}.
function cards(listEl) {
  const out = [];
  const re = /<div class="personal-context-card" data-kind="([^"]*)" data-key="([^"]*)"\s+title="([^"]*)">[\s\S]*?<span class="personal-context-label">([^<]*)<\/span>[\s\S]*?<span class="personal-context-count tabular-nums">([^<]*)<\/span>[\s\S]*?<span class="personal-context-rate tabular-nums">([^<]*)<\/span>[\s\S]*?<div class="personal-context-desc">([^<]*)<\/div>/g;
  let m;
  while ((m = re.exec(listEl.innerHTML)) !== null) {
    out.push({
      kind: m[1], key: m[2], title: m[3], label: m[4],
      count: m[5], rate: m[6], desc: m[7],
    });
  }
  return out;
}

// Each rendered role row as {role, tier, score, count}.
function roleRows(byRoleEl) {
  const out = [];
  const re = /data-role="([^"]*)" data-tier="([^"]*)">[\s\S]*?role-score tabular-nums">([^<]*)<\/span>[\s\S]*?role-count tabular-nums">([^<]*)<\/span>/g;
  let m;
  while ((m = re.exec(byRoleEl.innerHTML)) !== null) {
    out.push({ role: m[1], tier: m[2], score: m[3], count: m[4] });
  }
  return out;
}

// Each tier chip as [tier, count].
function tierChips(tiersEl) {
  const out = [];
  const re = /tier-label">([^<]*)<\/span>\s*<span class="personal-context-rolegrade-tier-count tabular-nums">([^<]*)</g;
  let m;
  while ((m = re.exec(tiersEl.innerHTML)) !== null) out.push([m[1], m[2]]);
  return out;
}

// ---------------------------------------------------------------- fixtures

function pattern(key, extra) {
  return Object.assign({
    key,
    label: `Label ${key}`,
    description: `Description of ${key}`,
    count: 120,
    rate: 0.4,
    confidence: 0.9,
  }, extra || {});
}

function bucket(count, median, tiers) {
  return {
    count,
    median_score: median,
    tier_distribution: Object.assign(
      { "S+": 0, S: 0, A: 0, B: 0, C: 0, D: 0 }, tiers || {}),
  };
}

function payload(extra) {
  return Object.assign({
    ok: true,
    generated_at: "2026-11-01T00:00:00Z",
    total_deaths: 900,
    total_matches: 80,
    top3: [
      pattern("solo_pickoff", { count: 1650, rate: 0.5877 }),
      pattern("caught_4plus", { count: 40, rate: 0.12 }),
      pattern("late_throw", { count: 7, rate: 0.03 }),
    ],
    role_grades: {
      total_matches_scored: 30,
      overall: bucket(30, 61, { S: 2, A: 10, B: 12, C: 6 }),
      by_role: {
        ADC: bucket(20, 66, { A: 10, B: 10 }),
        MID: bucket(10, 48, { B: 2, C: 8 }),
        TOP: bucket(0, 0),
      },
    },
  }, extra || {});
}

// ---------------------------------------------------------------- characterization

test("a populated payload paints three escaped cards and the role-grade card", async () => {
  const ids = installDom();
  const m = await freshModule();
  const p = payload();
  p.top3[1] = pattern("caught_4plus", { label: "<img src=x onerror=alert(1)>", description: "a \"quoted\" 'one' & more" });
  m.renderPersonalContext(p);

  assert.strictEqual(ids["personal-context-section"].hidden, false);
  assert.strictEqual(ids["personal-context-empty"].hidden, true);
  const cs = cards(ids["personal-context-list"]);
  assert.deepStrictEqual(cs.map((c) => c.key), ["solo_pickoff", "caught_4plus", "late_throw"]);
  assert.deepStrictEqual(cs.map((c) => c.kind), ["info", "warn", "dim"]);
  assert.strictEqual(cs[0].count, "1,650");
  assert.strictEqual(cs[0].rate, "59%");
  assert.strictEqual(cs[2].count, "7");
  assert.strictEqual(cs[1].label, "&lt;img src=x onerror=alert(1)&gt;");
  assert.strictEqual(cs[1].desc, "a &quot;quoted&quot; &#39;one&#39; &amp; more");
  assert.ok(!ids["personal-context-list"].innerHTML.includes("<img"));

  assert.strictEqual(ids["personal-context-rolegrade"].hidden, false);
  assert.strictEqual(ids["personal-context-rolegrade-score"].textContent, "61");
  assert.strictEqual(ids["personal-context-rolegrade-score"].getAttribute("data-tier"), "B");
  assert.strictEqual(ids["personal-context-rolegrade-count"].textContent, "30 matches");
  assert.deepStrictEqual(tierChips(ids["personal-context-rolegrade-tiers"]),
    [["S+", "0"], ["S", "2"], ["A", "10"], ["B", "12"], ["C", "6"], ["D", "0"]]);
  // Canonical order TOP, JG, MID, ADC, SUP; a zero-count role is not a row.
  assert.deepStrictEqual(roleRows(ids["personal-context-rolegrade-byrole"]), [
    { role: "MID", tier: "C", score: "48", count: "10" },
    { role: "ADC", tier: "A", score: "66", count: "20" },
  ]);
});

test("no_data shows the muted empty chip; any other failure hides the section", async () => {
  const ids = installDom();
  const m = await freshModule();
  m.renderPersonalContext({ ok: false, reason: "no_data" });
  assert.strictEqual(ids["personal-context-section"].hidden, false);
  assert.strictEqual(ids["personal-context-empty"].hidden, false);
  assert.match(ids["personal-context-empty"].textContent, /No personal context yet/);
  assert.strictEqual(ids["personal-context-rolegrade"].hidden, true);

  m.renderPersonalContext({ ok: false, reason: "boom" });
  assert.strictEqual(ids["personal-context-section"].hidden, true);
  assert.strictEqual(ids["personal-context-empty"].hidden, true);
});

test("a populated panel hides when top3 goes empty and the role-grade card with it", async () => {
  const ids = installDom();
  const m = await freshModule();
  m.renderPersonalContext(payload());
  assert.strictEqual(ids["personal-context-section"].hidden, false);
  m.renderPersonalContext(payload({ top3: [] }));
  assert.strictEqual(ids["personal-context-section"].hidden, true);
  assert.strictEqual(ids["personal-context-list"].innerHTML, "");
  assert.strictEqual(ids["personal-context-rolegrade"].hidden, true);
});

test("an unchanged payload does not repaint", async () => {
  const ids = installDom();
  const m = await freshModule();
  m.renderPersonalContext(payload());
  ids["personal-context-list"].innerHTML = "SENTINEL";
  m.renderPersonalContext(payload());
  assert.strictEqual(ids["personal-context-list"].innerHTML, "SENTINEL");
});

test("a payload without role_grades hides the role-grade card", async () => {
  const ids = installDom();
  const m = await freshModule();
  const p = payload();
  delete p.role_grades;
  m.renderPersonalContext(p);
  assert.strictEqual(ids["personal-context-section"].hidden, false);
  assert.strictEqual(ids["personal-context-rolegrade"].hidden, true);
});

// ---------------------------------------------------------------- S144-T-858

test("S144-T-858: a null or non-object top3 entry is skipped, never thrown on", async () => {
  const ids = installDom();
  const m = await freshModule();
  const p = payload();
  p.top3 = [null, "junk", 7, pattern("solo_pickoff")];
  assert.doesNotThrow(() => m.renderPersonalContext(p));
  assert.deepStrictEqual(cards(ids["personal-context-list"]).map((c) => c.key), ["solo_pickoff"]);
  assert.strictEqual(ids["personal-context-section"].hidden, false);
});

test("S144-T-858: a top3 of only junk entries hides the section", async () => {
  const ids = installDom();
  const m = await freshModule();
  m.renderPersonalContext(payload());
  assert.doesNotThrow(() => m.renderPersonalContext(payload({ top3: [null, null] })));
  assert.strictEqual(ids["personal-context-section"].hidden, true);
  assert.strictEqual(ids["personal-context-list"].innerHTML, "");
});

test("S144-T-858: at most three cards render, junk entries not counted", async () => {
  const ids = installDom();
  const m = await freshModule();
  const p = payload({
    top3: [null, pattern("a1"), pattern("a2"), "x", pattern("a3"), pattern("a4"), pattern("a5")],
  });
  m.renderPersonalContext(p);
  assert.deepStrictEqual(cards(ids["personal-context-list"]).map((c) => c.key), ["a1", "a2", "a3"]);
});

// ---------------------------------------------------------------- S144-T-859

test("S144-T-859: a changed label or description repaints", async () => {
  const ids = installDom();
  const m = await freshModule();
  m.renderPersonalContext(payload());
  const p = payload();
  p.top3[0] = pattern("solo_pickoff", { count: 1650, rate: 0.5877, label: "Renamed pickoffs" });
  m.renderPersonalContext(p);
  assert.strictEqual(cards(ids["personal-context-list"])[0].label, "Renamed pickoffs");

  const q = payload();
  q.top3[0] = pattern("solo_pickoff", { count: 1650, rate: 0.5877, label: "Renamed pickoffs", description: "New prose" });
  m.renderPersonalContext(q);
  assert.strictEqual(cards(ids["personal-context-list"])[0].desc, "New prose");
});

test("S144-T-859: a changed tier distribution or overall count repaints", async () => {
  const ids = installDom();
  const m = await freshModule();
  m.renderPersonalContext(payload());
  const p = payload();
  p.role_grades.overall = bucket(30, 61, { S: 5, A: 7, B: 12, C: 6 });
  m.renderPersonalContext(p);
  assert.deepStrictEqual(tierChips(ids["personal-context-rolegrade-tiers"])[1], ["S", "5"]);

  const q = payload();
  q.role_grades.overall = bucket(31, 61, { S: 5, A: 7, B: 12, C: 6 });
  m.renderPersonalContext(q);
  assert.strictEqual(ids["personal-context-rolegrade-count"].textContent, "31 matches");
});

test("S144-T-859: generated_at alone does not repaint", async () => {
  const ids = installDom();
  const m = await freshModule();
  m.renderPersonalContext(payload());
  ids["personal-context-list"].innerHTML = "SENTINEL";
  m.renderPersonalContext(payload({ generated_at: "2026-11-02T00:00:00Z" }));
  assert.strictEqual(ids["personal-context-list"].innerHTML, "SENTINEL");
});

// ---------------------------------------------------------------- S144-T-860

test("S144-T-860: an inherited property name as key tints default, never a function body", async () => {
  const ids = installDom();
  const m = await freshModule();
  const p = payload({
    top3: [pattern("constructor"), pattern("toString"), pattern("__proto__")],
  });
  m.renderPersonalContext(p);
  const cs = cards(ids["personal-context-list"]);
  assert.deepStrictEqual(cs.map((c) => c.kind), ["default", "default", "default"]);
  assert.ok(!ids["personal-context-list"].innerHTML.includes("native code"));
  assert.strictEqual(m._internals._kindFor("hasOwnProperty"), "default");
  assert.strictEqual(m._internals._kindFor("rapid_repeat"), "warn");
});

// ---------------------------------------------------------------- S144-T-861

test("S144-T-861: a junk count, rate or score renders as the loader's zero, never raw", async () => {
  const ids = installDom();
  const m = await freshModule();
  const p = payload({
    top3: [
      pattern("solo_pickoff", { count: -5, rate: 58.77 }),
      pattern("caught_4plus", { count: 2.5, rate: -0.2 }),
      pattern("late_throw", { count: Infinity, rate: NaN }),
    ],
  });
  p.role_grades.overall = bucket(30, 1e21, {});
  p.role_grades.by_role = { ADC: bucket(4, 41.6667), MID: bucket(3, -9), SUP: bucket(2, 250) };
  m.renderPersonalContext(p);

  const cs = cards(ids["personal-context-list"]);
  assert.deepStrictEqual(cs.map((c) => c.count), ["0", "0", "0"]);
  assert.deepStrictEqual(cs.map((c) => c.rate), ["0%", "0%", "0%"]);
  assert.strictEqual(ids["personal-context-rolegrade-score"].textContent, "0");
  assert.deepStrictEqual(roleRows(ids["personal-context-rolegrade-byrole"]).map((r) => [r.role, r.score, r.tier]), [
    ["MID", "0", "D"],
    ["ADC", "42", "C"],
    ["SUP", "0", "D"],
  ]);
  // Every rendered byte is ASCII (Infinity.toLocaleString() is a U+221E).
  const html = ids["personal-context-list"].innerHTML + ids["personal-context-rolegrade-byrole"].innerHTML;
  assert.ok(/^[\x00-\x7f]*$/.test(html));
});

test("S144-T-861: card counts use the loader's 1e12 cap, role-grade counts the route's 1e9", async () => {
  const ids = installDom();
  const m = await freshModule();
  const p = payload({
    top3: [
      pattern("solo_pickoff", { count: 2000000000 }),
      pattern("caught_4plus", { count: 10 ** 12 }),
      pattern("late_throw", { count: 10 ** 12 + 1 }),
    ],
  });
  p.role_grades.by_role = { ADC: bucket(2000000000, 50), MID: bucket(10 ** 9, 50) };
  m.renderPersonalContext(p);
  assert.deepStrictEqual(cards(ids["personal-context-list"]).map((c) => c.count),
    ["2,000,000,000", "1,000,000,000,000", "0"]);
  assert.deepStrictEqual(roleRows(ids["personal-context-rolegrade-byrole"]).map((r) => [r.role, r.count]),
    [["MID", "1000000000"]]);
});

test("S144-T-861: a non-numeric overall count is not rendered as a match count", async () => {
  const ids = installDom();
  const m = await freshModule();
  const p = payload();
  p.role_grades = { total_matches_scored: "12", overall: { count: "12", median_score: 50 }, by_role: {} };
  m.renderPersonalContext(p);
  assert.strictEqual(ids["personal-context-rolegrade"].hidden, true);
});

// ---------------------------------------------------------------- S144-T-862

test("S144-T-862: a missing role-grade mount hides the card instead of leaving it stale", async () => {
  const ids = installDom();
  const m = await freshModule();
  m.renderPersonalContext(payload());
  assert.strictEqual(ids["personal-context-rolegrade"].hidden, false);
  // A later DOM without the by-role mount: the stale card must not stay up.
  const byRole = ids["personal-context-rolegrade-byrole"];
  delete ids["personal-context-rolegrade-byrole"];
  const p = payload();
  p.role_grades.overall = bucket(31, 70, { S: 31 });
  m.renderPersonalContext(p);
  assert.strictEqual(ids["personal-context-rolegrade"].hidden, true);
  assert.ok(byRole);
});

test("S144-T-862: a render that throws part-way is retried by the next identical payload", async () => {
  const ids = installDom();
  const m = await freshModule();
  ids["personal-context-list"].throwOnHtml = 1;
  assert.throws(() => m.renderPersonalContext(payload()));
  m.renderPersonalContext(payload());
  assert.strictEqual(cards(ids["personal-context-list"]).length, 3);
  assert.strictEqual(ids["personal-context-section"].hidden, false);
});

// ---------------------------------------------------------------- S144-T-863

function installTimers() {
  const intervals = [];
  const timeouts = [];
  const saved = {
    setInterval: globalThis.setInterval,
    clearInterval: globalThis.clearInterval,
    setTimeout: globalThis.setTimeout,
    clearTimeout: globalThis.clearTimeout,
    fetch: globalThis.fetch,
  };
  globalThis.setInterval = (fn, ms) => { intervals.push({ fn, ms, live: true }); return intervals.length; };
  globalThis.clearInterval = (h) => { if (intervals[h - 1]) intervals[h - 1].live = false; };
  globalThis.setTimeout = (fn, ms) => { timeouts.push({ fn, ms, live: true }); return 1000 + timeouts.length; };
  globalThis.clearTimeout = (h) => { if (timeouts[h - 1001]) timeouts[h - 1001].live = false; };
  const restore = () => Object.assign(globalThis, saved);
  return { intervals, timeouts, restore };
}

function hangingFetch() {
  const calls = [];
  const fn = (url, opts) => {
    const call = { url, opts };
    calls.push(call);
    return new Promise((resolve, reject) => {
      call.resolve = resolve;
      const sig = opts && opts.signal;
      if (sig) {
        sig.addEventListener("abort", () => {
          const e = new Error("aborted");
          e.name = "AbortError";
          reject(e);
        });
      }
    });
  };
  return { calls, fn };
}

const tick = () => new Promise((r) => setImmediate(r));

test("S144-T-863: a hung fetch is never stacked by the next poll tick", async () => {
  installDom();
  const t = installTimers();
  const hf = hangingFetch();
  globalThis.fetch = hf.fn;
  const warn = console.warn;
  console.warn = () => {};
  try {
    const m = await freshModule();
    m.startPersonalContextPolling();
    assert.strictEqual(hf.calls.length, 1);
    assert.strictEqual(t.intervals.length, 1);
    assert.strictEqual(t.intervals[0].ms, 60 * 1000);
    t.intervals[0].fn();
    t.intervals[0].fn();
    assert.strictEqual(hf.calls.length, 1, "a poll tick must not start a second fetch while one is in flight");
    m.stopPersonalContextPolling();
    assert.strictEqual(t.intervals[0].live, false);
  } finally {
    console.warn = warn;
    t.restore();
  }
});

test("S144-T-863: a hung fetch is aborted by a timeout, after which the next tick fetches again", async () => {
  installDom();
  const t = installTimers();
  const hf = hangingFetch();
  globalThis.fetch = hf.fn;
  const warn = console.warn;
  console.warn = () => {};
  try {
    const m = await freshModule();
    const p = m.loadPersonalContext();
    assert.strictEqual(hf.calls.length, 1);
    const sig = hf.calls[0].opts && hf.calls[0].opts.signal;
    assert.ok(sig, "the fetch must carry an AbortSignal");
    assert.strictEqual(hf.calls[0].opts.cache, "no-store");
    const armed = t.timeouts.filter((x) => x.live);
    assert.strictEqual(armed.length, 1, "one abort timer per fetch");
    assert.ok(armed[0].ms > 0 && armed[0].ms < 60 * 1000, "the timeout is shorter than the poll interval");
    armed[0].fn();
    assert.strictEqual(sig.aborted, true);
    await p;
    await tick();
    // Not awaited: this second fetch hangs by design.
    m.loadPersonalContext();
  } finally {
    console.warn = warn;
    t.restore();
  }
  assert.strictEqual(hf.calls.length, 2, "after the abort the in-flight slot is free again");
});

test("S144-T-863: stopping the poll aborts a pending fetch, so it never paints later", async () => {
  const ids = installDom();
  const t = installTimers();
  const hf = hangingFetch();
  globalThis.fetch = hf.fn;
  const warn = console.warn;
  console.warn = () => {};
  try {
    const m = await freshModule();
    m.startPersonalContextPolling();
    const sig = hf.calls[0].opts.signal;
    m.stopPersonalContextPolling();
    assert.strictEqual(sig.aborted, true);
    // A late resolve of the aborted request is never painted.
    hf.calls[0].resolve({ ok: true, json: async () => payload() });
    await tick();
    assert.strictEqual(ids["personal-context-list"].innerHTML, "");
    // And a fresh load is allowed again.
    m.loadPersonalContext();
    assert.strictEqual(hf.calls.length, 2);
  } finally {
    console.warn = warn;
    t.restore();
  }
});

test("S144-T-863: a settled fetch clears its abort timer and renders the body", async () => {
  const ids = installDom();
  const t = installTimers();
  const hf = hangingFetch();
  globalThis.fetch = hf.fn;
  try {
    const m = await freshModule();
    const p = m.loadPersonalContext();
    hf.calls[0].resolve({ ok: true, json: async () => payload() });
    await p;
    assert.strictEqual(t.timeouts.filter((x) => x.live).length, 0, "the abort timer is cleared once the fetch settles");
    assert.strictEqual(cards(ids["personal-context-list"]).length, 3);
    // And the slot is free for the next poll.
    const p2 = m.loadPersonalContext();
    assert.strictEqual(hf.calls.length, 2);
    hf.calls[1].resolve({ ok: false, status: 500, json: async () => ({}) });
    await p2;
    assert.strictEqual(cards(ids["personal-context-list"]).length, 3, "a 500 keeps the prior render");
  } finally {
    t.restore();
  }
});
