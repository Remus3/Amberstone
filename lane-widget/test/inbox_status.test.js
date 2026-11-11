"use strict";
// inbox_status.js - parse one tree's ops/loop/control/inbox_status.json (schema
// 1) and reduce it to the operator's "Sync:" line.
//
// The four operator example lines are asserted VERBATIM. Fixtures carry no
// filesystem path and no sibling name; codes are invented placeholders.

const test = require("node:test");
const assert = require("node:assert/strict");

const s = require("../src/inbox_status.js");

// A fixed clock. 2026-10-03T12:00:00Z in epoch SECONDS.
const NOW = Date.parse("2026-10-03T12:00:00Z") / 1000;

function iso(epochS) {
  return new Date(epochS * 1000).toISOString();
}

function status(over) {
  return Object.assign(
    {
      schema: 1,
      code: "AAA",
      updated: iso(NOW - 10),
      state: "running",
      task: "Running Session",
      task_started: iso(NOW - 60),
      task_eta_s: null,
      next_tick: null,
      runs_in_window: 0,
      runs_cap: 120,
      window_s: 86400,
      cap_frees_at: null,
    },
    over || {}
  );
}

function line(blob, opts) {
  const text = blob === null ? null : JSON.stringify(blob);
  return s.syncText(s.syncFor(Object.assign({ text, now: NOW, tickS: 300 }, opts || {})));
}

// ---------------------------------------------------- operator examples ----

test("operator example 1 renders verbatim: Appending Ledger", () => {
  const got = line(status({
    task: "Appending Ledger",
    task_started: iso(NOW - (35 * 60 + 20)),
    task_eta_s: 42 * 60,
    runs_in_window: 25,
  }));
  assert.equal(got, "Sync: Appending Ledger [35m/42m][25/120]");
});

test("operator example 2 renders verbatim: Running a Command", () => {
  const got = line(status({
    task: "Running a Command",
    task_started: iso(NOW - 90),
    task_eta_s: 180,
    runs_in_window: 12,
  }));
  assert.equal(got, "Sync: Running a Command [1m/3m][12/120]");
});

test("operator example 3 renders verbatim: Idle is elapsed idle over the tick span", () => {
  const started = NOW - (4 * 60 + 10);
  const got = line(status({
    state: "idle",
    task: "Idle",
    task_started: iso(started),
    next_tick: iso(started + 300),
    runs_in_window: 110,
  }));
  assert.equal(got, "Sync: Idle [4m/5m][110/120]");
});

test("operator example 4 renders verbatim: Turn Limit Reached counts hours to cap_frees_at", () => {
  const got = line(status({
    state: "limit",
    task: "Turn Limit Reached",
    task_started: iso(NOW - 3600),
    cap_frees_at: iso(NOW + 4 * 3600 - 900),
    runs_in_window: 120,
  }));
  assert.equal(got, "Sync: Turn Limit Reached [4HR][120/120]");
});

// ----------------------------------------------------------- unknowns ------

test("an unknown ETA renders a question mark, never a guess", () => {
  const got = line(status({
    task: "Appending Ledger",
    task_started: iso(NOW - 35 * 60),
    task_eta_s: null,
    runs_in_window: 25,
  }));
  assert.equal(got, "Sync: Appending Ledger [35m/?][25/120]");
});

test("a limit with no cap_frees_at renders a question mark", () => {
  const got = line(status({ state: "limit", task: "Turn Limit Reached", runs_in_window: 120 }));
  assert.equal(got, "Sync: Turn Limit Reached [?][120/120]");
});

test("missing run counters render question marks rather than zeros", () => {
  const got = line(status({ task_eta_s: 300, runs_in_window: "x", runs_cap: null }));
  assert.equal(got, "Sync: Running Session [1m/5m][?/?]");
});

// ----------------------------------------------------------- no signal -----

test("an absent file is no signal with an unknown age", () => {
  assert.equal(line(null), "Sync: no signal [?]");
});

test("an unparseable file is no signal, never a crash", () => {
  const got = s.syncText(s.syncFor({ text: "{not json", now: NOW, tickS: 300 }));
  assert.equal(got, "Sync: no signal [?]");
});

test("a wrong schema or an unknown state is no signal", () => {
  assert.equal(line(status({ schema: 2 })), "Sync: no signal [?]");
  assert.equal(line(status({ state: "dancing" })), "Sync: no signal [?]");
});

test("kit v14 state blocked is a live state, never no signal", () => {
  // FLEET-KIT v14: a proxy outage writes state "blocked" (task "Idle", a
  // "reason" field) where v13 wrote "refused".
  assert.equal(line(status({ state: "blocked", task: "Idle", reason: "proxy unreachable: X" })),
    "Sync: Idle [1m/?][0/120]");
  assert.equal(line(status({ state: "blocked", task: "" })), "Sync: Blocked [1m/?][0/120]");
});

test("a file older than 2x the tick is no signal with its age, never stale numbers", () => {
  const got = line(status({
    updated: iso(NOW - 601),
    task: "Appending Ledger",
    task_eta_s: 42 * 60,
    runs_in_window: 25,
  }), { tickS: 300 });
  assert.equal(got, "Sync: no signal [10m]");
});

test("exactly 2x the tick is still live", () => {
  const got = line(status({ updated: iso(NOW - 600), task_eta_s: 300 }), { tickS: 300 });
  assert.ok(got.startsWith("Sync: Running Session"), got);
});

test("a long-dead file reports its age in hours past 120 minutes", () => {
  assert.equal(line(status({ updated: iso(NOW - 5 * 3600) })), "Sync: no signal [5HR]");
});

test("a missing or junk updated stamp is no signal", () => {
  assert.equal(line(status({ updated: "yesterday-ish" })), "Sync: no signal [?]");
  assert.equal(line(status({ updated: undefined })), "Sync: no signal [?]");
});

// ------------------------------------------------------------ attended -----

test("an attended-only tree renders attended only and reads nothing", () => {
  const got = s.syncText(s.syncFor({ attendedOnly: true, text: JSON.stringify(status()), now: NOW }));
  assert.equal(got, "Sync: attended only");
});

// ------------------------------------------------------------ hygiene ------

test("the task is capped at 24 chars and stripped to printable ASCII", () => {
  // Built from char codes so this source file itself stays 7-bit ASCII.
  const nonAscii = "Caf" + String.fromCharCode(0xe9) + " " + String.fromCharCode(0x2014);
  const got = line(status({ task: nonAscii + " a very long task name indeed", task_eta_s: 300 }));
  const task = got.slice("Sync: ".length, got.indexOf(" ["));
  assert.ok(task.length <= 24, task);
  assert.match(got, /^[\x20-\x7e]+$/);
});

test("an empty task falls back to the basic name for the state", () => {
  assert.equal(
    line(status({ state: "backoff", task: "", task_eta_s: 120 })),
    "Sync: Backing Off [1m/2m][0/120]"
  );
});

test("durations: minutes under 120m, then HR", () => {
  assert.equal(s.formatSpan(0, "floor"), "0m");
  assert.equal(s.formatSpan(119 * 60 + 59, "floor"), "119m");
  assert.equal(s.formatSpan(120 * 60, "floor"), "2HR");
  assert.equal(s.formatSpan(119 * 60 + 30, "ceil"), "2HR");
  assert.equal(s.formatSpan(null, "ceil"), "?");
  assert.equal(s.formatSpan(-5, "floor"), "?");
});

test("a task_started in the future clamps elapsed to zero", () => {
  assert.equal(
    line(status({ task_started: iso(NOW + 50), task_eta_s: 60 })),
    "Sync: Running Session [0m/1m][0/120]"
  );
});

test("syncFor and syncText never throw on junk", () => {
  for (const junk of [undefined, null, 0, "x", [], { text: 5 }, { text: "[]" }, { text: "null" }]) {
    assert.match(s.syncText(s.syncFor(junk)), /^Sync: /);
  }
  assert.match(s.syncText(null), /^Sync: /);
});

test("the status path is ops/loop/control/inbox_status.json", () => {
  assert.deepEqual(s.STATUS_REL, ["ops", "loop", "control", "inbox_status.json"]);
});

// ------------------------------------------- S144-T-964..967 hardening ------

test("S144-T-964: an updated stamp far in the FUTURE is no signal, never live stale numbers", () => {
  // A clock-skewed or junk stamp used to clamp its age to zero and render LIVE
  // until real time caught up - for a year-9999 stamp, forever.
  assert.equal(line(status({ updated: iso(NOW + 601), task_eta_s: 300 })), "Sync: no signal [?]");
  assert.equal(line(status({ updated: "9999-12-31T23:59:59+00:00" })), "Sync: no signal [?]");
});

test("S144-T-964: an updated stamp slightly ahead of the clock is still live", () => {
  const got = line(status({ updated: iso(NOW + 600), task_eta_s: 300 }), { tickS: 300 });
  assert.equal(got, "Sync: Running Session [1m/5m][0/120]");
});

test("S144-T-965: a stamp that is not an ISO-8601 date-time with an offset is unreadable", () => {
  // Date.parse alone read these as real instants: a free-form date and an
  // offset-less date-time in the HOST's local zone, "1" as the year 2001, and
  // February 30 rolled over into March. The kit writer always emits an offset.
  const local = new Date(NOW * 1000);
  const pad = (n) => String(n).padStart(2, "0");
  const naive = local.getFullYear() + "-" + pad(local.getMonth() + 1) + "-" +
    pad(local.getDate()) + "T" + pad(local.getHours()) + ":" + pad(local.getMinutes()) + ":00";
  const months = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
  const freeForm = months[local.getMonth()] + " " + local.getDate() + " " + local.getFullYear() +
    " " + pad(local.getHours()) + ":" + pad(local.getMinutes());
  for (const junk of [naive, freeForm, "1", "2026", "2026-10-03", "2026-02-30T12:00:00Z",
    "2026-10-03T12:61:00Z", "2026-10-03T12:00:00+25:00", " 2026-10-03T12:00:00Z"]) {
    assert.equal(line(status({ updated: junk })), "Sync: no signal [?]", junk);
  }
});

test("S144-T-965: the kit's own stamp shapes still parse (offset, Z, fraction)", () => {
  // fleet_headless._iso: isoformat(timespec="seconds") on an aware datetime.
  const off = "2026-10-03T05:59:50-06:00"; // NOW - 10 s
  assert.equal(line(status({ updated: off, task_eta_s: 300 })), "Sync: Running Session [1m/5m][0/120]");
  assert.equal(line(status({ updated: "2026-10-03T11:59:50Z", task_eta_s: 300 })),
    "Sync: Running Session [1m/5m][0/120]");
  assert.equal(line(status({ updated: "2026-10-03T11:59:50.123456+00:00", task_eta_s: 300 })),
    "Sync: Running Session [1m/5m][0/120]");
});

test("S144-T-965: the strict stamp rule covers every stamp field, not just updated", () => {
  // task_started, next_tick and cap_frees_at go through the same reader.
  assert.equal(line(status({ task_started: "Oct 3 2026", task_eta_s: 300 })),
    "Sync: Running Session [?/5m][0/120]");
  assert.equal(line(status({ state: "limit", task: "Turn Limit Reached",
    cap_frees_at: "2026-10-03T16:00:00", runs_in_window: 120 })),
  "Sync: Turn Limit Reached [?][120/120]");
  // A day past the month's end (V8 rolls September 31 over to October 1) is
  // unreadable too, not "frees now".
  for (const junk of ["2026-09-31T16:00:00Z", "2025-02-29T16:00:00Z"]) {
    assert.equal(line(status({ state: "limit", task: "Turn Limit Reached",
      cap_frees_at: junk, runs_in_window: 120 })),
    "Sync: Turn Limit Reached [?][120/120]", junk);
  }
  // A leap day in a leap year is a real date (past, so it frees now).
  assert.equal(line(status({ state: "limit", task: "Turn Limit Reached",
    cap_frees_at: "2024-02-29T00:00:00Z", runs_in_window: 120 })),
  "Sync: Turn Limit Reached [0m][120/120]");
});

test("S144-T-966: absurd spans and counts render a question mark, never an unbounded tail", () => {
  // The renderer never ellipsizes the tail, so "2.77e+296HR" or "1e+21" used
  // to blow the row width.
  assert.equal(line(status({ task_eta_s: 1e300, runs_in_window: 1e21, runs_cap: 1e300 })),
    "Sync: Running Session [1m/?][?/?]");
  assert.equal(s.formatSpan(999 * 3600, "floor"), "999HR");
  assert.equal(s.formatSpan(1000 * 3600, "floor"), "?");
  assert.equal(s.formatSpan(999 * 3600 + 1, "ceil"), "?");
  assert.equal(line(status({ runs_in_window: 99999, runs_cap: 100000, task_eta_s: 60 })),
    "Sync: Running Session [1m/1m][99999/?]");
});

test("S144-T-967: an absurd tick interval falls back to the default, never stale forever", () => {
  // A junk roster tick_s used to widen the 2x-tick freshness window without
  // bound, so a dead tree's last numbers rendered live for days.
  assert.equal(line(status({ updated: iso(NOW - 3 * 3600) }), { tickS: 1e12 }), "Sync: no signal [3HR]");
  const day = line(status({ updated: iso(NOW - 3 * 3600), task_eta_s: 60 }), { tickS: 86400 });
  assert.ok(day.startsWith("Sync: Running Session"), day);
});
