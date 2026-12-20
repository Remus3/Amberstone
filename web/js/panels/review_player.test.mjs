// web/js/panels/review_player.test.mjs
//
// True-audit of review_player.js (the DOM half of the S5 Replay video lane;
// the logic half is review_player_model.test.mjs). dev.js _replayLoadMatch
// calls loadReviewPlayer twice per pick: (id, null) on the click, then
// (id, team) once the match payload lands.
//
// MEASURED on the prior module (this file, red):
//   - S144-T-3097: a recordings request that failed, never answered, or said
//     "no video yet" was final for that match: picking the row again (what
//     the Replay meta line tells the operator to do) asked nothing;
//   - S144-T-3098: a failed cost request was retried only by accident of the
//     team being reset to null, a second pick dropped the known team (so a
//     cost reply landing in that window emptied the lane), and a corrected
//     team with the same number of moments kept the other team's moments;
//   - S144-T-3099: leaving the Replay view left the recording playing, with
//     sound and no visible control (the hotkeys stand down off-view);
//   - S144-T-3100: a recording the browser cannot open left a dead player
//     on the page, and a cost event without a type read "(...) ()".

import test from "node:test";
import assert from "node:assert";

const REC = {
  has_video: true, video_url: "/api/recordings/m1/video",
  game_time_offset_s: 10,
  bookmarks: [
    { name: "ChampionKill", game_time: 100, video_time: 110, own_death: true },
    { name: "DragonKill", game_time: 400, video_time: 410 },
  ],
};
const WPA = {
  ok: true,
  events: [
    { game_time: 100, wpa: -0.10, type: "CHAMPION_KILL" },
    { game_time: 300, wpa: 0.20, type: "BUILDING_KILL" },
  ],
};

class El {
  constructor(tag) {
    this.tagName = String(tag).toUpperCase();
    this.attrs = {}; this.children = []; this.dataset = {}; this.style = {};
    this.listeners = {}; this.hidden = false; this.rects = 1;
    this.clientWidth = 600; this.textContent = "";
    const cls = new Set();
    this.classList = {
      toggle: (c, on) => { if (on) cls.add(c); else cls.delete(c); },
      contains: (c) => cls.has(c),
    };
  }
  getAttribute(k) { return k in this.attrs ? this.attrs[k] : null; }
  setAttribute(k, v) { this.attrs[k] = String(v); }
  hasAttribute(k) { return k in this.attrs; }
  removeAttribute(k) { delete this.attrs[k]; }
  addEventListener(t, fn) { (this.listeners[t] ||= []).push(fn); }
  fire(t, ev = {}) { for (const fn of this.listeners[t] || []) fn(ev); }
  appendChild(c) { this.children.push(c); return c; }
  replaceChildren(...n) {
    this.children = n.flatMap((c) => (c.tagName === "#FRAG" ? c.children : [c]));
  }
  getClientRects() { return { length: this.hidden ? 0 : this.rects }; }
}

class Video extends El {
  constructor() {
    super("video");
    this.paused = true; this.duration = NaN; this.currentTime = 0;
    this.readyState = 0; this.error = null; this.pauses = 0;
  }
  set src(v) { this.attrs.src = String(v); }
  get src() { return this.attrs.src || ""; }
  play() { this.paused = false; return Promise.resolve(); }
  pause() { this.paused = true; this.pauses += 1; }
  load() { this.readyState = 0; this.duration = NaN; }
}

let instance = 0;

// A fresh module (its state is module-private), DOM and fetch per test.
// answer(url, n) returns the reply for the n-th call of that url's route.
async function setup(answer) {
  const els = {
    "replay-video-section": new El("div"),
    "replay-video": new Video(),
    "replay-video-lane": new El("div"),
    "replay-video-cost": new El("div"),
  };
  els["replay-video-section"].hidden = true;
  els["replay-video-cost"].hidden = true;
  globalThis.document = {
    body: { dataset: {} }, activeElement: null, pictureInPictureElement: null,
    getElementById: (id) => els[id] || null,
    createElement: (t) => new El(t),
    createDocumentFragment: () => new El("#frag"),
    querySelectorAll: () => [],
    addEventListener: () => {},
  };
  const calls = { rec: 0, wpa: 0, signals: [] };
  globalThis.fetch = (url, opts) => {
    const kind = String(url).startsWith("/api/recordings/") ? "rec" : "wpa";
    calls[kind] += 1;
    calls.signals.push(opts && opts.signal);
    return answer(kind, calls[kind], String(url), opts);
  };
  instance += 1;
  const mod = await import(`./review_player.js?case=${instance}`);
  return {
    load: mod.loadReviewPlayer, calls,
    sec: els["replay-video-section"], video: els["replay-video"],
    lane: els["replay-video-lane"], cost: els["replay-video-cost"],
  };
}

const json = (body, ok = true) => Promise.resolve({ ok, json: () => Promise.resolve(body) });
const fail = () => json({ ok: false }, false);
const good = (kind) => json(kind === "rec" ? REC : WPA);

async function settle() {
  for (let i = 0; i < 5; i++) await new Promise((r) => setTimeout(r, 0));
}

function metadata(v, duration = 1800) {
  v.duration = duration; v.readyState = 1; v.fire("loadedmetadata");
}

// One pick as dev.js makes it: the click, then the team with the payload.
async function pick(h, id, team) {
  h.load(id, null);
  await settle();
  h.load(id, team);
  await settle();
}

const costLabels = (h) => h.cost.children.map((b) => b.title);

test("control: one pick shows the recording, its markers and the cost lane", async () => {
  const h = await setup(good);
  await pick(h, "m1", 100);
  metadata(h.video);
  assert.equal(h.sec.hidden, false);
  assert.equal(h.video.src, REC.video_url);
  assert.equal(h.video.currentTime, 8);
  assert.equal(h.lane.children.length, 2);
  assert.deepEqual(costLabels(h), ["01:50 -10% win chance (champion kill)"]);
  assert.deepEqual([h.calls.rec, h.calls.wpa], [1, 1]);
});

for (const [name, bad] of [
  ["a 503", fail],
  ["a network error", () => Promise.reject(new TypeError("down"))],
  ["a synchronous throw", () => { throw new TypeError("down"); }],
  ["no video yet", () => json({ has_video: false, video_url: null })],
  ["a body that is not an object", () => json(null)],
]) {
  test(`S144-T-3097: picking the match again after ${name} asks again`, async () => {
    const h = await setup((k, n) => (k === "rec" && n === 1 ? bad() : good(k)));
    await pick(h, "m1", 100);
    assert.equal(h.sec.hidden, true);
    assert.equal(h.calls.rec, 1, "the team arriving is not a new pick");
    await pick(h, "m1", 100);
    assert.equal(h.calls.rec, 2);
    assert.equal(h.sec.hidden, false);
  });
}

test("S144-T-3097: a pick while the request is in flight does not ask twice", async () => {
  let answer;
  const h = await setup((k) => (k === "rec"
    ? new Promise((r) => { answer = r; }) : good(k)));
  await pick(h, "m1", 100);
  await pick(h, "m1", 100);
  assert.equal(h.calls.rec, 1);
  answer({ ok: true, json: () => Promise.resolve(REC) });
  await settle();
  assert.equal(h.sec.hidden, false);
});

test("S144-T-3097: a request that never answers is aborted, then askable", async (t) => {
  t.mock.timers.enable({ apis: ["setTimeout"] });
  const flush = async () => { for (let i = 0; i < 20; i++) await Promise.resolve(); };
  const h = await setup((k, n, url, opts) => (k === "rec" && n === 1
    ? new Promise((_, rej) => {
      opts.signal.addEventListener("abort", () => rej(new Error("aborted")));
    }) : good(k)));
  h.load("m1", null);
  await flush();
  t.mock.timers.tick(60_000);
  await flush();
  assert.equal(h.calls.signals[0].aborted, true);
  h.load("m1", null);
  await flush();
  assert.equal(h.calls.rec, 2);
  assert.equal(h.sec.hidden, false);
});

test("S144-T-3097: a late reply for the previous match changes nothing", async () => {
  let answer;
  const h = await setup((k, n, url) => (k === "rec" && url.includes("m1")
    ? new Promise((r) => { answer = r; })
    : k === "rec" ? fail() : good(k)));
  await pick(h, "m1", 100);
  await pick(h, "m2", 100);
  answer({ ok: true, json: () => Promise.resolve(REC) });
  await settle();
  assert.equal(h.sec.hidden, true);
  // and the older request's settle did not free or block the newer match.
  await pick(h, "m2", 100);
  assert.equal(h.calls.rec, 3);
});

test("S144-T-3097: a ui_mock page never asks, however often it is picked", async () => {
  const h = await setup(good);
  globalThis.document.body.dataset.uiMock = "1";
  await pick(h, "m1", 100);
  await pick(h, "m1", 100);
  assert.equal(h.calls.rec, 0);
});

test("S144-T-3098: a failed cost request is asked again on the next pick", async () => {
  const h = await setup((k, n) => (k === "wpa" && n === 1 ? fail() : good(k)));
  await pick(h, "m1", 100);
  metadata(h.video);
  assert.equal(h.cost.hidden, true);
  await pick(h, "m1", 100);
  assert.equal(h.calls.wpa, 2);
  assert.equal(h.cost.hidden, false);
});

test("S144-T-3098: a second pick keeps the team and the loaded cost lane", async () => {
  const h = await setup(good);
  await pick(h, "m1", 100);
  metadata(h.video);
  const before = h.cost.children[0];
  await pick(h, "m1", 100);
  assert.equal(h.calls.wpa, 1, "a loaded cost lane was asked for again");
  assert.equal(h.cost.children[0], before, "the cost lane was rebuilt");
});

test("S144-T-3098: a cost reply landing between the two calls of a pick is kept", async () => {
  let answer;
  const h = await setup((k) => (k === "wpa"
    ? new Promise((r) => { answer = r; }) : good(k)));
  await pick(h, "m1", 100);
  metadata(h.video);
  h.load("m1", null);
  answer({ ok: true, json: () => Promise.resolve(WPA) });
  await settle();
  assert.equal(h.cost.hidden, false);
  assert.equal(h.cost.children.length, 1);
});

test("S144-T-3098: a cost request left in flight does not block the next match", async () => {
  const h = await setup((k, n) => (k === "wpa" && n === 1
    ? new Promise(() => {}) : good(k)));
  await pick(h, "m1", 100);
  await pick(h, "m2", 100);
  metadata(h.video);
  assert.equal(h.calls.wpa, 2);
  assert.equal(h.cost.hidden, false);
});

test("S144-T-3098: a corrected team repaints the cost lane for that team", async () => {
  const h = await setup(good);
  await pick(h, "m1", 100);
  metadata(h.video);
  h.load("m1", 200);
  await settle();
  assert.deepEqual(costLabels(h), ["05:10 -20% win chance (building kill)"]);
});

test("S144-T-3098: a corrected team whose request fails shows no moments", async () => {
  const h = await setup((k, n) => (k === "wpa" && n === 2 ? fail() : good(k)));
  await pick(h, "m1", 100);
  metadata(h.video);
  h.load("m1", 200);
  await settle();
  assert.equal(h.cost.hidden, true, "the other team's moments stayed");
});

test("S144-T-3099: the recording pauses once its view is no longer shown", async () => {
  const h = await setup(good);
  await pick(h, "m1", 100);
  metadata(h.video);
  h.video.play();
  h.video.fire("timeupdate");
  assert.equal(h.video.paused, false, "a shown recording was paused");
  h.sec.rects = 0;
  h.video.fire("timeupdate");
  assert.equal(h.video.paused, true);
  h.video.fire("timeupdate");
  assert.equal(h.video.pauses, 1, "an already paused video was paused again");
});

test("S144-T-3099: a picture-in-picture recording keeps playing off-view", async () => {
  const h = await setup(good);
  await pick(h, "m1", 100);
  metadata(h.video);
  h.video.play();
  h.sec.rects = 0;
  globalThis.document.pictureInPictureElement = h.video;
  h.video.fire("timeupdate");
  assert.equal(h.video.paused, false);
});

test("S144-T-3100: a recording that cannot be opened hides, and can be picked again", async (t) => {
  t.mock.method(console, "warn", () => {});
  const h = await setup(good);
  await pick(h, "m1", 100);
  h.video.error = { code: 4 };
  h.video.fire("error");
  assert.equal(h.sec.hidden, true);
  assert.equal(h.video.getAttribute("src"), null);
  h.video.error = null;
  await pick(h, "m1", 100);
  metadata(h.video);
  assert.equal(h.sec.hidden, false);
  assert.equal(h.lane.children.length, 2);
  assert.equal(h.cost.children.length, 1);
});

test("S144-T-3100: an error after the recording opened leaves the player up", async (t) => {
  t.mock.method(console, "warn", () => {});
  const h = await setup(good);
  await pick(h, "m1", 100);
  metadata(h.video);
  h.video.error = { code: 2 };
  h.video.fire("error");
  assert.equal(h.sec.hidden, false);
});

test("S144-T-3100: a cost event without a type has no empty brackets", async () => {
  const h = await setup((k) => (k === "rec" ? good(k)
    : json({ events: [{ game_time: 100, wpa: -0.1 }] })));
  await pick(h, "m1", 100);
  metadata(h.video);
  assert.deepEqual(costLabels(h), ["01:50 -10% win chance"]);
});
