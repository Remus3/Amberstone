// web/js/panels/callouts.test.mjs
//
// RIGHT NOW lead pill (#rn-lead) + objective/spike callout rows
// (#rn-callouts) - payload shape checks and the repaint gate. Run with
// `node --test`; the gated suite runs it through
// tests/test_web_panels_node_suite.py.
//
// Why it matters: main.js calls renderLead then renderCallouts in the middle
// of its state handler (before item build, augment reco, minimap and the
// Active Match render) and again in the 2s /api/state poller (before
// renderCoachChoices). A throw out of either renderer aborts everything after
// it on that tick, so a junk field must degrade to "not shown", never throw.
//
// Every test imports a FRESH module instance (a distinct ?t= query) so the
// module-level signatures never leak between tests.

import test from "node:test";
import assert from "node:assert";

let _n = 0;
async function fresh() {
  _n += 1;
  return import(`./callouts.js?t=${_n}`);
}

function mkEl(initial = "") {
  const el = { hidden: true, writes: 0, _cls: new Set(initial.split(" ").filter(Boolean)) };
  let html = "";
  Object.defineProperty(el, "innerHTML", {
    configurable: true,
    get: () => html,
    set: (v) => { html = String(v); el.writes += 1; },
  });
  el.classList = {
    add: (...c) => c.forEach((x) => el._cls.add(x)),
    remove: (...c) => c.forEach((x) => el._cls.delete(x)),
    contains: (x) => el._cls.has(x),
  };
  return el;
}

function fakeDom() {
  const lead = mkEl("ovx-widget");
  const co = mkEl("ovx-widget");
  const saved = globalThis.document;
  globalThis.document = {
    getElementById: (id) => (id === "rn-lead" ? lead : id === "rn-callouts" ? co : null),
  };
  return { lead, co, restore: () => { globalThis.document = saved; } };
}

const GOOD_LEAD = { state: "ahead", magnitude: "clear", line: "Clear lead: pressure them." };
const GOOD_ROW = { tag: "baron", kind: "objective", line: "Baron up", eta_s: 90 };

function rows(html) {
  return (html.match(/rc-co-row/g) || []).length;
}

// --- characterization (behaviour that must survive the rewrite) -----------

test("a good lead paints line, tag and state class; a good row paints line and ETA", async () => {
  const m = await fresh();
  const d = fakeDom();
  try {
    m.renderLead({ lead_projection: GOOD_LEAD });
    m.renderCallouts({ callouts: [GOOD_ROW] });
    assert.match(d.lead.innerHTML, /Clear lead: pressure them\./);
    assert.match(d.lead.innerHTML, /ahead - clear/);
    assert.strictEqual(d.lead.hidden, false);
    assert.ok(d.lead._cls.has("rc-lead") && d.lead._cls.has("rc-lead-ahead"));
    assert.ok(d.lead._cls.has("ovx-widget"), "foreign overlay class dropped");
    assert.match(d.co.innerHTML, /Baron up/);
    assert.match(d.co.innerHTML, />1:30</);
    assert.strictEqual(d.co.hidden, false);
  } finally { d.restore(); }
});

test("ETA formatting: <=0 is NOW, 90 is 1:30, 605 is 10:05, null has no chip", async () => {
  const m = await fresh();
  const f = m._internals._fmtEta;
  assert.strictEqual(f(0), "NOW");
  assert.strictEqual(f(-12.5), "NOW");
  assert.strictEqual(f(90), "1:30");
  assert.strictEqual(f(605), "10:05");
  assert.strictEqual(f(89.6), "1:30");
  assert.strictEqual(f(null), "");
  assert.strictEqual(f(undefined), "");
  assert.strictEqual(f(Number.NaN), "");
  assert.strictEqual(f(Number.POSITIVE_INFINITY), "");
});

test("markup in a line is escaped, never injected", async () => {
  const m = await fresh();
  const d = fakeDom();
  try {
    m.renderCallouts({ callouts: [{ ...GOOD_ROW, line: "<img src=x onerror=1>", kind: "a\"b" }] });
    assert.ok(!d.co.innerHTML.includes("<img"), d.co.innerHTML);
    assert.match(d.co.innerHTML, /&lt;img src=x onerror=1&gt;/);
    assert.match(d.co.innerHTML, /data-kind="a&quot;b"/);
  } finally { d.restore(); }
});

test("a non-object state, a non-array callouts and an array lead clear without throwing", async () => {
  const m = await fresh();
  const d = fakeDom();
  try {
    m.renderLead({ lead_projection: GOOD_LEAD });
    m.renderCallouts({ callouts: [GOOD_ROW] });
    for (const s of [null, undefined, 5, "x", { lead_projection: [GOOD_LEAD], callouts: { 0: GOOD_ROW } }]) {
      assert.doesNotThrow(() => m.renderLead(s));
      assert.doesNotThrow(() => m.renderCallouts(s));
    }
    assert.strictEqual(d.lead.innerHTML, "");
    assert.strictEqual(d.lead.hidden, true);
    assert.ok(!d.lead._cls.has("rc-lead"));
    assert.strictEqual(d.co.innerHTML, "");
    assert.strictEqual(d.co.hidden, true);
  } finally { d.restore(); }
});

test("a steady identical payload never rewrites innerHTML", async () => {
  const m = await fresh();
  const d = fakeDom();
  try {
    for (let i = 0; i < 4; i += 1) {
      m.renderLead({ lead_projection: { ...GOOD_LEAD } });
      m.renderCallouts({ callouts: [{ ...GOOD_ROW }] });
    }
    assert.strictEqual(d.lead.writes, 1);
    assert.strictEqual(d.co.writes, 1);
  } finally { d.restore(); }
});

// --- findings ---------------------------------------------------------------

test("F1: a non-string lead line never throws and is not shown", async () => {
  const m = await fresh();
  const d = fakeDom();
  try {
    for (const line of [42, true, { a: 1 }, ["x"]]) {
      assert.doesNotThrow(() => m.renderLead({ lead_projection: { state: "ahead", line } }));
      assert.strictEqual(d.lead.innerHTML, "");
    }
  } finally { d.restore(); }
});

test("F2: a non-string lead state or magnitude never throws; the tag drops the junk", async () => {
  const m = await fresh();
  const d = fakeDom();
  try {
    assert.doesNotThrow(() => m.renderLead({ lead_projection: { state: 7, magnitude: "clear", line: "L1" } }));
    assert.match(d.lead.innerHTML, />even - clear</);
    assert.doesNotThrow(() => m.renderLead({ lead_projection: { state: "behind", magnitude: { x: 1 }, line: "L2" } }));
    assert.match(d.lead.innerHTML, />behind</);
    assert.ok(!d.lead.innerHTML.includes("object"), d.lead.innerHTML);
  } finally { d.restore(); }
});

test("F3: an unknown lead state reads the same neutral state its colour shows", async () => {
  const m = await fresh();
  const d = fakeDom();
  try {
    m.renderLead({ lead_projection: { state: "sideways", magnitude: "slight", line: "L" } });
    assert.ok(d.lead._cls.has("rc-lead-even"));
    assert.match(d.lead.innerHTML, />even - slight</);
    assert.ok(!d.lead.innerHTML.includes("sideways"), d.lead.innerHTML);
  } finally { d.restore(); }
});

test("F4: a blank or whitespace-only line is absent (lead and rows)", async () => {
  const m = await fresh();
  const d = fakeDom();
  try {
    m.renderLead({ lead_projection: { state: "ahead", line: "   " } });
    assert.strictEqual(d.lead.innerHTML, "");
    m.renderCallouts({ callouts: [{ ...GOOD_ROW, line: "  \t" }] });
    assert.strictEqual(d.co.innerHTML, "");
  } finally { d.restore(); }
});

test("F5: a null or non-object callout row never throws and is skipped", async () => {
  const m = await fresh();
  const d = fakeDom();
  try {
    assert.doesNotThrow(() => m.renderCallouts({ callouts: [null, 3, "x", GOOD_ROW] }));
    assert.strictEqual(rows(d.co.innerHTML), 1);
    assert.match(d.co.innerHTML, /Baron up/);
  } finally { d.restore(); }
});

test("F6: a non-string row line or kind never throws; a junk line skips the row", async () => {
  const m = await fresh();
  const d = fakeDom();
  try {
    assert.doesNotThrow(() => m.renderCallouts({ callouts: [
      { ...GOOD_ROW, line: 12 },
      { ...GOOD_ROW, line: "Drake soon", kind: 5 },
    ] }));
    assert.strictEqual(rows(d.co.innerHTML), 1);
    assert.match(d.co.innerHTML, /Drake soon/);
    assert.match(d.co.innerHTML, /data-kind=""/);
  } finally { d.restore(); }
});

test("F7: the 3-row cap counts SHOWN rows, so leading junk never hides real ones", async () => {
  const m = await fresh();
  const d = fakeDom();
  try {
    m.renderCallouts({ callouts: [null, { line: "" }, { line: 9 },
      { ...GOOD_ROW, line: "r1" }, { ...GOOD_ROW, line: "r2" },
      { ...GOOD_ROW, line: "r3" }, { ...GOOD_ROW, line: "r4" }] });
    assert.strictEqual(rows(d.co.innerHTML), 3);
    assert.match(d.co.innerHTML, /r1[\s\S]*r2[\s\S]*r3/);
    assert.ok(!d.co.innerHTML.includes("r4"));
  } finally { d.restore(); }
});

test("F8: a populated list that turns all-junk clears and hides the mount", async () => {
  const m = await fresh();
  const d = fakeDom();
  try {
    m.renderCallouts({ callouts: [GOOD_ROW] });
    assert.strictEqual(d.co.hidden, false);
    m.renderCallouts({ callouts: [null, { line: 3 }] });
    assert.strictEqual(d.co.innerHTML, "");
    assert.strictEqual(d.co.hidden, true);
  } finally { d.restore(); }
});

test("F9: a junk ETA (bool, string, array, object) shows no chip instead of NOW or 0:01", async () => {
  const m = await fresh();
  const f = m._internals._fmtEta;
  for (const v of [true, false, "", " ", "90", [], [5], {}]) {
    assert.strictEqual(f(v), "", `eta ${JSON.stringify(v)}`);
  }
});

test("F10: an ETA past 99:59 is junk and shows no chip", async () => {
  const m = await fresh();
  const f = m._internals._fmtEta;
  assert.strictEqual(f(5999), "99:59");
  assert.strictEqual(f(6000), "");
  assert.strictEqual(f(1e12), "");
});

test("F11: rows whose fields shift across a ':' still repaint (no signature collision)", async () => {
  const m = await fresh();
  const d = fakeDom();
  try {
    m.renderCallouts({ callouts: [{ kind: "a:b", line: "c", eta_s: 5 }] });
    m.renderCallouts({ callouts: [{ kind: "a", line: "b:c", eta_s: 5 }] });
    assert.match(d.co.innerHTML, /data-kind="a"/);
    assert.match(d.co.innerHTML, />b:c</);
    m.renderLead({ lead_projection: { state: "ahead", magnitude: "x:y", line: "z" } });
    m.renderLead({ lead_projection: { state: "ahead", magnitude: "x", line: "y:z" } });
    assert.match(d.lead.innerHTML, />y:z</);
    assert.match(d.lead.innerHTML, />ahead - x</);
  } finally { d.restore(); }
});

test("F12: a tag-only change (tag is never shown) does not rewrite the rows", async () => {
  const m = await fresh();
  const d = fakeDom();
  try {
    m.renderCallouts({ callouts: [{ ...GOOD_ROW, tag: "baron" }] });
    m.renderCallouts({ callouts: [{ ...GOOD_ROW, tag: "baron2" }] });
    assert.strictEqual(d.co.writes, 1);
  } finally { d.restore(); }
});

test("F14: a paint that throws records no signature, so the next tick repaints", async () => {
  const m = await fresh();
  const d = fakeDom();
  try {
    for (const [el, run] of [[d.lead, () => m.renderLead({ lead_projection: GOOD_LEAD })],
      [d.co, () => m.renderCallouts({ callouts: [GOOD_ROW] })]]) {
      let html = "";
      let armed = true;
      Object.defineProperty(el, "innerHTML", {
        configurable: true,
        get: () => html,
        set: (v) => {
          if (armed) { armed = false; throw new Error("dom write failed"); }
          html = String(v);
        },
      });
      assert.throws(run, /dom write failed/);
      run();
      assert.ok(html.length > 0, "the second tick was swallowed by a stale signature");
    }
  } finally { d.restore(); }
});

test("F13: a mount that is absent on a tick does not swallow the paint on the next", async () => {
  const m = await fresh();
  const d = fakeDom();
  const savedGet = globalThis.document.getElementById;
  try {
    globalThis.document.getElementById = () => null;
    m.renderLead({ lead_projection: GOOD_LEAD });
    m.renderCallouts({ callouts: [GOOD_ROW] });
    globalThis.document.getElementById = savedGet;
    m.renderLead({ lead_projection: GOOD_LEAD });
    m.renderCallouts({ callouts: [GOOD_ROW] });
    assert.match(d.lead.innerHTML, /Clear lead/);
    assert.match(d.co.innerHTML, /Baron up/);
  } finally { d.restore(); }
});
