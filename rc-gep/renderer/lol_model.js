// rc-gep/renderer/lol_model.js
//
// Pure view-model for the League of Legends post-game review (s185 C29). No
// DOM, no network, no Electron; unit-tested under `node --test`
// (rc-gep/test/lol_review.test.mjs). It mirrors model.js for the TFT review:
// the page renders a scrubbed record, and this layer only picks, orders and
// formats it.
//
// Input: one recorded game in the shape Overwolf GEP delivers for League
// (https://dev.overwolf.com/ow-electron/live-game-data-gep/supported-games/
// league-of-legends):
//   match_state.queueId        GEP matchState.queueId (game_mode / gameMode are
//                              unreliable, so the queue label comes from here)
//   end_game                   launcher end_game.lol_end_game_stats: gameLength,
//                              summonerName, championId, teams[].isPlayerTeam /
//                              isWinningTeam / players[] (items, spell ids,
//                              level, detectedTeamPosition, UPPER_SNAKE stats)
//   live_client_data           active_player (riotId, fullRunes), all_players[]
//                              (championName, position, items[], summonerSpells,
//                              scores) and events ({"Events": [...]})
//   snapshots                  the own all_players row (items, level) as it was
//                              at each live_client_data update, stamped with
//                              game_data.gameTime; the source of the build order
//                              and the level timeline
//   recorded_at                the app's own clock when end_game arrived
// Values may arrive as JSON strings (classic GEP) or objects (ow-electron).
//
// Compliance (docs/AMBERSTONE_PUBLIC_APP.md section 2, 2a RULING C): the user's
// OWN game only. Other players' rows are used solely to find the user's own
// row and never reach the view model; event names are matched, never shown.
// Nothing here computes a win probability, compares the user with a lane
// opponent, scouts anyone or reads ranks. A field with no GEP source is
// omitted (null), never invented.
//
// ASCII only.

"use strict";

// Queue ids (Riot queue catalogue). An unknown id yields no label.
export const LOL_QUEUE_LABELS = Object.freeze({
  400: "Normal Draft",
  420: "Ranked Solo/Duo",
  430: "Normal Blind",
  440: "Ranked Flex",
  450: "ARAM",
  480: "Swiftplay",
  490: "Quickplay",
  700: "Clash",
  1700: "Arena",
  2400: "ARAM Mayhem",
});

const ROLE_LABELS = Object.freeze({
  TOP: "Top",
  JUNGLE: "Jungle",
  MIDDLE: "Mid",
  MID: "Mid",
  BOTTOM: "Bot",
  BOT: "Bot",
  ADC: "Bot",
  UTILITY: "Support",
  SUPPORT: "Support",
});

const DRAGON_LABELS = Object.freeze({
  Fire: "Infernal dragon",
  Water: "Ocean dragon",
  Earth: "Mountain dragon",
  Air: "Cloud dragon",
  Hextech: "Hextech dragon",
  Chemtech: "Chemtech dragon",
  Elder: "Elder dragon",
});

const OBJECTIVE_LABELS = Object.freeze({
  HeraldKill: "Rift Herald",
  BaronKill: "Baron Nashor",
  HordeKill: "Voidgrub",
  AtakhanKill: "Atakhan",
  TurretKilled: "Turret",
  InhibKilled: "Inhibitor",
});

const MULTIKILL_LABELS = Object.freeze({ 2: "Double kill", 3: "Triple kill", 4: "Quadra kill", 5: "Penta kill" });

const TRINKET_SLOT = 6;

// JSON-string-or-object, as GEP delivers it. Unparseable -> null.
export function gepValue(v) {
  if (typeof v !== "string") return v == null ? null : v;
  try {
    return JSON.parse(v);
  } catch (_err) {
    return null;
  }
}

// A finite number from a number or a numeric string; anything else -> null.
export function num(v) {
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

// An array, or [] for anything else (S144-T-2814: a malformed GEP field that
// should be a list - players, items, snapshot items - is skipped, never
// iterated as a string or called .some() on as an object).
function list(v) {
  return Array.isArray(v) ? v : [];
}

function isObj(v) {
  return v != null && typeof v === "object" && !Array.isArray(v);
}

// A label table hit on an OWN key only (every table value is a string); else
// null (S144-T-2813:
// an event or dragon type named "toString" or "constructor" once resolved to
// an Object.prototype function and reached the page as its source text).
function label(table, key) {
  if (key == null) return null;
  const k = String(key);
  return Object.prototype.hasOwnProperty.call(table, k) ? table[k] : null;
}

// A non-negative whole count, or null (S144-T-2815).
function count(v) {
  const n = num(v);
  return n != null && n >= 0 && Number.isInteger(n) ? n : null;
}

// "31450" -> "31,450". Non-numbers -> null.
export function groupThousands(v) {
  const n = num(v);
  if (n == null) return null;
  const sign = n < 0 ? "-" : "";
  const digits = String(Math.round(Math.abs(n)));
  return sign + digits.replace(/\B(?=(\d{3})+(?!\d))/g, ",");
}

// Per-minute rate, one decimal; null unless both inputs are usable.
export function perMinute(value, durationS, decimals = 1) {
  const v = num(value);
  const d = num(durationS);
  if (v == null || d == null || d <= 0) return null;
  const f = 10 ** decimals;
  return Math.round((v / (d / 60)) * f) / f;
}

export function queueLabel(queueId) {
  const n = num(queueId);
  return n == null ? null : label(LOL_QUEUE_LABELS, n);
}

export function roleLabel(position) {
  const p = text(position);
  return p ? label(ROLE_LABELS, p.toUpperCase()) : null;
}

// A name as { full, base, tagged }, lower-cased: full is the whole text
// ("name#tag" or "name"), base the part before any "#". An empty base is no
// name at all (S144-T-2812: "#TAG" once matched every "#..." name).
function nameParts(value) {
  const t = text(value);
  if (!t) return null;
  const full = t.toLowerCase();
  const base = full.split("#")[0].trim();
  return base ? { full, base, tagged: full.includes("#") } : null;
}

// Every lower-cased spelling of the local player's name the record carries
// (Riot ID, game name without the tag, legacy summoner name).
export function ownNames(record) {
  const names = new Set();
  const add = (v) => {
    const p = nameParts(v);
    if (!p) return;
    names.add(p.full);
    names.add(p.base);
  };
  const lcd = gepValue(record && record.live_client_data) || {};
  const ap = gepValue(lcd.active_player) || {};
  add(ap.riotId);
  add(ap.riotIdGameName);
  add(ap.summonerName);
  const eg = gepValue(record && record.end_game) || {};
  add(eg.summonerName);
  add(eg.riotId);
  return names;
}

function hasTaggedName(names) {
  for (const n of names) if (typeof n === "string" && n.includes("#")) return true;
  return false;
}

// Tag-aware (S144-T-2812): when the user's tagged Riot ID is known, a tagged
// candidate must equal it - "Name#EUW" is another player than "Name#AMB" even
// though they share a game name. A bare candidate (event killer names carry
// no tag) can only be compared by name.
function isOwn(names, value) {
  const p = nameParts(value);
  if (!p) return false;
  if (p.tagged && hasTaggedName(names)) return names.has(p.full);
  return names.has(p.base);
}

function playerNames(p) {
  return [p.riotId, p.riotIdGameName, p.summonerName, p.gameName];
}

// A player row is decided by its tagged Riot ID when both sides know one;
// only a row (or a user) with no tag falls back to the bare-name fields.
function isOwnRow(names, row) {
  if (!isObj(row)) return false;
  const fields = playerNames(row);
  if (hasTaggedName(names)) {
    const tagged = fields.map(nameParts).filter((p) => p && p.tagged);
    if (tagged.length) return tagged.some((p) => names.has(p.full));
  }
  return fields.some((n) => isOwn(names, n));
}

// The user's own end_game player row and its team, or {player: null}.
export function ownEndGamePlayer(record, names = ownNames(record)) {
  const eg = gepValue(record && record.end_game) || {};
  const teams = list(eg.teams).filter(isObj);
  for (const team of teams) {
    for (const p of list(team.players)) {
      if (isOwnRow(names, p)) return { player: p, team };
    }
  }
  // Fallback: the player team's row with the user's own championId.
  const champ = num(eg.championId);
  const mine = teams.find((t) => t.isPlayerTeam === true);
  if (mine && champ != null) {
    const p = list(mine.players).find((r) => isObj(r) && num(r.championId) === champ);
    if (p) return { player: p, team: mine };
  }
  return { player: null, team: mine || null };
}

// The user's own live_client_data.all_players row, or null.
export function ownLivePlayer(record, names = ownNames(record)) {
  const lcd = gepValue(record && record.live_client_data) || {};
  const all = gepValue(lcd.all_players);
  if (!Array.isArray(all)) return null;
  return all.find((p) => isOwnRow(names, p)) || null;
}

function sortedSnapshots(record) {
  const snaps = gepValue(record && record.snapshots);
  if (!Array.isArray(snaps)) return [];
  return snaps
    .filter((s) => isObj(s) && num(s.gameTime) != null)
    .slice()
    .sort((a, b) => num(a.gameTime) - num(b.gameTime));
}

function itemCatalog(record, live) {
  // itemID -> { name, consumable } from every own-row item the record carries.
  const cat = new Map();
  const take = (it) => {
    const id = num(it && it.itemID);
    const name = text(it && it.displayName);
    if (id == null || id === 0 || !name) return;
    if (!cat.has(id)) cat.set(id, { name, consumable: it.consumable === true });
  };
  for (const s of sortedSnapshots(record)) for (const it of list(s.items)) take(it);
  for (const it of list(live && live.items)) take(it);
  return cat;
}

// Final build in slot order: [{ id, name, trinket }]. Unnamed ids are dropped.
export function finalBuild(record, player, live) {
  const cat = itemCatalog(record, live);
  const out = [];
  if (player && Array.isArray(player.items)) {
    player.items.forEach((raw, slot) => {
      const id = num(raw);
      if (id == null || id === 0 || !cat.has(id)) return;
      out.push({ id, name: cat.get(id).name, trinket: slot === TRINKET_SLOT });
    });
    return out;
  }
  const items = list(live && live.items)
    .filter(isObj)
    .slice()
    .sort((a, b) => (num(a.slot) || 0) - (num(b.slot) || 0));
  for (const it of items) {
    const id = num(it.itemID);
    if (id == null || id === 0 || !cat.has(id)) continue;
    out.push({ id, name: cat.get(id).name, trinket: num(it.slot) === TRINKET_SLOT });
  }
  return out;
}

// Build order: each non-trinket, non-consumable final-build item with the game
// time it was first held, from the own-row snapshots. Items never seen in a
// snapshot carry no time and are left out (never guessed).
export function buildOrder(record, build, live) {
  const cat = itemCatalog(record, live);
  const snaps = sortedSnapshots(record);
  const seen = new Set();
  const out = [];
  for (const it of build) {
    if (it.trinket || seen.has(it.id)) continue;
    seen.add(it.id);
    if (cat.get(it.id) && cat.get(it.id).consumable) continue;
    const first = snaps.find((s) => list(s.items).some((x) => num(x && x.itemID) === it.id));
    if (first) out.push({ t: num(first.gameTime), name: it.name });
  }
  return out.sort((a, b) => a.t - b.t);
}

// Level ups from the snapshots: [{ level, t }], each level once, ascending.
export function levelTimeline(record) {
  const out = [];
  let prev = null;
  for (const s of sortedSnapshots(record)) {
    const lvl = num(s.level);
    if (lvl == null) continue;
    if (prev != null && lvl > prev) out.push({ level: lvl, t: num(s.gameTime) });
    if (prev == null || lvl > prev) prev = lvl;
  }
  return out;
}

function eventList(record) {
  const lcd = gepValue(record && record.live_client_data) || {};
  const ev = gepValue(lcd.events);
  const list = Array.isArray(ev) ? ev : ev && Array.isArray(ev.Events) ? ev.Events : [];
  return list.filter((e) => e && text(e.EventName) && num(e.EventTime) != null);
}

function involves(names, e) {
  if (isOwn(names, e.KillerName)) return true;
  return Array.isArray(e.Assisters) && e.Assisters.some((a) => isOwn(names, a));
}

// The user's own moments: [{ t, kind, label, detail }] where kind is kill,
// death, assist or objective. No other player's name is carried.
export function ownEvents(record, names = ownNames(record)) {
  const rows = [];
  const lastKillAt = (t) => {
    for (let i = rows.length - 1; i >= 0; i--) {
      if (rows[i].kind === "kill" && rows[i].t <= t + 0.5) return rows[i];
    }
    return null;
  };
  const events = eventList(record).slice().sort((a, b) => num(a.EventTime) - num(b.EventTime));
  for (const e of events) {
    const t = num(e.EventTime);
    const name = e.EventName;
    if (name === "ChampionKill") {
      if (isOwn(names, e.KillerName)) rows.push({ t, kind: "kill", label: "Kill", detail: null });
      else if (isOwn(names, e.VictimName)) rows.push({ t, kind: "death", label: "Death", detail: null });
      else if (Array.isArray(e.Assisters) && e.Assisters.some((a) => isOwn(names, a))) {
        rows.push({ t, kind: "assist", label: "Assist", detail: null });
      }
    } else if (name === "Multikill" && isOwn(names, e.KillerName)) {
      const k = lastKillAt(t);
      const streak = label(MULTIKILL_LABELS, num(e.KillStreak));
      if (k && streak) k.detail = streak;
    } else if (name === "FirstBlood" && isOwn(names, e.Recipient)) {
      const k = lastKillAt(t);
      if (k && !k.detail) k.detail = "First blood";
    } else if (name === "DragonKill" || label(OBJECTIVE_LABELS, name)) {
      if (!involves(names, e)) continue;
      let what = name === "DragonKill" ? label(DRAGON_LABELS, e.DragonType) || "Dragon" : label(OBJECTIVE_LABELS, name);
      if (String(e.Stolen).toLowerCase() === "true") what += " (stolen)";
      rows.push({ t, kind: "objective", label: "Objective", detail: what });
    }
  }
  return rows;
}

function resultOf(team, player, live, events) {
  if (team && typeof team.isWinningTeam === "boolean") return team.isWinningTeam ? "win" : "loss";
  const s = (player && player.stats) || {};
  if (num(s.WIN) === 1) return "win";
  if (num(s.LOSE) === 1) return "loss";
  const end = events.find((e) => e.EventName === "GameEnd");
  const r = end && text(end.Result);
  if (r && /^win/i.test(r)) return "win";
  if (r && /^lose|^loss|^defeat/i.test(r)) return "loss";
  return null;
}

// Factual lines from the user's own end-of-game stats that no other block of
// the page shows. Observations only: no advice, no comparison with anyone.
export function lolFacts(stats) {
  const s = stats || {};
  const facts = [];
  const dead = num(s.TOTAL_TIME_SPENT_DEAD);
  if (dead != null && dead >= 0) {
    const m = Math.floor(dead / 60);
    facts.push("Spent " + m + ":" + String(Math.floor(dead % 60)).padStart(2, "0") + " dead");
  }
  const spree = count(s.LARGEST_KILLING_SPREE);
  if (spree != null && spree > 0) facts.push("Longest killing spree: " + spree);
  const placed = count(s.WARD_PLACED);
  const cleared = count(s.WARD_KILLED);
  const control = count(s.VISION_WARDS_BOUGHT_IN_GAME);
  const wardBits = [];
  if (placed != null) wardBits.push("placed " + placed + (placed === 1 ? " ward" : " wards"));
  if (cleared != null) wardBits.push("cleared " + cleared);
  if (control != null) wardBits.push("bought " + control + (control === 1 ? " control ward" : " control wards"));
  if (wardBits.length) {
    const line = wardBits.join(", ");
    facts.push(line[0].toUpperCase() + line.slice(1));
  }
  const cc = num(s.TOTAL_TIME_CROWD_CONTROL_DEALT);
  if (cc != null && cc > 0) facts.push(groupThousands(cc) + "s of crowd control dealt");
  const mitigated = num(s.TOTAL_DAMAGE_SELF_MITIGATED);
  if (mitigated != null && mitigated > 0) facts.push(groupThousands(mitigated) + " damage mitigated");
  const heal = num(s.TOTAL_HEAL);
  if (heal != null && heal > 0) facts.push(groupThousands(heal) + " health healed");
  return facts;
}

function runesOf(live, record) {
  const lcd = gepValue(record && record.live_client_data) || {};
  const ap = gepValue(lcd.active_player) || {};
  const fr = ap.fullRunes || (live && live.runes) || null;
  if (!fr) return null;
  const keystone = text(fr.keystone && fr.keystone.displayName);
  const primaryTree = text(fr.primaryRuneTree && fr.primaryRuneTree.displayName);
  const secondaryTree = text(fr.secondaryRuneTree && fr.secondaryRuneTree.displayName);
  const general = Array.isArray(fr.generalRunes) ? fr.generalRunes : [];
  // generalRunes is keystone, three primary, two secondary, in that order.
  const keyId = num(fr.keystone && fr.keystone.id);
  const rest = general.length && num(general[0] && general[0].id) === keyId ? general.slice(1) : general.slice();
  const names = (list) => list.map((r) => text(r && r.displayName)).filter(Boolean);
  const out = {
    keystone,
    primaryTree,
    primary: general.length >= 6 ? names(rest.slice(0, 3)) : [],
    secondaryTree,
    secondary: general.length >= 6 ? names(rest.slice(3, 5)) : [],
  };
  if (!out.keystone && !out.primaryTree && !out.secondaryTree) return null;
  return out;
}

function spellsOf(live) {
  const ss = live && live.summonerSpells;
  if (!ss) return [];
  return [ss.summonerSpellOne, ss.summonerSpellTwo].map((s) => text(s && s.displayName)).filter(Boolean);
}

// The whole review view model, or null when there is no recorded game.
export function lolReview(record) {
  if (!record || typeof record !== "object") return null;
  const names = ownNames(record);
  const eg = gepValue(record.end_game) || {};
  const { player, team } = ownEndGamePlayer(record, names);
  const live = ownLivePlayer(record, names);
  if (!player && !live) return null;
  const stats = (player && player.stats) || {};
  const scores = (live && live.scores) || {};
  const events = eventList(record);
  const pick = (...vals) => {
    for (const v of vals) {
      const n = num(v);
      if (n != null) return n;
    }
    return null;
  };
  let duration = num(eg.gameLength);
  if (duration == null) {
    const end = events.find((e) => e.EventName === "GameEnd");
    duration = end ? num(end.EventTime) : null;
  }
  const minions = num(stats.MINIONS_KILLED);
  const neutral = num(stats.NEUTRAL_MINIONS_KILLED);
  const cs = minions != null || neutral != null ? (minions || 0) + (neutral || 0) : pick(scores.creepScore);
  const gold = pick(stats.GOLD_EARNED);
  const build = finalBuild(record, player, live);
  const order = buildOrder(record, build, live);
  const ms = gepValue(record.match_state) || {};
  const recorded = text(record.recorded_at);
  return {
    result: resultOf(team, player, live, events),
    champion: text(live && live.championName) || text(player && player.championName),
    role: roleLabel(player && player.detectedTeamPosition) || roleLabel(live && live.position),
    queue: queueLabel(ms.queueId),
    recordedAt: recorded,
    durationS: duration,
    kills: pick(stats.CHAMPIONS_KILLED, scores.kills),
    deaths: pick(stats.NUM_DEATHS, scores.deaths),
    assists: pick(stats.ASSISTS, scores.assists),
    cs,
    csPerMin: perMinute(cs, duration, 1),
    gold,
    goldPerMin: perMinute(gold, duration, 0),
    damageDealt: pick(stats.TOTAL_DAMAGE_DEALT_TO_CHAMPIONS),
    damageTaken: pick(stats.TOTAL_DAMAGE_TAKEN),
    visionScore: pick(stats.VISION_SCORE, scores.wardScore),
    level: pick(player && player.level, stats.LEVEL, live && live.level),
    build,
    buildOrder: order,
    spells: spellsOf(live),
    runes: runesOf(live, record),
    levels: levelTimeline(record),
    events: ownEvents(record, names),
    facts: lolFacts(stats),
  };
}

// The chronological timeline: own moments plus item completions.
export function timelineRows(view) {
  if (!view) return [];
  const items = (view.buildOrder || []).map((b) => ({ t: b.t, kind: "item", label: "Item", detail: b.name }));
  return (view.events || []).concat(items).sort((a, b) => a.t - b.t);
}
