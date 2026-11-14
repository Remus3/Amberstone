// web/js/panels/ds_skill_order.test.mjs
//
// S144-U-433: the DS skill-order card never paints a false max order, a
// false ult level or "[object Object]" from a /api/ds-skill-order value that
// is not what the route sends.
//
// The route (dashboard/routes_ds_skill_order.py _collapse) always sends
// max_order = the three basics Q / W / E in max order, max_order_str = the
// same three joined with " > ", and ult_levels = the 1-based levels (1..18)
// where the 18-element skill array holds "R", ascending.
//
// MEASURED on the prior module (this file, red):
//   - ok: "false" (a truthy string) painted;
//   - a max_order entry that is null / an object / a non-basic letter was
//     painted ("Max: Q >  > W", "[object Object]", "R");
//   - max_order_str was painted instead of max_order whenever present, so a
//     string that disagreed with max_order painted the wrong order, and an
//     object max_order_str painted "[object Object]";
//   - an ult level that is null / "abc" / 0 / 19 / 6.5 / an object was
//     painted ("Ult: /abc/0/19");
//   - a missing or empty ult_levels painted a bare "Ult: " line;
//   - a champion that is not text painted "[object Object]";
//   - a max_order_str-only refetch never repainted (the signature ignored
//     it), so the card kept painting the old string.
//
// Every value now goes through one exported reader, dsSkillOrderView().

import test from "node:test";
import assert from "node:assert";
import { readFileSync } from "node:fs";

import {
  renderDsSkillOrder, dsSkillOrderView, _resetDsSkillOrder,
} from "./ds_skill_order.js";

function el(id) {
  return { id, hidden: true, innerHTML: "", dataset: {} };
}

function paint(payload) {
  _resetDsSkillOrder();
  const b = el("csv-sugg-ds-skill-order");
  renderDsSkillOrder(b, payload);
  return b;
}

function text(b) {
  return b.innerHTML.replace(/<[^>]*>/g, " ")
    .replace(/&gt;/g, ">").replace(/\s+/g, " ").trim();
}

function so(over) {
  return Object.assign(
    { ok: true, champion: "Jinx", mode: "SR",
      max_order: ["Q", "W", "E"], max_order_str: "Q > W > E",
      ult_levels: [6, 11, 16] }, over);
}

test("an honest route payload paints as before", () => {
  const b = paint(so({}));
  assert.strictEqual(b.hidden, false);
  assert.strictEqual(text(b), "Skill order Jinx Max: Q > W > E Ult: 6/11/16");
});

test("only ok === true paints", () => {
  for (const ok of ["false", 1, "true", {}, null, undefined]) {
    const b = paint(so({ ok }));
    assert.strictEqual(b.hidden, true, `ok ${JSON.stringify(ok)} paints`);
    assert.strictEqual(dsSkillOrderView(so({ ok })), null);
  }
  for (const p of [null, undefined, "x", 7, [], true]) {
    assert.strictEqual(dsSkillOrderView(p), null);
    assert.strictEqual(paint(p).hidden, true);
  }
});

test("a max_order entry that is not a basic letter is dropped", () => {
  const b = paint(so({ max_order: ["Q", null, { x: 1 }, "R", "", 7, "E"] }));
  assert.strictEqual(b.hidden, false);
  const t = text(b);
  assert.ok(t.includes("Max: Q > E"), t);
  for (const w of ["object", "R", "7", "> >", "null"]) {
    assert.ok(!t.split("Ult:")[0].includes(w), `${w} in ${t}`);
  }
});

test("a repeated letter paints once, first place kept", () => {
  const v = dsSkillOrderView(so({ max_order: ["Q", "E", "Q", "W", "E"] }));
  assert.deepStrictEqual(v.max, ["Q", "E", "W"]);
});

test("a lower-case or padded basic letter reads as the letter", () => {
  const v = dsSkillOrderView(so({ max_order: [" q", "e ", "W"] }));
  assert.deepStrictEqual(v.max, ["Q", "E", "W"]);
});

test("no kept max letter hides the card", () => {
  for (const mo of [[], [null], ["R"], [{}], "Q > W > E", null, 5]) {
    const b = paint(so({ max_order: mo }));
    assert.strictEqual(b.hidden, true, JSON.stringify(mo));
  }
});

test("the painted order is max_order, never a disagreeing max_order_str",
  () => {
    const t1 = text(paint(so({ max_order_str: "W > Q > E" })));
    assert.ok(t1.includes("Max: Q > W > E"), t1);
    const t2 = text(paint(so({ max_order_str: { x: 1 } })));
    assert.ok(t2.includes("Max: Q > W > E"), t2);
    assert.ok(!t2.includes("object"), t2);
  });

test("only whole ult levels 1..18 paint, ascending, once", () => {
  const v = dsSkillOrderView(so({
    ult_levels: [16, null, "abc", 0, 19, 6.5, { x: 1 }, true, "11", 6, 6,
      -1, Infinity, NaN, ""],
  }));
  assert.deepStrictEqual(v.ult, [6, 11, 16]);
  const t = text(paint(so({ ult_levels: [16, null, "abc", 0, 19, 6] })));
  assert.ok(t.endsWith("Ult: 6/16"), t);
});

test("no kept ult level paints no Ult line", () => {
  for (const ul of [[], null, undefined, "6/11/16", [null, "x"], 7]) {
    const b = paint(so({ ult_levels: ul }));
    assert.strictEqual(b.hidden, false, JSON.stringify(ul));
    const t = text(b);
    assert.ok(!t.includes("Ult"), `${JSON.stringify(ul)}: ${t}`);
    assert.ok(t.includes("Max: Q > W > E"), t);
    assert.ok(!b.innerHTML.includes("dsso-ult"), b.innerHTML);
  }
});

test("a champion that is not text is left out", () => {
  for (const c of [{ x: 1 }, 7, true, null, ["Jinx"]]) {
    const b = paint(so({ champion: c }));
    assert.strictEqual(b.hidden, false);
    const t = text(b);
    assert.ok(!t.includes("object"), t);
    assert.ok(t.startsWith("Skill order Max:"), `${JSON.stringify(c)}: ${t}`);
  }
});

test("the painted view keys the repaint", () => {
  _resetDsSkillOrder();
  const b = el("csv-sugg-ds-skill-order");
  renderDsSkillOrder(b, so({}));
  const first = b.innerHTML;
  // A refetch that only changes keys the card does not paint: no rebuild.
  b.innerHTML = first + "<!--marker-->";
  renderDsSkillOrder(b, so({ elapsed_ms: 99, cached: true }));
  assert.ok(b.innerHTML.endsWith("<!--marker-->"), "rebuilt for nothing");
  // A change in what paints repaints.
  renderDsSkillOrder(b, so({ ult_levels: [6, 11] }));
  assert.ok(text(b).endsWith("Ult: 6/11"), text(b));
  renderDsSkillOrder(b, so({ max_order: ["E", "Q", "W"] }));
  assert.ok(text(b).includes("Max: E > Q > W"), text(b));
});

test("the module stays ASCII and LF", () => {
  const src = readFileSync(new URL("./ds_skill_order.js", import.meta.url));
  for (const byte of src) {
    assert.ok(byte < 0x80, "non-ASCII byte");
    assert.notStrictEqual(byte, 0x0d, "CR byte");
  }
});
