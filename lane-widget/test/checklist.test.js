"use strict";
// FLEET-KIT v7 (MAIN order 2026-10-05 0215, section 4b-4c): each LIVE lane's
// remaining checklist, read from ops/loop/control/progress/lane-<i>.json in
// that repo's main checkout. Fixtures are invented.

const test = require("node:test");
const assert = require("node:assert/strict");

const C = require("../src/checklist.js");

const NOW = 1700000000; // epoch seconds

function iso(epochS) {
  return new Date(epochS * 1000).toISOString();
}

function progress(over) {
  return JSON.stringify(Object.assign({
    task: "lane-0",
    pct: 40,
    step: "suite",
    eta_s: 600,
    status: "running",
    updated: iso(NOW - 60),
    checklist: [
      { id: "C2", task: "Run the suite", state: "builder running", eta_s: 240 },
      { id: "C3", task: "Commit the adoption", state: null, eta_s: null },
    ],
  }, over || {}));
}

test("the progress path is one NAMED file per lane index", () => {
  assert.deepEqual(C.progressRel(0), ["ops", "loop", "control", "progress", "lane-0.json"]);
  assert.deepEqual(C.progressRel(2), ["ops", "loop", "control", "progress", "lane-2.json"]);
  assert.equal(C.ITEM_CAP, 3);
});

test("a fresh progress file yields its remaining items IN ORDER", () => {
  const c = C.checklistFor({ text: progress(), now: NOW });
  assert.equal(c.status, "live");
  assert.deepEqual(c.items.map((i) => i.id), ["C2", "C3"]);
  assert.equal(c.more, 0);
});

test("more than three items caps at three and counts the rest", () => {
  const rows = [1, 2, 3, 4, 5].map((n) => ({ id: "C" + n, task: "Task " + n, state: null, eta_s: null }));
  const c = C.checklistFor({ text: progress({ checklist: rows }), now: NOW });
  assert.deepEqual(c.items.map((i) => i.id), ["C1", "C2", "C3"]);
  assert.equal(c.more, 2);
});

test("absent, unparseable or checklist-less progress is no checklist", () => {
  for (const text of [null, undefined, "", "{ nope", "[]", JSON.stringify({ eta_s: 60, updated: iso(NOW) })]) {
    assert.equal(C.checklistFor({ text, now: NOW }).status, "none", String(text));
  }
  assert.equal(C.checklistFor({ text: progress({ checklist: "x" }), now: NOW }).status, "none");
});

test("updated older than 2x eta_s is STALE and carries NO items", () => {
  const c = C.checklistFor({ text: progress({ eta_s: 100, updated: iso(NOW - 201) }), now: NOW });
  assert.equal(c.status, "stale");
  assert.deepEqual(c.items, []);
  assert.equal(c.more, 0);
  assert.equal(
    C.checklistFor({ text: progress({ eta_s: 100, updated: iso(NOW - 199) }), now: NOW }).status,
    "live"
  );
});

test("an undatable updated or a missing eta_s cannot be proven fresh - STALE", () => {
  assert.equal(C.checklistFor({ text: progress({ updated: "not a date" }), now: NOW }).status, "stale");
  assert.equal(C.checklistFor({ text: progress({ updated: null }), now: NOW }).status, "stale");
  assert.equal(C.checklistFor({ text: progress({ eta_s: null }), now: NOW }).status, "stale");
});

test("eta_s 0 gets the write-grace floor, not instant staleness", () => {
  assert.equal(C.checklistFor({ text: progress({ eta_s: 0, updated: iso(NOW - 20) }), now: NOW }).status, "live");
  assert.equal(C.checklistFor({ text: progress({ eta_s: 0, updated: iso(NOW - 61) }), now: NOW }).status, "stale");
});

test("an ISO stamp with a local offset parses (fleet_headless writes astimezone())", () => {
  const d = new Date((NOW - 30) * 1000);
  const local = d.toISOString().replace(/\.\d{3}Z$/, "+00:00");
  assert.equal(C.checklistFor({ text: progress({ updated: local }), now: NOW }).status, "live");
});

test("junk rows are dropped, order of the good ones kept", () => {
  const rows = [{ id: "A1", task: "First" }, null, { id: 7, task: "x" }, { id: "A2", task: "" }, { id: "A3", task: "Third" }];
  const c = C.checklistFor({ text: progress({ checklist: rows }), now: NOW });
  assert.deepEqual(c.items.map((i) => i.id), ["A1", "A3"]);
});

test("itemLine: ASCII box, id, task, then state and ETA in kit units", () => {
  assert.equal(C.itemLine({ id: "C2", task: "Run the suite", state: "builder running", eta_s: 240 }),
    "[ ] C2: Run the suite (builder running, ~4m)");
  assert.equal(C.itemLine({ id: "C3", task: "Commit the adoption", state: null, eta_s: null }),
    "[ ] C3: Commit the adoption");
  assert.equal(C.itemLine({ id: "C4", task: "Wait", state: "pending", eta_s: 90 }), "[ ] C4: Wait (~90s)");
  assert.equal(C.itemLine({ id: "C5", task: "Long", state: null, eta_s: 3 * 3600 }), "[ ] C5: Long (~3h)");
});

test("itemLine never emits a non-ASCII glyph, whatever the file carried", () => {
  const s = C.itemLine({ id: "C1", task: "Caf" + String.fromCharCode(0xe9, 0x20, 0x2014, 0x20, 0x2610) + " build", state: "r" + String.fromCharCode(0xfc) + "n", eta_s: 5 });
  assert.match(s, /^[\x20-\x7e]*$/, s);
});

// ---- true-audit s144 cycle 342 (S144-T-1017..1022). Fixtures are invented. ----

test("S144-T-1017: a progress file stamped AHEAD of the clock past its window is STALE, not live", () => {
  // eta 100 -> window 200 s. A year-9999 stamp used to read live forever.
  for (const ahead of [201, 3600, 86400 * 365]) {
    const c = C.checklistFor({ text: progress({ eta_s: 100, updated: iso(NOW + ahead) }), now: NOW });
    assert.equal(c.status, "stale", String(ahead));
    assert.deepEqual(c.items, []);
  }
  const far = C.checklistFor({ text: progress({ updated: "9999-12-31T23:59:59+00:00" }), now: NOW });
  assert.equal(far.status, "stale");
  // Clock skew inside the window still reads live.
  assert.equal(C.checklistFor({ text: progress({ eta_s: 100, updated: iso(NOW + 150) }), now: NOW }).status, "live");
});

test("S144-T-1018: only the kit's offset-carrying ISO stamp on a real calendar day is datable", () => {
  const d = new Date((NOW - 30) * 1000).toISOString();
  const noOffset = d.replace(/\.\d{3}Z$/, "");
  const dateOnly = d.slice(0, 10);
  for (const bad of [noOffset, dateOnly, "1", "Nov 14 2023", "2023-11-14 22:12:50+00:00",
    "2023-09-31T10:00:00+00:00", "2023-02-29T10:00:00+00:00", "2023-13-01T10:00:00+00:00",
    " " + d, d + " ", "2023-11-14T22:12:50+0000"]) {
    assert.equal(C.checklistFor({ text: progress({ updated: bad }), now: NOW }).status, "stale", bad);
  }
  // The kit's own shapes stay datable: seconds-precision offset, Z, fractional.
  const base = new Date((NOW - 30) * 1000);
  const secs = base.toISOString().replace(/\.\d{3}Z$/, "-00:00");
  for (const good of [secs, base.toISOString(), base.toISOString().replace(/\.\d{3}Z$/, ".123456+00:00")]) {
    assert.equal(C.checklistFor({ text: progress({ updated: good }), now: NOW }).status, "live", good);
  }
  // A day past its month's end is not rolled over to the next month, even
  // when the rolled-over date would be fresh against the clock.
  const oct1 = Date.UTC(2023, 9, 1, 10, 0, 30) / 1000;
  assert.equal(C.checklistFor({ text: progress({ updated: "2023-09-31T10:00:00+00:00" }), now: oct1 }).status, "stale");
  const mar1 = Date.UTC(2023, 2, 1, 10, 0, 30) / 1000;
  assert.equal(C.checklistFor({ text: progress({ updated: "2023-02-29T10:00:00+00:00" }), now: mar1 }).status, "stale");
  assert.equal(C.checklistFor({ text: progress({ updated: "2023-10-01T10:00:00+00:00" }), now: oct1 }).status, "live");
  // A leap day on a leap year is a real day.
  const leapNow = Date.UTC(2024, 1, 29, 12, 0, 30) / 1000;
  assert.equal(C.checklistFor({ text: progress({ updated: "2024-02-29T12:00:00+00:00" }), now: leapNow }).status, "live");
});

test("S144-T-1019: an eta_s past a day cannot widen the freshness window - STALE", () => {
  // A year-old file with eta_s 1e12 used to stay live.
  for (const eta of [86401, 1e12, 1e300]) {
    assert.equal(C.checklistFor({ text: progress({ eta_s: eta, updated: iso(NOW - 60) }), now: NOW }).status, "stale", String(eta));
  }
  assert.equal(C.checklistFor({ text: progress({ eta_s: 86400, updated: iso(NOW - 60) }), now: NOW }).status, "live");
});

test("S144-T-1020: an item ETA past 999 hours renders no ETA, never exponent text", () => {
  assert.equal(C.fmtEta(1e300), "");
  assert.equal(C.fmtEta(1e21), "");
  assert.equal(C.fmtEta(999 * 3600 + 1), "");
  assert.equal(C.fmtEta(999 * 3600), "~999h");
  assert.equal(C.itemLine({ id: "C1", task: "Huge", state: "running", eta_s: 1e300 }), "[ ] C1: Huge (running)");
  const c = C.checklistFor({ text: progress({ checklist: [{ id: "C1", task: "Huge", state: null, eta_s: 1e300 }] }), now: NOW });
  assert.equal(c.items[0].text, "[ ] C1: Huge");
});

test("S144-T-1021: fmtEta rounds a half like the kit's Python round() (half to even)", () => {
  // fleet_checklist.fmt_eta: round(150 / 60) == 2, round(270 / 60) == 4, round(9000 / 3600) == 2.
  assert.equal(C.fmtEta(150), "~2m");
  assert.equal(C.fmtEta(210), "~4m");
  assert.equal(C.fmtEta(270), "~4m");
  assert.equal(C.fmtEta(9000), "~2h");
  assert.equal(C.fmtEta(12600), "~4h");
  assert.equal(C.fmtEta(151), "~3m");
  assert.equal(C.fmtEta(149), "~2m");
  assert.equal(C.fmtEta(119.9), "~119s");
  assert.equal(C.fmtEta(7199), "~120m");
});

test("S144-T-1022: rows are read as the kit writes them - kit-shaped id, capped task and state, at most 20 rows", () => {
  const rows = [
    { id: " C1 ", task: "padded id" },
    { id: "C 2", task: "space in id" },
    { id: "<b>x</b>", task: "markup id" },
    { id: "-C3", task: "leading dash" },
    { id: "C" + "x".repeat(48), task: "49-char id" },
    { id: "C" + String.fromCharCode(0x2610), task: "non-ASCII id" },
    { id: "ok.1_A-b", task: "kept" },
  ];
  const c = C.checklistFor({ text: progress({ checklist: rows }), now: NOW });
  assert.deepEqual(c.items.map((i) => i.id), ["ok.1_A-b"]);
  assert.equal(c.more, 0);

  const long = C.checklistFor({ text: progress({ checklist: [
    { id: "L1", task: "t".repeat(500), state: "s".repeat(100), eta_s: null },
  ] }), now: NOW });
  assert.equal(long.items[0].task.length, 120);
  assert.equal(long.items[0].state.length, 40);

  const many = Array.from({ length: 50 }, (_, n) => ({ id: "R" + n, task: "row " + n }));
  const m = C.checklistFor({ text: progress({ checklist: many }), now: NOW });
  assert.deepEqual(m.items.map((i) => i.id), ["R0", "R1", "R2"]);
  assert.equal(m.more, 17);
});
