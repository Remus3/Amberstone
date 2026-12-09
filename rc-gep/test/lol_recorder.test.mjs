// rc-gep/test/lol_recorder.test.mjs
//
// The League post-game recorder (s185 C33): in-game League GEP (5426) is
// buffered in the main process only, other players are dropped at ingest,
// nothing reaches the renderer until the match-end signal, the store keeps the
// last N games in userData, and features.js never registers the launcher
// (10902) or a champ-select / lobby feature. Fake GEP emitter, fake ipcMain,
// fake window: no Electron, no Overwolf, no game. Run: node --test
//
// ASCII only.

import test from "node:test";
import assert from "node:assert/strict";
import { EventEmitter } from "node:events";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import vm from "node:vm";
import { fileURLToPath } from "node:url";

import {
  LOL_FEATURES,
  LOL_GAME_IDS,
  LOL_INFO_KEYS,
  LOL_FORBIDDEN_FEATURES,
  assertLolFeaturesSafe,
  isLolGameId,
  isTftGameId,
  FEATURES,
  TFT_GAME_IDS,
} from "../src/features.js";
import {
  IPC_LEAGUE_LAST_REVIEW,
  IPC_LEAGUE_REVIEW_READY,
  RECORDER_STATE,
  createLolRecorder,
  createLolStore,
  wireLolIpc,
  scrubActivePlayer,
  scrubOwnPlayer,
  scrubOwnEvents,
  gepPayloads,
} from "../src/lol_recorder.js";
import { wireGep, wireLolGep } from "../src/main.js";
import { lolReview } from "../renderer/lol_model.js";
import { loadLeagueRecord, renderLolReview } from "../renderer/app.js";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const SRC = path.join(HERE, "..", "src");
const silentLogger = { info: () => {}, warn: () => {}, error: () => {} };

// ---------------------------------------------------------------------------
// Fixtures in the ow-electron flat shape {gameId, feature, category, key, value}
// (https://dev.overwolf.com/ow-electron/live-game-data-gep/supported-games/
// league-of-legends). Values may be JSON strings, as GEP sends them.
// ---------------------------------------------------------------------------
const ME = { riotId: "Moonlit#AMB", riotIdGameName: "Moonlit", summonerName: "Moonlit" };

function activePlayer(extra = {}) {
  return {
    ...ME,
    level: 3,
    currentGold: 512,
    abilities: { Q: { abilityLevel: 1 } },
    championStats: { currentHealth: 500 },
    fullRunes: {
      keystone: { id: 8005, displayName: "Press the Attack" },
      primaryRuneTree: { id: 8000, displayName: "Precision" },
      secondaryRuneTree: { id: 8400, displayName: "Resolve" },
      generalRunes: [
        { id: 8005, displayName: "Press the Attack" },
        { id: 9111, displayName: "Triumph" },
        { id: 9104, displayName: "Legend: Alacrity" },
        { id: 8014, displayName: "Coup de Grace" },
        { id: 8444, displayName: "Second Wind" },
        { id: 8451, displayName: "Overgrowth" },
      ],
      statRunes: [{ id: 5005 }],
    },
    ...extra,
  };
}

function playerRow(name, champ, items, level, extra = {}) {
  return {
    riotId: name + "#TAG",
    riotIdGameName: name,
    summonerName: name,
    championName: champ,
    position: "BOTTOM",
    team: "ORDER",
    level,
    isDead: false,
    respawnTimer: 0,
    items,
    scores: { kills: 2, deaths: 1, assists: 3, creepScore: 88, wardScore: 9.5 },
    summonerSpells: {
      summonerSpellOne: { displayName: "Flash" },
      summonerSpellTwo: { displayName: "Heal" },
    },
    runes: { keystone: { displayName: "Press the Attack" } },
    ...extra,
  };
}

function allPlayers(myItems, myLevel) {
  return [
    playerRow("Enemy", "Darius", [{ itemID: 3071, displayName: "Black Cleaver", slot: 0 }], 9, { team: "CHAOS" }),
    playerRow("Moonlit", "Jinx", myItems, myLevel, { riotId: "Moonlit#AMB" }),
    playerRow("Ally", "Lulu", [], 7),
  ];
}

function info(feature, key, value, gameId = 5426) {
  return { gameId, feature, category: feature === "matchState" ? "game_info" : feature, key, value };
}

const EVENTS_MID = {
  Events: [
    { EventID: 0, EventName: "GameStart", EventTime: 0.05 },
    { EventID: 1, EventName: "ChampionKill", EventTime: 300, KillerName: "Moonlit", VictimName: "Enemy", Assisters: ["Ally"] },
    { EventID: 2, EventName: "FirstBlood", EventTime: 300, Recipient: "Moonlit" },
    { EventID: 3, EventName: "ChampionKill", EventTime: 420, KillerName: "Enemy", VictimName: "Ally", Assisters: [] },
    { EventID: 4, EventName: "ChampionKill", EventTime: 500, KillerName: "Enemy", VictimName: "Moonlit", Assisters: ["Other"] },
    { EventID: 5, EventName: "DragonKill", EventTime: 600, KillerName: "Ally", Assisters: ["Moonlit"], DragonType: "Fire", Stolen: "False" },
    { EventID: 6, EventName: "BaronKill", EventTime: 900, KillerName: "Enemy", Assisters: [], Stolen: "False" },
  ],
};
const EVENTS_END = {
  Events: EVENTS_MID.Events.concat([{ EventID: 7, EventName: "GameEnd", EventTime: 1720.5, Result: "Win" }]),
};

const BOOTS = { itemID: 1001, displayName: "Boots", slot: 0, consumable: false };
const POT = { itemID: 2003, displayName: "Health Potion", slot: 1, consumable: true };
const YMU = { itemID: 3031, displayName: "Infinity Edge", slot: 2, consumable: false };

// Drive one whole game through a recorder; stop before the end signal unless asked.
function playGame(rec, { end = true, asStrings = true } = {}) {
  const enc = (v) => (asStrings ? JSON.stringify(v) : v);
  rec.gameDetected(5426);
  rec.ingestInfo(info("matchState", "matchId", "7632720723"));
  rec.ingestInfo(info("matchState", "queueId", "420"));
  rec.ingestInfo(info("live_client_data", "game_data", enc({ gameMode: "CLASSIC", gameTime: 10 })));
  rec.ingestInfo(info("live_client_data", "active_player", enc(activePlayer())));
  rec.ingestInfo(info("live_client_data", "all_players", enc(allPlayers([BOOTS, POT], 1))));
  rec.ingestInfo(info("live_client_data", "game_data", enc({ gameTime: 400 })));
  rec.ingestInfo(info("live_client_data", "all_players", enc(allPlayers([BOOTS, POT], 6))));
  rec.ingestInfo(info("live_client_data", "game_data", enc({ gameTime: 900 })));
  rec.ingestInfo(info("live_client_data", "all_players", enc(allPlayers([BOOTS, YMU], 11))));
  rec.ingestInfo(info("live_client_data", "events", enc(EVENTS_MID)));
  if (end) rec.ingestInfo(info("live_client_data", "events", enc(EVENTS_END)));
}

function memStore() {
  const saved = [];
  return {
    saved,
    save: async (r) => {
      saved.push(r);
      return { ok: true };
    },
    latest: async () => (saved.length ? saved[saved.length - 1] : null),
  };
}

const tick = () => new Promise((r) => setImmediate(r));

// ---------------------------------------------------------------------------
// features.js guards
// ---------------------------------------------------------------------------
test("League ids: in-game 5426 only, never the launcher 10902, kept apart from TFT", () => {
  assert.deepEqual([...LOL_GAME_IDS], [5426]);
  assert.equal(isLolGameId(5426), true);
  assert.equal(isLolGameId("5426"), true);
  assert.equal(isLolGameId(10902), false);
  assert.equal(isLolGameId(28164), false);
  // The TFT list is untouched by the League addition.
  assert.deepEqual([...TFT_GAME_IDS].sort((a, b) => a - b), [28162, 28164]);
  assert.equal(isTftGameId(5426), false);
  for (const f of LOL_FEATURES) assert.equal(FEATURES.includes(f), false, "League feature leaked into TFT: " + f);
});

test("features.js: 5426 keeps its banned list; no champ-select / lobby / launcher feature on 5426", () => {
  assert.deepEqual([...LOL_FEATURES], ["live_client_data", "matchState"]);
  for (const bad of ["champ_select", "lobby_info", "game_flow", "lcu_info", "end_game", "summoner_info", "teams", "team_frames", "chat", "augments"]) {
    assert.equal(LOL_FEATURES.includes(bad), false, bad);
    assert.equal(LOL_FORBIDDEN_FEATURES.includes(bad), true, "forbidden list misses " + bad);
    assert.throws(() => assertLolFeaturesSafe(["live_client_data", bad]), new RegExp(bad));
  }
  assert.doesNotThrow(() => assertLolFeaturesSafe(LOL_FEATURES));
  // Source scan (s185 C36): the launcher id appears in code (comments
  // stripped) exactly once, as the LOL_LAUNCHER_GAME_ID constant in features.js.
  const hits = [];
  for (const name of fs.readdirSync(SRC)) {
    const raw = fs.readFileSync(path.join(SRC, name), "utf8");
    raw
      .split("\n")
      .map((l) => l.replace(/\/\/.*$/, ""))
      .forEach((l) => {
        if (/\b10902\b/.test(l)) hits.push(name + ": " + l.trim());
      });
  }
  assert.deepEqual(hits, ["features.js: export const LOL_LAUNCHER_GAME_ID = 10902;"]);
  // The live_client_data port (an LCU-style secret) is not an allowed key.
  assert.equal(LOL_INFO_KEYS.live_client_data.includes("port"), false);
});

test("wireLolGep enables 5426 with LOL_FEATURES and 10902 with end_game only; TFT ids are not enabled by it", () => {
  const gep = new EventEmitter();
  const calls = [];
  wireLolGep({
    gep,
    recorder: createLolRecorder({ store: memStore(), logger: silentLogger }),
    logger: silentLogger,
    setFeatures: (gameId, features) => {
      calls.push({ gameId, features });
      return Promise.resolve({ ok: true });
    },
  });
  const flags = {};
  for (const id of [10902, 28164, 5426]) {
    gep.emit("game-detected", { gameId: id, enable: () => (flags[id] = true) });
  }
  assert.deepEqual(flags, { 5426: true, 10902: true });
  assert.equal(calls.length, 2);
  assert.deepEqual(calls.map((c) => c.gameId), [10902, 5426]);
  assert.deepEqual([...calls[0].features], ["end_game"]);
  assert.deepEqual([...calls[1].features], ["live_client_data", "matchState"]);
});

test("the TFT wiring forwards nothing for a League game (TFT path unchanged for TFT ids)", async () => {
  const gep = new EventEmitter();
  const sent = [];
  wireGep({ gep, forwarder: { send: (e) => (sent.push(e), Promise.resolve({})) }, logger: silentLogger, setFeatures: () => Promise.resolve() });
  gep.emit("new-game-event", { gameId: 5426, feature: "matchState", name: "matchStart" });
  gep.emit("new-info-update", info("live_client_data", "all_players", "[]"));
  gep.emit("new-game-event", { gameId: 28164, name: "round_start" });
  await tick();
  assert.equal(sent.length, 1);
  assert.equal(sent[0].gameId, 28164);
});

// ---------------------------------------------------------------------------
// Recorder state machine
// ---------------------------------------------------------------------------
test("in-game snapshots are buffered; nothing is saved or announced before the match end", async () => {
  const store = memStore();
  const announced = [];
  const rec = createLolRecorder({ store, logger: silentLogger, onRecord: (r) => announced.push(r), now: () => new Date("2026-12-09T10:00:00Z") });
  assert.equal(rec.state(), RECORDER_STATE.IDLE);
  playGame(rec, { end: false });
  await tick();
  assert.equal(rec.state(), RECORDER_STATE.IN_GAME);
  assert.equal(rec.isGameActive(), true);
  assert.equal(store.saved.length, 0, "nothing persisted as a review mid-game");
  assert.equal(announced.length, 0, "nothing announced mid-game");
  const buf = rec._buffer();
  assert.equal(buf.snapshots.length, 3, "one snapshot per own-row change");
  assert.deepEqual(buf.snapshots.map((s) => s.gameTime), [10, 400, 900]);

  rec.ingestInfo(info("live_client_data", "events", JSON.stringify(EVENTS_END)));
  await tick();
  assert.equal(rec.state(), RECORDER_STATE.ENDED);
  assert.equal(rec.isGameActive(), false);
  assert.equal(store.saved.length, 1);
  assert.equal(announced.length, 1);
  const r = store.saved[0];
  assert.equal(r.end_signal, "GameEnd");
  assert.equal(r.match_id, "7632720723");
  assert.equal(r.recorded_at, "2026-12-09T10:00:00.000Z");
  assert.equal(r.match_state.queueId, 420);

  // The stored record renders through the existing view model.
  const v = lolReview(r);
  assert.equal(v.result, "win");
  assert.equal(v.champion, "Jinx");
  assert.equal(v.role, "Bot");
  assert.equal(v.queue, "Ranked Solo/Duo");
  assert.equal(v.durationS, 1720.5);
  assert.equal(v.kills, 2);
  assert.equal(v.cs, 88);
  assert.deepEqual(v.spells, ["Flash", "Heal"]);
  assert.equal(v.runes.keystone, "Press the Attack");
  assert.deepEqual(v.levels.map((l) => l.level), [6, 11]);
  assert.deepEqual(v.buildOrder, [
    { t: 10, name: "Boots" },
    { t: 900, name: "Infinity Edge" },
  ]);
  assert.deepEqual(
    v.events.map((e) => e.kind + ":" + (e.detail || "")),
    ["kill:First blood", "death:", "objective:Infernal dragon"]
  );
});

test("updates after the end signal are ignored until the next game; matchEnd also ends a game", async () => {
  const store = memStore();
  const rec = createLolRecorder({ store, logger: silentLogger });
  playGame(rec);
  await tick();
  rec.ingestInfo(info("live_client_data", "all_players", JSON.stringify(allPlayers([YMU], 18))));
  assert.equal(rec.state(), RECORDER_STATE.ENDED, "a post-end own-row update does not re-open the game");
  rec.ingestInfo(info("matchState", "matchId", "7632720723"));
  assert.equal(rec.state(), RECORDER_STATE.ENDED, "a repeat of the finished match id does not re-open it");
  rec.ingestInfo(info("live_client_data", "events", JSON.stringify(EVENTS_END)));
  await tick();
  assert.equal(store.saved.length, 1, "post-end updates neither re-open nor re-save");
  assert.equal(rec.isGameActive(), false);
  rec.ingestInfo(info("matchState", "matchId", "7632720999"));
  assert.equal(rec.state(), RECORDER_STATE.IN_GAME, "a new match id opens the next game");
  rec.gameExited(5426);

  rec.gameExited(5426);
  assert.equal(rec.state(), RECORDER_STATE.IDLE);

  // Second game ends on the (deprecated) matchState matchEnd event instead.
  rec.gameDetected(5426);
  rec.ingestInfo(info("live_client_data", "active_player", activePlayer()));
  rec.ingestInfo(info("live_client_data", "game_data", { gameTime: 30 }));
  rec.ingestInfo(info("live_client_data", "all_players", allPlayers([BOOTS], 2)));
  assert.equal(rec.isGameActive(), true);
  rec.ingestEvent({ gameId: 5426, feature: "matchState", name: "matchEnd", data: null });
  await tick();
  assert.equal(store.saved.length, 2);
  assert.equal(store.saved[1].end_signal, "matchEnd");
});

test("a game that exits with no end signal is dropped, never shown", async () => {
  const store = memStore();
  const announced = [];
  const rec = createLolRecorder({ store, logger: silentLogger, onRecord: (r) => announced.push(r) });
  playGame(rec, { end: false });
  rec.gameExited(5426);
  await tick();
  assert.equal(rec.state(), RECORDER_STATE.IDLE);
  assert.equal(rec.isGameActive(), false);
  assert.equal(store.saved.length, 0);
  assert.equal(announced.length, 0);
  assert.equal(rec._buffer(), null);
});

// ---------------------------------------------------------------------------
// Own player only, at ingest
// ---------------------------------------------------------------------------
test("other players' rows and names are dropped at ingest, not at render", () => {
  const rec = createLolRecorder({ store: memStore(), logger: silentLogger });
  playGame(rec, { end: false });
  const buf = rec._buffer();
  const lcd = buf.live_client_data;
  assert.equal(lcd.all_players.length, 1);
  assert.equal(lcd.all_players[0].championName, "Jinx");
  assert.equal("team" in lcd.all_players[0], false);
  assert.equal("respawnTimer" in lcd.all_players[0], false);
  // The active player keeps names and runes only (no live stats, no gold).
  assert.deepEqual(Object.keys(lcd.active_player).sort(), ["fullRunes", "riotId", "riotIdGameName", "summonerName"]);
  // No other player's name survives anywhere in the buffer.
  const text = JSON.stringify(buf);
  for (const other of ["Enemy", "Ally", "Other", "Darius", "Lulu", "Black Cleaver"]) {
    assert.equal(text.includes(other), false, other + " leaked into the buffer");
  }
  // Events not involving the user are gone (the ally-only kill, the enemy baron).
  const names = lcd.events.Events.map((e) => e.EventName + "@" + e.EventTime);
  assert.deepEqual(names, ["ChampionKill@300", "FirstBlood@300", "ChampionKill@500", "DragonKill@600"]);
});

test("an all_players update before the active player is known is dropped whole", () => {
  const rec = createLolRecorder({ store: memStore(), logger: silentLogger });
  rec.gameDetected(5426);
  rec.ingestInfo(info("live_client_data", "game_data", { gameTime: 5 }));
  rec.ingestInfo(info("live_client_data", "all_players", allPlayers([BOOTS], 1)));
  const buf = rec._buffer();
  assert.equal(buf.live_client_data.all_players, undefined);
  assert.equal(buf.snapshots.length, 0);
});

test("scrub helpers keep only the own fields the review reads", () => {
  assert.equal(scrubActivePlayer(null), null);
  assert.equal(scrubActivePlayer("not json"), null);
  const ap = scrubActivePlayer({ active_player: activePlayer() });
  assert.equal(ap.riotId, "Moonlit#AMB", "the documented {active_player: {...}} wrapper is unwrapped");
  assert.equal("statRunes" in ap.fullRunes, false);
  const own = scrubOwnPlayer(playerRow("Moonlit", "Jinx", [BOOTS, { itemID: 0 }, "junk"], 4));
  assert.deepEqual(own.items, [{ itemID: 1001, displayName: "Boots", slot: 0, consumable: false }]);
  const ev = scrubOwnEvents(EVENTS_MID.Events, new Set(["moonlit", "moonlit#amb"]));
  const kill = ev.find((e) => e.EventID === 1);
  assert.equal("VictimName" in kill, false);
  assert.equal("Assisters" in kill, false);
  const death = ev.find((e) => e.EventID === 4);
  assert.equal("KillerName" in death, false);
  assert.equal(death.VictimName, "Moonlit");
  const drag = ev.find((e) => e.EventID === 5);
  assert.deepEqual(drag.Assisters, ["Moonlit"]);
  assert.equal("KillerName" in drag, false);
});

// ---------------------------------------------------------------------------
// Malformed or missing payloads
// ---------------------------------------------------------------------------
test("malformed, missing and off-list payloads never throw and never record", async () => {
  const store = memStore();
  const rec = createLolRecorder({ store, logger: silentLogger });
  const junk = [
    undefined,
    null,
    "string",
    42,
    [],
    {},
    { feature: "live_client_data" },
    info("live_client_data", "active_player", "{not json"),
    info("live_client_data", "all_players", "{}"),
    info("live_client_data", "events", "[[["),
    info("live_client_data", "port", "53988"),
    info("matchState", "queueId", "not-a-number"),
    // end_game is read from the launcher id only (s185 C36): on the in-game id
    // 5426, as a string or an object, it is dropped at ingest.
    info("end_game", "lol_end_game_stats", JSON.stringify({ gameLength: 1800, teams: [] })),
    info("end_game", "lol_end_game_stats", { gameLength: 1800, teams: [] }),
    info("champ_select", "raw", "{}"),
    info("live_client_data", "all_players", "[]", 10902),
  ];
  for (const j of junk) {
    assert.doesNotThrow(() => rec.ingestInfo(j));
    assert.doesNotThrow(() => rec.ingestEvent(j));
  }
  await tick();
  assert.equal(store.saved.length, 0);
  const buf = rec._buffer();
  if (buf) {
    assert.equal(JSON.stringify(buf).includes("53988"), false, "port is never buffered");
    assert.equal(JSON.stringify(buf).includes("gameLength"), false, "end_game is never buffered");
    assert.equal(buf.match_state.queueId, undefined);
  }
});

test("the native {info: {category: {key: value}}} shape and string/object values are both read", async () => {
  const store = memStore();
  const rec = createLolRecorder({ store, logger: silentLogger });
  rec.gameDetected(5426);
  rec.ingestInfo({ gameId: 5426, feature: "matchState", info: { game_info: { queueId: "450" } } });
  rec.ingestInfo({ gameId: 5426, feature: "live_client_data", info: { live_client_data: { active_player: JSON.stringify(activePlayer({ fullRunes: undefined })) } } });
  rec.ingestInfo(info("live_client_data", "game_data", { gameTime: 60 }));
  rec.ingestInfo(info("live_client_data", "all_players", allPlayers([BOOTS], 3).map((p) => ({ ...p, runes: undefined }))));
  rec.ingestInfo(info("live_client_data", "events", { Events: [{ EventID: 9, EventName: "GameEnd", EventTime: 900, Result: "Lose" }] }));
  await tick();
  assert.equal(store.saved.length, 1);
  const v = lolReview(store.saved[0]);
  assert.equal(v.queue, "ARAM");
  assert.equal(v.result, "loss");
  assert.equal(v.runes, null, "missing runes render as an omitted block, not a crash");
  assert.ok(!/undefined|NaN/.test(renderLolReview(store.saved[0])));
});

test("gepPayloads reads both the (payload) and the (event, gameId, ...payloads) handler shapes", () => {
  assert.deepEqual(gepPayloads([{ gameId: 5426, feature: "x" }]), [{ gameId: 5426, feature: "x" }]);
  const got = gepPayloads([{ sender: {} }, 5426, { feature: "a", key: "b", value: 1 }]);
  assert.equal(got.length, 1);
  assert.equal(got[0].gameId, 5426);
  assert.equal(got[0].feature, "a");
  assert.deepEqual(gepPayloads([]), []);
});

// ---------------------------------------------------------------------------
// IPC guard: no League data to any window while a game is active
// ---------------------------------------------------------------------------
function fakeIpc() {
  const handlers = {};
  return { handlers, handle: (ch, fn) => (handlers[ch] = fn) };
}
function fakeWindow() {
  const sent = [];
  const webContents = { send: (ch, ...a) => sent.push({ ch, a }) };
  return { sent, webContents, isDestroyed: () => false };
}

test("guard: no IPC send and no League record reaches the window while a game is active", async () => {
  const store = memStore();
  const ipc = fakeIpc();
  const win = fakeWindow();
  let wired;
  const rec = createLolRecorder({ store, logger: silentLogger, onRecord: (r) => wired.notifyReady(r) });
  wired = wireLolIpc({ ipcMain: ipc, recorder: rec, store, window: win, logger: silentLogger });
  const ask = () => ipc.handlers[IPC_LEAGUE_LAST_REVIEW]({ sender: win.webContents });

  // Before any game: nothing stored, the empty state.
  assert.deepEqual(await ask(), { status: "ok", record: null });

  playGame(rec, { end: false });
  await tick();
  assert.deepEqual(await ask(), { status: "in-game", record: null });
  // A direct notify attempt mid-game is refused (defence in depth).
  assert.equal(wired.notifyReady({ any: 1 }), false);
  assert.equal(win.sent.length, 0, "no IPC send during the game");

  rec.ingestInfo(info("live_client_data", "events", JSON.stringify(EVENTS_END)));
  await tick();
  await tick();
  assert.equal(win.sent.length, 1);
  assert.equal(win.sent[0].ch, IPC_LEAGUE_REVIEW_READY);
  assert.deepEqual(win.sent[0].a, [], "the ready signal carries no game data");
  const after = await ask();
  assert.equal(after.status, "ok");
  assert.equal(after.record.match_id, "7632720723");

  // The next game hides even the previous review until it ends.
  rec.gameExited(5426);
  rec.gameDetected(5426);
  assert.deepEqual(await ask(), { status: "in-game", record: null });
  assert.equal(win.sent.length, 1);

  // An unknown sender gets nothing.
  rec.gameExited(5426);
  assert.deepEqual(await ipc.handlers[IPC_LEAGUE_LAST_REVIEW]({ sender: {} }), { status: "untrusted-sender", record: null });
});

test("guard: a game that starts while the stored review is being read still gets nothing", async () => {
  const ipc = fakeIpc();
  const win = fakeWindow();
  let rec;
  const store = {
    latest: async () => {
      rec.gameDetected(5426); // the game starts mid-read
      return { match_id: "old" };
    },
  };
  rec = createLolRecorder({ store, logger: silentLogger });
  wireLolIpc({ ipcMain: ipc, recorder: rec, store, window: win, logger: silentLogger });
  assert.deepEqual(await ipc.handlers[IPC_LEAGUE_LAST_REVIEW]({ sender: win.webContents }), { status: "in-game", record: null });
});

test("the preload exposes the League bridge on the same channels as lol_recorder.js", async () => {
  const src = fs.readFileSync(path.join(SRC, "preload.cjs"), "utf8");
  const exposed = {};
  const invoked = [];
  const listeners = {};
  const electron = {
    contextBridge: { exposeInMainWorld: (key, api) => (exposed[key] = api) },
    ipcRenderer: {
      invoke: (ch) => (invoked.push(ch), Promise.resolve({ status: "ok", record: null })),
      on: (ch, fn) => (listeners[ch] = fn),
    },
  };
  vm.runInNewContext(src, { require: (m) => (m === "electron" ? electron : assert.fail("preload required " + m)) });
  assert.deepEqual(Object.keys(exposed.amberstoneLeague).sort(), ["lastReview", "onReviewReady"]);
  await exposed.amberstoneLeague.lastReview();
  assert.deepEqual(invoked, [IPC_LEAGUE_LAST_REVIEW]);
  const got = [];
  exposed.amberstoneLeague.onReviewReady((...a) => got.push(a));
  assert.equal(typeof listeners[IPC_LEAGUE_REVIEW_READY], "function");
  listeners[IPC_LEAGUE_REVIEW_READY]({ sender: "ipc-event" }, "smuggled");
  assert.deepEqual(got, [[]], "the page callback receives no IPC event and no data");
});

test("renderer: bridge record, bridge empty, bridge error and no bridge (preview)", async () => {
  const mock = { mock: true };
  assert.equal(await loadLeagueRecord(undefined, mock), mock, "no bridge = the preview data");
  assert.equal(await loadLeagueRecord({ lastReview: async () => ({ status: "ok", record: null }) }, mock), null);
  assert.equal(await loadLeagueRecord({ lastReview: async () => ({ status: "in-game", record: null }) }, mock), null);
  assert.deepEqual(await loadLeagueRecord({ lastReview: async () => ({ status: "ok", record: { a: 1 } }) }, mock), { a: 1 });
  assert.equal(await loadLeagueRecord({ lastReview: async () => { throw new Error("x"); } }, mock), null);
  assert.ok(renderLolReview(null).includes("No League game recorded yet"));
});

// ---------------------------------------------------------------------------
// Store: userData only, last N, pruned
// ---------------------------------------------------------------------------
function tmpDir() {
  return fs.mkdtempSync(path.join(os.tmpdir(), "rcgep-lol-"));
}

test("store keeps the last N games (default 20) and prunes older ones", async () => {
  const dir = tmpDir();
  try {
    const store = createLolStore({ userDataDir: dir, logger: silentLogger });
    assert.equal(store.max, 20);
    const small = createLolStore({ userDataDir: dir, max: 3, logger: silentLogger });
    for (let i = 0; i < 5; i++) {
      const ts = new Date(Date.UTC(2026, 11, 9, 10, i)).toISOString();
      await small.save({ recorded_at: ts, match_id: "m" + i });
    }
    const files = fs.readdirSync(small.dir).filter((f) => f.endsWith(".json"));
    assert.equal(files.length, 3);
    assert.equal(small.dir, path.join(dir, "league-reviews"));
    const latest = await small.latest();
    assert.equal(latest.match_id, "m4");
    const list = await small.list();
    assert.deepEqual(list.map((r) => r.match_id), ["m4", "m3", "m2"]);
    // A corrupt newest file is skipped, not fatal; no tmp file is left behind.
    fs.writeFileSync(path.join(small.dir, "lol-2099-01-01T00-00-00-000Z.json"), "{broken");
    assert.equal((await small.latest()).match_id, "m4");
    assert.equal(fs.readdirSync(small.dir).some((f) => f.endsWith(".tmp")), false);
  } finally {
    fs.rmSync(dir, { recursive: true, force: true });
  }
});

test("store refuses a directory inside the app install dir or the repo", () => {
  const appRoot = path.join(HERE, "..");
  assert.throws(() => createLolStore({ userDataDir: path.join(appRoot, "data") }), /userData/);
  assert.throws(() => createLolStore({ userDataDir: path.join(appRoot, "..") }), /userData/);
  assert.throws(() => createLolStore({ userDataDir: "" }), /userData/);
  assert.throws(() => createLolStore({}), /userData/);
});

test("store on an empty or missing dir yields no record", async () => {
  const dir = tmpDir();
  try {
    const store = createLolStore({ userDataDir: path.join(dir, "never-made"), logger: silentLogger });
    assert.equal(await store.latest(), null);
    assert.deepEqual(await store.list(), []);
  } finally {
    fs.rmSync(dir, { recursive: true, force: true });
  }
});
