// web/js/panels/ds_matchup.test.mjs
//
// C-09 no-reflow guard for the F1 all-enemy danger grid. Run with `node --test`.
//
// F1 shipped the 5-enemy grid, but the card still collapsed whole whenever the
// HEADLINE (lane) pairing had not landed or came back not-ok - taking four
// perfectly renderable enemy rows down with it, then popping them all back in
// when the lane fetch resolved. That is the no-reflow-on-data-absence rule:
// a scaffold whose rows exist keeps its geometry and renders the "-" sentinel;
// only a truly-empty roster is allowed to collapse.
//
// renderDsMatchup touches exactly three properties on its mount (id, hidden,
// innerHTML), so a plain object stands in for the element - no DOM needed.
// ASCII only.

import test from "node:test";
import assert from "node:assert";

import { renderDsMatchup, dsMatchupView, _resetDsMatchup, __test } from "./ds_matchup.js";

const { _severity, _gridHtml } = __test;

function mount(id) {
  return { id: id || "csv-sugg-ds-matchup", hidden: false, innerHTML: "" };
}

function cell(champ, role, isLane, payload) {
  return { champ, champA: "Jinx", role, isLane: !!isLane, payload: payload || null };
}

function landed(champA, champB, verdict, swingPct) {
  return {
    ok: true,
    champ_a: champA,
    champ_b: champB,
    verdict,
    swing_pct: swingPct,
    pct_a_removed: 0.3,
    pct_b_removed: 0.55,
    notes: [],
  };
}

function fullRoster(payloads) {
  const spec = [
    ["Kaisa", "BOTTOM", true],
    ["Teemo", "TOP", false],
    ["Ahri", "MIDDLE", false],
    ["LeeSin", "JUNGLE", false],
    ["Thresh", "UTILITY", false],
  ];
  return spec.map((s, i) => cell(s[0], s[1], s[2], (payloads || [])[i] || null));
}

function countCells(html) {
  return (html.match(/class="dsm-grid-cell/g) || []).length;
}

test("pending lane payload keeps the card mounted - the grid must not collapse", () => {
  _resetDsMatchup();
  const el = mount();
  renderDsMatchup(el, null, fullRoster());
  assert.strictEqual(el.hidden, false, "card collapsed while 5 enemy rows were renderable");
  assert.strictEqual(countCells(el.innerHTML), 5, "pending grid must still render 5 rows");
});

test("a not-ok lane payload still renders the other enemies", () => {
  _resetDsMatchup();
  const el = mount();
  const grid = fullRoster([null, landed("Jinx", "Teemo", "trade", 61)]);
  renderDsMatchup(el, { ok: false, reason: "no_matchup" }, grid);
  assert.strictEqual(el.hidden, false, "one dead pairing hid the whole enemy team");
  assert.strictEqual(countCells(el.innerHTML), 5);
  assert.match(el.innerHTML, /TRADE/, "a landed sibling row lost its verdict");
});

test("row count is identical pending vs landed - zero reflow across the landing", () => {
  _resetDsMatchup();
  const el = mount();
  renderDsMatchup(el, null, fullRoster());
  const before = countCells(el.innerHTML);
  const grid = fullRoster([
    landed("Jinx", "Kaisa", "trade", 58),
    landed("Jinx", "Teemo", "back_off", 31),
    landed("Jinx", "Ahri", "even", 50),
    landed("Jinx", "LeeSin", "all_in", 72),
    landed("Jinx", "Thresh", "trade", 55),
  ]);
  renderDsMatchup(el, grid[0].payload, grid);
  assert.strictEqual(countCells(el.innerHTML), before, "grid changed height on data landing");
  assert.strictEqual(before, 5);
});

test("an unlanded cell renders the single-hyphen no-data sentinel", () => {
  _resetDsMatchup();
  const el = mount();
  renderDsMatchup(el, null, fullRoster());
  // S144-U-370: since S144-U-317 the swing marker carries its reading as an
  // inline custom property (style="--dsm-swing:50%"), a CSS name and never a
  // rendered sentinel, so inline style attributes are dropped before the
  // "--" check. Text, titles and every other attribute are still checked.
  const shown = el.innerHTML.replace(/\sstyle="[^"]*"/g, "");
  assert.ok(el.innerHTML.includes('style="--dsm-swing:'), "the swing marker's inline reading moved");
  assert.ok(!shown.includes("--"), "double hyphen is not the repo no-data sentinel");
  // S144-U-391: the painted "-" is aria-hidden; the reader hears the
  // visually hidden "not available" beside it instead.
  assert.match(el.innerHTML, /class="dsm-grid-verdict" aria-hidden="true">-</, "missing the - sentinel");
  // S144-U-394: the lane row (fullRoster()[0]) says "lane opponent" first.
  assert.match(el.innerHTML, /class="dsm-grid-champ">Kaisa<\/span><span class="dsm-sr">lane opponent<\/span><span class="dsm-sr">not available</,
               "a pending row must say 'not available' after its champion");
  assert.match(el.innerHTML, /is-empty/, "no-data cells need the is-empty hook");
});

test("a landed row and head carry no hidden sentinel and no spoken placeholder", () => {
  _resetDsMatchup();
  const el = mount();
  const landed = { ok: true, champ_a: "Jinx", champ_b: "Kaisa", verdict: "trade",
                   swing_pct: 60, pct_a_removed: 0.3, pct_b_removed: 0.5, notes: [] };
  const grid = fullRoster().map((c) => ({ ...c, payload: landed }));
  renderDsMatchup(el, landed, grid);
  // S144-U-392: a landed card hides only its drawing (the swing track, the
  // painted end labels, each row's painted swing pct) - never a "-".
  assert.ok(!/aria-hidden="true">-</.test(el.innerHTML), "a landed card hides no sentinel");
  assert.ok(!el.innerHTML.includes("not available"), "a landed card says no placeholder words");
  assert.ok(!el.innerHTML.includes("unknown champion"), "a landed card names every champion");
});

test("a landed swing bar is one named image saying whose swing and removed figures it shows", () => {
  _resetDsMatchup();
  const el = mount();
  const p = { ok: true, champ_a: "Jinx", champ_b: "Kaisa", verdict: "trade",
              swing_pct: 38, favored: "B", pct_a_removed: 0.6, pct_b_removed: 0.2, notes: [] };
  renderDsMatchup(el, p, fullRoster().map((c) => ({ ...c, payload: p })));
  // _esc leaves an apostrophe as is: the attribute is double-quoted.
  const label = "Jinx's swing 38%, favours Kaisa. Jinx's combo removes 20% of"
    + " Kaisa's health; Kaisa's combo removes 60% of Jinx's health";
  assert.ok(el.innerHTML.includes(`class="dsm-swing" role="img" aria-label="${label}"`),
    "the landed bar must be one image named by its swing and both removed figures");
  assert.match(el.innerHTML, /class="dsm-swing-track" aria-hidden="true"/);
  assert.match(el.innerHTML, /class="dsm-swing-ends" aria-hidden="true"/);
  // Each landed row paints its pct hidden and speaks whose swing it is.
  assert.match(el.innerHTML,
    /class="dsm-grid-swing" aria-hidden="true">38%<\/span><span class="dsm-sr">Jinx's swing 38%, favours Kaisa<\/span>/);
});

test("the swing words name the favoured side from the painted reading", () => {
  const { _swingWords, _swingBarLabel, _plainName, _favouredSide } = __test;
  assert.equal(_swingWords(62, "Jinx", "Teemo", "A"), "Jinx's swing 62%, favours Jinx");
  assert.equal(_swingWords(30, "Jinx", "Elise", "B"), "Jinx's swing 30%, favours Elise");
  assert.equal(_swingWords(52, "Jinx", "Ekko", "even"), "Jinx's swing 52%, even");
  assert.equal(_swingWords(51, "", "-", "B"), "unknown champion's swing 51%, favours unknown champion");
  // The side follows the backend: its `favored` first (verifier round 1: a
  // swing of 51 inside the +-0.05 band is "even", not "favours A"), then its
  // band over net_swing, then the side of 50 the painted swing sits on.
  assert.equal(_favouredSide({ favored: "even", swing_pct: 52 }, 52), "even");
  assert.equal(_favouredSide({ favored: "A", swing_pct: 53 }, 53), "A");
  assert.equal(_favouredSide({ favored: "b" }, 30), "B");
  assert.equal(_favouredSide({ net_swing: 0.02 }, 51), "even");
  assert.equal(_favouredSide({ net_swing: 0.05 }, 52), "A");
  assert.equal(_favouredSide({ net_swing: -0.05 }, 48), "B");
  assert.equal(_favouredSide({ favored: "junk", net_swing: "x" }, 51), "A");
  assert.equal(_favouredSide({}, 49), "B");
  assert.equal(_favouredSide({}, 50), "even");
  assert.equal(_favouredSide(null, 50), "even");
  // A landed row speaks the backend's "even" at a painted 52%.
  const row = _gridHtml([
    cell("Ekko", "MIDDLE", true, { ...landed("Jinx", "Ekko", "even", 52), favored: "even" }),
    cell("Teemo", "TOP", false, { ...landed("Jinx", "Teemo", "even", 52), net_swing: 0.04 }),
  ]);
  assert.equal((row.match(/<span class="dsm-sr">Jinx's swing 52%, even<\/span>/g) || []).length, 2);
  assert.equal(_plainName("  MissFortune "), "MissFortune", "spoken names are never shortened");
  // S144-U-434: the bar reads the same view it paints - a dropped value
  // (140, "x", 1.7) is said to be not available, never a clamped 100% / 0%.
  const bar = (p) => _swingBarLabel(dsMatchupView({ ok: true, verdict: "trade", ...p }));
  assert.equal(
    bar({ champ_a: "Jinx", champ_b: "Garen", swing_pct: 140,
          pct_a_removed: "x", pct_b_removed: 1.7 }),
    "Jinx's swing not available. Jinx's combo damage into Garen not available;"
    + " Garen's combo damage into Jinx not available");
  assert.equal(
    bar({ champ_a: "Jinx", champ_b: "Garen", swing_pct: 62,
          pct_a_removed: 0.3, pct_b_removed: 0.55 }),
    "Jinx's swing 62%, favours Jinx. Jinx's combo removes 55% of Garen's health;"
    + " Garen's combo removes 30% of Jinx's health");
  assert.match(
    bar({ champ_a: "Jinx", champ_b: "Garen", swing_pct: 51, favored: "even",
          pct_a_removed: 0.4, pct_b_removed: 0.42 }),
    /^Jinx's swing 51%, even\. /);
});

test("the full combo chip is hidden from a reader, the sentence beside it says it", () => {
  const html = __test._notesHtml(dsMatchupView({ ok: true, verdict: "trade",
                                                 champ_a: "Jinx", champ_b: "Kaisa",
                                                 a_can_full_combo: true, b_can_full_combo: true }));
  assert.equal(
    (html.match(/<span class="dsm-cast" aria-hidden="true">full combo<\/span>/g) || []).length, 2);
  assert.match(html, /<\/span> Jinx lands full combo/);
  assert.match(html, /<\/span> Kaisa lands full combo/);
});

test("the pending headline still names the pairing it is waiting on", () => {
  _resetDsMatchup();
  const el = mount();
  renderDsMatchup(el, null, fullRoster());
  assert.match(el.innerHTML, /Jinx/, "operator champion missing from the pending head");
  assert.match(el.innerHTML, /Kaisa/, "lane opponent missing from the pending head");
});

test("an empty roster IS allowed to collapse - no data anywhere", () => {
  _resetDsMatchup();
  const el = mount();
  renderDsMatchup(el, null, []);
  assert.strictEqual(el.hidden, true, "nothing to scaffold, so the card must collapse");
  _resetDsMatchup();
  const el2 = mount();
  renderDsMatchup(el2, null);
  assert.strictEqual(el2.hidden, true, "the two-arg call must keep its hide-on-null contract");
});

test("render is idempotent - same inputs produce the same DOM", () => {
  _resetDsMatchup();
  const a = mount("dsm-a");
  const b = mount("dsm-b");
  const grid = fullRoster([landed("Jinx", "Kaisa", "trade", 58)]);
  renderDsMatchup(a, grid[0].payload, grid);
  renderDsMatchup(b, grid[0].payload, fullRoster([landed("Jinx", "Kaisa", "trade", 58)]));
  assert.strictEqual(a.innerHTML, b.innerHTML);
});

test("a late-landing cell is not swallowed by the signature dedup gate", () => {
  _resetDsMatchup();
  const el = mount();
  renderDsMatchup(el, null, fullRoster());
  const pending = el.innerHTML;
  renderDsMatchup(el, null, fullRoster([null, landed("Jinx", "Teemo", "all_in", 80)]));
  assert.notStrictEqual(el.innerHTML, pending, "late enemy landing did not re-render");
  assert.match(el.innerHTML, /ALL IN/);
});

test("an enemy whose slug has not resolved keeps its row rather than shifting the grid", () => {
  _resetDsMatchup();
  const el = mount();
  const grid = fullRoster();
  grid[2].champ = "";
  renderDsMatchup(el, null, grid);
  assert.strictEqual(countCells(el.innerHTML), 5, "unresolved slug dropped a row");
});

test("an unresolved champion paints its - but is read as 'unknown champion'", () => {
  // S144-U-391 (verifier round 1): a slug that has not resolved yet painted
  // "Jinx vs -" in the head and "-" as the row's champion, both read aloud.
  _resetDsMatchup();
  const el = mount();
  const grid = fullRoster();
  grid[0].champ = "";  // the lane row, so the head names it too
  renderDsMatchup(el, null, grid);
  const dash = '<span aria-hidden="true">-</span><span class="dsm-sr">unknown champion</span>';
  assert.ok(el.innerHTML.includes(`dsm-head-sub">Jinx vs ${dash}</span>`),
            "the pending head must hide its - and say 'unknown champion'");
  const lane = '<span class="dsm-sr">lane opponent</span>';  // S144-U-394
  assert.ok(el.innerHTML.includes(`dsm-grid-champ">${dash}</span>${lane}<span class="dsm-sr">not available`),
            "the row must hide its - champion and say 'unknown champion not available'");
  assert.ok(!/dsm-grid-champ">-</.test(el.innerHTML), "a bare - champion is read aloud");
  assert.ok(!/vs -</.test(el.innerHTML), "a bare - opponent is read aloud");
});

test("_severity bins an absent payload as unknown, never as a favorable read", () => {
  assert.strictEqual(_severity(null), "unknown");
  assert.strictEqual(_severity({ ok: false }), "unknown");
  assert.strictEqual(_severity(landed("Jinx", "Kaisa", "back_off", 20)), "bad");
  assert.strictEqual(_severity(landed("Jinx", "Kaisa", "all_in", 80)), "good");
});

test("_gridHtml keeps every row it is handed", () => {
  const html = _gridHtml(fullRoster());
  assert.strictEqual(countCells(html), 5);
});

// S144-U-394: the list is named by the title it paints, the painted title is
// read once (aria-hidden), and only a role-matched lane row says it is the
// lane opponent; a role-less grid makes no lane claim and says none.
test("the enemy list is named by its title and the lane row says so", () => {
  const html = _gridHtml(fullRoster());
  assert.match(html, /<div class="dsm-grid-title" aria-hidden="true">Enemy team - lane opponent marked<\/div>/);
  assert.match(html, /<ul class="dsm-grid-list" aria-label="Enemy team - lane opponent marked">/);
  assert.strictEqual((html.match(/>lane opponent</g) || []).length, 1);
  assert.match(html, /dsm-grid-cell[^"]* is-lane[^"]*"><span class="dsm-grid-role">BOT<\/span><span class="dsm-grid-champ">Kaisa<\/span><span class="dsm-sr">lane opponent</);
  const roleless = fullRoster().map((c) => ({ ...c, role: "" }));
  const flat = _gridHtml(roleless);
  assert.match(flat, /<ul class="dsm-grid-list" aria-label="Enemy team">/);
  assert.match(flat, /<div class="dsm-grid-title" aria-hidden="true">Enemy team<\/div>/);
  assert.ok(!flat.includes("lane opponent"), "a role-less grid claims no lane opponent");
});

// S144-U-393: names are display names off CHAMPS.nameById; a cut name is cut
// on a word, painted aria-hidden and spoken whole.
test("the card names a champion by its display name, cut on a word", async () => {
  const { CHAMPS } = await import("../lib/items_index.js");
  const saved = CHAMPS.nameById;
  CHAMPS.nameById = { Kaisa: "Kai'Sa", TwistedFate: "Twisted Fate", Nunu: "Nunu & Willump",
                      Mordekaiser: "Mordekaiser", Fiddlesticks: "Fiddlesticks" };
  try {
    const { _display, _shortName, _shortNameHtml, _plainName, _notesHtml } = __test;
    assert.equal(_display("Kaisa"), "Kai'Sa");
    assert.equal(_display("Kai'Sa"), "Kai'Sa", "a display name maps to itself");
    assert.equal(_display("Unknownid"), "Unknownid", "an id the index lacks keeps the id");
    assert.equal(_display("-"), "-");
    assert.equal(_display(null), "");
    assert.equal(_plainName("Kaisa"), "Kai'Sa");
    assert.equal(_shortName("TwistedFate"), "Twisted");
    assert.equal(_shortName("Nunu"), "Nunu", "a trailing '&' is not a word");
    assert.equal(_shortName("Mordekaiser"), "Mordekaise", "no space: a 10-character cut");
    assert.equal(_shortName("Fiddlesticks"), "Fiddlestic");
    assert.equal(_shortName(""), "-");
    assert.equal(_shortNameHtml("Kaisa"), "Kai'Sa", "a name that fits paints and speaks once");
    assert.equal(_shortNameHtml("TwistedFate"),
      '<span aria-hidden="true">Twisted</span><span class="dsm-sr">Twisted Fate</span>');
    assert.match(_shortNameHtml(""), /<span class="dsm-sr">unknown champion<\/span>/);
    const notes = _notesHtml(dsMatchupView({ ok: true, verdict: "even",
                                             champ_a: "Nunu", champ_b: "Kaisa",
                                             a_can_full_combo: true, b_can_full_combo: true }));
    assert.match(notes, /<\/span> Nunu &amp; Willump lands full combo/);
    assert.match(notes, /<\/span> Kai'Sa lands full combo/);
  } finally {
    CHAMPS.nameById = saved;
  }
});

// S144-U-434: every /api/ds-matchup value goes through one reader,
// dsMatchupView(). The prior card read `ok` truthily (ok "false" painted),
// coerced swing_pct and the removed fractions with `+v` (null / "" / true
// painted a real "0%" / "1%" swing or "0%" / "100% removed", an out-of-range
// 140 / 1.7 a clamped "100%"), painted an unknown verdict as a real "EVEN",
// a truthy non-true combo flag ("false") as "lands full combo", a non-text
// note or champion as "[object Object]", read net_swing true as "favours A",
// and a notes- or combo-only refetch never repainted.
test("U-434 dsMatchupView keeps only ok === true payloads with a reading", async () => {
  const { dsMatchupView } = await import("./ds_matchup.js");
  for (const p of [null, undefined, 7, "x", [], { ok: "true", verdict: "trade", swing_pct: 60 },
    { ok: 1, verdict: "trade", swing_pct: 60 }, { ok: false, verdict: "trade", swing_pct: 60 },
    { ok: true }, { ok: true, verdict: "abc", swing_pct: null },
    { ok: true, verdict: { x: 1 }, swing_pct: 150 }]) {
    assert.strictEqual(dsMatchupView(p), null, JSON.stringify(p));
  }
  const v = dsMatchupView({
    ok: true, champ_a: "Jinx", champ_b: "Kaisa", verdict: "trade", net_swing: 0.1,
    swing_pct: 55, favored: "A", pct_a_removed: 0.3, pct_b_removed: 0.55,
    a_can_full_combo: true, b_can_full_combo: false, notes: ["casts gated"],
  });
  assert.deepStrictEqual(v, {
    champA: "Jinx", champB: "Kaisa", verdict: "trade", swing: 55, side: "A",
    aRemoved: 30, bRemoved: 55, aFull: true, bFull: false, notes: ["casts gated"],
  });
});

test("U-434 dsMatchupView drops each junk value instead of coercing it", async () => {
  const { dsMatchupView } = await import("./ds_matchup.js");
  const base = { ok: true, champ_a: "Jinx", champ_b: "Kaisa", verdict: "trade", swing_pct: 60 };
  for (const s of [null, "", "  ", true, false, "abc", {}, [], Infinity, NaN, -5, 150, 100.6]) {
    const v = dsMatchupView({ ...base, swing_pct: s });
    assert.strictEqual(v.swing, null, `swing ${String(s)}`);
  }
  assert.strictEqual(dsMatchupView({ ...base, swing_pct: "62" }).swing, 62);
  assert.strictEqual(dsMatchupView({ ...base, swing_pct: 49.6 }).swing, 50);
  for (const r of [null, "", true, "x", {}, 1.7, -0.2, Infinity]) {
    const v = dsMatchupView({ ...base, pct_a_removed: r, pct_b_removed: r });
    assert.strictEqual(v.aRemoved, null, `removed ${String(r)}`);
    assert.strictEqual(v.bRemoved, null, `removed ${String(r)}`);
  }
  assert.strictEqual(dsMatchupView({ ...base, pct_b_removed: "0.55" }).bRemoved, 55);
  assert.strictEqual(dsMatchupView({ ...base, pct_b_removed: 0 }).bRemoved, 0);
  assert.strictEqual(dsMatchupView({ ...base, verdict: " ALL_IN " }).verdict, "all_in");
  for (const vd of ["abc", null, 3, { x: 1 }, "allin"]) {
    assert.strictEqual(dsMatchupView({ ...base, verdict: vd }).verdict, null, String(vd));
  }
  const flags = dsMatchupView({ ...base, a_can_full_combo: "false", b_can_full_combo: 1 });
  assert.strictEqual(flags.aFull, false);
  assert.strictEqual(flags.bFull, false);
  const notes = dsMatchupView({ ...base, notes: [null, 7, { x: 1 }, "  ", " gated on mana "] });
  assert.deepStrictEqual(notes.notes, ["gated on mana"]);
  assert.deepStrictEqual(dsMatchupView({ ...base, notes: "one note" }).notes, []);
  const names = dsMatchupView({ ...base, champ_a: { x: 1 }, champ_b: 5 });
  assert.strictEqual(names.champA, "");
  assert.strictEqual(names.champB, "");
});

test("U-434 the favoured side reads only a text favored, an in-range net_swing, then the swing", async () => {
  const { dsMatchupView } = await import("./ds_matchup.js");
  const base = { ok: true, verdict: "even", swing_pct: 45 };
  assert.strictEqual(dsMatchupView({ ...base, favored: " a " }).side, "A");
  assert.strictEqual(dsMatchupView({ ...base, net_swing: true }).side, "B", "true is not +1");
  assert.strictEqual(dsMatchupView({ ...base, net_swing: 5 }).side, "B", "out of -1..1 is not read");
  assert.strictEqual(dsMatchupView({ ...base, net_swing: "0.2" }).side, "A");
  assert.strictEqual(dsMatchupView({ ...base, favored: { x: 1 }, net_swing: 0.01 }).side, "even");
  assert.strictEqual(dsMatchupView({ ok: true, verdict: "trade", swing_pct: null }).side, null);
});

test("U-434 ok 'false' with no roster collapses instead of painting", () => {
  _resetDsMatchup();
  const el = mount();
  renderDsMatchup(el, { ...landed("Jinx", "Kaisa", "trade", 60), ok: "false" });
  assert.strictEqual(el.hidden, true);
  assert.strictEqual(el.innerHTML, "");
});

test("U-434 a junk-laden landed headline paints only its honest values", () => {
  _resetDsMatchup();
  const el = mount();
  renderDsMatchup(el, {
    ok: true, champ_a: { x: 1 }, champ_b: "Kaisa", verdict: "trade", swing_pct: null,
    pct_a_removed: 1.7, pct_b_removed: "0.55", a_can_full_combo: "false",
    b_can_full_combo: true, notes: [{ x: 1 }, null, "casts gated"],
  }, fullRoster([{ ok: true, champ_a: "Jinx", champ_b: "Kaisa", verdict: "trade",
    swing_pct: null, pct_b_removed: "0.55" }]));
  const h = el.innerHTML;
  assert.strictEqual(el.hidden, false);
  for (const junk of ["object", "NaN", "Infinity", "100% removed", "Jinx lands full combo"]) {
    assert.ok(!h.includes(junk), junk);
  }
  // The champion falls back to the lane cell's own name.
  assert.match(h, /class="dsm-head-sub">Jinx vs Kaisa</);
  assert.match(h, /class="dsm-verdict dsm-trade">TRADE</);
  // No swing: the marker is a placeholder and the bar says so.
  assert.match(h, /class="dsm-swing-marker is-empty" style="--dsm-swing:50%"/);
  assert.match(h, /aria-label="Jinx's swing not available\. Jinx's combo removes 55% of Kaisa's health; Kaisa's combo damage into Jinx not available"/);
  // The out-of-range removed figure paints the sentinel, dimmed.
  assert.match(h, /<span class="dsm-swing-pct is-empty">-<\/span> Kaisa/);
  assert.match(h, /Jinx <span class="dsm-swing-pct">55% removed<\/span>/);
  assert.match(h, /Kaisa lands full combo/);
  assert.match(h, /<div class="dsm-note">casts gated<\/div>/);
  assert.strictEqual((h.match(/class="dsm-note"/g) || []).length, 1);
});

test("U-434 a landed grid row with no verdict paints the sentinel, never EVEN", () => {
  const html = _gridHtml([
    cell("Kaisa", "BOTTOM", true, { ok: true, champ_a: "Jinx", champ_b: "Kaisa",
      verdict: "abc", swing_pct: 70 }),
    cell("Teemo", "TOP", false, { ok: true, champ_a: "Jinx", champ_b: "Teemo",
      verdict: "back_off", swing_pct: true }),
  ]);
  assert.ok(!html.includes("EVEN"), html);
  assert.match(html, /dsm-sev-lean-good[^"]*"/);
  assert.match(html, /<span class="dsm-grid-verdict is-empty" aria-hidden="true">-<\/span><span class="dsm-sr">verdict not available<\/span>/);
  assert.match(html, />70%</);
  assert.match(html, /dsm-sev-bad/);
  assert.match(html, /<span class="dsm-grid-swing is-empty" aria-hidden="true">-<\/span><span class="dsm-sr">swing not available<\/span>/);
  assert.ok(!/>1%</.test(html), "true is not a 1% swing");
});

test("U-434 a notes-only or combo-only refetch repaints", () => {
  _resetDsMatchup();
  const el = mount();
  const p = landed("Jinx", "Kaisa", "trade", 60);
  renderDsMatchup(el, p);
  renderDsMatchup(el, { ...p, notes: ["new note"] });
  assert.match(el.innerHTML, /new note/);
  renderDsMatchup(el, { ...p, notes: ["new note"], a_can_full_combo: true });
  assert.match(el.innerHTML, /Jinx lands full combo/);
});

// S144-U-686: the grid holds at most five rows (_enemyRows), and an Arena
// game's Live Client roster carries more opponents than that (the arena
// ui_mock fixture 10, the served-shape arena_live fixture 12), so the card
// showed the first five under "Enemy team" and said nothing of the rest.
// The title (and the list's name) now says how many of the committed enemies
// it shows; a roster that fits says nothing new.
test("the committed enemy count reads every committed cell, uncapped", () => {
  const { _committedEnemyCount } = __test;
  const team = [];
  for (let i = 1; i <= 12; i += 1) team.push({ championId: i });
  team.push({ championId: 0 }, null, "x", { championId: -3 });
  assert.strictEqual(_committedEnemyCount({ their_team: team }), 12);
  assert.strictEqual(__test._enemyRows({ their_team: team }).length, 5);
  assert.strictEqual(_committedEnemyCount({ their_team: "x" }), 0);
  assert.strictEqual(_committedEnemyCount(null), 0);
});

test("a capped grid names how many of the committed enemies it shows", () => {
  const roleless = fullRoster().map((c) => ({ ...c, role: "" }));
  const html = _gridHtml(roleless, 12);
  assert.match(html, /<div class="dsm-grid-title" aria-hidden="true">Enemy team - 5 of 12 shown<\/div>/);
  assert.match(html, /<ul class="dsm-grid-list" aria-label="Enemy team - 5 of 12 shown">/);
  assert.strictEqual(countCells(html), 5);
  const lane = _gridHtml(fullRoster(), 7);
  assert.match(lane, /aria-label="Enemy team - lane opponent marked - 5 of 7 shown"/);
});

test("a grid that shows every committed enemy says nothing new", () => {
  const roleless = fullRoster().map((c) => ({ ...c, role: "" }));
  for (const total of [undefined, null, 5, 4, 0, -1, 5.5, "12", NaN, Infinity]) {
    const html = _gridHtml(roleless, total);
    assert.match(html, /aria-label="Enemy team">/, String(total));
    assert.ok(!/ shown/.test(html), String(total));
  }
});

test("a changed committed count repaints the same grid", () => {
  _resetDsMatchup();
  const el = mount();
  const roleless = fullRoster().map((c) => ({ ...c, role: "" }));
  renderDsMatchup(el, null, roleless, 12);
  assert.match(el.innerHTML, /5 of 12 shown/);
  renderDsMatchup(el, null, roleless, 14);
  assert.match(el.innerHTML, /5 of 14 shown/);
  renderDsMatchup(el, null, roleless);
  assert.ok(!/ shown/.test(el.innerHTML));
});
