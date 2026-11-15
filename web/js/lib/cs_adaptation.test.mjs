// web/js/lib/cs_adaptation.test.mjs
//
// RM-1211. handleChampSelect (web/js/panels/champ_select.js) used to call
// fetchAdaptation itself, but fetchAdaptation is module-local to main.js, so
// the bare call threw a ReferenceError once a champion was picked and cut
// main.js handleLcuEnvelope short. The request is now built here (pure, no
// DOM) and main.js handleLcuEnvelope makes the call. These tests pin the
// request contract: the old inline code's guards, every SR queue sent as
// the "sr" tag (the old map sent "sr_ranked", which fetchAdaptation remapped
// to aram), enemies resolved by name with unknown ids dropped. Run with
// `node --test`.

import test from "node:test";
import assert from "node:assert";

import { csAdaptationRequest } from "./cs_adaptation.js";

const CHAMPS = { ready: true, byId: { "1": "Annie", "22": "Ashe", "51": "Caitlyn", "99": "Lux" } };

function lcuOf(cs, phase = "ChampSelect") {
  return { phase, champ_select: cs };
}

test("a picked champion yields the request with resolved enemies", () => {
  const req = csAdaptationRequest(lcuOf({
    my_champion: 22, queue_id: 450,
    their_team: [{ championId: 1 }, { championId: 7777 }, null, { championId: 99 }],
  }), CHAMPS);
  assert.deepStrictEqual(req, { champion: "Ashe", modeTag: "aram", enemies: ["Annie", "Lux"] });
});

// Every tag must be one fetchAdaptation's own map knows (main.js:
// sr / aram / arena / brawl / tft / client). The old inline map sent
// "sr_ranked" for ranked SR, which that map does not know, so ranked SR
// asked for ARAM data.
const FETCH_ADAPTATION_TAGS = new Set(["sr", "aram", "arena", "brawl", "tft", "client"]);

test("queue ids map to dashboard mode tags fetchAdaptation understands", () => {
  const cases = {
    450: "aram", 920: "aram", 2400: "aram",
    1750: "arena", 1700: "arena", 1710: "arena",
    400: "sr", 420: "sr", 430: "sr", 440: "sr",
    830: "sr", 840: "sr", 850: "sr",
    12345: "aram", undefined: "aram",
  };
  for (const [qid, want] of Object.entries(cases)) {
    const q = qid === "undefined" ? undefined : Number(qid);
    const req = csAdaptationRequest(lcuOf({ my_champion: 51, queue_id: q }), CHAMPS);
    assert.strictEqual(req.modeTag, want, `queue ${qid}`);
    assert.ok(FETCH_ADAPTATION_TAGS.has(req.modeTag), `queue ${qid} tag ${req.modeTag}`);
    assert.deepStrictEqual(req.enemies, [], `queue ${qid} enemies`);
  }
});

test("no request outside champ select, before a pick, or before names resolve", () => {
  const cs = { my_champion: 22, queue_id: 420 };
  assert.strictEqual(csAdaptationRequest(null, CHAMPS), null);
  assert.strictEqual(csAdaptationRequest(lcuOf(cs, "Lobby"), CHAMPS), null);
  assert.strictEqual(csAdaptationRequest({ phase: "ChampSelect" }, CHAMPS), null);
  assert.strictEqual(csAdaptationRequest(lcuOf({ ...cs, my_champion: 0 }), CHAMPS), null);
  assert.strictEqual(csAdaptationRequest(lcuOf({ ...cs, my_champion: -1 }), CHAMPS), null);
  assert.strictEqual(csAdaptationRequest(lcuOf(cs), { ready: false, byId: CHAMPS.byId }), null);
  assert.strictEqual(csAdaptationRequest(lcuOf({ ...cs, my_champion: 4242 }), CHAMPS), null);
  assert.strictEqual(csAdaptationRequest(lcuOf(cs), null), null);
});

// ---- lane 8 true-audit s144t508 (S144-T findings F1-F5) -------------------
// F1: the map carried 13 of the queue ids core/queue_modes.py resolves to
// sr / aram / arena. A Swiftplay (480), Clash (700) or current bot (870 /
// 880 / 890 / 893) pick fell back to "aram" and asked for ARAM adaptation
// data and ARAM trending - the same class the s144q43 fix closed for ranked
// SR. Parity with the Python map is pinned by
// tests/test_cs_adaptation_queue_parity_true_audit_s144t508.py.
test("every live SR / ARAM queue the core map knows reaches its own tag", () => {
  const cases = {
    480: "sr", 490: "sr", 700: "sr", 710: "sr",
    870: "sr", 880: "sr", 890: "sr", 893: "sr",
    720: "aram", 2401: "aram", 2403: "aram", 2405: "aram", 2410: "aram", 2450: "aram",
  };
  for (const [qid, want] of Object.entries(cases)) {
    const req = csAdaptationRequest(lcuOf({ my_champion: 51, queue_id: Number(qid) }), CHAMPS);
    assert.strictEqual(req.modeTag, want, `queue ${qid}`);
  }
});

test("a queue id sent as its decimal string maps like the number; junk falls back", () => {
  const tag = (q) => csAdaptationRequest(lcuOf({ my_champion: 51, queue_id: q }), CHAMPS).modeTag;
  assert.strictEqual(tag("420"), "sr");
  assert.strictEqual(tag("1750"), "arena");
  assert.strictEqual(tag("420abc"), "aram");
  assert.strictEqual(tag(null), "aram");
  assert.strictEqual(tag({}), "aram");
});

// F2: their_team was mapped without a shape check, so any truthy non-array
// threw a TypeError out of main.js handleLcuEnvelope - the RM-1211 failure
// class (home chip, view resolve and lobby refresh all cut short).
test("a non-array their_team never throws and yields no enemies", () => {
  for (const bad of [{}, "Annie", 5, true, { length: 2, 0: { championId: 1 } }]) {
    let req;
    assert.doesNotThrow(() => {
      req = csAdaptationRequest(lcuOf({ my_champion: 22, queue_id: 450, their_team: bad }), CHAMPS);
    }, `their_team ${JSON.stringify(bad)}`);
    assert.deepStrictEqual(req, { champion: "Ashe", modeTag: "aram", enemies: [] });
  }
});

// F3: lookups read inherited properties, so an id or queue spelled
// "constructor" / "__proto__" / "toString" resolved to a function or to
// Object.prototype and was handed to fetchAdaptation / fetchTrending.
test("prototype keys never resolve as a champion, an enemy or a mode tag", () => {
  for (const key of ["constructor", "__proto__", "toString", "hasOwnProperty"]) {
    assert.strictEqual(
      csAdaptationRequest(lcuOf({ my_champion: key, queue_id: 450 }), CHAMPS), null, `my_champion ${key}`);
    const req = csAdaptationRequest(lcuOf({
      my_champion: 22, queue_id: key, their_team: [{ championId: key }, { championId: 1 }],
    }), CHAMPS);
    assert.strictEqual(req.modeTag, "aram", `queue ${key}`);
    assert.deepStrictEqual(req.enemies, ["Annie"], `enemy ${key}`);
  }
});

// F4: ids were coerced with String(), so an array [22] read as "22" and
// resolved. Only a positive integer or its plain decimal string is an id.
test("only a positive integer id or its decimal string resolves", () => {
  const pick = (id) => csAdaptationRequest(lcuOf({ my_champion: id, queue_id: 450 }), CHAMPS);
  assert.strictEqual(pick("22").champion, "Ashe");
  for (const bad of [[22], ["22"], true, 22.5, Infinity, NaN, " 22 ", "22.0", "0x16", "-22", "", {}]) {
    assert.strictEqual(pick(bad), null, `my_champion ${JSON.stringify(bad)} (${typeof bad})`);
  }
  const req = csAdaptationRequest(lcuOf({
    my_champion: 22, queue_id: 450,
    their_team: [{ championId: [1] }, { championId: true }, { championId: "99" }, { championId: 1.5 }],
  }), CHAMPS);
  assert.deepStrictEqual(req.enemies, ["Lux"]);
});

// F5: any truthy index value was taken as the name, so a numeric or object
// value reached fetchAdaptation's encodeURIComponent and its cache key.
test("a non-string or blank name in the champion index never resolves", () => {
  const champs = { ready: true, byId: { "22": 42, "1": "", "51": { name: "Caitlyn" }, "99": "Lux", "7": "  " } };
  for (const id of [22, 1, 51, 7]) {
    assert.strictEqual(csAdaptationRequest(lcuOf({ my_champion: id, queue_id: 450 }), champs), null, `id ${id}`);
  }
  const req = csAdaptationRequest(lcuOf({
    my_champion: 99, queue_id: 450,
    their_team: [{ championId: 22 }, { championId: 1 }, { championId: 51 }, { championId: 7 }, { championId: 99 }],
  }), champs);
  assert.deepStrictEqual(req, { champion: "Lux", modeTag: "aram", enemies: ["Lux"] });
});

// F6: the exported map was a plain mutable object shared by every importer.
test("the exported queue map is frozen and has no prototype", async () => {
  const { CS_ADAPT_MODE } = await import("./cs_adaptation.js");
  assert.ok(Object.isFrozen(CS_ADAPT_MODE));
  assert.strictEqual(Object.getPrototypeOf(CS_ADAPT_MODE), null);
});

// F4 (no-pick sentinel): 0 is the LCU "no pick yet" id. The guard must hold
// even when the index carries such a key, or it is untested by construction
// (an index without the key would return null either way).
test("a zero, negative or fractional id never resolves even if the index has that key", () => {
  const champs = { ready: true, byId: {
    "0": "Zero", "-1": "Neg", "22.5": "Half", "Infinity": "Inf", "NaN": "Nan", "22": "Ashe" } };
  for (const id of [0, -1, 22.5, Infinity, NaN]) {
    assert.strictEqual(csAdaptationRequest(lcuOf({ my_champion: id, queue_id: 450 }), champs), null, `id ${id}`);
  }
  const req = csAdaptationRequest(lcuOf({
    my_champion: 22, queue_id: 450, their_team: [0, -1, 22.5, Infinity].map((championId) => ({ championId })),
  }), champs);
  assert.deepStrictEqual(req.enemies, []);
});

// F3 (own properties): a name inherited through the index's prototype chain
// is not an index row.
test("a name inherited through the index prototype never resolves", () => {
  const byId = Object.create({ "22": "Ashe", "1": "Annie" });
  byId["99"] = "Lux";
  const champs = { ready: true, byId };
  assert.strictEqual(csAdaptationRequest(lcuOf({ my_champion: 22, queue_id: 450 }), champs), null);
  const req = csAdaptationRequest(lcuOf({
    my_champion: 99, queue_id: 450, their_team: [{ championId: 1 }, { championId: 99 }],
  }), champs);
  assert.deepStrictEqual(req.enemies, ["Lux"]);
});
