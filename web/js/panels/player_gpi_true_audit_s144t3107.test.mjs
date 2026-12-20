// web/js/panels/player_gpi_true_audit_s144t3107.test.mjs
//
// s144 true-audit of the GPI radar (player_gpi.js). Drives the exported
// fetch / render functions with a stubbed fetch and document and a mocked
// clock. Synthetic payloads only (RM-906).
//
// S144-T-3107: the repaint signature left out most of what the card paints
//   (game count, window, confidence, tip, champion pool, reference label), so
//   a refresh that moved only those kept the old text on screen.
// S144-T-3108: a champion whose profile failed lost the champion picker it
//   was picked in, so no other champion could be picked from there.
// S144-T-3109: one null entry in a list threw out of the render; a score with
//   no reading painted as a real "0"; an answer with no axes read "not enough
//   games yet - 40/10".
// S144-T-3110: an answer stamped after now (the clock stepped back) was never
//   refreshed until the clock caught up.
// S144-T-3111: the reference and last-game legends showed with no matching
//   shape on the radar.

import test from "node:test";
import assert from "node:assert";

import {
  fetchPlayerProfile, getCachedPlayerProfile, renderPlayerGpi, showPlayerGpi,
  _resetPlayerGpi, __test,
} from "./player_gpi.js";

const KEYS = ["aggression", "farming", "vision", "objectives", "survival",
  "tempo", "versatility", "consistency"];
const axis = (key, score) => ({ key, label: key.toUpperCase(), score });
const axes = (score = 50) => KEYS.map((k) => axis(k, score));

function body(over) {
  return {
    ok: true, mode: "sr", champion: null, n_games: 40, window: 20,
    min_games: 10, confidence: "high", axes: axes(), overall: 50,
    weakest_axis: "vision", tip: "Place more wards.",
    this_match: {
      match_id: "M1", champion_id: 1, game_creation_ts: null,
      axes: KEYS.map((k, i) => ({ key: k, score: i < 6 ? 70 : null })),
    },
    reference: {
      label: "winning games", n: 12,
      axes: KEYS.map((k) => ({ key: k, score: 60 })),
    },
    champions: [{ champion_id: 1, n_games: 9 }, { champion_id: 2, n_games: 4 }],
    ...over,
  };
}

function mount() {
  let html = "";
  return {
    id: "player-gpi-panel", hidden: true, dataset: {}, writes: 0, attrs: {},
    get innerHTML() { return html; },
    set innerHTML(v) { html = v; this.writes += 1; },
    setAttribute(k, v) { this.attrs[k] = v; },
    removeAttribute(k) { delete this.attrs[k]; },
    addEventListener() {},
  };
}

function paint(payload) {
  _resetPlayerGpi();
  const el = mount();
  renderPlayerGpi(el, payload, "sr", "");
  return el;
}

// Paint `first`, then `second` on the same mount.
function repaint(first, second) {
  const el = paint(first);
  renderPlayerGpi(el, second, "sr", "");
  return el;
}

const count = (el, s) => el.innerHTML.split(s).length - 1;

function withNull(list) {
  return [null, ...list];
}

// answers: url -> body | null (a 503).
function stubFetch(t, answer) {
  const urls = [];
  const prev = globalThis.fetch;
  t.after(() => { globalThis.fetch = prev; _resetPlayerGpi(); });
  globalThis.fetch = (url) => {
    urls.push(String(url));
    const b = answer(String(url));
    return Promise.resolve(b === null
      ? { ok: false, status: 503, body: null }
      : { ok: true, status: 200, json: () => Promise.resolve(b) });
  };
  return urls;
}

async function flush() {
  for (let i = 0; i < 20; i += 1) await Promise.resolve();
}

// --- S144-T-3107 -----------------------------------------------------------

const MOVED = [
  ["the game count", { n_games: 41 }, "41 games"],
  ["the window", { window: 30 }, "last 30"],
  ["the confidence", { confidence: "low" }, "gpi-conf-low"],
  ["the tip", { tip: "Ward the river." }, "Ward the river."],
  ["the weakest axis", { weakest_axis: "tempo" }, 'gpi-tip-axis">TEMPO'],
  ["a champion's count",
    { champions: [{ champion_id: 1, n_games: 10 }] }, "(10)</option>"],
  ["the reference label",
    { reference: { ...body().reference, label: "won games" } }, "won games"],
  ["an axis label",
    { axes: axes().map((a, i) => (i ? a : { ...a, label: "FIGHTING" })) },
    "FIGHTING"],
];
for (const [what, over, shown] of MOVED) {
  test(`S144-T-3107: a refresh that moves only ${what} repaints`, () => {
    assert.ok(!paint(body()).innerHTML.includes(shown), "control: not there yet");
    const el = repaint(body(), body(over));
    assert.ok(el.innerHTML.includes(shown));
  });
}

test("S144-T-3107: the too-few-games line repaints its champion pool", () => {
  const few = { confidence: "insufficient", axes: [], overall: null, n_games: 3 };
  const el = repaint(body(few),
    body({ ...few, champions: [{ champion_id: 1, n_games: 77 }] }));
  assert.ok(el.innerHTML.includes("(77)</option>"));
});

test("S144-T-3107: the last-game age moves on with the clock", (t) => {
  t.mock.timers.enable({ apis: ["Date"], now: 1.8e12 });
  const p = body();
  p.this_match.game_creation_ts = 1.8e12 - 2 * 3600 * 1000;
  const el = paint(p);
  assert.ok(el.innerHTML.includes("2h ago"));
  t.mock.timers.setTime(1.8e12 + 3600 * 1000);
  renderPlayerGpi(el, p, "sr", "");
  assert.ok(el.innerHTML.includes("3h ago"));
});

test("S144-T-3107: an answer that moved only its transport keys is not rebuilt", () => {
  const el = repaint(body({ cached: false, elapsed_ms: 40 }),
    body({ cached: true, elapsed_ms: 1 }));
  assert.strictEqual(el.writes, 1);
});

// --- S144-T-3108 -----------------------------------------------------------

test("S144-T-3108: a champion whose profile failed keeps the picker", async (t) => {
  const el = mount();
  const had = Object.getOwnPropertyDescriptor(globalThis, "document");
  globalThis.document = { getElementById: () => el, activeElement: null };
  t.after(() => {
    if (had) Object.defineProperty(globalThis, "document", had);
    else delete globalThis.document;
  });
  t.mock.timers.enable({ apis: ["setTimeout", "Date"], now: 1.8e12 });
  _resetPlayerGpi();
  stubFetch(t, (url) => (url.includes("champion=") ? null : body()));
  showPlayerGpi("sr", el.id, "");
  await flush();
  assert.ok(el.innerHTML.includes("gpi-area"));
  showPlayerGpi("sr", el.id, "2");
  assert.ok(el.innerHTML.includes("gpi-loading"));
  assert.ok(el.innerHTML.includes('<option value="2" selected>'));
  await flush();
  assert.ok(el.innerHTML.includes("profile unavailable"));
  assert.ok(el.innerHTML.includes('<option value="2" selected>'));
  assert.ok(el.innerHTML.includes('<option value="1">'));
});

test("S144-T-3108: the kept picker is the failed mode's own", async (t) => {
  t.mock.timers.enable({ apis: ["setTimeout", "Date"], now: 1.8e12 });
  _resetPlayerGpi();
  stubFetch(t, (url) => (url.includes("aram") ? null : body()));
  fetchPlayerProfile("sr", "");
  fetchPlayerProfile("aram", "");
  await flush();
  const p = getCachedPlayerProfile("aram", "");
  assert.strictEqual(p.ok, false);
  assert.deepStrictEqual(p.champions, []);
});

// --- S144-T-3109 -----------------------------------------------------------

const HOLES = [
  ["axes", body({ axes: withNull(axes()) })],
  ["this_match.axes", body({
    this_match: { ...body().this_match, axes: withNull(body().this_match.axes) } })],
  ["reference.axes", body({
    reference: { ...body().reference, axes: withNull(body().reference.axes) } })],
];
for (const [where, payload] of HOLES) {
  test(`S144-T-3109: a null entry in ${where} still paints the eight axes`, () => {
    const el = paint(payload);
    assert.strictEqual(count(el, 'class="gpi-axis-label"'), 8);
    assert.strictEqual(count(el, 'class="gpi-dot"'), 8);
    assert.strictEqual(count(el, 'class="gpi-match-dot"'), 6);
    assert.strictEqual(count(el, 'class="gpi-ref-area"'), 1);
  });
}

for (const bad of [null, undefined, "", "abc", true, [], NaN]) {
  test(`S144-T-3109: an axis score of ${JSON.stringify(bad)} reads "-", not 0`, () => {
    const list = axes();
    list[2].score = bad;
    const el = paint(body({ axes: list }));
    assert.strictEqual(count(el, ">-</text>"), 1);
    assert.strictEqual(count(el, ">0</text>"), 0);
    assert.strictEqual(count(el, 'class="gpi-dot"'), 7);
    assert.strictEqual(count(el, 'class="gpi-area'), 0, "no partial shape");
  });
}

test("S144-T-3109: a real zero still paints as 0 with its shape", () => {
  const list = axes();
  list[2].score = 0;
  const el = paint(body({ axes: list }));
  assert.strictEqual(count(el, ">0</text>"), 1);
  assert.strictEqual(count(el, 'class="gpi-area'), 1);
});

test("S144-T-3109: an unreadable overall reads \"-\" with no strong / weak tint", () => {
  const el = paint(body({ overall: null }));
  assert.ok(el.innerHTML.includes('gpi-overall-num">-</span>'));
  assert.ok(!el.innerHTML.includes("gpi-tier-"));
  assert.strictEqual(count(el, 'class="gpi-area'), 1);
});

for (const bad of [[], null, axes().slice(0, 2), [null, null, null, null]]) {
  test(`S144-T-3109: ${JSON.stringify(bad)} axes with enough games is not "not enough games"`, () => {
    const el = paint(body({ axes: bad }));
    assert.ok(!el.innerHTML.includes("not enough games"));
    assert.ok(el.innerHTML.includes("profile unavailable"));
  });
}

test("S144-T-3109: too few games still says so", () => {
  const el = paint(body({
    confidence: "insufficient", axes: [], overall: null, n_games: 3 }));
  assert.ok(el.innerHTML.includes("not enough games yet - 3/10"));
});

// --- S144-T-3110 -----------------------------------------------------------

test("S144-T-3110: an answer past its TTL is asked again", async (t) => {
  t.mock.timers.enable({ apis: ["setTimeout", "Date"], now: 1.8e12 });
  _resetPlayerGpi();
  const urls = stubFetch(t, () => body());
  fetchPlayerProfile("sr", "");
  await flush();
  t.mock.timers.setTime(1.8e12 + __test._GPI_TTL_MS);
  fetchPlayerProfile("sr", "");
  assert.strictEqual(urls.length, 2);
});

test("S144-T-3110: an answer stamped after now is asked again", async (t) => {
  t.mock.timers.enable({ apis: ["setTimeout", "Date"], now: 1.8e12 });
  _resetPlayerGpi();
  const urls = stubFetch(t, () => body());
  fetchPlayerProfile("sr", "");
  await flush();
  t.mock.timers.setTime(1.8e12 + __test._GPI_TTL_MS - 1);
  fetchPlayerProfile("sr", "");
  assert.strictEqual(urls.length, 1, "control: fresh inside the TTL");
  t.mock.timers.reset();
  t.mock.timers.enable({ apis: ["setTimeout", "Date"], now: 1.8e12 - 3600 * 1000 });
  fetchPlayerProfile("sr", "");
  await flush();
  assert.strictEqual(urls.length, 2);
});

// --- S144-T-3111 -----------------------------------------------------------

test("S144-T-3111: no reference shape, no reference legend", () => {
  const ref = body().reference;
  ref.axes[3] = { key: ref.axes[3].key, score: null };
  const el = paint(body({ reference: ref }));
  assert.strictEqual(count(el, "gpi-ref-area"), 0);
  assert.strictEqual(count(el, "gpi-ref-legend"), 0);
});

for (const [what, over] of [
  ["names no axis on the radar", [{ key: "other", score: 70 }]],
  ["holds no readable score", [{ key: "vision", score: "abc" }]],
]) {
  test(`S144-T-3111: a last game that ${what} draws no dot and no legend`, () => {
    const el = paint(body({ this_match: { ...body().this_match, axes: over } }));
    assert.strictEqual(count(el, "gpi-match-dot"), 0);
    assert.strictEqual(count(el, "gpi-match-legend"), 0);
  });
}

test("S144-T-3111: a full answer keeps both shapes and both legends", () => {
  const el = paint(body());
  for (const c of ["gpi-ref-area", "gpi-ref-legend", "gpi-match-legend"]) {
    assert.strictEqual(count(el, `class="${c}"`), 1, c);
  }
});
