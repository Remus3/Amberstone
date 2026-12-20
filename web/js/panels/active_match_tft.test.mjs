// web/js/panels/active_match_tft.test.mjs
//
// S134 T1: the Active Match view during a live TFT game (and during a live
// game whose mode RC has not resolved). Run with `node --test`.
//
// MEASURED 2026-10-25 in a live TFT match: TFT now runs as a standalone
// TFTClient process with NOTHING on :2999, so /api/state.liveclient stayed {}
// for the whole match, mode_key was "tft" only while the LCU champ-select
// retention held (it fell to "client" after an RC restart), and the view
// painted SR scaffolding - "Drake spawns 5:00 - set up vision", the
// TOP/JG/MID/BOT ward strip, "0 VISIBLE - 0 MIA", the DS item build. These pin
// the pure model that replaces that with an honest TFT state.
//
// The COACH fixtures are the real captured /api/state.coach shapes (operator
// identifiers dropped): TFT_COACH_LIVE is the tft_coaching_data payload served
// mid-match, SR_COACH_AFTER_RESTART is what mode_key "client" served after the
// restart (the stale SR coaching_data.json).

import test from "node:test";
import assert from "node:assert";

import { amLiveFallbackModel, amOrdinal, amStickyPhase, amTftReconnectPhase } from "./active_match.js";
import { tftHpBand, tftOverlayModel } from "../lib/overlay_tft.js";

const TFT_COACH_LIVE = {
  mode: "tft", action: "", board: "", econ: "", rolldown: "", items: "",
  god_pick: "", placement: "", upgrade: "", risk: "MEDIUM", choices: [],
  immediate: "", fight_rule: "FAIR FIGHT - trade only on cooldowns, avoid coinflips",
};

const SR_COACH_AFTER_RESTART = {
  mode: "client", action: "Drake spawns 5:00 - set up vision",
  immediate: "Drake spawns 5:00 - set up vision", next: "",
  fight_rule: "FAIR FIGHT - trade only on cooldowns, avoid coinflips",
  wave: "", objective: "", reset_item: "", risk: "MEDIUM", map: "",
  win_pct: null, choices: [],
};

// Words that only make sense on the Rift. None may reach a TFT surface.
const SR_WORDS = /drake|herald|baron|ward|vision|lane|\bjg\b|\bmid\b|\bbot\b|\bcs\b|cooldown|coinflip|DS engine/i;

function allText(m) {
  return [m.sub, m.build, m.map, ...m.status, ...m.rows.flat()].join(" | ");
}

const EMPTY_STATS = [["STAGE", "-"], ["LEVEL", "-"], ["HP", "-"], ["GOLD", "-"]];

test("feed modes keep the existing render path (model is null)", () => {
  for (const mode of ["sr", "classic", "aram", "arena", "brawl"]) {
    assert.strictEqual(amLiveFallbackModel(mode, "InProgress", SR_COACH_AFTER_RESTART), null, mode);
  }
});

test("not live -> null (the between-games path owns champ select / loading / post-game)", () => {
  for (const phase of ["", "-", "ChampSelect", "GameStart", "EndOfGame", "Lobby", null, undefined]) {
    assert.strictEqual(amLiveFallbackModel("tft", phase, TFT_COACH_LIVE), null, String(phase));
    assert.strictEqual(amLiveFallbackModel("client", phase, SR_COACH_AFTER_RESTART), null, String(phase));
  }
});

test("live TFT with the real captured coach payload: honest unavailable state", () => {
  const m = amLiveFallbackModel("tft", "InProgress", TFT_COACH_LIVE);
  assert.ok(m, "TFT live must produce a model");
  assert.strictEqual(m.kind, "tft");
  assert.strictEqual(m.hasData, false);
  assert.match(m.sub, /^TFT\b/);
  assert.match(m.sub, /live data unavailable/i);
  assert.strictEqual(m.status[0], "TFT LIVE DATA");
  assert.match(m.status[1], /unavailable/i);
  // The four stat slots are present even with no data - the geometry is the
  // same before and after the feed lands (no reflow on data absence).
  assert.deepStrictEqual(m.rows, EMPTY_STATS);
  assert.doesNotMatch(allText(m), SR_WORDS);
});

test("live TFT never paints a coach imperative, even an SR one (B4 + wrong mode)", () => {
  const m = amLiveFallbackModel("tft", "InProgress", SR_COACH_AFTER_RESTART);
  assert.ok(m);
  assert.doesNotMatch(allText(m), /Drake|set up vision|FAIR FIGHT|MEDIUM/);
});

test("live game with an unresolved mode (client after an RC restart): neutral, no SR text", () => {
  for (const mode of ["client", "", "-", "none", "game"]) {
    const m = amLiveFallbackModel(mode, "InProgress", SR_COACH_AFTER_RESTART);
    assert.ok(m, `mode ${JSON.stringify(mode)} must produce a model`);
    assert.strictEqual(m.kind, "game");
    assert.match(m.sub, /^GAME IN PROGRESS/);
    assert.strictEqual(m.status[0], "LIVE DATA");
    assert.match(m.status[1], /unavailable/i);
    assert.deepStrictEqual(m.rows, [], "unknown mode -> no TFT stat slots");
    assert.doesNotMatch(allText(m), SR_WORDS);
  }
});

test("descriptive TFT state renders as fixed STAGE / LEVEL / HP / GOLD rows", () => {
  const m = amLiveFallbackModel("tft", "InProgress",
    { ...TFT_COACH_LIVE, stage_round: "3-2", level: 6, hp: 64, gold: 32 });
  assert.strictEqual(m.hasData, true);
  assert.deepStrictEqual(m.rows, [["STAGE", "3-2"], ["LEVEL", "6"], ["HP", "64"], ["GOLD", "32"]]);
  assert.deepStrictEqual(m.status, ["TFT LIVE DATA", "Live"]);
  assert.match(m.sub, /^TFT - stage 3-2$/);
});

test("stage from separate stage + round numbers", () => {
  const m = amLiveFallbackModel("tft", "InProgress", { stage: 2, round: 1, level: 4 });
  assert.strictEqual(m.rows[0][1], "2-1");
});

test("producer zero sentinels are not data (tft_live_data.json defaults)", () => {
  const m = amLiveFallbackModel("tft", "InProgress",
    { ...TFT_COACH_LIVE, stage_round: "", level: 0, hp: 0 });
  assert.strictEqual(m.hasData, false);
  assert.deepStrictEqual(m.rows, EMPTY_STATS);
  assert.match(m.status[1], /unavailable/i);
});

test("no-data and data states carry the same slot count (stable geometry)", () => {
  const none = amLiveFallbackModel("tft", "InProgress", TFT_COACH_LIVE);
  const full = amLiveFallbackModel("tft", "InProgress", { stage_round: "5-1", level: 8, hp: 40, gold: 12 });
  assert.strictEqual(none.rows.length, full.rows.length);
  assert.deepStrictEqual(none.rows.map((r) => r[0]), full.rows.map((r) => r[0]));
  assert.strictEqual(none.status[0], full.status[0]);
});

test("partial data keeps all four rows (no reflow) with the '-' sentinel", () => {
  const m = amLiveFallbackModel("tft", "InProgress", { level: 5 });
  assert.strictEqual(m.hasData, true);
  assert.deepStrictEqual(m.rows, [["STAGE", "-"], ["LEVEL", "5"], ["HP", "-"], ["GOLD", "-"]]);
});

// RM-942: an ELIMINATED local player (tft_qa run 20261025-104400, rows
// 72-99: coach hp -9 at standing 8, stage 5-2). A read hp <= 0 at a valid
// placement is "OUT", not the no-data "-"; with no placement it stays "-"
// (the producer's zero default, test above).
test("an eliminated local player (hp <= 0 at a valid place) reads OUT", () => {
  const m = amLiveFallbackModel("tft", "InProgress",
    { stage_round: "5-2", hp: -9, health: 10, standing: 8 });
  assert.deepStrictEqual(m.rows, [["STAGE", "5-2"], ["LEVEL", "-"], ["HP", "OUT"], ["GOLD", "-"]]);
  assert.strictEqual(m.place, 8);
  assert.strictEqual(m.hasData, true);
  const zero = amLiveFallbackModel("tft", "InProgress", { health: 0, standing: 5 });
  assert.strictEqual(zero.rows[2][1], "OUT");
  const noPlace = amLiveFallbackModel("tft", "InProgress", { hp: -9, standing: -1 });
  assert.strictEqual(noPlace.rows[2][1], "-", "no valid place: not provably out");
  const alive = amLiveFallbackModel("tft", "InProgress", { hp: 4, standing: 8 });
  assert.strictEqual(alive.rows[2][1], "4");
});

// RM-943: OUT pairs the hp read with the placement from the SAME source.
// The lobby you-row is a fallback for the placement only; it never pairs with
// the envelope's hp. A game-start placeholder (hp / standing -1, QA N10)
// beside a lobby you-row is not an elimination; the you-row's OWN health 0
// at its own placement is.
test("OUT never pairs the envelope hp with the lobby you-row placement", () => {
  const lobby = (youHp) => [
    { standing: 1, health: 70 }, { standing: 3, health: youHp, you: true }, { standing: 8, health: 0 },
  ];
  const ph = amLiveFallbackModel("tft", "InProgress", { hp: -1, standing: -1, tft_players: lobby(64) });
  assert.strictEqual(ph.place, 3, "the you-row still supplies the placement");
  assert.strictEqual(ph.rows[2][1], "-", "placeholder hp beside a live you-row: no data, not OUT");
  const youOut = amLiveFallbackModel("tft", "InProgress", { hp: -1, standing: -1, tft_players: lobby(0) });
  assert.strictEqual(youOut.rows[2][1], "OUT", "the you-row's own health 0 at its place is out");
  const own = amLiveFallbackModel("tft", "InProgress", { hp: -9, standing: 3, tft_players: lobby(64) });
  assert.strictEqual(own.rows[2][1], "OUT", "a paired envelope read wins over the you-row");
});

// RM-947: the game-start placeholder (QA N10) is not the coach's last word.
// Real rows 2-4 of tft_qa runs 20261025-104400 and 20261025-131926: hp absent
// with health 100 at 1-1, then hp -1 / standing -1 with health 100 at 1-2, then
// hp 100 at standing 1 from 1-3. The strip took hp -1 as THE read and painted
// "-" between two "100"s (100 -> - -> 100), while the overlay vitals fell
// through to the coach health and held 100. The -1 falls through the same way.
const START_ROWS = [
  { stage_round: "1-1", level: 1, gold: 0, hp: null, health: 100, standing: null },
  { stage_round: "1-2", level: 1, gold: 0, hp: -1, health: 100, standing: -1 },
  { stage_round: "1-3", level: 1, gold: 0, hp: 100, health: 100, standing: 1 },
];

test("the -1 start sentinel falls through to the coach health (no 100 -> - -> 100)", () => {
  const hp = START_ROWS.map((p) => amLiveFallbackModel("tft", "InProgress", p).rows[2][1]);
  assert.deepStrictEqual(hp, ["100", "100", "100"]);
  // the paired envelope read still wins over a differing coach health
  const own = amLiveFallbackModel("tft", "InProgress", { hp: 92, health: 6, standing: 7 });
  assert.strictEqual(own.rows[2][1], "92");
  // and the no-data case stays no-data
  const none = amLiveFallbackModel("tft", "InProgress", { hp: -1, standing: -1 });
  assert.strictEqual(none.rows[2][1], "-");
});

test("strip HP and overlay vitals HP read the same text on the real start rows", () => {
  for (const p of [...START_ROWS, { stage_round: "5-2", hp: -9, health: 10, standing: 8 }]) {
    const strip = amLiveFallbackModel("tft", "InProgress", p).rows[2][1];
    const ov = tftOverlayModel({ mode_key: "tft", liveclient: {}, coach: p }).vitals[0].text;
    assert.strictEqual(strip, ov, `row ${JSON.stringify(p)}`);
  }
});

// RM-948: ONE set of TFT HP bands. The dashboard lobby bars went red at
// <= 25 while the overlay vitals go amber at <= 40 and red at <= 20, so the
// same player's HP read differently on the two screens (a 22 HP you-row was
// red on the dashboard and amber on the overlay). tftHpBand is the one source.
test("tftHpBand: crit 1..20, low 21..40, none above, none when out or unknown", () => {
  const cases = [[1, "crit"], [4, "crit"], [20, "crit"], [21, "low"], [25, "low"],
    [36, "low"], [40, "low"], [41, ""], [100, ""], [120, ""],
    [0, ""], [-1, ""], [-9, ""], [null, ""], [undefined, ""], ["20", ""], [NaN, ""]];
  for (const [hp, want] of cases) assert.strictEqual(tftHpBand(hp), want, `hp ${hp}`);
});

test("overlay vitals band is tftHpBand of the HP it paints", () => {
  for (let hp = -2; hp <= 102; hp += 1) {
    const v = tftOverlayModel({ mode_key: "tft", liveclient: { hp } }).vitals[0];
    const painted = /^\d+$/.test(v.text) ? Number(v.text) : null;
    assert.strictEqual(v.band, tftHpBand(painted), `hp ${hp}`);
  }
});

test("implausible / garbage values fall back to '-'", () => {
  const m = amLiveFallbackModel("tft", "InProgress",
    { stage_round: "<b>9-9</b>", level: 6, hp: "x", gold: -4 });
  assert.deepStrictEqual(m.rows, [["STAGE", "-"], ["LEVEL", "6"], ["HP", "-"], ["GOLD", "-"]]);
  const big = amLiveFallbackModel("tft", "InProgress", { level: 99 });
  assert.strictEqual(big.hasData, false);
});

test("every model string is 7-bit ASCII", () => {
  const models = [
    amLiveFallbackModel("tft", "InProgress", TFT_COACH_LIVE),
    amLiveFallbackModel("tft", "InProgress", { stage_round: "4-5", level: 8, hp: 12, gold: 50 }),
    amLiveFallbackModel("client", "InProgress", SR_COACH_AFTER_RESTART),
  ];
  for (const m of models) {
    assert.ok(/^[\x20-\x7e]*$/.test(allText(m)), allText(m));
  }
});

test("garbage payload is safe", () => {
  for (const p of [null, undefined, "x", 7, []]) {
    const m = amLiveFallbackModel("tft", "InProgress", p);
    assert.ok(m);
    assert.strictEqual(m.hasData, false);
  }
});

// --- S134 follow-up: board + lobby from the standalone client's per-round
// file (coach.tft_board / coach.tft_players, shape served by
// dashboard/_state_builder.py tft_coach_for_standalone; values taken from the
// sanitised real round tests/fixtures/tft_eog_round_s134.json).
const ROUND_PAYLOAD = {
  ...TFT_COACH_LIVE,
  health: 84, standing: 2,
  tft_board: [
    { name: "Yorick", star: 1, items: [] },
    { name: "Xayah", star: 2, items: ["Infinity Edge"] },
    { name: "Karma", star: 1, items: [] },
    { name: "Sejuani", star: 2, items: ["Warmogs Armor", "Sunfire Cape"] },
    { name: "Rakan", star: 1, items: [] },
    { name: "Diana", star: 1, items: ["Bramble Vest"] },
  ],
  tft_players: [
    { standing: 1, health: 92, you: false, board_size: 6 },
    { standing: 2, health: 84, you: true, board_size: 6 },
    { standing: 3, health: 80, you: false, board_size: 5 },
    { standing: 4, health: 71, you: false, board_size: 6 },
    { standing: 5, health: 66, you: false, board_size: 5 },
    { standing: 6, health: 52, you: false, board_size: 5 },
    { standing: 7, health: 20, you: false, board_size: 4 },
    { standing: 8, health: 0, you: false, board_size: 0 },
  ],
};

test("board + lobby reach the model; placement joins the sub line", () => {
  const m = amLiveFallbackModel("tft", "InProgress", ROUND_PAYLOAD);
  assert.strictEqual(m.hasData, true);
  assert.strictEqual(m.board.length, 6);
  assert.deepStrictEqual(m.board[1], { name: "Xayah", star: 2, items: ["Infinity Edge"] });
  assert.strictEqual(m.players.length, 8);
  assert.deepStrictEqual(m.players[1], { place: 2, hp: 84, you: true });
  assert.deepStrictEqual(m.players[7], { place: 8, hp: 0, you: false });
  assert.strictEqual(m.place, 2);
  assert.strictEqual(m.sub, "TFT - 2nd of 8");
  // HP cell stays data-driven from coach.health; STAGE / LEVEL / GOLD stay "-"
  assert.deepStrictEqual(m.rows, [["STAGE", "-"], ["LEVEL", "-"], ["HP", "84"], ["GOLD", "-"]]);
});

test("placement falls back to the lobby's own row when standing is absent", () => {
  const { standing, ...p } = ROUND_PAYLOAD;
  assert.strictEqual(standing, 2);
  assert.strictEqual(amLiveFallbackModel("tft", "InProgress", p).place, 2);
});

test("board / lobby absent -> empty lists + the empty-state text, same panes", () => {
  const m = amLiveFallbackModel("tft", "InProgress", TFT_COACH_LIVE);
  assert.deepStrictEqual(m.board, []);
  assert.deepStrictEqual(m.players, []);
  assert.strictEqual(m.place, null);
  assert.match(m.build, /units appear/i);
  assert.match(m.map, /lobby/i);
  assert.doesNotMatch(allText(m), SR_WORDS);
});

test("untrusted board / lobby rows are sanitised and bounded", () => {
  const m = amLiveFallbackModel("tft", "InProgress", {
    tft_board: [
      // a non-ASCII byte (e-acute, built at runtime so this file stays ASCII)
      { name: "<img src=x>Ahri" + String.fromCharCode(0xe9), star: 9, items: ["A", 5, null, "B", "C", "D"] },
      { name: "", star: 2 }, "x", null, [],
      ...Array.from({ length: 20 }, (_, i) => ({ name: `U${i}`, star: 1, items: [] })),
    ],
    tft_players: [
      { standing: 1, health: 150, you: false },
      { standing: 99, health: 40, you: "yes" },
      { standing: 2, health: "x" },
      ...Array.from({ length: 12 }, () => ({ standing: 3, health: 50, you: false })),
    ],
  });
  assert.strictEqual(m.board[0].name, "<img src=x>Ahri");  // printable ASCII kept, rendered via textContent
  assert.strictEqual(m.board[0].star, 1);                   // out of range -> 1
  assert.deepStrictEqual(m.board[0].items, ["A", "B", "C"]); // strings only, max 3
  assert.ok(m.board.length <= 12);
  assert.ok(m.players.length <= 8);
  // S144-U-719: HP above the 0..100 pool is unknown (the overlay chip reads
  // the same row "-"). S144-U-720: an unknown HP at a real placement keeps
  // its row (hp null, drawn "-"); sorted by placement, unknown placement last
  assert.ok(!m.players.some((r) => r.hp === 150));
  assert.deepStrictEqual(m.players[0], { place: 1, hp: null, you: false });
  assert.deepStrictEqual(m.players[1], { place: 2, hp: null, you: false });
  assert.deepStrictEqual(m.players[2], { place: 3, hp: 50, you: false });
  assert.deepStrictEqual(m.players[m.players.length - 1], { place: null, hp: 40, you: false });
  for (const r of m.players) assert.ok(r.hp === null || (r.hp >= 0 && r.hp <= 100));
});

test("a row with neither a placement nor an HP (the start-of-game file) is skipped, never drawn as 0", () => {
  const m = amLiveFallbackModel("tft", "InProgress", {
    tft_players: [{ standing: null, health: null, you: true }, { standing: 0, health: null },
      { standing: 9, health: 101 }, { standing: 1.5, health: 0.5 }],
    standing: null, health: null, players_alive: null,
  });
  assert.deepStrictEqual(m.players, []);
  assert.strictEqual(m.place, null);
  assert.strictEqual(m.hasData, false);
  assert.deepStrictEqual(m.rows, EMPTY_STATS);
});

test("at most one 'you' row, and the lobby is re-sorted by placement", () => {
  const m = amLiveFallbackModel("tft", "InProgress", {
    tft_players: [
      { standing: 3, health: 50, you: true },
      { standing: 1, health: 90, you: true },
      { standing: 2, health: 70, you: false },
    ],
  });
  assert.deepStrictEqual(m.players.map((r) => r.place), [1, 2, 3]);
  assert.strictEqual(m.players.filter((r) => r.you).length, 1);
});

test("as-of provenance: the status line names the round file's game clock", () => {
  const m = amLiveFallbackModel("tft", "InProgress",
    { ...ROUND_PAYLOAD, tft_as_of: { game_s: 741, clock: "12:21", age_s: 18.5, basis: "combat_start" } });
  assert.strictEqual(m.asOf, "12:21");
  assert.strictEqual(m.status[1], "Board, HP and placement as of 12:21 (last combat start)");
  // a malformed clock is dropped, never echoed
  const bad = amLiveFallbackModel("tft", "InProgress",
    { ...ROUND_PAYLOAD, tft_as_of: { clock: "<b>9</b>" } });
  assert.strictEqual(bad.asOf, null);
  assert.strictEqual(bad.status[1], "Live");
});

// S144-U-808: the served coach.tft_live block (dashboard/_state_builder.py
// stamps it on every TFT envelope from tft/tft_standalone.py tft_live_status)
// is the status line's provenance. MEASURED on the recorded s136 run
// (ops/runtime/tft_qa/20261025-162857 rows 1-4, game clock 0:28-1:28): the
// standalone client, no round file yet, stage / level / HP / gold read from
// the screen, the server's own line "live data unavailable - vision only" -
// and the status said "Live". Recorded row 4's coach, identifiers dropped.
const TFT_GAME_START_SCREEN_READ = {
  mode: "tft", game_time_s: 83.8, stage: 1, round: 3, level: 1, gold: 0,
  health: 100, stage_round: "1-3", game_time: "1:28",
  tft_live: { source: "tft_standalone", live_api: false, eog: false,
              line: "TFT standalone client: live data unavailable - vision only." },
};

test("S144-U-808: a screen read with no round file is never called Live", () => {
  const m = amLiveFallbackModel("tft", "InProgress", TFT_GAME_START_SCREEN_READ);
  assert.strictEqual(m.hasData, true);
  assert.deepStrictEqual(m.rows, [["STAGE", "1-3"], ["LEVEL", "1"], ["HP", "100"], ["GOLD", "0"]]);
  assert.deepStrictEqual(m.status,
    ["TFT LIVE DATA", "Screen read - board and lobby after the first round"]);
  assert.doesNotMatch(m.status[1], /\blive\b/i);
});

test("S144-U-808: the round file's as-of still wins over the screen-read line", () => {
  const m = amLiveFallbackModel("tft", "InProgress", {
    ...TFT_GAME_START_SCREEN_READ,
    tft_as_of: { game_s: 98, clock: "1:38", age_s: 8.1, basis: "combat_start" },
    tft_live: { ...TFT_GAME_START_SCREEN_READ.tft_live, eog: true },
  });
  assert.strictEqual(m.status[1], "Board, HP and placement as of 1:38 (last combat start)");
  // A round file with no as-of (the pre-RM-953 server: recorded runs
  // 20261025-085349 / -104400 / -131926 served eog true, no tft_as_of, on
  // every row after the first) is not a screen read.
  const noAsOf = amLiveFallbackModel("tft", "InProgress", {
    ...TFT_GAME_START_SCREEN_READ, standing: 5,
    tft_live: { ...TFT_GAME_START_SCREEN_READ.tft_live, eog: true },
  });
  assert.strictEqual(noAsOf.status[1], "Live");
});

test("S144-U-808: Live only when the served source is not the vision-only client", () => {
  const live = amLiveFallbackModel("tft", "InProgress", {
    ...TFT_GAME_START_SCREEN_READ,
    tft_live: { source: "live_client", live_api: true, eog: false,
                line: "TFT: Live Client API connected." },
  });
  assert.strictEqual(live.status[1], "Live");
  // A payload with no provenance block keeps the old line (every served TFT
  // envelope carries one; only hand-built payloads lack it).
  const { tft_live: _drop, ...bare } = TFT_GAME_START_SCREEN_READ;
  assert.strictEqual(amLiveFallbackModel("tft", "InProgress", bare).status[1], "Live");
  // A malformed block is not provenance either.
  for (const junk of [null, "tft_standalone", [], { live_api: "false" }]) {
    const m = amLiveFallbackModel("tft", "InProgress",
      { ...TFT_GAME_START_SCREEN_READ, tft_live: junk });
    assert.strictEqual(m.status[1], "Live", JSON.stringify(junk));
  }
  // No data at all stays the Unavailable line whatever the block says.
  const none = amLiveFallbackModel("tft", "InProgress",
    { mode: "tft", tft_live: TFT_GAME_START_SCREEN_READ.tft_live });
  assert.strictEqual(none.status[1], "Unavailable - no live feed from the TFT client yet.");
});

// S144-U-812: the served "none" block (tft/tft_standalone.py tft_live_status
// when the server sees no in-game TFT phase or no standalone client) beside
// coach TFT values. Reachable mid-match: the LCU agent drops lcu.phase for a
// few seconds (dashboard/_liveclient.lcu_summary discards a snapshot older than
// 5 s), amStickyPhase holds InProgress, the RC app's health.tft_mode keeps
// mode_key "tft", and dashboard/_state_builder.py serves the RAW TFT coach file
// (no standalone fill, no as-of) under the "none" block. The status read
// "Live" while the server's own line said "TFT: no live data source.".
const TFT_NONE_BLOCK = { source: "none", live_api: false, eog: false,
                         line: "TFT: no live data source." };
const NO_SOURCE_LINE = "No live source detected - last saved read";

test("S144-U-812: coach values under a served none block are never called Live", () => {
  const m = amLiveFallbackModel("tft", "InProgress",
    { ...TFT_GAME_START_SCREEN_READ, tft_live: TFT_NONE_BLOCK });
  assert.strictEqual(m.hasData, true);
  assert.deepStrictEqual(m.rows, [["STAGE", "1-3"], ["LEVEL", "1"], ["HP", "100"], ["GOLD", "0"]]);
  assert.deepStrictEqual(m.status, ["TFT LIVE DATA", NO_SOURCE_LINE]);
  assert.notStrictEqual(m.status[1], "Live");
  // The sub line names no live feed either way; only the status changes.
  assert.strictEqual(m.sub, "TFT - stage 1-3");
});

test("S144-U-812: the none line keys on the served block only", () => {
  // No data stays the Unavailable line (the S144-U-811 ui_mock page).
  const empty = amLiveFallbackModel("tft", "InProgress", { mode: "tft", tft_live: TFT_NONE_BLOCK });
  assert.strictEqual(empty.status[1], "Unavailable - no live feed from the TFT client yet.");
  // An as-of clock still wins (it names its own provenance).
  const asOf = amLiveFallbackModel("tft", "InProgress", {
    ...TFT_GAME_START_SCREEN_READ, tft_live: TFT_NONE_BLOCK,
    tft_as_of: { game_s: 98, clock: "1:38", age_s: 8.1, basis: "combat_start" },
  });
  assert.strictEqual(asOf.status[1], "Board, HP and placement as of 1:38 (last combat start)");
  // A malformed none block is not provenance: live_api must be false.
  for (const junk of [{ source: "none" }, { source: "none", live_api: true },
                      { source: "None", live_api: false }, { source: ["none"], live_api: false }]) {
    const m = amLiveFallbackModel("tft", "InProgress",
      { ...TFT_GAME_START_SCREEN_READ, tft_live: junk });
    assert.strictEqual(m.status[1], "Live", JSON.stringify(junk));
  }
});

test("amOrdinal", () => {
  assert.deepStrictEqual([1, 2, 3, 4, 8].map(amOrdinal), ["1st", "2nd", "3rd", "4th", "8th"]);
  for (const bad of [0, 9, null, "2", NaN]) assert.strictEqual(amOrdinal(bad), "-");
});

test("unresolved-mode model carries the same list fields (empty)", () => {
  const m = amLiveFallbackModel("client", "InProgress", ROUND_PAYLOAD);
  assert.deepStrictEqual([m.board, m.players, m.place], [[], [], null]);
});

test("board / lobby model strings are 7-bit ASCII", () => {
  const m = amLiveFallbackModel("tft", "InProgress", ROUND_PAYLOAD);
  const txt = [m.sub, m.build, m.map,
    ...m.board.flatMap((u) => [u.name, ...u.items])].join(" | ");
  assert.ok(/^[\x20-\x7e]*$/.test(txt), txt);
});

// The LCU agent can drop /api/state.lcu.phase for several seconds mid-game
// (dashboard/_liveclient.lcu_summary discards snapshots older than 5s). With no
// :2999 feed in TFT that blink would flip the panes to "no in-game session"
// and back, so the effective phase holds through a blank.
test("amStickyPhase holds InProgress through a blank phase in the same mode", () => {
  const memo = {};
  assert.strictEqual(amStickyPhase(memo, "tft", "InProgress"), "InProgress");
  assert.strictEqual(amStickyPhase(memo, "tft", ""), "InProgress");
  assert.strictEqual(amStickyPhase(memo, "tft", "-"), "InProgress");
  assert.strictEqual(amStickyPhase(memo, "tft", null), "InProgress");
});

test("amStickyPhase releases on a definite phase and on a mode change", () => {
  const memo = {};
  amStickyPhase(memo, "tft", "InProgress");
  assert.strictEqual(amStickyPhase(memo, "tft", "EndOfGame"), "EndOfGame");
  assert.strictEqual(amStickyPhase(memo, "tft", ""), "");
  const memo2 = {};
  amStickyPhase(memo2, "tft", "InProgress");
  assert.strictEqual(amStickyPhase(memo2, "client", ""), "");
});

test("amStickyPhase never invents a live game from blanks alone", () => {
  const memo = {};
  assert.strictEqual(amStickyPhase(memo, "tft", ""), "");
  assert.strictEqual(amStickyPhase(memo, "client", "-"), "-");
});

// S144-U-1009: "Reconnect" is still the match. The server's tft_live block says
// whether the TFT client is up; without it the operator is out of the game.
test("a TFT Reconnect is the game only while the server sees the client", () => {
  const up = { tft_live: { source: "tft_standalone", live_api: false, eog: false } };
  const api = { tft_live: { source: "live_client", live_api: true, eog: false } };
  for (const p of [up, api]) {
    for (const m of ["tft", "TFT"]) assert.strictEqual(amTftReconnectPhase(m, "Reconnect", p), "InProgress");
  }
  const none = { tft_live: TFT_NONE_BLOCK };
  for (const p of [none, {}, null, { tft_live: null }, { tft_live: [] }, { tft_live: "tft_standalone" }]) {
    assert.strictEqual(amTftReconnectPhase("tft", "Reconnect", p), "Reconnect", JSON.stringify(p));
  }
  for (const m of ["sr", "client", "", null]) {
    assert.strictEqual(amTftReconnectPhase(m, "Reconnect", up), "Reconnect", String(m));
  }
  for (const ph of ["InProgress", "EndOfGame", "None", "-", ""]) {
    assert.strictEqual(amTftReconnectPhase("tft", ph, up), ph);
  }
});

// RM-949: the strip HP cell carries the same band as the overlay vitals HP
// cell for the same coach payload without a lobby (the overlay already bands
// it; the strip did not). hpBand is tftHpBand of the HP the strip paints: ""
// when the strip reads OUT or "-" (a lobby you-row at 0 HP reads OUT here; the
// overlay never reads the lobby for its own HP).
test("strip hpBand equals the overlay vitals band for the same payload", () => {
  const payloads = [];
  for (let hp = -2; hp <= 102; hp += 1) {
    payloads.push({ hp, standing: 4 });
    payloads.push({ hp, standing: -1, health: 30 });
    payloads.push({ hp: -1, standing: -1, health: hp });
  }
  for (const coach of payloads) {
    const m = amLiveFallbackModel("tft", "InProgress", coach);
    const v = tftOverlayModel({ mode_key: "tft", liveclient: {}, coach }).vitals[0];
    assert.strictEqual(m.hpBand, v.band, JSON.stringify(coach));
    const text = m.rows[2][1];
    assert.strictEqual(m.hpBand, tftHpBand(/^\d+$/.test(text) ? Number(text) : null),
      JSON.stringify(coach));
  }
});

test("strip hpBand is empty when the strip reads OUT or '-'", () => {
  assert.strictEqual(amLiveFallbackModel("tft", "InProgress", { hp: -9, standing: 8, health: 10 }).hpBand, "");
  assert.strictEqual(amLiveFallbackModel("tft", "InProgress", { hp: -1, standing: -1 }).hpBand, "");
  const youOut = amLiveFallbackModel("tft", "InProgress",
    { hp: -1, standing: -1, health: 12,
      tft_players: [{ standing: 1, health: 70 }, { standing: 8, health: 0, you: true }] });
  assert.strictEqual(youOut.rows[2][1], "OUT");
  assert.strictEqual(youOut.hpBand, "");
  assert.strictEqual(amLiveFallbackModel("tft", "InProgress", TFT_COACH_LIVE).hpBand, "");
  assert.strictEqual(amLiveFallbackModel("tft", "InProgress", { hp: 36, standing: 5 }).hpBand, "low");
  assert.strictEqual(amLiveFallbackModel("tft", "InProgress", { hp: 4, standing: 8 }).hpBand, "crit");
});

// S144-U-717: one stage rule on both screens. A stage is named only when the
// game has it - the RM-615 gate's structure (core/tft_stage_gate.py
// ordinal(): stage 1..7, round 1..4 in stage 1 and 1..7 after), the only
// reads the producer forwards. The dashboard strip used to paint any "N-M"
// string as given ("0-0", "12-34", "1-9") while its number branch and the
// overlay each applied a different, looser bound.
const STAGE_LEGAL = ["1-1", "1-4", "2-1", "2-7", "4-5", "7-1", "7-7"];
const STAGE_ILLEGAL = ["0-0", "0-3", "3-0", "1-5", "1-7", "1-9", "2-8", "2-9",
  "8-1", "9-9", "12-34", "10-1", "3-12"];

test("S144-U-717 dashboard strip names only a stage the game has", () => {
  for (const sr of STAGE_LEGAL) {
    const m = amLiveFallbackModel("tft", "InProgress", { stage_round: sr, level: 5 });
    assert.strictEqual(m.rows[0][1], sr, sr);
    // S144-U-832: the stage may now end the line (no "- phase" tail).
    assert.match(m.sub, new RegExp(`stage ${sr}( - |$)`), sr);
  }
  for (const sr of STAGE_ILLEGAL) {
    const m = amLiveFallbackModel("tft", "InProgress", { stage_round: sr, level: 5 });
    assert.deepStrictEqual(m.rows[0], ["STAGE", "-"], sr);
    assert.doesNotMatch(m.sub, /stage/, sr);
  }
});

test("S144-U-717 stage + round numbers obey the same structure, whole numbers only", () => {
  const cell = (p) => amLiveFallbackModel("tft", "InProgress", { ...p, level: 5 }).rows[0][1];
  assert.strictEqual(cell({ stage: 2, round: 7 }), "2-7");
  assert.strictEqual(cell({ stage: 1, round: 4 }), "1-4");
  assert.strictEqual(cell({ stage: 7, round: 7 }), "7-7");
  for (const p of [{ stage: 1, round: 5 }, { stage: 8, round: 1 }, { stage: 3, round: 8 },
    { stage: 9, round: 9 }, { stage: 0, round: 2 }, { stage: 2.5, round: 1 },
    { stage: 2, round: 1.4 }, { stage: "2", round: "1" }, { stage: true, round: 1 }]) {
    assert.strictEqual(cell(p), "-", JSON.stringify(p));
  }
});

test("S144-U-717 an illegal stage_round falls through to a legal stage, never paints itself", () => {
  const m = amLiveFallbackModel("tft", "InProgress", { stage_round: "0-0", stage: 3, round: 2 });
  assert.strictEqual(m.rows[0][1], "3-2");
  const s = amLiveFallbackModel("tft", "InProgress", { stage_round: "9-9", stage: "4-2" });
  assert.strictEqual(s.rows[0][1], "4-2");
});

test("S144-U-717 the dashboard strip and the overlay vitals read the same stage", () => {
  const payloads = [];
  for (const sr of [...STAGE_LEGAL, ...STAGE_ILLEGAL, "", " 3 - 2 ", "<b>9-9</b>"]) {
    payloads.push({ stage_round: sr, level: 5 });
    payloads.push({ stage: sr, level: 5 });
  }
  for (let s = -1; s <= 10; s += 1) {
    for (let r = -1; r <= 10; r += 1) payloads.push({ stage: s, round: r, level: 5 });
  }
  payloads.push({ stage: 2.5, round: 1, level: 5 }, { stage: 2, round: 1.5, level: 5 });
  for (const coach of payloads) {
    const strip = amLiveFallbackModel("tft", "InProgress", coach).rows[0][1];
    const vit = tftOverlayModel({ mode_key: "tft", liveclient: {}, coach })
      .vitals.find((v) => v.key === "stage").text;
    assert.strictEqual(strip, vit, JSON.stringify(coach));
  }
});

// S144-U-718: a TFT vital, placement or lobby HP is a whole number or no
// data. tft/tft_placement.py _int (the producer's own reader) turns a
// non-integer float into None; both screens used to ROUND one instead, so a
// 0.4 HP lobby row read "out" / "OUT" (a false elimination), 1.6 standing
// read "2nd", 5.5 level "6" and 99.6 HP "100".
const OPP = (health, standing) => ({ standing, health, you: false });

test("S144-U-718 a fractional lobby HP or standing is no data, never rounded", () => {
  const m = amLiveFallbackModel("tft", "InProgress", {
    tft_players: [OPP(0.4, 5), OPP(99.6, 1), OPP(-0.4, 7), OPP(55, 1.6), OPP(40, 3), OPP(0, 8)],
  });
  // unknown HP is null, never drawn as 0 / "out" (S144-U-720: its placed row
  // stays, "-"); the fractional standing is an unknown placement (sorted
  // last), not "2nd"
  assert.deepStrictEqual(m.players, [
    { place: 1, hp: null, you: false },
    { place: 3, hp: 40, you: false },
    { place: 5, hp: null, you: false },
    { place: 7, hp: null, you: false },
    { place: 8, hp: 0, you: false },
    { place: null, hp: 55, you: false },
  ]);
  const chips = tftOverlayModel({
    mode_key: "tft", liveclient: {},
    coach: { tft_players: [OPP(0.4, 5), OPP(99.6, 1), OPP(-0.4, 7), OPP(40, 3), OPP(0, 8)] },
  }).lobby.map((c) => c.text);
  assert.deepStrictEqual(chips, ["40", "-", "-", "-", "OUT"]);
});

test("S144-U-718 a fractional own vital or placement reads no data on both screens", () => {
  for (const [coach, key, cell] of [
    [{ level: 5.5, gold: 30 }, "level", 1],
    [{ level: 5, gold: 12.5 }, "gold", 3],
    [{ level: 5, hp: 99.6, health: 99.6 }, "hp", 2],
  ]) {
    const strip = amLiveFallbackModel("tft", "InProgress", coach).rows[cell];
    assert.strictEqual(strip[1], "-", JSON.stringify(coach));
    const vit = tftOverlayModel({ mode_key: "tft", liveclient: {}, coach })
      .vitals.find((v) => v.key === key).text;
    assert.strictEqual(vit, "-", JSON.stringify(coach));
  }
  // a whole hp beside a fractional one: the fractional read falls through
  const fb = amLiveFallbackModel("tft", "InProgress", { level: 5, hp: 99.6, health: 72 });
  assert.strictEqual(fb.rows[2][1], "72");
  assert.strictEqual(amLiveFallbackModel("tft", "InProgress", { level: 5, standing: 2.5 }).place, null);
  const place = tftOverlayModel({ mode_key: "tft", liveclient: {}, coach: { standing: 2.5 } })
    .vitals.find((v) => v.key === "place").text;
  assert.strictEqual(place, "-");
  for (const n of [1.6, 2.5, 7.4, 0.6]) assert.strictEqual(amOrdinal(n), "-", String(n));
  assert.strictEqual(amOrdinal(2), "2nd");
});

test("S144-U-718 the dashboard lobby and the overlay chips read the same opponent HP", () => {
  // S144-U-719 adds the values above the 0..100 pool (101, 150, 999, 1000):
  // the dashboard kept them (0..999) while the overlay chip read "-".
  for (const h of [-1, -0.4, 0, 0.4, 0.5, 1, 1.5, 20, 20.5, 40, 73, 99.6, 100,
    101, 150, 999, 1000, "50", true, null]) {
    const dash = amLiveFallbackModel("tft", "InProgress", { tft_players: [OPP(h, 2)] }).players;
    const lob = tftOverlayModel({ mode_key: "tft", liveclient: {}, coach: { tft_players: [OPP(h, 2)] } }).lobby;
    const chip = lob[0].text;
    // S144-U-720: the placed row is on both screens whatever its HP; an
    // unknown HP is "-" on both (the dashboard used to drop the row).
    assert.strictEqual(dash.length, 1, JSON.stringify(h));
    const hp = dash[0].hp;
    assert.strictEqual(hp === null ? "-" : hp > 0 ? String(hp) : "OUT", chip, JSON.stringify(h));
  }
});

// S144-U-720: the dashboard lobby dropped a row whose HP is unknown (null,
// fractional, above the pool) while the overlay chip showed it "-", so a real
// placement left a gap ("2nd..8th", no 1st) and the head counted 7 players.
test("S144-U-720 an unknown HP at a real placement keeps its row, sorted alive / unknown / out", () => {
  const m = amLiveFallbackModel("tft", "InProgress", {
    tft_players: [OPP(150, 1), OPP(64, 2), OPP(null, 3), { standing: 4, health: 30, you: true },
      OPP(0, 8), OPP(null, null)],
  });
  assert.deepStrictEqual(m.players, [
    { place: 1, hp: null, you: false },
    { place: 2, hp: 64, you: false },
    { place: 3, hp: null, you: false },
    { place: 4, hp: 30, you: true },
    { place: 8, hp: 0, you: false },
  ]);
  // a tie in placement (bad data): alive by HP, then unknown, then out - the
  // overlay chips' own order (overlay_tft.js _lobby)
  const tie = amLiveFallbackModel("tft", "InProgress", {
    tft_players: [OPP(0, 3), OPP(null, 3), OPP(20, 3), OPP(60, 3)],
  }).players.map((r) => r.hp);
  assert.deepStrictEqual(tie, [60, 20, null, 0]);
});

test("S144-U-720 a local row with a placement but unknown HP gives the placement, never OUT", () => {
  const m = amLiveFallbackModel("tft", "InProgress", {
    tft_players: [{ standing: 3, health: null, you: true }, OPP(80, 1)],
  });
  assert.strictEqual(m.place, 3);
  // S144-U-721: a two-row lobby is no lobby size for a 3rd place; the
  // placement stands alone, never "3rd of 2"
  assert.strictEqual(m.sub, "TFT - 3rd");
  assert.strictEqual(m.rows[2][1], "-");
  assert.strictEqual(m.hpBand, "");
  assert.strictEqual(m.hasData, true);
});

test("S144-U-721 the sub line names \"of <n>\" only when the lobby rows are an honest lobby size", () => {
  const lobby = (n, you) => Array.from({ length: n }, (_, i) => (
    { standing: i + 1, health: 90 - i * 10, you: i + 1 === you }));
  const sub = (p) => amLiveFallbackModel("tft", "InProgress", p).sub;
  // a whole lobby, any size 2..8, at or above the placement: "<place> of <n>"
  assert.strictEqual(sub({ standing: 2, tft_players: lobby(8, 2) }), "TFT - 2nd of 8");
  assert.strictEqual(sub({ standing: 3, tft_players: lobby(3, 3) }), "TFT - 3rd of 3");
  assert.strictEqual(sub({ standing: 1, tft_players: lobby(2, 1) }), "TFT - 1st of 2");
  // a partial lobby smaller than the placement: never "3rd of 2" / "8th of 7"
  assert.strictEqual(sub({ standing: 3, tft_players: lobby(2, 0) }), "TFT - 3rd");
  assert.strictEqual(sub({ standing: 8, tft_players: lobby(7, 0) }), "TFT - 8th");
  // one row is no lobby ("1st of 1")
  assert.strictEqual(sub({ standing: 1, tft_players: lobby(1, 1) }), "TFT - 1st");
  // no lobby at all: no guessed "of 8" (the Post Game Review rule, S144-U-450)
  assert.strictEqual(sub({ standing: 4 }), "TFT - 4th");
  assert.strictEqual(sub({ standing: 4, tft_players: [] }), "TFT - 4th");
  // the sub line's n is the LOBBY head's M ("<alive> of <M> alive")
  for (let n = 2; n <= 8; n += 1) {
    const m = amLiveFallbackModel("tft", "InProgress", { standing: 2, tft_players: lobby(n, 2) });
    assert.strictEqual(m.sub, `TFT - 2nd of ${m.players.length}`);
  }
});
