// web/js/lib/overlay_idle.test.mjs
//
// Driver-level tests for initOverlayIdle (RC2 4.2 overlay idle recede), run
// with `node --test`. tests/test_overlay_idle_rc2.py pins the pure isIdle /
// planIdle / applyIdleAttr decisions; these pin the GLUE the live overlay runs,
// against a hand-rolled DOM + MutationObserver stub (no jsdom on CI):
//
//   S144-T-1901  a renderer that rebuilds a mount with the SAME text (the
//                #am-call-body live render clears + re-appends every state
//                tick) is not "something happening", so it must not hold the
//                HUD awake forever; a real text change still wakes it.
//   S144-T-1902  the layout's own chrome (.ovx-handle / .ovx-hotkey-hint)
//                re-appended into a mount is not coach content.
//   S144-T-1903  the overlay window spans the whole display with mouse moves
//                forwarded, so a move over the GAME (not over a widget) must
//                not wake the HUD; a move over an .ovx-widget still does.
//   S144-T-1904  the quiet window is timed on a monotonic clock, and a clock
//                that steps back restarts the window instead of freezing it.
//   S144-T-1905  a second init never wires a second interval / observer set,
//                stop() releases everything, and init clears a stale attr.

import test from "node:test";
import assert from "node:assert";

import {
  IDLE_ATTR, IDLE_MOUNT_IDS, initOverlayIdle, contentSig, isHudPointerEvent,
} from "./overlay_idle.js";

const ELEMENT = 1;
const TEXT = 3;

function textNode(data, parent) {
  return { nodeType: TEXT, data, parentElement: parent || null };
}

function el(cls, kids) {
  const node = {
    nodeType: ELEMENT,
    className: cls || "",
    childNodes: [],
    parentElement: null,
    matches(sel) {
      return sel.split(",").map((s) => s.trim()).some(
        (s) => s.startsWith(".") && this.className.split(/\s+/).includes(s.slice(1)));
    },
    closest(sel) {
      let n = this;
      while (n) {
        if (n.nodeType === ELEMENT && n.matches(sel)) return n;
        n = n.parentElement;
      }
      return null;
    },
    contains(other) {
      let n = other;
      while (n) {
        if (n === this) return true;
        n = n.parentElement;
      }
      return false;
    },
    append(...children) {
      for (const c of children) {
        c.parentElement = this;
        this.childNodes.push(c);
      }
    },
    setText(s) {
      this.childNodes = [];
      this.append(textNode(s, this));
    },
  };
  if (kids) node.append(...kids);
  return node;
}

// Body + document stub with an attribute map and listener registry.
function mkDoc(mountIds) {
  const body = el("body");
  body.dataset = { shell: "overlay" };
  body._a = {};
  body.setAttribute = (k, v) => { body._a[k] = String(v); };
  body.removeAttribute = (k) => { delete body._a[k]; };
  body.getAttribute = (k) => (k in body._a ? body._a[k] : null);
  const mounts = {};
  for (const id of mountIds) {
    mounts[id] = el("mount");
    body.append(mounts[id]);
  }
  const listeners = [];
  const doc = {
    body,
    mounts,
    listeners,
    getElementById: (id) => mounts[id] || null,
    addEventListener: (type, fn, cap) => listeners.push({ type, fn, cap }),
    removeEventListener: (type, fn, cap) => {
      const i = listeners.findIndex((l) => l.type === type && l.fn === fn && l.cap === cap);
      if (i >= 0) listeners.splice(i, 1);
    },
    fire(type, target) {
      for (const l of listeners.slice()) if (l.type === type) l.fn({ type, target });
    },
  };
  return doc;
}

// MutationObserver stub: the test fires records by hand.
const observers = [];
class FakeMO {
  constructor(cb) { this.cb = cb; this.target = null; this.live = false; observers.push(this); }
  observe(target) { this.target = target; this.live = true; }
  disconnect() { this.live = false; }
}
globalThis.MutationObserver = FakeMO;

function fireMutation(mount, records) {
  for (const o of observers) {
    if (o.live && o.target === mount) o.cb(records || [{ type: "childList", target: mount, addedNodes: [], removedNodes: [] }]);
  }
}

function mkWin() {
  const timers = [];
  return {
    timers,
    setInterval(fn, ms) { timers.push({ fn, ms, live: true }); return timers.length; },
    clearInterval(id) { if (timers[id - 1]) timers[id - 1].live = false; },
  };
}

function setup(extra) {
  observers.length = 0;
  const doc = mkDoc(IDLE_MOUNT_IDS);
  const win = mkWin();
  const clock = { t: 100000 };
  const h = initOverlayIdle({ doc, win, now: () => clock.t, delayMs: 8000, ...(extra || {}) });
  return { doc, win, clock, h };
}

const isIdleNow = (doc) => doc.body.getAttribute(IDLE_ATTR) === "1";

// ---- S144-T-1901: identical re-render is not activity ----------------------

test("contentSig is the mount text", () => {
  const m = el("mount", [el("line", [textNode("RIGHT NOW")]), textNode(" push")]);
  for (const c of m.childNodes) if (c.nodeType === ELEMENT) for (const k of c.childNodes) k.parentElement = c;
  assert.strictEqual(contentSig(m), "RIGHT NOW push");
  assert.strictEqual(contentSig(null), "");
});

test("a same-text rebuild every tick does not hold the HUD awake", () => {
  const { doc, clock, h } = setup();
  const call = doc.mounts["am-call-body"];
  call.setText("ACTION farm wave");
  fireMutation(call); // first paint: real change
  for (let i = 0; i < 12; i += 1) {
    clock.t += 1000;
    call.setText("ACTION farm wave"); // the per-tick clear + re-append
    fireMutation(call);
    h.tick();
  }
  assert.ok(isIdleNow(doc), "12 s of identical re-renders must recede the HUD");
  h.stop();
});

test("a real text change wakes the receded HUD", () => {
  const { doc, clock, h } = setup();
  const call = doc.mounts["am-call-body"];
  clock.t += 9000;
  h.tick();
  assert.ok(isIdleNow(doc));
  call.setText("ACTION group mid");
  fireMutation(call);
  assert.ok(!isIdleNow(doc), "a new coach call must snap the HUD back");
  h.stop();
});

function img(alt) {
  const node = el("");
  node.tagName = "IMG";
  node.alt = alt;
  return node;
}

test("an icon-only build swap wakes the HUD; the same icons repainted do not", () => {
  const { doc, clock, h } = setup();
  const build = doc.mounts["am-build-body"];
  build.append(img("Infinity Edge"), img("Bloodthirster"));
  fireMutation(build);
  clock.t += 9000;
  h.tick();
  assert.ok(isIdleNow(doc));
  build.childNodes = [];
  build.append(img("Infinity Edge"), img("Bloodthirster")); // same build repainted
  fireMutation(build);
  assert.ok(isIdleNow(doc), "the same icons repainted are not a build change");
  build.childNodes = [];
  build.append(img("Infinity Edge"), img("Guardian Angel")); // a real rebuild
  fireMutation(build);
  assert.ok(!isIdleNow(doc), "a DS build swap of icon-only rows must wake the HUD");
  assert.notStrictEqual(contentSig(build), "");
  h.stop();
});

test("an unknown record batch on a changed mount still counts (fail open)", () => {
  const { doc, clock, h } = setup();
  const lead = doc.mounts["rn-lead"];
  clock.t += 9000;
  h.tick();
  lead.setText("Lead +1.2k");
  fireMutation(lead, undefined);
  assert.ok(!isIdleNow(doc));
  h.stop();
});

// ---- S144-T-1902: layout chrome is not content -----------------------------

test("a re-appended drag handle / hotkey hint does not wake the HUD", () => {
  const { doc, clock, h } = setup();
  const lead = doc.mounts["rn-lead"];
  lead.setText("Lead +1.2k");
  fireMutation(lead);
  clock.t += 9000;
  h.tick();
  assert.ok(isIdleNow(doc));
  const handle = el("ovx-handle", [textNode("::")]);
  const hint = el("ovx-hotkey-hint", [textNode("Alt+Shift+A")]);
  for (const c of [handle, hint]) c.childNodes[0].parentElement = c;
  lead.append(handle, hint);
  fireMutation(lead, [{ type: "childList", target: lead, addedNodes: [handle, hint], removedNodes: [] }]);
  assert.ok(isIdleNow(doc), "chrome-only mutation must not count as coach content");
  assert.strictEqual(contentSig(lead), "Lead +1.2k");
  h.stop();
});

// ---- S144-T-1903: only pointer activity over the HUD wakes it ---------------

test("isHudPointerEvent: widget descendants yes, bare page / junk no", () => {
  const widget = el("ovx-widget");
  const inner = el("line");
  widget.append(inner);
  assert.strictEqual(isHudPointerEvent({ target: inner }), true);
  assert.strictEqual(isHudPointerEvent({ target: widget }), true);
  assert.strictEqual(isHudPointerEvent({ target: el("body") }), false);
  assert.strictEqual(isHudPointerEvent({ target: null }), false);
  assert.strictEqual(isHudPointerEvent(null), false);
  assert.strictEqual(isHudPointerEvent({ target: { nodeType: TEXT } }), false);
});

test("a forwarded mouse move over the game does not wake the HUD", () => {
  const { doc, clock, h } = setup();
  clock.t += 9000;
  h.tick();
  assert.ok(isIdleNow(doc));
  doc.fire("pointermove", doc.body);
  assert.ok(isIdleNow(doc), "moving the cursor over the game is not HUD activity");
  const widget = el("ovx-widget");
  const inner = el("line");
  widget.append(inner);
  doc.fire("pointermove", inner);
  assert.ok(!isIdleNow(doc), "hovering a widget snaps it back");
  h.stop();
});

test("a pointerdown anywhere in the (interactive) overlay still wakes it", () => {
  const { doc, clock, h } = setup();
  clock.t += 9000;
  h.tick();
  doc.fire("pointerdown", doc.body);
  assert.ok(!isIdleNow(doc));
  h.stop();
});

// ---- S144-U-934: a key press in the (focused, ACTIVE) overlay wakes it ------
// The overlay window takes keyboard focus only on the operator's explicit
// ACTIVE intent (rc-shell effectiveFocusable), so a keydown reaching the page
// is overlay activity by definition, as a pointerdown is. Tab / Enter / arrows
// through the launcher menu used to leave the HUD receded mid-interaction.

test("a keydown in the (focused) overlay wakes it", () => {
  const { doc, clock, h } = setup();
  clock.t += 9000;
  h.tick();
  assert.ok(isIdleNow(doc));
  doc.fire("keydown", doc.body);
  assert.ok(!isIdleNow(doc), "a key press is overlay activity");
  // and it restarts the quiet window, not just the attribute
  clock.t += 7000;
  h.tick();
  assert.ok(!isIdleNow(doc), "the quiet window restarts at the key press");
  clock.t += 2000;
  h.tick();
  assert.ok(isIdleNow(doc));
  h.stop();
});

test("the keydown listener is capture-phase and stop() removes it", () => {
  const { doc, h } = setup();
  const kd = doc.listeners.filter((l) => l.type === "keydown");
  assert.strictEqual(kd.length, 1, "exactly one keydown listener");
  assert.strictEqual(kd[0].cap, true, "capture phase: a target handler cannot swallow it");
  h.stop();
  assert.strictEqual(doc.listeners.filter((l) => l.type === "keydown").length, 0);
});

// ---- S144-T-1904: monotonic clock + step-back ------------------------------

test("default clock is monotonic: a wall-clock step does not change the decision", () => {
  observers.length = 0;
  const realDate = Date.now;
  const realPerf = globalThis.performance;
  let mono = 5000;
  Object.defineProperty(globalThis, "performance", {
    value: { now: () => mono }, configurable: true, writable: true,
  });
  let wall = 1e12;
  Date.now = () => wall;
  try {
    const doc = mkDoc(IDLE_MOUNT_IDS);
    const h = initOverlayIdle({ doc, win: mkWin(), delayMs: 8000 });
    wall -= 3600 * 1000; // wall clock steps back an hour
    mono += 9000;
    h.tick();
    assert.ok(isIdleNow(doc), "9 s of monotonic quiet recedes whatever the wall clock did");
    h.stop();
  } finally {
    Date.now = realDate;
    Object.defineProperty(globalThis, "performance", {
      value: realPerf, configurable: true, writable: true,
    });
  }
});

test("a clock that steps back restarts the quiet window instead of freezing it", () => {
  const { doc, clock, h } = setup();
  clock.t -= 3600 * 1000; // an hour back
  h.tick();
  assert.ok(!isIdleNow(doc));
  clock.t += 9000;
  h.tick();
  assert.ok(isIdleNow(doc), "must recede 8 s after the step, not an hour later");
  h.stop();
});

// ---- S144-T-1905: idempotent init, teardown, stale attr --------------------

test("a second init returns the same handle and wires nothing new", () => {
  const { doc, win, h } = setup();
  const nObs = observers.length;
  const nListeners = doc.listeners.length;
  const h2 = initOverlayIdle({ doc, win, now: () => 0 });
  assert.strictEqual(h2, h);
  assert.strictEqual(win.timers.length, 1);
  assert.strictEqual(observers.length, nObs);
  assert.strictEqual(doc.listeners.length, nListeners);
  h.stop();
});

test("stop() disconnects observers, removes listeners, clears timer and attr", () => {
  const { doc, win, clock, h } = setup();
  assert.strictEqual(h.wired, IDLE_MOUNT_IDS.length);
  clock.t += 9000;
  h.tick();
  assert.ok(isIdleNow(doc));
  h.stop();
  assert.ok(!isIdleNow(doc));
  assert.ok(observers.every((o) => !o.live));
  assert.strictEqual(doc.listeners.length, 0);
  assert.ok(win.timers.every((t) => !t.live));
  // after stop a fresh init wires again
  const h2 = initOverlayIdle({ doc, win, now: () => 0 });
  assert.notStrictEqual(h2, h);
  h2.stop();
});

test("init clears a stale idle attribute left by an earlier page state", () => {
  observers.length = 0;
  const doc = mkDoc(IDLE_MOUNT_IDS);
  doc.body.setAttribute(IDLE_ATTR, "1");
  const h = initOverlayIdle({ doc, win: mkWin(), now: () => 0 });
  assert.ok(!isIdleNow(doc), "the HUD must start at full opacity");
  h.stop();
});

test("init outside the overlay shell is a no-op", () => {
  const doc = mkDoc(IDLE_MOUNT_IDS);
  doc.body.dataset.shell = "dashboard";
  assert.strictEqual(initOverlayIdle({ doc, win: mkWin() }), 0);
  assert.strictEqual(doc.listeners.length, 0);
});
