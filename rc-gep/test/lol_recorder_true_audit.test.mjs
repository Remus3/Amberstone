// rc-gep/test/lol_recorder_true_audit.test.mjs
//
// True-audit pass on rc-gep/src/lol_recorder.js (s144 lane true-audit,
// S144-T-2804..2808). Each test pins one finding:
//   2804 own-name match is tag-aware: another player with the same game name
//        and a different tag is never taken for the user (own row, events,
//        end_game row), and an empty name part never matches.
//   2805 a NEW match id while a game is buffered starts a fresh buffer; two
//        games never mix in one record.
//   2806 a failed store write leaves no .tmp behind, and a save sweeps stale
//        .tmp files an earlier crash left (the already-bad state).
//   2807 the store's list / latest skip any file that is not a League record
//        object (null, a number, an array, another kind).
//   2808 the review IPC fails CLOSED: no event, an event with no sender, or a
//        destroyed window is an untrusted sender, never an answer.
// Fakes only: no Electron, no Overwolf, no game. Run: node --test
//
// ASCII only.

import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";

import {
  IPC_LEAGUE_LAST_REVIEW,
  createLolRecorder,
  createLolStore,
  wireLolIpc,
  ownNameSet,
  scrubOwnEvents,
  scrubEndGame,
} from "../src/lol_recorder.js";

const silentLogger = { info: () => {}, warn: () => {}, error: () => {} };
const tick = () => new Promise((r) => setImmediate(r));

function info(feature, key, value, gameId = 5426) {
  return { gameId, feature, category: feature === "matchState" ? "game_info" : feature, key, value };
}

function row(riotId, champ, level) {
  const [name] = riotId.split("#");
  return { riotId, riotIdGameName: name, summonerName: name, championName: champ, level, items: [] };
}

function tmpDir() {
  return fs.mkdtempSync(path.join(os.tmpdir(), "rc-gep-lol-ta-"));
}

// ---------------------------------------------------------------------------
// S144-T-2804: tag-aware own-name match
// ---------------------------------------------------------------------------
test("2804: a same-name player with another tag is never the user's own row", () => {
  const rec = createLolRecorder({ logger: silentLogger });
  rec.gameDetected(5426);
  rec.ingestInfo(info("live_client_data", "active_player", JSON.stringify({ riotId: "Moonlit#AMB", riotIdGameName: "Moonlit" })));
  // The impostor comes first in the list.
  const all = [row("Moonlit#EUW", "Darius", 9), row("Moonlit#AMB", "Jinx", 6)];
  rec.ingestInfo(info("live_client_data", "all_players", JSON.stringify(all)));
  const buf = rec._buffer();
  assert.equal(buf.live_client_data.all_players.length, 1);
  assert.equal(buf.live_client_data.all_players[0].championName, "Jinx");
  assert.equal(buf.live_client_data.all_players[0].riotId, "Moonlit#AMB");
});

test("2804: an untagged own name still matches a tagged row (no tag known)", () => {
  const rec = createLolRecorder({ logger: silentLogger });
  rec.gameDetected(5426);
  rec.ingestInfo(info("live_client_data", "active_player", JSON.stringify({ summonerName: "Moonlit" })));
  rec.ingestInfo(info("live_client_data", "all_players", JSON.stringify([row("Other#X", "Lulu", 3), row("Moonlit#AMB", "Jinx", 6)])));
  assert.equal(rec._buffer().live_client_data.all_players[0].championName, "Jinx");
});

test("2804: a tagged event name with another tag is not the user's moment", () => {
  const names = ownNameSet({ riotId: "Moonlit#AMB", riotIdGameName: "Moonlit" });
  const out = scrubOwnEvents(
    [
      { EventID: 1, EventName: "ChampionKill", EventTime: 10, KillerName: "Moonlit#EUW", VictimName: "Ally" },
      { EventID: 2, EventName: "ChampionKill", EventTime: 20, KillerName: "Moonlit#AMB", VictimName: "Ally" },
      { EventID: 3, EventName: "ChampionKill", EventTime: 30, KillerName: "Moonlit", VictimName: "Ally" },
    ],
    names
  );
  assert.deepEqual(out.map((e) => e.EventID), [2, 3]);
});

test("2804: an empty name part never matches", () => {
  const names = ownNameSet({ riotId: "#AMB" });
  assert.equal(names.has(""), false);
  const out = scrubOwnEvents([{ EventID: 1, EventName: "ChampionKill", EventTime: 10, KillerName: "#XYZ" }], names);
  assert.deepEqual(out, []);
});

test("2804: end_game picks the tagged own row, not a same-name player", () => {
  const eg = {
    gameId: 4711,
    riotId: "Moonlit#AMB",
    teams: [
      { isPlayerTeam: false, players: [{ riotId: "Moonlit#EUW", gameName: "Moonlit", championName: "Darius", stats: {} }] },
      { isPlayerTeam: true, players: [{ riotId: "Moonlit#AMB", gameName: "Moonlit", championName: "Jinx", stats: {} }] },
    ],
  };
  const out = scrubEndGame(eg, ownNameSet({ riotId: "Moonlit#AMB" }));
  assert.equal(out.teams[0].players[0].championName, "Jinx");
  assert.equal(out.teams[0].isPlayerTeam, true);
});

// ---------------------------------------------------------------------------
// S144-T-2805: a new match id mid-buffer starts a fresh buffer
// ---------------------------------------------------------------------------
test("2805: a new match id while a game is buffered drops the old buffer", async () => {
  const saved = [];
  const store = { save: async (r) => (saved.push(r), { ok: true }) };
  const rec = createLolRecorder({ store, logger: silentLogger });
  rec.gameDetected(5426);
  rec.ingestInfo(info("matchState", "matchId", "1111"));
  rec.ingestInfo(info("live_client_data", "game_data", JSON.stringify({ gameTime: 50 })));
  rec.ingestInfo(info("live_client_data", "active_player", JSON.stringify({ riotId: "Moonlit#AMB" })));
  rec.ingestInfo(info("live_client_data", "all_players", JSON.stringify([row("Moonlit#AMB", "Jinx", 6)])));
  rec.ingestInfo(info("live_client_data", "events", JSON.stringify([{ EventID: 1, EventName: "ChampionKill", EventTime: 40, KillerName: "Moonlit" }])));
  assert.equal(rec._buffer().snapshots.length, 1);

  // No end signal, no exit: the next match's id arrives.
  rec.ingestInfo(info("matchState", "matchId", "2222"));
  const buf = rec._buffer();
  assert.equal(buf.match_id, "2222");
  assert.equal(buf.snapshots.length, 0, "the old game's snapshots are gone");
  assert.equal(buf.live_client_data.all_players, undefined, "the old game's own row is gone");
  assert.equal(buf.live_client_data.events, undefined, "the old game's events are gone");

  // The same id again (or its platform-prefixed form) keeps the buffer.
  rec.ingestInfo(info("live_client_data", "active_player", JSON.stringify({ riotId: "Moonlit#AMB" })));
  rec.ingestInfo(info("live_client_data", "all_players", JSON.stringify([row("Moonlit#AMB", "Ahri", 2)])));
  rec.ingestInfo(info("matchState", "matchId", "NA1_2222"));
  assert.equal(rec._buffer().live_client_data.all_players[0].championName, "Ahri");

  rec.ingestInfo(info("live_client_data", "events", JSON.stringify([{ EventID: 9, EventName: "GameEnd", EventTime: 900, Result: "Win" }])));
  await tick();
  assert.equal(saved.length, 1);
  assert.equal(saved[0].live_client_data.all_players[0].championName, "Ahri");
  assert.deepEqual(saved[0].live_client_data.events.Events.map((e) => e.EventID), [9]);
});

// ---------------------------------------------------------------------------
// S144-T-2806: no orphan .tmp; stale ones are swept
// ---------------------------------------------------------------------------
test("2806: a failed write leaves no .tmp file behind", async () => {
  const dir = tmpDir();
  try {
    const store = createLolStore({ userDataDir: dir, logger: silentLogger });
    const record = { kind: "lol-post-game", match_id: "m1", recorded_at: "2026-12-09T10:00:00.000Z" };
    // The target name is taken by a directory, so the rename fails.
    fs.mkdirSync(path.join(store.dir, "lol-2026-12-09T10-00-00-000Z-m1.json"), { recursive: true });
    await assert.rejects(store.save(record));
    const left = fs.readdirSync(store.dir).filter((f) => f.endsWith(".tmp"));
    assert.deepEqual(left, []);
  } finally {
    fs.rmSync(dir, { recursive: true, force: true });
  }
});

test("2806: a save sweeps stale .tmp files and keeps a fresh one", async () => {
  const dir = tmpDir();
  try {
    const store = createLolStore({ userDataDir: dir, logger: silentLogger });
    fs.mkdirSync(store.dir, { recursive: true });
    const stale = path.join(store.dir, ".lol-2026-01-01T00-00-00-000Z.json.123.456.tmp");
    const fresh = path.join(store.dir, ".lol-2026-01-02T00-00-00-000Z.json.123.789.tmp");
    const other = path.join(store.dir, ".unrelated.tmp");
    for (const f of [stale, fresh, other]) fs.writeFileSync(f, "{");
    const old = new Date(Date.now() - 2 * 60 * 60 * 1000);
    fs.utimesSync(stale, old, old);
    fs.utimesSync(other, old, old);
    await store.save({ kind: "lol-post-game", match_id: "m2", recorded_at: "2026-12-09T11:00:00.000Z" });
    assert.equal(fs.existsSync(stale), false, "stale tmp swept");
    assert.equal(fs.existsSync(fresh), true, "a fresh tmp may be in flight; kept");
    assert.equal(fs.existsSync(other), true, "files the store does not own are untouched");
  } finally {
    fs.rmSync(dir, { recursive: true, force: true });
  }
});

// ---------------------------------------------------------------------------
// S144-T-2807: list / latest skip non-record files
// ---------------------------------------------------------------------------
test("2807: latest and list skip a file that is not a League record object", async () => {
  const dir = tmpDir();
  try {
    const store = createLolStore({ userDataDir: dir, logger: silentLogger });
    await store.save({ kind: "lol-post-game", match_id: "good", recorded_at: "2026-12-09T09:00:00.000Z" });
    // Newer names, foreign contents.
    fs.writeFileSync(path.join(store.dir, "lol-2026-12-09T10-00-00-000Z.json"), "null\n");
    fs.writeFileSync(path.join(store.dir, "lol-2026-12-09T11-00-00-000Z.json"), "42\n");
    fs.writeFileSync(path.join(store.dir, "lol-2026-12-09T12-00-00-000Z.json"), "[1,2]\n");
    fs.writeFileSync(path.join(store.dir, "lol-2026-12-09T13-00-00-000Z.json"), JSON.stringify({ kind: "tft" }) + "\n");
    const latest = await store.latest();
    assert.equal(latest && latest.match_id, "good");
    const all = await store.list();
    assert.deepEqual(all.map((r) => r.match_id), ["good"]);
  } finally {
    fs.rmSync(dir, { recursive: true, force: true });
  }
});

// ---------------------------------------------------------------------------
// S144-T-2808: the review IPC fails closed
// ---------------------------------------------------------------------------
function fakeIpc() {
  const handlers = {};
  return { handlers, handle: (ch, fn) => (handlers[ch] = fn) };
}

test("2808: no event, or an event with no sender, is an untrusted sender", async () => {
  const ipc = fakeIpc();
  const win = { webContents: { send: () => {} }, isDestroyed: () => false };
  const store = { latest: async () => ({ kind: "lol-post-game", match_id: "secret" }) };
  const rec = createLolRecorder({ logger: silentLogger });
  wireLolIpc({ ipcMain: ipc, recorder: rec, store, window: win, logger: silentLogger });
  const h = ipc.handlers[IPC_LEAGUE_LAST_REVIEW];
  for (const ev of [undefined, null, {}, { sender: null }, "x"]) {
    assert.deepEqual(await h(ev), { status: "untrusted-sender", record: null }, "event " + JSON.stringify(ev));
  }
  assert.equal((await h({ sender: win.webContents })).record.match_id, "secret");
});

test("2808: a destroyed window answers nobody and never throws", async () => {
  const ipc = fakeIpc();
  let destroyed = false;
  const wc = { send: () => {} };
  const win = {
    get webContents() {
      if (destroyed) throw new Error("Object has been destroyed");
      return wc;
    },
    isDestroyed: () => destroyed,
  };
  const store = { latest: async () => ({ kind: "lol-post-game", match_id: "secret" }) };
  const rec = createLolRecorder({ logger: silentLogger });
  const wired = wireLolIpc({ ipcMain: ipc, recorder: rec, store, window: win, logger: silentLogger });
  destroyed = true;
  assert.deepEqual(await ipc.handlers[IPC_LEAGUE_LAST_REVIEW]({ sender: wc }), { status: "untrusted-sender", record: null });
  assert.equal(wired.notifyReady(), false);
});

test("2805: after the end, a repeat of the finished match id in another form does not re-open", async () => {
  const rec = createLolRecorder({ store: { save: async () => ({ ok: true }) }, logger: silentLogger });
  rec.gameDetected(5426);
  rec.ingestInfo(info("matchState", "matchId", "9000000001"));
  rec.ingestInfo(info("live_client_data", "events", JSON.stringify([{ EventID: 1, EventName: "GameEnd", EventTime: 900, Result: "Win" }])));
  await tick();
  assert.equal(rec.state(), "ended");
  rec.ingestInfo(info("matchState", "matchId", "NA1_9000000001"));
  assert.equal(rec.state(), "ended", "the same match, platform-prefixed");
  rec.ingestInfo(info("matchState", "matchId", "NA1_9000000999"));
  assert.equal(rec.state(), "in-game", "a new match re-opens");
});

test("2808: a window reporting isDestroyed() is untrusted even when its webContents still reads", async () => {
  const ipc = fakeIpc();
  const wc = { send: () => {} };
  const win = { webContents: wc, isDestroyed: () => true };
  const store = { latest: async () => ({ kind: "lol-post-game", match_id: "secret" }) };
  wireLolIpc({ ipcMain: ipc, recorder: createLolRecorder({ logger: silentLogger }), store, window: win, logger: silentLogger });
  assert.deepEqual(await ipc.handlers[IPC_LEAGUE_LAST_REVIEW]({ sender: wc }), { status: "untrusted-sender", record: null });
});

test("2808: a send that throws makes notifyReady return false, never throw", () => {
  const ipc = fakeIpc();
  const warned = [];
  const win = {
    webContents: {
      send: () => {
        throw new Error("Render frame was disposed");
      },
    },
    isDestroyed: () => false,
  };
  const logger = { info: () => {}, warn: (m) => warned.push(m), error: () => {} };
  const wired = wireLolIpc({ ipcMain: ipc, recorder: createLolRecorder({ logger: silentLogger }), window: win, logger });
  assert.equal(wired.notifyReady(), false);
  assert.equal(warned.length, 1);
});
