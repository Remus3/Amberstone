// web/js/panels/tft_postmatch.test.mjs
//
// TFT-11 / S144-R-52 (RM-2240): the round-by-round blocks inside the TFT
// review card. Run with `node --test`. The card half is painted by
// last_match.js through innerHTML; the shim below keeps that text and gives
// tft_postmatch.js the few element calls it makes.

import test from "node:test";
import assert from "node:assert";

class El {
  constructor(tag) {
    this.tagName = tag.toUpperCase();
    this.children = [];
    this.dataset = {};
    this.attrs = {};
    this.style = { setProperty: (k, v) => { this.attrs[k] = v; } };
    this.className = "";
    this.html = "";
    this.own = "";
    this.on = {};
    this.isConnected = true;
  }
  set innerHTML(v) { this.html = v; this.children = []; }
  get innerHTML() { return this.html; }
  set textContent(v) { this.own = String(v); this.children = []; }
  get textContent() { return this.own + this.children.map((c) => c.textContent).join(" "); }
  get firstChild() { return this.children[0] || null; }
  append(...kids) { this.children.push(...kids); }
  replaceChildren(...kids) { this.own = ""; this.children = kids; }
  setAttribute(k, v) { this.attrs[k] = v; }
  addEventListener(k, fn) { this.on[k] = fn; }
  querySelector() { return null; }
  querySelectorAll() { return []; }
}

globalThis.document = {
  body: new El("body"), hidden: false,
  createElement: (t) => new El(t),
  getElementById: () => null, querySelector: () => null, querySelectorAll: () => [],
  addEventListener() {}, removeEventListener() {},
};
globalThis.window = globalThis.window || globalThis;
let answers = {};
let asked = [];
globalThis.fetch = (url, opts) => {
  asked.push([url, opts]);
  const body = answers[Object.keys(answers).find((k) => String(url).includes(k))];
  return Promise.resolve({ ok: !!body, json: () => Promise.resolve(body), body: null });
};

const { renderTftReviewCard } = await import("./last_match.js");
const { paintTftPostmatch, mountTftPostmatch } = await import("./tft_postmatch.js");

const REVIEW = {
  game_id: 1000000001, set_number: 19, placement: 1, lobby_size: 8, level: null,
  missing_note: "Riot refused <the> key",
  board: [{ name: "Kai'Sa", character_id: "K", star: 2, items: [] },
    { name: "Annie", character_id: "A", star: 3, items: [] }],
  traits: [{ name: "K/DA", units: 7, tier: 2, active: true }],
  lobby: [{ placement: 1, is_local: true, units: [{ name: "Annie" }] },
    { placement: 2, is_local: false, units: [{ name: "Ahri" }] }],
};
const BARE = { ok: true, found: true, id: "1000000001", rounds_db: null, postgame: {},
  engine: { status: "no_comp" } };
const ROUND = (label, over) => ({ label, verdict: "win", hp_end: 100, gold_start: 10, level: 4, ...over });
const FULL = { ...BARE, id: "m-1",
  rounds_db: {
    rounds: [ROUND("2-1"), ROUND("2-2", { verdict: "loss", hp_end: 92, gold_start: 40, level: 5 }),
      ROUND("2-3", { verdict: null, hp_end: null, gold_start: 20, level: 5 }), null],
    accuracy: [{ field: "final_level", n: 1, correct: 1, coverage: 1.0 },
      { field: "constructor", n: 1, correct: 1, coverage: 1 }] },
  engine: { status: "ready", comp: { label: "K/DA" }, milestones: [
    { milestone: "level_7", this_match: "3-2", median: "3-5", verdict: "earlier", games: 4, insufficient: false },
    { milestone: "gold_at_3-2", this_match: 10, median: 30, verdict: "lower", games: 1, insufficient: true }] } };
const PAIR = (self, partner, over) => ({ self, partner, count: 5, delta: -0.5, insufficient: false, rank: 1, ...over });

const settle = () => new Promise((r) => setImmediate(r));
const walk = (el) => [el, ...el.children.flatMap(walk)];
const block = (root, key) => walk(root).find((e) => e.dataset.block === key);

function painted(detail, pairs) {
  const host = new El("div");
  host.id = "lm-tft";
  const box = new El("div");
  paintTftPostmatch(box, host, detail, pairs, REVIEW.board);
  return box;
}

test("a game with no round data keeps the card and says so in the round blocks", async () => {
  const host = new El("div");
  host.id = "hpgr-tft";
  answers = { "engine/pairs": { ok: true, status: "ready", pairs: { pairs: [] } } };
  renderTftReviewCard(host, REVIEW, BARE);
  await settle();
  for (const words of ["1st", "Annie", "Kai", "K/DA 7", "2nd - Ahri", "Riot refused &lt;the&gt; key"]) {
    assert.ok(host.html.includes(words), words);
  }
  for (const key of ["timeline", "econ", "milestones", "accuracy"]) {
    assert.match(block(host, key).textContent, /Not recorded for this game\./, key);
  }
  assert.equal(block(host, "export"), undefined);
  assert.equal(walk(host).some((e) => e.tagName === "BUTTON"), false);
});

test("recorded rounds draw the timeline, the gold and the level", () => {
  const box = painted(FULL);
  const rounds = walk(block(box, "timeline")).filter((e) => e.className === "tftpm-round");
  assert.deepEqual(rounds.map((r) => [r.dataset.won, r.textContent]),
    [["1", "2-1 Win HP 100"], ["0", "2-2 Loss HP 92"]]);
  const cols = walk(block(box, "econ")).filter((e) => e.className === "tftpm-gold-col");
  assert.deepEqual(cols.map((c) => c.title),
    ["2-1: 10 gold, level 4", "2-2: 40 gold, level 5", "2-3: 20 gold, level 5"]);
  assert.deepEqual(walk(block(box, "econ")).filter((e) => e.className === "tftpm-gold-level")
    .map((e) => e.textContent), ["L4", "L5", ""]);
  assert.deepEqual(walk(block(box, "econ")).filter((e) => e.className === "tftpm-gold-bar")
    .map((e) => e.attrs["--h"]), ["25%", "100%", "50%"]);
  assert.match(block(box, "accuracy").textContent, /Final level: 1 right of 1 read/);
  assert.doesNotMatch(block(box, "accuracy").textContent, /constructor/);
});

// RM-2242: a game recorded from the client's files alone holds the HP each fight
// began with, no stage, and hp_end only as the 0 of an elimination.
test("rounds recorded from the client's files alone still draw the timeline", () => {
  const raw = (seq, hp, end) => ({ round_seq: seq, stage: null, round: null, label: null,
    verdict: null, hp_start: hp, hp_end: end, gold_start: null, level: null });
  const box = painted({ ...FULL, rounds_db: { ...FULL.rounds_db,
    rounds: [raw(1, null, null), raw(2, 100, null), raw(3, 8, 0)] } });
  const rounds = walk(block(box, "timeline")).filter((e) => e.className === "tftpm-round");
  assert.deepEqual(rounds.map((r) => r.textContent), ["2 - HP 100", "3 - HP 8"]);
  assert.match(block(box, "timeline").textContent, /HP as each fight begins/);
  assert.doesNotMatch(block(painted(FULL), "timeline").textContent, /HP as each fight begins/);
});

test("milestones sit next to the usual ones; a thin sample is greyed with its count", () => {
  const lines = walk(block(painted(FULL), "milestones")).filter((e) => e.className === "tftpm-line");
  assert.deepEqual(lines.map((l) => [l.dataset.thin, l.textContent]), [
    ["0", "Level 7: 3-2 - earlier than usual (3-5, 4 games)"],
    ["1", "Gold at 3-2: 10 - lower than usual (30, 1 game)"]]);
});

test("unit pairs keep the server's order and grey the thin ones, none hidden", () => {
  const many = Array.from({ length: 9 }, (_, i) => PAIR("K", "A", { count: 20 - i }));
  const body = { status: "ready", suppressed: null, pairs: { pairs: [
    PAIR("K", "Z"), ...many, PAIR("A", "K", { count: 1, delta: 3, insufficient: true, rank: null })] } };
  const lines = walk(block(painted(FULL, body), "pairs")).filter((e) => e.className === "tftpm-line");
  assert.equal(lines.length, 10);
  assert.equal(lines[0].textContent, "Kai'Sa with Annie: 0.50 places better, 20 games");
  assert.deepEqual([lines[9].dataset.thin, lines[9].textContent],
    ["1", "Annie with Kai'Sa: 3.00 places worse, 1 game"]);
  assert.match(block(painted(FULL, { status: "ready", suppressed: "live_game" }), "pairs").textContent,
    /after the game that is running now/);
});

test("the export button posts once and says where the file went", async () => {
  const box = painted(FULL);
  const btn = walk(box).find((e) => e.tagName === "BUTTON");
  answers = { "m-1/export": { ok: true, path: "data/tft/exports/x.json" } };
  asked = [];
  btn.on.click();
  btn.on.click();
  await settle();
  assert.equal(asked.length, 1);
  assert.equal(asked[0][1].method, "POST");
  assert.match(block(box, "export").textContent, /Saved to data\/tft\/exports\/x\.json/);
  answers = { "m-1/export": { ok: false, error: "scrub_failed" } };
  btn.on.click();
  await settle();
  assert.match(block(box, "export").textContent, /would have held player data/);
});

test("the live card asks for its own game, and a failure keeps the card", async () => {
  const host = new El("div");
  host.id = "lm-tft";
  answers = {};
  asked = [];
  await mountTftPostmatch(host, { ...REVIEW, game_id: 1000000009 });
  assert.equal(asked[0][0], "/api/tft/match/1000000009");
  assert.match(host.textContent, /did not load/);
  await mountTftPostmatch(host, { ...REVIEW, game_id: null });
  assert.equal(host.children.length, 1);
});
