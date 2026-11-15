// web/js/panels/session_hygiene.test.mjs
//
// Pure-logic tests for the session-hygiene "Should I Queue" card. Run with
// `node --test`. Covers the readiness band, confidence chip, signed factor
// nudge (+/- sign + neutral band + "-" inert sentinel), the tilt strip, and
// the full card HTML so a regression that drops the honesty signals fails.

import test from "node:test";
import assert from "node:assert";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

import { __test } from "./session_hygiene.js";

const {
  _readinessClass, _confClass, _deltaClass, _fmtDelta, _factorRow, _tiltStrip,
  sessionHygieneHtml, _signature,
} = __test;

const PAYLOAD = {
  ok: true, n: 2963, overall_wr: 0.5157,
  readiness: {
    score: 62.0, confidence: "HIGH",
    factors: [
      { factor: "session_position", n: 529, delta_pts: 0.59, contributed: true, note: "next game is #1 this session" },
      { factor: "rust", n: 100, delta_pts: 5.97, contributed: true, note: "63.7h since last game" },
      { factor: "hour", n: 103, delta_pts: -3.13, contributed: true, note: "local hour 14" },
      { factor: "weekday", n: 26, delta_pts: 0.0, contributed: false, note: "" },
    ],
  },
  wr_by_session_position: [
    { position: 1, label: "1", wr: 0.52, games: 529 },
    { position: 8, label: "8+", wr: 0.49, games: 811 },
  ],
};

test("_readinessClass: bands the 0-100 readiness", () => {
  assert.strictEqual(_readinessClass(62), "sh-good");
  assert.strictEqual(_readinessClass(55), "sh-good");
  assert.strictEqual(_readinessClass(50), "sh-even");
  assert.strictEqual(_readinessClass(45), "sh-bad");
  assert.strictEqual(_readinessClass(NaN), "sh-dim");
});

test("_confClass: HIGH/MED/LOW distinct", () => {
  assert.strictEqual(_confClass("HIGH"), "sh-conf-high");
  assert.strictEqual(_confClass("MED"), "sh-conf-med");
  assert.strictEqual(_confClass("LOW"), "sh-conf-low");
});

test("_deltaClass: colors only past +/-2pt, neutral near zero", () => {
  assert.strictEqual(_deltaClass(5.97), "sh-good");
  assert.strictEqual(_deltaClass(-3.13), "sh-bad");
  assert.strictEqual(_deltaClass(0.59), "sh-dim");
  assert.strictEqual(_deltaClass(-1.0), "sh-dim");
});

test("_fmtDelta: signed one-decimal", () => {
  assert.strictEqual(_fmtDelta(5.97), "+6.0");
  assert.strictEqual(_fmtDelta(-3.13), "-3.1");
  assert.strictEqual(_fmtDelta(0), "+0.0");
});

test("_factorRow: contributed shows signed pt + n; inert shows '-' + no data", () => {
  const live = _factorRow(PAYLOAD.readiness.factors[1]);   // rust +5.97
  assert.match(live, /Rust/);
  assert.match(live, /\+6\.0pt/);
  assert.match(live, /n=100/);
  assert.doesNotMatch(live, /is-inert/);
  const inert = _factorRow(PAYLOAD.readiness.factors[3]);   // weekday, contributed=false
  assert.match(inert, /is-inert/);
  assert.match(inert, />-</);
  // S144-U-469: a bucket that holds games is never "no data"; with no
  // trust floor to name (or a count at or past it) it reads "not counted".
  assert.match(inert, />n=26, not counted</);
  assert.doesNotMatch(inert, /no data/);
});

// S144-U-469: core/session_hygiene.py `_readiness` leaves a factor out
// (contributed=false) whenever its bucket holds fewer than min_games (5)
// games, so an inert row with games in its bucket names the count and the
// floor; only an empty or unreadable count reads "no data".
test("_factorRow: inert names its games and the floor, never a false no data", () => {
  const f = (n) => ({ factor: "rust", n, delta_pts: 0.0, contributed: false, note: "0.4h since last game" });
  assert.match(_factorRow(f(3), 5), /<span class="sh-factor-n">n=3, need 5<\/span>/);
  assert.match(_factorRow(f(1), 5), />n=1, need 5</);
  assert.match(_factorRow(f(0), 5), />no data</);
  assert.match(_factorRow(f(null), 5), />no data</);
  assert.match(_factorRow(f("x"), 5), />no data</);
  assert.match(_factorRow(f(3), null), />n=3, not counted</);
  assert.match(_factorRow(f(7), 5), />n=7, not counted</);
  for (const n of [3, 1]) assert.doesNotMatch(_factorRow(f(n), 5), /no data/);
});

test("sessionHygieneHtml: the inert floor is the payload's min_games", () => {
  const p = {
    ok: true, n: 6, overall_wr: 0.625, min_games: 5,
    readiness: { score: 50.0, confidence: "MED", state: "green", flags: [],
      factors: [
        { factor: "rust", n: 3, delta_pts: 0.0, contributed: false, note: "0.4h since last game" },
        { factor: "hour", n: 0, delta_pts: 0.0, contributed: false, note: "local hour 15" },
        { factor: "weekday", n: 6, delta_pts: 0.0, contributed: true, note: "Sat" },
      ] },
    wr_by_session_position: [],
  };
  const html = sessionHygieneHtml(p);
  assert.match(html, />n=3, need 5</);
  assert.match(html, />no data</);
  assert.match(html, />\+0\.0pt<span class="sh-factor-n">n=6</);
  for (const junk of [null, "5", 0, -1, 2.5, true, {}, 1e9]) {
    const h = sessionHygieneHtml({ ...p, min_games: junk });
    assert.match(h, />n=3, not counted</, String(junk));
  }
});

test("_tiltStrip: renders a column per position with win% + label", () => {
  const html = _tiltStrip(PAYLOAD.wr_by_session_position);
  assert.match(html, /height:52%/);   // 0.52 -> 52
  assert.match(html, /height:49%/);
  assert.match(html, />8\+</);
});

test("_tiltStrip: null wr -> dim, no bar, '-' in title", () => {
  const html = _tiltStrip([{ position: 3, label: "3", wr: null, games: 0 }]);
  assert.match(html, /sh-dim/);
  assert.match(html, /height:0%/);
});

test("sessionHygieneHtml: score, /100, conf chip, factors, tilt, caption", () => {
  const html = sessionHygieneHtml(PAYLOAD);
  assert.match(html, /SHOULD I QUEUE/);
  assert.match(html, />62</);
  assert.match(html, /\/100/);
  assert.match(html, /sh-conf sh-conf-high/);
  assert.match(html, /Rust/);
  assert.match(html, /Win % by game #/);
  assert.match(html, /51\.6%/);      // overall_wr baseline in caption
});

test("sessionHygieneHtml: not-ok -> unavailable, never a raw error", () => {
  assert.match(sessionHygieneHtml({ ok: false, error: "boom" }), /unavailable/);
  assert.doesNotMatch(sessionHygieneHtml({ ok: false, error: "boom" }), /boom/);
});

// ---- Y-04 "unknown is not neutral" (external reference O + Q) -------------

const UNKNOWN = {
  ok: true, n: 0, overall_wr: 0.5,
  readiness: {
    score: null, confidence: "LOW",
    factors: [
      { factor: "session_position", n: 0, delta_pts: 0.0, contributed: false, note: "next game is #1 this session" },
      { factor: "rust", n: 0, delta_pts: 0.0, contributed: false, note: "no prior game" },
    ],
    context: {},
    state: "unknown", flags: [],
    basis: "Unknown: no context bucket has >= 5 games yet, so there is no readiness read.",
  },
  wr_by_session_position: [],
};

const FLAGGED = JSON.parse(JSON.stringify(PAYLOAD));
FLAGGED.readiness.score = 58.0;
FLAGGED.readiness.state = "yellow";
FLAGGED.readiness.basis = "Based on 3 of 4 context factors with >= 5 games.";
FLAGGED.readiness.flags = [
  { flag: "loss_streak", kind: "override", n: 206, delta_pts: -4.35,
    note: "4 straight losses this session; your WR after 3+ straight losses in a session has been 4.4 pts lower (n=206)" },
];

test("_readinessClass: null score is dim, never the Number(null)=0 'bad' band", () => {
  assert.strictEqual(_readinessClass(null), "sh-dim");
  assert.strictEqual(_readinessClass(undefined), "sh-dim");
});

test("sessionHygieneHtml: unknown state -> '-' score + basis line, never 0/100", () => {
  const html = sessionHygieneHtml(UNKNOWN);
  assert.doesNotMatch(html, />0<span class="sh-score-max">/);
  assert.match(html, /sh-score sh-dim">-<span class="sh-score-max">/);
  assert.match(html, /sh-state sh-state-unknown/);
  assert.match(html, /no context bucket has &gt;= 5 games/);
  assert.match(html, /class="sh-basis"/);
});

test("sessionHygieneHtml: no reflow - unknown and known render the same skeleton", () => {
  const skel = (h) => (h.match(/class="sh-[a-z-]+/g) || [])
    .filter((c) => /sh-(head|score|state|conf|basis|flags|factors|tilt-wrap|caption)\b/.test(c)
      && !/sh-score-max/.test(c))
    .map((c) => c.replace(/^class="/, ""));
  const known = skel(sessionHygieneHtml(PAYLOAD));
  const unknown = skel(sessionHygieneHtml(UNKNOWN));
  assert.deepStrictEqual(unknown, known);
});

test("sessionHygieneHtml: flags render as odds-shift lines; none -> placeholder", () => {
  const html = sessionHygieneHtml(FLAGGED);
  assert.match(html, /sh-state sh-state-yellow/);
  assert.match(html, /4\.4 pts lower/);
  assert.match(html, /sh-flag is-override/);
  const none = sessionHygieneHtml(PAYLOAD);
  assert.match(none, /class="sh-flags"/);
  assert.match(none, /No flags/);
});

test("sessionHygieneHtml: legacy payload without state still renders a light", () => {
  const html = sessionHygieneHtml(PAYLOAD);   // no state / flags / basis keys
  assert.match(html, />62</);
  assert.match(html, /sh-state sh-state-green/);
});

// S144-U-469: the fixture carries the route's read of its own six games
// (pinned against core.session_hygiene by
// tests/snapshot_panels/test_session_hygiene_mock_fixture_shape.py), so the
// unknown branch is driven here by nulling its score and state.
test("ui_mock session.json: the six-game read renders, and its unknown twin renders '-'", () => {
  const p = fileURLToPath(new URL("../../data/ui_mock/session.json", import.meta.url));
  const mock = JSON.parse(readFileSync(p, "utf8")).session_hygiene;
  assert.ok(mock, "session.json must carry a session_hygiene payload");
  assert.strictEqual(mock.n, 6);
  assert.strictEqual(mock.readiness.context.next_position, 7);
  const html = sessionHygieneHtml(mock);
  assert.match(html, /sh-score sh-even">50</);
  assert.match(html, /sh-state-green/);
  assert.match(html, />n=3, need 5</);
  const twin = JSON.parse(JSON.stringify(mock));
  twin.readiness.score = null;
  twin.readiness.state = "unknown";
  const unk = sessionHygieneHtml(twin);
  assert.match(unk, /sh-state-unknown/);
  assert.match(unk, /sh-score sh-dim">-</);
});

test("_signature: null score and state participate (unknown != 0)", () => {
  const zero = JSON.parse(JSON.stringify(UNKNOWN));
  zero.readiness.score = 0; zero.readiness.state = "yellow";
  assert.notStrictEqual(_signature(UNKNOWN), _signature(zero));
  assert.notStrictEqual(_signature(FLAGGED), _signature(PAYLOAD));
});

test("_signature: stable on equal, changes when a factor flips inert", () => {
  const s1 = _signature(PAYLOAD);
  assert.strictEqual(s1, _signature(JSON.parse(JSON.stringify(PAYLOAD))));
  const flip = JSON.parse(JSON.stringify(PAYLOAD));
  flip.readiness.factors[0].contributed = false;
  assert.notStrictEqual(_signature(flip), s1);
  assert.strictEqual(_signature(null), "_empty");
});

// ---- S144-U-424: junk payload values paint no false value ------------------
// Every value goes through one reader (_finite / _count / _text / _list /
// _isRow / _wr / _score), the playstyle_labels.js U-423 pattern.

const JUNK = {
  ok: true, n: "<b>9</b>", overall_wr: "abc",
  readiness: {
    score: true, confidence: { x: 1 }, state: { x: 1 }, basis: { x: 1 },
    factors: [
      null, 7,
      { factor: { x: 1 }, n: 5, delta_pts: 3, contributed: true },
      { factor: "constructor", n: 1e10, delta_pts: "abc", contributed: true, note: { x: 1 } },
      { factor: "rust", n: -3, delta_pts: -0.04, contributed: true, note: "0.4h since last game" },
      { factor: "hour", n: "abc", delta_pts: 4, contributed: "false" },
    ],
    flags: [null, { note: { x: 1 }, flag: { x: 1 }, kind: "override" },
            { flag: "loss_streak", kind: "override", note: { x: 1 } }],
  },
  wr_by_session_position: [
    null, 3,
    { position: 1, label: { x: 1 }, wr: true, games: 1e10 },
    { position: 2, label: "2", wr: 5, games: "abc" },
    { position: 3, label: "3", wr: "0.5", games: 1 },
  ],
};

test("U-424: junk values never paint NaN, object text, wrapped counts or function source", () => {
  const html = sessionHygieneHtml(JUNK);
  for (const bad of ["NaN", "object Object", "OBJECT OBJECT", "1410065408",
    "undefined", "null", "native code", "<b>", "abc", "Infinity"]) {
    assert.ok(!html.includes(bad), `${bad} in ${html}`);
  }
});

test("U-424: a score that is not a finite 0..100 number is unknown, never 1/100 or 0/100", () => {
  for (const score of [true, "", "abc", 150, -1, { x: 1 }, Infinity]) {
    const p = JSON.parse(JSON.stringify(PAYLOAD));
    p.readiness.score = score;
    const html = sessionHygieneHtml(p);
    assert.match(html, /sh-score sh-dim">-<span class="sh-score-max">/, String(score));
    assert.match(html, /sh-state-unknown/, String(score));
  }
  const s = JSON.parse(JSON.stringify(PAYLOAD));
  s.readiness.score = "62";
  assert.match(sessionHygieneHtml(s), /sh-score sh-good">62</);
  assert.strictEqual(_readinessClass(true), "sh-dim");
  assert.strictEqual(_readinessClass(""), "sh-dim");
  assert.strictEqual(_readinessClass(150), "sh-dim");
});

test("U-424: unreadable confidence reads LOW, never object text", () => {
  for (const c of [{ x: 1 }, "abc", 7]) {
    const p = JSON.parse(JSON.stringify(PAYLOAD));
    p.readiness.confidence = c;
    assert.match(sessionHygieneHtml(p), /sh-conf sh-conf-low" [^>]*>LOW</, String(c));
  }
  const m = JSON.parse(JSON.stringify(PAYLOAD));
  m.readiness.confidence = "med";
  assert.match(sessionHygieneHtml(m), /sh-conf sh-conf-med" [^>]*>MED</);
});

test("U-424: factor rows - own-key label, nameless and non-object rows skipped, junk delta and n", () => {
  const html = sessionHygieneHtml(JUNK);
  const rows = html.match(/<div class="sh-factor[ "]/g) || [];
  assert.strictEqual(rows.length, 3);       // constructor, rust, hour
  assert.match(html, /sh-factor-name">constructor</);
  // junk delta on a live row: "-" dim, no "pt", n read by _count (no | 0 wrap)
  assert.match(html, /sh-factor-val sh-dim">-<span class="sh-factor-n">n=10000000000</);
  // -0.04 rounds to zero: "+0.0pt", never "-0.0pt"; n=-3 is unreadable
  assert.match(html, /sh-factor-val sh-dim">\+0\.0pt<span class="sh-factor-n">n=-</);
  // contributed must be true, not a truthy string
  assert.match(html, /sh-factor is-inert"><div class="sh-factor-name">Time of day/);
  assert.strictEqual(_fmtDelta("abc"), "-");
  assert.strictEqual(_fmtDelta(true), "-");
  assert.strictEqual(_fmtDelta(-0.04), "+0.0");
  assert.strictEqual(_deltaClass(true), "sh-dim");
});

test("U-424: tilt strip skips non-object rows, reads wr 0..1 only, counts games honestly", () => {
  const html = _tiltStrip(JUNK.wr_by_session_position);
  const cols = html.match(/class="sh-tilt-col"/g) || [];
  assert.strictEqual(cols.length, 3);
  assert.match(html, /title="game #1: - over 10000000000 games"/);
  assert.match(html, /title="game #2: -, games not available"/);
  assert.match(html, /title="game #3: 50% over 1 game"/);
  assert.match(html, /sh-tilt-label">1</);
  assert.doesNotMatch(html, /height:100%|height:500%/);
  assert.strictEqual(_tiltStrip("abc"), _tiltStrip([]));
  assert.strictEqual(_tiltStrip({ x: 1 }), _tiltStrip([]));
});

test("U-424: flags skip null and textless rows; caption drops unreadable baseline and n", () => {
  const html = sessionHygieneHtml(JUNK);
  const flags = html.match(/<div class="sh-flag[ "][^>]*>[^<]*</g) || [];
  assert.deepStrictEqual(flags, ['<div class="sh-flag is-override">loss_streak<']);
  assert.match(html, /signed nudge off your baseline over your own games - a lean/);
  assert.match(html, /sh-basis">Unknown: not enough games/);
  const none = JSON.parse(JSON.stringify(PAYLOAD));
  none.readiness.flags = [null, { flag: { x: 1 } }];
  assert.match(sessionHygieneHtml(none), /No flags/);
  for (const v of ["abc", { x: 1 }]) {
    const p = JSON.parse(JSON.stringify(PAYLOAD));
    p.readiness.factors = v; p.wr_by_session_position = v; p.readiness.flags = v;
    const h = sessionHygieneHtml(p);
    assert.doesNotMatch(h, /class="sh-factor[ "]/);
    assert.doesNotMatch(h, /class="sh-tilt-col"/);
    assert.match(h, /No flags/);
  }
  assert.doesNotThrow(() => sessionHygieneHtml({ ok: true, readiness: "abc" }));
});

test("U-424: the repaint key is the painted card - a refetch moving only a shown value repaints", () => {
  const s1 = _signature(FLAGGED);
  const moves = [
    (p) => { p.overall_wr = 0.53; },
    (p) => { p.wr_by_session_position[0].wr = 0.6; },
    (p) => { p.wr_by_session_position[1].games = 900; },
    (p) => { p.readiness.factors[1].n = 101; },
    (p) => { p.readiness.factors[1].note = "70.1h since last game"; },
    (p) => { p.readiness.basis = "Based on 4 of 4 context factors."; },
    (p) => { p.readiness.flags[0].note = "5 straight losses"; },
  ];
  for (const mv of moves) {
    const p = JSON.parse(JSON.stringify(FLAGGED));
    mv(p);
    assert.notStrictEqual(_signature(p), s1, mv.toString());
  }
  assert.doesNotThrow(() => _signature(JUNK));
});
