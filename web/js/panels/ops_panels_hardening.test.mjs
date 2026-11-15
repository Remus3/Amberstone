// web/js/panels/ops_panels_hardening.test.mjs
//
// s144 true-audit of web/js/panels/ops_panels.js (the four /ops.html cards).
// Run with `node --test`. Each finding was pinned red against the pre-audit
// module before the fix:
//   S144-T-1894  one card's payload of an unexpected shape ({} - the mock
//                server's generic /api/* answer - an array, a non-array
//                seams / pills / buckets, a non-string seam or mode) threw a
//                TypeError out of its render, so renderOpsPanels rejected and
//                every card after it in the paint order was never painted.
//   S144-T-1895  no fetch timeout, and Promise.allSettled painted nothing
//                until ALL four answered: one hung route froze every card and
//                the page stamp, and each 30 s tick stacked four more fetches.
//   S144-T-1896  a failed fetch painted the raw error text
//                ("unavailable - TypeError: Failed to fetch", "SyntaxError:
//                Unexpected token ...") and a non-string route reason painted
//                "[object Object]".
//   S144-T-1897  the ingest card read row state through a plain object, so a
//                state of "toString" / "constructor" (an Object.prototype
//                member) was taken as a known state and painted function
//                source; a non-string label / value painted "[object Object]".
//   S144-T-1898  a payload missing a count painted "undefined wired,
//                undefined inert", "of NaN rows" or "undefined pill(s) out of
//                agreement" instead of saying the count was not reported.
//   S144-T-1899  overlapping ticks: a second renderOpsPanels while one was in
//                flight started four more fetches, and the older answers could
//                paint over the newer ones.

import test from "node:test";
import assert from "node:assert";

import {
  renderSeamMap, renderDriftStrip, renderGatedQueue, ingestCardModel,
  renderIngestFreshness, renderOpsPanels,
} from "./ops_panels.js";

// ------------------------------------------------------------- fake DOM
class FakeEl {
  constructor(tag) {
    this.tagName = String(tag).toUpperCase();
    this.className = "";
    this.title = "";
    this.children = [];
    this.attrs = {};
    this._text = "";
  }
  get textContent() {
    if (this.children.length) return this.children.map((c) => c.textContent).join("");
    return this._text;
  }
  set textContent(v) {
    // Browser semantics: null -> "", anything else is String()-coerced.
    this._text = v === null || v === undefined ? "" : String(v);
    this.children = [];
  }
  appendChild(c) { this.children.push(c); c.parent = this; return c; }
  setAttribute(k, v) { this.attrs[k] = String(v); }
  getAttribute(k) { return this.attrs[k] ?? null; }
  replaceChildren() { this.children = []; }
  _matches(sel) {
    const attr = sel.match(/^\[([a-z-]+)="([^"]*)"\]$/);
    if (attr) return this.attrs[attr[1]] === attr[2];
    if (sel.startsWith(".")) {
      const need = sel.slice(1).split(".");
      const have = this.className.split(/\s+/);
      return need.every((c) => have.includes(c));
    }
    return this.tagName === sel.toUpperCase();
  }
  querySelector(sel) {
    for (const c of this.children) {
      if (c._matches(sel)) return c;
      const hit = c.querySelector(sel);
      if (hit) return hit;
    }
    return null;
  }
  querySelectorAll(sel) {
    const out = [];
    for (const c of this.children) {
      if (c._matches(sel)) out.push(c);
      out.push(...c.querySelectorAll(sel));
    }
    return out;
  }
}

const IDS = ["seam-map-panel", "drift-strip-panel", "gated-queue-panel",
  "ingest-freshness-panel"];

function installDom() {
  const hosts = {};
  for (const id of IDS) hosts[id] = new FakeEl("section");
  globalThis.document = {
    createElement: (t) => new FakeEl(t),
    getElementById: (id) => (Object.hasOwn(hosts, id) ? hosts[id] : null),
  };
  return hosts;
}

function text(host) { return host.textContent; }

function failText(host) {
  const f = host.querySelector(".ops-fail");
  return f ? f.textContent : null;
}

// Quiet the module's console.warn of raw causes while a test runs.
const _warn = console.warn;
function muteWarn() {
  const seen = [];
  console.warn = (...a) => { seen.push(a.map(String).join(" ")); };
  return { seen, restore: () => { console.warn = _warn; } };
}

// ------------------------------------------------------------- payloads
const SEAM = {
  ok: true, wired_count: 1, inert_count: 1,
  seams: [
    { seam: "ehp.example_wired_seam", flag: "yes", transport: "yes", route: "yes",
      inert: false, reason: "" },
    { seam: "dps.apply_example_seam", flag: "yes", transport: "no", route: "no",
      inert: true, reason: "synthetic inert row" },
  ],
};
const DRIFT = {
  ok: true, amber_count: 1,
  pills: [
    { key: "engine", label: "ENGINE", value: "v0.0.1", state: "ok" },
    { key: "ds_patch", label: "DS patch", value: "26.1", state: "amber", reason: "differs" },
  ],
};
const GATED = {
  ok: true, total_open: 3, total_done: 2,
  buckets: [
    { gate: 1, label: "Ranked SR", mode: "SR", open: 2, done: 1 },
    { gate: 2, label: "ARAM Mayhem", mode: "ARAM", open: 1, done: 1 },
    { gate: 3, label: "Empty", mode: "ARENA", open: 0, done: 0 },
  ],
};
const INGEST = {
  ok: true, basis: "last 1 receipt(s)",
  rows: [
    { key: "last_receipt", label: "Last game ingest", value: "ok", state: "ok" },
    { key: "tally", label: "Recent receipts", value: "1 of 1", state: "ok" },
    { key: "lag", label: "Last game vs rewind DB", value: "caught up", state: "ok" },
    { key: "catchup", label: "Catchup last run", value: "never ran", state: "unknown" },
    { key: "retry_backlog", label: "fetch_retry backlog", value: "0 pending", state: "ok" },
  ],
};

function res(body, status = 200) {
  return { ok: status >= 200 && status < 300, status, json: async () => body };
}

function installFetch(routes) {
  const calls = [];
  globalThis.fetch = (url, opts) => {
    calls.push(url);
    const h = routes[url];
    return h ? h(opts) : Promise.resolve(res({}, 404));
  };
  return calls;
}

const OK_ROUTES = {
  "/api/ops/seam-map": async () => res(SEAM),
  "/api/ops/drift-strip": async () => res(DRIFT),
  "/api/ops/gated-queue": async () => res(GATED),
  "/api/ops/ingest-freshness": async () => res(INGEST),
};

function hung(opts) {
  // Honour an abort like a browser would; never settle otherwise.
  return new Promise((_resolve, reject) => {
    const sig = opts && opts.signal;
    if (sig) sig.addEventListener("abort", () => reject(new Error("AbortError: aborted")));
  });
}

function deaf() {
  // A fetch that ignores its abort signal entirely.
  return new Promise(() => {});
}

function within(p, ms, what) {
  let t;
  const guard = new Promise((_r, rej) => {
    t = setTimeout(() => rej(new Error(what + " did not settle in " + ms + " ms")), ms);
  });
  return Promise.race([p, guard]).finally(() => clearTimeout(t));
}

const tick = () => new Promise((r) => setTimeout(r, 0));

// ------------------------------------------------- characterization (ok path)
test("ok path: seam caption, inert row first, NO carried as a word", () => {
  const h = installDom();
  renderSeamMap(SEAM);
  const host = h["seam-map-panel"];
  assert.strictEqual(host.querySelector(".ops-cap").textContent, "1 wired, 1 inert of 2");
  const rows = host.querySelectorAll("tr").slice(1);
  assert.strictEqual(rows[0].className, "inert");
  assert.match(rows[0].textContent, /dps\.apply_example_seam.*NO.*NO/);
  assert.strictEqual(rows[0].title, "synthetic inert row");
  assert.strictEqual(rows[1].title, "");
});

test("ok path: drift strip pills and caption", () => {
  const h = installDom();
  renderDriftStrip(DRIFT);
  const host = h["drift-strip-panel"];
  const pills = host.querySelectorAll(".pill");
  assert.deepStrictEqual(pills.map((p) => p.className), ["pill", "pill amber"]);
  assert.strictEqual(pills[1].title, "differs");
  assert.strictEqual(host.querySelector(".ops-cap").textContent, "1 pill(s) out of agreement");
  renderDriftStrip({ ...DRIFT, amber_count: 0 });
  assert.strictEqual(host.querySelector(".ops-cap").textContent, "all sources agree");
});

test("ok path: gated queue skips an empty bucket and sums the footer", () => {
  const h = installDom();
  renderGatedQueue(GATED);
  const host = h["gated-queue-panel"];
  assert.deepStrictEqual(host.querySelectorAll(".n").map((n) => n.textContent),
    ["2 open / 1 done", "1 open / 1 done"]);
  assert.deepStrictEqual(host.querySelectorAll(".mode").map((n) => n.className),
    ["mode sr", "mode aram"]);
  assert.strictEqual(host.querySelector(".big").textContent, "3");
  assert.match(text(host), / of 5 rows$/);
});

test("ok path: an ok:false route answer paints its own reason", () => {
  const h = installDom();
  renderGatedQueue({ ok: false, reason: "panel computation failed" });
  assert.strictEqual(failText(h["gated-queue-panel"]), "unavailable - panel computation failed");
});

// ------------------------------------------------------ S144-T-1894 (shape)
test("S144-T-1894: a junk payload never throws out of a card render", () => {
  const junk = [{}, [], 7, "x", { ok: true }, { ok: true, seams: "x", pills: {}, buckets: 3 }];
  for (const data of junk) {
    const h = installDom();
    for (const [fn, id] of [[renderSeamMap, "seam-map-panel"],
      [renderDriftStrip, "drift-strip-panel"], [renderGatedQueue, "gated-queue-panel"]]) {
      assert.doesNotThrow(() => fn(data), `${fn.name}(${JSON.stringify(data)})`);
      assert.match(failText(h[id]) || "", /^unavailable - /,
        `${fn.name}(${JSON.stringify(data)}) must say unavailable`);
    }
  }
});

test("S144-T-1894: a junk row never throws and never paints [object Object]", () => {
  const h = installDom();
  const seam = { ok: true, wired_count: 0, inert_count: 2, seams: [
    null, 5, { seam: 42, flag: { a: 1 }, transport: "no", route: ["x"], inert: true,
      reason: { why: 1 } },
    { seam: "b.ok", flag: "yes", transport: "yes", route: "yes", inert: "yes" },
  ] };
  assert.doesNotThrow(() => renderSeamMap(seam));
  const t = text(h["seam-map-panel"]);
  assert.doesNotMatch(t, /object Object|undefined|NaN/);
  const titles = h["seam-map-panel"].querySelectorAll("tr").map((r) => r.title);
  assert.ok(titles.every((x) => !/object/.test(x)), titles.join("|"));

  const gated = { ok: true, total_open: 1, total_done: 0, buckets: [
    null, { label: "x", mode: null, open: 1, done: 0 },
    { label: { l: 1 }, mode: 5, open: "2", done: true },
  ] };
  assert.doesNotThrow(() => renderGatedQueue(gated));
  assert.doesNotMatch(text(h["gated-queue-panel"]), /object Object|undefined|NaN|true/);

  const drift = { ok: true, amber_count: 0, pills: [null, { label: { x: 1 }, value: [1], state: "toString" }] };
  assert.doesNotThrow(() => renderDriftStrip(drift));
  const pill = h["drift-strip-panel"].querySelector(".pill");
  assert.strictEqual(pill.className, "pill unknown");
  assert.doesNotMatch(text(h["drift-strip-panel"]), /object Object|function/);
});

test("S144-T-1894: one junk card never stops the others painting", async () => {
  const h = installDom();
  installFetch({ ...OK_ROUTES, "/api/ops/seam-map": async () => res({}) });
  const m = muteWarn();
  try {
    await within(renderOpsPanels(), 2000, "renderOpsPanels");
  } finally { m.restore(); }
  assert.match(failText(h["seam-map-panel"]) || "", /^unavailable - /);
  assert.strictEqual(h["drift-strip-panel"].querySelector(".ops-cap").textContent,
    "1 pill(s) out of agreement");
  assert.strictEqual(h["gated-queue-panel"].querySelector(".big").textContent, "3");
  assert.strictEqual(h["ingest-freshness-panel"].querySelector(".ing-basis").textContent,
    "last 1 receipt(s)");
});

test("S144-T-1894: a render that throws is contained to its own card", async () => {
  const h = installDom();
  // A host whose first DOM read throws: the seam render blows up, the card
  // then paints its own failure, and nothing escapes into the other cards.
  const real = h["seam-map-panel"].querySelector.bind(h["seam-map-panel"]);
  let reads = 0;
  h["seam-map-panel"].querySelector = (sel) => {
    reads += 1;
    if (reads === 1) throw new Error("synthetic DOM failure");
    return real(sel);
  };
  installFetch(OK_ROUTES);
  const m = muteWarn();
  try {
    await within(renderOpsPanels(), 2000, "renderOpsPanels");
  } finally { m.restore(); }
  assert.ok(m.seen.some((s) => /synthetic DOM failure/.test(s)), m.seen.join("\n"));
  assert.strictEqual(failText(h["seam-map-panel"]), "unavailable - could not render the answer");
  assert.strictEqual(h["gated-queue-panel"].querySelector(".big").textContent, "3");
  assert.strictEqual(h["drift-strip-panel"].querySelector(".ops-cap").textContent,
    "1 pill(s) out of agreement");
});

// ------------------------------------------------------ S144-T-1895 (hang)
test("S144-T-1895: a hung route times out and the others paint first", async () => {
  const h = installDom();
  installFetch({ ...OK_ROUTES, "/api/ops/gated-queue": hung });
  const m = muteWarn();
  let p;
  try {
    p = renderOpsPanels({ timeoutMs: 80 });
    await tick(); await tick(); await tick();
    // Independent: the three live cards are painted while gated still waits.
    assert.strictEqual(h["seam-map-panel"].querySelector(".ops-cap").textContent,
      "1 wired, 1 inert of 2");
    assert.strictEqual(h["gated-queue-panel"].querySelector(".ops-body"), null);
    await within(p, 2000, "renderOpsPanels with a hung route");
  } finally { m.restore(); }
  assert.strictEqual(failText(h["gated-queue-panel"]), "unavailable - route timed out");
});

test("S144-T-1895: a fetch that ignores its abort signal still times out", async () => {
  const h = installDom();
  installFetch({ ...OK_ROUTES, "/api/ops/ingest-freshness": deaf });
  const m = muteWarn();
  try {
    await within(renderOpsPanels({ timeoutMs: 60 }), 2000, "renderOpsPanels with a deaf fetch");
  } finally { m.restore(); }
  assert.strictEqual(h["ingest-freshness-panel"].querySelector(".ing-basis").textContent,
    "unavailable - route timed out");
});

test("S144-T-1895: a junk timeoutMs falls back to the default, never 0 / NaN", async () => {
  installDom();
  installFetch(OK_ROUTES);
  for (const t of [0, -1, NaN, Infinity, "50", null]) {
    await within(renderOpsPanels({ timeoutMs: t }), 2000, "renderOpsPanels " + String(t));
  }
});

// ------------------------------------------------- S144-T-1896 (raw errors)
test("S144-T-1896: a network failure paints a friendly reason, not the raw error", async () => {
  const h = installDom();
  installFetch({
    ...OK_ROUTES,
    "/api/ops/seam-map": async () => { throw new TypeError("Failed to fetch"); },
    "/api/ops/drift-strip": async () => ({ ok: true, status: 200,
      json: async () => { throw new SyntaxError("Unexpected token '<', \"<!DOCTYPE \" is not valid JSON"); } }),
    "/api/ops/gated-queue": async () => res({ ok: false }, 503),
  });
  const m = muteWarn();
  try {
    await within(renderOpsPanels(), 2000, "renderOpsPanels");
  } finally { m.restore(); }
  assert.strictEqual(failText(h["seam-map-panel"]), "unavailable - route did not answer");
  assert.strictEqual(failText(h["drift-strip-panel"]), "unavailable - route answered non-JSON");
  assert.strictEqual(failText(h["gated-queue-panel"]), "unavailable - HTTP 503");
  // The raw cause still reaches the console for whoever debugs it.
  assert.ok(m.seen.some((s) => /Failed to fetch/.test(s)), m.seen.join("\n"));
});

test("S144-T-1896: a non-string or junk route reason is never painted raw", () => {
  const h = installDom();
  renderSeamMap({ ok: false, reason: { a: 1 } });
  assert.strictEqual(failText(h["seam-map-panel"]), "unavailable - route did not answer");
  renderDriftStrip({ ok: false, reason: "line1\nline2\u0007" });
  assert.strictEqual(failText(h["drift-strip-panel"]), "unavailable - line1 line2");
  renderGatedQueue({ ok: false, reason: "x".repeat(500) });
  assert.ok(failText(h["gated-queue-panel"]).length <= 200);
  const m = ingestCardModel({ ok: false, reason: ["x"] });
  assert.strictEqual(m.basis, "unavailable - route did not answer");
});

// ---------------------------------------- S144-T-1897 (inherited / junk rows)
test("S144-T-1897: an Object.prototype state name is never a known state", () => {
  for (const st of ["toString", "constructor", "__proto__", "hasOwnProperty"]) {
    const data = structuredClone(INGEST);
    data.rows[0].state = st;
    const r = ingestCardModel(data).rows[0];
    assert.strictEqual(r.state, "unknown", st);
    assert.strictEqual(r.word, "unknown", st);
  }
});

test("S144-T-1897: a junk row key, label or value never paints raw", () => {
  const data = structuredClone(INGEST);
  data.rows[0].label = { a: 1 };
  data.rows[1].value = { v: 2 };
  data.rows.push(JSON.parse('{"key": "__proto__", "label": "evil", "value": "x", "state": "ok"}'));
  data.rows.push({ key: "toString", value: "y", state: "ok" });
  const m = ingestCardModel(data);
  assert.strictEqual(m.rows[0].label, "Last game ingest");
  assert.strictEqual(m.rows[1].value, "-");
  assert.deepStrictEqual(m.rows.map((r) => r.key),
    ["last_receipt", "tally", "lag", "catchup", "retry_backlog"]);
  const h = installDom();
  renderIngestFreshness(data);
  assert.doesNotMatch(text(h["ingest-freshness-panel"]), /object Object|function/);
  // A non-string basis is not painted raw either.
  assert.strictEqual(ingestCardModel({ ...INGEST, basis: { b: 1 } }).basis, "no basis reported");
});

// ----------------------------------------------- S144-T-1898 (missing counts)
test("S144-T-1898: a missing count is said, never undefined / NaN", () => {
  const h = installDom();
  renderSeamMap({ ok: true, seams: SEAM.seams });
  const cap = h["seam-map-panel"].querySelector(".ops-cap").textContent;
  assert.doesNotMatch(cap, /undefined|NaN/);
  assert.match(cap, /not reported/);
  for (const half of [{ inert_count: 1 }, { wired_count: 1 }, { wired_count: 1, inert_count: "1" }]) {
    renderSeamMap({ ok: true, seams: SEAM.seams, ...half });
    const c = h["seam-map-panel"].querySelector(".ops-cap").textContent;
    assert.doesNotMatch(c, /undefined|NaN/, JSON.stringify(half));
    assert.match(c, /not reported/, JSON.stringify(half));
  }

  renderGatedQueue({ ok: true, total_open: 3, buckets: GATED.buckets });
  const g = text(h["gated-queue-panel"]);
  assert.doesNotMatch(g, /undefined|NaN/);
  assert.strictEqual(h["gated-queue-panel"].querySelector(".big").textContent, "3");

  for (const td of [true, "2", 1.5]) {
    renderGatedQueue({ ok: true, total_open: 3, total_done: td, buckets: [] });
    assert.match(text(h["gated-queue-panel"]), / of \? rows$/, String(td));
  }

  renderGatedQueue({ ok: true, total_open: Infinity, total_done: -1, buckets: [] });
  assert.doesNotMatch(text(h["gated-queue-panel"]), /Infinity|NaN|-1/);

  renderDriftStrip({ ok: true, pills: DRIFT.pills });
  const d = h["drift-strip-panel"].querySelector(".ops-cap").textContent;
  assert.doesNotMatch(d, /undefined|NaN/);
  assert.notStrictEqual(d, "all sources agree");
  renderDriftStrip({ ok: true, amber_count: "0", pills: DRIFT.pills });
  assert.notStrictEqual(h["drift-strip-panel"].querySelector(".ops-cap").textContent,
    "all sources agree");
});

// ---------------------------------------------- S144-T-1899 (single flight)
test("S144-T-1899: a second call while one is in flight shares it", async () => {
  installDom();
  let release;
  const gate = new Promise((r) => { release = r; });
  const calls = installFetch({
    ...OK_ROUTES,
    "/api/ops/seam-map": async () => { await gate; return res(SEAM); },
  });
  const a = renderOpsPanels();
  const b = renderOpsPanels();
  assert.strictEqual(a, b, "the in-flight run is shared");
  release();
  await within(a, 2000, "first run");
  assert.strictEqual(calls.length, 4, calls.join(","));
  // Once settled, the next call starts a fresh run.
  await within(renderOpsPanels(), 2000, "second run");
  assert.strictEqual(calls.length, 8);
});

test("S144-T-1899: renderOpsPanels never rejects, even with no document hosts", async () => {
  globalThis.document = { createElement: (t) => new FakeEl(t), getElementById: () => null };
  installFetch(OK_ROUTES);
  await within(renderOpsPanels(), 2000, "renderOpsPanels with no hosts");
});
