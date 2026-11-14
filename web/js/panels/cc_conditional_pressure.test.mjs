// web/js/panels/cc_conditional_pressure.test.mjs
//
// S144-U-428: the champ-select Conditional CC chip never contradicts itself
// and never paints a false number from a route value that is not a number.
//
// MEASURED on the prior tree:
//   - the header badge (FAVORABLE / EVEN / AT RISK) and its tint came from
//     the route's `tier`, which /api/cc-conditional-pressure computes from
//     the ratio of PER-CHAMPION AVERAGES with a 5% band, while the two rows
//     and the verdict line read the TEAM TOTALS with a 0.3 s band. So a full
//     5v5 at 3.0 s vs 3.2 s painted "AT RISK" over "Even conditional CC",
//     and a partial roster (5 allies, 2 enemies picked) painted "AT RISK"
//     over "You out-chain them 3.0s vs 2.0s".
//   - a total that is not a number painted "NaNs"; true painted "1.0s"; a
//     negative painted "-1.5s"; ok "true" (a string) painted the chip.
//   - the dedup stamp was keyed on the element id, so a re-mounted node with
//     the same id and the same payload stayed an empty visible box.
// The chip now derives the badge, the tint and the verdict from the same
// two painted chain values, reads every value through one finite-number
// reader, and keys the stamp on the element.

import test from "node:test";
import assert from "node:assert";

import * as mod from "./cc_conditional_pressure.js";

const { renderCcConditionalPressure, _resetCcConditionalPressure, __test } = mod;
const ccConditionalChains = (p) => mod.ccConditionalChains(p);

function el(id) {
  return { id, hidden: true, innerHTML: "", dataset: {} };
}

function paint(payload, node) {
  const b = node || el("csv-sugg-cc-conditional-pressure");
  renderCcConditionalPressure(b, payload);
  return b;
}

function badge(b) {
  const m = /cc-conditional-pressure-tier">([^<]*)</.exec(b.innerHTML);
  return m ? m[1] : null;
}

function values(b) {
  const out = [];
  const re = /cc-conditional-pressure-row-value">([^<]*)</g;
  let m;
  while ((m = re.exec(b.innerHTML)) !== null) out.push(m[1]);
  return out;
}

function verdict(b) {
  const m = /cc-conditional-pressure-verdict">([^<]*)</.exec(b.innerHTML);
  return m ? m[1] : null;
}

// Route-shaped payload (synthetic values): avg fields, ratio and tier exactly
// as dashboard/routes_cc_conditional_pressure.py _compute() builds them.
function route(allyTotal, allyN, enemyTotal, enemyN) {
  const allyAvg = allyTotal / allyN;
  const enemyAvg = enemyTotal / enemyN;
  const ratio = allyAvg / enemyAvg;
  const tier = ratio >= 1.05 ? "good" : (ratio < 0.95 ? "bad" : "warn");
  return {
    ok: true, mode: "ARAM",
    ally_conditional_cc_s: allyAvg, enemy_conditional_cc_s: enemyAvg,
    ratio, tier,
    ally_total_cc_seconds: allyTotal, enemy_total_cc_seconds: enemyTotal,
  };
}

test("partial roster: the badge agrees with the rows and the verdict", () => {
  _resetCcConditionalPressure();
  // 5 allies (avg 0.6) vs 2 enemies picked so far (avg 1.0): the route's
  // average ratio says "bad", the totals say we out-chain them.
  const p = route(3.0, 5, 2.0, 2);
  assert.strictEqual(p.tier, "bad");
  const b = paint(p);
  assert.strictEqual(b.hidden, false);
  assert.deepStrictEqual(values(b), ["2.0s", "3.0s"]);
  assert.match(verdict(b), /^You out-chain them 3\.0s vs 2\.0s/);
  assert.strictEqual(badge(b), "FAVORABLE");
  assert.strictEqual(b.dataset.ccCondTier, "good");
});

test("full roster, small gap: an EVEN verdict is not under an AT RISK badge", () => {
  _resetCcConditionalPressure();
  const p = route(3.0, 5, 3.2, 5);
  assert.strictEqual(p.tier, "bad");
  const b = paint(p);
  assert.match(verdict(b), /^Even conditional CC: 3\.0s you vs 3\.2s enemy/);
  assert.strictEqual(badge(b), "EVEN");
  assert.strictEqual(b.dataset.ccCondTier, "warn");
});

test("enemy out-chains you: AT RISK, bad tint, the Cleanse verdict", () => {
  _resetCcConditionalPressure();
  const b = paint({ ok: true, tier: "bad",
    ally_total_cc_seconds: 1.2, enemy_total_cc_seconds: 2.8 });
  assert.deepStrictEqual(values(b), ["2.8s", "1.2s"]);
  assert.strictEqual(badge(b), "AT RISK");
  assert.strictEqual(b.dataset.ccCondTier, "bad");
  assert.match(verdict(b), /^Enemy out-chains you 2\.8s vs 1\.2s/);
});

test("neither team has chains: EVEN, warn tint", () => {
  _resetCcConditionalPressure();
  const b = paint(route(0, 5, 0, 5));
  assert.strictEqual(badge(b), "EVEN");
  assert.strictEqual(b.dataset.ccCondTier, "warn");
  assert.strictEqual(verdict(b),
    "Neither team has conditional CC chains to set up.");
});

test("a total that is not a positive finite number paints 0.0s, never NaN", () => {
  for (const junk of ["abc", "2.5", {}, [], true, -1.5, null]) {
    _resetCcConditionalPressure();
    const b = paint({ ok: true, tier: "good",
      ally_total_cc_seconds: junk, enemy_total_cc_seconds: 2.0 });
    assert.strictEqual(b.hidden, false, JSON.stringify(junk));
    const html = b.innerHTML;
    for (const bad of ["NaN", "Infinity", "[object", "undefined", "-1.5", "1.0s"]) {
      assert.ok(!html.includes(bad), `${JSON.stringify(junk)} painted ${bad}: ${html}`);
    }
    assert.deepStrictEqual(values(b), ["2.0s", "0.0s"], JSON.stringify(junk));
    assert.strictEqual(badge(b), "AT RISK", JSON.stringify(junk));
  }
});

test("totals absent: both rows fall back to the per-champion averages", () => {
  _resetCcConditionalPressure();
  const b = paint({ ok: true, tier: "good",
    ally_conditional_cc_s: 1.6, enemy_conditional_cc_s: 0.4 });
  assert.deepStrictEqual(values(b), ["0.4s", "1.6s"]);
  assert.strictEqual(badge(b), "FAVORABLE");
});

test("an unreadable tier never reaches the tint attribute", () => {
  for (const tier of [{}, "constructor", "<b>x</b>", 7, null]) {
    _resetCcConditionalPressure();
    const b = paint({ ok: true, tier,
      ally_total_cc_seconds: 1.0, enemy_total_cc_seconds: 1.0 });
    assert.ok(["good", "warn", "bad"].includes(b.dataset.ccCondTier),
      String(b.dataset.ccCondTier));
    assert.strictEqual(badge(b), "EVEN");
  }
  assert.strictEqual(__test._tierLabel("constructor"), "EVEN");
  assert.strictEqual(__test._tierLabel("__proto__"), "EVEN");
});

test("only ok === true paints; junk payloads hide and never throw", () => {
  for (const p of [{ ok: "true" }, { ok: 1 }, [], "x", 5, null, undefined,
                   { ok: false, reason: "no_champions" }]) {
    _resetCcConditionalPressure();
    const b = el("csv-sugg-cc-conditional-pressure");
    b.hidden = false;
    renderCcConditionalPressure(b, p);
    assert.strictEqual(b.hidden, true, JSON.stringify(p));
  }
});

test("a re-mounted node with the same id and payload is painted", () => {
  _resetCcConditionalPressure();
  const p = route(1.2, 5, 2.8, 5);
  paint(p);
  // A fresh mount (static markup that is not hidden, empty body).
  const fresh = el("csv-sugg-cc-conditional-pressure");
  fresh.hidden = false;
  paint(p, fresh);
  assert.strictEqual(badge(fresh), "AT RISK");
  assert.deepStrictEqual(values(fresh), ["2.8s", "1.2s"]);
});

test("repaint: a painted change repaints, a ratio-only change does not", () => {
  _resetCcConditionalPressure();
  let writes = 0;
  const b = el("csv-sugg-cc-conditional-pressure");
  let html = "";
  Object.defineProperty(b, "innerHTML", {
    get() { return html; },
    set(v) { writes += 1; html = v; },
  });
  const p = route(1.2, 5, 2.8, 5);
  paint(p, b);
  assert.strictEqual(writes, 1);
  paint({ ...p, ratio: 0.9, elapsed_ms: 7, cached: true }, b);
  assert.strictEqual(writes, 1, "a field the chip does not paint repainted it");
  paint({ ...p, ally_total_cc_seconds: 1.5 }, b);
  assert.strictEqual(writes, 2);
  assert.deepStrictEqual(values(b), ["2.8s", "1.5s"]);
});

test("ccConditionalChains: one reader for the chip and the TEAM ANALYSIS header", () => {
  assert.strictEqual(ccConditionalChains(null), null);
  assert.strictEqual(ccConditionalChains({ ok: "true" }), null);
  assert.deepStrictEqual(
    ccConditionalChains({ ok: true, ally_total_cc_seconds: 1.2,
                          enemy_total_cc_seconds: 2.8 }),
    { ally: 1.2, enemy: 2.8 });
  assert.deepStrictEqual(
    ccConditionalChains({ ok: true, ally_total_cc_seconds: true,
                          enemy_total_cc_seconds: "abc" }),
    { ally: 0, enemy: 0 });
  assert.deepStrictEqual(
    ccConditionalChains({ ok: true, ally_conditional_cc_s: 0.5,
                          enemy_conditional_cc_s: 0.25 }),
    { ally: 0.5, enemy: 0.25 });
});
