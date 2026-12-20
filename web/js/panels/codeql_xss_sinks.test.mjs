// web/js/panels/codeql_xss_sinks.test.mjs
//
// PUBREPO 1g (CodeQL, JavaScript half): js/xss alerts 6-10. The dashboard
// WebSocket payload (main.js onmessage -> JSON.parse) reaches these innerHTML
// builders; every interpolated payload field must be escaped. Run with
// `node --test` (gated by tests/test_web_panels_node_suite.py).
//
// Own file because it installs a richer DOM shim than
// codeql_js_hardening.test.mjs: getElementById hands back one stub element
// per id so the render functions can write innerHTML we then read back.

import test from "node:test";
import assert from "node:assert";
import { readFileSync } from "node:fs";

class StubEl {
  constructor(tag) {
    this.tagName = tag; this.innerHTML = ""; this.textContent = ""; this.hidden = true;
    this.children = []; this.className = ""; this.dataset = {}; this.style = {};
    const set = new Set();
    this.classList = {
      add: (c) => set.add(c), remove: (c) => set.delete(c),
      toggle: (c, on) => (on ? set.add(c) : set.delete(c)), contains: (c) => set.has(c),
    };
  }
  appendChild(c) { this.children.push(c); return c; }
  addEventListener() {}
  setAttribute() {}
  querySelectorAll() { return []; }
}
const ELS = new Map();
globalThis.document = {
  getElementById: (id) => { if (!ELS.has(id)) ELS.set(id, new StubEl("div")); return ELS.get(id); },
  createElement: (tag) => new StubEl(tag),
  querySelector: () => null,
  querySelectorAll: () => [],
  addEventListener: () => {},
  dispatchEvent: () => {},
};

const { escHtml } = await import("../lib/helpers.js");
const XSS = "<img src=x onerror=alert(1)>";
const XSS_ESC = "&lt;img src=x onerror=alert(1)&gt;";
const RAW = /<img src=x|<IMG SRC=X|" onmouseover="/;

// ---------------------------------------------------------------------------
// Alert 6: `renderAugmentReco` (augment_reco.js) - r.score and r.n_own went into the row HTML
// unescaped.
// ---------------------------------------------------------------------------
const { renderAugmentReco, _resetAugmentRecoSig } = await import("./augment_reco.js");

test("augment_reco escapes the score and sample-size fields", () => {
  _resetAugmentRecoSig();
  renderAugmentReco({ aug_reco: [{ id: 1, name: "Ok", rarity: "gold", score: XSS, n_own: XSS,
    own_wr: 0.5, ext_wr: 0.4, syn: 0 }] });
  const html = document.getElementById("ib-aug-reco-list").innerHTML;
  assert.doesNotMatch(html, RAW, html);
  // Since S144-T-1870 a non-number score / sample size is junk and never
  // rendered at all (score "-", n=?), which is stricter than escaping it.
  assert.ok(!html.includes(XSS_ESC), html);
  // s189-S4: the row is an ARIA table row; the cells carry no title tooltips.
  assert.ok(html.includes('class="ar-score" role="cell">-</span>'), html);
  assert.ok(html.includes('<span class="ar-n-val">n=?</span>'), html);
});

test("augment_reco renders well-formed numbers exactly as before", () => {
  _resetAugmentRecoSig();
  renderAugmentReco({ aug_reco: [{ id: 2, name: "Ok", rarity: "gold", score: 0.731, n_own: 12,
    own_wr: 0.5, ext_wr: 0.4, syn: 0.02 }] });
  const html = document.getElementById("ib-aug-reco-list").innerHTML;
  assert.ok(html.includes('class="ar-score" role="cell">0.731</span>'), html);
  assert.ok(html.includes('<span class="ar-n-val">n=12</span>'), html);
});

// ---------------------------------------------------------------------------
// Alert 7: `_bandDots` (coach_choices.js) - the confidence band went raw into a class
// and a title attribute.
// ---------------------------------------------------------------------------
const { _internals } = await import("./coach_choices.js");

test("coach_choices confidence band cannot break out of its attributes", () => {
  const html = _internals._chipHtml({ key: "A", label: "Contest", confidence: 'high" onmouseover="alert(1)' });
  assert.doesNotMatch(html, RAW, html);
  const dots = _internals._bandDots(XSS);
  assert.doesNotMatch(dots, RAW, dots);
});

test("coach_choices band dots are unchanged for the real bands", () => {
  assert.strictEqual(_internals._bandDots("high"),
    '<span class="rc-band rc-band-high" title="confidence: high">' +
    '<span class="rc-band-dot filled"></span><span class="rc-band-dot filled"></span>' +
    '<span class="rc-band-dot filled"></span></span>');
});

// ---------------------------------------------------------------------------
// Alerts 8-10: champ_select.js `_csvArenaPaneHtml`, `_csvBenchHtml` (via
// the bench strip) and `_csvRenderEnemiesArena`. champ_select.js is not
// importable in node (it pulls the whole view graph), so - as the repo's other
// champ_select guards do - the three builders are extracted from the source by
// balanced braces and run against stubs.
// ---------------------------------------------------------------------------
const CS_SRC = readFileSync(new URL("./champ_select.js", import.meta.url), "utf8");

function fnSpan(name) {
  const i = CS_SRC.indexOf(`function ${name}(`);
  assert.ok(i >= 0, `${name} not found in champ_select.js`);
  const j = CS_SRC.indexOf("{", CS_SRC.indexOf(")", i));
  let depth = 0;
  for (let k = j; k < CS_SRC.length; k++) {
    const c = CS_SRC[k];
    if (c === "{") depth++;
    else if (c === "}") { depth--; if (depth === 0) return CS_SRC.slice(i, k + 1); }
  }
  throw new Error(`unbalanced ${name}`);
}

// A top-level `const <name> = ...;` statement of champ_select.js, verbatim.
function constLine(name) {
  const i = CS_SRC.indexOf(`const ${name} = `);
  assert.ok(i >= 0, `${name} not found in champ_select.js`);
  return CS_SRC.slice(i, CS_SRC.indexOf(";\n", i) + 1);
}

function loadBuilders(byId) {
  const CHAMPS = { version: "testver", byId };
  // RM-1202: the arena pane reads its round through _csvAugRoundTier and
  // re-applies the stored pick from _CSV_ARENA_AUG_PICK, so both come from
  // the source too.
  // S144-U-327: since S144-U-318 the builders name a champion through
  // _csChampLabel (champDisplayName over _csChampName), so it comes from the
  // source too; champDisplayName is stubbed to its id fallback (the real one
  // returns the id for an index carrying no display name).
  // S144-U-370: since S144-U-334 every champion icon src comes from
  // _csChampImg, which reduces the index name and the version to an id token
  // (_csvIdToken), so both come from the source too.
  // S144-U-475 / S144-U-476: both Arena builders read a cell's lock through
  // _csvArenaRowsByCell / _csvArenaCellLocked (over _csvCellLocked and
  // _csvPosInt), and the enemy card head through _csvArenaTeamLabel, so those
  // come from the source too.
  // S144-U-708: the portrait onerror (_CSV_PORTRAIT_FALLBACK, S144-U-704) and
  // the unknown-champion label (_CSV_UNKNOWN_CHAMP) are read by the bench and
  // both Arena builders, so they come from the source too (this file was red
  // 6 of 10 at the prior lane tip: _CSV_PORTRAIT_FALLBACK not defined).
  // S144-U-1113: the bench strip asks _csvCompVerdictNow which verdict is
  // about this comp, so that and its key come from the source too.
  const body = [constLine("_CSV_AUG_TIERS"), constLine("_CSV_ARENA_AUG_PICK"),
    constLine("_CSV_ARENA_NAMELESS"), constLine("_CSV_PORTRAIT_FALLBACK"),
    constLine("_CSV_UNKNOWN_CHAMP"), fnSpan("_csvPosInt"), fnSpan("_csvCellLocked"),
    fnSpan("_csvStr"),
    fnSpan("_csvArenaRowsByCell"), fnSpan("_csvArenaCellLocked"),
    fnSpan("_csvArenaTeamLabel"),
    fnSpan("_csChampLabel"), fnSpan("_csChampImg"), fnSpan("_csvIdToken"),
    fnSpan("_csvAugRoundTier"), fnSpan("_csvCompVerdictNow"), fnSpan("_csvCompVerdictKey"),
    fnSpan("_csvBenchHtml"), fnSpan("_csvArenaPaneHtml"),
    fnSpan("_csvRenderEnemiesArena")].join("\n");
  const factory = new Function(
    "escHtml", "CHAMPS", "_csChampName", "_csvCompVerdictHtml", "_CSV_COMPVERDICT",
    "_csvNormChampName", "document", "champDisplayName",
    body + "\nreturn { _csvBenchHtml, _csvArenaPaneHtml, _csvRenderEnemiesArena };");
  return factory(
    escHtml, CHAMPS,
    (cid) => (cid && CHAMPS.byId[String(cid)]) || "",
    () => "",
    { key: "", data: null, want: "" },
    (s) => String(s || "").toLowerCase().replace(/[^a-z0-9]/g, ""),
    globalThis.document,
    (id) => (typeof id === "string" ? id : ""));
}

test("champ_select bench strip escapes the champion id and name", () => {
  const b = loadBuilders({ 145: "Kaisa", 666: XSS });
  const html = b._csvBenchHtml({ bench: ['1"><img src=x onerror=alert(1)>', 666] });
  assert.doesNotMatch(html, RAW, html);
  assert.ok(!html.includes('1"><img'), html);
  assert.ok(html.includes('data-bench-id="1&quot;&gt;&lt;img src=x onerror=alert(1)&gt;"'), html);
});

test("champ_select bench strip is unchanged for a real champion", () => {
  const b = loadBuilders({ 145: "Kaisa" });
  const html = b._csvBenchHtml({ bench: [145] });
  assert.ok(html.includes('data-bench-id="145" data-bench-name="Kaisa" title="Swap to Kaisa"'), html);
  // S144-U-704: a bench portrait that fails to load draws the "?" a missing
  // URL draws (_CSV_PORTRAIT_FALLBACK), not an empty tile.
  assert.ok(html.includes('<img src="/data/ddragon/testver/img/champion/Kaisa.png" alt="Kaisa" ' +
    "onerror=\"this.replaceWith('?')\">"), html);
});

// S144-U-708: a bench id the index lacks is named "Unknown champion" to a
// reader; the internal "cid:<n>" token stays in the data attribute only.
test("champ_select bench strip names an id the index lacks as Unknown champion", () => {
  const b = loadBuilders({ 145: "Kaisa" });
  const html = b._csvBenchHtml({ bench: [9999] });
  assert.ok(html.includes('aria-label="Swap to Unknown champion"'), html);
  assert.ok(html.includes('title="Swap to Unknown champion"'), html);
  assert.ok(!/(title|alt|aria-label)="[^"]*cid:/.test(html), html);
});

test("champ_select arena pane escapes names, augments and the round tier", () => {
  const b = loadBuilders({ 145: "Kaisa", 666: XSS });
  const cs = {
    arena_teams: [{ is_me: true, cells: [{ championId: 666, summonerName: "me", completed: true },
                                         { championId: 145 }] }],
    augments: { my_slots: [{ tier: "silver", id: 5, name: XSS }],
                options: [{ id: XSS, name: XSS, blurb: XSS, tier: XSS }],
                current_round: "<img src=x onerror=alert(2)>" },
  };
  const html = b._csvArenaPaneHtml(cs, 666, "me");
  assert.doesNotMatch(html, RAW, html);
  // Since RM-1202 the round label is one of the three known tiers
  // (_csvAugRoundTier), so a hostile current_round never reaches the markup:
  // it reads as the first round.
  assert.ok(html.includes("SILVER round . pick one"), html);
  assert.ok(!html.includes("ONERROR=ALERT(2)"), html);
});

// S144-U-1066: the duo label is read from the my_team row of the same cell.
test("champ_select arena pane escapes a label read from the team row", () => {
  const b = loadBuilders({ 145: "Kaisa" });
  const pane = (summonerName) => b._csvArenaPaneHtml({
    arena_teams: [{ is_me: true, cells: [{ cellId: 4, championId: 145 }] }],
    my_team: [{ cellId: 4, championId: 145, summonerName }], augments: {} }, 145, "me");
  const html = pane("<b>x</b>");
  assert.ok(html.includes('<div class="csv-duo-cell-summ">&lt;b&gt;x&lt;/b&gt;</div>'), html);
  assert.ok(pane({}).includes('<div class="csv-duo-cell-summ">-</div>'));
});

test("champ_select arena pane is unchanged for a real roster", () => {
  const b = loadBuilders({ 145: "Kaisa" });
  const html = b._csvArenaPaneHtml({ arena_teams: [{ is_me: true, cells: [{ championId: 145 }] }],
    augments: { my_slots: [], options: [], current_round: "gold" } }, 145, "me");
  assert.ok(html.includes('<div class="csv-duo-cell-name">Kaisa</div>'), html);
  assert.ok(html.includes("GOLD round . pick one"), html);
});

test("champ_select arena enemies escape the team label and champion name", () => {
  const b = loadBuilders({ 666: XSS });
  b._csvRenderEnemiesArena({ arena_teams: [{ is_me: false, label: XSS,
    cells: [{ championId: 666, completed: true }] }] }, 0);
  const list = document.getElementById("csv-enemies-list");
  assert.strictEqual(list.children.length, 5);
  for (const li of list.children) assert.doesNotMatch(li.innerHTML, RAW, li.innerHTML);
  assert.ok(list.children[0].innerHTML.includes(`<div class="csv-arena-team-head">${XSS_ESC}</div>`));
  assert.ok(list.children[1].innerHTML.includes('<div class="csv-arena-team-head">TEAM 3</div>'));
});

// S144-U-476: the head now reads the shaper's `name` first, so that is the
// sink a hostile LCU subteam name reaches.
test("champ_select arena enemies escape the sub-team name", () => {
  const b = loadBuilders({ 145: "Kaisa" });
  const list = document.getElementById("csv-enemies-list");
  // The stub's innerHTML = "" does not drop children; start empty.
  list.children = [];
  b._csvRenderEnemiesArena({ arena_teams: [{ is_me: false, id: 4, name: XSS,
    cells: [{ cellId: 2, championId: 145 }] }] }, 0);
  assert.strictEqual(list.children.length, 5);
  for (const li of list.children) assert.doesNotMatch(li.innerHTML, RAW, li.innerHTML);
  assert.ok(list.children[0].innerHTML.includes(`<div class="csv-arena-team-head">${XSS_ESC}</div>`));
});
