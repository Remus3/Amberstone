// rc-gep/test/lol_review.test.mjs
//
// s185 C29: the League of Legends post-game review. A GEP-shaped record (the
// ow-electron League GEP payloads: matchState.queueId, launcher
// end_game.lol_end_game_stats, live_client_data active_player / all_players /
// events, plus the own-row snapshots) renders every field; a missing field is
// left out, never shown as blank, NaN or undefined; and the markup carries no
// forbidden element (win probability, lane-opponent comparison, scouting,
// rank lookups, champ-select or queue controls). Run: node --test
//
// ASCII only.

import test from "node:test";
import assert from "node:assert/strict";

import {
  buildOrder,
  finalBuild,
  groupThousands,
  levelTimeline,
  lolFacts,
  lolReview,
  num,
  ownEndGamePlayer,
  ownEvents,
  ownLivePlayer,
  perMinute,
  queueLabel,
  roleLabel,
  timelineRows,
} from "../renderer/lol_model.js";
import { NAV, PAGES, parseRoute, routeHref } from "../renderer/model.js";
import * as app from "../renderer/app.js";

// Other players' names: these must never reach the view model or the markup.
const OTHERS = ["RivalMid", "MateJungle", "EnemySupport"];

const item = (itemID, displayName, slot, consumable = false) => ({ itemID, displayName, slot, consumable, count: 1 });

function gepRecord() {
  return {
    source: "gep",
    recorded_at: "2026-12-06 22:41:10",
    match_state: { queueId: "420" },
    end_game: {
      gameLength: 1934,
      summonerName: "Lantern#AMB1",
      championId: 103,
      eloChange: 21,
      teams: [
        {
          isPlayerTeam: true,
          isWinningTeam: true,
          players: [
            {
              summonerName: "MateJungle",
              championId: 64,
              items: [3071, 0, 0, 0, 0, 0, 3340],
              detectedTeamPosition: "JUNGLE",
              stats: { CHAMPIONS_KILLED: 12, NUM_DEATHS: 1, GOLD_EARNED: 16000 },
            },
            {
              summonerName: "Lantern#AMB1",
              championId: 103,
              items: [6655, 3020, 4645, 3089, 3157, 0, 3364],
              spell1Id: 4,
              spell2Id: 14,
              level: 17,
              detectedTeamPosition: "MIDDLE",
              stats: {
                CHAMPIONS_KILLED: 9,
                NUM_DEATHS: 3,
                ASSISTS: 11,
                MINIONS_KILLED: 238,
                NEUTRAL_MINIONS_KILLED: 12,
                GOLD_EARNED: 14820,
                TOTAL_DAMAGE_DEALT_TO_CHAMPIONS: 31450,
                TOTAL_DAMAGE_TAKEN: 17280,
                VISION_SCORE: 27,
                WARD_PLACED: 11,
                WARD_KILLED: 4,
                VISION_WARDS_BOUGHT_IN_GAME: 3,
                TOTAL_TIME_SPENT_DEAD: 71,
                LARGEST_KILLING_SPREE: 5,
                TOTAL_TIME_CROWD_CONTROL_DEALT: 38,
                TOTAL_DAMAGE_SELF_MITIGATED: 9120,
                WIN: 1,
              },
            },
          ],
        },
        {
          isPlayerTeam: false,
          isWinningTeam: false,
          players: [{ summonerName: "RivalMid", championId: 7, detectedTeamPosition: "MIDDLE", stats: { CHAMPIONS_KILLED: 4 } }],
        },
      ],
    },
    live_client_data: {
      active_player: JSON.stringify({
        riotId: "Lantern#AMB1",
        riotIdGameName: "Lantern",
        summonerName: "Lantern#AMB1",
        fullRunes: {
          keystone: { displayName: "Electrocute", id: 8112 },
          primaryRuneTree: { displayName: "Domination", id: 8100 },
          secondaryRuneTree: { displayName: "Sorcery", id: 8200 },
          generalRunes: [
            { displayName: "Electrocute", id: 8112 },
            { displayName: "Taste of Blood", id: 8139 },
            { displayName: "Grisly Mementos", id: 8140 },
            { displayName: "Ultimate Hunter", id: 8106 },
            { displayName: "Manaflow Band", id: 8226 },
            { displayName: "Transcendence", id: 8210 },
          ],
          statRunes: [{ id: 5008, rawDescription: "perk_tooltip_StatModAdaptive" }],
        },
      }),
      all_players: [
        {
          riotId: "RivalMid#XX1",
          championName: "Annie",
          position: "MIDDLE",
          team: "CHAOS",
          items: [item(3089, "Rabadon's Deathcap", 0)],
          scores: { kills: 4, deaths: 9, assists: 2, creepScore: 201, wardScore: 12 },
        },
        {
          riotId: "Lantern#AMB1",
          riotIdGameName: "Lantern",
          championName: "Ahri",
          position: "MIDDLE",
          team: "ORDER",
          level: 17,
          items: [
            item(6655, "Luden's Echo", 0),
            item(3020, "Sorcerer's Shoes", 1),
            item(4645, "Shadowflame", 2),
            item(3089, "Rabadon's Deathcap", 3),
            item(3157, "Zhonya's Hourglass", 4),
            item(3364, "Oracle Lens", 6),
          ],
          summonerSpells: {
            summonerSpellOne: { displayName: "Flash" },
            summonerSpellTwo: { displayName: "Ignite" },
          },
          scores: { kills: 9, deaths: 3, assists: 11, creepScore: 250, wardScore: 27 },
        },
      ],
      events: JSON.stringify({
        Events: [
          { EventID: 0, EventName: "GameStart", EventTime: 0.04 },
          { EventID: 1, EventName: "ChampionKill", EventTime: 221.5, KillerName: "Lantern", VictimName: "RivalMid", Assisters: [] },
          { EventID: 2, EventName: "FirstBlood", EventTime: 221.5, Recipient: "Lantern" },
          { EventID: 3, EventName: "ChampionKill", EventTime: 402.0, KillerName: "RivalMid", VictimName: "Lantern", Assisters: ["EnemySupport"] },
          { EventID: 4, EventName: "ChampionKill", EventTime: 455.0, KillerName: "MateJungle", VictimName: "EnemySupport", Assisters: ["Lantern"] },
          { EventID: 5, EventName: "ChampionKill", EventTime: 470.0, KillerName: "MateJungle", VictimName: "RivalMid", Assisters: [] },
          { EventID: 6, EventName: "DragonKill", EventTime: 600.0, DragonType: "Fire", Stolen: "False", KillerName: "MateJungle", Assisters: ["Lantern"] },
          { EventID: 7, EventName: "ChampionKill", EventTime: 1020.0, KillerName: "Lantern", VictimName: "RivalMid", Assisters: [] },
          { EventID: 8, EventName: "ChampionKill", EventTime: 1024.0, KillerName: "Lantern", VictimName: "EnemySupport", Assisters: [] },
          { EventID: 9, EventName: "Multikill", EventTime: 1024.0, KillerName: "Lantern", KillStreak: 2 },
          { EventID: 10, EventName: "TurretKilled", EventTime: 1100.0, TurretKilled: "Turret_T2_C_05_A", KillerName: "Lantern", Assisters: [] },
          { EventID: 11, EventName: "BaronKill", EventTime: 1500.0, Stolen: "False", KillerName: "EnemySupport", Assisters: [] },
          { EventID: 12, EventName: "GameEnd", EventTime: 1934.0, Result: "Win" },
        ],
      }),
    },
    snapshots: [
      { gameTime: 0, level: 1, items: [item(1056, "Doran's Ring", 0), item(2003, "Health Potion", 1, true), item(3340, "Stealth Ward", 6)] },
      { gameTime: 112, level: 2, items: [item(1056, "Doran's Ring", 0), item(3340, "Stealth Ward", 6)] },
      { gameTime: 455, level: 6, items: [item(1056, "Doran's Ring", 0), item(3802, "Lost Chapter", 1), item(3340, "Stealth Ward", 6)] },
      { gameTime: 620, level: 8, items: [item(1056, "Doran's Ring", 0), item(6655, "Luden's Echo", 1), item(3340, "Stealth Ward", 6)] },
      { gameTime: 760, level: 9, items: [item(6655, "Luden's Echo", 0), item(3020, "Sorcerer's Shoes", 1), item(3340, "Stealth Ward", 6)] },
      { gameTime: 1210, level: 13, items: [item(6655, "Luden's Echo", 0), item(3020, "Sorcerer's Shoes", 1), item(4645, "Shadowflame", 2), item(3364, "Oracle Lens", 6)] },
      { gameTime: 1075, level: 12, items: [item(6655, "Luden's Echo", 0), item(3020, "Sorcerer's Shoes", 1), item(4645, "Shadowflame", 2), item(3340, "Stealth Ward", 6)] },
      { gameTime: 1410, level: 15, items: [item(6655, "Luden's Echo", 0), item(3020, "Sorcerer's Shoes", 1), item(4645, "Shadowflame", 2), item(3089, "Rabadon's Deathcap", 3), item(3364, "Oracle Lens", 6)] },
      { gameTime: 1690, level: 17, items: [item(6655, "Luden's Echo", 0), item(3020, "Sorcerer's Shoes", 1), item(4645, "Shadowflame", 2), item(3089, "Rabadon's Deathcap", 3), item(3157, "Zhonya's Hourglass", 4), item(3364, "Oracle Lens", 6)] },
    ],
  };
}

// Strip tags so text checks read what a user sees.
const visible = (html) =>
  html
    .replace(/<[^>]+>/g, " ")
    .replace(/&#39;/g, "'")
    .replace(/&quot;/g, '"')
    .replace(/&lt;/g, "<")
    .replace(/&gt;/g, ">")
    .replace(/&amp;/g, "&")
    .replace(/\s+/g, " ");

// --------------------------------------------------------------------------
// Model
// --------------------------------------------------------------------------

test("lolReview picks the user's own row from a full GEP record", () => {
  const rec = gepRecord();
  const { player, team } = ownEndGamePlayer(rec);
  assert.equal(player.championId, 103);
  assert.equal(team.isPlayerTeam, true);
  assert.equal(ownLivePlayer(rec).championName, "Ahri");
  const v = lolReview(rec);
  assert.equal(v.result, "win");
  assert.equal(v.champion, "Ahri");
  assert.equal(v.role, "Mid");
  assert.equal(v.queue, "Ranked Solo/Duo");
  assert.equal(v.durationS, 1934);
  assert.deepEqual([v.kills, v.deaths, v.assists], [9, 3, 11]);
  assert.equal(v.cs, 250);
  assert.equal(v.csPerMin, 7.8);
  assert.equal(v.gold, 14820);
  assert.equal(v.goldPerMin, 460);
  assert.equal(v.damageDealt, 31450);
  assert.equal(v.damageTaken, 17280);
  assert.equal(v.visionScore, 27);
  assert.deepEqual(v.spells, ["Flash", "Ignite"]);
  assert.deepEqual(v.runes, {
    keystone: "Electrocute",
    primaryTree: "Domination",
    primary: ["Taste of Blood", "Grisly Mementos", "Ultimate Hunter"],
    secondaryTree: "Sorcery",
    secondary: ["Manaflow Band", "Transcendence"],
  });
  // The view model carries no other player's data and no rank field.
  const text = JSON.stringify(v);
  for (const other of OTHERS) assert.ok(!text.includes(other), other);
  assert.doesNotMatch(text, /Annie|elo|league_points|tier|division/i);
});

test("final build keeps slot order and marks the trinket; build order is first-held time", () => {
  const rec = gepRecord();
  const v = lolReview(rec);
  assert.deepEqual(
    v.build.map((b) => b.name),
    ["Luden's Echo", "Sorcerer's Shoes", "Shadowflame", "Rabadon's Deathcap", "Zhonya's Hourglass", "Oracle Lens"],
  );
  assert.deepEqual(v.build.filter((b) => b.trinket).map((b) => b.name), ["Oracle Lens"]);
  // Snapshots arrive out of order in the fixture; the order is by game time.
  assert.deepEqual(v.buildOrder, [
    { t: 620, name: "Luden's Echo" },
    { t: 760, name: "Sorcerer's Shoes" },
    { t: 1075, name: "Shadowflame" },
    { t: 1410, name: "Rabadon's Deathcap" },
    { t: 1690, name: "Zhonya's Hourglass" },
  ]);
  // A component that left the inventory (Lost Chapter) is not a build entry.
  assert.ok(!v.buildOrder.some((b) => b.name === "Lost Chapter"));
  // An item never seen in a snapshot carries no invented time.
  const build = finalBuild(rec, { items: [6655, 9999] }, null);
  assert.deepEqual(build.map((b) => b.name), ["Luden's Echo"]);
  assert.deepEqual(buildOrder({ snapshots: [] }, build, null), []);
});

test("level timeline lists each level up once, in game-time order", () => {
  const levels = levelTimeline(gepRecord());
  assert.deepEqual(levels.map((l) => l.level), [2, 6, 8, 9, 12, 13, 15, 17]);
  assert.deepEqual(levels.map((l) => l.t), [112, 455, 620, 760, 1075, 1210, 1410, 1690]);
  assert.deepEqual(levelTimeline({}), []);
});

test("own events: kills, deaths, assists and objectives, never other players' moments", () => {
  const rows = ownEvents(gepRecord());
  assert.deepEqual(
    rows.map((r) => [r.t, r.kind, r.detail]),
    [
      [221.5, "kill", "First blood"],
      [402, "death", null],
      [455, "assist", null],
      [600, "objective", "Infernal dragon"],
      [1020, "kill", null],
      [1024, "kill", "Double kill"],
      [1100, "objective", "Turret"],
    ],
  );
  // The teammate's solo kill at 470 and the enemy Baron at 1500 are not ours.
  assert.ok(!rows.some((r) => r.t === 470 || r.t === 1500));
  const text = JSON.stringify(rows);
  for (const other of OTHERS) assert.ok(!text.includes(other), other);
  const tl = timelineRows(lolReview(gepRecord()));
  for (let i = 1; i < tl.length; i++) assert.ok(tl[i - 1].t <= tl[i].t);
  assert.equal(tl.filter((r) => r.kind === "item").length, 5);
});

test("facts are factual lines from the user's own end-game stats", () => {
  const facts = lolFacts(gepRecord().end_game.teams[0].players[1].stats);
  assert.deepEqual(facts, [
    "Spent 1:11 dead",
    "Longest killing spree: 5",
    "Placed 11 wards, cleared 4, bought 3 control wards",
    "38s of crowd control dealt",
    "9,120 damage mitigated",
  ]);
  assert.deepEqual(lolFacts({}), []);
  for (const f of facts) assert.doesNotMatch(f, /should|try|better|worse|than|win ?rate|%/i);
});

test("helpers: numbers, rates, queue and role labels", () => {
  assert.equal(num("12"), 12);
  assert.equal(num(""), null);
  assert.equal(num("x"), null);
  assert.equal(num(Number.NaN), null);
  assert.equal(num(true), null);
  assert.equal(groupThousands(1234567), "1,234,567");
  assert.equal(groupThousands(null), null);
  assert.equal(perMinute(250, 1934), 7.8);
  assert.equal(perMinute(250, 0), null);
  assert.equal(perMinute(null, 1934), null);
  assert.equal(queueLabel("420"), "Ranked Solo/Duo");
  assert.equal(queueLabel(2400), "ARAM Mayhem");
  assert.equal(queueLabel(99999), null);
  assert.equal(queueLabel(undefined), null);
  assert.equal(roleLabel("UTILITY"), "Support");
  assert.equal(roleLabel(""), null);
  assert.equal(roleLabel("NONE"), null);
});

test("result falls back from team flag to WIN / LOSE stat to the GameEnd event", () => {
  const rec = gepRecord();
  delete rec.end_game.teams[0].isWinningTeam;
  assert.equal(lolReview(rec).result, "win");
  delete rec.end_game.teams[0].players[1].stats.WIN;
  rec.end_game.teams[0].players[1].stats.LOSE = 1;
  assert.equal(lolReview(rec).result, "loss");
  delete rec.end_game.teams[0].players[1].stats.LOSE;
  assert.equal(lolReview(rec).result, "win"); // GameEnd Result "Win"
  rec.live_client_data.events = { Events: [] };
  assert.equal(lolReview(rec).result, null);
});

test("no record, or a record with no own row, is no review", () => {
  assert.equal(lolReview(null), null);
  assert.equal(lolReview(undefined), null);
  assert.equal(lolReview({ end_game: { teams: [{ players: [{ summonerName: "RivalMid" }] }] } }), null);
});

// --------------------------------------------------------------------------
// Page markup
// --------------------------------------------------------------------------

test("the League review is a routed nav page next to the TFT review", () => {
  assert.ok(PAGES.includes("league-review"));
  assert.equal(PAGES.indexOf("league-review"), PAGES.indexOf("review") + 1);
  assert.equal(parseRoute("#/league-review").page, "league-review");
  assert.equal(routeHref("league-review"), "#/league-review");
  const nav = NAV.find((n) => n.page === "league-review");
  assert.equal(nav.label, "League review");
  assert.equal(NAV.find((n) => n.page === "review").label, "TFT review");
  const shell = app.shellHtml();
  assert.ok(shell.includes('href="#/league-review"'));
});

test("the page renders every field from the GEP-shaped record", () => {
  const html = app.renderLolReview(gepRecord());
  const seen = visible(html);
  for (const want of [
    "League post-game review",
    "Victory",
    "Ahri",
    "Mid",
    "Ranked Solo/Duo",
    "Dec 6, 2026 22:41",
    "32:14",
    "9 / 3 / 11",
    "250",
    "7.8 / min",
    "14,820",
    "460 / min",
    "31,450",
    "Champion damage",
    "17,280",
    "27",
    "Luden's Echo",
    "Zhonya's Hourglass",
    "Oracle Lens",
    "Trinket",
    "Flash",
    "Ignite",
    "Electrocute",
    "Domination",
    "Taste of Blood",
    "Sorcery",
    "Transcendence",
    "First blood",
    "Double kill",
    "Infernal dragon",
    "Turret",
    "Death",
    "Assist",
    "10:20",
    "28:10",
    "Spent 1:11 dead",
  ]) {
    assert.ok(seen.includes(want), "missing: " + want);
  }
  // Level timeline: one entry per level up (8 in the fixture).
  assert.equal((html.match(/class="lvl-chip"/g) || []).length, 8);
  // Timeline rows: 7 own moments + 5 item completions.
  assert.equal((html.match(/class="tl-row /g) || []).length, 12);
  // The final level is shown by the level timeline, so it is not restated.
  assert.ok(!/<dt>Level<\/dt>/.test(html));
});

test("missing fields are omitted, never blank, NaN or undefined", () => {
  const rec = gepRecord();
  const me = rec.end_game.teams[0].players[1];
  me.stats = { CHAMPIONS_KILLED: 2 };
  delete me.detectedTeamPosition;
  delete rec.end_game.gameLength;
  delete rec.match_state;
  delete rec.recorded_at;
  delete rec.snapshots;
  rec.live_client_data.events = "not json";
  rec.live_client_data.active_player = { riotId: "Lantern#AMB1" };
  rec.live_client_data.all_players = [{ riotId: "Lantern#AMB1", scores: { kills: 2 } }];
  rec.end_game.teams[0].players[1].items = [0, 0, 0, 0, 0, 0, 0];
  delete rec.end_game.teams[0].isWinningTeam;
  const html = app.renderLolReview(rec);
  assert.doesNotMatch(html, /NaN|undefined|null|Infinity|\[object/);
  assert.doesNotMatch(html, /<dd>\s*<\/dd>|<dd>-<\/dd>/);
  const seen = visible(html);
  for (const gone of ["32:14", "Duration", "CS", "Gold", "Vision", "Damage", "Victory", "Defeat", "Ranked", "Mid", "Runes", "Spells", "Final build", "Timeline", "At a glance", "/ min"]) {
    assert.ok(!seen.includes(gone), "should be omitted: " + gone);
  }
  // KDA renders only when all three parts are known.
  assert.ok(!seen.includes("KDA"));
  // The final level shows as a stat when there is no level timeline.
  assert.ok(/<dt>Level<\/dt><dd>17<\/dd>/.test(html));
});

test("no recorded game renders a plain empty state", () => {
  for (const rec of [null, undefined, {}]) {
    const html = app.renderLolReview(rec);
    assert.ok(visible(html).includes("League post-game review"));
    assert.ok(visible(html).includes("No League game recorded yet"));
    assert.doesNotMatch(html, /NaN|undefined|null/);
  }
});

// Forbidden in the public app (docs/AMBERSTONE_PUBLIC_APP.md section 2, 2a
// RULING C / D): win probability, lane-opponent comparison, scouting or rank
// lookups of others, live coaching, "Your lobbies", champ-select or queue
// controls. Checked on the visible text AND the raw markup.
const FORBIDDEN_TEXT = [
  /win ?(prob|chance|%|rate)/i,
  /probability/i,
  /\bopponent\b/i,
  /lane (opponent|matchup|comparison)/i,
  /\bvs\.?\b|\bversus\b|matchup/i,
  /scout/i,
  /your lobbies|\blobby\b/i,
  /champ(ion)? ?select/i,
  /\b(accept|decline|dodge|find match|join queue|enter queue)\b/i,
  /\b(Iron|Bronze|Silver|Platinum|Emerald|Diamond|Master|Grandmaster|Challenger)\b/,
  /\bLP\b|league points|elo/i,
  /augment/i,
  /\b(should|must|try to|next time)\b/i,
];

test("the forbidden-element guard catches what it is for (positive control)", () => {
  for (const bad of ["Win probability 62%", "You vs RivalMid", "Lane opponent: 4 kills", "Scouting report", "Champ select", "Accept", "Diamond II 40 LP"]) {
    assert.ok(FORBIDDEN_TEXT.some((re) => re.test(bad)), bad);
  }
});

test("the League review markup has no forbidden element", () => {
  const pages = [app.renderLolReview(gepRecord()), app.renderLolReview(null)];
  for (const html of pages) {
    const seen = visible(html);
    for (const re of FORBIDDEN_TEXT) assert.doesNotMatch(seen, re, String(re));
    // No interactive control at all: the page is a read-only review.
    assert.doesNotMatch(html, /<(button|input|select|form|textarea)\b/i);
    assert.doesNotMatch(html, /data-action=|on[a-z]+=/i);
    // No other player's name, even ones present in the GEP record.
    for (const other of OTHERS) assert.ok(!html.includes(other), other);
    assert.doesNotMatch(html, /Annie|ORDER|CHAOS/);
  }
});
