// web/js/lib/health_dot_text.test.mjs
//
// S144-U-829: healthDotView names the health verdict and each sub-probe in
// words, and says "not read" for a block it cannot read. ASCII only. Run
// with `node --test`.

import test from "node:test";
import assert from "node:assert";

import { healthDotView, healthDotText } from "./health_dot_text.js";

const RAW = ["?", "pid", "run_id", "no-lock", "DOWN", "daemon_slayer",
  "rc_fatal", "agent6", "unmeasured", "undefined", "null", "NaN"];

function noRaw(text) {
  for (const tok of RAW) assert.ok(!text.includes(tok), `${tok} in ${text}`);
}

test("a non-object answer is the unknown ring with not-read lines", () => {
  for (const j of [null, undefined, "x", 3, []]) {
    const v = healthDotView(j);
    assert.strictEqual(v.cls, "unknown");
    assert.deepStrictEqual(v.lines, [
      "Health: not measured", "RC: not read", "Supervisor: not read",
      "Vision: not read", "Daemon Slayer: not read",
      "Claude cost today: not read",
    ]);
  }
});

test("only green, yellow and red are verdicts; any other status is unknown", () => {
  assert.strictEqual(healthDotView({ status: "green" }).cls, "green");
  assert.strictEqual(healthDotView({ status: "yellow" }).cls, "yellow");
  assert.strictEqual(healthDotView({ status: "red" }).cls, "red");
  for (const s of ["unknown", "GREEN", "", "toString", "__proto__", 1]) {
    assert.strictEqual(healthDotView({ status: s }).cls, "unknown", String(s));
  }
});

test("an errored or empty block reads not read, never a default", () => {
  const text = healthDotText({
    status: "yellow",
    rc: {},
    supervisor: { error: "internal error" },
    vision: {},
    daemon_slayer: { error: "internal error" },
    cost: { error: "internal error" },
  });
  assert.strictEqual(text, [
    "Health: needs a look", "RC: not read", "Supervisor: not read",
    "Vision: not read", "Daemon Slayer: not read",
    "Claude cost today: not read",
  ].join("\n"));
  noRaw(text);
});

test("a cost block without a number or a banner is not read", () => {
  for (const cost of [{ banner: "ok" }, { today_usd: 1 },
    { today_usd: "abc", banner: "ok" }, { today_usd: null, banner: "ok" }]) {
    const v = healthDotView({ status: "green", cost });
    assert.ok(v.lines.includes("Claude cost today: not read"),
      JSON.stringify(cost));
  }
  const ok = healthDotView({ cost: { today_usd: 0, banner: "ok" } });
  assert.ok(ok.lines.includes("Claude cost today $0.00"));
  const warn = healthDotView({ cost: { today_usd: 4.5, banner: "warn" } });
  assert.ok(warn.lines.includes("Claude cost today $4.50, near budget"));
  const over = healthDotView({ cost: { today_usd: 12, banner: "over" } });
  assert.ok(over.lines.includes("Claude cost today $12.00, over budget"));
});

test("the supervisor lines omit what is absent and name the lock", () => {
  const a = healthDotView({ supervisor: { pid: 7, run_id: "0123456789",
    oslock_present: false } }).lines;
  assert.ok(a.includes("Supervisor process 7, run 01234567"));
  assert.ok(a.includes("Supervisor OS lock: not held"));
  const b = healthDotView({ supervisor: { run_id: null, locked_at: "x" } })
    .lines;
  assert.ok(b.includes("Supervisor process not recorded"));
  assert.ok(!b.some(l => l.includes("lock")), b.join("|"));
});

test("RC down, stale or versionless reads in words", () => {
  assert.deepStrictEqual(
    healthDotView({ rc: { alive: false, pid: 5 }, rc_stale: true,
      rc_heartbeat_age_s: 91.6 }).lines.slice(1, 3),
    ["RC not running", "RC heartbeat 92 s old"]);
  assert.strictEqual(healthDotView({ rc: { alive: true, pid: 5 } }).lines[1],
    "RC, process 5");
  assert.strictEqual(healthDotView({ rc: { alive: true } }).lines[1], "RC");
  assert.strictEqual(
    healthDotView({ rc: { alive: true }, rc_stale: true }).lines[2],
    "RC heartbeat is stale");
});

test("vision and Daemon Slayer: up, down or not read", () => {
  const v = (vision) => healthDotView({ vision }).lines[3];
  assert.strictEqual(v({ alive: true, uptime_s: 59 }), "Vision up");
  assert.strictEqual(v({ alive: true, uptime_s: 3600 }), "Vision up for 60 min");
  assert.strictEqual(v({ alive: false, error: "x" }), "Vision down");
  assert.strictEqual(v({ uptime_s: 30 }), "Vision: not read");
  const d = (daemon_slayer) => healthDotView({ daemon_slayer }).lines.slice(4, -1);
  assert.deepStrictEqual(d({ alive: true }), ["Daemon Slayer up"]);
  assert.deepStrictEqual(d({ alive: true, engine_version: "2.0", items: 300 }),
    ["Daemon Slayer engine 2.0 up", "Engine data: 300 items"]);
  assert.deepStrictEqual(d({ alive: false }), ["Daemon Slayer down"]);
  // S144-U-840: a DS warming its cache is running, never "down".
  assert.deepStrictEqual(d({ status: "loading", engine_version: "2.0",
    champions: 0, items: 0, alive: false }), ["Daemon Slayer starting up"]);
  assert.deepStrictEqual(d({ status: "loading", alive: false, error: "x" }),
    ["Daemon Slayer down"]);
});

test("why names the unmeasured probes in words, and a failing audit agent", () => {
  const v = healthDotView({ status: "yellow", agent6: { status: "yellow" },
    why: ["vision", "daemon_slayer", "supervisor", "cost", "agent6",
      "rc_fatal", "new_probe"] });
  assert.strictEqual(v.lines.at(-2), "Audit agent: last two runs failed");
  assert.strictEqual(v.lines.at(-1), "Not measured: vision, Daemon Slayer, "
    + "supervisor, Claude cost, audit agent, RC crash record, new probe");
  assert.ok(!healthDotText({ why: [] }).includes("Not measured"));
});

test("a full answer has no placeholder or raw key", () => {
  const text = healthDotText({
    status: "green", rc_version: "9.8.7", rc: { alive: true, pid: 4242 },
    supervisor: { pid: 4141, run_id: "abcdef0123", oslock_present: true },
    vision: { alive: true, uptime_s: 600 },
    daemon_slayer: { alive: true, engine_version: "1.2.3", items: 10,
      champions: 20 },
    cost: { today_usd: 0.5, banner: "ok" }, agent6: { status: "green" },
    why: [],
  });
  noRaw(text);
  assert.ok(text.startsWith("Health: all checks passed\nRC 9.8.7, process 4242"));
});

test("a vision server without its API key says so under the up line", () => {
  // S144-U-841: vision /health carries api_key_ok (vision_server/_http.py
  // _route_get), and RC's vision proxy skips a server without its key for
  // screen reads (core/moon_proxy.py _ping: alive AND api_key_ok).
  // "Vision up" alone hid that.
  const vl = (vision) => healthDotView({ vision }).lines.slice(3, -2);
  assert.deepStrictEqual(vl({ alive: true, api_key_ok: false, uptime_s: 600 }),
    ["Vision up for 10 min", "Vision API key: not loaded"]);
  assert.deepStrictEqual(vl({ alive: true, api_key_ok: false }),
    ["Vision up", "Vision API key: not loaded"]);
  // A key that loaded, or a block that does not say, adds no line.
  assert.deepStrictEqual(vl({ alive: true, api_key_ok: true, uptime_s: 600 }),
    ["Vision up for 10 min"]);
  for (const k of [undefined, null, 0, "", "false"]) {
    assert.deepStrictEqual(vl({ alive: true, api_key_ok: k }), ["Vision up"],
      String(k));
  }
  // Down is down: no key line under it.
  assert.deepStrictEqual(vl({ alive: false, api_key_ok: false }),
    ["Vision down"]);
  for (const line of vl({ alive: true, api_key_ok: false })) {
    assert.ok(line.split(/\s+/).length <= 6, line);
  }
});

test("a recent RC fault says so under the RC lines, with its age", () => {
  // S144-U-843: the rollup serves rc_fatal_recent (the flag its yellow reads)
  // and rc_fatal_age_s (dashboard/routes_state.py _serve_health_all). Before,
  // the dot went yellow with every line reading healthy.
  const rc = { alive: true, pid: 4242 };
  const at = (extra) => healthDotView({ status: "yellow", rc, rc_version: "9.8.7",
    ...extra }).lines;
  assert.deepStrictEqual(at({ rc_fatal_recent: true, rc_fatal_age_s: 125.4 })
    .slice(0, 3),
  ["Health: needs a look", "RC 9.8.7, process 4242", "RC fault logged 2 min ago"]);
  assert.ok(at({ rc_fatal_recent: true, rc_fatal_age_s: 12 })
    .includes("RC fault logged just now"));
  assert.ok(at({ rc_fatal_recent: true, rc_fatal_age_s: 299.9 })
    .includes("RC fault logged 4 min ago"));
  for (const age of [undefined, null, "120", NaN, Infinity]) {
    assert.ok(at({ rc_fatal_recent: true, rc_fatal_age_s: age })
      .includes("RC fault logged recently"), String(age));
  }
  // Only an explicit true adds the line; the age alone never does.
  for (const f of [undefined, null, false, "true", 1]) {
    const lines = at({ rc_fatal_recent: f, rc_fatal_age_s: 120 });
    assert.ok(!lines.some(ln => ln.startsWith("RC fault")), String(f));
  }
  // The fault is read in-process: it shows even when health.json is not read.
  const unread = healthDotView({ rc_fatal_recent: true, rc_fatal_age_s: 90 })
    .lines;
  assert.deepStrictEqual(unread.slice(1, 3),
    ["RC: not read", "RC fault logged 1 min ago"]);
  for (const line of at({ rc_fatal_recent: true, rc_fatal_age_s: 125 })) {
    noRaw(line);
    assert.ok(line.split(/\s+/).length <= 6, line);
  }
});

// s144 true-audit: a field of the wrong type never reads as a healthy value.

test("only a boolean alive says up or down", () => {
  // The server judges a missing or null rc.alive as red, so a line that reads
  // as a running RC contradicted the dot it sits under.
  for (const alive of [undefined, null, 0, 1, "true", "false", {}]) {
    const v = healthDotView({ status: "red", rc_version: "9.8.7",
      rc: { alive, pid: 5 }, vision: { alive }, daemon_slayer: { alive } });
    assert.deepStrictEqual([v.lines[1], ...v.lines.slice(3, 5)],
      ["RC: not read", "Vision: not read", "Daemon Slayer: not read"],
      String(alive));
  }
  // The heartbeat age is the server's own reading, so it still shows.
  assert.deepStrictEqual(healthDotView({ rc: { pid: 5 }, rc_stale: true,
    rc_heartbeat_age_s: 40 }).lines.slice(1, 3),
  ["RC: not read", "RC heartbeat 40 s old"]);
});

test("an age or uptime that is not a number is never read as one", () => {
  for (const x of [true, "600", [600], null]) {
    const v = healthDotView({ rc: { alive: true }, rc_stale: true,
      rc_heartbeat_age_s: x, vision: { alive: true, uptime_s: x } });
    assert.strictEqual(v.lines[2], "RC heartbeat is stale", String(x));
    assert.strictEqual(v.lines[4], "Vision up", String(x));
  }
  // A fault stamped in the future (a clock that stepped back) has no age.
  assert.ok(healthDotView({ rc_fatal_recent: true, rc_fatal_age_s: -90 })
    .lines.includes("RC fault logged recently"));
  assert.ok(healthDotView({ rc_fatal_recent: true, rc_fatal_age_s: 0 })
    .lines.includes("RC fault logged just now"));
});

test("a negative spend is not read, and a junk process id is dropped", () => {
  const v = healthDotView({ rc: { alive: true, pid: 1e300 },
    cost: { today_usd: -1, banner: "ok" } });
  assert.ok(v.lines.includes("Claude cost today: not read"), v.lines.join("|"));
  assert.strictEqual(v.lines[1], "RC");
});

test("a junk why entry never throws, paints code or an object", () => {
  // JSON can carry an object whose toString is not callable; String() of it
  // throws, and the page then lost the whole verdict.
  const why = ["constructor", "toString", "__proto__", null, 7, {}, [],
    { toString: 1, valueOf: 1 }, "", "  ", "cost"];
  const v = healthDotView({ status: "yellow", why });
  assert.strictEqual(v.cls, "yellow");
  assert.strictEqual(v.lines.at(-1),
    "Not measured: constructor, toString, proto, Claude cost");
  assert.ok(!healthDotText({ why: [null, {}] }).includes("Not measured"));
});

test("a text field stays on its own line and short", () => {
  const long = "9".repeat(500);
  const v = healthDotView({ rc: { alive: true }, rc_version: "9.8\nVision down",
    supervisor: { pid: 7, run_id: "ab\ncd" },
    daemon_slayer: { alive: true, engine_version: long }, why: [long] });
  assert.strictEqual(v.lines[1], "RC 9.8 Vision down");
  assert.strictEqual(v.lines[2], "Supervisor process 7, run ab cd");
  for (const line of v.lines) {
    assert.ok(!line.includes("\n") && line.length <= 80, line);
  }
});
