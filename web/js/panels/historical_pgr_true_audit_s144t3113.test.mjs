// web/js/panels/historical_pgr_true_audit_s144t3113.test.mjs
//
// s144 true-audit of the archived Post Game Review (historical_pgr.js).
// Drives the exported renderHistoricalPgr with a stubbed page, fetch and
// timers. Synthetic payloads only (RM-906).
//
// S144-T-3113: a failed answer for a match the operator had left blanked the
//   match opened after it to "fetch failed".
// S144-T-3114: opening another match left the previous review painted until
//   the answer landed, and after a failure an items / champions index event
//   painted the previous match back over the failure.
// S144-T-3115: the empty state kept the previous match's portrait, grade
//   colour, benchmark lines and cohort tooltips.
// S144-T-3116: a server error was painted in the server's own words
//   ("match_history.db missing"), and a failed re-ask of the match on screen
//   blanked it.
// S144-T-3117: one roster entry that is not an object threw out of the
//   render; a missing count painted "undefined"; a team with no result was
//   called the losing side.
// S144-T-3118: a request that never answered was never given up.

import test from "node:test";
import assert from "node:assert";

const TS_A = "2026-11-14 09:00:00";
const TS_B = "2026-11-14 10:00:00";
const PENDING = "Team roster unavailable for this match - not ingested.";

function row(pid, team, over) {
  return {
    participant_id: pid, team_id: team, champion_id: 0, game_name: `Player${pid}`,
    tag_line: "T", is_me: pid === 1, kills: 3, deaths: 2, assists: 4, cs: 150,
    gold: 9000, damage_to_champs: 10000 + pid, damage_taken: 8000, vision_score: 12,
    champ_level: 15, items: [0, 0, 0, 0, 0, 0, 0], summoner1: 4, summoner2: 14,
    subteam_id: 0, subteam_placement: 0, win: team === 100, ...over,
  };
}

function answer(champion, over, enrichedOver) {
  return {
    found: true,
    match: {
      timestamp: TS_A, mode: "SR", champion, grade: "S", kda_str: "3/2/4",
      kda_ratio: 3.5, cs: 150, cs_per_min: 6.1, kp_pct: 55,
      carry_normalized: {
        bench_key: "MIDDLE|long",
        kp_pct: { value: 55, p25: 40, p50: 50, p75: 60, n: 90, band: "high" },
        dmg_share_pct: { value: 28, p25: 18, p50: 23, p75: 27, n: 90, band: "high" },
      },
      enriched: {
        team_id: 100, win: true, queue_id: 420, game_mode: "CLASSIC",
        damage: { dealt_to_champs: 21000, taken: 18000 },
        support: { heal_plus_shield: 0 }, vision: { score: 20 },
        teams: [{ team_id: 100, win: true }, { team_id: 200, win: false }],
        roster: [row(1, 100), row(2, 100), row(6, 200), row(7, 200)],
        ...enrichedOver,
      },
      ...over,
    },
  };
}

class El {
  constructor(id) {
    this.id = id; this.dataset = {}; this.hidden = false; this.kids = [];
    this._text = ""; this._html = ""; this.alt = ""; this.attrs = {};
    this.cls = new Set();
    this.classList = {
      add: (...c) => c.forEach((x) => this.cls.add(x)),
      remove: (...c) => c.forEach((x) => this.cls.delete(x)),
    };
    this.cell = null;
  }
  get textContent() { return this.kids.length ? this.kids.map((k) => k.textContent).join("") : this._text; }
  set textContent(v) { this.kids = []; this._text = String(v); }
  get innerHTML() { return this._html; }
  set innerHTML(v) { this._html = String(v); }
  get src() { return this.attrs.src ?? ""; }
  set src(v) { this.attrs.src = String(v); }
  removeAttribute(n) { delete this.attrs[n]; }
  appendChild(k) { this.kids.push(k); return k; }
  addEventListener() {}
  closest() { return this.cell; }
}

const IDS = ["hero", "portrait", "champion-name", "mode-tag", "kda-text", "kda-ratio",
  "grade-badge", "result-badge", "hero-score", "hero-score-value", "hero-score-tier",
  "cs", "cs-per-min", "kp", "vision", "tank-dmg", "damage", "healing", "kp-bench",
  "dmg-bench", "meta", "tc-table", "tc-ally-list", "tc-enemy-list", "tc-ally-result",
  "tc-enemy-result", "tc-pending"];

let seq = 0;

// A fresh module instance on a stubbed page. Each request is held in
// p.asks[n] and answered by the test; a timer runs only through p.fire().
async function page() {
  const els = {};
  for (const id of IDS) els[`hpgr-${id}`] = new El(id);
  els["hpgr-meta"].textContent = "loading...";
  els["hpgr-tc-pending"].textContent = PENDING;
  for (const id of ["kp-bench", "dmg-bench"]) {
    els[`hpgr-${id}`].cell = new El("cell");
    els[`hpgr-${id}`].cell.dataset.tt = "base";
  }
  const p = { asks: [], timers: [], on: {} };
  p.el = (id) => els[`hpgr-${id}`];
  const names = ["document", "fetch", "setTimeout", "clearTimeout"];
  const saved = Object.fromEntries(names.map((k) => [k, globalThis[k]]));
  const savedWarn = console.warn;
  p.restore = () => { console.warn = savedWarn; Object.assign(globalThis, saved); };
  console.warn = () => {};
  globalThis.document = {
    getElementById: (id) => els[id] || null,
    createElement: (t) => new El(t),
    createTextNode: (t) => ({ textContent: t }),
    querySelector: () => null, querySelectorAll: () => [],
    addEventListener: (k, fn) => { (p.on[k] ||= []).push(fn); },
    dispatchEvent: () => {},
  };
  globalThis.setTimeout = (fn, ms) => {
    const t = { fn, ms, live: true }; p.timers.push(t); return t;
  };
  globalThis.clearTimeout = (t) => { if (t) t.live = false; };
  globalThis.fetch = (url, opts) => {
    if (!String(url).startsWith("/api/last-match")) return new Promise(() => {});
    const ask = { url: String(url), signal: opts && opts.signal };
    ask.done = new Promise((res, rej) => { ask.res = res; ask.rej = rej; });
    p.asks.push(ask);
    return ask.done;
  };
  const mod = await import(`./historical_pgr.js?t3113=${seq++}`);
  p.open = (ts) => mod.renderHistoricalPgr(ts);
  p.settle = async () => { for (let i = 0; i < 12; i++) await Promise.resolve(); };
  p.ok = async (n, body, status = 200) => {
    p.asks[n].res({ ok: status >= 200 && status < 300, status, body: null,
      json: async () => structuredClone(body) });
    await p.settle();
  };
  p.fail = async (n) => { p.asks[n].rej(new TypeError("Failed to fetch")); await p.settle(); };
  p.event = (k) => { for (const fn of p.on[k] || []) fn(); };
  p.fire = async () => {
    for (const t of p.timers.splice(0)) if (t.live) t.fn();
    await p.settle();
  };
  return p;
}

function with_page(name, fn) {
  test(name, async () => {
    const p = await page();
    try { await fn(p); } finally { p.restore(); }
  });
}

const champ = (p) => p.el("champion-name").textContent;
const meta = (p) => p.el("meta").textContent;

with_page("control: a whole answer paints the review", async (p) => {
  p.open(TS_A);
  await p.ok(0, answer("Orianna"));
  assert.strictEqual(champ(p), "Orianna");
  assert.match(meta(p), /^SR - .*archived match$/);
  assert.strictEqual(p.el("result-badge").textContent, "VICTORY");
  assert.strictEqual(p.el("tc-ally-result").textContent, "VICTORY");
  assert.strictEqual(p.el("tc-enemy-result").textContent, "DEFEAT");
  assert.match(p.el("tc-ally-list").innerHTML, /MVP - best on the winning side/);
  assert.match(p.el("tc-enemy-list").innerHTML, /SVP - best on the losing side/);
  assert.match(p.el("tc-ally-list").innerHTML, />3\/2\/4</);
  assert.strictEqual(p.el("tc-table").hidden, false);
  assert.strictEqual(p.el("tc-pending").hidden, true);
  assert.strictEqual(p.el("kp-bench").textContent, "HIGH - p50 50");
});

with_page("S144-T-3113: a late failure of a left match keeps the open one", async (p) => {
  p.open(TS_A);
  p.open(TS_B);
  await p.ok(1, answer("Ahri"));
  await p.fail(0);
  assert.strictEqual(champ(p), "Ahri");
  assert.match(meta(p), /archived match$/);
});

with_page("S144-T-3113: a late failure never ends the open match's own ask", async (p) => {
  p.open(TS_A);
  p.open(TS_B);
  await p.fail(0);
  assert.strictEqual(meta(p), "loading...");
  await p.ok(1, answer("Ahri"));
  assert.strictEqual(champ(p), "Ahri");
});

with_page("S144-T-3113: a late answer of a left match is dropped", async (p) => {
  p.open(TS_A);
  p.open(TS_B);
  await p.ok(1, answer("Ahri"));
  await p.ok(0, answer("Orianna"));
  assert.strictEqual(champ(p), "Ahri");
});

with_page("S144-T-3113: A, B, A - the first A failing late keeps the second", async (p) => {
  p.open(TS_A);
  p.open(TS_B);
  p.open(TS_A);
  assert.strictEqual(p.asks.length, 3);
  assert.strictEqual(p.asks[0].signal.aborted, true);
  assert.strictEqual(p.asks[1].signal.aborted, true);
  assert.strictEqual(p.asks[2].signal.aborted, false);
  await p.ok(2, answer("Orianna"));
  await p.fail(0);
  assert.strictEqual(champ(p), "Orianna");
});

with_page("S144-T-3113: the same match asked twice in flight is one request", async (p) => {
  p.open(TS_A);
  p.open(TS_A);
  assert.strictEqual(p.asks.length, 1);
  await p.ok(0, answer("Orianna"));
  assert.strictEqual(champ(p), "Orianna");
  p.open(TS_A);
  assert.strictEqual(p.asks.length, 2);
});

with_page("S144-T-3114: another match reads loading, not the previous review", async (p) => {
  p.open(TS_A);
  await p.ok(0, answer("Orianna"));
  p.open(TS_B);
  assert.strictEqual(champ(p), "-");
  assert.strictEqual(meta(p), "loading...");
  assert.strictEqual(p.el("tc-table").hidden, true);
  assert.strictEqual(p.el("tc-pending").textContent, "Loading the team roster...");
  p.event("rc:items-ready");
  assert.strictEqual(champ(p), "-");
  await p.ok(1, answer("Ahri", {}, { roster: [] }));
  assert.strictEqual(champ(p), "Ahri");
  assert.strictEqual(p.el("tc-pending").textContent, PENDING);
  assert.strictEqual(p.el("tc-pending").hidden, false);
});

for (const ev of ["rc:items-ready", "rc:lol-descriptions-ready", "rc:champs-ready",
  "rc:champ-aliases-ready"]) {
  with_page(`S144-T-3114: ${ev} never paints the previous match over a failure`, async (p) => {
    p.open(TS_A);
    await p.ok(0, answer("Orianna"));
    p.open(TS_B);
    await p.fail(1);
    p.event(ev);
    assert.strictEqual(champ(p), "-");
    assert.strictEqual(meta(p), "match unavailable - fetch failed");
  });
}

with_page("S144-T-3114: no match selected forgets the review and its request", async (p) => {
  p.open(TS_A);
  await p.ok(0, answer("Orianna"));
  p.open(TS_B);
  p.open("");
  await p.ok(1, answer("Ahri"));
  p.event("rc:champs-ready");
  assert.strictEqual(champ(p), "-");
  assert.strictEqual(meta(p), "match unavailable - no match selected");
});

with_page("control: an index event repaints the review on screen", async (p) => {
  p.open(TS_A);
  await p.ok(0, answer("Orianna"));
  p.el("champion-name").textContent = "x";
  p.event("rc:champs-ready");
  assert.strictEqual(champ(p), "Orianna");
});

with_page("S144-T-3115: the empty state drops everything the last match left", async (p) => {
  p.open(TS_A);
  await p.ok(0, answer("Orianna"));
  assert.ok(p.el("portrait").attrs.src);
  assert.match(p.el("kp-bench").cell.dataset.tt, /Compared with mid laners/);
  p.open(TS_B);
  await p.ok(1, { found: false, match: null });
  assert.strictEqual(meta(p), "match not found in history");
  assert.strictEqual(p.el("portrait").attrs.src, undefined);
  assert.strictEqual(p.el("portrait").alt, "");
  assert.strictEqual(p.el("grade-badge").dataset.grade, "");
  assert.strictEqual(p.el("hero").dataset.grade, "");
  for (const id of ["kp-bench", "dmg-bench"]) {
    assert.strictEqual(p.el(id).hidden, true, id);
    assert.strictEqual(p.el(id).textContent, "", id);
    assert.strictEqual(p.el(id).cls.size, 0, id);
    assert.strictEqual(p.el(id).cell.dataset.tt, "base", id);
  }
  assert.strictEqual(p.el("tc-pending").textContent,
    "Team roster unavailable - there is no match to show.");
});

const UNREAD = "match unavailable - the match could not be read";
for (const [what, body, status] of [
  ["a degraded 200", { found: false, match: null, error: "match_history.db missing" }, 200],
  ["a 400", { error: "match_ts must be a YYYY-MM-DD HH:MM:SS timestamp" }, 400],
  ["a 500", { error: "internal error - see logs" }, 500],
  ["a 500 with no error key", {}, 500],
  ["a 503 that says found", { found: true, match: { champion: "Zed" } }, 503],
  ["a null body", null, 200],
  ["a list body", [1], 200],
  ["found with no match", { found: true, match: null }, 200],
  ["found with a match that is text", { found: true, match: "x" }, 200],
]) {
  with_page(`S144-T-3116: ${what} reads a plain line`, async (p) => {
    p.open(TS_A);
    await p.ok(0, body, status);
    assert.strictEqual(meta(p), UNREAD);
    assert.strictEqual(champ(p), "-");
  });
}

with_page("S144-T-3116: a failed re-ask keeps the review on screen", async (p) => {
  p.open(TS_A);
  await p.ok(0, answer("Orianna"));
  p.open(TS_A);
  assert.strictEqual(champ(p), "Orianna");
  await p.fail(1);
  assert.strictEqual(champ(p), "Orianna");
  p.open(TS_A);
  await p.ok(2, { found: false, error: "internal error - see logs" });
  assert.strictEqual(champ(p), "Orianna");
  p.open(TS_A);
  await p.ok(3, { found: false, match: null });
  assert.strictEqual(meta(p), "match not found in history");
  p.event("rc:items-ready");
  assert.strictEqual(meta(p), "match not found in history");
});

with_page("S144-T-3116: an answer whose paint throws leaves no half review", async (p) => {
  p.open(TS_A);
  Object.defineProperty(p.el("tc-ally-list"), "innerHTML", {
    get: () => "", set: () => { throw new Error("paint"); } });
  await p.ok(0, answer("Orianna"));
  assert.strictEqual(meta(p), UNREAD);
  assert.strictEqual(champ(p), "-");
  p.event("rc:items-ready");
  assert.strictEqual(champ(p), "-");
});

with_page("S144-T-3117: roster entries that are not objects are skipped", async (p) => {
  p.open(TS_A);
  await p.ok(0, answer("Orianna", {}, { teams: [null, { team_id: 100, win: true }, 7],
    roster: [null, row(1, 100), 5, "x", row(6, 200)] }));
  assert.strictEqual(champ(p), "Orianna");
  assert.strictEqual((p.el("tc-ally-list").innerHTML.match(/<li/g) || []).length, 1);
  assert.strictEqual((p.el("tc-enemy-list").innerHTML.match(/<li/g) || []).length, 1);
  assert.strictEqual(p.el("hero-score").hidden, false);
});

for (const bad of [{}, "x", 7, [null]]) {
  with_page(`S144-T-3117: a roster of ${JSON.stringify(bad)} reads as none`, async (p) => {
    p.open(TS_A);
    await p.ok(0, answer("Orianna", {}, { roster: bad }));
    assert.strictEqual(champ(p), "Orianna");
    assert.match(meta(p), /archived match$/);
    assert.strictEqual(p.el("tc-table").hidden, true);
    assert.strictEqual(p.el("tc-pending").textContent, PENDING);
  });
}

with_page("S144-T-3117: a missing or junk count paints 0, never its own text", async (p) => {
  p.open(TS_A);
  await p.ok(0, answer("Orianna", {}, { roster: [
    row(1, 100, { kills: undefined, deaths: null, assists: "<b>", cs: "<i>", champ_level: {},
      game_name: { a: 1 }, tag_line: 5,
      items: "junk", team_id: 100 }),
    row(6, 200, { items: ["<u>", { a: 1 }, 0] })] }));
  const html = p.el("tc-ally-list").innerHTML + p.el("tc-enemy-list").innerHTML;
  assert.match(html, />0\/0\/0</);
  assert.match(html, />0 CS</);
  assert.doesNotMatch(html, /undefined|null|NaN|\[object|<b>|<i>|<u>|#5</);
});

with_page("S144-T-3117: with no team rows the roster's own result speaks", async (p) => {
  p.open(TS_A);
  await p.ok(0, answer("Orianna", {}, { teams: [] }));
  assert.strictEqual(p.el("tc-ally-result").textContent, "VICTORY");
  assert.strictEqual(p.el("tc-enemy-result").textContent, "DEFEAT");
  assert.match(p.el("tc-ally-list").innerHTML, /MVP/);
  assert.doesNotMatch(p.el("tc-ally-list").innerHTML, /SVP/);
});

with_page("S144-T-3117: an Arena team with no placement has no MVP or SVP", async (p) => {
  const duo = (sub, place) => ({ subteam_id: sub, subteam_placement: place });
  p.open(TS_A);
  await p.ok(0, answer("Orianna", { mode: "ARENA" }, { queue_id: 1700, game_mode: "CHERRY",
    roster: [row(1, 100, duo(1, 0)), row(2, 100, duo(1, 0)), row(6, 200, duo(2, 0))] }));
  assert.strictEqual(p.el("tc-ally-result").textContent, "-");
  assert.doesNotMatch(p.el("tc-ally-list").innerHTML, /MVP|SVP/);
  p.open(TS_B);
  await p.ok(1, answer("Orianna", { mode: "ARENA" }, { queue_id: 1700, game_mode: "CHERRY",
    roster: [row(1, 100, duo(1, 2)), row(6, 200, duo(2, 1))] }));
  assert.match(p.el("tc-ally-list").innerHTML, /SVP/);
  assert.match(p.el("tc-enemy-list").innerHTML, /MVP/);
});

// A row recovered from Match-V5 (tools/recover_match_via_match_v5.py) carries
// no team id the enrichment reads and no team rows, so both teams land on one
// side: that side has no one result to claim.
with_page("S144-T-3117: a side holding winners and losers claims no result", async (p) => {
  p.open(TS_A);
  await p.ok(0, answer("Orianna", {}, { teams: [], team_id: null, win: false, roster: [
    row(2, null, { win: true }), row(1, null, { win: false }), row(6, null, { win: true })] }));
  assert.strictEqual(p.el("result-badge").textContent, "DEFEAT");
  assert.strictEqual(p.el("tc-ally-result").textContent, "-");
  assert.strictEqual(p.el("tc-ally-result").dataset.result, "");
  assert.doesNotMatch(p.el("tc-ally-list").innerHTML, /MVP|SVP/);
});

with_page("S144-T-3117: a side with no known result has no MVP or SVP", async (p) => {
  p.open(TS_A);
  await p.ok(0, answer("Orianna", {}, { teams: "junk",
    roster: [row(1, 100, { win: null }), row(6, 200, { win: undefined })] }));
  assert.strictEqual(p.el("tc-ally-result").textContent, "-");
  assert.strictEqual(p.el("tc-enemy-result").textContent, "-");
  const html = p.el("tc-ally-list").innerHTML + p.el("tc-enemy-list").innerHTML;
  assert.doesNotMatch(html, /MVP|SVP/);
  assert.match(html, /#1</);
});

with_page("S144-T-3118: a request that never answers is given up", async (p) => {
  p.open(TS_A);
  const live = p.timers.filter((t) => t.live);
  assert.strictEqual(live.length, 1);
  assert.strictEqual(live[0].ms, 30000);
  await p.fire();
  assert.strictEqual(p.asks[0].signal.aborted, true);
  assert.strictEqual(meta(p), "match unavailable - fetch failed");
  await p.ok(0, answer("Orianna"));
  assert.strictEqual(champ(p), "-");
  p.open(TS_A);
  assert.strictEqual(p.asks.length, 2);
  await p.ok(1, answer("Orianna"));
  assert.strictEqual(champ(p), "Orianna");
  assert.strictEqual(p.timers.filter((t) => t.live).length, 0);
});
