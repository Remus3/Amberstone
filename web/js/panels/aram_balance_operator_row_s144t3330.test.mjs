// True-audit tests for the operator row in web/js/panels/aram_balance.js.
// They drive the real renderAramBalance over a minimal DOM stub.
//   node --test web/js/panels/aram_balance_operator_row_s144t3330.test.mjs
import { test } from "node:test";
import assert from "node:assert/strict";

class El {
  constructor() {
    this.children = []; this.className = ""; this.dataset = {}; this.style = {};
    this.text = ""; this.frag = false;
  }
  setAttribute() {}
  appendChild(c) { this.children.push(...(c.frag ? c.children : [c])); return c; }
  replaceChildren(...cs) { this.children = []; cs.forEach((c) => this.appendChild(c)); }
  set textContent(v) { this.text = String(v); }
  get textContent() { return this.text; }
}
const host = new El();
globalThis.document = {
  getElementById: (id) => (id === "aram-balance-panel" ? host : null),
  createElement: () => new El(),
  createDocumentFragment: () => Object.assign(new El(), { frag: true }),
};
const { __test, renderAramBalance } = await import("./aram_balance.js");

const CHAMPS = ["Aatrox", "Kaisa", "Yasuo", "Yone", "Zed"];
__test._AB.champions = Object.fromEntries(CHAMPS.map((c) => [c, { aramHealing: 1.1 }]));

function texts(cls, el = host, out = []) {
  if (el.className.split(" ").includes(cls)) out.push(el.textContent);
  el.children.forEach((c) => texts(cls, c, out));
  return out;
}
function rows(champion, activePlayer, allPlayers) {
  renderAramBalance({ champion }, { mode: "aram", liveclient: { activePlayer, allPlayers } });
  const names = texts("ab-name");
  return texts("ab-kind").map((k, i) => k + " " + names[i]);
}
// The lean roster row dashboard/_liveclient.py ships: summonerName holds the
// full Riot ID, riotIdGameName the bare name.
const row = (id, championName, team) => (
  { summonerName: id, riotIdGameName: id.split("#")[0], championName, team });
const active = (id) => ({ summonerName: id, riotIdGameName: id.split("#")[0] });

test("a game-name twin listed first never takes the operator's side", () => {
  assert.deepEqual(rows("Aatrox", active("Sam#BBB"), [
    row("Sam#AAA", "Yasuo", "CHAOS"), row("Foe#1", "Zed", "CHAOS"),
    row("Sam#BBB", "Aatrox", "ORDER"), row("Pal#1", "Kaisa", "ORDER"),
  ]), ["YOU Aatrox", "ENEMY Yasuo", "ENEMY Zed", "ALLY Kaisa"]);
});

test("the full id settles it from riotId alone, in any letter case", () => {
  const twin = { riotId: "Sam#AAA", riotIdGameName: "Sam", championName: "Yasuo", team: "CHAOS" };
  const own = { riotId: "Sam#BBB", riotIdGameName: "Sam", championName: "Aatrox", team: "ORDER" };
  for (const ap of [{ riotId: "sam#bbb" }, { summonerName: "Sam", riotId: "Sam#BBB" }]) {
    assert.deepEqual(rows("", ap, [twin, own]), ["YOU Aatrox", "ENEMY Yasuo"]);
  }
});

test("a lone row whose full id names somebody else is not the operator", () => {
  assert.deepEqual(rows("Aatrox", active("Sam#BBB"), [
    row("Sam#AAA", "Yasuo", "CHAOS"), row("Pal#1", "Kaisa", "ORDER"),
  ]), ["YOU Aatrox", "PLAYER Yasuo", "PLAYER Kaisa"]);
});

test("two bare twins on both teams claim no side", () => {
  assert.deepEqual(rows("Aatrox", { summonerName: "Sam" }, [
    { riotIdGameName: "Sam", championName: "Yasuo", team: "CHAOS" },
    { riotIdGameName: "Sam", championName: "Aatrox", team: "ORDER" },
  ]), ["YOU Aatrox", "PLAYER Yasuo"]);
});

test("two bare twins on one team keep the side and leave YOU to the coach", () => {
  assert.deepEqual(rows("Aatrox", { summonerName: "Sam" }, [
    { riotIdGameName: "Sam", championName: "Yasuo", team: "ORDER" },
    { riotIdGameName: "Sam", championName: "Aatrox", team: "ORDER" },
    row("Foe#1", "Zed", "CHAOS"),
  ]), ["YOU Aatrox", "ALLY Yasuo", "ENEMY Zed"]);
});

test("a full id still matches a roster that carries only bare names", () => {
  assert.deepEqual(rows("Aatrox", active("Sam#BBB"), [
    { riotIdGameName: "Sam", championName: "Aatrox", team: "ORDER" },
    { summonerName: "Foe", championName: "Zed", team: "CHAOS" },
  ]), ["YOU Aatrox", "ENEMY Zed"]);
});

test("the operator's own row reads YOU before the coach names a champion", () => {
  const all = [row("Pal#1", "Kaisa", "ORDER"), row("Sam#BBB", "Aatrox", "ORDER")];
  assert.deepEqual(rows("", active("Sam#BBB"), all), ["YOU Aatrox", "ALLY Kaisa"]);
});

test("a coach champion left from the last game never takes the YOU row", () => {
  const all = [row("Sam#BBB", "Aatrox", "ORDER"), row("Foe#1", "Zed", "CHAOS")];
  assert.deepEqual(rows("Yone", active("Sam#BBB"), all), ["YOU Aatrox", "ENEMY Zed"]);
  // ... not even when it is an enemy's champion this game.
  assert.deepEqual(rows("Zed", active("Sam#BBB"), all), ["YOU Aatrox", "ENEMY Zed"]);
});

test("an own row whose champion cannot be read leaves YOU to the coach", () => {
  assert.deepEqual(rows("Aatrox", active("Sam#BBB"), [
    row("Sam#BBB", "???", "ORDER"), row("Foe#1", "Zed", "CHAOS"),
  ]), ["YOU Aatrox", "ENEMY Zed"]);
});

test("a display name that does not resolve falls back to the raw name", () => {
  // A non-English client localizes championName; the raw key stays English.
  const foe = Object.assign(row("Foe#1", "\uCE74\uC774\uC0AC", "CHAOS"),
    { rawChampionName: "game_character_displayname_Kaisa" });
  assert.deepEqual(rows("Aatrox", active("Sam#BBB"), [row("Sam#BBB", "Aatrox", "ORDER"), foe]),
    ["YOU Aatrox", "ENEMY Kaisa"]);
});

test("junk identity never throws, and blank names never match each other", () => {
  const all = [null, 7, { summonerName: "", championName: "Yasuo", team: "CHAOS" },
    { summonerName: {}, riotId: 4, championName: "Zed", team: "ORDER" }];
  for (const ap of [null, "x", [], {}, { summonerName: "" }, { summonerName: 5 },
    { summonerName: "#" }, { riotId: "#TAG" }]) {
    assert.deepEqual(rows("Aatrox", ap, all), ["YOU Aatrox", "PLAYER Yasuo", "PLAYER Zed"]);
  }
});

test("a bare active name still matches a row that carries the full id", () => {
  assert.deepEqual(rows("", { summonerName: " Sam " }, [
    row("Foe#1", "Zed", "CHAOS"), row("Sam#BBB", "Aatrox", "ORDER"),
  ]), ["YOU Aatrox", "ENEMY Zed"]);
});

test("a row without a team claims no side and hides nobody else's", () => {
  assert.deepEqual(rows("Aatrox", { summonerName: "Sam" }, [
    { riotIdGameName: "Sam", championName: "Yasuo" },
    { riotIdGameName: "Sam", championName: "Aatrox", team: "ORDER" },
    row("Foe#1", "Zed", "CHAOS"),
  ]), ["YOU Aatrox", "PLAYER Yasuo", "ENEMY Zed"]);
});

test("a roster that is not a list leaves only the YOU row", () => {
  for (const all of [null, "x", 7, { 0: {} }]) {
    assert.deepEqual(rows("Aatrox", active("Sam#BBB"), all), ["YOU Aatrox"]);
  }
});
