"use strict";
// FLEET-KIT v6 governor strip (MAIN order 2026-10-04 2237, section 4b): ONE
// machine strip from the shared slot root's 0..2.lock and its sibling queue
// directory. Mirrors fleet_lanes.py _slot_stale / _ticket_live. Read-only;
// fixtures are invented.

const test = require("node:test");
const assert = require("node:assert/strict");

const G = require("../src/governor.js");

const NOW = 1700000000;
const LIVE = 7676;
const LIVE2 = 7677;
const DEAD = 4242;
const alive = (pid) => pid === LIVE || pid === LIVE2;
const noStart = () => null;

const ROSTER = [
  { code: "RC", root: "C:\\fake-a" },
  { code: "CS", root: "C:\\fake-b" },
];

function slot(over) {
  return { text: JSON.stringify(Object.assign({ pid: LIVE, repo: "RC", run_id: "r", cycle: 0, ts: NOW - 60 }, over || {})), mtimeS: NOW - 60 };
}

const FREE_SLOT = { text: null, mtimeS: null };

test("the slot root mirrors fleet_lanes.governor_root and the queue is its sibling", () => {
  assert.equal(G.GOVERNOR_WIDTH, 3);
  assert.deepEqual(G.SLOT_NAMES, ["0.lock", "1.lock", "2.lock"]);
  const root = G.governorRoot({ ProgramData: "C:\\fake-pd" });
  assert.match(root, /fake-pd[\\/]lw-loop[\\/]slots$/);
  assert.match(G.queueRoot(root), /fake-pd[\\/]lw-loop[\\/]queue$/);
  assert.equal(G.governorRoot({ PROGRAMDATA: "C:\\fake-pd2" }).indexOf("fake-pd2") !== -1, true);
  assert.equal(G.governorRoot({}), null, "no ProgramData -> no strip, never a guessed path");
});

test("slotState: absent FREE, live pid RUNNING, dead pid RECLAIMABLE", () => {
  const o = { now: NOW, pidAlive: alive, procStarted: noStart };
  assert.equal(G.slotState(Object.assign({}, FREE_SLOT, o)), "FREE");
  assert.equal(G.slotState(Object.assign({}, slot(), o)), "RUNNING");
  assert.equal(G.slotState(Object.assign({}, slot({ pid: DEAD }), o)), "RECLAIMABLE");
});

test("slotState: a live executor child keeps the slot (mark_child)", () => {
  const s = slot({ pid: DEAD, child_pid: LIVE, child_started: 5 });
  assert.equal(G.slotState(Object.assign({}, s, { now: NOW, pidAlive: alive, procStarted: noStart })), "RUNNING");
});

test("slotState: a reused pid (start time differs) is RECLAIMABLE", () => {
  const s = slot({ pid_started: 100 });
  assert.equal(G.slotState(Object.assign({}, s, { now: NOW, pidAlive: alive, procStarted: () => 900 })), "RECLAIMABLE");
});

test("slotState: past the hard ceiling (2x stale_after) even a live pid is RECLAIMABLE", () => {
  const s = slot({ ts: NOW - 2 * G.DEFAULT_STALE_AFTER_S - 1 });
  assert.equal(G.slotState(Object.assign({}, s, { now: NOW, pidAlive: alive, procStarted: noStart })), "RECLAIMABLE");
});

test("slotState: an empty / half-written slot is judged by its mtime against stale_after", () => {
  const o = { now: NOW, pidAlive: alive, procStarted: noStart };
  assert.equal(G.slotState(Object.assign({ text: "", mtimeS: NOW - 5 }, o)), "RUNNING");
  assert.equal(G.slotState(Object.assign({ text: "", mtimeS: NOW - G.DEFAULT_STALE_AFTER_S - 1 }, o)), "RECLAIMABLE");
  assert.equal(G.slotState(Object.assign({ text: "{x", mtimeS: null }, o)), "RECLAIMABLE");
});

test("ticketLive: heartbeat within 120 s and a live, non-stranger pid", () => {
  const o = { now: NOW, pidAlive: alive, procStarted: noStart };
  const t = (over, mt) => Object.assign({ text: JSON.stringify(Object.assign({ pid: LIVE, repo: "CS", ts: NOW - 300 }, over || {})), mtimeS: mt }, o);
  assert.equal(G.ticketLive(t({}, NOW - 10)), true);
  assert.equal(G.ticketLive(t({}, NOW - 121)), false, "stopped polling");
  assert.equal(G.ticketLive(t({ pid: DEAD }, NOW - 10)), false, "dead waiter");
  assert.equal(G.ticketLive(Object.assign({ text: "", mtimeS: NOW - 5 }, o)), true, "just filed");
  assert.equal(G.ticketLive(Object.assign({ text: "", mtimeS: NOW - 31 }, o)), false);
  assert.equal(G.ticketLive(Object.assign({ text: "{}", mtimeS: null }, o)), false);
});

test("repoLabel: a code passes, a ROOT PATH maps to its roster code, anything else is ?", () => {
  // RC's loop_controller passes repo=str(ROOT) - a path. It must never render.
  assert.equal(G.repoLabel("RC", ROSTER), "RC");
  assert.equal(G.repoLabel("cs", ROSTER), "CS");
  assert.equal(G.repoLabel("C:\\fake-b", ROSTER), "CS");
  assert.equal(G.repoLabel("c:/FAKE-A/", ROSTER), "RC");
  assert.equal(G.repoLabel("C:\\Some Unknown Sibling", ROSTER), "?");
  assert.equal(G.repoLabel("", ROSTER), "?");
  assert.equal(G.repoLabel(null, ROSTER), "?");
});

test("governorFor + governorLine: held count, holders in slot order, queue depth", () => {
  const g = G.governorFor({
    slots: [slot({ repo: "C:\\fake-a" }), FREE_SLOT, slot({ pid: LIVE2, repo: "CS" })],
    tickets: [
      { text: JSON.stringify({ pid: LIVE, repo: "RC", ts: NOW - 5 }), mtimeS: NOW - 2 },
      { text: JSON.stringify({ pid: DEAD, repo: "RC", ts: NOW - 5 }), mtimeS: NOW - 2 },
    ],
    roster: ROSTER,
    now: NOW,
    pidAlive: alive,
    procStarted: noStart,
  });
  assert.deepEqual(g, { width: 3, held: 2, stale: 0, repos: ["RC", "CS"], queue: 1 });
  assert.deepEqual(G.governorLine(g), { text: "Governor 2/3 - RC, CS - queue 1", alarm: false });
});

test("governorLine: idle machine, and a stale slot is said and alarmed", () => {
  assert.deepEqual(G.governorLine({ width: 3, held: 0, stale: 0, repos: [], queue: 0 }),
    { text: "Governor 0/3 - queue 0", alarm: false });
  assert.deepEqual(G.governorLine({ width: 3, held: 1, stale: 1, repos: ["EW"], queue: 0 }),
    { text: "Governor 1/3 - EW - queue 0 - 1 stale", alarm: true });
  assert.equal(G.governorLine(null), null);
});

test("governorFor is total over junk", () => {
  const g = G.governorFor({});
  assert.deepEqual(g, { width: 3, held: 0, stale: 0, repos: [], queue: 0 });
});

// --- true-audit s144 cycle 335 (S144-T-973..978) ----------------------------
// Each finding below has at least one assertion that was RED against the
// pre-audit governor.js. Fixtures are invented; no machine path, host or
// sibling name.

const path = require("path");

test("S144-T-973: configPath mirrors fleet_lanes.config_path (env names a file, named empty = defaults, else ~/.fleet/lanes.json)", () => {
  assert.equal(G.configPath({}, "C:\\fake-home"), path.join("C:\\fake-home", ".fleet", "lanes.json"));
  assert.equal(G.configPath({ FLEET_LANES_CONFIG: " \"C:\\fake\\cfg.json\" " }, "C:\\fake-home"), "C:\\fake\\cfg.json");
  assert.equal(G.configPath({ FLEET_LANES_CONFIG: "" }, "C:\\fake-home"), null);
  assert.equal(G.configPath({ FLEET_LANES_CONFIG: "  " }, "C:\\fake-home"), null);
  assert.equal(G.configPath({}, ""), null);
  assert.equal(G.configPath({}, null), null);
  assert.equal(G.configPath(null, "C:\\fake-home"), path.join("C:\\fake-home", ".fleet", "lanes.json"));
});

test("S144-T-973: governorWidth mirrors load_config's governor_width (int 1..32, else the default 3)", () => {
  assert.equal(G.governorWidth("{\"governor_width\": 7, \"lane_cap_max\": 7}"), 7);
  assert.equal(G.governorWidth("{\"governor_width\": 1}"), 1);
  assert.equal(G.governorWidth("{\"governor_width\": 32}"), 32);
  for (const bad of ["0", "33", "-1", "true", "\"7\"", "7.5", "null", "[7]", "1e999"]) {
    assert.equal(G.governorWidth("{\"governor_width\": " + bad + "}"), 3, bad);
  }
  assert.equal(G.governorWidth("{\"lane_cap_max\": 7}"), 3);
  assert.equal(G.governorWidth("[1, 2]"), 3);
  assert.equal(G.governorWidth("not json"), 3);
  assert.equal(G.governorWidth(""), 3);
  assert.equal(G.governorWidth(null), 3);
  // The kit decodes the file as ASCII: any non-ASCII byte (a BOM included) is "not a JSON object".
  assert.equal(G.governorWidth("\uFEFF{\"governor_width\": 7}"), 3);
  assert.equal(G.governorWidth("{\"governor_width\": 7, \"note\": \"\u00e9\"}"), 3);
});

test("S144-T-973: slotNames(width) names 0..width-1, and a junk width is the default 3", () => {
  assert.deepEqual(G.slotNames(7), ["0.lock", "1.lock", "2.lock", "3.lock", "4.lock", "5.lock", "6.lock"]);
  assert.deepEqual(G.slotNames(1), ["0.lock"]);
  for (const bad of [0, 33, -1, 2.5, "7", null, undefined, true, Infinity]) {
    assert.deepEqual(G.slotNames(bad), ["0.lock", "1.lock", "2.lock"], String(bad));
  }
  assert.deepEqual(G.SLOT_NAMES, ["0.lock", "1.lock", "2.lock"]);
});

test("S144-T-973: governorFor counts every slot of a configured width (a holder in slot 5 of 7 is seen)", () => {
  const slots = [slot(), FREE_SLOT, FREE_SLOT, FREE_SLOT, FREE_SLOT, slot({ pid: LIVE2, repo: "CS" }), FREE_SLOT];
  const g = G.governorFor({ width: 7, slots, tickets: [], roster: ROSTER, now: NOW, pidAlive: alive, procStarted: noStart });
  assert.deepEqual(g, { width: 7, held: 2, stale: 0, repos: ["RC", "CS"], queue: 0 });
  assert.deepEqual(G.governorLine(g), { text: "Governor 2/7 - RC, CS - queue 0", alarm: false });
  // No width given = the kit default, and slots past it are not judged.
  const d = G.governorFor({ slots, tickets: [], roster: ROSTER, now: NOW, pidAlive: alive, procStarted: noStart });
  assert.deepEqual(d, { width: 3, held: 1, stale: 0, repos: ["RC"], queue: 0 });
  // A junk width is the default, never a bigger read.
  const j = G.governorFor({ width: 999, slots, tickets: [], roster: ROSTER, now: NOW, pidAlive: alive, procStarted: noStart });
  assert.equal(j.width, 3);
});

test("S144-T-974: a slot or ticket written with a UTF-8 BOM is parsed as the kit parses it", () => {
  const text = "\uFEFF" + JSON.stringify({ pid: LIVE, repo: "RC", ts: NOW - 60 });
  // mtime far past stale_after: the old code judged the unparsed bytes by mtime -> RECLAIMABLE.
  const old = NOW - 3 * G.DEFAULT_STALE_AFTER_S;
  assert.equal(G.slotState({ text, mtimeS: old, now: NOW, pidAlive: alive, procStarted: noStart }), "RUNNING");
  // A ticket beat 60 s ago is past the 30 s write grace but inside the 120 s heartbeat.
  assert.equal(G.ticketLive({ text, mtimeS: NOW - 60, now: NOW, pidAlive: alive, procStarted: noStart }), true);
  const g = G.governorFor({ slots: [{ text, mtimeS: old }], tickets: [], roster: ROSTER, now: NOW, pidAlive: alive, procStarted: noStart });
  assert.deepEqual(g.repos, ["RC"]);
  assert.deepEqual(G.parseRecord("\uFEFF{\"a\": 1}"), { a: 1 });
  assert.equal(G.parseRecord("\uFEFF{}"), null);
  assert.equal(G.parseRecord("\uFEFF"), null);
  assert.equal(G.parseRecord("[1]"), null);
  assert.equal(G.parseRecord(null), null);
});

test("S144-T-975: ts is coerced like python float() (1e999, 'nan', '1_699_999_940' are not stale by age)", () => {
  const judge = (raw) => G.slotState({ text: "{\"pid\": " + LIVE + ", \"ts\": " + raw + "}", mtimeS: NOW, now: NOW, pidAlive: alive, procStarted: noStart });
  assert.equal(judge("1e999"), "RUNNING"); // python: age -inf, judged by the pid
  assert.equal(judge("\"nan\""), "RUNNING"); // python: age nan, never past the ceiling
  assert.equal(judge("\"-Infinity\""), "RECLAIMABLE"); // python: age +inf
  assert.equal(judge("\"1_699_999_940\""), "RUNNING"); // python float() takes digit underscores
  assert.equal(judge("\" 1699999940 \""), "RUNNING");
  assert.equal(judge("\"1_6\""), "RECLAIMABLE"); // python: 16.0, decades old (not nan)
  assert.equal(judge("true"), "RECLAIMABLE"); // python: 1.0, decades old
  assert.equal(judge("null"), "RECLAIMABLE"); // python: TypeError -> inf
  assert.equal(judge("\"0x10\""), "RECLAIMABLE"); // python: ValueError -> inf
  assert.equal(judge("\"1__0\""), "RECLAIMABLE");
  assert.equal(judge("\".\""), "RECLAIMABLE");
});

test("S144-T-975: pid is coerced like python int() and pid_started like float()", () => {
  const judge = (pidRaw, startedRaw, actual) => G.slotState({
    text: "{\"pid\": " + pidRaw + (startedRaw === undefined ? "" : ", \"pid_started\": " + startedRaw) + ", \"ts\": " + (NOW - 60) + "}",
    mtimeS: NOW, now: NOW, pidAlive: alive, procStarted: () => (actual === undefined ? null : actual),
  });
  assert.equal(judge(LIVE + ".9"), "RUNNING"); // int(7676.9) == 7676
  assert.equal(judge("\" " + LIVE + " \""), "RUNNING");
  assert.equal(judge("\"" + LIVE + ".0\""), "RECLAIMABLE"); // int("7676.0") raises
  assert.equal(judge("\"0x1DFC\""), "RECLAIMABLE"); // int("0x1DFC") raises
  assert.equal(judge("1e999"), "RECLAIMABLE");
  assert.equal(judge(LIVE, "1e999", 5000), "RECLAIMABLE"); // float('inf') is a stranger
  assert.equal(judge(LIVE, "true", 5000), "RECLAIMABLE"); // float(True) == 1.0, not 5000
  assert.equal(judge(LIVE, "\"5000.5\"", 5000), "RUNNING");
  assert.equal(judge(LIVE, "\"nan\"", 5000), "RUNNING"); // nan never compares past the epsilon
  assert.equal(judge(LIVE, "\"junk\"", 5000), "RUNNING"); // ValueError -> cannot prove reuse
});

test("S144-T-976: repoLabel passes only a kit-shaped code (a leading letter), never a digit string", () => {
  assert.equal(G.repoLabel("1234", ROSTER), "?");
  assert.equal(G.repoLabel("9", ROSTER), "?");
  assert.equal(G.repoLabel("ew", ROSTER), "EW");
  assert.equal(G.repoLabel("A1234567", ROSTER), "A1234567");
  assert.equal(G.repoLabel("A12345678", ROSTER), "?");
  // A roster root that normalises to nothing never matches a bare separator.
  assert.equal(G.repoLabel("\\", [{ code: "RC", root: "/" }]), "?");
});

test("S144-T-977: governorLine renders whole counts, a valid width, and no empty or unbounded codes", () => {
  assert.deepEqual(
    G.governorLine({ width: -2, held: 1.5, stale: 0, repos: ["RC", "\u00e9\u00e9", "CS"], queue: 2.7 }),
    { text: "Governor 1/3 - RC, CS - queue 2", alarm: false });
  assert.equal(G.governorLine({ width: 7, held: 0, stale: 0, repos: [], queue: 0 }).text, "Governor 0/7 - queue 0");
  assert.equal(G.governorLine({ width: 40, held: 0, stale: 0, repos: [], queue: 0 }).text, "Governor 0/3 - queue 0");
  assert.equal(G.governorLine({ width: 3, held: 1e12, stale: 0, repos: [], queue: 1e12 }).text, "Governor 9999/3 - queue 9999");
  const long = G.governorLine({ width: 3, held: 1, stale: 0, repos: ["ABCDEFGHIJKLMNOPQRSTUVWXYZ"], queue: 0 }).text;
  assert.equal(long, "Governor 1/3 - ABCDEFGHIJKLMNOP - queue 0");
  const many = G.governorLine({ width: 3, held: 1, stale: 0, repos: new Array(100).fill("RC"), queue: 0 }).text;
  assert.equal(many.split("RC").length - 1, 32);
  assert.deepEqual(G.governorLine({ width: 3, held: 0, stale: 0.5, repos: [], queue: 0 }), { text: "Governor 0/3 - queue 0", alarm: false });
});

test("S144-T-978: a non-positive staleAfterS is the default, and queueRoot of no root is null", () => {
  const text = JSON.stringify({ pid: LIVE, repo: "RC", ts: NOW - 60 });
  assert.equal(G.slotState({ text, mtimeS: NOW, now: NOW, pidAlive: alive, procStarted: noStart, staleAfterS: -5 }), "RUNNING");
  assert.equal(G.slotState({ text: "{}", mtimeS: NOW - 60, now: NOW, staleAfterS: -5 }), "RUNNING");
  assert.equal(G.slotState({ text: "{}", mtimeS: NOW - 60, now: NOW, staleAfterS: Infinity }), "RUNNING");
  // A positive value is still honoured: hard ceiling 2 x 40 = 80 s > 60 s; 2 x 20 = 40 s < 60 s.
  assert.equal(G.slotState({ text, mtimeS: NOW, now: NOW, pidAlive: alive, procStarted: noStart, staleAfterS: 40 }), "RUNNING");
  assert.equal(G.slotState({ text, mtimeS: NOW, now: NOW, pidAlive: alive, procStarted: noStart, staleAfterS: 20 }), "RECLAIMABLE");
  assert.equal(G.queueRoot(null), null);
  assert.equal(G.queueRoot(""), null);
  assert.equal(G.queueRoot(undefined), null);
  assert.equal(G.queueRoot(path.join("C:\\fake", "lw-loop", "slots")), path.join("C:\\fake", "lw-loop", "queue"));
});

test("S144-T-1276: laneCapMax mirrors load_config's lane_cap_max (int 1..32, else the default 3)", () => {
  assert.equal(G.LANE_CAP_MAX, 3);
  assert.equal(G.LANE_CAP_MAX_LIMIT, 32);
  assert.equal(G.laneCapMax("{\"governor_width\": 5, \"lane_cap_max\": 7}"), 7);
  assert.equal(G.laneCapMax("{\"lane_cap_max\": 1}"), 1);
  assert.equal(G.laneCapMax("{\"lane_cap_max\": 32}"), 32);
  for (const bad of ["0", "33", "-1", "true", "\"7\"", "7.5", "null", "[7]", "1e999"]) {
    assert.equal(G.laneCapMax("{\"lane_cap_max\": " + bad + "}"), 3, bad);
  }
  assert.equal(G.laneCapMax("{\"governor_width\": 7}"), 3, "the other key is not the lane cap");
  assert.equal(G.laneCapMax("[1, 2]"), 3);
  assert.equal(G.laneCapMax("not json"), 3);
  assert.equal(G.laneCapMax(""), 3);
  assert.equal(G.laneCapMax(null), 3);
  assert.equal(G.laneCapMax("\uFEFF{\"lane_cap_max\": 7}"), 3);
  // governorWidth is unchanged by the shared reader.
  assert.equal(G.governorWidth("{\"governor_width\": 5, \"lane_cap_max\": 7}"), 5);
});
