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
//   - The launcher's end_game.lol_end_game_stats (s185 C36, the only GEP source
//     of gold, damage and the "At a glance" facts) is cut to the own row at
//     ingest and merged into the stored record by match id or end time; if it
//     arrives after the save, the record is re-saved and the window gets the
//     same data-free "review ready" signal. If it never arrives, those fields
//     stay omitted.
//   - No Riot API call, no key, no network: GEP in, local file out.
//
// Pure and injectable: no electron import. node --test drives it with fakes.
//
// ASCII only. No em/en dashes, no smart quotes.

"use strict";

import fsp from "node:fs/promises";
import path from "node:path";

import { assertDataDir } from "./data_dir.js";
import {
  LOL_FEATURES,
  LOL_INFO_KEYS,
  LOL_LAUNCHER_FEATURES,
  LOL_LAUNCHER_INFO_KEYS,
  isLolGameId,
  isLolLauncherGameId,
} from "./features.js";
import { normalizeGepArgs } from "./gep_args.js";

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
// Handler-argument shapes: the payload objects of one handler call, each
// carrying a gameId. The ONE normaliser is gep_args.js normalizeGepArgs (s185
// C36); this name is kept for the League tests.
// ---------------------------------------------------------------------------
export function gepPayloads(args) {
  return normalizeGepArgs(args).payloads;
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

// The launcher (10902) end_game.lol_end_game_stats update, and nothing else
// from the launcher id.
function isAllowedLauncherInfo(u) {
  if (!isLolLauncherGameId(u.gameId)) return false;
  if (!LOL_LAUNCHER_FEATURES.includes(u.feature)) return false;
  const keys = Object.prototype.hasOwnProperty.call(LOL_LAUNCHER_INFO_KEYS, u.feature) ? LOL_LAUNCHER_INFO_KEYS[u.feature] : [];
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

// A name as { full, base }, lower-cased: full is the whole text ("name#tag"
// or "name"), base the part before any "#". An empty base is no name at all
// (S144-T-2804: "#TAG" once matched every "#..." name).
function nameParts(value) {
  const t = text(value);
  if (!t) return null;
  const full = t.toLowerCase();
  const base = full.split("#")[0].trim();
  return base ? { full, base, tagged: full.includes("#") } : null;
}

// Adds a name to an own-name set: the tagged form (if any) and the bare name.
function addOwnName(names, value) {
  const p = nameParts(value);
  if (!p) return;
  names.add(p.full);
  names.add(p.base);
}

export function ownNameSet(activePlayer) {
  const names = new Set();
  if (!isObj(activePlayer)) return names;
  for (const k of NAME_FIELDS) addOwnName(names, activePlayer[k]);
  return names;
}

function hasTaggedName(names) {
  for (const n of names) if (typeof n === "string" && n.includes("#")) return true;
  return false;
}

// Tag-aware (S144-T-2804): when the user's tagged Riot ID is known, a tagged
// candidate must equal it - "Name#EUW" is another player than "Name#AMB" even
// though they share a game name. A bare candidate (no tag) can only be
// compared by name.
function isOwnName(names, value) {
  const p = nameParts(value);
  if (!p || !names) return false;
  if (p.tagged && hasTaggedName(names)) return names.has(p.full);
  return names.has(p.base);
}

// A row is decided by its tagged Riot ID when both sides know one; only a row
// (or a user) with no tag falls back to the bare-name fields.
function isOwnRow(names, row) {
  if (!isObj(row)) return false;
  const fields = NAME_FIELDS.concat(["gameName"]);
  if (hasTaggedName(names)) {
    const tagged = fields.map((k) => nameParts(row[k])).filter((p) => p && p.tagged);
    if (tagged.length) return tagged.some((p) => names.has(p.full));
  }
  return fields.some((k) => isOwnName(names, row[k]));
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
// Launcher end_game (s185 C36): the user's OWN row only, at ingest.
// lol_end_game_stats carries every player of both teams; only the own row, the
// own team's win flag and the game length survive. The stats are cut to the
// keys renderer/lol_model.js reads (gold, damage, KDA, CS, vision and the "At a
// glance" facts). Rank-like fields (eloChange, league points) are never kept.
// ---------------------------------------------------------------------------
const END_GAME_STAT_KEYS = Object.freeze([
  "CHAMPIONS_KILLED",
  "NUM_DEATHS",
  "ASSISTS",
  "MINIONS_KILLED",
  "NEUTRAL_MINIONS_KILLED",
  "GOLD_EARNED",
  "TOTAL_DAMAGE_DEALT_TO_CHAMPIONS",
  "TOTAL_DAMAGE_TAKEN",
  "VISION_SCORE",
  "LEVEL",
  "WIN",
  "LOSE",
  "TOTAL_TIME_SPENT_DEAD",
  "LARGEST_KILLING_SPREE",
  "WARD_PLACED",
  "WARD_KILLED",
  "VISION_WARDS_BOUGHT_IN_GAME",
  "TOTAL_TIME_CROWD_CONTROL_DEALT",
  "TOTAL_DAMAGE_SELF_MITIGATED",
  "TOTAL_HEAL",
]);

function endGameValue(value) {
  let eg = gepValue(value);
  if (isObj(eg) && !Array.isArray(eg.teams) && eg.lol_end_game_stats != null) eg = gepValue(eg.lol_end_game_stats);
  return isObj(eg) ? eg : null;
}

function scrubEndGamePlayer(p) {
  const out = pickNames(p, {});
  if (text(p.gameName)) out.gameName = text(p.gameName);
  if (num(p.championId) != null) out.championId = num(p.championId);
  if (text(p.championName)) out.championName = text(p.championName);
  if (num(p.level) != null) out.level = num(p.level);
  if (text(p.detectedTeamPosition)) out.detectedTeamPosition = text(p.detectedTeamPosition);
  // Slot order matters (slot 6 is the trinket), so an empty slot stays 0.
  if (Array.isArray(p.items)) out.items = p.items.map((i) => (num(i) == null ? 0 : num(i)));
  const stats = {};
  const src = isObj(p.stats) ? p.stats : {};
  for (const k of END_GAME_STAT_KEYS) {
    if (num(src[k]) != null) stats[k] = num(src[k]);
  }
  out.stats = stats;
  return out;
}

// value: the lol_end_game_stats payload (string or object). names: the own
// lower-cased name set from the recorded active player, if any. Returns the
// own-row-only end_game object, or null when the own row cannot be found.
export function scrubEndGame(value, names) {
  const eg = endGameValue(value);
  if (!eg || !Array.isArray(eg.teams)) return null;
  const own = new Set(names || []);
  for (const k of ["summonerName", "riotId", "gameName"]) addOwnName(own, eg[k]);
  let found = null;
  if (own.size) {
    for (const team of eg.teams) {
      if (found || !isObj(team)) continue;
      const row = (Array.isArray(team.players) ? team.players : []).find((p) => isOwnRow(own, p));
      if (row) found = { team, row };
    }
  }
  if (!found) {
    // Fallback: the player team's row with the user's own championId.
    const champ = num(eg.championId);
    const mine = eg.teams.find((t) => isObj(t) && t.isPlayerTeam === true);
    const row = mine && champ != null ? (Array.isArray(mine.players) ? mine.players : []).find((p) => isObj(p) && num(p.championId) === champ) : null;
    if (row) found = { team: mine, row };
  }
  if (!found) return null;
  const team = { players: [scrubEndGamePlayer(found.row)] };
  if (typeof found.team.isPlayerTeam === "boolean") team.isPlayerTeam = found.team.isPlayerTeam;
  if (typeof found.team.isWinningTeam === "boolean") team.isWinningTeam = found.team.isWinningTeam;
  const out = { teams: [team] };
  const gid = idOf(eg.gameId);
  if (gid) out.gameId = gid;
  if (num(eg.gameLength) != null) out.gameLength = num(eg.gameLength);
  if (num(eg.championId) != null) out.championId = num(eg.championId);
  for (const k of ["summonerName", "riotId"]) {
    if (text(eg[k])) out[k] = text(eg[k]);
  }
  return out;
}

// The trailing digit run of a match id ("NA1_4711" and 4711 agree).
function matchDigits(id) {
  const m = /(\d+)\s*$/.exec(String(id == null ? "" : id));
  return m ? m[1] : null;
}

// Two match ids name the same match: equal digit runs when both have one,
// else equal text.
function sameMatch(a, b) {
  const da = matchDigits(a);
  const db = matchDigits(b);
  if (da && db) return da === db;
  return String(a) === String(b);
}

// How long after a record was saved an end_game with no comparable match id
// may still be merged into it.
export const END_GAME_MERGE_WINDOW_MS = 15 * 60 * 1000;

// ---------------------------------------------------------------------------
// The recorder state machine.
//   IDLE    --game-detected / first allowed update / matchStart--> IN_GAME
//   IN_GAME --GameEnd event or matchEnd event--> ENDED (record saved, then
//            onRecord(record) is called; only now may the window hear of it)
//   IN_GAME --game exit with no end signal--> IDLE (buffer dropped, nothing shown)
//   IN_GAME --a different matchId--> IN_GAME (earlier buffer dropped, nothing shown)
//   ENDED   --game exit--> IDLE; --game-detected / matchStart / new matchId--> IN_GAME
// "Different" and "new" compare match ids by their digit run (sameMatch), so
// "NA1_4711" repeats 4711.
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
  // The last record this process saved (end_game merges into it), and the
  // chain that serialises saves so a late merge never races the first write.
  let lastRecord = null;
  let persist = Promise.resolve();

  const newBuffer = () => ({
    match_id: null,
    match_state: {},
    live_client_data: {},
    snapshots: [],
    gameTime: null,
    names: new Set(),
    end_game: null,
  });

  // Save a record, then (only if it was written) signal the window. The signal
  // itself (wireLolIpc notifyReady) carries no data and is refused mid-game.
  const persistRecord = (record) => {
    if (!store || typeof store.save !== "function") return persist;
    persist = persist
      .then(() => store.save(record))
      .then((res) => {
        if (res && res.ok === false) return;
        if (onRecord) onRecord(record);
      })
      .catch((err) => logger.warn("League review could not be saved: " + errMessage(err)));
    return persist;
  };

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
    if (buf.end_game) record.end_game = buf.end_game;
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
    lastRecord = record;
    persistRecord(record);
  };

  // Does end_game belong to this record? Both match ids known: they must
  // agree. Otherwise: the record was saved within the merge window.
  const endGameFits = (record, eg) => {
    if (!isObj(record)) return false;
    const a = matchDigits(record.match_id);
    const b = matchDigits(eg.gameId);
    if (a && b) return a === b;
    const saved = Date.parse(record.recorded_at);
    if (!Number.isFinite(saved)) return false;
    const age = now().getTime() - saved;
    return age >= -60 * 1000 && age <= END_GAME_MERGE_WINDOW_MS;
  };

  const mergeInto = (record, eg) => {
    const merged = { ...record, end_game: eg };
    lastRecord = merged;
    return persistRecord(merged);
  };

  // A launcher end_game update. Mid-game for the same match: held in the
  // buffer and written with the record. After the record is saved: merged into
  // it, re-saved (same file) and re-signalled. No matching record: dropped.
  const applyEndGame = (value) => {
    const namesFrom = (rec) => ownNameSet(rec && rec.live_client_data && rec.live_client_data.active_player);
    if (state === RECORDER_STATE.IN_GAME && buf) {
      const eg = scrubEndGame(value, buf.names);
      const a = matchDigits(buf.match_id);
      const b = eg && matchDigits(eg.gameId);
      if (eg && a && b && a === b) {
        buf.end_game = eg;
        return;
      }
    }
    if (lastRecord) {
      const eg = scrubEndGame(value, namesFrom(lastRecord));
      if (eg && endGameFits(lastRecord, eg)) mergeInto(lastRecord, eg);
      else logger.info("League end_game matched no recorded game; dropped");
      return;
    }
    if (!store || typeof store.latest !== "function") return;
    // No record in this process (the app restarted after the game): the newest
    // stored record, if the end_game fits it.
    persist = persist
      .then(() => store.latest())
      .then((rec) => {
        if (lastRecord) return; // a game ended meanwhile; it owns the next merge.
        const eg = rec ? scrubEndGame(value, namesFrom(rec)) : null;
        if (eg && endGameFits(rec, eg)) {
          lastRecord = rec;
          mergeInto(rec, eg);
        } else {
          logger.info("League end_game matched no recorded game; dropped");
        }
      })
      .catch((err) => logger.warn("League end_game could not be merged: " + errMessage(err)));
  };

  const applyInfo = (u) => {
    const matchId = u.feature === "matchState" && u.key === "matchId" ? idOf(u.value) : null;
    if (state === RECORDER_STATE.ENDED) {
      // After the end signal only a NEW match id re-opens the recorder; a
      // repeat of the finished match's id (or anything else) is ignored.
      if (!matchId || (lastMatchId != null && sameMatch(matchId, lastMatchId))) return;
      begin();
    } else if (state === RECORDER_STATE.IDLE) {
      begin();
    } else if (matchId && buf.match_id != null && !sameMatch(matchId, buf.match_id)) {
      // S144-T-2805: a different match while one is buffered means the earlier
      // game closed with no end signal we saw. Its buffer is dropped (never
      // shown, as on a game exit) so two games never mix in one record.
      logger.info("League match changed with no match-end signal; the earlier buffer was dropped");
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
        if (isAllowedLauncherInfo(u)) applyEndGame(u.value);
        else if (isAllowedInfo(u)) applyInfo(u);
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
// `max` games and prunes the rest after every save. The install directory and
// the source tree are never written: data_dir.js assertDataDir is the guard.
// ---------------------------------------------------------------------------
function stampOf(iso) {
  return String(iso).replace(/[^0-9A-Za-z]/g, "-");
}

const FILE_RE = /^lol-[0-9A-Za-z-]+\.json$/;
// The store's own temp files: "." + <record file> + "." + pid + "." + ms + ".tmp".
const TMP_RE = /^\.lol-[0-9A-Za-z-]+\.json\.\d+\.\d+\.tmp$/;
// A temp file older than this was left by a crashed or failed write; a
// younger one may be another instance's write in flight and is kept.
export const STALE_TMP_MS = 10 * 60 * 1000;

// A stored League record: a plain object that is not some other kind
// (S144-T-2807: "null", a number or an array once came back as "the review").
function isLolRecord(rec) {
  return isObj(rec) && (rec.kind == null || rec.kind === "lol-post-game");
}

export function createLolStore(opts = {}) {
  const userDataDir = assertDataDir(opts.userDataDir, "League store");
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

  // S144-T-2806 backfill: temp files an earlier failed or crashed write left
  // behind (the store never listed them, so nothing ever removed them).
  const sweepTmp = async () => {
    let entries;
    try {
      entries = await fsp.readdir(dir);
    } catch (_err) {
      return;
    }
    const cutoff = Date.now() - STALE_TMP_MS;
    for (const f of entries.filter((e) => TMP_RE.test(e))) {
      try {
        const st = await fsp.stat(path.join(dir, f));
        if (st.isFile() && st.mtimeMs < cutoff) await fsp.unlink(path.join(dir, f));
      } catch (err) {
        logger.warn("League review temp sweep skipped a file: " + errMessage(err));
      }
    }
  };

  const prune = async () => {
    await sweepTmp();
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
    try {
      await fsp.writeFile(tmp, JSON.stringify(record) + "\n", "utf8");
      await fsp.rename(tmp, target);
    } catch (err) {
      // S144-T-2806: never leave the temp file behind (forward.js does the same).
      await fsp.rm(tmp, { force: true }).catch(() => {});
      throw err;
    }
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
      let rec;
      try {
        rec = JSON.parse(await fsp.readFile(path.join(dir, f), "utf8"));
      } catch (_err) {
        // A corrupt or half-written file is skipped, never fatal.
        continue;
      }
      if (isLolRecord(rec)) out.push(rec);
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
  // Fails CLOSED (S144-T-2808): with a window wired, only an event whose
  // sender IS that window's webContents is answered. No event, no sender or a
  // destroyed window (whose webContents getter throws) is untrusted.
  const trusted = (event) => {
    if (!win) return true;
    try {
      if (typeof win.isDestroyed === "function" && win.isDestroyed()) return false;
      return isObj(event) && event.sender != null && event.sender === win.webContents;
    } catch (_err) {
      return false;
    }
  };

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
    if (!win) return false;
    try {
      if (typeof win.isDestroyed === "function" && win.isDestroyed()) return false;
      if (!win.webContents || typeof win.webContents.send !== "function") return false;
      win.webContents.send(IPC_LEAGUE_REVIEW_READY);
      return true;
    } catch (err) {
      logger.warn("League review-ready signal could not be sent: " + errMessage(err));
      return false;
    }
  };

  ipcMain.handle(IPC_LEAGUE_LAST_REVIEW, onLastReview);
  return { onLastReview, notifyReady };
}
