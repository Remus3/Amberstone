// web/js/lib/item_value.test.mjs
//
// R117 F1 - team item-value differential. Pure-logic tests for the economy
// lens that sums each player's on-board item gold-worth (allPlayers[].items x
// ITEM_COSTS) and diffs ally-team vs enemy-team. No DOM / fetch, so a plain
// object stands in for the liveclient. Run with `node --test`. ASCII only.

import test from "node:test";
import assert from "node:assert";

import { teamItemValueDiff, _resolveMyTeam, _playerItemValue } from "./item_value.js";

// Fake ITEM_COSTS mirroring web/js/lib/items_index.js ITEM_COSTS shape.
const COSTS = {
  ready: true,
  byId: { "3031": 3400, "3006": 1100, "1055": 1200, "3020": 1100, "3340": 0 },
};

function lc(activeName, players) {
  return { activePlayer: { summonerName: activeName }, allPlayers: players };
}

test("_playerItemValue sums known costs, ignores unknown + zero", () => {
  const pl = { items: [{ itemID: 3031 }, { itemID: 1055 }, { itemID: 999999 }, { itemID: 3340 }] };
  // 3400 + 1200 + (unknown 0) + (trinket 0) = 4600
  assert.strictEqual(_playerItemValue(pl, COSTS), 4600);
});

test("_playerItemValue honors the itemId alias + string ids", () => {
  const pl = { items: [{ itemId: "3006" }, { itemID: "3020" }] };
  assert.strictEqual(_playerItemValue(pl, COSTS), 2200);
});

test("_playerItemValue fail-soft on junk", () => {
  assert.strictEqual(_playerItemValue(null, COSTS), 0);
  assert.strictEqual(_playerItemValue({ items: null }, COSTS), 0);
  assert.strictEqual(_playerItemValue({ items: [{}] }, COSTS), 0);
});

test("_resolveMyTeam matches by summonerName / riotIdGameName / name#tag", () => {
  const players = [
    { summonerName: "Me", team: "ORDER" },
    { summonerName: "Foe", team: "CHAOS" },
  ];
  assert.strictEqual(_resolveMyTeam(lc("Me", players)), "ORDER");
  // riotIdGameName + name#tag form
  const p2 = [{ riotIdGameName: "Trist", team: "CHAOS" }, { riotIdGameName: "X", team: "ORDER" }];
  assert.strictEqual(_resolveMyTeam({ activePlayer: { riotIdGameName: "Trist#NA1" }, allPlayers: p2 }), "CHAOS");
});

test("_resolveMyTeam null when unresolvable", () => {
  assert.strictEqual(_resolveMyTeam(null), null);
  assert.strictEqual(_resolveMyTeam({ activePlayer: {}, allPlayers: [] }), null);
  assert.strictEqual(_resolveMyTeam(lc("Ghost", [{ summonerName: "Other", team: "ORDER" }])), null);
});

test("teamItemValueDiff = ally value minus enemy value", () => {
  const players = [
    { summonerName: "Me", team: "ORDER", items: [{ itemID: 3031 }] },      // ally 3400
    { summonerName: "Ally2", team: "ORDER", items: [{ itemID: 3006 }] },   // ally 1100
    { summonerName: "Foe1", team: "CHAOS", items: [{ itemID: 1055 }] },    // enemy 1200
    { summonerName: "Foe2", team: "CHAOS", items: [{ itemID: 3020 }] },    // enemy 1100
  ];
  // ally 4500 - enemy 2300 = +2200
  assert.strictEqual(teamItemValueDiff(lc("Me", players), COSTS), 2200);
});

test("teamItemValueDiff negative when behind", () => {
  const players = [
    { summonerName: "Me", team: "ORDER", items: [{ itemID: 3006 }] },   // ally 1100
    { summonerName: "Foe", team: "CHAOS", items: [{ itemID: 3031 }] },  // enemy 3400
  ];
  assert.strictEqual(teamItemValueDiff(lc("Me", players), COSTS), -2300);
});

test("teamItemValueDiff null (bar hides) on missing inputs", () => {
  const players = [{ summonerName: "Me", team: "ORDER", items: [] }];
  assert.strictEqual(teamItemValueDiff(null, COSTS), null);                       // no lc
  assert.strictEqual(teamItemValueDiff(lc("Me", players), null), null);           // no costs
  assert.strictEqual(teamItemValueDiff(lc("Me", players), { ready: false, byId: {} }), null); // costs not ready
  assert.strictEqual(teamItemValueDiff(lc("Me", []), COSTS), null);               // empty roster
  assert.strictEqual(teamItemValueDiff(lc("Ghost", players), COSTS), null);       // team unresolvable
});

// S144-T-1917 (true-audit): the resolver mirrors core.enemy_aware_stats
// active_player_team - an EXACT full Riot ID match wins first; a game name
// shared by players on BOTH teams (different tags) is ambiguous and reads
// null, never the first row found (that flipped the bar's sign).
test("_resolveMyTeam: exact Riot ID beats a shared game name on the other team", () => {
  const players = [
    { summonerName: "Alpha#EUW", riotId: "Alpha#EUW", riotIdGameName: "Alpha", team: "CHAOS" },
    { summonerName: "Alpha#NA1", riotId: "Alpha#NA1", riotIdGameName: "Alpha", team: "ORDER" },
  ];
  const lcx = { activePlayer: { summonerName: "Alpha#NA1", riotId: "Alpha#NA1", riotIdGameName: "Alpha" }, allPlayers: players };
  assert.strictEqual(_resolveMyTeam(lcx), "ORDER");
});

test("_resolveMyTeam: a game-name-only match on both teams is ambiguous (null)", () => {
  const players = [
    { riotIdGameName: "Alpha", team: "CHAOS" },
    { riotIdGameName: "Alpha", team: "ORDER" },
  ];
  assert.strictEqual(_resolveMyTeam({ activePlayer: { riotIdGameName: "Alpha#NA1" }, allPlayers: players }), null);
  // Both matches on ONE team still resolve.
  const same = [{ riotIdGameName: "Alpha", team: "ORDER" }, { riotIdGameName: "Alpha", team: "ORDER" }];
  assert.strictEqual(_resolveMyTeam({ activePlayer: { riotIdGameName: "Alpha#NA1" }, allPlayers: same }), "ORDER");
});

// S144-T-1918: junk shapes from a malformed :2999 envelope read null, never
// throw out of map_state.renderMinimap (a throw there skips renderZonePill).
test("_resolveMyTeam / teamItemValueDiff never throw on junk name or roster shapes", () => {
  const players = [{ summonerName: "Me", team: "ORDER", items: [] }];
  for (const name of [5, {}, ["Me"], true]) {
    const lcx = { activePlayer: { summonerName: name }, allPlayers: players };
    assert.strictEqual(_resolveMyTeam(lcx), null);
    assert.strictEqual(teamItemValueDiff(lcx, COSTS), null);
  }
  for (const roster of [{ a: 1 }, 7, "Me"]) {
    assert.strictEqual(_resolveMyTeam({ activePlayer: { summonerName: "Me" }, allPlayers: roster }), null);
  }
  assert.strictEqual(_resolveMyTeam({ activePlayer: "Me", allPlayers: players }), null);
  // A roster row whose name is not a string never matches.
  assert.strictEqual(_resolveMyTeam({ activePlayer: { summonerName: "5" }, allPlayers: [{ summonerName: 5, team: "ORDER" }] }), null);
});

// S144-T-1919: my team must be a non-empty string, and a row with no known
// team is neither ally nor enemy (it used to be summed as ENEMY value).
test("teamItemValueDiff: a row with a blank / missing / non-string team counts for neither side", () => {
  const players = [
    { summonerName: "Me", team: "ORDER", items: [{ itemID: 3006 }] },        // ally 1100
    { summonerName: "Foe", team: "CHAOS", items: [{ itemID: 1055 }] },       // enemy 1200
    { summonerName: "Ghost1", items: [{ itemID: 3031 }] },                   // no team
    { summonerName: "Ghost2", team: "", items: [{ itemID: 3031 }] },         // blank team
    { summonerName: "Ghost3", team: 7, items: [{ itemID: 3031 }] },          // junk team
  ];
  assert.strictEqual(teamItemValueDiff(lc("Me", players), COSTS), -100);
  assert.strictEqual(_resolveMyTeam(lc("Ghost3", players)), null);
  assert.strictEqual(_resolveMyTeam(lc("Ghost2", players)), null);
});

// S144-T-1920: a non-finite cost (JSON.parse("1e400") is Infinity) or an
// overflowing sum never reaches the bar - it painted "NaN" or a fabricated
// "+10,000" before.
test("teamItemValueDiff: non-finite costs or sums read null, never NaN / Infinity", () => {
  const players = [
    { summonerName: "Me", team: "ORDER", items: [{ itemID: 3031 }] },
    { summonerName: "Foe", team: "CHAOS", items: [{ itemID: 9999 }] },
  ];
  const inf = { ready: true, byId: { "3031": 3400, "9999": JSON.parse("1e400") } };
  assert.strictEqual(_playerItemValue(players[1], inf), 0);
  assert.strictEqual(teamItemValueDiff(lc("Me", players), inf), 3400);
  const nan = { ready: true, byId: { "3031": NaN } };
  assert.strictEqual(_playerItemValue(players[0], nan), 0);
  const huge = { ready: true, byId: { "3031": 1.7e308 } };
  const big = [
    { summonerName: "Me", team: "ORDER", items: [{ itemID: 3031 }, { itemID: 3031 }] },
    { summonerName: "Foe", team: "CHAOS", items: [] },
  ];
  assert.strictEqual(teamItemValueDiff(lc("Me", big), huge), null);
  const both = [
    { summonerName: "Me", team: "ORDER", items: [{ itemID: 3031 }, { itemID: 3031 }] },
    { summonerName: "Foe", team: "CHAOS", items: [{ itemID: 3031 }, { itemID: 3031 }] },
  ];
  assert.strictEqual(teamItemValueDiff(lc("Me", both), huge), null);
});
