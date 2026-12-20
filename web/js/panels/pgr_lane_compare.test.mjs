// web/js/panels/pgr_lane_compare.test.mjs
//
// S144-T-2967..2971: true-audit of the Post Game Review LANE MATCHUP card
// (web/js/panels/pgr_lane_compare.js). tests/test_pgr_lane_compare_panel_dom.py
// greps the wiring and tests/snapshot_panels/ paints the card in a browser;
// these drive the missing-stat, roster and late-answer rules under node.
// Synthetic payloads only (RM-906).
//
// ASCII only. Run with `node --test`.

import test from "node:test";
import assert from "node:assert";

const mount = { hidden: true, innerHTML: "" };
globalThis.document = {
  body: { dataset: {} },
  createElement: () => {
    let text = "";
    return {
      set textContent(v) { text = String(v); },
      get innerHTML() {
        return text.replace(/&/g, "&amp;").replace(/</g, "&lt;")
          .replace(/>/g, "&gt;");
      },
    };
  },
  getElementById: (id) => (id === "pgr-lane-compare-mount" ? mount : null),
  addEventListener: () => {},
  dispatchEvent: () => true,
};
globalThis.window = globalThis.window || { dispatchEvent() {}, addEventListener() {} };
globalThis.fetch = async () => ({ ok: false, body: null });

const { CHAMPS } = await import("../lib/items_index.js");
const { renderPgrLaneCompare } = await import("./pgr_lane_compare.js");
const flush = async () => { for (let i = 0; i < 30; i++) await Promise.resolve(); };

// A 5v5: the operator is slot 3, the lane opponent slot 8.
function review(edit, size = 5) {
  const roster = [];
  for (let pid = 1; pid <= size * 2; pid++) {
    roster.push({
      participant_id: pid, team_id: pid <= size ? 100 : 200, champion_id: 0,
      game_name: "P" + pid, is_me: pid === Math.min(3, size),
      kills: 2, deaths: 3, assists: 4, cs: 100 + pid, gold: 10000 + pid,
      damage_to_champs: 20000 + pid,
    });
  }
  const data = { found: true, match: { mode: "SR", enriched: { roster } } };
  if (edit) edit(roster, data);
  return data;
}
function draw(edit, size) {
  renderPgrLaneCompare(review(edit, size));
  return mount.innerHTML;
}
const all = (re) => [...mount.innerHTML.matchAll(re)].map((m) => m[1]);
const labels = () => all(/plc-row-label">([^<]*)</g);
const names = () => all(/plc-name">([^<]*)</g);
const kdas = () => all(/plc-kda">([^<]*)</g);
const FINAL = ["Gold", "CS", "Damage", "Kill part."];

function assertHidden() {
  assert.strictEqual(mount.hidden, true);
  assert.strictEqual(mount.innerHTML, "");
}

test("a whole 5v5 pairs slot 3 with slot 8 and paints every final row", () => {
  draw();
  assert.strictEqual(mount.hidden, false);
  assert.deepStrictEqual(names(), ["P3", "P8"]);
  assert.deepStrictEqual(kdas(), ["2/3/4", "2/3/4"]);
  assert.deepStrictEqual(labels(), FINAL);
  assert.match(mount.innerHTML, />10,003</);
  assert.match(mount.innerHTML, /plc-behind">-5</);
  assert.match(mount.innerHTML, />60%</);
});

test("the operator in slots 6-10 pairs back to slots 1-5", () => {
  draw((r) => { r[2].is_me = false; r[8].is_me = true; });
  assert.deepStrictEqual(names(), ["P9", "P4"]);
});

for (const junk of [undefined, null, "", "x", NaN, Infinity, -5, true, {}]) {
  test(`an unrecorded final stat (${String(junk)}) leaves its row out`, () => {
    draw((r) => { r[7].gold = junk; });
    assert.deepStrictEqual(labels(), ["CS", "Damage", "Kill part."]);
    draw((r) => { r[2].cs = junk; });
    assert.deepStrictEqual(labels(), ["Gold", "Damage", "Kill part."]);
  });
}

test("a recorded 0 is drawn", () => {
  draw((r) => { r[2].cs = 0; r[7].cs = 0; });
  assert.deepStrictEqual(labels(), FINAL);
  assert.match(mount.innerHTML, /plc-even">even</);
});

test("an unrecorded KDA part reads -, never undefined or null", () => {
  draw((r) => { delete r[2].deaths; r[7].assists = null; });
  assert.deepStrictEqual(kdas(), ["2/-/4", "2/3/-"]);
  assert.deepStrictEqual(labels(), ["Gold", "CS", "Damage"]);
});

test("kill part. needs every teammate's kills and stays within 100", () => {
  draw((r) => { delete r[0].kills; });
  assert.deepStrictEqual(labels(), ["Gold", "CS", "Damage"]);
  draw((r) => { r[2].assists = 99; });
  assert.deepStrictEqual(labels(), ["Gold", "CS", "Damage"]);
  // A team with no kills is a recorded 0 percent.
  draw((r) => { for (const p of r.slice(0, 5)) { p.kills = 0; p.assists = 0; } });
  assert.deepStrictEqual(labels(), FINAL);
  assert.match(mount.innerHTML, /plc-val-mine">0%</);
});

test("no stat on both sides draws no card", () => {
  draw((r) => {
    for (const k of ["gold", "cs", "damage_to_champs", "kills"]) delete r[7][k];
  });
  assertHidden();
});

test("a roster entry that is not an object costs only itself", () => {
  for (const junk of [null, 5, "x"]) {
    draw((r) => { r.unshift(junk); r.push(junk); });
    assert.strictEqual(mount.hidden, false);
    assert.deepStrictEqual(names(), ["P3", "P8"]);
    assert.deepStrictEqual(labels(), FINAL);
  }
});

test("a short custom game is not paired across slots", () => {
  draw(null, 3);               // 1-3 / 4-6, operator on 3
  assertHidden();
  draw((r) => { r[2].is_me = false; r[0].is_me = true; }, 3);   // 1 -> 6
  assertHidden();
  draw((r) => { r[2].is_me = false; r[0].is_me = true; }, 4);   // 1 -> 6 of 5-8
  assertHidden();
});

test("slots or teams that are not known give no pairing", () => {
  const edits = [
    (r) => { delete r[7].team_id; },
    (r) => { delete r[2].team_id; },
    (r) => { for (const p of r) delete p.team_id; },
    (r) => { r[2].participant_id = 2.5; },
    (r) => { r[2].participant_id = 13; },
    (r) => { r[0].participant_id = null; },
    (r) => { r[0].participant_id = 1.5; },
    (r) => { r[0].participant_id = 0; },
    (r) => { r.push({ ...r[9], participant_id: 11 }); },
    (r) => { r[7].team_id = 100; },
    (r) => { r.splice(7, 1); },
    (r) => { r[2].is_me = false; },
  ];
  for (const edit of edits) {
    draw();
    assert.strictEqual(mount.hidden, false);
    draw(edit);
    assertHidden();
  }
});

test("a roster that is not a list hides the card", () => {
  draw((_r, d) => { d.match.enriched.roster = { 0: {} }; });
  assertHidden();
});

test("the @N rows stand alone and the minute is a number", () => {
  const at = (mine, opp) => (r) => { Object.assign(r[2], mine); Object.assign(r[7], opp); };
  draw(at({ gold_at_n: 3000, cs_at_n: 60, at_n_minute: 9 },
          { gold_at_n: 3100, cs_at_n: 70, at_n_minute: 9 }));
  assert.deepStrictEqual(labels(), ["Gold @9", "CS @9", ...FINAL]);
  assert.match(mount.innerHTML, /@9 laning \+ final stats/);
  // Gold missing on one side costs the gold row only.
  draw(at({ gold_at_n: null, cs_at_n: 60, at_n_minute: 9 },
          { gold_at_n: 3100, cs_at_n: 70, at_n_minute: 9 }));
  assert.deepStrictEqual(labels(), ["CS @9", ...FINAL]);
  // A junk minute falls to the other side's, then to the nominal 10.
  draw(at({ gold_at_n: 1, at_n_minute: {} }, { gold_at_n: 2, at_n_minute: 8 }));
  assert.strictEqual(labels()[0], "Gold @8");
  draw(at({ gold_at_n: 1, at_n_minute: "x" }, { gold_at_n: 2 }));
  assert.strictEqual(labels()[0], "Gold @10");
  // None on both sides: final stats only.
  draw(at({ gold_at_n: 1, at_n_minute: 9 }, {}));
  assert.deepStrictEqual(labels(), FINAL);
  assert.match(mount.innerHTML, /opponent \. final stats/);
});

test("a name that is not text falls back, and markup stays text", () => {
  draw((r) => { r[2].game_name = {}; r[7].game_name = true; });
  assert.deepStrictEqual(names(), ["You", "Opponent"]);
  draw((r) => { r[2].game_name = "  "; r[7].game_name = "<b>"; });
  assert.deepStrictEqual(names(), ["You", "&lt;b&gt;"]);
});

test("a champion id never resolves through Object.prototype", () => {
  draw((r) => { r[2].champion_id = "constructor"; r[7].champion_id = "toString"; });
  assert.doesNotMatch(mount.innerHTML, /<img/);
  const had = CHAMPS.byId;
  CHAMPS.byId = { 103: "Ahri", 5: 7 };
  try {
    draw((r) => { r[2].champion_id = 103; r[7].champion_id = 5; });
    assert.deepStrictEqual(all(/<img[^>]* alt="([^"]*)"/g), ["Ahri"]);
  } finally { CHAMPS.byId = had; }
});

test("a mock fixture that lands after a later render is dropped", async () => {
  document.body.dataset.uiMock = "1";
  const real = globalThis.fetch;
  let answer;
  globalThis.fetch = () => new Promise((res) => { answer = res; });
  const fixture = review((r) => { r[2].game_name = "Fixture"; });
  try {
    renderPgrLaneCompare({ found: false });
    draw();
    answer({ ok: true, json: async () => fixture });
    await flush();
    assert.deepStrictEqual(names(), ["P3", "P8"]);
    // Control: with no later render the fixture is drawn.
    renderPgrLaneCompare({ found: false });
    answer({ ok: true, json: async () => fixture });
    await flush();
    assert.deepStrictEqual(names(), ["Fixture", "P8"]);
    // A failed fixture fetch hides the card.
    globalThis.fetch = async () => { throw new Error("offline"); };
    renderPgrLaneCompare({ found: false });
    await flush();
    assertHidden();
  } finally {
    delete document.body.dataset.uiMock;
    globalThis.fetch = real;
  }
});
