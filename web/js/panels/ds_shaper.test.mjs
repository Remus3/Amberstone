// web/js/panels/ds_shaper.test.mjs
//
// Interactive Item Shaper 3-knob strip (OQ14) - render + knob-clamp + reset +
// pure-query tests. Run with `node --test` (same runner + node:test/node:assert
// import style as active_match_capgap.test.mjs).
//
// renderShaperStrip builds real DOM (createElement / appendChild /
// querySelectorAll / click), so this file installs a MINIMAL globalThis.document
// shim + a fetch mock (jsdom is not a repo dependency). The shim implements
// exactly the surface ds_shaper.js touches: element props (className /
// textContent / type / dataset), setAttribute / getAttribute / hasAttribute,
// addEventListener('click'), appendChild / removeChild / replaceChildren /
// firstChild, click() dispatch, and a class-selector querySelectorAll.
// computeShaperQuery + resetShaper are pure and exercised directly.

import test from "node:test";
import assert from "node:assert";

// ----- minimal DOM shim ---------------------------------------------------
class FakeEl {
  constructor(tag) {
    this.tagName = String(tag || "div").toUpperCase();
    this.className = "";
    this.textContent = "";
    this.type = "";
    this.dataset = {};
    this.children = [];
    this._listeners = {};
    this._innerHTML = "";
    this._attrs = {};
  }
  setAttribute(name, value) {
    this._attrs[String(name)] = String(value);
  }
  getAttribute(name) {
    const k = String(name);
    return Object.prototype.hasOwnProperty.call(this._attrs, k) ? this._attrs[k] : null;
  }
  hasAttribute(name) {
    return Object.prototype.hasOwnProperty.call(this._attrs, String(name));
  }
  get firstChild() {
    return this.children.length ? this.children[0] : null;
  }
  set innerHTML(v) {
    this._innerHTML = String(v);
    this.children = [];
  }
  get innerHTML() {
    return this._innerHTML;
  }
  appendChild(child) {
    this.children.push(child);
    return child;
  }
  removeChild(child) {
    const i = this.children.indexOf(child);
    if (i >= 0) this.children.splice(i, 1);
    return child;
  }
  replaceChildren() {
    this.children = [];
  }
  addEventListener(type, fn) {
    (this._listeners[type] = this._listeners[type] || []).push(fn);
  }
  click() {
    const ev = { stopPropagation() {}, preventDefault() {} };
    (this._listeners.click || []).forEach((fn) => fn(ev));
  }
  // Depth-first collect elements whose className contains the requested class.
  querySelectorAll(sel) {
    const want = String(sel).replace(/^\./, "");
    const out = [];
    const walk = (node) => {
      node.children.forEach((c) => {
        const classes = String(c.className || "").split(/\s+/);
        if (classes.indexOf(want) >= 0) out.push(c);
        walk(c);
      });
    };
    walk(this);
    return out;
  }
}

function installDom() {
  globalThis.document = {
    createElement: (tag) => new FakeEl(tag),
  };
}

// Canned ok payload so _refresh (debounced fetch) never throws.
const OK_PAYLOAD = {
  ok: true,
  champion: "Jinx",
  archetype_source: "carry",
  knobs: { damage: 0, survivability: 0, utility: 0 },
  baseline: { damage: 0.65, survivability: 0.20, utility: 0.15 },
  shaped: { damage: 0.68, survivability: 0.19, utility: 0.13 },
  baseline_pct: { damage: 65, survivability: 20, utility: 15 },
  shaped_pct: { damage: 68, survivability: 19, utility: 13 },
  elapsed_ms: 3,
};

function installFetch() {
  globalThis.fetch = () =>
    Promise.resolve({
      ok: true,
      status: 200,
      json: () => Promise.resolve(OK_PAYLOAD),
      clone() { return this; },
    });
}

installDom();
installFetch();

// Import AFTER the shim is live (the module reads its helpers at load,
// none of which touches document at import time; the fetch mock is only used
// by the debounced _refresh, which the tests do not await).
const {
  renderShaperStrip,
  resetShaper,
  computeShaperQuery,
  shaperStepText,
  shaperFocusKey,
  restoreShaperFocus,
  _shaperState,
} = await import("./ds_shaper.js");

function newRow() {
  return new FakeEl("div");
}

test("computeShaperQuery: pure query string with URL-encoded champion", () => {
  assert.strictEqual(
    computeShaperQuery("Jinx", { damage: 1, survivability: -2, utility: 0 }),
    "champion=Jinx&damage=1&survivability=-2&utility=0",
  );
  // A champion needing encoding (space) is percent-encoded.
  assert.strictEqual(
    computeShaperQuery("Dr Mundo", { damage: 0, survivability: 0, utility: 0 }),
    "champion=Dr%20Mundo&damage=0&survivability=0&utility=0",
  );
});

test("renderShaperStrip builds exactly 3 axes, each 2 btns + 1 val", () => {
  resetShaper();
  const row = newRow();
  renderShaperStrip(row, "Jinx", "sr");
  const axes = row.querySelectorAll(".bm-shaper-axis");
  assert.strictEqual(axes.length, 3, "three axes");
  axes.forEach((ax) => {
    const btns = ax.querySelectorAll(".bm-shaper-btn");
    const vals = ax.querySelectorAll(".bm-shaper-val");
    assert.strictEqual(btns.length, 2, "two buttons per axis");
    assert.strictEqual(vals.length, 1, "one value per axis");
  });
  // Exactly one strip + one out area under the row.
  assert.strictEqual(row.querySelectorAll(".bm-shaper-strip").length, 1);
  assert.strictEqual(row.querySelectorAll(".bm-shaper-out").length, 1);
  // The strip is an overlay interactive zone (clickthrough_zones.js selector
  // [data-rc-zone]) - without it the +/- clicks pass through to the game.
  const strip = row.querySelectorAll(".bm-shaper-strip")[0];
  assert.strictEqual(strip.hasAttribute("data-rc-zone"), true, "strip is a click zone");
});

test("plus button increments and clamps at +2", () => {
  resetShaper();
  const row = newRow();
  renderShaperStrip(row, "Jinx", "sr");
  // First axis = damage. Buttons are [minus, plus] in DOM order.
  const dmgAxis = row.querySelectorAll(".bm-shaper-axis")[0];
  const btns = dmgAxis.querySelectorAll(".bm-shaper-btn");
  const plus = btns[1];
  const val = dmgAxis.querySelectorAll(".bm-shaper-val")[0];
  plus.click();
  assert.strictEqual(_shaperState().damage, 1);
  plus.click();
  assert.strictEqual(_shaperState().damage, 2);
  plus.click(); // clamp
  assert.strictEqual(_shaperState().damage, 2);
  assert.strictEqual(val.textContent, "2");
});

test("minus button decrements and clamps at -2", () => {
  resetShaper();
  const row = newRow();
  renderShaperStrip(row, "Jinx", "sr");
  const dmgAxis = row.querySelectorAll(".bm-shaper-axis")[0];
  const btns = dmgAxis.querySelectorAll(".bm-shaper-btn");
  const minus = btns[0];
  const val = dmgAxis.querySelectorAll(".bm-shaper-val")[0];
  minus.click();
  minus.click();
  minus.click(); // clamp at -2
  assert.strictEqual(_shaperState().damage, -2);
  assert.strictEqual(val.textContent, "-2");
});

test("resetShaper zeroes state; re-render shows 0s", () => {
  resetShaper();
  const row = newRow();
  renderShaperStrip(row, "Jinx", "sr");
  const dmgAxis = row.querySelectorAll(".bm-shaper-axis")[0];
  const plus = dmgAxis.querySelectorAll(".bm-shaper-btn")[1];
  plus.click();
  plus.click();
  assert.strictEqual(_shaperState().damage, 2);

  resetShaper();
  const st = _shaperState();
  assert.strictEqual(st.damage, 0);
  assert.strictEqual(st.survivability, 0);
  assert.strictEqual(st.utility, 0);
  assert.strictEqual(st.champion, null);

  // Re-render (champion changed from null-tracked back to Jinx -> stays 0).
  const row2 = newRow();
  renderShaperStrip(row2, "Jinx", "sr");
  row2.querySelectorAll(".bm-shaper-axis").forEach((ax) => {
    assert.strictEqual(ax.querySelectorAll(".bm-shaper-val")[0].textContent, "0");
  });
});

test("champion change snaps knobs back to zero", () => {
  resetShaper();
  const row = newRow();
  renderShaperStrip(row, "Jinx", "sr");
  const plus = row.querySelectorAll(".bm-shaper-axis")[0]
    .querySelectorAll(".bm-shaper-btn")[1];
  plus.click();
  plus.click();
  assert.strictEqual(_shaperState().damage, 2);

  // New champion (new match) -> reset to 0 without an explicit resetShaper.
  const row2 = newRow();
  renderShaperStrip(row2, "Caitlyn", "sr");
  assert.strictEqual(_shaperState().damage, 0);
  assert.strictEqual(_shaperState().champion, "Caitlyn");
});

test("each stepper names its direction and its spelled-out axis (S144-U-348)", () => {
  resetShaper();
  const row = newRow();
  renderShaperStrip(row, "Jinx", "sr");
  const btns = row.querySelectorAll(".bm-shaper-btn");
  assert.deepStrictEqual(
    btns.map((b) => b.getAttribute("aria-label")),
    [
      "Decrease damage", "Increase damage",
      "Decrease survivability", "Increase survivability",
      "Decrease utility", "Increase utility",
    ],
  );
  // The glyphs stay the visible text.
  assert.deepStrictEqual(btns.map((b) => b.textContent), ["-", "+", "-", "+", "-", "+"]);
});

test("shaperStepText: level, bound and stopped-press sentences (S144-U-358)", () => {
  assert.strictEqual(shaperStepText("damage", 0, 1), "Damage 1");
  assert.strictEqual(shaperStepText("damage", 1, 2), "Damage 2, maximum");
  assert.strictEqual(shaperStepText("damage", 2, 2), "Damage already at maximum, 2");
  assert.strictEqual(shaperStepText("utility", -1, -2), "Utility -2, minimum");
  assert.strictEqual(shaperStepText("utility", -2, -2), "Utility already at minimum, -2");
  assert.strictEqual(shaperStepText("survivability", 1, 0), "Survivability 0");
});

test("one status region per strip, empty at render, written per press (S144-U-358)", () => {
  resetShaper();
  const row = newRow();
  renderShaperStrip(row, "Jinx", "sr");
  const regions = row.querySelectorAll(".bm-shaper-status");
  assert.strictEqual(regions.length, 1, "one region for the strip");
  const st = regions[0];
  assert.strictEqual(st.getAttribute("role"), "status");
  assert.strictEqual(st.getAttribute("aria-live"), "polite");
  assert.strictEqual(st.getAttribute("aria-atomic"), "true");
  assert.strictEqual(st.textContent, "", "a render announces nothing");
  const axes = row.querySelectorAll(".bm-shaper-axis");
  axes[0].querySelectorAll(".bm-shaper-btn")[1].click();
  assert.strictEqual(st.textContent, "Damage 1");
  axes[2].querySelectorAll(".bm-shaper-btn")[0].click();
  assert.strictEqual(st.textContent, "Utility -1");
});

// S144-U-359: focus carry across the BUILD pane rebuild. Hand-made stand-ins
// (the FakeEl above has no classList / closest / focus).
function focusable(classes, label, inStrip) {
  const calls = [];
  return {
    calls,
    classList: { contains: (c) => classes.indexOf(c) >= 0 },
    closest: (sel) => (inStrip && sel === ".bm-shaper-strip" ? {} : null),
    getAttribute: (n) => (n === "aria-label" ? label : null),
    focus(opts) { calls.push(opts); },
  };
}

test("shaperFocusKey: only a focused stepper in a strip yields its name (S144-U-359)", () => {
  const step = focusable(["bm-shaper-btn"], "Increase damage", true);
  assert.strictEqual(shaperFocusKey({ activeElement: step }), "Increase damage");
  // A stepper-classed node outside a strip, another button, body, nothing.
  assert.strictEqual(shaperFocusKey({ activeElement: focusable(["bm-shaper-btn"], "x", false) }), null);
  assert.strictEqual(shaperFocusKey({ activeElement: focusable(["view-trigger"], "View", true) }), null);
  assert.strictEqual(shaperFocusKey({ activeElement: { tagName: "BODY" } }), null);
  assert.strictEqual(shaperFocusKey({ activeElement: null }), null);
  assert.strictEqual(shaperFocusKey(null), null);
});

test("restoreShaperFocus: focuses the same-named stepper without scrolling (S144-U-359)", () => {
  const a = focusable(["bm-shaper-btn"], "Decrease damage", true);
  const b = focusable(["bm-shaper-btn"], "Increase damage", true);
  let asked = "";
  const root = { querySelectorAll: (sel) => { asked = sel; return [a, b]; } };
  assert.strictEqual(restoreShaperFocus(root, "Increase damage"), true);
  assert.strictEqual(asked, ".bm-shaper-strip .bm-shaper-btn");
  assert.deepStrictEqual(b.calls, [{ preventScroll: true }]);
  assert.deepStrictEqual(a.calls, []);
  // No key, no match, no root: nothing is focused.
  assert.strictEqual(restoreShaperFocus(root, ""), false);
  assert.strictEqual(restoreShaperFocus(root, "Increase utility"), false);
  assert.strictEqual(restoreShaperFocus(null, "Increase damage"), false);
  assert.deepStrictEqual(b.calls, [{ preventScroll: true }]);
});

// S144-U-374: a rebuild for the query the last preview answered starts from
// those lines (the BUILD pane keeps its height); any other query starts empty.
const _settle = () => new Promise((r) => setTimeout(r, 260));

test("a rebuild for the same query carries the last preview; another query starts empty (S144-U-374)", async () => {
  resetShaper();
  const row = newRow();
  renderShaperStrip(row, "Jinx", "sr");
  const out = row.querySelectorAll(".bm-shaper-out")[0];
  assert.strictEqual(out.innerHTML, "", "the first render waits for its answer");
  await _settle();
  assert.match(out.innerHTML, /DMG 65 -&gt; 68/);

  // Same champion, same knobs: the new area holds the same lines at once.
  const row2 = newRow();
  renderShaperStrip(row2, "Jinx", "sr");
  assert.strictEqual(row2.querySelectorAll(".bm-shaper-out")[0].innerHTML, out.innerHTML);

  // A knob step changes the query: the rebuild does not show the old lines.
  row2.querySelectorAll(".bm-shaper-axis")[0].querySelectorAll(".bm-shaper-btn")[1].click();
  const row3 = newRow();
  renderShaperStrip(row3, "Jinx", "sr");
  assert.strictEqual(row3.querySelectorAll(".bm-shaper-out")[0].innerHTML, "");

  // Another champion (knobs back to zero) never borrows Jinx's lines.
  const row4 = newRow();
  renderShaperStrip(row4, "Caitlyn", "sr");
  assert.strictEqual(row4.querySelectorAll(".bm-shaper-out")[0].innerHTML, "");
  await _settle();
});

test("the no-champion note is carried too (S144-U-374)", async () => {
  resetShaper();
  const row = newRow();
  renderShaperStrip(row, "", "sr");
  await _settle();
  const out = row.querySelectorAll(".bm-shaper-out")[0];
  assert.match(out.innerHTML, /shaper preview unavailable/);
  const row2 = newRow();
  renderShaperStrip(row2, "", "sr");
  assert.strictEqual(row2.querySelectorAll(".bm-shaper-out")[0].innerHTML, out.innerHTML);
  await _settle();
});

// ----- s144 true-audit cycle 784 (S144-T-3124..3127) -----------------------
// Fake timers plus a fetch whose every answer the test hands over by hand.

const _flush = async () => { for (let i = 0; i < 5; i++) await new Promise((r) => setImmediate(r)); };

function payloadOf(shapedDamage) {
  return {
    ok: true,
    baseline_pct: { damage: 65, survivability: 35, utility: 0 },
    shaped_pct: { damage: shapedDamage, survivability: 100 - shapedDamage, utility: 0 },
  };
}

// Run `fn` with fake setTimeout and a hand-driven fetch; restore both after.
async function withWire(t, fn) {
  const saved = globalThis.fetch;
  const calls = [];
  t.mock.timers.enable({ apis: ["setTimeout"] });
  globalThis.fetch = (url, init) => new Promise((resolve, reject) => {
    const signal = init && init.signal;
    const call = {
      url: String(url),
      signal,
      answer(body, status = 200) {
        resolve({
          ok: status >= 200 && status < 300,
          status,
          json: () => Promise.resolve(body),
          clone() { return this; },
        });
        return _flush();
      },
      fail() { reject(new TypeError("Failed to fetch")); return _flush(); },
    };
    calls.push(call);
  });
  const tick = async (ms) => { t.mock.timers.tick(ms); await _flush(); };
  try {
    resetShaper();
    await fn({ calls, tick });
  } finally {
    // Supersede whatever is still pending so no timer leaks into a later case.
    renderShaperStrip(newRow(), "", "sr");
    await tick(200);
    t.mock.timers.reset();
    globalThis.fetch = saved;
  }
}

const outOf = (row) => row.querySelectorAll(".bm-shaper-out")[0];
const btnOf = (row, axis, i) => row.querySelectorAll(".bm-shaper-axis")[axis]
  .querySelectorAll(".bm-shaper-btn")[i];

test("a late answer for older knobs never replaces the newer preview (S144-T-3124)", async (t) => {
  await withWire(t, async ({ calls, tick }) => {
    const row = newRow();
    renderShaperStrip(row, "Late1", "sr");
    await tick(180);
    btnOf(row, 0, 1).click();
    await tick(180);
    assert.strictEqual(calls.length, 2);
    await calls[1].answer(payloadOf(72));
    assert.match(outOf(row).innerHTML, /DMG 65 -&gt; 72/);
    await calls[0].answer(payloadOf(65));
    assert.match(outOf(row).innerHTML, /DMG 65 -&gt; 72/, "the older answer was painted");
    assert.strictEqual(calls[0].signal.aborted, true, "the superseded request is aborted");
    // And the carry holds the newer lines too.
    const row2 = newRow();
    renderShaperStrip(row2, "Late1", "sr");
    assert.match(outOf(row2).innerHTML, /DMG 65 -&gt; 72/);
  });
});

test("an answer landing inside the debounce of a newer press is dropped (S144-T-3124)", async (t) => {
  await withWire(t, async ({ calls, tick }) => {
    const row = newRow();
    renderShaperStrip(row, "Late2", "sr");
    await tick(180);
    btnOf(row, 0, 1).click();
    await calls[0].answer(payloadOf(65));
    assert.strictEqual(outOf(row).innerHTML, "", "lines for knob 0 beside a knob that reads 1");
  });
});

test("a failed refresh keeps the good lines of the same query (S144-T-3125)", async (t) => {
  await withWire(t, async ({ calls, tick }) => {
    const row = newRow();
    renderShaperStrip(row, "Keep", "sr");
    await tick(180);
    await calls[0].answer(payloadOf(70));
    const row2 = newRow();
    renderShaperStrip(row2, "Keep", "sr");
    await tick(180);
    await calls[1].fail();
    assert.match(outOf(row2).innerHTML, /DMG 65 -&gt; 70/);
    // Another query has no good lines to keep: it says so.
    btnOf(row2, 0, 1).click();
    await tick(180);
    await calls[2].answer({ ok: false, error: "x" }, 500);
    assert.match(outOf(row2).innerHTML, /shaper preview unavailable/);
    assert.doesNotMatch(outOf(row2).innerHTML, /DMG/);
  });
});

test("a failed preview is asked again at 5 s, 15 s, then every 60 s (S144-T-3125)", async (t) => {
  await withWire(t, async ({ calls, tick }) => {
    const row = newRow();
    renderShaperStrip(row, "Again", "sr");
    await tick(180);
    let n = 1;
    for (const wait of [5000, 15000, 60000, 60000]) {
      // A dropped connection first, then a server error each time.
      if (n === 1) await calls[0].fail();
      else await calls[n - 1].answer({ ok: false, error: "x" }, 503);
      assert.match(outOf(row).innerHTML, /shaper preview unavailable/);
      await tick(wait - 1);
      assert.strictEqual(calls.length, n, "asked before " + wait);
      await tick(1);
      n += 1;
      assert.strictEqual(calls.length, n, "not asked at " + wait);
    }
    await calls[n - 1].answer(payloadOf(66));
    assert.match(outOf(row).innerHTML, /DMG 65 -&gt; 66/);
    await tick(120000);
    assert.strictEqual(calls.length, n, "a good answer ends the asking");
  });
});

test("no retry for a refused query, a removed strip or a superseded query (S144-T-3125)", async (t) => {
  await withWire(t, async ({ calls, tick }) => {
    const row = newRow();
    renderShaperStrip(row, "Refused", "sr");
    await tick(180);
    await calls[0].answer({ ok: false, error: "champion param invalid" }, 400);
    assert.match(outOf(row).innerHTML, /shaper preview unavailable/);
    await tick(120000);
    assert.strictEqual(calls.length, 1, "a 400 is the route's final word");

    const row2 = newRow();
    renderShaperStrip(row2, "Gone", "sr");
    await tick(180);
    await calls[1].fail();
    outOf(row2).isConnected = false;
    await tick(120000);
    assert.strictEqual(calls.length, 2, "a removed strip still asks");

    const row3 = newRow();
    renderShaperStrip(row3, "Moved", "sr");
    await tick(180);
    await calls[2].fail();
    btnOf(row3, 0, 1).click();
    await tick(180);
    await calls[3].answer(payloadOf(71));
    await tick(120000);
    assert.strictEqual(calls.length, 4, "the old query's retry outlived a press");
  });
});

test("a request that never answers is aborted after 8 s and asked again (S144-T-3126)", async (t) => {
  await withWire(t, async ({ calls, tick }) => {
    const row = newRow();
    renderShaperStrip(row, "Hung", "sr");
    await tick(180);
    await tick(7999);
    assert.strictEqual(outOf(row).innerHTML, "");
    await tick(1);
    assert.strictEqual(calls[0].signal.aborted, true);
    assert.match(outOf(row).innerHTML, /shaper preview unavailable/);
    await tick(5000);
    assert.strictEqual(calls.length, 2);
    await calls[1].answer(payloadOf(67));
    assert.match(outOf(row).innerHTML, /DMG 65 -&gt; 67/);
    // The hung one answering at last changes nothing.
    await calls[0].answer(payloadOf(10));
    assert.match(outOf(row).innerHTML, /DMG 65 -&gt; 67/);
  });
});

test("an answer without six whole percents is a failed answer (S144-T-3127)", async (t) => {
  const bad = [
    null, [], "x", {},
    { ...payloadOf(70), ok: "false" },
    { ok: true },
    { ...payloadOf(70), shaped_pct: undefined },
    { ...payloadOf(70), shaped_pct: { damage: 70, survivability: 30 } },
    ...[Infinity, NaN, -1, 101, 70.5, "70", true, null].map((v) => (
      { ...payloadOf(70), shaped_pct: { damage: v, survivability: 30, utility: 0 } })),
    { ...payloadOf(70), baseline_pct: { damage: 1e21, survivability: 30, utility: 0 } },
  ];
  await withWire(t, async ({ calls, tick }) => {
    for (const [i, body] of bad.entries()) {
      const row = newRow();
      renderShaperStrip(row, "Junk" + i, "sr");
      await tick(180);
      await calls[calls.length - 1].answer(body);
      assert.match(outOf(row).innerHTML, /shaper preview unavailable/, "case " + i);
      assert.doesNotMatch(outOf(row).innerHTML, /bm-shaper-line/, "case " + i);
    }
    // The bounds themselves are good answers.
    const row = newRow();
    renderShaperStrip(row, "Bounds", "sr");
    await tick(180);
    await calls[calls.length - 1].answer(payloadOf(100));
    assert.match(outOf(row).innerHTML, /DMG 65 -&gt; 100/);
    assert.match(outOf(row).innerHTML, /SURV 35 -&gt; 0/);
  });
});
