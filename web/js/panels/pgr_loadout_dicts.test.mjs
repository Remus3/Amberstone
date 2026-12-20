// web/js/panels/pgr_loadout_dicts.test.mjs
//
// S144-U-444: the Post Game Review LOADOUT card (#pgr-loadout-mount,
// pgr_loadout.js) fetches two patch-stable dictionaries -
// /api/dictionary/runes (rune icons + names) and /api/dictionary/augments
// (Arena augment icons + names). The routes answer 404 / 500 on a missing or
// unreadable file (dashboard/routes_dictionary.py), and the dashboard can be
// mid-restart when the Post Game Review auto-opens at game end.
//
// MEASURED on the prior module (this file, red):
//   - a failed dictionary (non-2xx, network error, non-JSON, a body of the
//     wrong shape) was cached as an empty dictionary for the page's life:
//     every later render painted the rune row as unnamed blank boxes (and
//     dropped the Arena augment row) until a page reload, and never asked
//     again;
//   - a dictionary request that never answered held the card for good: the
//     card was never painted, not even its summoner-spell row, which needs
//     no dictionary;
//   - a render that hid the card (no match found) while the dictionaries
//     were loading was painted over by the older match once they landed.
//
// Now: a failed dictionary is not kept; it is asked again on a render after
// _DICT_FAIL_TTL_MS (no re-request inside that window), a request with no
// answer after _DICT_TIMEOUT_MS is aborted and counts as failed (the card
// paints without it), concurrent renders share one request, a good
// dictionary is kept for the page's life, and only the latest render paints.

import test from "node:test";
import assert from "node:assert";

function escText(v) {
  return String(v).replace(/&/g, "&amp;").replace(/</g, "&lt;")
    .replace(/>/g, "&gt;");
}

const MOUNT = { innerHTML: "", hidden: true, removeAttribute() {} };

globalThis.document = {
  createElement: () => {
    let t = "";
    return {
      dataset: {}, style: {}, children: [],
      appendChild() {}, addEventListener() {}, setAttribute() {},
      set textContent(v) { t = String(v); },
      get innerHTML() { return escText(t); },
    };
  },
  getElementById: (id) => (id === "pgr-loadout-mount" ? MOUNT : null),
  querySelector: () => null,
  querySelectorAll: () => [],
  addEventListener: () => {},
  dispatchEvent: () => {},
};

// Every non-dictionary fetch (the items index loaders) never answers.
const DICT = { runes: null, augments: null };
const CALLS = { runes: 0, augments: 0 };
const SIGNALS = { runes: [], augments: [] };
globalThis.fetch = (url, opts) => {
  const u = String(url);
  const kind = u === "/api/dictionary/runes" ? "runes"
    : u === "/api/dictionary/augments" ? "augments" : null;
  if (!kind) return new Promise(() => {});
  CALLS[kind] += 1;
  SIGNALS[kind].push(opts && opts.signal);
  return DICT[kind]();
};

// Each test takes a FRESH module instance (a query string is a new module
// URL), so no dictionary cache leaks between tests.
let instance = 0;
let renderPgrLoadout = null;
const TIMEOUT_MS = 15 * 1000;
const FAIL_TTL_MS = 30 * 1000;
const __test = { _DICT_TIMEOUT_MS: TIMEOUT_MS, _DICT_FAIL_TTL_MS: FAIL_TTL_MS };

const realSetTimeout = globalThis.setTimeout;
const realClearTimeout = globalThis.clearTimeout;
const realNow = Date.now;
let clock = 1_000_000;
let timers = [];

function installClock() {
  Date.now = () => clock;
  globalThis.setTimeout = (cb, ms, ...a) => {
    if (ms === __test._DICT_TIMEOUT_MS) {
      const t = { cb, ms, cleared: false };
      timers.push(t);
      return t;
    }
    return realSetTimeout(cb, ms, ...a);
  };
  globalThis.clearTimeout = (t) => {
    if (t && typeof t === "object" && "cleared" in t) {
      t.cleared = true;
      return;
    }
    realClearTimeout(t);
  };
}

test.after(() => {
  Date.now = realNow;
  globalThis.setTimeout = realSetTimeout;
  globalThis.clearTimeout = realClearTimeout;
});

async function settle() {
  for (let i = 0; i < 8; i++) await new Promise((r) => realSetTimeout(r, 0));
}

const RUNE_TREES = [{
  id: 8000, name: "Precision", icon: "perk-images/Styles/7201_Precision.png",
  slots: [{ runes: [{ id: 8021, name: "Fleet Footwork",
    icon: "perk-images/Styles/Precision/FleetFootwork/FleetFootwork.png" }] },
  { runes: [{ id: 8009, name: "Presence of Mind",
    icon: "perk-images/Styles/Precision/PresenceOfMind/PresenceOfMind.png" }] }],
}];
const AUGS = { ok: true, augments: {
  "17": { name: "Witchful Thinking", icon_url: "/icons/augments/17.png",
          rarity: "kSilver" },
} };

const good = (body) => () => Promise.resolve({ ok: true, status: 200,
  json: async () => body });
const hang = () => new Promise(() => {});

const FAILURES = {
  "500": () => Promise.resolve({ ok: false, status: 500,
    json: async () => ({ error: "read failed" }) }),
  "404": () => Promise.resolve({ ok: false, status: 404,
    json: async () => ({ error: "missing" }) }),
  "network error": () => Promise.reject(new TypeError("Failed to fetch")),
  "200 non-JSON": () => Promise.resolve({ ok: true, status: 200,
    json: async () => { throw new SyntaxError("Unexpected token <"); } }),
  "200 JSON null": good(null),
  "200 JSON object": good({ error: "not a tree list" }),
  "200 JSON text": good("ok"),
};

const SR = { found: true, match: { champion: "Jinx", mode: "ARAM", enriched: {
  runes: { keystone: 8021, primary: [8021, 8009], secondary: [],
           sub_style: 8200 },
  spell1_id: 4, spell2_id: 32,
} } };
const ARENA = { found: true, match: { champion: "Lux", mode: "CHERRY",
  enriched: { arena_augments: [17, 0, 0, 0], spell1_id: 4, spell2_id: 0 } } };

async function reset() {
  instance += 1;
  ({ renderPgrLoadout } = await import(`./pgr_loadout.js?i=${instance}`));
  clock = 1_000_000;
  timers = [];
  installClock();
  CALLS.runes = 0;
  CALLS.augments = 0;
  SIGNALS.runes = [];
  SIGNALS.augments = [];
  MOUNT.innerHTML = "";
  MOUNT.hidden = true;
  DICT.runes = good(RUNE_TREES);
  DICT.augments = good(AUGS);
}

test("the module's timeout and back-off are the ones this file drives", async () => {
  const mod = await import("./pgr_loadout.js");
  assert.strictEqual(mod.__test._DICT_TIMEOUT_MS, TIMEOUT_MS);
  assert.strictEqual(mod.__test._DICT_FAIL_TTL_MS, FAIL_TTL_MS);
});

test("a failed rune dictionary is asked again after the back-off and its icons paint", async () => {
  for (const [label, answer] of Object.entries(FAILURES)) {
    await reset();
    DICT.runes = answer;
    renderPgrLoadout(SR);
    await settle();
    assert.strictEqual(CALLS.runes, 1, label);
    assert.strictEqual(MOUNT.hidden, false, `${label}: the card still paints`);
    assert.ok(MOUNT.innerHTML.includes("pld-spell"), `${label}: spells paint`);
    assert.ok(!MOUNT.innerHTML.includes("Fleet Footwork"), label);
    DICT.runes = good(RUNE_TREES);
    clock += __test._DICT_FAIL_TTL_MS;
    renderPgrLoadout(SR);
    await settle();
    assert.strictEqual(CALLS.runes, 2, `${label}: re-asked after the back-off`);
    assert.ok(MOUNT.innerHTML.includes('alt="Fleet Footwork"'),
      `${label}: the rune icon paints once the dictionary lands`);
  }
});

test("inside the back-off a render does not re-request a failed dictionary", async () => {
  await reset();
  DICT.runes = FAILURES["500"];
  renderPgrLoadout(SR);
  await settle();
  clock += __test._DICT_FAIL_TTL_MS - 1;
  renderPgrLoadout(SR);
  renderPgrLoadout(SR);
  await settle();
  assert.strictEqual(CALLS.runes, 1);
  assert.strictEqual(MOUNT.hidden, false);
  assert.ok(MOUNT.innerHTML.includes("pld-spell"));
});

test("a failed augment dictionary is asked again and the Arena augment row paints", async () => {
  await reset();
  DICT.augments = FAILURES["network error"];
  renderPgrLoadout(ARENA);
  await settle();
  assert.strictEqual(CALLS.augments, 1);
  assert.ok(!MOUNT.innerHTML.includes("Witchful Thinking"));
  DICT.augments = good(AUGS);
  clock += __test._DICT_FAIL_TTL_MS;
  renderPgrLoadout(ARENA);
  await settle();
  assert.strictEqual(CALLS.augments, 2);
  assert.ok(MOUNT.innerHTML.includes("Witchful Thinking"));
});

test("an augment body whose table is not an object is a failure, not an empty dictionary", async () => {
  for (const body of [{ ok: true, augments: [] }, { ok: true, augments: "x" },
    [], null]) {
    await reset();
    DICT.augments = good(body);
    renderPgrLoadout(ARENA);
    await settle();
    DICT.augments = good(AUGS);
    clock += __test._DICT_FAIL_TTL_MS;
    renderPgrLoadout(ARENA);
    await settle();
    assert.strictEqual(CALLS.augments, 2, JSON.stringify(body));
    assert.ok(MOUNT.innerHTML.includes("Witchful Thinking"), JSON.stringify(body));
  }
});

test("a dictionary request with no answer is aborted after the timeout and the card paints", async () => {
  await reset();
  DICT.runes = hang;
  renderPgrLoadout(SR);
  await settle();
  const t = timers.find((x) => x.ms === __test._DICT_TIMEOUT_MS && !x.cleared);
  assert.ok(t, "the runes request carries a timeout");
  t.cb();
  await settle();
  assert.strictEqual(MOUNT.hidden, false, "the card paints without the runes");
  assert.ok(MOUNT.innerHTML.includes("pld-spell"));
  const sig = SIGNALS.runes[0];
  assert.ok(sig && sig.aborted, "the hung request is aborted");
  // It is a failure: re-asked after the back-off, not before.
  DICT.runes = good(RUNE_TREES);
  renderPgrLoadout(SR);
  await settle();
  assert.strictEqual(CALLS.runes, 1);
  clock += __test._DICT_FAIL_TTL_MS;
  renderPgrLoadout(SR);
  await settle();
  assert.strictEqual(CALLS.runes, 2);
  assert.ok(MOUNT.innerHTML.includes('alt="Fleet Footwork"'));
});

test("an answer landing after its timeout does not land", async () => {
  await reset();
  let release;
  DICT.runes = () => new Promise((r) => { release = r; });
  renderPgrLoadout(SR);
  await settle();
  timers.find((x) => x.ms === __test._DICT_TIMEOUT_MS && !x.cleared).cb();
  await settle();
  release({ ok: true, status: 200, json: async () => RUNE_TREES });
  await settle();
  assert.ok(!MOUNT.innerHTML.includes("Fleet Footwork"),
    "the timed-out request does not fill the dictionary");
});

test("renders while a dictionary is loading share one request", async () => {
  await reset();
  let release;
  DICT.runes = () => new Promise((r) => { release = r; });
  renderPgrLoadout(SR);
  renderPgrLoadout(SR);
  renderPgrLoadout(SR);
  await settle();
  assert.strictEqual(CALLS.runes, 1);
  assert.strictEqual(CALLS.augments, 1);
  release({ ok: true, status: 200, json: async () => RUNE_TREES });
  await settle();
  assert.ok(MOUNT.innerHTML.includes('alt="Fleet Footwork"'));
  const live = timers.filter((x) => !x.cleared);
  assert.strictEqual(live.length, 0, "a settled request clears its timer");
});

test("a good dictionary is kept: later renders do not fetch it", async () => {
  await reset();
  renderPgrLoadout(SR);
  await settle();
  clock += 10 * __test._DICT_FAIL_TTL_MS;
  renderPgrLoadout(SR);
  renderPgrLoadout(ARENA);
  await settle();
  assert.strictEqual(CALLS.runes, 1);
  assert.strictEqual(CALLS.augments, 1);
  assert.ok(MOUNT.innerHTML.includes("Witchful Thinking"));
});

test("only the latest render paints: a hide during the load is not undone", async () => {
  await reset();
  let release;
  DICT.runes = () => new Promise((r) => { release = r; });
  renderPgrLoadout(SR);
  await settle();
  renderPgrLoadout({ found: false });
  assert.strictEqual(MOUNT.hidden, true);
  release({ ok: true, status: 200, json: async () => RUNE_TREES });
  await settle();
  assert.strictEqual(MOUNT.hidden, true, "the older match is not painted back");
  assert.strictEqual(MOUNT.innerHTML, "");
});

test("only the latest render paints: the newer match wins", async () => {
  await reset();
  let release;
  DICT.runes = () => new Promise((r) => { release = r; });
  renderPgrLoadout(SR);
  await settle();
  renderPgrLoadout(ARENA);
  release({ ok: true, status: 200, json: async () => RUNE_TREES });
  await settle();
  assert.ok(MOUNT.innerHTML.includes("Lux"), "the newer match is painted");
  assert.ok(!MOUNT.innerHTML.includes("Jinx"));
});
