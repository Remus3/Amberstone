// web/js/panels/screen_read.test.mjs
//
// S144-T-881..886: true-audit of the SCREEN READ pill
// (web/js/panels/screen_read.js), the on-demand VLM read in the RIGHT NOW
// panel. tests/test_screen_read_dom.py greps the wiring; these drive the
// click handler and renderScreenRead under node against a minimal fake DOM,
// a fake clock and a fake fetch, so the button lifetime, the optimistic
// pending state and the degraded text are pinned by behaviour.
//
// The panel keeps module state (the repaint signature, the watchdog, the
// click it is waiting on) and binds its click handler at import, so every
// test imports a FRESH module instance through a query string after the fake
// DOM is installed.
//
// ASCII only. Run with `node --test`.

import test from "node:test";
import assert from "node:assert";

let _n = 0;

// ---------------------------------------------------------------- fakes

class FakeClassList {
  constructor(owner) { this.owner = owner; }
  _set() { return new Set(String(this.owner.className || "").split(/\s+/).filter(Boolean)); }
  toggle(name, on) {
    const s = this._set();
    const want = on === undefined ? !s.has(name) : !!on;
    if (want) s.add(name); else s.delete(name);
    this.owner.className = [...s].join(" ");
    return want;
  }
  contains(name) { return this._set().has(name); }
}

class FakeEl {
  constructor(id) {
    this.id = id;
    this.hidden = true;
    this.disabled = false;
    this.className = "";
    this.textContent = "";
    this.title = "";
    this.dataset = {};
    this.classList = new FakeClassList(this);
    this.listeners = {};
  }
  addEventListener(type, fn) {
    (this.listeners[type] = this.listeners[type] || []).push(fn);
  }
}

// A controllable clock: setTimeout / clearTimeout / Date.now are replaced
// for the duration of one test and restored by restore().
function installClock(startMs = 1_800_000_000_000) {
  const real = {
    setTimeout: globalThis.setTimeout,
    clearTimeout: globalThis.clearTimeout,
    now: Date.now,
  };
  let now = startMs;
  let seq = 0;
  const timers = new Map();
  globalThis.setTimeout = (fn, ms) => {
    seq += 1;
    timers.set(seq, { fn, at: now + Math.max(0, Number(ms) || 0) });
    return seq;
  };
  globalThis.clearTimeout = (id) => { timers.delete(id); };
  Date.now = () => now;
  return {
    advance(ms) {
      const end = now + ms;
      for (;;) {
        let next = null;
        for (const [id, t] of timers) {
          if (t.at <= end && (next === null || t.at < timers.get(next).at)) next = id;
        }
        if (next === null) break;
        const t = timers.get(next);
        timers.delete(next);
        now = t.at;
        t.fn();
      }
      now = end;
    },
    nowS() { return now / 1000; },
    pending() { return timers.size; },
    restore() {
      globalThis.setTimeout = real.setTimeout;
      globalThis.clearTimeout = real.clearTimeout;
      Date.now = real.now;
    },
  };
}

function installDom({ omit = [] } = {}) {
  const ids = {};
  for (const id of ["rn-sr-btn", "rn-sr-pill"]) {
    if (!omit.includes(id)) ids[id] = new FakeEl(id);
  }
  globalThis.document = { getElementById: (id) => ids[id] || null };
  return ids;
}

function installStorage(token, { throws = false } = {}) {
  globalThis.localStorage = {
    getItem(k) {
      if (throws) throw new Error("SecurityError: storage disabled");
      return k === "rc_dash_token" ? token : null;
    },
  };
}

// fetch fake: records calls; the reply is a resolved Response-like, a
// rejection, or a never-settling promise that honours an AbortSignal.
function installFetch(mode = { ok: true, status: 200 }) {
  const calls = [];
  globalThis.fetch = (url, init) => {
    calls.push({ url, init });
    if (mode === "reject") return Promise.reject(new TypeError("Failed to fetch"));
    if (mode === "hang") {
      return new Promise((_resolve, reject) => {
        const sig = init && init.signal;
        if (sig) {
          sig.addEventListener("abort", () => reject(new Error("AbortError")));
        }
      });
    }
    return Promise.resolve({ ok: mode.ok, status: mode.status });
  };
  return calls;
}

async function load(opts = {}) {
  const dom = installDom(opts);
  _n += 1;
  const mod = await import(`./screen_read.js?case=${_n}`);
  return { mod, btn: dom["rn-sr-btn"], pill: dom["rn-sr-pill"] };
}

function click(btn) {
  const fns = btn.listeners.click || [];
  return Promise.all(fns.map((fn) => fn()));
}

async function flush() {
  for (let i = 0; i < 5; i += 1) await Promise.resolve();
}

function doc(status, extra = {}) {
  return { screen_read: { status, ts: 1_799_999_000, ...extra } };
}

// ---------------------------------------------------------------- baseline

test("no doc: pill hidden, button armed", async () => {
  installStorage(null);
  const { mod, btn, pill } = await load();
  pill.hidden = false;
  btn.disabled = true;
  mod.renderScreenRead({});
  assert.strictEqual(pill.hidden, true);
  assert.strictEqual(btn.disabled, false);
});

test("ok doc renders the read and re-arms the button", async () => {
  const clock = installClock();
  try {
    installStorage(null);
    const { mod, btn, pill } = await load();
    mod.renderScreenRead(doc("ok", { text: "  Ward river before drake.  ", ts: clock.nowS() - 30 }));
    assert.strictEqual(pill.hidden, false);
    assert.strictEqual(pill.textContent, "Ward river before drake.");
    assert.ok(pill.className.includes("is-ok"));
    assert.strictEqual(btn.disabled, false);
    assert.strictEqual(pill.title, "VLM coach - 30s ago");
  } finally { clock.restore(); }
});

test("missing elements: render and import are no-ops", async () => {
  installStorage(null);
  const { mod } = await load({ omit: ["rn-sr-btn", "rn-sr-pill"] });
  assert.doesNotThrow(() => mod.renderScreenRead(doc("ok", { text: "x" })));
});

// --------------------------------------------- S144-T-881 stuck pending

test("S144-T-881: a pending doc that never turns terminal re-arms the button", async () => {
  const clock = installClock();
  try {
    installStorage(null);
    const { mod, btn, pill } = await load();
    // Fresh page load onto a pending doc left behind by a restart mid-read.
    const st = doc("pending", { ts: clock.nowS() - 5 });
    mod.renderScreenRead(st);
    assert.strictEqual(btn.disabled, true);
    assert.ok(pill.className.includes("is-pending"));
    // The same doc keeps arriving on every poll.
    for (let i = 0; i < 40; i += 1) {
      clock.advance(2000);
      mod.renderScreenRead(st);
    }
    assert.strictEqual(btn.disabled, false, "the button must not stay disabled forever");
    assert.ok(pill.className.includes("is-error"), pill.className);
    assert.ok(!pill.className.includes("is-pending"), pill.className);
    assert.match(pill.textContent, /did not finish/);
    // A later poll of the same stale doc does not flip it back to pending.
    clock.advance(2000);
    mod.renderScreenRead(st);
    assert.strictEqual(btn.disabled, false);
    assert.ok(pill.className.includes("is-error"));
  } finally { clock.restore(); }
});

test("S144-T-881: a pending doc that turns terminal in time is not flagged", async () => {
  const clock = installClock();
  try {
    installStorage(null);
    const { mod, btn, pill } = await load();
    mod.renderScreenRead(doc("pending", { ts: clock.nowS() }));
    clock.advance(10_000);
    mod.renderScreenRead(doc("ok", { text: "Back off, jungler topside.", ts: clock.nowS() }));
    clock.advance(120_000);
    assert.strictEqual(pill.textContent, "Back off, jungler topside.");
    assert.ok(pill.className.includes("is-ok"));
    assert.strictEqual(btn.disabled, false);
    assert.strictEqual(clock.pending(), 0, "no watchdog left armed after a terminal doc");
  } finally { clock.restore(); }
});

// ------------------------------------ S144-T-882 optimistic pending / POST

test("S144-T-882: the next poll of the OLD doc does not clobber the click", async () => {
  const clock = installClock();
  try {
    installStorage(null);
    installFetch({ ok: true, status: 200 });
    const { mod, btn, pill } = await load();
    const old = doc("ok", { text: "Old read.", ts: clock.nowS() - 600 });
    mod.renderScreenRead(old);
    await click(btn);
    await flush();
    assert.strictEqual(btn.disabled, true);
    assert.match(pill.textContent, /reading the screen/);
    // A poll that was already in flight returns the previous doc.
    mod.renderScreenRead(old);
    assert.strictEqual(btn.disabled, true, "button re-armed by a stale poll");
    assert.match(pill.textContent, /reading the screen/, "old read repainted over the click");
    assert.ok(pill.className.includes("is-pending"));
    // The backend pending marker then the terminal doc land normally.
    mod.renderScreenRead(doc("pending", { ts: clock.nowS() }));
    assert.strictEqual(btn.disabled, true);
    mod.renderScreenRead(doc("ok", { text: "New read.", ts: clock.nowS() + 3 }));
    assert.strictEqual(pill.textContent, "New read.");
    assert.strictEqual(btn.disabled, false);
  } finally { clock.restore(); }
});

test("S144-T-882: a click with no previous doc survives an empty poll", async () => {
  const clock = installClock();
  try {
    installStorage(null);
    installFetch({ ok: true, status: 200 });
    const { mod, btn, pill } = await load();
    mod.renderScreenRead({});
    await click(btn);
    await flush();
    mod.renderScreenRead({});
    assert.strictEqual(pill.hidden, false, "pill hidden by an empty poll right after the click");
    assert.strictEqual(btn.disabled, true);
  } finally { clock.restore(); }
});

for (const [label, mode, re] of [
  ["a 401 (token missing)", { ok: false, status: 401 }, /token/],
  ["a 403 (peer refused)", { ok: false, status: 403 }, /token|refused/],
  ["a 500", { ok: false, status: 500 }, /request failed/],
  ["a network error", "reject", /request failed/],
]) {
  test(`S144-T-882: ${label} on the POST is surfaced and re-arms the button`, async () => {
    const clock = installClock();
    try {
      installStorage(null);
      installFetch(mode);
      const { mod, btn, pill } = await load();
      const old = doc("ok", { text: "Old read.", ts: clock.nowS() - 600 });
      mod.renderScreenRead(old);
      await click(btn);
      await flush();
      assert.strictEqual(btn.disabled, false);
      assert.ok(pill.className.includes("is-error"), pill.className);
      assert.match(pill.textContent, re);
      // The next poll of the unchanged doc keeps the failure visible.
      mod.renderScreenRead(old);
      assert.ok(pill.className.includes("is-error"));
      assert.match(pill.textContent, re);
      assert.strictEqual(clock.pending(), 0, "no watchdog left armed after a failed POST");
    } finally { clock.restore(); }
  });
}

test("S144-T-882: with no doc yet, a refused POST survives the next empty poll", async () => {
  const clock = installClock();
  try {
    installStorage(null);
    installFetch({ ok: false, status: 401 });
    const { mod, btn, pill } = await load();
    mod.renderScreenRead({});
    await click(btn);
    await flush();
    for (let i = 0; i < 3; i += 1) {
      clock.advance(2000);
      mod.renderScreenRead({});
    }
    assert.strictEqual(pill.hidden, false, "401 error hidden by the next poll");
    assert.match(pill.textContent, /token/);
    assert.strictEqual(btn.disabled, false);
    // A later real doc replaces it as usual.
    mod.renderScreenRead(doc("ok", { text: "Fresh read.", ts: clock.nowS() }));
    assert.strictEqual(pill.textContent, "Fresh read.");
    assert.ok(pill.className.includes("is-ok"));
    // The local error no longer pins the pill: a vanished doc hides it.
    mod.renderScreenRead({});
    assert.strictEqual(pill.hidden, true);
  } finally { clock.restore(); }
});

test("S144-T-881: with no doc yet, a stalled click survives the next empty poll", async () => {
  const clock = installClock();
  try {
    installStorage(null);
    installFetch({ ok: true, status: 200 });
    const { mod, btn, pill } = await load();
    mod.renderScreenRead({});
    await click(btn);
    await flush();
    for (let i = 0; i < 25; i += 1) {
      clock.advance(2000);
      mod.renderScreenRead({});
    }
    assert.strictEqual(pill.hidden, false, "stall error hidden by the next poll");
    assert.match(pill.textContent, /did not finish/);
    assert.strictEqual(btn.disabled, false);
    // The next click clears the local error and reads again.
    await click(btn);
    await flush();
    assert.match(pill.textContent, /reading the screen/);
    assert.strictEqual(btn.disabled, true);
  } finally { clock.restore(); }
});

test("S144-T-882: a POST refused AFTER a stale poll is still surfaced", async () => {
  const clock = installClock();
  try {
    installStorage(null);
    let reply = null;
    globalThis.fetch = () => new Promise((resolve) => { reply = resolve; });
    const { mod, btn, pill } = await load();
    const old = doc("ok", { text: "Old read.", ts: clock.nowS() - 600 });
    mod.renderScreenRead(old);
    const p = click(btn);
    await flush();
    // The previous doc arrives on a poll while the POST is still open.
    mod.renderScreenRead(old);
    mod.renderScreenRead(old);
    reply({ ok: false, status: 401 });
    await p;
    await flush();
    assert.strictEqual(btn.disabled, false);
    assert.ok(pill.className.includes("is-error"), pill.className);
    assert.match(pill.textContent, /token/);
  } finally { clock.restore(); }
});

test("S144-T-882: a successful POST sends the command and the stored token", async () => {
  const clock = installClock();
  try {
    installStorage("tok-123");
    const calls = installFetch({ ok: true, status: 200 });
    const { btn } = await load();
    await click(btn);
    await flush();
    assert.strictEqual(calls.length, 1);
    assert.strictEqual(calls[0].url, "/api/command");
    assert.strictEqual(calls[0].init.method, "POST");
    assert.strictEqual(calls[0].init.headers["X-RC-Token"], "tok-123");
    assert.deepStrictEqual(JSON.parse(calls[0].init.body), { command: "screen_read" });
  } finally { clock.restore(); }
});

test("S144-T-882: a double click sends one POST", async () => {
  const clock = installClock();
  try {
    installStorage(null);
    const calls = installFetch({ ok: true, status: 200 });
    const { btn } = await load();
    await Promise.all([click(btn), click(btn)]);
    await flush();
    assert.strictEqual(calls.length, 1);
  } finally { clock.restore(); }
});

// --------------------------------------- S144-T-883 raw error text

test("S144-T-883: an unknown error code never reaches the pill raw", async () => {
  installStorage(null);
  const { mod, pill } = await load();
  const raw = "Error code: 400 - {'type': 'error', 'error': {'message': 'Your credit balance is too low'}}";
  mod.renderScreenRead(doc("error", { error: raw }));
  assert.ok(pill.className.includes("is-error"));
  assert.ok(!pill.textContent.includes("credit"), pill.textContent);
  assert.ok(!pill.textContent.includes("400"), pill.textContent);
  assert.match(pill.textContent, /try again/);
});

test("S144-T-883: an unknown status never reaches the pill raw", async () => {
  installStorage(null);
  const { mod, pill } = await load();
  mod.renderScreenRead(doc("overloaded_error: rate limited"));
  assert.ok(!pill.textContent.includes("rate limited"), pill.textContent);
  assert.ok(pill.className.includes("is-error"));
});

test("S144-T-883: every known backend code keeps its friendly text", async () => {
  installStorage(null);
  const { mod, pill } = await load();
  const want = {
    no_fresh_frame: /no live frame/,
    no_api_key: /vision key missing/,
    vision_failed: /vision call failed/,
    worker_failed: /vision call failed/,
    empty_note: /no read produced/,
  };
  let ts = 1;
  for (const [code, re] of Object.entries(want)) {
    ts += 1;
    mod.renderScreenRead(doc("error", { error: code, ts }));
    assert.match(pill.textContent, re, code);
  }
});

// ------------------------------------ S144-T-884 non-text payload fields

test("S144-T-884: a non-string text is not rendered as [object Object]", async () => {
  installStorage(null);
  const { mod, pill } = await load();
  mod.renderScreenRead(doc("ok", { text: { note: "x" } }));
  assert.ok(!pill.textContent.includes("[object"), pill.textContent);
  assert.ok(pill.className.includes("is-error"));
  mod.renderScreenRead(doc("ok", { text: ["a", "b"], ts: 5 }));
  assert.ok(!pill.textContent.includes("a,b"), pill.textContent);
});

test("S144-T-884: a non-string error / status is not rendered raw", async () => {
  installStorage(null);
  const { mod, pill } = await load();
  mod.renderScreenRead(doc("error", { error: { code: "no_api_key" } }));
  assert.ok(!pill.textContent.includes("[object"), pill.textContent);
  mod.renderScreenRead({ screen_read: { status: { s: "ok" }, text: "hi", ts: 9 } });
  assert.ok(!pill.textContent.includes("[object"), pill.textContent);
  assert.ok(pill.className.includes("is-error"));
});

test("S144-T-884: an oversized text is capped", async () => {
  installStorage(null);
  const { mod, pill } = await load();
  mod.renderScreenRead(doc("ok", { text: "w ".repeat(5000) }));
  assert.ok(pill.textContent.length <= 281, String(pill.textContent.length));
});

test("S144-T-884: a whitespace-only ok text is an empty read, not a blank pill", async () => {
  installStorage(null);
  const { mod, pill } = await load();
  mod.renderScreenRead(doc("ok", { text: "   " }));
  assert.ok(pill.className.includes("is-error"));
  assert.match(pill.textContent, /no read produced/);
});

// -------------------------------------------------- S144-T-885 age label

test("S144-T-885: the age label never reads 60m and never trusts a junk ts", async () => {
  const clock = installClock();
  try {
    installStorage(null);
    const { mod, pill } = await load();
    const ageOf = (ts) => {
      mod.renderScreenRead(doc("ok", { text: "r", ts }));
      return pill.title;
    };
    const now = clock.nowS();
    assert.strictEqual(ageOf(now - 3590), "VLM coach - 59m ago");
    assert.strictEqual(ageOf(now - 89), "VLM coach - 1m ago");
    assert.strictEqual(ageOf(now - 7100), "VLM coach - 1h ago");
    assert.strictEqual(ageOf(now + 3600), "VLM coach", "a future stamp is not '0s ago'");
    assert.strictEqual(ageOf(Infinity), "VLM coach");
    assert.strictEqual(ageOf("abc"), "VLM coach");
  } finally { clock.restore(); }
});

// --------------------------------------- S144-T-886 token read / POST hang

test("S144-T-886: a throwing localStorage still sends the POST without a token", async () => {
  const clock = installClock();
  try {
    installStorage(null, { throws: true });
    const calls = installFetch({ ok: true, status: 200 });
    const { btn, pill } = await load();
    await click(btn);
    await flush();
    assert.strictEqual(calls.length, 1);
    assert.ok(!("X-RC-Token" in calls[0].init.headers));
    assert.match(pill.textContent, /reading the screen/);
  } finally { clock.restore(); }
});

test("S144-T-886: a hung POST is aborted and surfaced, not left reading", async () => {
  const clock = installClock();
  try {
    installStorage(null);
    const calls = installFetch("hang");
    const { mod, btn, pill } = await load();
    mod.renderScreenRead(doc("ok", { text: "Old read.", ts: clock.nowS() - 600 }));
    const p = click(btn);
    await flush();
    assert.ok(calls[0].init.signal, "the POST carries an AbortSignal");
    clock.advance(15_000);
    await p;
    await flush();
    assert.strictEqual(calls[0].init.signal.aborted, true);
    assert.strictEqual(btn.disabled, false);
    assert.ok(pill.className.includes("is-error"));
    assert.match(pill.textContent, /request failed/);
  } finally { clock.restore(); }
});

// ---------------------------------------- S144-Q-517 the age on the pill

test("S144-Q-517: a kept read shows its age, and the age moves on", async () => {
  const clock = installClock();
  try {
    installStorage(null);
    installFetch({ ok: true, status: 200 });
    const { mod, btn, pill } = await load();
    const read = doc("ok", { text: "Ward river.", ts: clock.nowS() - 30 });
    mod.renderScreenRead(read);
    assert.strictEqual(pill.dataset.age, "30s ago");
    assert.strictEqual(pill.textContent, "Ward river.");
    clock.advance(600_000);
    mod.renderScreenRead(read);   // the same doc on a later poll
    assert.strictEqual(pill.dataset.age, "10m ago");
    await click(btn);
    await flush();
    assert.ok(!("age" in pill.dataset), "a waiting click shows an old age");
    mod.renderScreenRead(read);
    assert.ok(!("age" in pill.dataset), "a stale poll put the old age back");
    mod.renderScreenRead(doc("pending", { ts: clock.nowS() }));
    clock.advance(2000);
    mod.renderScreenRead(doc("pending", { ts: clock.nowS() - 2 }));
    assert.ok(!("age" in pill.dataset), "a pending read has no age");
    mod.renderScreenRead(doc("error", { error: "empty_note", ts: clock.nowS() }));
    assert.strictEqual(pill.dataset.age, "0s ago");
  } finally { clock.restore(); }
});

test("S144-Q-517: a refused click does not take the old read's age", async () => {
  const clock = installClock();
  try {
    installStorage(null);
    installFetch({ ok: false, status: 401 });
    const { mod, btn, pill } = await load();
    const old = doc("ok", { text: "Old read.", ts: clock.nowS() - 600 });
    mod.renderScreenRead(old);
    await click(btn);
    await flush();
    mod.renderScreenRead(old);
    assert.match(pill.textContent, /token/);
    assert.ok(!("age" in pill.dataset), pill.dataset.age);
  } finally { clock.restore(); }
});
