// web/js/panels/playstyle_labels.test.mjs
//
// Pure-logic tests for the playstyle-labels card. Run with `node --test`.
// Covers tag tone mapping, WR class, label chip (verdict tooltip), champion
// row, the labeled-only + sort + cap behavior, baseline chip, and the empty
// state, so a regression that leaks unlabeled noise or drops the honesty
// framing fails loudly.

import test from "node:test";
import assert from "node:assert";

import { __test } from "./playstyle_labels.js";

const {
  _tagTone, _wrClass, _labelChip, _champRow, playstyleLabelsHtml, _signature,
  _MAX_ROWS,
} = __test;

const PAYLOAD = {
  ok: true, n: 2966, overall_wr: 0.5162,
  baseline: { kills: 10.74, deaths: 9.71, assists: 18.45, kp: 61.33, kda_ratio: 3.41 },
  champions: [
    { champion_id: 18, champion_name: "Tristana", games: 151, wins: 90, wr: 0.5948, kda_cv: 0.799,
      labels: [{ tag: "high-variance", verdict: "coinflip games - swings hard", basis: "kda_cv", value: 0.799 }] },
    { champion_id: 67, champion_name: "Vayne", games: 193, wins: 109, wr: 0.5641, kda_cv: 0.616, labels: [] },
    { champion_id: 22, champion_name: "Ashe", games: 40, wins: 18, wr: 0.45, kda_cv: 0.5,
      labels: [{ tag: "death-averse", verdict: "dies less than your norm", basis: "deaths", value: 7.2 }] },
  ],
};

test("_tagTone: known verdict tags map to a tone; unknown -> dim", () => {
  assert.strictEqual(_tagTone("death-averse"), "pl-good");
  assert.strictEqual(_tagTone("high-variance"), "pl-bad");
  assert.strictEqual(_tagTone("solo-leaning"), "pl-dim");
  assert.strictEqual(_tagTone("nonsense"), "pl-dim");
});

test("_wrClass: >=50% good else bad", () => {
  assert.strictEqual(_wrClass(0.5948), "pl-good");
  assert.strictEqual(_wrClass(0.45), "pl-bad");
  assert.strictEqual(_wrClass(NaN), "pl-dim");
});

test("_labelChip: carries the tag text + verdict tooltip", () => {
  const html = _labelChip(PAYLOAD.champions[0].labels[0]);
  assert.match(html, /high-variance/);
  assert.match(html, /pl-bad/);
  assert.match(html, /title="coinflip games - swings hard"/);
});

test("_champRow: shows champ name, games, wr%, label chips", () => {
  const html = _champRow(PAYLOAD.champions[0]);
  assert.match(html, /Tristana/);
  assert.match(html, /151g/);
  assert.match(html, /59%/);
  assert.match(html, /high-variance/);
});

test("playstyleLabelsHtml: only labeled champs render, sorted by games desc", () => {
  const html = playstyleLabelsHtml(PAYLOAD);
  assert.match(html, /Tristana/);   // labeled
  assert.match(html, /Ashe/);       // labeled
  assert.doesNotMatch(html, /Vayne/); // no labels -> omitted
  // Tristana (151g) before Ashe (40g)
  assert.ok(html.indexOf("Tristana") < html.indexOf("Ashe"));
  assert.match(html, /your norm: 10\.7\/9\.7\//);  // baseline chip
  assert.match(html, /3\.41 KDA/);
  assert.match(html, /PLAYSTYLE/);
});

test("playstyleLabelsHtml: empty labeled set -> honest empty text, keeps baseline", () => {
  const html = playstyleLabelsHtml({ ok: true, n: 10, baseline: PAYLOAD.baseline, champions: [
    { champion_id: 1, champion_name: "Annie", games: 3, wr: 0.5, labels: [] },
  ] });
  assert.match(html, /No champion stands out/);
  assert.match(html, /your norm/);
});

test("playstyleLabelsHtml: caps at _MAX_ROWS and notes the remainder", () => {
  const many = { ok: true, n: 5000, baseline: PAYLOAD.baseline, champions: [] };
  for (let i = 0; i < _MAX_ROWS + 4; i++) {
    many.champions.push({ champion_id: i, champion_name: `C${i}`, games: 100 - i, wr: 0.5,
      labels: [{ tag: "death-prone", verdict: "v" }] });
  }
  const html = playstyleLabelsHtml(many);
  assert.match(html, /\+ 4 more labeled champions not shown/);
});

test("playstyleLabelsHtml: not-ok -> unavailable, never a raw error", () => {
  assert.match(playstyleLabelsHtml({ ok: false, error: "boom" }), /unavailable/);
  assert.doesNotMatch(playstyleLabelsHtml({ ok: false, error: "boom" }), /boom/);
});

test("_signature: stable on equal, changes when labels change", () => {
  const s1 = _signature(PAYLOAD);
  assert.strictEqual(s1, _signature(JSON.parse(JSON.stringify(PAYLOAD))));
  const mut = JSON.parse(JSON.stringify(PAYLOAD));
  mut.champions[0].labels.push({ tag: "kill-focused", verdict: "x" });
  assert.notStrictEqual(_signature(mut), s1);
  assert.strictEqual(_signature(null), "_empty");
});

// S144-U-423: every payload value goes through one reader, so a value that
// is not a number or not text never paints NaN, "[object Object]", a false
// count or a false win rate, and a null row never takes the card down.

const ROW = (over) => Object.assign({
  champion_id: 18, champion_name: "Tristana", games: 151, wins: 90, wr: 0.5948,
  labels: [{ tag: "high-variance", verdict: "coinflip games - swings hard" }],
}, over);

test("U-423 _champRow: a junk win rate is the dim '-', never NaN% or a false %", () => {
  for (const wr of ["abc", "", true, { x: 1 }, Infinity, -0.2, 1.5]) {
    const html = _champRow(ROW({ wr }));
    assert.doesNotMatch(html, /NaN|%/, `wr=${JSON.stringify(wr)}: ${html}`);
    assert.match(html, /class="pl-wr pl-dim">-</, `wr=${JSON.stringify(wr)}`);
  }
  // A numeric string is still read.
  assert.match(_champRow(ROW({ wr: "0.5948" })), /pl-wr pl-good">59%</);
  assert.strictEqual(_wrClass(""), "pl-dim");
  assert.strictEqual(_wrClass(true), "pl-dim");
  assert.strictEqual(_wrClass(null), "pl-dim");
});

test("U-423 _champRow: a junk games count paints '-', never 0g / -3g / a wrapped int", () => {
  for (const games of ["abc", -3, null, { x: 1 }]) {
    const html = _champRow(ROW({ games }));
    assert.match(html, /<span class="pl-games">-<\/span>/, `games=${JSON.stringify(games)}: ${html}`);
  }
  const big = _champRow(ROW({ games: 1e10 }));
  assert.match(big, /10000000000g/);
  assert.doesNotMatch(big, /1410065408/);
});

test("U-423 _champRow: a name that is not text never paints object text", () => {
  const html = _champRow(ROW({ champion_name: { x: 1 }, champion_id: { y: 2 } }));
  assert.doesNotMatch(html, /object Object|undefined|null/);
  assert.match(html, /<div class="pl-champ">-</);
  assert.match(_champRow(ROW({ champion_name: "", champion_id: 18 })), /pl-champ">18</);
});

test("U-423 labels: a junk or prototype-named tag never paints or leaks into class=", () => {
  const html = _champRow(ROW({ labels: [
    null, 7, { tag: { x: 1 }, verdict: "v" },
    { tag: "constructor", verdict: { x: 1 } },
    { tag: "__proto__" },
    { tag: "death-prone", verdict: "dies more" },
  ] }));
  assert.doesNotMatch(html, /object Object|native code|function|undefined/, html);
  assert.match(html, /class="pl-chip pl-dim">constructor</);
  assert.match(html, /class="pl-chip pl-bad" title="dies more">death-prone</);
  assert.strictEqual((html.match(/pl-chip /g) || []).length, 3, html);
  assert.strictEqual(_tagTone("constructor"), "pl-dim");
  assert.strictEqual(_tagTone("toString"), "pl-dim");
});

test("U-423 playstyleLabelsHtml: null / scalar rows and a non-list labels value are skipped, not thrown", () => {
  const p = { ok: true, n: 9, baseline: PAYLOAD.baseline, champions: [
    null, 7, "abc", ROW({ labels: "abc" }), ROW({ labels: [null] }),
    ROW({ champion_name: "Ashe", games: 40 }),
  ] };
  let html;
  assert.doesNotThrow(() => { html = playstyleLabelsHtml(p); });
  assert.strictEqual((html.match(/class="pl-row"/g) || []).length, 1, html);
  assert.match(html, /Ashe/);
  assert.doesNotThrow(() => playstyleLabelsHtml({ ok: true, champions: { length: 2 } }));
  assert.match(playstyleLabelsHtml({ ok: true, champions: "abc" }), /No champion stands out/);
});

test("U-423 playstyleLabelsHtml: junk baseline / n never paint NaN or a false count", () => {
  const html = playstyleLabelsHtml({ ok: true, n: "<b>9</b>",
    baseline: { kills: "abc", deaths: 9.7, assists: 18.4, kda_ratio: 3.41 },
    champions: [ROW()] });
  assert.doesNotMatch(html, /NaN|<b>|n=0/, html);
  assert.doesNotMatch(html, /your norm/, html);
  assert.match(html, /Self-relative labels over your own games - each champ/);
  const ok = playstyleLabelsHtml({ ok: true, n: 1e10, baseline: PAYLOAD.baseline, champions: [ROW()] });
  assert.match(ok, /\(n=10000000000\)/);
  assert.match(ok, /your norm: 10\.7\/9\.7\/18\.4 \(3\.41 KDA\)/);
  assert.doesNotMatch(playstyleLabelsHtml({ ok: true, baseline: "abc", champions: [] }), /your norm/);
});

test("U-423 playstyleLabelsHtml: one more champion is singular; junk games sort last", () => {
  const many = { ok: true, n: 5000, champions: [] };
  for (let i = 0; i < _MAX_ROWS + 1; i++) {
    many.champions.push(ROW({ champion_id: i, champion_name: `C${i}`, games: 100 - i }));
  }
  many.champions.push(ROW({ champion_id: 99, champion_name: "Junk", games: "abc" }));
  const html = playstyleLabelsHtml(many);
  assert.match(html, /\+ 2 more labeled champions not shown/);
  assert.doesNotMatch(html, /Junk/);
  many.champions.pop();
  assert.match(playstyleLabelsHtml(many), /\+ 1 more labeled champion not shown/);
});

test("U-423 _signature: a refetch that moves only a win rate, games, name or the norm repaints", () => {
  const base = JSON.parse(JSON.stringify(PAYLOAD));
  const s0 = _signature(base);
  const mods = [
    (p) => { p.champions[0].wr = 0.31; },
    (p) => { p.champions[0].games = 152; },
    (p) => { p.champions[0].champion_name = "Tristana2"; },
    (p) => { p.baseline.kills = 12.1; },
    (p) => { p.champions[0].labels[0].verdict = "other words"; },
  ];
  for (const m of mods) {
    const p = JSON.parse(JSON.stringify(PAYLOAD));
    m(p);
    assert.notStrictEqual(_signature(p), s0, m.toString());
  }
  assert.doesNotThrow(() => _signature({ ok: true, champions: [null] }));
});
