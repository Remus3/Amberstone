// rc-gep/test/features_true_audit.test.mjs
//
// First true-audit pass over rc-gep/src/features.js (S144-T-2787..2790).
// Each test names the weakness it pins. ASCII only.

import { test } from "node:test";
import assert from "node:assert/strict";
import { EventEmitter } from "node:events";

import {
  FEATURES,
  LOL_FEATURES,
  LOL_LAUNCHER_FEATURES,
  isTftGameId,
  isLolGameId,
  isLolLauncherGameId,
  lolFeaturesFor,
  assertFeaturesSafe,
  assertLolFeaturesSafe,
  assertLolRegistrationSafe,
} from "../src/features.js";
import { wireGep } from "../src/main.js";

const silentLogger = { info() {}, warn() {}, error() {} };

// S144-T-2787: the game-id predicates coerced with Number(), so an array
// [28164], a hex string "0x6E04", an exponent string "2.8164e4" or an object
// whose valueOf returns an id all matched, and a Symbol or a null-prototype
// object made the predicate THROW (inside an emitter handler).
const JUNK_IDS = (id) => [
  [id],
  [String(id)],
  "0x" + id.toString(16),
  String(id / 10000) + "e4",
  String(id) + ".0",
  { valueOf: () => id },
  { toString: () => String(id) },
  BigInt(id),
  id + 0.5,
  true,
  "",
  "   ",
  Symbol("x"),
  Object.create(null),
];

for (const [name, pred, id] of [
  ["isTftGameId", isTftGameId, 28164],
  ["isTftGameId (PBE)", isTftGameId, 28162],
  ["isLolGameId", isLolGameId, 5426],
  ["isLolLauncherGameId", isLolLauncherGameId, 10902],
]) {
  test(name + " matches only a real id: a number or a decimal string (S144-T-2787)", () => {
    assert.equal(pred(id), true);
    assert.equal(pred(String(id)), true);
    assert.equal(pred(" " + id + " "), true, "whitespace is tolerated, as gep_args idArg does");
    for (const junk of JUNK_IDS(id)) {
      let got;
      assert.doesNotThrow(() => {
        got = pred(junk);
      }, "predicate threw on " + typeof junk);
      assert.equal(got, false, "matched junk of type " + typeof junk);
    }
  });
}

test("lolFeaturesFor returns null for a junk id and never throws (S144-T-2787)", () => {
  assert.equal(lolFeaturesFor([5426]), null);
  assert.equal(lolFeaturesFor([10902]), null);
  assert.equal(lolFeaturesFor(Symbol("x")), null);
  assert.deepEqual([...lolFeaturesFor(5426)], [...LOL_FEATURES]);
});

test("wireGep does not enable a TFT game for an array or Symbol game id (S144-T-2787)", () => {
  const gep = new EventEmitter();
  const setCalls = [];
  wireGep({
    gep,
    forwarder: { send: () => Promise.resolve({}) },
    logger: silentLogger,
    setFeatures: (gameId) => (setCalls.push(gameId), Promise.resolve()),
  });
  let enabled = false;
  gep.emit("game-detected", { gameId: [28164], enable: () => (enabled = true) });
  assert.doesNotThrow(() => gep.emit("game-detected", { gameId: Symbol("x"), enable: () => (enabled = true) }));
  assert.equal(enabled, false);
  assert.equal(setCalls.length, 0);
});

// S144-T-2788: the features guards were exact-match blocklists over whatever
// had an includes(): a string "me" passed, null threw a bare TypeError, a
// nested ["roster"] or a "Roster" / " augments " spelling passed, and any
// feature not named in the blocklist passed.
for (const [name, guard, good, forbidden, unknown] of [
  ["assertFeaturesSafe", assertFeaturesSafe, ["me", "board"], ["roster", "augments"], "game_info"],
  ["assertLolFeaturesSafe", assertLolFeaturesSafe, ["live_client_data"], ["teams", "champ_select", "augments"], "damage"],
]) {
  test(name + " refuses a non-list, a non-string entry, a respelled or unknown feature (S144-T-2788)", () => {
    assert.doesNotThrow(() => guard(good));
    for (const bad of [null, undefined, "me", good[0], { includes: () => false }, 7]) {
      assert.throws(() => guard(bad), /^Error: rc-gep: /, "accepted " + JSON.stringify(bad));
    }
    for (const entry of [[forbidden[0]], "", "  ", 7, null]) {
      assert.throws(() => guard([...good, entry]), /rc-gep: /, "accepted entry " + JSON.stringify(entry));
    }
    for (const f of forbidden) {
      for (const spelled of [f, f.toUpperCase(), " " + f + " ", f[0].toUpperCase() + f.slice(1)]) {
        assert.throws(() => guard([...good, spelled]), new RegExp(f, "i"), "accepted " + spelled);
      }
    }
    assert.throws(() => guard([...good, unknown]), new RegExp(unknown));
  });
}

test("the module's own feature lists still pass their guards (S144-T-2788)", () => {
  assert.doesNotThrow(() => assertFeaturesSafe(FEATURES));
  assert.doesNotThrow(() => assertLolFeaturesSafe(LOL_FEATURES));
});

// S144-T-2789: assertLolRegistrationSafe turned a non-array into [] and then
// passed it on the in-game id, so (5426, "teams") or an object with its own
// includes() reached setRequiredFeatures; "END_GAME" / "Teams" passed on the
// in-game id; an empty in-game list passed; a Symbol game id threw a TypeError
// while the error message was being built.
test("assertLolRegistrationSafe fails closed on the in-game id (S144-T-2789)", () => {
  assert.doesNotThrow(() => assertLolRegistrationSafe(5426, ["live_client_data", "matchState"]));
  assert.doesNotThrow(() => assertLolRegistrationSafe("5426", ["matchState"]));
  assert.doesNotThrow(() => assertLolRegistrationSafe(10902, ["end_game"]));
  for (const bad of ["teams", "live_client_data", { includes: () => false }, 7, [["teams"]], [null], []]) {
    assert.throws(() => assertLolRegistrationSafe(5426, bad), /^Error: rc-gep: /, "accepted " + JSON.stringify(bad));
  }
  assert.throws(() => assertLolRegistrationSafe(5426, ["END_GAME"]), /launcher only/);
  assert.throws(() => assertLolRegistrationSafe(5426, [" end_game"]), /launcher only/);
  assert.throws(() => assertLolRegistrationSafe(5426, ["Teams"]), /teams/i);
  assert.throws(() => assertLolRegistrationSafe(5426, ["live_client_data", "damage"]), /damage/);
  assert.throws(() => assertLolRegistrationSafe(10902, "end_game"), /^Error: rc-gep: /);
  assert.throws(() => assertLolRegistrationSafe([5426], ["live_client_data"]), /not a League id/);
  assert.throws(() => assertLolRegistrationSafe(Symbol("x"), ["live_client_data"]), /^Error: rc-gep: .*not a League id/);
  assert.throws(() => assertLolRegistrationSafe(Object.create(null), ["live_client_data"]), /^Error: rc-gep: .*not a League id/);
});

test("the launcher registration is unchanged (S144-T-2789)", () => {
  assert.deepEqual([...LOL_LAUNCHER_FEATURES], ["end_game"]);
  assert.throws(() => assertLolRegistrationSafe(10902, []), /none/);
  assert.throws(() => assertLolRegistrationSafe(10902, undefined), /none/);
  assert.throws(() => assertLolRegistrationSafe(10902, ["champ_select"]), /end_game only, never champ_select/);
});

// S144-T-2790: wireGep took deps.features with no guard at all, while
// wireLolGep fails loud on an unsafe override at wiring time.
test("wireGep refuses an unsafe features override at wiring time (S144-T-2790)", () => {
  for (const bad of [["me", "roster"], ["me", "augments"], ["me", "Roster"], ["me", "game_info"], "me"]) {
    assert.throws(
      () => wireGep({ gep: new EventEmitter(), forwarder: { send: () => Promise.resolve({}) }, logger: silentLogger, features: bad }),
      /^Error: rc-gep: /,
      "accepted " + JSON.stringify(bad)
    );
  }
  assert.doesNotThrow(() =>
    wireGep({ gep: new EventEmitter(), forwarder: { send: () => Promise.resolve({}) }, logger: silentLogger, features: ["me", "board"] })
  );
});
