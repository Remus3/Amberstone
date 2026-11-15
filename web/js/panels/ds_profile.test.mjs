// web/js/panels/ds_profile.test.mjs
//
// S144-U-432: the DS profile card never paints a false bar, a false marker
// or a thrown render from a /api/ds-profile value that is not a number or
// not text.
//
// MEASURED on the prior module (this file, red):
//   - a null axis threw a TypeError out of renderDsProfile (and so out of
//     active_match.js _amRenderDsCluster, which reaches it unguarded);
//   - an axis whose pct is null / "abc" / true / an object was painted as a
//     real "0" bar (or "1" for true) by `+pct`;
//   - a pct of 150 painted a full "100" bar and -5 painted "0";
//   - ok: "false" (a truthy string) painted;
//   - a label, detail or champion that is not text painted
//     "[object Object]";
//   - a flag that is a truthy non-true value (ranged_shove: "false") painted
//     its marker word;
//   - a trajectory that is not text painted "flat";
//   - a detail-only refetch did not repaint (the signature ignored it).
//
// Every value now goes through one exported reader, dsProfileView(payload):
// only ok === true paints, an axis is kept only when it is an object with a
// non-empty text label and a finite pct in 0..100, flags paint only when
// exactly true, the trajectory word is read from UP / EVEN / DOWN text only,
// the champion and detail are text or nothing, no kept axis hides the card,
// and the painted view keys the repaint.

import test from "node:test";
import assert from "node:assert";
import { readFileSync } from "node:fs";

import {
  renderDsProfile, dsProfileView, _resetDsProfile,
} from "./ds_profile.js";

function el(id) {
  return { id, hidden: true, innerHTML: "", dataset: {} };
}

function paint(payload) {
  _resetDsProfile();
  const b = el("csv-sugg-ds-profile");
  renderDsProfile(b, payload);
  return b;
}

function text(b) {
  return b.innerHTML.replace(/<[^>]*>/g, " ").replace(/\s+/g, " ").trim();
}

function rows(b) {
  return (b.innerHTML.match(/<div class="dsp-row /g) || []).length;
}

function ax(over) {
  return Object.assign(
    { key: "mobility", label: "Mobility", pct: 25, tier: "LOW",
      detail: "Q tumble" }, over);
}

function prof(axes, over) {
  return Object.assign({ ok: true, champion: "Vayne", mode: "SR", axes },
                       over);
}

test("a null or scalar axis never throws and the good rows still paint",
  () => {
    let b;
    assert.doesNotThrow(() => {
      b = paint(prof([null, 7, "x", [], ax({})]));
    });
    assert.strictEqual(b.hidden, false);
    assert.strictEqual(rows(b), 1);
    assert.strictEqual(text(b), "DS profile Vayne Mobility 25 Q tumble");
  });

test("an unreadable pct is not painted as a real 0 or 1 bar", () => {
  for (const pct of [null, undefined, "abc", "", true, {}, [50], NaN,
                     Infinity, -Infinity]) {
    const b = paint(prof([ax({ pct }),
                          ax({ key: "sustain", label: "Sustain", pct: 30 })]));
    assert.strictEqual(rows(b), 1, `pct ${String(pct)}`);
    assert.ok(!/Mobility/.test(text(b)), `pct ${String(pct)}`);
    assert.ok(/Sustain 30/.test(text(b)), `pct ${String(pct)}`);
  }
});

test("a pct outside 0..100 is not painted as a clamped 100 or 0", () => {
  for (const pct of [150, 100.6, -5, -0.6]) {
    const b = paint(prof([ax({ pct })]));
    assert.strictEqual(b.hidden, true, `pct ${pct}`);
  }
  const edge = paint(prof([ax({ pct: 0 }),
                           ax({ key: "sustain", label: "Sustain",
                                pct: "100" })]));
  assert.strictEqual(rows(edge), 2);
  assert.match(edge.innerHTML, /width:0%/);
  assert.match(edge.innerHTML, /width:100%/);
  assert.strictEqual(dsProfileView(prof([ax({ pct: " 44.6 " })])).rows[0].pct,
                     45);
});

test("only ok === true paints", () => {
  for (const ok of ["false", 1, "true", {}, undefined, false]) {
    assert.strictEqual(paint(prof([ax({})], { ok })).hidden, true,
                       `ok ${String(ok)}`);
  }
  for (const p of [null, undefined, [], "x", 7, prof("x"), prof({}),
                   prof([])]) {
    assert.strictEqual(paint(p).hidden, true);
  }
});

test("a label that is not non-empty text drops its row", () => {
  for (const label of [{}, ["Mobility"], 5, null, "", "   "]) {
    const b = paint(prof([ax({ label }),
                          ax({ key: "sustain", label: "Sustain", pct: 30 })]));
    assert.strictEqual(rows(b), 1, `label ${String(label)}`);
    assert.ok(!/object/.test(b.innerHTML), `label ${String(label)}`);
  }
});

test("a detail or champion that is not text paints nothing, never markup",
  () => {
    const b = paint(prof([ax({ detail: { a: 1 } })], { champion: { n: 1 } }));
    assert.ok(!/object/i.test(b.innerHTML), b.innerHTML);
    assert.strictEqual(text(b), "DS profile Mobility 25");
    const esc = paint(prof([ax({ label: "<b>x</b>", detail: "a&\"b" })],
                           { champion: "<i>" }));
    assert.ok(!/<b>|<i>/.test(esc.innerHTML), esc.innerHTML);
    assert.match(esc.innerHTML, /&lt;b&gt;x&lt;\/b&gt;/);
    assert.match(esc.innerHTML, /a&amp;&quot;b/);
  });

test("a marker flag paints only when exactly true", () => {
  const cases = [
    ["waveclear", "ranged_shove", "ranged"],
    ["threatrange", "is_artillery", "artillery"],
    ["zonecontrol", "controls_terrain", "terrain"],
    ["objdamage", "pressures_structures", "towers"],
    ["extendedduel", "ramps", "ramps"],
  ];
  for (const [key, flag, word] of cases) {
    for (const v of ["false", 1, "true", {}, []]) {
      const b = paint(prof([ax({ key, label: "Axis", [flag]: v })]));
      assert.ok(!b.innerHTML.includes(`>${word}<`), `${flag}=${String(v)}`);
    }
    const on = paint(prof([ax({ key, label: "Axis", [flag]: true })]));
    assert.ok(on.innerHTML.includes(`>${word}</span>`), `${flag}=true`);
  }
});

test("the trajectory word is read from UP / EVEN / DOWN text only", () => {
  const word = (trajectory) => {
    const v = dsProfileView(prof([ax({ key: "scaling", label: "Scaling",
                                       trajectory })]));
    return v.rows[0].marker ? v.rows[0].marker.word : null;
  };
  assert.strictEqual(word("UP"), "up");
  assert.strictEqual(word("down"), "down");
  assert.strictEqual(word("EVEN"), "flat");
  for (const t of [{}, 1, true, "sideways", "", null, undefined]) {
    assert.strictEqual(word(t), null, `trajectory ${String(t)}`);
  }
});

test("the tier tint reads HIGH / MED / LOW text, anything else is med", () => {
  const cls = (tier) => dsProfileView(prof([ax({ tier })])).rows[0].tierCls;
  assert.strictEqual(cls("HIGH"), "dsp-tier-high");
  assert.strictEqual(cls("low"), "dsp-tier-low");
  assert.strictEqual(cls("MED"), "dsp-tier-med");
  for (const t of [{ toString: () => "HIGH" }, ["HIGH"], 3, null, "huge"]) {
    assert.strictEqual(cls(t), "dsp-tier-med", `tier ${String(t)}`);
  }
});

test("every axis junk hides the card", () => {
  const b = paint(prof([null, ax({ pct: "abc" }), ax({ label: {} })]));
  assert.strictEqual(b.hidden, true);
});

test("the painted view keys the repaint", () => {
  _resetDsProfile();
  const b = el("csv-sugg-ds-profile");
  renderDsProfile(b, prof([ax({})]));
  b.innerHTML += "<!--sentinel-->";
  // Same painted view (score is not painted): no rebuild.
  renderDsProfile(b, prof([ax({ score: 9.9 })]));
  assert.match(b.innerHTML, /sentinel/);
  // A detail-only change is painted, so it repaints.
  renderDsProfile(b, prof([ax({ detail: "E dash" })]));
  assert.ok(!/sentinel/.test(b.innerHTML));
  assert.match(b.innerHTML, /E dash/);
  b.innerHTML += "<!--sentinel-->";
  renderDsProfile(b, prof([ax({ detail: "E dash" })], { champion: "Ezreal" }));
  assert.ok(!/sentinel/.test(b.innerHTML));
});

test("the ui_mock fixture paints all eight axes with its markers", () => {
  const fx = JSON.parse(readFileSync(
    new URL("../../data/ui_mock/ds_profile.json", import.meta.url), "utf8"));
  const v = dsProfileView(fx);
  assert.strictEqual(v.rows.length, 8);
  const b = paint(fx);
  assert.strictEqual(rows(b), 8);
  assert.strictEqual(b.hidden, false);
});

// S144-U-574: the route's detail is the engine's token; it reads as words,
// and a flag marker that restates its detail is not drawn.
test("an engine token detail reads as words, free text as sent", () => {
  const read = (detail) =>
    dsProfileView(prof([ax({ detail })])).rows[0].detail;
  assert.strictEqual(read("FULL_AOE"), "full AoE");
  assert.strictEqual(read("SINGLE_TARGET"), "single target");
  assert.strictEqual(read("ms_steroid"), "move speed boost");
  assert.strictEqual(read("sustained_dps"), "sustained DPS");
  assert.strictEqual(read("duelheal"), "duel heal");
  assert.strictEqual(read("NEW_KIND"), "new kind");
  assert.strictEqual(read("dash"), "dash");
  assert.strictEqual(read("Q tumble"), "Q tumble");
  assert.strictEqual(read("1 dash"), "1 dash");
  assert.strictEqual(read("Hextech"), "Hextech");
  assert.strictEqual(read("-"), "-");
});

test("a flag marker that restates its detail is not drawn", () => {
  const mk = (key, detail, flag) => {
    const v = dsProfileView(prof([ax({ key, detail, [flag]: true })]));
    return v.rows[0].marker ? v.rows[0].marker.word : null;
  };
  assert.strictEqual(mk("threatrange", "artillery", "is_artillery"), null);
  assert.strictEqual(mk("zonecontrol", "terrain", "controls_terrain"), null);
  assert.strictEqual(mk("extendedduel", "ramp", "ramps"), null);
  assert.strictEqual(mk("threatrange", "long", "is_artillery"), "artillery");
  assert.strictEqual(mk("waveclear", "FULL_AOE", "ranged_shove"), "ranged");
  const b = paint(prof([ax({ key: "threatrange", label: "Range",
                             detail: "artillery", is_artillery: true })]));
  assert.strictEqual(text(b), "DS profile Vayne Range 25 artillery");
});

test("the scaling trajectory under the route's own phrase is not drawn",
  () => {
    const tw = (detail, trajectory) => {
      const v = dsProfileView(prof([ax({ key: "scaling", label: "Scaling",
                                         detail, trajectory })]));
      return v.rows[0].marker ? v.rows[0].marker.word : null;
    };
    assert.strictEqual(tw("scales up", "UP"), null);
    assert.strictEqual(tw("falls off", "DOWN"), null);
    assert.strictEqual(tw("even", "EVEN"), null);
    assert.strictEqual(tw("scales up", "DOWN"), "down");
    assert.strictEqual(tw("late spike", "UP"), "up");
  });
