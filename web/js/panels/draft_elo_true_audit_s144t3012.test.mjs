// web/js/panels/draft_elo_true_audit_s144t3012.test.mjs
//
// s144 true-audit of the Active Match DRAFT chip (draft_elo.js). Drives the
// exported fetch / cache / render functions with a stubbed fetch and clock.
// Synthetic payloads only (RM-906).
//
// S144-T-3012: a win rate that cannot be read (absent, null, text, out of
//   0..1) was painted as "50%", an even draft nobody computed, and a real 0
//   was painted as 50% too.
// S144-T-3013: one malformed contribution row threw and took the whole chip
//   down; a row's ids and kind went into the markup unescaped.
// S144-T-3014: a contribution that rounds to nothing read "-0" in red or
//   "+0" in green.
// S144-T-3015: a sample count that cannot be read was painted as 0, and one
//   past 2^31 wrapped negative.
// S144-T-3016: any truthy ok was cached as an answer, and an answer stamped
//   in the future (the wall clock stepped back) was not asked again.

import test from "node:test";
import assert from "node:assert";

import {
  fetchDraftElo, getCachedDraftElo, renderDraftElo, _resetDraftElo,
} from "./draft_elo.js";

const ALLY = ["11", "12", "13", "14", "15"];
const ENEMY = ["21", "22", "23", "24", "25"];
const OPTS = {
  championSlugLookup: (cid) => (Number(cid) < 100 ? `Champ${cid}` : ""),
  championNameLookup: (slug) => slug,
  versionLookup: () => "1.1.1",
};

const row = (over) => ({ kind: "matchup", a: 11, b: 21, delta: 18.4, n: 9, ...over });

function body(over) {
  return {
    ok: true, predicted_wr: 0.61, team_score: 31.2,
    sample: { min_solo: 42, min_pair: 8, min_matchup: 3 },
    top_contributions: [row()],
    ...over,
  };
}

function paint(payload) {
  _resetDraftElo();
  const el = { id: "am-draft-elo", innerHTML: "", dataset: {}, style: {} };
  renderDraftElo(el, payload, OPTS);
  return el;
}

const rowCount = (html) => html.split('class="de-contrib-row"').length - 1;

test("control: a well-formed answer paints in full", () => {
  const el = paint(body());
  assert.strictEqual(el.dataset.deState, "ready");
  assert.strictEqual(el.dataset.deBand, "green");
  assert.strictEqual(el.dataset.deSampleBand, "high");
  assert.match(el.innerHTML, />61%</);
  assert.match(el.innerHTML, /class="de-score">\+31</);
  assert.match(el.innerHTML, />n=42\/8</);
  assert.match(el.innerHTML, /de-contrib-up">\+18</);
  assert.match(el.innerHTML, /Champ11\.png/);
  assert.match(paint(body({ team_score: -31.2 })).innerHTML, /class="de-score">-31</);
  assert.match(paint(body({ top_contributions: [row({ delta: -7.9 })] })).innerHTML,
    /de-contrib-down">-8</);
});

for (const wr of [undefined, null, "", "abc", true, NaN, -0.1, 1.5, {}]) {
  test(`T-3012: predicted_wr ${String(wr)} is no win rate, not 50%`, () => {
    const el = paint(body({ predicted_wr: wr }));
    assert.doesNotMatch(el.innerHTML, /%/);
    assert.strictEqual(el.dataset.deState, "empty");
  });
}

test("T-3012: a win rate of 0 is 0% in red", () => {
  const el = paint(body({ predicted_wr: 0 }));
  assert.match(el.innerHTML, />0%</);
  assert.strictEqual(el.dataset.deBand, "red");
});

test("T-3012: an unreadable team score is a dash, not +0", () => {
  for (const s of [undefined, null, "abc", {}]) {
    assert.match(paint(body({ team_score: s })).innerHTML, /class="de-score">-</);
  }
});

test("T-3012: the chip going empty drops the band of the last answer", () => {
  const el = paint(body());
  renderDraftElo(el, null, OPTS);
  assert.deepStrictEqual(el.dataset, { deState: "empty" });
});

test("T-3013: a malformed row is dropped alone", () => {
  for (const bad of [null, undefined, 7, "x", [], {}, row({ a: null }), row({ b: 0 }),
    row({ a: -4 }), row({ a: 1.5 }), row({ delta: null }), row({ delta: "x" }),
    row({ kind: null })]) {
    const el = paint(body({ top_contributions: [bad, row()] }));
    assert.strictEqual(el.dataset.deState, "ready");
    assert.strictEqual(rowCount(el.innerHTML), 1, `kept ${JSON.stringify(bad)}`);
    assert.match(el.innerHTML, /\+18</);
  }
});

test("T-3013: no usable row means no TOP CONTRIBUTIONS box", () => {
  for (const list of [[null], "abc", { 0: row() }, null]) {
    const el = paint(body({ top_contributions: list }));
    assert.match(el.innerHTML, />61%</);
    assert.doesNotMatch(el.innerHTML, /TOP CONTRIBUTIONS/);
  }
});

test("T-3013: a row cannot write markup", () => {
  const evil = '"><img src=x onerror=1>';
  const html = paint(body({ top_contributions: [
    row({ kind: evil }), row({ a: evil }), row({ b: evil }),
  ] })).innerHTML;
  assert.doesNotMatch(html, /<img src=x/);
  assert.strictEqual(rowCount(html), 1, "only the odd-kind row has usable ids");
  const proto = paint(body({ top_contributions: [row({ kind: "constructor" })] })).innerHTML;
  assert.doesNotMatch(proto, /native code/);
  assert.match(proto, /class="de-contrib-kind">constructor</);
});

test("T-3013: an id with no champion keeps its fallback box", () => {
  assert.match(paint(body({ top_contributions: [row({ a: 222 })] })).innerHTML,
    /de-portrait-fallback">222</);
});

test("T-3014: a contribution that rounds to nothing is a plain 0", () => {
  for (const d of [0, -0, 0.3, -0.3, -0.5]) {
    const html = paint(body({ top_contributions: [row({ delta: d })] })).innerHTML;
    assert.match(html, /class="de-contrib-delta">0</, `delta ${d}`);
    assert.doesNotMatch(html, /de-contrib-(up|down)/);
  }
  assert.match(paint(body({ team_score: -0.3 })).innerHTML, /class="de-score">0</);
  assert.match(paint(body({ team_score: 0.3 })).innerHTML, /class="de-score">0</);
});

test("T-3015: an unreadable sample count is a dash and low confidence", () => {
  const el = paint(body({ sample: { min_solo: null, min_pair: "x" },
    top_contributions: [row({ n: null })] }));
  assert.match(el.innerHTML, />n=-\/-</);
  assert.match(el.innerHTML, /class="de-contrib-n"[^>]*>n=-</);
  assert.strictEqual(el.dataset.deSampleBand, "low");
  for (const s of [undefined, null, 5, "abc"]) {
    assert.match(paint(body({ sample: s })).innerHTML, />n=-\/-</);
  }
  // One readable half does not lift the confidence.
  assert.strictEqual(
    paint(body({ sample: { min_solo: 42 } })).dataset.deSampleBand, "low");
});

test("T-3015: a real 0 stays 0 and a large count does not wrap", () => {
  const el = paint(body({ sample: { min_solo: 0, min_pair: 0 },
    top_contributions: [row({ n: 3e9 })] }));
  assert.match(el.innerHTML, />n=0\/0</);
  assert.match(el.innerHTML, />n=3000000000</);
});

async function harness(answers, fn) {
  const realFetch = globalThis.fetch;
  const realNow = Date.now;
  const realTimeout = globalThis.setTimeout;
  globalThis.setTimeout = (...a) => realTimeout(...a).unref();
  const clock = { now: 1_000_000_000_000 };
  const urls = [];
  globalThis.fetch = async (url) => {
    urls.push(String(url));
    const json = answers[Math.min(urls.length, answers.length) - 1];
    return { ok: true, status: 200, json: async () => json };
  };
  Date.now = () => clock.now;
  _resetDraftElo();
  const ask = async () => {
    fetchDraftElo(ALLY, ENEMY, null);
    await new Promise((r) => setImmediate(r));
  };
  try {
    await fn({ urls, clock, ask });
  } finally {
    _resetDraftElo();
    globalThis.fetch = realFetch;
    Date.now = realNow;
    globalThis.setTimeout = realTimeout;
  }
}

test("T-3016: only ok: true is an answer", async () => {
  for (const ok of ["false", 1, {}, undefined, false]) {
    await harness([body({ ok })], async ({ ask }) => {
      await ask();
      assert.strictEqual(getCachedDraftElo(ALLY, ENEMY, null), null, `ok ${String(ok)}`);
    });
    assert.strictEqual(paint(body({ ok })).dataset.deState, "empty");
  }
});

test("T-3016: an answer stamped in the future is asked again", async () => {
  await harness([body()], async ({ urls, clock, ask }) => {
    await ask();
    assert.ok(getCachedDraftElo(ALLY, ENEMY, null));
    clock.now -= 3_600_000;
    await ask();
    assert.strictEqual(urls.length, 2);
  });
});

test("control: an answer is held for 5 minutes, then asked again", async () => {
  await harness([body()], async ({ urls, clock, ask }) => {
    await ask();
    await ask();
    clock.now += 299_999;
    await ask();
    assert.strictEqual(urls.length, 1);
    clock.now += 1;
    await ask();
    assert.strictEqual(urls.length, 2);
  });
});
