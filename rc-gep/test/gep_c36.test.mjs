// rc-gep/test/gep_c36.test.mjs
//
// s185 C36:
//   A. ONE handler-argument normaliser (src/gep_args.js) for TFT and League.
//      ow-electron documents every GEP handler as (event, gameId, data)
//      (https://dev.overwolf.com/ow-electron/reference/Overwolf-electron-APIs/
//      gep/interfaces/OverwolfGameEventPackage/); the single-payload form is
//      still read. Both forms are driven through wireGep (TFT) and wireLolGep
//      (League) here.
//   B. The League launcher (10902) registers end_game ONLY; its
//      lol_end_game_stats is cut to the user's own row at ingest and merged into
//      the stored record (late merge re-saves and re-signals with no data;
//      never-arrives leaves the fields omitted).
// Fake GEP emitter, fake ipcMain, fake window: no Electron, no Overwolf, no
// game. Run: node --test
//
// ASCII only.

import test from "node:test";
import assert from "node:assert/strict";
import { EventEmitter } from "node:events";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";

import {
  LOL_LAUNCHER_GAME_ID,
  LOL_LAUNCHER_FEATURES,
  LOL_LAUNCHER_INFO_KEYS,
  LOL_FEATURES,
  assertLolRegistrationSafe,
  lolFeaturesFor,
  isLolGameId,
  isLolLauncherGameId,
} from "../src/features.js";
import { normalizeGepArgs } from "../src/gep_args.js";
import {
  IPC_LEAGUE_REVIEW_READY,
  RECORDER_STATE,
  END_GAME_MERGE_WINDOW_MS,
  createLolRecorder,
  createLolStore,
  scrubEndGame,
  wireLolIpc,
} from "../src/lol_recorder.js";
import { wireGep, wireLolGep, toForwardEnvelope } from "../src/main.js";
import { lolReview } from "../renderer/lol_model.js";
import { renderLolReview } from "../renderer/app.js";

const silentLogger = { info: () => {}, warn: () => {}, error: () => {} };
const tick = () => new Promise((r) => setImmediate(r));
const settle = async () => {
  for (let i = 0; i < 6; i++) await tick();
};
// Real file I/O: wait (bounded) until cond() holds.
const until = async (cond, ms = 2000) => {
  const t0 = Date.now();
  while (!cond() && Date.now() - t0 < ms) await new Promise((r) => setTimeout(r, 5));
};

// An Electron IPC-style Event and a GepGameLaunchEvent (enable() only, no
// gameId, per the GepGameLaunchEvent reference page).
const electronEvent = () => ({ sender: { id: 1 }, preventDefault: () => {} });
const launchEvent = (flags, id) => ({ enable: () => (flags[id] = true) });

// ---------------------------------------------------------------------------
// Fixtures (ow-electron flat shape; values as JSON strings, as GEP sends them)
// ---------------------------------------------------------------------------
const MATCH_ID = "7632720723";
const ME = { riotId: "Moonlit#AMB", riotIdGameName: "Moonlit", summonerName: "Moonlit" };
const BOOTS = { itemID: 1001, displayName: "Boots", slot: 0, consumable: false };
const IE = { itemID: 3031, displayName: "Infinity Edge", slot: 1, consumable: false };

function row(name, champ, items, level, extra = {}) {
  return {
    riotId: name + "#TAG",
    riotIdGameName: name,
    summonerName: name,
    championName: champ,
    position: "BOTTOM",
    team: "ORDER",
    level,
    items,
    scores: { kills: 2, deaths: 1, assists: 3, creepScore: 88, wardScore: 9 },
    summonerSpells: { summonerSpellOne: { displayName: "Flash" }, summonerSpellTwo: { displayName: "Heal" } },
    ...extra,
  };
}

const allPlayers = (items, level) => [
  row("Enemy", "Darius", [], 9, { team: "CHAOS" }),
  row("Moonlit", "Jinx", items, level, { riotId: "Moonlit#AMB" }),
];

const info = (feature, key, value, gameId = 5426) => ({ gameId, feature, category: feature, key, value });

// The in-game updates of one League game, GameEnd last.
function gameUpdates() {
  const s = JSON.stringify;
  return [
    info("matchState", "matchId", MATCH_ID),
    info("matchState", "queueId", "420"),
    info("live_client_data", "game_data", s({ gameTime: 10 })),
    info("live_client_data", "active_player", s({ ...ME, currentGold: 500 })),
    info("live_client_data", "all_players", s(allPlayers([BOOTS], 1))),
    info("live_client_data", "game_data", s({ gameTime: 900 })),
    info("live_client_data", "all_players", s(allPlayers([BOOTS, IE], 11))),
    info("live_client_data", "events", s({ Events: [{ EventID: 9, EventName: "GameEnd", EventTime: 1800, Result: "Win" }] })),
  ];
}

// lol_end_game_stats in the documented launcher shape: both teams, every player.
function endGameStats(overrides = {}) {
  return {
    gameId: 7632720723,
    gameLength: 1800,
    summonerName: "Moonlit",
    championId: 222,
    eloChange: 19,
    teams: [
      {
        isPlayerTeam: true,
        isWinningTeam: true,
        stats: { CHAMPIONS_KILLED: 40 },
        players: [
          { summonerName: "MateJungle", championId: 64, items: [3071, 0, 0, 0, 0, 0, 3340], stats: { GOLD_EARNED: 16000 } },
          {
            summonerName: "Moonlit",
            championId: 222,
            items: [1001, 3031, 0, 0, 0, 0, 3340],
            level: 16,
            detectedTeamPosition: "BOTTOM",
            spell1Id: 4,
            stats: {
              CHAMPIONS_KILLED: 9,
              NUM_DEATHS: 3,
              ASSISTS: 7,
              MINIONS_KILLED: 230,
              NEUTRAL_MINIONS_KILLED: 10,
              GOLD_EARNED: 14820,
              TOTAL_DAMAGE_DEALT_TO_CHAMPIONS: 31450,
              TOTAL_DAMAGE_TAKEN: 17280,
              VISION_SCORE: 27,
              WARD_PLACED: 11,
              TOTAL_TIME_SPENT_DEAD: 71,
              LARGEST_KILLING_SPREE: 5,
              WIN: 1,
              PERK0: 8005,
              PING: 33,
            },
          },
        ],
      },
      {
        isPlayerTeam: false,
        isWinningTeam: false,
        stats: null,
        players: [{ summonerName: "RivalMid", championId: 7, stats: { GOLD_EARNED: 9000 } }],
      },
    ],
    ...overrides,
  };
}

const endGameUpdate = (value, gameId = LOL_LAUNCHER_GAME_ID) => ({
  gameId,
  feature: "end_game",
  category: "end_game_lol",
  key: "lol_end_game_stats",
  value: typeof value === "string" ? value : JSON.stringify(value),
});

function memStore(initial = []) {
  const saved = initial.slice();
  return {
    saved,
    save: async (r) => {
      saved.push(r);
      return { ok: true };
    },
    latest: async () => (saved.length ? saved[saved.length - 1] : null),
  };
}

function fakeIpc() {
  const handlers = {};
  return { handlers, handle: (ch, fn) => (handlers[ch] = fn) };
}

function fakeWindow() {
  const sent = [];
  return { sent, webContents: { send: (ch, ...a) => sent.push({ ch, a }) }, isDestroyed: () => false };
}

// A recorder wired to a fake window, the way bootstrap() wires it.
function wiredRecorder(store, now) {
  const win = fakeWindow();
  let ipc = null;
  const rec = createLolRecorder({ store, logger: silentLogger, now, onRecord: () => ipc && ipc.notifyReady() });
  ipc = wireLolIpc({ ipcMain: fakeIpc(), recorder: rec, store, window: win, logger: silentLogger });
  return { rec, win };
}

// ===========================================================================
// A. Handler arguments
// ===========================================================================
test("normalizeGepArgs: documented (event, gameId, data) and single (payload) forms", () => {
  const ev = electronEvent();
  const doc = normalizeGepArgs([ev, 28164, { feature: "me", key: "gold", value: 3 }]);
  assert.equal(doc.event, ev);
  assert.equal(doc.gameId, 28164);
  assert.deepEqual(doc.payloads, [{ feature: "me", key: "gold", value: 3, gameId: 28164 }]);
  // A string id is read; a payload's own gameId is kept.
  assert.equal(normalizeGepArgs([ev, "5426", { gameId: 5426, feature: "x" }]).gameId, 5426);
  // game-detected: (GepGameLaunchEvent, gameId, name) - no data payload, and
  // the Electron event is NEVER treated as data.
  const det = normalizeGepArgs([{ enable() {} }, 28164, "Teamfight Tactics"]);
  assert.equal(det.gameId, 28164);
  assert.deepEqual(det.payloads, []);
  assert.equal(typeof det.event.enable, "function");
  // Single-payload form.
  const one = normalizeGepArgs([{ gameId: 28164, feature: "me", key: "gold", value: 1 }]);
  assert.equal(one.gameId, 28164);
  assert.equal(one.payloads.length, 1);
  assert.equal(normalizeGepArgs([{ gameInfo: { id: 28162 } }]).gameId, 28162);
  // Junk never throws.
  for (const junk of [undefined, null, [], [null], ["x"], [42], [electronEvent(), null, {}]]) {
    assert.doesNotThrow(() => normalizeGepArgs(junk));
  }
});

test("pre-C36 reproduction: reading only the first argument sees no TFT data", () => {
  // The old wireGep passed args[0] - the Electron Event - to toForwardEnvelope.
  assert.equal(toForwardEnvelope("new-info-update", electronEvent()), null);
});

test("TFT wireGep: both handler forms enable TFT and forward scrubbed updates", async () => {
  for (const form of ["documented", "single"]) {
    const gep = new EventEmitter();
    const sent = [];
    const setCalls = [];
    wireGep({
      gep,
      forwarder: { send: (e) => (sent.push(e), Promise.resolve({ ok: true })) },
      logger: silentLogger,
      setFeatures: (gameId, features) => (setCalls.push({ gameId, features }), Promise.resolve()),
    });
    const flags = {};
    const gold = { feature: "me", category: "me", key: "gold", value: 30, token: "secret" };
    const round = { name: "round_start", data: "2-1" };
    if (form === "documented") {
      gep.emit("game-detected", launchEvent(flags, 28164), 28164, "Teamfight Tactics");
      gep.emit("game-detected", launchEvent(flags, 5426), 5426, "League of Legends");
      gep.emit("game-detected", launchEvent(flags, 10902), 10902, "League of Legends Launcher");
      gep.emit("new-info-update", electronEvent(), 28164, gold);
      gep.emit("new-game-event", electronEvent(), 28164, round);
      // League and launcher updates never reach the TFT forwarder.
      gep.emit("new-info-update", electronEvent(), 5426, { feature: "live_client_data", key: "events", value: "{}" });
      gep.emit("new-info-update", electronEvent(), 10902, endGameUpdate(endGameStats()));
      gep.emit("new-game-event", electronEvent(), 5426, { feature: "matchState", name: "matchStart" });
    } else {
      gep.emit("game-detected", { gameId: 28164, enable: () => (flags[28164] = true) });
      gep.emit("game-detected", { gameId: 5426, enable: () => (flags[5426] = true) });
      gep.emit("new-info-update", { gameId: 28164, ...gold });
      gep.emit("new-game-event", { gameId: 28164, ...round });
      gep.emit("new-info-update", endGameUpdate(endGameStats()));
    }
    await tick();
    assert.deepEqual(flags, { 28164: true }, form + ": only TFT is enabled by wireGep");
    assert.deepEqual(setCalls.map((c) => c.gameId), [28164], form);
    assert.equal(sent.length, 2, form + ": the TFT info update and game event forward, nothing else");
    assert.equal(sent[0].type, "new-info-update");
    assert.equal(sent[0].gameId, 28164);
    assert.equal(sent[0].event.value, 30);
    assert.notEqual(sent[0].event.token, "secret", form + ": still scrubbed");
    assert.equal(sent[1].type, "new-game-event");
    assert.equal(sent[1].gameId, 28164);
    assert.equal(sent[1].event.name, "round_start");
  }
});

test("League wireLolGep: both handler forms record the same game; game-exit form drops a buffer", async () => {
  const views = {};
  for (const form of ["documented", "single"]) {
    const gep = new EventEmitter();
    const store = memStore();
    const rec = createLolRecorder({ store, logger: silentLogger, now: () => new Date("2026-12-09T10:00:00Z") });
    const flags = {};
    wireLolGep({ gep, recorder: rec, logger: silentLogger, setFeatures: () => Promise.resolve() });
    if (form === "documented") gep.emit("game-detected", launchEvent(flags, 5426), 5426, "League of Legends");
    else gep.emit("game-detected", { gameId: 5426, enable: () => (flags[5426] = true) });
    assert.deepEqual(flags, { 5426: true });
    assert.equal(rec.isGameActive(), true);
    for (const u of gameUpdates()) {
      if (form === "documented") {
        const { gameId, ...data } = u;
        gep.emit("new-info-update", electronEvent(), gameId, data);
      } else {
        gep.emit("new-info-update", u);
      }
    }
    await settle();
    assert.equal(store.saved.length, 1, form);
    views[form] = lolReview(store.saved[0]);

    // A second game closed with no end signal is dropped, via either form.
    gep.emit("new-info-update", ...(form === "documented" ? [electronEvent(), 5426, { feature: "matchState", key: "matchId", value: "999" }] : [info("matchState", "matchId", "999")]));
    assert.equal(rec.isGameActive(), true);
    if (form === "documented") gep.emit("game-exit", electronEvent(), 5426, "League of Legends", 4242, "League of Legends.exe", "C:/x", "");
    else gep.emit("game-exit", { gameId: 5426 });
    assert.equal(rec.state(), RECORDER_STATE.IDLE, form);
  }
  assert.deepEqual(views.documented, views.single);
  assert.equal(views.documented.champion, "Jinx");
  assert.equal(views.documented.result, "win");
});

// ===========================================================================
// B. The 10902 guard
// ===========================================================================
test("10902 guard: the launcher registers end_game only; end_game nowhere else", () => {
  assert.equal(LOL_LAUNCHER_GAME_ID, 10902);
  assert.deepEqual([...LOL_LAUNCHER_FEATURES], ["end_game"]);
  assert.deepEqual({ ...LOL_LAUNCHER_INFO_KEYS, end_game: [...LOL_LAUNCHER_INFO_KEYS.end_game] }, { end_game: ["lol_end_game_stats"] });
  assert.equal(isLolLauncherGameId(10902), true);
  assert.equal(isLolLauncherGameId("10902"), true);
  assert.equal(isLolGameId(10902), false, "the launcher is not the in-game id");
  assert.deepEqual([...lolFeaturesFor(10902)], ["end_game"]);
  assert.deepEqual([...lolFeaturesFor(5426)], [...LOL_FEATURES]);
  assert.equal(lolFeaturesFor(28164), null);

  assert.doesNotThrow(() => assertLolRegistrationSafe(10902, ["end_game"]));
  assert.doesNotThrow(() => assertLolRegistrationSafe(5426, ["live_client_data", "matchState"]));
  // Positive controls: these MUST throw.
  assert.throws(() => assertLolRegistrationSafe(10902, ["champ_select"]), /end_game only, never champ_select/);
  assert.throws(() => assertLolRegistrationSafe(5426, ["end_game"]), /launcher only/);
  // Every other documented launcher feature, alone or beside end_game.
  for (const bad of ["game_flow", "summoner_info", "champ_select", "lobby_info", "lcu_info", "game_info", "clash", "chat", "live_client_data", "matchState"]) {
    assert.throws(() => assertLolRegistrationSafe(10902, [bad]), new RegExp(bad));
    assert.throws(() => assertLolRegistrationSafe(10902, ["end_game", bad]), new RegExp(bad));
  }
  assert.throws(() => assertLolRegistrationSafe(10902, []), /none/);
  assert.throws(() => assertLolRegistrationSafe(10902, undefined), /none/);
  assert.throws(() => assertLolRegistrationSafe(28164, ["end_game"]), /launcher only/);
  assert.throws(() => assertLolRegistrationSafe(5426, ["live_client_data", "champ_select"]), /champ_select/);
  assert.throws(() => assertLolRegistrationSafe(28164, ["me"]), /not a League id/);
});

test("10902 guard inside wireLolGep: an unsafe override throws at wiring, a launcher detection never opens a game", () => {
  const gep = new EventEmitter();
  const rec = createLolRecorder({ store: memStore(), logger: silentLogger });
  assert.throws(() => wireLolGep({ gep, recorder: rec, logger: silentLogger, launcherFeatures: ["end_game", "champ_select"] }), /champ_select/);
  assert.throws(() => wireLolGep({ gep, recorder: rec, logger: silentLogger, features: ["live_client_data", "end_game"] }), /launcher only/);

  const calls = [];
  wireLolGep({ gep, recorder: rec, logger: silentLogger, setFeatures: (g, f) => (calls.push([g, [...f]]), Promise.resolve()) });
  const flags = {};
  gep.emit("game-detected", launchEvent(flags, 10902), 10902, "League of Legends Launcher");
  assert.deepEqual(calls, [[10902, ["end_game"]]]);
  assert.deepEqual(flags, { 10902: true });
  assert.equal(rec.isGameActive(), false, "the launcher being detected is not a game");
  assert.equal(rec.state(), RECORDER_STATE.IDLE);
  gep.emit("game-exit", electronEvent(), 10902, "League of Legends Launcher", 1, "x", "y", "");
  assert.equal(rec.state(), RECORDER_STATE.IDLE);
});

// ===========================================================================
// B. end_game own-row filter
// ===========================================================================
test("end_game own-row filter: only the user's row, own team flags and game length survive", () => {
  const eg = scrubEndGame(JSON.stringify(endGameStats()), new Set(["moonlit", "moonlit#amb"]));
  assert.equal(eg.teams.length, 1);
  assert.equal(eg.teams[0].players.length, 1);
  assert.equal(eg.teams[0].isWinningTeam, true);
  assert.equal(eg.teams[0].isPlayerTeam, true);
  assert.equal("stats" in eg.teams[0], false, "team totals are dropped");
  const me = eg.teams[0].players[0];
  assert.equal(me.summonerName, "Moonlit");
  assert.equal(me.stats.GOLD_EARNED, 14820);
  assert.deepEqual(me.items, [1001, 3031, 0, 0, 0, 0, 3340]);
  assert.equal("PERK0" in me.stats, false);
  assert.equal("PING" in me.stats, false);
  assert.equal("spell1Id" in me, false);
  assert.equal(eg.gameId, MATCH_ID);
  assert.equal(eg.gameLength, 1800);
  const textOut = JSON.stringify(eg);
  for (const other of ["MateJungle", "RivalMid", "16000", "9000", "eloChange"]) {
    assert.equal(textOut.includes(other), false, other + " survived the own-row filter");
  }
  // No names known: the top-level summonerName (the user's own) finds the row;
  // without it, the player team's own championId does.
  assert.equal(scrubEndGame(endGameStats(), new Set()).teams[0].players[0].championId, 222);
  const anon = endGameStats({ summonerName: undefined });
  assert.equal(scrubEndGame(anon, new Set()).teams[0].players[0].stats.GOLD_EARNED, 14820);
  // No own row at all, or junk: nothing.
  assert.equal(scrubEndGame(endGameStats({ summonerName: "Nobody", championId: 1 }), new Set(["nobody2"])), null);
  for (const junk of [null, "", "{bad", "[]", {}, { teams: "x" }]) assert.equal(scrubEndGame(junk, new Set()), null);
});

test("end_game from any id but the launcher, or any other launcher key, is dropped", async () => {
  const store = memStore();
  const { rec } = wiredRecorder(store, () => new Date("2026-12-09T10:00:00Z"));
  rec.gameDetected(5426);
  for (const u of gameUpdates()) rec.ingestInfo(u);
  await settle();
  assert.equal(store.saved.length, 1);
  rec.ingestInfo(endGameUpdate(endGameStats(), 5426));
  rec.ingestInfo(endGameUpdate(endGameStats(), 28164));
  rec.ingestInfo({ gameId: 10902, feature: "end_game", category: "end_game_lol", key: "league_points", value: 56 });
  rec.ingestInfo({ gameId: 10902, feature: "champ_select", key: "raw", value: "{}" });
  rec.ingestInfo({ gameId: 10902, feature: "end_game", key: "tft_end_game_stats", value: "{}" });
  await settle();
  assert.equal(store.saved.length, 1, "nothing merged");
});

// ===========================================================================
// B. Late merge, mid-game hold, restart, never-arrives
// ===========================================================================
test("late merge: end_game after the save updates the saved record and re-signals with no data", async () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "rcgep-c36-"));
  try {
    const store = createLolStore({ userDataDir: dir, logger: silentLogger });
    const { rec, win } = wiredRecorder(store, () => new Date("2026-12-09T10:00:00Z"));
    rec.gameDetected(5426);
    for (const u of gameUpdates()) rec.ingestInfo(u);
    await until(() => win.sent.length >= 1);
    assert.equal(win.sent.length, 1);
    const before = await store.latest();
    assert.equal("end_game" in before, false);
    assert.equal(lolReview(before).gold, null);

    rec.gameExited(5426); // the game client closes; the launcher posts end_game.
    rec.ingestInfo(endGameUpdate(endGameStats()));
    await until(() => win.sent.length >= 2);
    await settle();
    const files = fs.readdirSync(store.dir).filter((f) => f.endsWith(".json"));
    assert.equal(files.length, 1, "the same file is updated, not a second record");
    const after = await store.latest();
    assert.equal(after.match_id, before.match_id);
    assert.equal(after.recorded_at, before.recorded_at);
    assert.equal(after.end_game.teams[0].players.length, 1);
    assert.equal(win.sent.length, 2, "re-signalled once");
    assert.equal(win.sent[1].ch, IPC_LEAGUE_REVIEW_READY);
    assert.deepEqual(win.sent[1].a, [], "the ready signal carries no game data");
    const raw = fs.readFileSync(path.join(store.dir, files[0]), "utf8");
    for (const other of ["MateJungle", "RivalMid", "Enemy", "Darius", "eloChange"]) {
      assert.equal(raw.includes(other), false, other + " reached the stored file");
    }

    // The review now fills gold, gold per minute, damage dealt and taken, and the facts.
    const v = lolReview(after);
    assert.equal(v.gold, 14820);
    assert.equal(v.goldPerMin, 494);
    assert.equal(v.damageDealt, 31450);
    assert.equal(v.damageTaken, 17280);
    assert.equal(v.kills, 9);
    assert.equal(v.cs, 240);
    assert.equal(v.result, "win");
    assert.ok(v.facts.includes("Spent 1:11 dead"));
    assert.ok(v.facts.includes("Longest killing spree: 5"));
    const html = renderLolReview(after);
    for (const s of ["Gold", "14,820", "494 / min", "Champion damage", "31,450", "Damage taken", "17,280", "At a glance", "Spent 1:11 dead"]) {
      assert.ok(html.includes(s), "review misses " + s);
    }
    assert.ok(!/undefined|NaN/.test(html));
  } finally {
    fs.rmSync(dir, { recursive: true, force: true });
  }
});

test("late merge matching: a different match id is dropped; with no ids the end time decides", async () => {
  let clock = new Date("2026-12-09T10:00:00Z");
  const store = memStore();
  const { rec, win } = wiredRecorder(store, () => clock);
  rec.gameDetected(5426);
  for (const u of gameUpdates()) rec.ingestInfo(u);
  await settle();
  rec.ingestInfo(endGameUpdate(endGameStats({ gameId: 1111 })));
  await settle();
  assert.equal(store.saved.length, 1, "another match's end_game is never merged");
  assert.equal(win.sent.length, 1);

  // A game with no match id: merged only within the window after the save.
  const store2 = memStore();
  const w2 = wiredRecorder(store2, () => clock);
  w2.rec.gameDetected(5426);
  for (const u of gameUpdates().slice(1)) w2.rec.ingestInfo(u);
  await settle();
  assert.equal(store2.saved.length, 1);
  assert.equal(store2.saved[0].match_id, null);
  clock = new Date(Date.parse("2026-12-09T10:00:00Z") + END_GAME_MERGE_WINDOW_MS + 1000);
  w2.rec.ingestInfo(endGameUpdate(endGameStats({ gameId: undefined })));
  await settle();
  assert.equal(store2.saved.length, 1, "too late: dropped");
  clock = new Date("2026-12-09T10:02:00Z");
  w2.rec.ingestInfo(endGameUpdate(endGameStats({ gameId: undefined })));
  await settle();
  assert.equal(store2.saved.length, 2);
  assert.equal(lolReview(store2.saved[1]).gold, 14820);
});

test("end_game mid-game for the same match is held, written with the record, never shown early", async () => {
  const store = memStore();
  const { rec, win } = wiredRecorder(store, () => new Date("2026-12-09T10:00:00Z"));
  rec.gameDetected(5426);
  const ups = gameUpdates();
  for (const u of ups.slice(0, -1)) rec.ingestInfo(u);
  rec.ingestInfo(endGameUpdate(endGameStats()));
  await settle();
  assert.equal(rec.isGameActive(), true);
  assert.equal(store.saved.length, 0);
  assert.equal(win.sent.length, 0);
  rec.ingestInfo(ups[ups.length - 1]);
  await settle();
  assert.equal(store.saved.length, 1);
  assert.equal(win.sent.length, 1);
  assert.equal(lolReview(store.saved[0]).damageDealt, 31450);
});

test("a late merge while the next game is active is saved but not signalled", async () => {
  const store = memStore();
  const { rec, win } = wiredRecorder(store, () => new Date("2026-12-09T10:00:00Z"));
  rec.gameDetected(5426);
  for (const u of gameUpdates()) rec.ingestInfo(u);
  await settle();
  rec.gameExited(5426);
  rec.gameDetected(5426); // the next game starts first
  rec.ingestInfo(endGameUpdate(endGameStats()));
  await settle();
  assert.equal(store.saved.length, 2);
  assert.equal(win.sent.length, 1, "no signal toward the window mid-game");
});

test("after an app restart the end_game merges into the newest stored record", async () => {
  const first = memStore();
  const a = wiredRecorder(first, () => new Date("2026-12-09T10:00:00Z"));
  a.rec.gameDetected(5426);
  for (const u of gameUpdates()) a.rec.ingestInfo(u);
  await settle();
  const store = memStore(first.saved);
  const b = wiredRecorder(store, () => new Date("2026-12-09T10:01:00Z"));
  b.rec.ingestInfo(endGameUpdate(endGameStats()));
  await settle();
  assert.equal(store.saved.length, 2);
  assert.equal(store.saved[1].match_id, MATCH_ID);
  assert.equal(lolReview(store.saved[1]).gold, 14820);
  assert.equal(b.win.sent.length, 1);
});

test("never-arrives: no end_game leaves gold, damage and the facts omitted, not blank or NaN", async () => {
  const store = memStore();
  const { rec } = wiredRecorder(store, () => new Date("2026-12-09T10:00:00Z"));
  rec.gameDetected(5426);
  for (const u of gameUpdates()) rec.ingestInfo(u);
  await settle();
  const r = store.saved[0];
  assert.equal("end_game" in r, false);
  const v = lolReview(r);
  assert.equal(v.gold, null);
  assert.equal(v.goldPerMin, null);
  assert.equal(v.damageDealt, null);
  assert.equal(v.damageTaken, null);
  assert.deepEqual(v.facts, []);
  assert.equal(v.kills, 2, "the live own row still fills KDA");
  const html = renderLolReview(r);
  for (const s of ["<dt>Gold</dt>", "Champion damage", "Damage taken", "At a glance"]) {
    assert.equal(html.includes(s), false, s + " rendered without a source");
  }
  assert.ok(!/undefined|NaN|null/.test(html));
});
