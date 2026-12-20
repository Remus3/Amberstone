// web/js/panels/threat_donut_true_audit.test.mjs
//
// S144-T-2992 (true-audit): what the THREATS strip's damage-mix donut caches,
// asks for and paints. Red on the prior module:
//
//   - the cache key held only champion + items, so a mix computed at one level
//     or mode was drawn for another for up to 60 s (Ahri with one item is
//     100% AD at level 1 and 44% AD at level 11);
//   - a level past 18 went out as it was, and the route answers 400 to it, so
//     every donut read "?"; more than six items, or an id that is not a whole
//     number, did the same;
//   - any object passed as a mix: {} painted "AD 0% / AP 0%" as if measured,
//     and a share past 1 or a text share painted nonsense;
//   - a cached mix stamped in the future (the clock stepped back) was trusted
//     until the clock caught up;
//   - a mix one minute old was thrown away before its refresh was asked, so a
//     repaint blanked a good donut, and a failed refresh left "?" in its place;
//   - the cache never dropped an entry nobody read again.
//
// document, fetch, the clock and the timers are stubbed; no network.

import test from "node:test";
import assert from "node:assert";
import { renderThreatDonut, _internal } from "./threat_donut.js";

class El {
  constructor() {
    this.children = [];
    this.attrs = {};
    this.style = {};
    this.className = "";
    this.isConnected = true;
    const has = () => this.className.split(" ").filter(Boolean);
    this.classList = {
      add: (c) => { if (!has().includes(c)) this.className = [...has(), c].join(" "); },
      remove: (...cs) => { this.className = has().filter((x) => !cs.includes(x)).join(" "); },
    };
  }
  get firstChild() { return this.children[0] || null; }
  appendChild(c) { this.children.push(c); return c; }
  removeChild(c) { this.children.splice(this.children.indexOf(c), 1); return c; }
  setAttribute(k, v) { this.attrs[k] = String(v); }
}
globalThis.document = { createElement: () => new El(), createElementNS: () => new El() };

const MIX = { physical: 0.6, magical: 0.3, true: 0.1, on_hit: 0 };
const MIX_2 = { physical: 0.2, magical: 0.7, true: 0, on_hit: 0.1 };
const WORDS = "Damage mix: AD 60% / AP 30% / true 10% / on-hit 0%";
const WORDS_2 = "Damage mix: AD 20% / AP 70% / true 0% / on-hit 10%";
const LOADING = "Damage mix: computing";
const FAILED = "Damage mix: unavailable";
const NO_ITEMS = "Damage mix: no items yet";

const flush = async () => { for (let i = 0; i < 12; i += 1) await Promise.resolve(); };
const ok = (mix) => ({ ok: true, mix });

// One test: a mocked clock, and a fetch that answers from `reply` (a body, or
// null for a 500). Each test uses its own champion, so no key is shared.
function rig(t, reply) {
  t.mock.timers.enable({ apis: ["setTimeout", "Date"], now: 1_700_000_000_000 });
  const r = { urls: [], reply };
  globalThis.fetch = async (url) => {
    r.urls.push(new URL(String(url), "http://stub.invalid").searchParams);
    const body = typeof r.reply === "function" ? r.reply(r.urls.length) : r.reply;
    return { ok: body !== null, json: async () => body };
  };
  r.draw = (champ, items, opts) => renderThreatDonut(new El(), champ, items, opts);
  r.step = async (ms) => { t.mock.timers.tick(ms); await flush(); };
  return r;
}
const words = (w) => w.attrs["aria-label"];

// ---- the cache key ---------------------------------------------------------

test("a mix computed at another level is not drawn for this one", async (t) => {
  const r = rig(t, (n) => ok(n === 1 ? MIX : MIX_2));
  r.draw("KeyLevel", ["3089"], { level: 1, mode: "SR" });
  await flush();
  const w = r.draw("KeyLevel", ["3089"], { level: 11, mode: "SR" });
  assert.strictEqual(words(w), LOADING);
  await flush();
  assert.strictEqual(words(w), WORDS_2);
  assert.deepStrictEqual(r.urls.map((u) => u.get("level")), ["1", "11"]);
});

test("a mix computed in another mode is not drawn for this one", async (t) => {
  const r = rig(t, (n) => ok(n === 1 ? MIX : MIX_2));
  r.draw("KeyMode", ["3089"], { level: 11, mode: "SR" });
  await flush();
  const w = r.draw("KeyMode", ["3089"], { level: 11, mode: "ARAM" });
  await flush();
  assert.strictEqual(words(w), WORDS_2);
  assert.deepStrictEqual(r.urls.map((u) => u.get("mode")), ["SR", "ARAM"]);
});

test("the same champion, items, level and mode in any item order ask once", async (t) => {
  const r = rig(t, ok(MIX));
  r.draw("KeySame", ["3089", "3157"], { level: 11, mode: "SR" });
  await flush();
  const w = r.draw("KeySame", [3157, "3089"], { level: "11", mode: "SR" });
  assert.strictEqual(words(w), WORDS);
  assert.strictEqual(r.urls.length, 1);
});

// ---- what is asked ---------------------------------------------------------

const LEVELS = [
  [1, "1"], [18, "18"], [19, "18"], [20, "18"], [30, "18"], [7.9, "7"], ["6", "6"],
  [0, "11"], [-3, "11"], [0.5, "11"], [NaN, "11"], [Infinity, "11"], [1e10, "18"],
  [true, "11"], [[9], "11"], ["x", "11"], ["", "11"], [null, "11"], [undefined, "11"],
];
for (const [level, want] of LEVELS) {
  test(`level ${JSON.stringify(level) ?? "undefined"} (${typeof level}) asks for ${want}`, async (t) => {
    const r = rig(t, ok(MIX));
    r.draw(`Level${LEVELS.findIndex((x) => x[0] === level || (x[0] !== x[0] && level !== level))}`,
      ["3089"], { level, mode: "SR" });
    await flush();
    assert.strictEqual(r.urls[0].get("level"), want);
  });
}

test("no opts, or a mode that is not text, asks for level 11 SR", async (t) => {
  const r = rig(t, ok(MIX));
  r.draw("OptsNone", ["3089"]);
  r.draw("OptsObj", ["3089"], { mode: {} });
  r.draw("OptsBlank", ["3089"], { mode: " " });
  await flush();
  assert.deepStrictEqual(r.urls.map((u) => [u.get("level"), u.get("mode")]),
    [["11", "SR"], ["11", "SR"], ["11", "SR"]]);
});

test("an id that is not a whole positive number is left out of the ask", async (t) => {
  const r = rig(t, ok(MIX));
  r.draw("ItemsJunk", ["3089", [3071], {}, null, "x", "0", 0, -5, 1.5, true, "123456789", " 3157 "], {});
  await flush();
  assert.strictEqual(r.urls[0].get("items"), "3089,3157");
});

test("a list with no usable id is the no-items tile and asks nothing", async (t) => {
  const r = rig(t, ok(MIX));
  for (const items of [[], ["0"], [{}], [null, "x"], "3089", null]) {
    assert.strictEqual(words(r.draw("ItemsNone", items, {})), NO_ITEMS);
  }
  await flush();
  assert.strictEqual(r.urls.length, 0);
});

test("at most six items are asked for, the first six; duplicates count", async (t) => {
  const r = rig(t, ok(MIX));
  r.draw("ItemsMany", ["1036", "1036", "3089", "3157", "3071", "3047", "1001"], {});
  await flush();
  assert.strictEqual(r.urls[0].get("items"), "1036,1036,3047,3071,3089,3157");
});

// ---- what counts as a mix --------------------------------------------------

const JUNK = {
  "no mix": undefined,
  "an array": [0.5, 0.5, 0, 0],
  "an empty object": {},
  "a missing share": { physical: 0.7, magical: 0.3, true: 0 },
  "a text share": { ...MIX, physical: "0.6" },
  "a null share": { ...MIX, on_hit: null },
  "a true share": { physical: true, magical: 0, true: 0, on_hit: 0 },
  "a negative share": { ...MIX, on_hit: -0.2 },
  "a share past 1": { physical: 60, magical: 30, true: 10, on_hit: 0 },
  "shares that pass 1 together": { physical: 0.9, magical: 0.9, true: 0, on_hit: 0 },
};
for (const [name, mix] of Object.entries(JUNK)) {
  test(`${name} is a failed answer, never a painted mix`, async (t) => {
    const r = rig(t, ok(mix));
    const w = r.draw(`Junk ${name}`, ["3089"], {});
    await flush();
    assert.strictEqual(words(w), FAILED);
    assert.match(w.className, /threat-donut-empty/);
  });
}

test("the route's own shapes are answers: a rounded sum and an all-zero mix", async (t) => {
  const third = { physical: 0.333334, magical: 0.333334, true: 0.333334, on_hit: 0 };
  const zero = { physical: 0, magical: 0, true: 0, on_hit: 0 };
  const r = rig(t, (n) => ok(n === 1 ? third : zero));
  const a = r.draw("GoodRounded", ["3089"], {});
  await flush();
  const b = r.draw("GoodZero", ["3089"], {});
  await flush();
  assert.strictEqual(words(a), "Damage mix: AD 33% / AP 33% / true 33% / on-hit 0%");
  assert.strictEqual(words(b), "Damage mix: AD 0% / AP 0% / true 0% / on-hit 0%");
});

// ---- refreshing an old mix -------------------------------------------------

test("an old mix stays drawn while it is asked again, then the new one lands", async (t) => {
  const r = rig(t, (n) => ok(n === 1 ? MIX : MIX_2));
  r.draw("OldGood", ["3089"], {});
  await flush();
  await r.step(59_000);
  r.draw("OldGood", ["3089"], {});
  assert.strictEqual(r.urls.length, 1, "asked again while still fresh");
  await r.step(2_000);
  const w = r.draw("OldGood", ["3089"], {});
  assert.strictEqual(words(w), WORDS);
  assert.strictEqual(w.className, "threat-donut");
  assert.strictEqual(r.urls.length, 2);
  await flush();
  assert.strictEqual(words(w), WORDS_2);
});

for (const [name, bad] of [["a 500", null], ["a junk mix", ok({})]]) {
  test(`${name} never replaces an old good mix, and the module asks again`, async (t) => {
    const r = rig(t, (n) => (n === 2 ? bad : ok(n === 1 ? MIX : MIX_2)));
    const champ = `OldBad ${name}`;
    r.draw(champ, ["3089"], {});
    await flush();
    await r.step(61_000);
    const w = r.draw(champ, ["3089"], {});
    await flush();
    assert.strictEqual(words(w), WORDS);
    const again = r.draw(champ, ["3089"], {});
    assert.strictEqual(words(again), WORDS, "a repaint inside the back-off blanked it");
    assert.strictEqual(r.urls.length, 2);
    await r.step(15_200);
    assert.strictEqual(r.urls.length, 3);
    assert.strictEqual(words(w), WORDS_2);
    assert.strictEqual(words(again), WORDS_2);
  });
}

test("a mix stamped in the future is asked again", async (t) => {
  const r = rig(t, (n) => ok(n === 1 ? MIX : MIX_2));
  r.draw("Future", ["3089"], {});
  await flush();
  t.mock.timers.setTime(1_700_000_000_000 - 3_600_000);
  const w = r.draw("Future", ["3089"], {});
  assert.strictEqual(r.urls.length, 2);
  await flush();
  assert.strictEqual(words(w), WORDS_2);
});

// ---- the cache is bounded --------------------------------------------------

test("the cache keeps the newest mixes and drops the oldest past its cap", async (t) => {
  rig(t, ok(MIX));
  const cap = _internal.cacheMax;
  assert.ok(Number.isInteger(cap) && cap >= 10, `cap ${cap}`);
  for (let i = 0; i < cap + 5; i += 1) _internal.writeCache(`cap:${i}`, MIX);
  assert.strictEqual(_internal.cacheSize(), cap);
  assert.strictEqual(_internal.readCache("cap:4"), null);
  assert.ok(_internal.readCache("cap:5"));
  // A rewrite is the newest again, not the next to go.
  _internal.writeCache("cap:5", MIX_2);
  _internal.writeCache("cap:new", MIX);
  assert.ok(_internal.readCache("cap:5"));
  assert.strictEqual(_internal.readCache("cap:6"), null);
});

// ---- a tile that left the page ---------------------------------------------

test("a failed key whose tiles left the page is not asked again on its own", async (t) => {
  const r = rig(t, null);
  const before = _internal.askCount();
  const w = r.draw("Gone", ["3089"], {});
  await flush();
  assert.strictEqual(_internal.askCount(), before + 1);
  w.isConnected = false;
  await r.step(15_200);
  assert.strictEqual(r.urls.length, 1);
  assert.strictEqual(_internal.askCount(), before, "the ask outlived its tiles");
  r.reply = ok(MIX);
  // Two tiles on one key: both wait on the one request, neither reads failed.
  const back = r.draw("Gone", ["3089"], {});
  const twin = r.draw("Gone", ["3089"], {});
  assert.strictEqual(words(back), LOADING);
  assert.strictEqual(words(twin), LOADING);
  await flush();
  assert.strictEqual(words(back), WORDS);
  assert.strictEqual(words(twin), WORDS);
  assert.strictEqual(r.urls.length, 2);
  assert.strictEqual(_internal.askCount(), before, "the ask outlived its answer");
});

test("an answered key no longer counts as failed once its mix is dropped", async (t) => {
  const r = rig(t, (n) => (n === 1 ? null : ok(MIX)));
  r.draw("Healed", ["3089"], {});
  await flush();
  await r.step(15_200);
  assert.strictEqual(r.urls.length, 2);
  for (let i = 0; i < _internal.cacheMax; i += 1) _internal.writeCache(`heal:${i}`, MIX);
  r.draw("Healed", ["3089"], {});
  assert.strictEqual(words(r.draw("Healed", ["3089"], {})), LOADING);
});
