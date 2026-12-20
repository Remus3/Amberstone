// rc-gep/test/lol_model_true_audit.test.mjs
//
// s144 true-audit pass on rc-gep/renderer/lol_model.js (S144-T-2812..2815):
//   2812 own-row match is tag-aware: "Lantern#EUW" is another player than
//        the user "Lantern#AMB1" (end_game row and all_players row); "#TAG"
//        alone is no name.
//   2813 label lookups read own keys only: an event, dragon type, role or
//        multikill streak named after an Object.prototype key yields no label,
//        never a function.
//   2814 a malformed array-shaped field (players, items, snapshot items) is
//        skipped, never a TypeError out of lolReview.
//   2815 facts refuse negative or fractional counts and negative time dead.
// Run: node --test
//
// ASCII only.

import test from "node:test";
import assert from "node:assert/strict";

import { lolFacts, lolReview, ownEndGamePlayer, ownEvents, ownLivePlayer, ownNames, roleLabel } from "../renderer/lol_model.js";

const item = (itemID, displayName, slot) => ({ itemID, displayName, slot, consumable: false });

function baseRecord() {
  return {
    end_game: {
      gameLength: 1200,
      summonerName: "Lantern#AMB1",
      championId: 103,
      teams: [
        {
          isPlayerTeam: false,
          isWinningTeam: false,
          players: [{ summonerName: "Lantern#EUW", championId: 7, stats: { CHAMPIONS_KILLED: 1 } }],
        },
        {
          isPlayerTeam: true,
          isWinningTeam: true,
          players: [{ summonerName: "Lantern#AMB1", championId: 103, stats: { CHAMPIONS_KILLED: 9 } }],
        },
      ],
    },
    live_client_data: {
      active_player: { riotId: "Lantern#AMB1", riotIdGameName: "Lantern" },
      all_players: [
        { riotId: "Lantern#EUW", riotIdGameName: "Lantern", championName: "Annie", scores: { kills: 1 } },
        { riotId: "Lantern#AMB1", riotIdGameName: "Lantern", championName: "Ahri", scores: { kills: 9 } },
      ],
      events: { Events: [] },
    },
  };
}

// --- S144-T-2812 ----------------------------------------------------------

test("2812: a same-name player with another tag is never the user's end_game row", () => {
  const { player, team } = ownEndGamePlayer(baseRecord());
  assert.equal(player.championId, 103);
  assert.equal(team.isPlayerTeam, true);
  const v = lolReview(baseRecord());
  assert.equal(v.kills, 9);
  assert.equal(v.result, "win");
});

test("2812: a same-name player with another tag is never the user's live row", () => {
  assert.equal(ownLivePlayer(baseRecord()).championName, "Ahri");
  assert.equal(lolReview(baseRecord()).champion, "Ahri");
});

test("2812: with only the other-tag row present, there is no own row", () => {
  const rec = baseRecord();
  rec.end_game.teams[1].players = [];
  rec.end_game.championId = null;
  rec.live_client_data.all_players = [rec.live_client_data.all_players[0]];
  assert.equal(ownEndGamePlayer(rec).player, null);
  assert.equal(ownLivePlayer(rec), null);
  assert.equal(lolReview(rec), null);
});

test("2812: an untagged row still matches by game name; '#TAG' alone matches nothing", () => {
  const rec = baseRecord();
  rec.live_client_data.all_players = [{ summonerName: "Lantern", championName: "Ahri" }];
  assert.equal(ownLivePlayer(rec).championName, "Ahri");
  const rec2 = { live_client_data: { active_player: { riotId: "#AMB1" }, all_players: [{ riotId: "#XYZ", championName: "Zed" }] } };
  assert.equal(ownLivePlayer(rec2), null);
});

test("2812: events (bare killer names) still credit the user", () => {
  const rec = baseRecord();
  rec.live_client_data.events = { Events: [{ EventName: "ChampionKill", EventTime: 10, KillerName: "Lantern", VictimName: "X" }] };
  assert.deepEqual(ownEvents(rec).map((r) => r.kind), ["kill"]);
});

test("2812: an event naming a same-name player with another tag is not the user's", () => {
  const rec = baseRecord();
  rec.live_client_data.events = {
    Events: [
      { EventName: "ChampionKill", EventTime: 10, KillerName: "Lantern#EUW", VictimName: "X" },
      { EventName: "ChampionKill", EventTime: 20, KillerName: "Lantern#AMB1", VictimName: "X" },
    ],
  };
  assert.deepEqual(ownEvents(rec).map((r) => r.t), [20]);
});

test("2812: '#TAG' alone adds no empty name to the own-name set", () => {
  const names = ownNames({ live_client_data: { active_player: { riotId: "#AMB1", summonerName: "  " } } });
  assert.ok(!names.has(""));
  assert.deepEqual([...names], []);
});

// --- S144-T-2813 ----------------------------------------------------------

test("2813: prototype-named events and dragon types yield no function label", () => {
  const rec = baseRecord();
  rec.live_client_data.events = {
    Events: [
      { EventName: "toString", EventTime: 5, KillerName: "Lantern" },
      { EventName: "constructor", EventTime: 6, KillerName: "Lantern" },
      { EventName: "DragonKill", EventTime: 7, DragonType: "constructor", KillerName: "Lantern" },
      { EventName: "ChampionKill", EventTime: 8, KillerName: "Lantern" },
      { EventName: "Multikill", EventTime: 8, KillerName: "Lantern", KillStreak: "constructor" },
    ],
  };
  const rows = ownEvents(rec);
  for (const r of rows) assert.ok(r.detail === null || typeof r.detail === "string", JSON.stringify(r));
  assert.deepEqual(
    rows.map((r) => [r.kind, r.detail]),
    [
      ["objective", "Dragon"],
      ["kill", null],
    ],
  );
  assert.doesNotMatch(JSON.stringify(rows), /function|native code/);
});

test("2813: a prototype-named role is no role", () => {
  for (const bad of ["__proto__", "constructor", "toString", "hasOwnProperty"]) {
    assert.equal(roleLabel(bad), null, bad);
  }
});

// --- S144-T-2814 ----------------------------------------------------------

test("2814: non-array players, items and snapshot items degrade, never throw", () => {
  const rec = baseRecord();
  rec.end_game.teams[0].players = { 0: "x" };
  rec.end_game.teams[1].players.push("junk");
  rec.end_game.teams[1].players[0].items = "6655";
  rec.live_client_data.all_players[1].items = { itemID: 6655 };
  rec.snapshots = [
    { gameTime: 1, level: 1, items: { itemID: 6655 } },
    { gameTime: 2, level: 2, items: "abc" },
    { gameTime: 3, level: 3, items: [null, item(6655, "Luden's Echo", 0)] },
  ];
  const v = lolReview(rec);
  assert.ok(v);
  assert.equal(v.kills, 9);
  assert.deepEqual(v.build, []);
  assert.deepEqual(v.levels.map((l) => l.level), [2, 3]);
});

test("2814: non-array own-row items with a live list falls back to live slot order", () => {
  const rec = baseRecord();
  rec.end_game.teams[1].players[0].items = { 0: 6655 };
  rec.live_client_data.all_players[1].items = [item(3020, "Sorcerer's Shoes", 1), "junk", item(6655, "Luden's Echo", 0)];
  rec.snapshots = [{ gameTime: 600, items: [item(6655, "Luden's Echo", 0)] }];
  const v = lolReview(rec);
  assert.deepEqual(v.build.map((b) => b.name), ["Luden's Echo", "Sorcerer's Shoes"]);
  assert.deepEqual(v.buildOrder, [{ t: 600, name: "Luden's Echo" }]);
});

test("2814: a team list holding non-object teams is skipped", () => {
  const rec = baseRecord();
  rec.end_game.teams.unshift(null, "x", 3);
  assert.equal(ownEndGamePlayer(rec).player.championId, 103);
  rec.end_game.teams[4].players = "nope";
  assert.doesNotThrow(() => ownEndGamePlayer(rec));
});

// --- S144-T-2815 ----------------------------------------------------------

test("2815: negative or fractional counts and negative time dead are not facts", () => {
  assert.deepEqual(
    lolFacts({
      TOTAL_TIME_SPENT_DEAD: -71,
      LARGEST_KILLING_SPREE: 2.5,
      WARD_PLACED: -1,
      WARD_KILLED: 1.5,
      VISION_WARDS_BOUGHT_IN_GAME: -3,
      TOTAL_TIME_CROWD_CONTROL_DEALT: -5,
    }),
    [],
  );
  assert.deepEqual(lolFacts({ TOTAL_TIME_SPENT_DEAD: 71.6, WARD_PLACED: 0, WARD_KILLED: 2 }), [
    "Spent 1:11 dead",
    "Placed 0 wards, cleared 2",
  ]);
});
