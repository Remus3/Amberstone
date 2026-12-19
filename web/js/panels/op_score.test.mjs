// web/js/panels/op_score.test.mjs
//
// Build Insights "OP Score" tab (op_score.js) - payload shape checks, repaint
// gate, mode-switch race and fetch lifetime. Run with `node --test`.
//
// Every test imports a FRESH module instance (a distinct ?t= query), so the
// panel's module-level cache, in-flight flags, signature and mode never leak
// from one test into the next. The DOM is a minimal fake: one mount whose
// innerHTML setter builds a new .op-controls stand-in, as a real re-render does.
// It holds every timer too, so a retry never fires after its test is over.

import test from "node:test";
import assert from "node:assert";

let _n = 0;
async function fresh() {
  _n += 1;
  return import(`./op_score.js?t=${_n}`);
}

const MOUNT_ID = "bi-opscore-mount";

function fakeDom() {
  const mount = {
    _html: "",
    ctl: null,
    set innerHTML(v) {
      this._html = String(v);
      this.ctl = this._html.includes("op-controls")
        ? { listeners: [], addEventListener(t, fn) { if (t === "click") this.listeners.push(fn); } }
        : null;
    },
    get innerHTML() { return this._html; },
    querySelector(sel) { return sel === ".op-controls" ? this.ctl : null; },
  };
  const saved = globalThis.document;
  globalThis.document = { getElementById: (id) => (id === MOUNT_ID ? mount : null) };
  const t = stubTimers();
  return {
    mount,
    timeouts: t.timeouts,
    restore: () => { t.restore(); globalThis.document = saved; },
  };
}

function clickMode(mount, mode) {
  const btn = { getAttribute: (a) => (a === "data-op-mode" ? mode : null) };
  const ev = { target: { closest: (s) => (s === ".op-mode-btn" ? btn : null) } };
  for (const fn of mount.ctl.listeners) fn(ev);
}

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

// Past guarded_fetch.js GUARDED_FAIL_TTL_MS: a failed mode may be asked again.
const HOLD_OFF_MS = 16 * 1000;

function stubClock() {
  const saved = Date.now;
  const c = { now: 1_000_000, restore: () => { Date.now = saved; } };
  Date.now = () => c.now;
  return c;
}

function reply(body) {
  return Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve(body) });
}

const settle = async () => {
  for (let i = 0; i < 6; i += 1) await new Promise((r) => setImmediate(r));
};

function rows(n, base = 50) {
  const out = [];
  for (let m = 0; m < n; m += 1) {
    out.push({ minute: m, win_avg: base + m, win_n: 10, loss_avg: base - m, loss_n: 10 });
  }
  return out;
}

function body(extra = {}) {
  return {
    ok: true, mode: "aram", n_games: 40, min_games_n: 5, minutes: rows(4),
    arc: { win: { label: "rise", read: "climbs" }, loss: { label: "fall", read: "drops" } },
    ...extra,
  };
}

function pointsOf(html, cls) {
  const m = new RegExp(`class="op-line ${cls}" points="([^"]*)"`).exec(html);
  return m ? m[1].split(" ") : [];
}

test("baseline: a well-formed payload draws both lines, the caption and the arc chips", async () => {
  const { __test } = await fresh();
  const html = __test._html(body());
  assert.strictEqual(pointsOf(html, "op-line-win").length, 4);
  assert.strictEqual(pointsOf(html, "op-line-loss").length, 4);
  assert.match(html, /n=40/);
  assert.match(html, /under 5 games/);
  assert.match(html, /op-arc-label">rise</);
  assert.match(html, /title="climbs"/);
  const short = __test._html(body({ minutes: [{ minute: 0, win_avg: 50 }, { minute: 0.5, win_avg: 60 }] }));
  assert.match(short, /op-xlab-end"[^>]*>1:00</, "the x axis spans at least one minute");
  const pts = pointsOf(short, "op-line-win").map((p) => Number(p.split(",")[0]));
  assert.ok(pts[1] < 46 + 600 - 46 - 12, "a half-minute point sits inside the plot, not at its right edge");
});

test("S144-T-898: a null or non-object minutes entry never throws, and the valid rows still draw", async () => {
  const { __test } = await fresh();
  const minutes = [null, 7, "x", [1, 2], ...rows(3), undefined];
  let html = "";
  assert.doesNotThrow(() => { html = __test._html(body({ minutes })); });
  assert.strictEqual(pointsOf(html, "op-line-win").length, 3);
  for (const junk of ["abcdef", { length: 5 }, 42, true]) {
    assert.doesNotThrow(() => { html = __test._html(body({ minutes: junk })); });
    assert.match(html, /op-empty/, `minutes=${JSON.stringify(junk)} is the empty state`);
  }
});

test("S144-T-898: a cached payload with a null row never throws out of renderOpScore", async () => {
  const mod = await fresh();
  const dom = fakeDom();
  const f = stubFetch(() => reply(body({ minutes: [null, ...rows(3)] })));
  try {
    mod.renderOpScore();
    await settle();
    assert.match(dom.mount.innerHTML, /op-svg/);
    clickMode(dom.mount, "sr");
    await settle();
    // Back to ARAM: the cached-within-TTL path paints synchronously inside the
    // click handler, so a throw there escapes into the page's event dispatch.
    assert.doesNotThrow(() => clickMode(dom.mount, "aram"), "the cached path must not throw");
    assert.match(dom.mount.innerHTML, /data-op-mode="aram" role="tab" aria-selected="true"/);
    assert.match(dom.mount.innerHTML, /op-svg/);
  } finally {
    f.restore();
    dom.restore();
  }
});

test("S144-T-898: a non-object or ok-not-true body is the degraded state and is never cached", async () => {
  for (const bad of [[], "text", 5, { ...body(), ok: "no" }, { ...body(), ok: undefined }]) {
    const mod = await fresh();
    const dom = fakeDom();
    const f = stubFetch(() => reply(bad));
    const c = stubClock();
    try {
      mod.renderOpScore();
      await settle();
      assert.match(dom.mount.innerHTML, /unavailable/, `body ${JSON.stringify(bad)} degrades`);
      c.now += HOLD_OFF_MS;
      mod.renderOpScore();
      await settle();
      assert.strictEqual(f.calls.length, 2, `body ${JSON.stringify(bad)} must not be cached`);
    } finally {
      c.restore();
      f.restore();
      dom.restore();
    }
  }
});

test("S144-T-899: a non-number or non-finite score or minute never writes NaN and is never plotted", async () => {
  const { __test } = await fresh();
  const minutes = [
    { minute: 0, win_avg: 50, loss_avg: 40 },
    { minute: 1, win_avg: true, loss_avg: "" },
    { minute: 2, win_avg: "55", loss_avg: null },
    { minute: 3, win_avg: Infinity, loss_avg: [] },
    { minute: "4", win_avg: 70, loss_avg: 30 },
    { minute: NaN, win_avg: 70, loss_avg: 30 },
    { minute: 1e300, win_avg: 70, loss_avg: 30 },
    { minute: -3, win_avg: 70, loss_avg: 30 },
    { minute: 5, win_avg: 60, loss_avg: 45 },
  ];
  const html = __test._html(body({ minutes }));
  assert.doesNotMatch(html, /NaN|Infinity|e\+/);
  assert.strictEqual(pointsOf(html, "op-line-win").length, 2, "only minutes 0 and 5 carry a real win score");
  assert.strictEqual(pointsOf(html, "op-line-loss").length, 2);
  assert.match(html, /op-xlab-end"[^>]*>5:00</, "the x axis ends at the last real minute");
});

test("S144-T-899: rows out of order or repeated draw one left-to-right line", async () => {
  const { __test } = await fresh();
  const minutes = [
    { minute: 3, win_avg: 60, loss_avg: 50 },
    { minute: 0, win_avg: 50, loss_avg: 50 },
    { minute: 2, win_avg: 55, loss_avg: 50 },
    { minute: 2, win_avg: 99, loss_avg: 1 },
    { minute: 1, win_avg: 52, loss_avg: 50 },
  ];
  const pts = pointsOf(__test._html(body({ minutes })), "op-line-win");
  assert.strictEqual(pts.length, 4, "a repeated minute is drawn once");
  const xs = pts.map((p) => Number(p.split(",")[0]));
  for (let i = 1; i < xs.length; i += 1) assert.ok(xs[i] > xs[i - 1], `x increases: ${xs}`);
});

test("S144-T-900: n_games and min_games_n are counts, never markup or object text", async () => {
  const { __test } = await fresh();
  let html = __test._html(body({ n_games: "<img src=x onerror=alert(1)>" }));
  assert.doesNotMatch(html, /<img/);
  assert.match(html, /op-empty/, "a non-count game total is the empty state");
  for (const junk of [{}, 3.5, -2, true, "40"]) {
    html = __test._html(body({ n_games: junk }));
    assert.match(html, /op-empty/, `n_games=${JSON.stringify(junk)}`);
    assert.doesNotMatch(html, /object Object/);
  }
  html = __test._html(body({ min_games_n: "<b>x</b>" }));
  assert.doesNotMatch(html, /<b>/);
  assert.match(html, /under 5 games/);
  html = __test._html(body({ min_games_n: { a: 1 } }));
  assert.match(html, /under 5 games/);
  html = __test._html(body({ min_games_n: 8 }));
  assert.match(html, /under 8 games/);
});

test("S144-T-901: a non-text arc label or read never renders as object or number text", async () => {
  const { __test } = await fresh();
  assert.strictEqual(__test._arcChip("win", { label: { a: 1 }, read: "x" }), "");
  assert.strictEqual(__test._arcChip("win", { label: 42, read: "x" }), "");
  assert.strictEqual(__test._arcChip("win", { label: "   ", read: "x" }), "");
  const chip = __test._arcChip("loss", { label: "fall", read: { a: 1 } });
  assert.match(chip, /op-arc-label">fall</);
  assert.doesNotMatch(chip, /object Object/);
  assert.strictEqual(__test._arcHtml("rise"), "");
  assert.strictEqual(__test._arcHtml([{ label: "x" }]), "");
});

test("S144-T-902: a changed arc or thin-minute threshold with the same curve repaints", async () => {
  const mod = await fresh();
  const dom = fakeDom();
  const savedNow = Date.now;
  let now = 1_000_000;
  Date.now = () => now;
  let b = body();
  const f = stubFetch(() => reply(b));
  try {
    mod.renderOpScore();
    await settle();
    assert.match(dom.mount.innerHTML, /op-arc-label">rise</);
    b = body({ arc: { win: { label: "flat", read: "steady" }, loss: null }, min_games_n: 9 });
    now += 6 * 60 * 1000;
    mod.renderOpScore();
    await settle();
    assert.strictEqual(f.calls.length, 2);
    assert.match(dom.mount.innerHTML, /op-arc-label">flat</, "a changed arc repaints");
    assert.match(dom.mount.innerHTML, /under 9 games/);
  } finally {
    Date.now = savedNow;
    f.restore();
    dom.restore();
  }
});

test("S144-T-902: a first failure, then good data, replaces the unavailable line", async () => {
  const mod = await fresh();
  const dom = fakeDom();
  const c = stubClock();
  let fail = true;
  const f = stubFetch(() => (fail ? Promise.reject(new Error("net")) : reply(body())));
  try {
    mod.renderOpScore();
    await settle();
    assert.match(dom.mount.innerHTML, /unavailable/);
    fail = false;
    c.now += HOLD_OFF_MS;
    mod.renderOpScore();
    await settle();
    assert.strictEqual(f.calls.length, 2);
    assert.match(dom.mount.innerHTML, /op-svg/, "good data must replace the unavailable line");
  } finally {
    c.restore();
    f.restore();
    dom.restore();
  }
});

test("S144-U-1072: a failed refresh keeps the chart, is held off, then asked again by its own timer", async () => {
  const mod = await fresh();
  const dom = fakeDom();
  const c = stubClock();
  let fail = false;
  const f = stubFetch(() => (fail ? Promise.reject(new Error("net")) : reply(body())));
  try {
    mod.renderOpScore();
    await settle();
    const chart = dom.mount.innerHTML;
    assert.match(chart, /op-svg/);
    fail = true;
    c.now += 6 * 60 * 1000;
    mod.renderOpScore();
    await settle();
    assert.strictEqual(f.calls.length, 2, "the old answer is refreshed");
    assert.strictEqual(dom.mount.innerHTML, chart, "the chart stays");
    mod.renderOpScore();
    assert.strictEqual(f.calls.length, 2, "held off");
    const due = dom.timeouts.filter((x) => x.live);
    assert.strictEqual(due.length, 1, "one retry is armed");
    c.now += due[0].ms;
    due[0].fn();
    assert.strictEqual(f.calls.length, 3, "asked again without a render from outside");
    await settle();
  } finally {
    c.restore();
    f.restore();
    dom.restore();
  }
});

test("S144-T-903: a failed fetch for a mode the user has left never overwrites the current mode", async () => {
  const mod = await fresh();
  const dom = fakeDom();
  let rejectSr = null;
  const f = stubFetch((call) => {
    if (call.url.includes("mode=sr")) {
      return new Promise((_res, rej) => { rejectSr = rej; });
    }
    return reply(body());
  });
  try {
    mod.renderOpScore();
    await settle();
    assert.match(dom.mount.innerHTML, /op-svg/);
    clickMode(dom.mount, "sr");
    assert.strictEqual(f.calls.length, 2, "SR is fetched");
    clickMode(dom.mount, "aram");
    await settle();
    assert.match(dom.mount.innerHTML, /data-op-mode="aram" role="tab" aria-selected="true"/);
    assert.match(dom.mount.innerHTML, /op-svg/, "ARAM repaints from its cache");
    rejectSr(new Error("net"));
    await settle();
    assert.match(dom.mount.innerHTML, /op-svg/, "the ARAM chart must survive the stale SR failure");
    assert.doesNotMatch(dom.mount.innerHTML, /unavailable/);
  } finally {
    f.restore();
    dom.restore();
  }
});

test("S144-T-903: the mode tab click path switches mode and fetches that mode", async () => {
  const mod = await fresh();
  const dom = fakeDom();
  const f = stubFetch((call) => reply(body({ mode: call.url.includes("mode=sr") ? "sr" : "aram" })));
  try {
    mod.renderOpScore();
    await settle();
    clickMode(dom.mount, "sr");
    await settle();
    assert.strictEqual(f.calls.length, 2);
    assert.match(f.calls[1].url, /mode=sr/);
    assert.match(dom.mount.innerHTML, /data-op-mode="sr" role="tab" aria-selected="true"/);
  } finally {
    f.restore();
    dom.restore();
  }
});

test("S144-T-904: a hung fetch is aborted by a timeout, degrades, and the mode can fetch again", async () => {
  const mod = await fresh();
  const dom = fakeDom();
  const t = stubTimers();
  const c = stubClock();
  const f = stubFetch((call) => new Promise((_resolve, reject) => {
    const sig = call.opts && call.opts.signal;
    if (sig) {
      sig.addEventListener("abort", () => {
        const e = new Error("aborted");
        e.name = "AbortError";
        reject(e);
      });
    }
  }));
  try {
    mod.renderOpScore();
    assert.strictEqual(f.calls.length, 1);
    assert.ok(f.calls[0].opts && f.calls[0].opts.signal, "fetch carries an abort signal");
    mod.renderOpScore();
    assert.strictEqual(f.calls.length, 1, "in flight: not stacked");
    const live = t.timeouts.filter((x) => x.live);
    assert.strictEqual(live.length, 1, "one timeout armed");
    assert.ok(live[0].ms > 0 && live[0].ms <= 30000, `timeout ${live[0].ms} ms`);
    live[0].fn();
    await settle();
    assert.match(dom.mount.innerHTML, /unavailable/);
    assert.ok(f.calls[0].opts.signal.aborted, "the hung request is aborted");
    c.now += HOLD_OFF_MS;
    mod.renderOpScore();
    assert.strictEqual(f.calls.length, 2, "after the abort the mode fetches again");
  } finally {
    c.restore();
    f.restore();
    t.restore();
    dom.restore();
  }
});

test("S144-T-904: a landed fetch clears its timeout", async () => {
  const mod = await fresh();
  const dom = fakeDom();
  const t = stubTimers();
  const f = stubFetch(() => reply(body()));
  try {
    mod.renderOpScore();
    await settle();
    assert.strictEqual(t.timeouts.length, 1, "a timeout was armed");
    assert.strictEqual(t.timeouts.filter((x) => x.live).length, 0, "and cleared after landing");
    assert.match(dom.mount.innerHTML, /op-svg/);
  } finally {
    f.restore();
    t.restore();
    dom.restore();
  }
});

test("S144-T-904: a fetch that throws synchronously degrades and never pins the in-flight flag", async () => {
  const mod = await fresh();
  const dom = fakeDom();
  const f = stubFetch(() => { throw new TypeError("bad url"); });
  const c = stubClock();
  try {
    assert.doesNotThrow(() => mod.renderOpScore());
    await settle();
    assert.match(dom.mount.innerHTML, /unavailable/);
    c.now += HOLD_OFF_MS;
    mod.renderOpScore();
    assert.strictEqual(f.calls.length, 2, "the mode fetches again");
    await settle();
  } finally {
    c.restore();
    f.restore();
    dom.restore();
  }
});

// --- S144-U-953: a mode with no answer yet paints its loading line --------

function parked() {
  const held = [];
  const responder = (call) => new Promise((resolve, reject) => {
    held.push({ call, resolve, reject });
  });
  return { held, responder };
}

test("S144-U-953: a mode pressed with its answer out paints its own loading line, aria-busy, not the left mode's chart", async () => {
  const mod = await fresh();
  const dom = fakeDom();
  const p = parked();
  const f = stubFetch((call) => (call.url.includes("mode=sr") ? p.responder(call)
    : reply(body())));
  try {
    mod.renderOpScore();
    await settle();
    assert.match(dom.mount.innerHTML, /op-svg/);
    clickMode(dom.mount, "sr");
    await settle();
    assert.strictEqual(f.calls.length, 2, "SR is asked for once");
    const html = dom.mount.innerHTML;
    assert.match(html, /data-op-mode="sr" role="tab" aria-selected="true"/);
    assert.doesNotMatch(html, /op-svg/, "the ARAM chart must not stay under the SR tab");
    assert.doesNotMatch(html, /n=40/, "nor the ARAM caption");
    assert.match(html, /aria-labelledby="bi-opscore-tab-sr" aria-busy="true"/);
    assert.match(html, /class="op-empty op-loading">Loading SR OP-Score stats\.\.\.</);
    p.held[0].resolve({ ok: true, status: 200, json: () => Promise.resolve(body({ mode: "sr" })) });
    await settle();
    assert.match(dom.mount.innerHTML, /op-svg/, "the SR answer replaces the loading line");
    assert.doesNotMatch(dom.mount.innerHTML, /aria-busy|op-loading/);
  } finally {
    f.restore();
    dom.restore();
  }
});

test("S144-U-953: the first open paints the loading line, not a blank mount", async () => {
  const mod = await fresh();
  const dom = fakeDom();
  const p = parked();
  const f = stubFetch(p.responder);
  try {
    mod.renderOpScore();
    assert.match(dom.mount.innerHTML, /data-op-mode="aram" role="tab" aria-selected="true"/);
    assert.match(dom.mount.innerHTML, /Loading ARAM OP-Score stats\.\.\./);
    assert.match(dom.mount.innerHTML, /aria-busy="true"/);
    const before = dom.mount.innerHTML;
    mod.renderOpScore();
    assert.strictEqual(f.calls.length, 1, "in flight: not stacked");
    assert.strictEqual(dom.mount.innerHTML, before, "a repeat render keeps the loading line");
    p.held[0].reject(new Error("net"));
    await settle();
    assert.match(dom.mount.innerHTML, /OP-Score stats unavailable\./, "a failure replaces the loading line");
    assert.doesNotMatch(dom.mount.innerHTML, /aria-busy|op-loading/);
  } finally {
    f.restore();
    dom.restore();
  }
});

test("S144-U-953: a mode pressed back while its answer is still out paints loading again, without a second ask", async () => {
  const mod = await fresh();
  const dom = fakeDom();
  const p = parked();
  const f = stubFetch((call) => (call.url.includes("mode=sr") ? p.responder(call)
    : reply(body())));
  try {
    mod.renderOpScore();
    await settle();
    clickMode(dom.mount, "sr");
    clickMode(dom.mount, "aram");
    await settle();
    assert.match(dom.mount.innerHTML, /data-op-mode="aram" role="tab" aria-selected="true"/);
    assert.match(dom.mount.innerHTML, /op-svg/);
    clickMode(dom.mount, "sr");
    await settle();
    assert.strictEqual(f.calls.filter((c) => c.url.includes("mode=sr")).length, 1);
    assert.match(dom.mount.innerHTML, /data-op-mode="sr" role="tab" aria-selected="true"/);
    assert.match(dom.mount.innerHTML, /Loading SR OP-Score stats\.\.\./);
    assert.doesNotMatch(dom.mount.innerHTML, /op-svg/);
  } finally {
    f.restore();
    dom.restore();
  }
});

test("S144-U-953: a mode whose answer is past the TTL paints that answer while its refresh is out", async () => {
  const mod = await fresh();
  const dom = fakeDom();
  const savedNow = Date.now;
  let now = 1_000_000;
  Date.now = () => now;
  const p = parked();
  let parkAram = false;
  const f = stubFetch((call) => {
    if (call.url.includes("mode=sr")) {
      return reply(body({ mode: "sr", n_games: 77 }));
    }
    return parkAram ? p.responder(call) : reply(body());
  });
  try {
    mod.renderOpScore();
    await settle();
    clickMode(dom.mount, "sr");
    await settle();
    assert.match(dom.mount.innerHTML, /n=77/);
    now += 6 * 60 * 1000;
    parkAram = true;
    clickMode(dom.mount, "aram");
    await settle();
    assert.strictEqual(f.calls.filter((c) => !c.url.includes("mode=sr")).length, 2,
      "the stale ARAM answer is refreshed");
    const html = dom.mount.innerHTML;
    assert.match(html, /data-op-mode="aram" role="tab" aria-selected="true"/);
    assert.match(html, /op-svg/);
    assert.match(html, /n=40/, "ARAM's own (stale) answer, not SR's n=77");
    assert.doesNotMatch(html, /n=77|aria-busy|op-loading/);
  } finally {
    Date.now = savedNow;
    f.restore();
    dom.restore();
  }
});
