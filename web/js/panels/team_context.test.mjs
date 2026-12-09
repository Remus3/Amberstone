// web/js/panels/team_context.test.mjs
//
// S144-T-848..857: true-audit of the champ-select TEAM CONTEXT panel
// (web/js/panels/team_context.js). The rendered Chromium harness
// (tests/snapshot_panels/test_team_context_mount.py,
// test_team_context_rate_limited.py) covers the mount and the friendly
// rate-limit copy on a well-formed payload; these drive renderTeamContext
// under node against a minimal fake DOM so the malformed-payload,
// icon-resolution and repaint branches are pinned too.
//
// Why a malformed payload matters: web/js/main.js calls
// renderTeamContext(st) and THEN renderScreenRead(st) inside one try at all
// three /api/state ingest sites, so a throw here also silenced the
// screen-read panel on every tick for as long as the bad payload stood.
//
// CHAMPS is an exported mutable singleton, so the tests seed it directly.
// ASCII only. Run with `node --test`.

import test from "node:test";
import assert from "node:assert";
import { readFileSync } from "node:fs";

import { CHAMPS } from "../lib/items_index.js";
import { renderTeamContext } from "./team_context.js";

// ---------------------------------------------------------------- fake DOM

// Tag strip for the fake textContent (CodeQL alert 116). The old
// .replace(/<[^>]*>/g, "") left an UNTERMINATED tag in place ("x<script"
// stayed "x<script"). A one-pass scanner drops everything from a "<" to the
// next ">" - or to the end when no ">" follows - so no "<" survives. On the
// well-formed markup the panel renders it yields exactly what the regex did.
function stripTags(html) {
  let out = "";
  let inTag = false;
  for (const ch of String(html)) {
    if (inTag) {
      if (ch === ">") inTag = false;
    } else if (ch === "<") {
      inTag = true;
    } else {
      out += ch;
    }
  }
  return out;
}

test("fake DOM stripTags leaves no tag opener behind", () => {
  assert.strictEqual(stripTags("<p>x</p>"), "x");
  assert.strictEqual(stripTags("<<b>b>"), "b>");
  assert.strictEqual(stripTags("x<script"), "x");
  assert.strictEqual(stripTags("a<scr<b>ipt>b"), "aipt>b");
});

class FakeClassList {
  constructor(el) { this.el = el; }
  _list() { return String(this.el.className || "").split(/\s+/).filter(Boolean); }
  add(...names) {
    const s = new Set(this._list());
    for (const n of names) s.add(n);
    this.el.className = [...s].join(" ");
  }
  remove(...names) {
    this.el.className = this._list().filter((n) => !names.includes(n)).join(" ");
  }
  contains(n) { return this._list().includes(n); }
}

class FakeEl {
  constructor(tag) {
    this.tagName = String(tag).toUpperCase();
    this.children = [];
    this.className = "";
    this.dataset = {};
    this.hidden = false;
    this.style = {};
    this.title = "";
    this.attrs = {};
    this.listeners = {};
    this.classList = new FakeClassList(this);
    this._text = "";
    this._html = "";
  }
  appendChild(c) { this.children.push(c); c.parentNode = this; return c; }
  replaceChildren(...cs) {
    this.children = []; this._text = ""; this._html = "";
    for (const c of cs) this.appendChild(c);
  }
  set textContent(v) { this.children = []; this._html = ""; this._text = String(v); }
  get textContent() {
    const own = this._html ? stripTags(this._html) : this._text;
    return own + this.children.map((c) => c.textContent).join("");
  }
  set innerHTML(v) { this.children = []; this._text = ""; this._html = String(v); }
  get innerHTML() { return this._html; }
  setAttribute(k, v) { this.attrs[k] = String(v); }
  getAttribute(k) { return k in this.attrs ? this.attrs[k] : null; }
  addEventListener(type, fn) { (this.listeners[type] ||= []).push(fn); }
  all(cls) {
    const out = [];
    const walk = (el) => {
      for (const c of el.children) {
        if (c.classList.contains(cls)) out.push(c);
        walk(c);
      }
    };
    walk(this);
    return out;
  }
  one(cls) { return this.all(cls)[0] || null; }
}

function installDom() {
  const ids = {};
  for (const id of ["cs-team-context-block", "tc-status", "tc-allies", "tc-enemies"]) {
    ids[id] = new FakeEl("div");
  }
  globalThis.document = {
    getElementById: (id) => ids[id] || null,
    createElement: (tag) => new FakeEl(tag),
  };
  return ids;
}

// The icon's image URL whether it is a real <img> child or (pre-fix) an
// innerHTML string.
function iconImg(slot) {
  const icon = slot.one("tc-slot-icon");
  const img = icon.children.find((c) => c.tagName === "IMG");
  if (img) return { src: img.src, alt: img.alt, el: img, html: icon.innerHTML };
  const m = /src="([^"]*)"/.exec(icon.innerHTML);
  return {
    src: m ? m[1].replace(/&amp;/g, "&") : "",
    alt: "",
    el: null,
    html: icon.innerHTML,
  };
}

// ---------------------------------------------------------------- fixtures

let _seedN = 0;
function seedChamps() {
  CHAMPS.byName = { kaisa: "Kaisa", drmundo: "DrMundo", jinx: "Jinx", thresh: "Thresh" };
  CHAMPS.byId = {};
  _seedN += 1;
  CHAMPS.version = `16.22.${_seedN}`;
  CHAMPS.ready = true;
}

function emptyChamps() {
  CHAMPS.byName = {};
  CHAMPS.byId = {};
  CHAMPS.version = "16.22.1";
  CHAMPS.ready = false;
}

function entry(extra) {
  return Object.assign({
    puuid: "puuid-synthetic",
    summoner_name: "Kestrel",
    team_id: 100,
    locked_champion: "Jinx",
    rank: "PLATINUM IV 47 LP",
    mastery_on_locked: 287000,
    w_l_streak_7: [4, 3],
    mains: ["Jinx", "Lux", "Ezreal", "Ahri"],
    win_rate_recent: 0.55,
  }, extra || {});
}

let _refresh = 0;
function stateWith(tc, phase) {
  return { lcu: { phase: phase || "ChampSelect" }, coach: { team_context: tc } };
}
function tcWith(allies, extra) {
  _refresh += 1;
  return Object.assign({
    allies,
    enemies: [],
    refreshed_at: `2026-11-11T12:00:${String(_refresh % 60).padStart(2, "0")}+00:00`,
    partial: false,
    queue_id: 450,
  }, extra || {});
}

function allySlots(ids) { return ids["tc-allies"].all("tc-slot"); }

// ------------------------------------------------------ characterization

test("hidden outside ChampSelect", () => {
  const ids = installDom();
  renderTeamContext(stateWith(tcWith([entry()]), "InProgress"));
  assert.strictEqual(ids["cs-team-context-block"].hidden, true);
  assert.strictEqual(allySlots(ids).length, 0);
});

test("a well-formed payload paints five slots per side and the ready status", () => {
  seedChamps();
  const ids = installDom();
  renderTeamContext(stateWith(tcWith([entry()])));
  assert.strictEqual(ids["cs-team-context-block"].hidden, false);
  const slots = allySlots(ids);
  assert.strictEqual(slots.length, 5);
  assert.strictEqual(ids["tc-enemies"].all("tc-slot").length, 5);
  const s = slots[0];
  assert.strictEqual(s.one("tc-slot-name").textContent, "Kestrel");
  assert.strictEqual(s.one("tc-slot-rank").textContent, "PLATINUM IV 47 LP");
  assert.strictEqual(s.one("tc-slot-champ").textContent, "Jinx");
  assert.strictEqual(s.one("tc-slot-mastery").textContent, "287k m");
  assert.strictEqual(s.one("tc-slot-mains").textContent, "mains: Jinx, Lux, Ezreal");
  assert.strictEqual(s.one("tc-slot-wr").textContent, "55% wr");
  assert.strictEqual(s.one("tc-slot-streak").textContent, "4W 3L");
  assert.ok(iconImg(s).src.endsWith("/img/champion/Jinx.png"), iconImg(s).src);
  // The padded slots are skeletons.
  assert.ok(slots[4].one("tc-slot-name").classList.contains("skel"));
  assert.strictEqual(slots[4].one("tc-slot-name").textContent, "-");
  assert.ok(ids["tc-status"].textContent.startsWith("ready"));
  assert.ok(ids["tc-status"].textContent.includes("queue 450"));
});

test("ranked queues blank the summoner name at the render layer", () => {
  seedChamps();
  for (const q of [420, 440, "420"]) {
    const ids = installDom();
    renderTeamContext(stateWith(tcWith([entry()], { queue_id: q })));
    const name = allySlots(ids)[0].one("tc-slot-name");
    assert.strictEqual(name.textContent, "Jinx", `queue ${q}`);
    assert.ok(name.classList.contains("skel"));
    assert.ok(ids["tc-status"].textContent.includes("names hidden"));
  }
  const ids = installDom();
  renderTeamContext(stateWith(tcWith([entry()], { queue_id: 400 })));
  assert.strictEqual(allySlots(ids)[0].one("tc-slot-name").textContent, "Kestrel");
});

test("rate-limited rows read as throttled, never as no data", () => {
  seedChamps();
  let ids = installDom();
  renderTeamContext(stateWith(tcWith(
    [entry({ rank: "", riot_status: "rate_limited" })], { partial: true })));
  assert.strictEqual(allySlots(ids)[0].one("tc-slot-rank").textContent, "rate limited");
  assert.ok(ids["tc-status"].textContent.startsWith("Riot API rate limited - retrying"));
  assert.ok(ids["tc-status"].classList.contains("tc-status-rl"));
  ids = installDom();
  renderTeamContext(stateWith(tcWith(
    [entry({ rank: "", riot_status: "rate_limited" })], { partial: false })));
  assert.ok(ids["tc-status"].textContent.startsWith(
    "Riot API rate limited - some data unavailable"));
});

test("an identical poll does not repaint (idempotent)", () => {
  seedChamps();
  const ids = installDom();
  const st = stateWith(tcWith([entry()]));
  renderTeamContext(st);
  const first = allySlots(ids)[0];
  renderTeamContext(st);
  assert.strictEqual(allySlots(ids)[0], first);
});

test("no payload paints the waiting placeholders once", () => {
  const ids = installDom();
  renderTeamContext(stateWith(null));
  assert.strictEqual(ids["cs-team-context-block"].hidden, false);
  assert.strictEqual(ids["tc-status"].textContent, "waiting for enrichment...");
  assert.strictEqual(allySlots(ids).length, 5);
  const first = allySlots(ids)[0];
  renderTeamContext(stateWith(null));
  assert.strictEqual(allySlots(ids)[0], first);
});

// ------------------------------------------------------------- findings

test("S144-T-848: the icon uses the DDragon id, not the display name", () => {
  seedChamps();
  const ids = installDom();
  renderTeamContext(stateWith(tcWith([
    entry({ locked_champion: "Kai'Sa" }),
    entry({ locked_champion: "Dr. Mundo" }),
  ])));
  const slots = allySlots(ids);
  assert.ok(iconImg(slots[0]).src.endsWith("/img/champion/Kaisa.png"), iconImg(slots[0]).src);
  assert.ok(iconImg(slots[1]).src.endsWith("/img/champion/DrMundo.png"), iconImg(slots[1]).src);
  // The display name still labels the slot.
  assert.strictEqual(slots[0].one("tc-slot-champ").textContent, "Kai'Sa");
});

test("S144-T-848: an unresolved name is URL-encoded, never raw in the path", () => {
  emptyChamps();
  const ids = installDom();
  renderTeamContext(stateWith(tcWith([
    entry({ locked_champion: "Nunu & Willump" }),
    entry({ locked_champion: "../../api/command?x=1#" }),
  ])));
  const slots = allySlots(ids);
  const a = iconImg(slots[0]).src;
  assert.ok(a.endsWith("/img/champion/Nunu%20%26%20Willump.png"), a);
  const b = iconImg(slots[1]).src;
  assert.ok(b.startsWith("/data/ddragon/"), b);
  assert.ok(!b.includes("../") && !b.includes("?") && !b.includes("#"), b);
});

test("S144-T-849: icons repaint once the champion index lands", () => {
  emptyChamps();
  const ids = installDom();
  const st = stateWith(tcWith([entry({ locked_champion: "Kai'Sa" })]));
  renderTeamContext(st);
  assert.ok(!iconImg(allySlots(ids)[0]).src.endsWith("/Kaisa.png"));
  seedChamps();
  renderTeamContext(st);  // the same payload, the index is now loaded
  assert.ok(iconImg(allySlots(ids)[0]).src.endsWith("/img/champion/Kaisa.png"),
            iconImg(allySlots(ids)[0]).src);
});

test("S144-T-850: junk roster entries never throw and render as skeletons", () => {
  seedChamps();
  const ids = installDom();
  assert.doesNotThrow(() => renderTeamContext(stateWith(tcWith(
    [null, 7, "Jinx", [1, 2], undefined]))));
  const slots = allySlots(ids);
  assert.strictEqual(slots.length, 5);
  for (const s of slots) {
    assert.strictEqual(s.one("tc-slot-name").textContent, "-");
    assert.strictEqual(s.one("tc-slot-mains").textContent, "mains: -");
  }
});

test("S144-T-850: a non-array roster never throws and pads five placeholders", () => {
  seedChamps();
  for (const roster of ["abcdef", { 0: entry() }, 5, true]) {
    const ids = installDom();
    assert.doesNotThrow(() => renderTeamContext(stateWith(tcWith(roster, { enemies: roster }))),
                        JSON.stringify(roster));
    assert.strictEqual(allySlots(ids).length, 5, JSON.stringify(roster));
    assert.strictEqual(ids["tc-enemies"].all("tc-slot").length, 5);
  }
});

test("S144-T-851: a non-list mains never throws; only text mains are shown", () => {
  seedChamps();
  let ids = installDom();
  assert.doesNotThrow(() => renderTeamContext(stateWith(tcWith([entry({ mains: "Ahri" })]))));
  assert.strictEqual(allySlots(ids)[0].one("tc-slot-mains").textContent, "mains: -");
  ids = installDom();
  renderTeamContext(stateWith(tcWith([entry({ mains: [null, {}, "Ahri", 3, "", "Lux"] })])));
  assert.strictEqual(allySlots(ids)[0].one("tc-slot-mains").textContent, "mains: Ahri, Lux");
});

test("S144-T-852: out-of-range numbers are not rendered as data", () => {
  seedChamps();
  const ids = installDom();
  renderTeamContext(stateWith(tcWith([
    entry({ win_rate_recent: 55, mastery_on_locked: Infinity, w_l_streak_7: "43" }),
    entry({ win_rate_recent: "0.5", mastery_on_locked: "5000", w_l_streak_7: [{}, {}] }),
    entry({ win_rate_recent: -0.2, mastery_on_locked: -10, w_l_streak_7: [-1, 2.5] }),
    entry({ win_rate_recent: 1, mastery_on_locked: 999, w_l_streak_7: [7, 0] }),
  ])));
  const slots = allySlots(ids);
  for (const s of slots.slice(0, 3)) {
    assert.strictEqual(s.one("tc-slot-wr"), null, s.textContent);
    assert.strictEqual(s.one("tc-slot-mastery"), null, s.textContent);
    assert.strictEqual(s.one("tc-slot-streak"), null, s.textContent);
  }
  // In-range edges still render.
  assert.strictEqual(slots[3].one("tc-slot-wr").textContent, "100% wr");
  assert.strictEqual(slots[3].one("tc-slot-mastery").textContent, "999 m");
  assert.strictEqual(slots[3].one("tc-slot-streak").textContent, "7W 0L");
});

test("S144-T-852: the 7-game streak needs two non-negative integers", () => {
  seedChamps();
  for (const st of [["3", "4"], [1.5, 2], [-1, 2], [2, -1], [NaN, 1], [1],
                    { 0: 4, 1: 3, length: 2 }]) {
    const ids = installDom();
    renderTeamContext(stateWith(tcWith([entry({ w_l_streak_7: st })])));
    assert.strictEqual(allySlots(ids)[0].one("tc-slot-streak"), null, JSON.stringify(st));
  }
  const ids = installDom();
  renderTeamContext(stateWith(tcWith([entry({ w_l_streak_7: [0, 7] })])));
  assert.strictEqual(allySlots(ids)[0].one("tc-slot-streak").textContent, "0W 7L");
});

test("S144-T-853: non-text name, rank and champion never render as [object Object]", () => {
  seedChamps();
  const ids = installDom();
  renderTeamContext(stateWith(tcWith([
    entry({ summoner_name: { a: 1 }, rank: ["GOLD"], locked_champion: { id: 1 } }),
  ])));
  const s = allySlots(ids)[0];
  assert.ok(!s.textContent.includes("[object"), s.textContent);
  assert.strictEqual(s.one("tc-slot-name").textContent, "-");
  assert.strictEqual(s.one("tc-slot-rank").textContent, "-");
  assert.strictEqual(s.one("tc-slot-champ"), null);
  assert.ok(!iconImg(s).src.includes("object"), iconImg(s).src);
});

test("S144-T-854: a non-object team_context is treated as no payload, not ready", () => {
  seedChamps();
  for (const tc of ["x", true, 5, []]) {
    const ids = installDom();
    assert.doesNotThrow(() => renderTeamContext(stateWith(tc)));
    assert.strictEqual(ids["tc-status"].textContent, "waiting for enrichment...",
                       JSON.stringify(tc));
  }
});

test("S144-T-855: the icon is a real img element with no inline handler", () => {
  seedChamps();
  const ids = installDom();
  renderTeamContext(stateWith(tcWith([entry()])));
  const icon = allySlots(ids)[0].one("tc-slot-icon");
  assert.ok(!/onerror/i.test(icon.innerHTML), icon.innerHTML);
  const img = icon.children.find((c) => c.tagName === "IMG");
  assert.ok(img, "icon has an <img> child");
  assert.strictEqual(img.alt, "Jinx");
  // A failed load hides the image.
  assert.ok((img.listeners.error || []).length === 1);
  img.listeners.error[0].call(img, {});
  assert.strictEqual(img.style.display, "none");
});

test("S144-T-856: the status line and the module source are 7-bit ASCII", () => {
  seedChamps();
  const ids = installDom();
  renderTeamContext(stateWith(tcWith([entry()], { queue_id: 420 })));
  const status = ids["tc-status"].textContent;
  assert.ok(/^[\x20-\x7e]*$/.test(status), JSON.stringify(status));
  assert.ok(status.includes("names hidden"));
  const src = readFileSync(new URL("./team_context.js", import.meta.url), "utf8");
  assert.ok(/^[\x00-\x7f]*$/.test(src), "team_context.js carries a non-ASCII byte");
});

test("S144-T-857: the ranked gate never blanks less than the legacy `| 0` coercion", () => {
  seedChamps();
  for (const q of [420.5, 2 ** 32 + 440, [420], " 440 "]) {
    const ids = installDom();
    renderTeamContext(stateWith(tcWith([entry()], { queue_id: q })));
    const name = allySlots(ids)[0].one("tc-slot-name");
    assert.strictEqual(name.textContent, "Jinx", JSON.stringify(q));
    assert.ok(ids["tc-status"].textContent.includes("names hidden"), JSON.stringify(q));
  }
});

test("S144-T-857: a junk queue id is never echoed into the status line", () => {
  seedChamps();
  for (const q of [{ a: 1 }, "abc", -3, 1.5e300]) {
    const ids = installDom();
    renderTeamContext(stateWith(tcWith([entry()], { queue_id: q })));
    const status = ids["tc-status"].textContent;
    assert.ok(!status.includes("queue"), `${JSON.stringify(q)} -> ${status}`);
  }
});
