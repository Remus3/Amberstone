// web/js/lib/overlay_tft_true_audit.test.mjs
//
// True-audit (s144 cycle 818) of web/js/lib/overlay_tft.js, the live in-game
// TFT overlay panels. Run with `node --test`.
//
// Two families of weakness:
//  - a first source that is present but unusable hid a usable second one
//    (lobby rows, stage, board_str, game clock), although the module's own
//    rule is "first usable wins" (firstIn, _boardUnits S144-U-451);
//  - one throwing panel renderer aborted the whole pass, so the panels after
//    it kept painting the previous tick's numbers and nothing was logged.

import test from "node:test";
import assert from "node:assert";

import {
  _internals, parseBoardStr, registerTftOverlayPanel, renderTftOverlay, tftOverlayModel,
} from "./overlay_tft.js";

const model = (liveclient, coach) => tftOverlayModel({ mode_key: "tft", liveclient, coach });
const vit = (m) => Object.fromEntries(m.vitals.map((v) => [v.key, v.text]));
const opp = (health) => ({ standing: 2, health, you: false, board_size: 0 });
const YOU = { standing: 1, health: 80, you: true, board_size: 0 };

// --- lobby rows ---------------------------------------------------------------

test("lobby: a list with no opponent row falls through to the coach copy", () => {
  for (const players of [[null], [7, "a", []], [YOU]]) {
    const m = model({ players }, { tft_players: [YOU, opp(55)] });
    assert.deepStrictEqual(m.lobby && m.lobby.map((r) => r.text), ["55"], JSON.stringify(players));
  }
});

test("lobby: a usable liveclient list still wins, and no usable list is null", () => {
  assert.deepStrictEqual(
    model({ players: [opp(40)] }, { tft_players: [opp(55)] }).lobby.map((r) => r.text), ["40"]);
  assert.strictEqual(model({ players: [null] }, { tft_players: [YOU] }).lobby, null);
});

// --- stage --------------------------------------------------------------------

test("stage: an unusable liveclient stage_round never hides the coach's stage", () => {
  for (const bad of ["soon", "0-0", "8-1", 32, {}]) {
    assert.strictEqual(vit(model({ stage_round: bad }, { stage_round: "3-2" })).stage, "3-2",
      JSON.stringify(bad));
  }
  assert.strictEqual(vit(model({ stage_round: "4-1" }, { stage_round: "3-2" })).stage, "4-1");
  assert.strictEqual(vit(model({ stage_round: "soon" }, {})).stage, "-");
});

// --- board --------------------------------------------------------------------

test("board: a liveclient board_str with no unit falls through to the coach copy", () => {
  for (const bad of ["", "  ", " , ,"]) {
    const m = model({ standing: 2, board_str: bad }, { board_str: "Shen*2" });
    assert.deepStrictEqual(m.board.units, [{ name: "Shen", star: 2 }], JSON.stringify(bad));
  }
  assert.strictEqual(
    model({ board_str: "Xayah*1" }, { board_str: "Shen*2" }).board.units[0].name, "Xayah");
});

test("board: a served board_size still counts, a read 0 included", () => {
  assert.strictEqual(model({ standing: 8, board_size: 0 }).board.count, "0");
  assert.strictEqual(model({ standing: 8, board_size: 5 }, { level: 7 }).board.count, "5/7");
  assert.strictEqual(model({ standing: null, board_size: 0 }).board.count, "-",
    "the game-start placeholder stays unknown");
});

test("parseBoardStr: a long run of blanks is read in linear time", () => {
  const t0 = process.hrtime.bigint();
  const out = parseBoardStr("a" + " ".repeat(3000) + "b, Shen * 2 , *3, Lux*");
  const ms = Number(process.hrtime.bigint() - t0) / 1e6;
  assert.ok(ms < 250, `${ms} ms`);
  assert.deepStrictEqual(out.slice(1), [
    { name: "Shen", star: 2 }, { name: "*3", star: 1 }, { name: "Lux*", star: 1 },
  ]);
});

// --- clocks -------------------------------------------------------------------

test("clock: an unusable liveclient clock falls through, a usable one wins", () => {
  for (const lc of [{ game_time_s: -1 }, { game_time: "1:75", game_time_s: -1 }, { game_time: "5:99" }]) {
    assert.strictEqual(model(lc, { game_time_s: 125 }).time, "2:05", JSON.stringify(lc));
  }
  assert.strictEqual(model({ game_time_s: 61 }, { game_time_s: 125 }).time, "1:01");
  assert.strictEqual(model({ game_time_s: 0 }, { game_time_s: 125 }).time, "0:00");
  assert.strictEqual(model({ game_time: "28:59" }, {}).time, "28:59");
});

test("as-of: a clock with 60 or more seconds is malformed", () => {
  assert.strictEqual(model({ as_of: { clock: "17:60" } }, {}).asOf, "");
  assert.strictEqual(
    model({ as_of: { clock: "17:60" } }, { tft_as_of: { clock: "16:59" } }).asOf, "as of 16:59");
});

// --- one broken panel ---------------------------------------------------------

// The smallest document the render pass needs; queries find nothing, which
// every renderer already tolerates.
function installDom() {
  const byId = new Map();
  const make = () => {
    const attrs = new Map();
    return {
      hidden: false, dataset: {}, children: [], className: "", textContent: "", _id: "",
      style: { setProperty() {}, removeProperty() {}, getPropertyValue: () => "" },
      classList: { add() {}, remove() {}, toggle() {}, contains: () => false },
      get id() { return this._id; },
      set id(v) { this._id = v; byId.set(v, this); },
      appendChild(c) { this.children.push(c); return c; },
      setAttribute(k, v) { attrs.set(k, String(v)); },
      getAttribute: (k) => (attrs.has(k) ? attrs.get(k) : null),
      removeAttribute: (k) => attrs.delete(k),
      addEventListener() {},
      querySelector: () => null,
      querySelectorAll: () => [],
    };
  };
  const body = make();
  body.dataset.shell = "overlay";
  globalThis.document = {
    body, head: make(), documentElement: make(), createElement: make,
    getElementById: (id) => byId.get(id) || null,
    querySelector: () => null, querySelectorAll: () => [], addEventListener() {},
  };
  return (id) => byId.get(id);
}

const STATE = { mode_key: "tft", liveclient: { hp: 80, standing: 2, players: [YOU, opp(55)] }, coach: {} };

function withWarn(fn) {
  const real = console.warn;
  const lines = [];
  console.warn = (...a) => lines.push(a.map(String).join(" "));
  try {
    fn(lines);
  } finally {
    console.warn = real;
  }
}

test("a throwing built-in panel hides itself only, warns once, and recovers", () => {
  const $ = installDom();
  const hud = _internals.BUILTIN.find((p) => p.mountId === "ovt-hud");
  const realRender = hud.render;
  withWarn((lines) => {
    assert.ok(renderTftOverlay(STATE), "a healthy pass returns the model");
    assert.deepStrictEqual(["ovt-hud", "ovt-board", "ovt-lobby"].map((i) => $(i).hidden), [false, false, false]);
    assert.strictEqual(lines.length, 0);
    try {
      hud.render = () => { throw new Error("boom"); };
      assert.ok(renderTftOverlay(STATE), "the pass completes");
      renderTftOverlay(STATE);
      assert.strictEqual($("ovt-hud").hidden, true, "no stale vitals stay painted");
      assert.strictEqual($("ovt-board").hidden, false);
      assert.strictEqual($("ovt-lobby").hidden, false);
      assert.strictEqual(lines.length, 1, "warned once per streak");
      assert.match(lines[0], /ovt-hud.*boom/);
    } finally {
      hud.render = realRender;
    }
    renderTftOverlay(STATE);
    assert.strictEqual($("ovt-hud").hidden, false, "back on the next good tick");
    hud.render = () => { throw new Error("again"); };
    try {
      renderTftOverlay(STATE);
    } finally {
      hud.render = realRender;
    }
    assert.strictEqual(lines.length, 2, "a good tick ends the streak");
  });
});

test("a throwing registered panel is logged, and hides only itself", () => {
  const $ = installDom();
  assert.ok(registerTftOverlayPanel({
    id: "w-tft-audit", mountId: "ovt-audit", label: "Audit", x: 1, y: 1, w: 100,
    render: () => { throw new Error("extra"); },
  }));
  try {
    withWarn((lines) => {
      renderTftOverlay(STATE);
      assert.strictEqual($("ovt-audit").hidden, true);
      assert.strictEqual($("ovt-hud").hidden, false);
      assert.strictEqual(lines.length, 1);
      assert.match(lines[0], /ovt-audit.*extra/);
    });
  } finally {
    _internals._extraPanels.delete("w-tft-audit");
  }
});

test("a pass that fails outside a panel hides every panel and says so", () => {
  const $ = installDom();
  withWarn((lines) => {
    assert.ok(renderTftOverlay(STATE));
    const bad = { mode_key: "tft", get liveclient() { throw new Error("payload"); } };
    assert.strictEqual(renderTftOverlay(bad), null);
    assert.deepStrictEqual(["ovt-hud", "ovt-board", "ovt-lobby"].map((i) => $(i).hidden), [true, true, true]);
    assert.strictEqual(lines.length, 1);
    assert.match(lines[0], /payload/);
  });
});

test("a document that itself fails never throws into the caller", () => {
  installDom();
  withWarn((lines) => {
    assert.ok(renderTftOverlay(STATE), "a good pass first: it ends any earlier streak");
    globalThis.document.getElementById = () => { throw new Error("dom"); };
    assert.strictEqual(renderTftOverlay(STATE), null);
    assert.strictEqual(lines.length, 1);
  });
});
