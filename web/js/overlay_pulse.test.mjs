// web/js/overlay_pulse.test.mjs
//
// Behaviour tests for the overlay change-pulse hook (S144-T true-audit).
// Run with `node --test web/js/overlay_pulse.test.mjs` (the pytest wrapper
// tests/test_overlay_pulse_node_suite.py runs it in the gated suite).
//
// No DOM emulator ships in this tree, so each test installs a small fake DOM:
// elements with classList / closest / matches / contains, a document with
// getElementById / querySelector, a recording MutationObserver stub whose
// callbacks the test fires by hand with real-shaped MutationRecords, a fake
// monotonic clock and a recording setTimeout. overlay_settings.js reads
// localStorage only at call time, so a Map-backed shim is installed too.

import test from "node:test";
import assert from "node:assert";

import { initOverlayPulse } from "./overlay_pulse.js";

const ELEMENT_NODE = 1;
const TEXT_NODE = 3;

// ---- fake DOM ---------------------------------------------------------------

function makeEl(id, classes = []) {
  const cls = new Set(classes);
  const el = {
    nodeType: ELEMENT_NODE,
    id,
    parentElement: null,
    children: [],
    dataset: {},
    offsetWidth: 10,
    classList: {
      add: (c) => cls.add(c),
      remove: (c) => cls.delete(c),
      contains: (c) => cls.has(c),
    },
    matches(sel) {
      return sel.split(",").some((s) => {
        s = s.trim();
        if (s.startsWith(".")) return cls.has(s.slice(1));
        if (s.startsWith("#")) return el.id === s.slice(1);
        return false;
      });
    },
    closest(sel) {
      let n = el;
      while (n) {
        if (n.matches(sel)) return n;
        n = n.parentElement;
      }
      return null;
    },
    contains(other) {
      let n = other;
      while (n) {
        if (n === el) return true;
        n = n.parentElement;
      }
      return false;
    },
    append(child) {
      child.parentElement = el;
      el.children.push(child);
      return child;
    },
  };
  return el;
}

function makeText(parent) {
  return { nodeType: TEXT_NODE, parentElement: parent };
}

function installDom({ shell = "overlay", armed = "1", settings = null } = {}) {
  const store = new Map();
  if (settings) store.set("rc_overlay_settings", JSON.stringify(settings));
  globalThis.localStorage = {
    getItem: (k) => (store.has(k) ? store.get(k) : null),
    setItem: (k, v) => store.set(k, String(v)),
    removeItem: (k) => store.delete(k),
  };

  const body = makeEl("body");
  body.dataset.shell = shell;
  const rightNow = body.append(makeEl("right-now"));
  if (armed !== null) rightNow.dataset.s0Pulse = armed;
  const paneCall = body.append(makeEl("", ["am-pane", "am-pane-call"]));
  const callBody = paneCall.append(makeEl("am-call-body", ["am-pane-body"]));
  const paneBuild = body.append(makeEl("", ["am-pane", "am-pane-build"]));
  const buildBody = paneBuild.append(makeEl("am-build-body", ["am-pane-body"]));
  const lead = rightNow.append(makeEl("rn-lead"));
  const choices = rightNow.append(makeEl("rn-choices"));
  const callouts = rightNow.append(makeEl("rn-callouts"));
  const all = [body, rightNow, paneCall, callBody, paneBuild, buildBody, lead, choices, callouts];

  globalThis.document = {
    body,
    getElementById: (id) => all.find((e) => e.id === id) || null,
    querySelector: (sel) => all.find((e) => e.matches(sel)) || null,
  };

  const observers = [];
  globalThis.MutationObserver = class {
    constructor(cb) {
      this.cb = cb;
      this.target = null;
      this.opts = null;
      observers.push(this);
    }
    observe(target, opts) {
      this.target = target;
      this.opts = opts;
    }
    disconnect() {}
  };

  const clock = { t: 1000 };
  Object.defineProperty(globalThis, "performance", {
    value: { now: () => clock.t },
    configurable: true,
    writable: true,
  });
  const timers = [];
  globalThis.setTimeout = (fn, ms) => {
    timers.push({ fn, ms });
    return timers.length;
  };
  globalThis.clearTimeout = () => {};

  return {
    body, rightNow, paneCall, callBody, paneBuild, buildBody, lead, choices, callouts,
    observers, clock, timers, store,
  };
}

function obsFor(dom, mount) {
  const o = dom.observers.filter((x) => x.target === mount);
  assert.strictEqual(o.length, 1, `expected exactly one observer on #${mount.id}, got ${o.length}`);
  return o[0];
}

// A real-shaped childList record: a renderer innerHTML swap adds and removes
// ordinary content nodes.
function contentRecord(target) {
  return {
    type: "childList",
    target,
    addedNodes: [makeEl("", ["row"])],
    removedNodes: [],
  };
}

// ---- characterization -------------------------------------------------------

test("not the overlay shell: wires nothing and returns 0", () => {
  const dom = installDom({ shell: "dashboard" });
  assert.strictEqual(initOverlayPulse(), 0);
  assert.strictEqual(dom.observers.length, 0);
});

test("overlay shell: wires all five mounts on childList + characterData only", () => {
  const dom = installDom();
  assert.strictEqual(initOverlayPulse(), 5);
  assert.strictEqual(dom.observers.length, 5);
  for (const o of dom.observers) {
    assert.deepStrictEqual(o.opts, { childList: true, subtree: true, characterData: true });
    assert.ok(!("attributes" in o.opts), "attribute observation would feed back on the pulse class");
  }
});

test("armed content change glows the pane container and schedules the drop", () => {
  const dom = installDom();
  initOverlayPulse();
  obsFor(dom, dom.callBody).cb([contentRecord(dom.callBody)]);
  assert.ok(dom.paneCall.classList.contains("ov-pulse"));
  assert.ok(!dom.callBody.classList.contains("ov-pulse"));
  assert.strictEqual(dom.timers.length, 1);
  assert.strictEqual(dom.timers[0].ms, 1200);
  dom.timers[0].fn();
  assert.ok(!dom.paneCall.classList.contains("ov-pulse"));
});

test("rn-* mounts glow themselves", () => {
  const dom = installDom();
  initOverlayPulse();
  obsFor(dom, dom.lead).cb([contentRecord(dom.lead)]);
  assert.ok(dom.lead.classList.contains("ov-pulse"));
});

test("unarmed S0 stamp suppresses the glow", () => {
  const dom = installDom({ armed: "0" });
  initOverlayPulse();
  obsFor(dom, dom.callBody).cb([contentRecord(dom.callBody)]);
  assert.ok(!dom.paneCall.classList.contains("ov-pulse"));
});

test("a missing S0 stamp reads as do-not-pulse", () => {
  const dom = installDom({ armed: null });
  initOverlayPulse();
  obsFor(dom, dom.callBody).cb([contentRecord(dom.callBody)]);
  assert.ok(!dom.paneCall.classList.contains("ov-pulse"));
});

test("pulseNotify=false mutes the glow", () => {
  const dom = installDom({ settings: { pulseNotify: false } });
  initOverlayPulse();
  obsFor(dom, dom.callBody).cb([contentRecord(dom.callBody)]);
  assert.ok(!dom.paneCall.classList.contains("ov-pulse"));
});

test("a burst inside the throttle window pulses once; after it, again", () => {
  const dom = installDom();
  initOverlayPulse();
  const o = obsFor(dom, dom.callBody);
  o.cb([contentRecord(dom.callBody)]);
  dom.paneCall.classList.remove("ov-pulse");
  dom.clock.t += 1000;
  o.cb([contentRecord(dom.callBody)]);
  assert.ok(!dom.paneCall.classList.contains("ov-pulse"), "second pulse inside 1500 ms");
  dom.clock.t += 600;
  o.cb([contentRecord(dom.callBody)]);
  assert.ok(dom.paneCall.classList.contains("ov-pulse"), "pulse after the window");
});

test("the first change right after page load is not throttled", () => {
  const dom = installDom();
  dom.clock.t = 5; // performance.now() starts near 0 at navigation
  initOverlayPulse();
  obsFor(dom, dom.callBody).cb([contentRecord(dom.callBody)]);
  assert.ok(dom.paneCall.classList.contains("ov-pulse"));
});

// ---- F1: layout chrome is not content ----------------------------------------
// overlay_layout.js re-appends its .ovx-handle (and the .ovx-hotkey-hint) INTO
// #rn-lead / #rn-choices / #rn-callouts 150 ms after every renderer rebuild
// drops them, and rewrites the hint text on a binding change. Those are the
// layout's own chrome, not rendered content, and must never glow a panel.

function handleRecord(mount) {
  return {
    type: "childList",
    target: mount,
    addedNodes: [makeEl("", ["ovx-handle"])],
    removedNodes: [],
  };
}

test("F1: a re-attached drag handle alone does not pulse", () => {
  const dom = installDom();
  initOverlayPulse();
  obsFor(dom, dom.lead).cb([handleRecord(dom.lead)]);
  assert.ok(!dom.lead.classList.contains("ov-pulse"));
});

test("F1: handle + hotkey hint re-attach alone does not pulse", () => {
  const dom = installDom();
  initOverlayPulse();
  obsFor(dom, dom.choices).cb([
    handleRecord(dom.choices),
    { type: "childList", target: dom.choices, addedNodes: [makeEl("", ["ovx-hotkey-hint"])], removedNodes: [] },
  ]);
  assert.ok(!dom.choices.classList.contains("ov-pulse"));
});

test("F1: a hotkey-hint text rewrite does not pulse", () => {
  const dom = installDom();
  initOverlayPulse();
  const hint = dom.choices.append(makeEl("", ["ovx-hotkey-hint"]));
  const txt = makeText(hint);
  obsFor(dom, dom.choices).cb([
    { type: "childList", target: hint, addedNodes: [txt], removedNodes: [makeText(hint)] },
    { type: "characterData", target: txt, addedNodes: [], removedNodes: [] },
  ]);
  assert.ok(!dom.choices.classList.contains("ov-pulse"));
});

test("F1: chrome-only records do not consume the throttle slot", () => {
  const dom = installDom();
  initOverlayPulse();
  const o = obsFor(dom, dom.callouts);
  o.cb([handleRecord(dom.callouts)]);
  dom.callouts.classList.remove("ov-pulse");
  dom.clock.t += 10;
  o.cb([contentRecord(dom.callouts)]);
  assert.ok(dom.callouts.classList.contains("ov-pulse"));
});

test("F1: a renderer rebuild that drops the handle still pulses", () => {
  const dom = installDom();
  initOverlayPulse();
  obsFor(dom, dom.lead).cb([
    {
      type: "childList",
      target: dom.lead,
      addedNodes: [makeEl("", ["rn-lead-pill"])],
      removedNodes: [makeEl("", ["rn-lead-pill"]), makeEl("", ["ovx-handle"])],
    },
  ]);
  assert.ok(dom.lead.classList.contains("ov-pulse"));
});

test("F1: a content record batched with a chrome record still pulses", () => {
  const dom = installDom();
  initOverlayPulse();
  obsFor(dom, dom.lead).cb([handleRecord(dom.lead), contentRecord(dom.lead)]);
  assert.ok(dom.lead.classList.contains("ov-pulse"));
});

test("F1: a text edit in ordinary content still pulses", () => {
  const dom = installDom();
  initOverlayPulse();
  const row = dom.callBody.append(makeEl("", ["row"]));
  obsFor(dom, dom.callBody).cb([
    { type: "characterData", target: makeText(row), addedNodes: [], removedNodes: [] },
  ]);
  assert.ok(dom.paneCall.classList.contains("ov-pulse"));
});

// ---- F2: the throttle runs on a monotonic clock --------------------------------
// A wall-clock (Date.now) throttle silences every pulse for as long as the
// system clock was stepped back (NTP correction, manual change).

test("F2: a wall-clock step back does not silence the next pulse", () => {
  const dom = installDom();
  initOverlayPulse();
  const realNow = Date.now;
  let wall = 1_800_000_000_000;
  Date.now = () => wall;
  try {
    const o = obsFor(dom, dom.callBody);
    o.cb([contentRecord(dom.callBody)]);
    dom.paneCall.classList.remove("ov-pulse");
    wall -= 3_600_000; // clock stepped back one hour
    dom.clock.t += 2000; // real elapsed time moved forward
    o.cb([contentRecord(dom.callBody)]);
    assert.ok(dom.paneCall.classList.contains("ov-pulse"));
  } finally {
    Date.now = realNow;
  }
});

test("F2: with no performance clock, a backward step still does not silence", () => {
  const dom = installDom();
  Object.defineProperty(globalThis, "performance", { value: undefined, configurable: true, writable: true });
  initOverlayPulse();
  const realNow = Date.now;
  let wall = 1_800_000_000_000;
  Date.now = () => wall;
  try {
    const o = obsFor(dom, dom.callBody);
    o.cb([contentRecord(dom.callBody)]);
    dom.paneCall.classList.remove("ov-pulse");
    wall -= 3_600_000;
    o.cb([contentRecord(dom.callBody)]);
    assert.ok(dom.paneCall.classList.contains("ov-pulse"));
  } finally {
    Date.now = realNow;
  }
});

// ---- F3: init is idempotent ------------------------------------------------------

test("F3: a second init does not wire duplicate observers", () => {
  const dom = installDom();
  assert.strictEqual(initOverlayPulse(), 5);
  assert.strictEqual(initOverlayPulse(), 5);
  assert.strictEqual(dom.observers.length, 5);
});

// ---- F4: never glow an element the mount is not inside -------------------------

test("F4: a mount outside its container glows itself, not a foreign pane", () => {
  const dom = installDom();
  // Markup drift: the call body is no longer inside .am-pane-call.
  dom.paneCall.children.length = 0;
  dom.callBody.parentElement = dom.body;
  initOverlayPulse();
  obsFor(dom, dom.callBody).cb([contentRecord(dom.callBody)]);
  assert.ok(!dom.paneCall.classList.contains("ov-pulse"), "glowed a pane the mount is not in");
  assert.ok(dom.callBody.classList.contains("ov-pulse"));
});

// ---- F5: fail-soft without MutationObserver -------------------------------------

test("F5: no MutationObserver: returns 0 and never throws", () => {
  installDom();
  delete globalThis.MutationObserver;
  assert.strictEqual(initOverlayPulse(), 0);
});

test("no document body: returns 0", () => {
  installDom();
  globalThis.document = { body: null };
  assert.strictEqual(initOverlayPulse(), 0);
});
