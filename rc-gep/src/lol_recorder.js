// rc-gep/src/lol_recorder.js
//
// League of Legends post-game recorder (s185 C33). Records the user's OWN
// League match from in-game Overwolf GEP (game id 5426, features.js
// LOL_FEATURES) and hands the window a review ONLY after the match ends.
//
// It mirrors the TFT path in main.js (wireGep -> scrub at the choke point ->
// Forwarder with an atomic, capped local file): the GEP handlers live in
// main.js (wireLolGep), the ingest scrub and the state machine live here, and
// the local store writes atomically and keeps a bounded history.
//
// Compliance (docs/AMBERSTONE_PUBLIC_APP.md section 2, 2a RULING C):
//   - While a League game is running NOTHING is shown, computed for display or
//     sent to any window. The main process only buffers the user's own-row
//     snapshots, in memory. The window may ask (IPC_LEAGUE_LAST_REVIEW), but
//     while a game is active the answer is { status: "in-game", record: null },
//     and the "review ready" signal is refused until the game has ended.
//   - Own player only, at INGEST: other players' all_players rows are dropped
//     on arrival, events not involving the user are dropped, and every other
//     player's name is removed from the events that are kept.
//   - A game that closes with no match-end signal (GameEnd in the Live Client
//     events, or the matchState matchEnd event) is dropped, never shown.
//   - Storage is the app's userData directory only (createLolStore refuses the
//     install directory and the source tree); the last N games are kept
//     (default 20), older ones are pruned.
//   - No Riot API call, no key, no network: GEP in, local file out.
//
// Pure and injectable: no electron import. node --test drives it with fakes.
//
// ASCII only. No em/en dashes, no smart quotes.

"use strict";

import fsp from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";

import { LOL_FEATURES, LOL_INFO_KEYS, isLolGameId } from "./features.js";

const MODULE_DIR = path.dirname(fileURLToPath(import.meta.url));
// rc-gep/ in a checkout, <resources>/app(.asar) in an installed build.
const APP_ROOT = path.resolve(MODULE_DIR, "..");

// IPC channels shared with src/preload.cjs (CommonJS, so it repeats these two
// literals; test/lol_recorder.test.mjs pins that they match).
export const IPC_LEAGUE_LAST_REVIEW = "amberstone:league-last-review";
export const IPC_LEAGUE_REVIEW_READY = "amberstone:league-review-ready";

export const RECORDER_STATE = Object.freeze({
  IDLE: "idle",
  IN_GAME: "in-game",
  ENDED: "ended",
});

export const DEFAULT_KEEP = 20;
export const STORE_SUBDIR = "league-reviews";
const MAX_SNAPSHOTS = 600;
const MAX_EVENTS = 1000;
const RECORD_SCHEMA = 1;

const silentLogger = { info: () => {}, warn: () => {}, error: () => {} };

function errMessage(err) {
  return (err && err.message) || String(err);
}

function isObj(v) {
  return v !== null && typeof v === "object" && !Array.isArray(v);
}

// JSON-string-or-object, as GEP delivers values. Unparseable -> null.
function gepValue(v) {
  if (typeof v !== "string") return v == null ? null : v;
  try {
    return JSON.parse(v);
  } catch (_err) {
    return null;
  }
}

function num(v) {
  if (typeof v === "number") return Number.isFinite(v) ? v : null;
  if (typeof v === "string" && v.trim() !== "") {
    const n = Number(v);
    return Number.isFinite(n) ? n : null;
  }
  return null;
}

function text(v) {
  return typeof v === "string" && v.trim() !== "" ? v.trim() : null;
}

// ---------------------------------------------------------------------------
// Handler-argument shapes. ow-electron GEP calls a handler either with one
// payload, or as (event, gameId, ...payloads). Returns the payload objects,
// each carrying a gameId.
// ---------------------------------------------------------------------------
export function gepPayloads(args) {
  if (!Array.isArray(args) || args.length === 0) return [];
  if (args.length === 1) return isObj(args[0]) ? [args[0]] : [];
  const gid = args[1] != null && typeof args[1] !== "object" ? args[1] : null;
  const rest = args.slice(2).filter(isObj);
  if (!rest.length) return isObj(args[0]) ? [args[0]] : [];
  return rest.map((p) => (p.gameId == null && gid != null ? { ...p, gameId: gid } : p));
}

// One info payload -> [{gameId, feature, key, value}]. Reads the flat
// ow-electron shape {feature, key, value} and the native shape
// {feature, info: {<category>: {<key>: value}}}.
function flattenInfo(raw) {
  if (!isObj(raw) || typeof raw.feature !== "string") return [];
  if (typeof raw.key === "string") {
    return [{ gameId: raw.gameId, feature: raw.feature, key: raw.key, value: raw.value !== undefined ? raw.value : raw.data }];
  }
  if (!isObj(raw.info)) return [];
  const out = [];
  for (const cat of Object.keys(raw.info)) {
    const group = raw.info[cat];
    if (!isObj(group)) continue;
    for (const key of Object.keys(group)) {
      out.push({ gameId: raw.gameId, feature: raw.feature, key, value: group[key] });
    }
  }
  return out;
}

function isAllowedInfo(u) {
  if (!isLolGameId(u.gameId)) return false;
  if (!LOL_FEATURES.includes(u.feature)) return false;
  const keys = Object.prototype.hasOwnProperty.call(LOL_INFO_KEYS, u.feature) ? LOL_INFO_KEYS[u.feature] : [];
  return keys.includes(u.key);
}

// ---------------------------------------------------------------------------
// Ingest scrub: keep only the own fields the review reads (renderer/lol_model.js).
// ---------------------------------------------------------------------------
const NAME_FIELDS = ["riotId", "riotIdGameName", "summonerName"];

function pickRune(r) {
  if (!isObj(r)) return null;
  const out = {};
  if (num(r.id) != null) out.id = num(r.id);
  if (text(r.displayName)) out.displayName = text(r.displayName);
  return Object.keys(out).length ? out : null;
}

function pickRunes(fr, withGeneral) {
  if (!isObj(fr)) return null;
  const out = {};
  for (const k of ["keystone", "primaryRuneTree", "secondaryRuneTree"]) {
    const r = pickRune(fr[k]);
    if (r) out[k] = r;
  }
  if (withGeneral && Array.isArray(fr.generalRunes)) {
    out.generalRunes = fr.generalRunes.map(pickRune).filter(Boolean);
  }
  return Object.keys(out).length ? out : null;
}

function pickNames(src, out) {
  for (const k of NAME_FIELDS) {
    if (text(src[k])) out[k] = text(src[k]);
  }
  return out;
}

// live_client_data.active_player -> { riotId, riotIdGameName, summonerName,
// fullRunes }, or null. Live stats, gold and abilities are never kept.
export function scrubActivePlayer(value) {
  let ap = gepValue(value);
  if (isObj(ap) && isObj(ap.active_player) && !NAME_FIELDS.some((k) => text(ap[k]))) ap = ap.active_player;
  if (!isObj(ap)) return null;
  const out = pickNames(ap, {});
  if (!Object.keys(out).length) return null;
  const fr = pickRunes(ap.fullRunes, true);
  if (fr) out.fullRunes = fr;
  return out;
}

// The own all_players row -> the fields the review reads. Team, death state,
// respawn timer, skin and the like are dropped.
export function scrubOwnPlayer(row) {
  if (!isObj(row)) return null;
  const out = pickNames(row, {});
  if (text(row.championName)) out.championName = text(row.championName);
  if (text(row.position)) out.position = text(row.position);
  if (num(row.level) != null) out.level = num(row.level);
  const items = [];
  for (const it of Array.isArray(row.items) ? row.items : []) {
    const id = num(it && it.itemID);
    if (!isObj(it) || id == null || id === 0) continue;
    const item = { itemID: id };
    if (text(it.displayName)) item.displayName = text(it.displayName);
    if (num(it.slot) != null) item.slot = num(it.slot);
    if (typeof it.consumable === "boolean") item.consumable = it.consumable;
    items.push(item);
  }
  out.items = items;
  if (isObj(row.scores)) {
    const sc = {};
    for (const k of ["kills", "deaths", "assists", "creepScore", "wardScore"]) {
      if (num(row.scores[k]) != null) sc[k] = num(row.scores[k]);
    }
    out.scores = sc;
  }
  if (isObj(row.summonerSpells)) {
    const ss = {};
    for (const k of ["summonerSpellOne", "summonerSpellTwo"]) {
      const name = text(row.summonerSpells[k] && row.summonerSpells[k].displayName);
      if (name) ss[k] = { displayName: name };
    }
    out.summonerSpells = ss;
  }
  const runes = pickRunes(row.runes, false);
  if (runes) out.runes = runes;
  return out;
}

export function ownNameSet(activePlayer) {
  const names = new Set();
  if (!isObj(activePlayer)) return names;
  for (const k of NAME_FIELDS) {
    const t = text(activePlayer[k]);
    if (!t) continue;
    names.add(t.toLowerCase());
    if (t.includes("#")) names.add(t.split("#")[0].toLowerCase());
  }
  return names;
}

function isOwnName(names, value) {
  const t = text(value);
  return Boolean(t) && (names.has(t.toLowerCase()) || names.has(t.split("#")[0].toLowerCase()));
}

function isOwnRow(names, row) {
  return isObj(row) && NAME_FIELDS.concat(["gameName"]).some((k) => isOwnName(names, row[k]));
}

const OWN_EVENT_NAMES = new Set([
  "ChampionKill",
  "Multikill",
  "FirstBlood",
  "DragonKill",
  "HeraldKill",
  "BaronKill",
  "HordeKill",
  "AtakhanKill",
  "TurretKilled",
  "InhibKilled",
]);

// Live Client events -> only the user's own moments plus GameEnd, with every
// other player's name removed. names: the own lower-cased name set.
export function scrubOwnEvents(events, names) {
  const out = [];
  if (!Array.isArray(events)) return out;
  for (const e of events) {
    if (!isObj(e) || !text(e.EventName) || num(e.EventTime) == null) continue;
    const base = { EventName: e.EventName, EventTime: num(e.EventTime) };
    if (num(e.EventID) != null) base.EventID = num(e.EventID);
    if (e.EventName === "GameEnd") {
      if (text(e.Result)) base.Result = text(e.Result);
      out.push(base);
      continue;
    }
    if (!OWN_EVENT_NAMES.has(e.EventName) || !names || names.size === 0) continue;
    const killer = isOwnName(names, e.KillerName);
    const victim = isOwnName(names, e.VictimName);
    const recipient = isOwnName(names, e.Recipient);
    const assisters = Array.isArray(e.Assisters) ? e.Assisters.filter((a) => isOwnName(names, a)) : [];
    if (!killer && !victim && !recipient && !assisters.length) continue;
    if (killer) base.KillerName = text(e.KillerName);
    if (victim) base.VictimName = text(e.VictimName);
    if (recipient) base.Recipient = text(e.Recipient);
    if (assisters.length) base.Assisters = assisters.map(text);
    if (num(e.KillStreak) != null) base.KillStreak = num(e.KillStreak);
    if (text(e.DragonType)) base.DragonType = text(e.DragonType);
    if (e.Stolen != null) base.Stolen = String(e.Stolen);
    out.push(base);
  }
  return out;
}

// A match id as text. A numeric string is kept verbatim (never JSON-parsed, so
// a long id cannot lose precision).
function idOf(value) {
  if (typeof value === "string") return text(value);
  return num(value) != null ? String(value) : null;
}

function eventsOf(value) {
  const ev = gepValue(value);
  if (Array.isArray(ev)) return ev;
  if (isObj(ev) && Array.isArray(ev.Events)) return ev.Events;
  return null;
}

// ---------------------------------------------------------------------------
// The recorder state machine.
//   IDLE    --game-detected / first allowed update / matchStart--> IN_GAME
//   IN_GAME --GameEnd event or matchEnd event--> ENDED (record saved, then
//            onRecord(record) is called; only now may the window hear of it)
//   IN_GAME --game exit with no end signal--> IDLE (buffer dropped, nothing shown)
//   ENDED   --game exit--> IDLE; --game-detected / matchStart / new matchId--> IN_GAME
// deps: { store: { save(record) }, logger?, onRecord?(record), now?() }
// ---------------------------------------------------------------------------
export function createLolRecorder(deps = {}) {
  const store = deps.store || null;
  const logger = deps.logger || silentLogger;
  const onRecord = typeof deps.onRecord === "function" ? deps.onRecord : null;
  const now = typeof deps.now === "function" ? deps.now : () => new Date();
  let state = RECORDER_STATE.IDLE;
  let buf = null;
  let lastMatchId = null;

  const newBuffer = () => ({
    match_id: null,
    match_state: {},
    live_client_data: {},
    snapshots: [],
    gameTime: null,
    names: new Set(),
  });

  const begin = () => {
    state = RECORDER_STATE.IN_GAME;
    buf = newBuffer();
  };

  const snapshot = (row) => {
    if (buf.gameTime == null || buf.snapshots.length >= MAX_SNAPSHOTS) return;
    const items = (row.items || []).map((it) => {
      const s = { itemID: it.itemID };
      if (it.displayName) s.displayName = it.displayName;
      if (typeof it.consumable === "boolean") s.consumable = it.consumable;
      return s;
    });
    const sig = String(row.level) + "|" + items.map((i) => i.itemID).sort((a, b) => a - b).join(",");
    const last = buf.snapshots[buf.snapshots.length - 1];
    if (last && last.sig === sig) return;
    const snap = { gameTime: buf.gameTime, items };
    if (row.level != null) snap.level = row.level;
    Object.defineProperty(snap, "sig", { value: sig, enumerable: false });
    buf.snapshots.push(snap);
  };

  const buildRecord = (signal) => {
    const lcd = buf.live_client_data;
    if (!Array.isArray(lcd.all_players) || !lcd.all_players.length) return null;
    const record = {
      schema: RECORD_SCHEMA,
      kind: "lol-post-game",
      match_id: buf.match_id,
      recorded_at: now().toISOString(),
      end_signal: signal,
      match_state: { ...buf.match_state },
      live_client_data: {
        all_players: lcd.all_players,
        events: { Events: lcd.events ? lcd.events.Events : [] },
      },
      snapshots: buf.snapshots.map((s) => ({ ...s })),
    };
    if (lcd.active_player) record.live_client_data.active_player = lcd.active_player;
    return record;
  };

  const end = (signal) => {
    if (state !== RECORDER_STATE.IN_GAME) return;
    const record = buildRecord(signal);
    state = RECORDER_STATE.ENDED;
    lastMatchId = buf.match_id;
    buf = null;
    if (!record) {
      logger.info("League game ended with no own row recorded; nothing to review");
      return;
    }
    if (!store || typeof store.save !== "function") return;
    Promise.resolve()
      .then(() => store.save(record))
      .then((res) => {
        if (res && res.ok === false) return;
        if (onRecord) onRecord(record);
      })
      .catch((err) => logger.warn("League review could not be saved: " + errMessage(err)));
  };

  const applyInfo = (u) => {
    const matchId = u.feature === "matchState" && u.key === "matchId" ? idOf(u.value) : null;
    if (state === RECORDER_STATE.ENDED) {
      // After the end signal only a NEW match id re-opens the recorder; a
      // repeat of the finished match's id (or anything else) is ignored.
      if (!matchId || matchId === lastMatchId) return;
      begin();
    } else if (state === RECORDER_STATE.IDLE) {
      begin();
    }
    const lcd = buf.live_client_data;
    if (u.feature === "matchState") {
      if (u.key === "queueId") {
        const q = num(gepValue(u.value));
        if (q != null) buf.match_state.queueId = q;
      } else if (matchId) {
        buf.match_id = matchId;
      }
      return;
    }
    if (u.key === "game_data") {
      const gd = gepValue(u.value);
      const t = isObj(gd) ? num(gd.gameTime) : null;
      if (t != null) buf.gameTime = t;
    } else if (u.key === "active_player") {
      const ap = scrubActivePlayer(u.value);
      if (!ap) return;
      lcd.active_player = ap;
      buf.names = ownNameSet(ap);
    } else if (u.key === "all_players") {
      if (!buf.names.size) return; // own row cannot be told apart yet: drop it all.
      const all = gepValue(u.value);
      if (!Array.isArray(all)) return;
      const own = all.find((row) => isOwnRow(buf.names, row));
      if (!own) return;
      const row = scrubOwnPlayer(own);
      lcd.all_players = [row];
      snapshot(row);
    } else if (u.key === "events") {
      const list = eventsOf(u.value);
      if (!list) return;
      const scrubbed = scrubOwnEvents(list, buf.names);
      const merged = new Map();
      for (const e of (lcd.events && lcd.events.Events) || []) merged.set(e.EventID != null ? "id" + e.EventID : e.EventName + "@" + e.EventTime, e);
      for (const e of scrubbed) merged.set(e.EventID != null ? "id" + e.EventID : e.EventName + "@" + e.EventTime, e);
      const events = Array.from(merged.values()).sort((a, b) => a.EventTime - b.EventTime).slice(0, MAX_EVENTS);
      lcd.events = { Events: events };
      if (list.some((e) => isObj(e) && e.EventName === "GameEnd")) end("GameEnd");
    }
  };

  const ingestInfo = (raw) => {
    try {
      for (const u of flattenInfo(raw)) {
        if (isAllowedInfo(u)) applyInfo(u);
      }
    } catch (err) {
      logger.warn("League info update skipped: " + errMessage(err));
    }
  };

  const ingestEvent = (raw) => {
    try {
      if (!isObj(raw) || !isLolGameId(raw.gameId) || raw.feature !== "matchState") return;
      const names = Array.isArray(raw.events)
        ? raw.events.map((e) => isObj(e) && (e.name || e.key)).filter(Boolean)
        : [raw.name || raw.key].filter(Boolean);
      for (const name of names) {
        if (name === "matchStart" && state !== RECORDER_STATE.IN_GAME) begin();
        else if (name === "matchEnd") end("matchEnd");
      }
    } catch (err) {
      logger.warn("League game event skipped: " + errMessage(err));
    }
  };

  const gameDetected = (gameId) => {
    if (!isLolGameId(gameId)) return;
    if (state !== RECORDER_STATE.IN_GAME) begin();
  };

  const gameExited = (gameId) => {
    if (!isLolGameId(gameId)) return;
    if (state === RECORDER_STATE.IN_GAME) {
      logger.info("League game closed with no match-end signal; its buffer was dropped");
    }
    state = RECORDER_STATE.IDLE;
    buf = null;
  };

  return {
    gameDetected,
    gameExited,
    ingestInfo,
    ingestEvent,
    state: () => state,
    isGameActive: () => state === RECORDER_STATE.IN_GAME,
    // Test seam: the live in-memory buffer (null when no game is buffered).
    _buffer: () => buf,
  };
}

// ---------------------------------------------------------------------------
// Store: <userData>/league-reviews/lol-<recorded_at>[-<match id>].json, written
// atomically (tmp + rename, as forward.js does for its spool); keeps the last
// `max` games and prunes the rest after every save.
// ---------------------------------------------------------------------------
function isInside(child, parent) {
  const norm = (p) => (process.platform === "win32" ? path.resolve(p).toLowerCase() : path.resolve(p));
  const rel = path.relative(norm(parent), norm(child));
  return rel === "" || (!rel.startsWith("..") && !path.isAbsolute(rel));
}

// The install directory and the source tree are never written. APP_ROOT's
// parent is the repo root in a checkout and the resources dir in a build.
function forbiddenRoots() {
  return [path.resolve(APP_ROOT, ".."), path.dirname(process.execPath)];
}

function stampOf(iso) {
  return String(iso).replace(/[^0-9A-Za-z]/g, "-");
}

const FILE_RE = /^lol-[0-9A-Za-z-]+\.json$/;

export function createLolStore(opts = {}) {
  const userDataDir = typeof opts.userDataDir === "string" ? opts.userDataDir.trim() : "";
  if (!userDataDir) throw new Error("rc-gep: League store needs the app userData directory");
  if (forbiddenRoots().some((root) => isInside(userDataDir, root))) {
    throw new Error("rc-gep: League store must live in userData, not the install or source directory");
  }
  const dir = path.join(userDataDir, STORE_SUBDIR);
  const max = Number.isInteger(opts.max) && opts.max > 0 ? opts.max : DEFAULT_KEEP;
  const logger = opts.logger || silentLogger;
  let chain = Promise.resolve();

  const names = async () => {
    let entries;
    try {
      entries = await fsp.readdir(dir);
    } catch (_err) {
      return [];
    }
    return entries.filter((f) => FILE_RE.test(f)).sort();
  };

  const prune = async () => {
    const all = await names();
    for (const f of all.slice(0, Math.max(all.length - max, 0))) {
      try {
        await fsp.unlink(path.join(dir, f));
      } catch (err) {
        logger.warn("League review prune skipped a file: " + errMessage(err));
      }
    }
  };

  const write = async (record) => {
    await fsp.mkdir(dir, { recursive: true });
    const id = record && record.match_id != null ? "-" + stampOf(record.match_id).slice(0, 40) : "";
    const file = "lol-" + stampOf(record && record.recorded_at ? record.recorded_at : new Date().toISOString()) + id + ".json";
    const target = path.join(dir, file);
    const tmp = path.join(dir, "." + file + "." + process.pid + "." + Date.now() + ".tmp");
    await fsp.writeFile(tmp, JSON.stringify(record) + "\n", "utf8");
    await fsp.rename(tmp, target);
    await prune();
    return { ok: true, file };
  };

  // Saves are serialised so a prune never races a write.
  const save = (record) => {
    const run = chain.then(() => write(record));
    chain = run.catch(() => {});
    return run;
  };

  const list = async (limit = max) => {
    const out = [];
    const all = (await names()).reverse();
    for (const f of all) {
      if (out.length >= limit) break;
      try {
        out.push(JSON.parse(await fsp.readFile(path.join(dir, f), "utf8")));
      } catch (_err) {
        // A corrupt or half-written file is skipped, never fatal.
      }
    }
    return out;
  };

  const latest = async () => {
    const one = await list(1);
    return one.length ? one[0] : null;
  };

  return { dir, max, save, list, latest };
}

// ---------------------------------------------------------------------------
// Main-process IPC for the League review page. Only the desktop window's own
// webContents is answered. deps: { ipcMain, recorder, store, window?, logger? }.
// notifyReady() is the ONLY send toward the window, it carries no game data,
// and it is refused while a game is active.
// ---------------------------------------------------------------------------
export function wireLolIpc(deps) {
  const ipcMain = deps.ipcMain;
  const recorder = deps.recorder;
  const store = deps.store || null;
  const win = deps.window || null;
  const logger = deps.logger || silentLogger;
  const trusted = (event) => !win || !event || event.sender === win.webContents;

  const onLastReview = async (event) => {
    if (!trusted(event)) {
      logger.warn("League review request from an unknown sender was dropped");
      return { status: "untrusted-sender", record: null };
    }
    if (recorder.isGameActive()) return { status: "in-game", record: null };
    let record = null;
    try {
      record = store && typeof store.latest === "function" ? await store.latest() : null;
    } catch (err) {
      logger.warn("League review could not be read: " + errMessage(err));
      record = null;
    }
    // A game may have started while the file was read.
    if (recorder.isGameActive()) return { status: "in-game", record: null };
    return { status: "ok", record };
  };

  const notifyReady = () => {
    if (recorder.isGameActive()) return false;
    if (!win || !win.webContents || typeof win.webContents.send !== "function") return false;
    if (typeof win.isDestroyed === "function" && win.isDestroyed()) return false;
    win.webContents.send(IPC_LEAGUE_REVIEW_READY);
    return true;
  };

  ipcMain.handle(IPC_LEAGUE_LAST_REVIEW, onLastReview);
  return { onLastReview, notifyReady };
}
