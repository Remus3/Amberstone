// web/js/panels/overlay_ds_controls_resolve.test.mjs
//
// S144-T-2989 (true-audit): what the overlay fight-model pane resolves and
// what it writes into its fields. Red on the prior module:
//
//   - a champion whose display name is not its DDragon id (Wukong, Nunu &
//     Willump, Renata Glasc) never resolved, so those players got no fight
//     model at all in game;
//   - the resolved armor / MR went into the input markup unescaped, and
//     anything at all went into the placeholder;
//   - a strip rebuilt while a knob was overridden wrote the override as the
//     "auto" value, so clearing the field read "auto 200";
//   - the auto values were refreshed only when the rows repainted, so two
//     answers that paint the same kept the first one's resists;
//   - a rank tier picked in another window (the Post Game Review page) left
//     the pane's Benchmark rank select on the old tier.
//
// fetch is stubbed; nothing touches the network.

import test from "node:test";
import assert from "node:assert";
import { readFileSync } from "node:fs";

const read = (p) => JSON.parse(
  readFileSync(new URL("../../data/" + p, import.meta.url), "utf8"));
const CHAMP_INDEX = read("champions_index.json");
const ALIASES = read("champion_aliases.json");

// items_index.js loads its maps at import: serve the two real champion files.
globalThis.document = { dispatchEvent() {}, getElementById: () => null };
globalThis.fetch = async (url) => {
  const u = String(url);
  const body = u.includes("champions_index") ? CHAMP_INDEX
    : u.includes("champion_aliases") ? ALIASES : null;
  return { ok: body !== null, status: body ? 200 : 404, json: async () => body };
};

const store = new Map();
const storageFns = [];
globalThis.localStorage = {
  getItem: (k) => (store.has(k) ? store.get(k) : null),
  setItem: (k, v) => { store.set(k, String(v)); },
};
globalThis.window = {
  addEventListener(type, fn) { if (type === "storage") storageFns.push(fn); },
  dispatchEvent() {},
};

const { CHAMPS } = await import("../lib/items_index.js");
const { _resetDsKnobs } = await import("./ds_knobs.js");
const {
  renderOverlayDsControls, _resetOverlayDsControls, __test,
} = await import("./overlay_ds_controls.js");

async function settle() {
  for (let i = 0; i < 5; i++) await new Promise((r) => setTimeout(r, 0));
}
await settle();
assert.ok(CHAMPS.ready, "the champion index must have loaded");

const FIELDS = ["ovds-armor", "ovds-mr", "ovds-budget", "ovds-flen"];

function el(id) {
  const attrs = {};
  const fns = {};
  return {
    id, hidden: true, innerHTML: "", value: "", placeholder: "",
    setAttribute(k, v) { attrs[k] = String(v); },
    removeAttribute(k) { delete attrs[k]; },
    getAttribute(k) { return k in attrs ? attrs[k] : null; },
    addEventListener(t, fn) { (fns[t] ||= []).push(fn); },
    fire(t) { for (const fn of fns[t] || []) fn(); },
    querySelector() { return null; },
    querySelectorAll() { return []; },
  };
}

// The pane. Writing the strip markup rebuilds its four fields from it, the
// way a browser would. `scaffold` true lets the module mount the settings.
function dom({ scaffold = false } = {}) {
  const pane = el("am-pane-ovds");
  const body = el("ovds-body");
  const rows = el("ovds-rows");
  const rank = el("ovset-rank-tier");
  const fields = {};
  const wrap = el("ovds-knobwrap");
  let html = "";
  Object.defineProperty(wrap, "innerHTML", {
    get: () => html,
    set(v) {
      html = v;
      for (const id of FIELDS) {
        delete fields[id];
        const m = new RegExp(`id="${id}"[^>]*? value="([^"]*)" placeholder="([^"]*)"`)
          .exec(v);
        if (m) {
          fields[id] = el(id);
          fields[id].value = m[1];
          fields[id].placeholder = m[2];
        }
      }
    },
  });
  if (!scaffold) body.setAttribute("data-ovds-init", "1");
  body.querySelector = (sel) => {
    if (sel === "#ovds-knobwrap") return wrap;
    if (sel === "#ovds-rows") return rows;
    if (sel === "#ovset-rank-tier") return rank;
    return fields[sel.slice(1)] || null;
  };
  globalThis.document = {
    body: { dataset: { shell: "overlay" } },
    activeElement: null,
    dispatchEvent() {},
    getElementById: (id) => (
      id === "am-pane-ovds" ? pane : id === "ovds-body" ? body : null),
  };
  return { pane, body, wrap, rows, fields, rank };
}

function answer(knobs, name = "Infinity Edge") {
  return {
    ok: true, knobs,
    rows: [{ item_id: "3031", name, delta_dps: 20, gold: 3400 }],
  };
}

// Serves reply(url params) for every knobs request; records the params.
function serve(reply) {
  const asked = [];
  globalThis.fetch = async (url) => {
    const q = new URL(String(url), "http://x").searchParams;
    asked.push(q);
    return { ok: true, status: 200, json: async () => reply(q) };
  };
  return asked;
}

const SR = { mode: "sr" };
const ME = (over = {}) => ({ champion: "Jinx", level: 11, items: [], ...over });

function reset() {
  _resetDsKnobs();
  _resetOverlayDsControls();
  store.clear();
}

test.afterEach(reset);

// --- the champion -----------------------------------------------------------

test("every champion's display name and id resolve to its DDragon id", () => {
  const ids = Object.values(CHAMP_INDEX.byId);
  assert.ok(ids.length > 150, String(ids.length));
  for (const id of ids) {
    assert.strictEqual(__test._canonicalChamp(id), id);
    const shown = CHAMP_INDEX.nameById[id];
    assert.strictEqual(__test._canonicalChamp(shown), id, shown);
  }
});

test("an unknown or blank name resolves to nothing", () => {
  for (const v of ["", null, undefined, "Unknown", "constructor", "?", {}]) {
    assert.strictEqual(__test._canonicalChamp(v), "", String(v));
  }
});

for (const [shown, id] of [["Wukong", "MonkeyKing"], ["Nunu & Willump", "Nunu"],
                           ["Renata Glasc", "Renata"]]) {
  test(`${shown} gets a fight model, asked for as ${id}`, async () => {
    const d = dom();
    const asked = serve(() => answer({ target_armor: 80, target_mr: 50 }));
    renderOverlayDsControls(ME({ champion: shown }), SR);
    await settle();
    assert.deepStrictEqual(asked.map((q) => q.get("champion")), [id]);
    assert.match(d.rows.innerHTML, /Infinity Edge/);
    assert.ok(d.fields["ovds-armor"], "the knob strip did not mount");
  });
}

// --- the resolved values ----------------------------------------------------

const JUNK = [
  '"><img src=x onerror=alert(1)>', "abc", "", true, {}, [], [5], null,
  { toString: null },
];

// Lands an answer, then rebuilds the strip from the cached one.
async function paintTwice(knobs) {
  const d = dom();
  serve(() => answer(knobs));
  renderOverlayDsControls(ME(), SR);
  await settle();
  const refreshed = [d.fields["ovds-armor"].placeholder,
                     d.fields["ovds-mr"].placeholder];
  d.body.removeAttribute("data-ovds-champ");
  renderOverlayDsControls(ME(), SR);
  const built = [d.fields["ovds-armor"].placeholder,
                 d.fields["ovds-mr"].placeholder];
  return { refreshed, built, html: d.wrap.innerHTML };
}

for (const bad of JUNK) {
  const label = bad && bad.toString === null ? "no toString" : JSON.stringify(bad);
  test(`a resolved value of ${label} is not written`, async () => {
    const r = await paintTwice({ target_armor: bad, target_mr: bad });
    assert.deepStrictEqual(r.refreshed, ["auto", "auto"]);
    assert.deepStrictEqual(r.built, ["auto", "auto"]);
    assert.ok(!r.html.includes("<img"), r.html);
  });
}

test("finite resolved values show, 0 and a numeric string included", async () => {
  for (const [a, m, want] of [[80, 52.5, ["auto 80", "auto 52.5"]],
                              [0, 0, ["auto 0", "auto 0"]],
                              ["80", " 52 ", ["auto 80", "auto 52"]]]) {
    reset();
    const r = await paintTwice({ target_armor: a, target_mr: m });
    assert.deepStrictEqual(r.refreshed, want);
    assert.deepStrictEqual(r.built, want);
  }
});

test("an override is never shown as the auto value", async () => {
  const d = dom();
  const asked = serve((q) => answer({
    target_armor: Number(q.get("target_armor") ?? 80),
    target_mr: Number(q.get("target_mr") ?? 50),
  }));
  renderOverlayDsControls(ME(), SR);
  await settle();
  d.fields["ovds-armor"].value = "200";
  d.fields["ovds-armor"].fire("input");
  renderOverlayDsControls(ME(), SR);
  await settle();
  assert.strictEqual(asked.at(-1).get("target_armor"), "200");
  d.body.removeAttribute("data-ovds-champ");   // the strip is rebuilt
  renderOverlayDsControls(ME(), SR);
  assert.strictEqual(d.fields["ovds-armor"].value, "200");
  assert.strictEqual(d.fields["ovds-armor"].placeholder, "auto");
  assert.strictEqual(d.fields["ovds-mr"].placeholder, "auto 50");
});

test("the auto values follow the answer when the rows paint the same", async () => {
  const d = dom();
  serve((q) => answer({ target_armor: 10 * Number(q.get("level")),
                        target_mr: 5 * Number(q.get("level")) }));
  for (const level of [11, 12]) {
    renderOverlayDsControls(ME({ level }), SR);
    await settle();
  }
  assert.strictEqual(d.fields["ovds-armor"].placeholder, "auto 120");
  // Back to an answer already held: the same rows, other resists.
  renderOverlayDsControls(ME({ level: 11 }), SR);
  assert.strictEqual(d.fields["ovds-armor"].placeholder, "auto 110");
  assert.strictEqual(d.fields["ovds-mr"].placeholder, "auto 55");
});

test("an unchanged tick writes neither the rows nor the auto values", async () => {
  const d = dom();
  serve(() => answer({ target_armor: 80, target_mr: 50 }));
  renderOverlayDsControls(ME(), SR);
  await settle();
  let writes = 0;
  for (const [node, prop] of [[d.rows, "innerHTML"],
                              [d.fields["ovds-armor"], "placeholder"],
                              [d.fields["ovds-mr"], "placeholder"]]) {
    let held = node[prop];
    Object.defineProperty(node, prop, {
      get: () => held, set(v) { held = v; writes += 1; },
    });
  }
  renderOverlayDsControls(ME(), SR);
  assert.strictEqual(writes, 0);
});

// --- the shared rank tier ---------------------------------------------------

function otherWindow(key, tier) {
  if (tier === null) store.delete("rc-pgr-rank-tier");
  else store.set("rc-pgr-rank-tier", tier);
  for (const fn of storageFns) fn({ key });
}

test("a rank tier picked in another window shows in the pane's select", () => {
  store.set("rc-pgr-rank-tier", "gold");
  const d = dom({ scaffold: true });
  renderOverlayDsControls({}, SR);
  assert.strictEqual(d.rank.value, "gold");
  otherWindow("rc-pgr-rank-tier", "diamond");
  assert.strictEqual(d.rank.value, "diamond");
  otherWindow("rc-pgr-rank-tier", "");
  assert.strictEqual(d.rank.value, "");
  otherWindow("rc-pgr-rank-tier", "iron");
  otherWindow(null, null);                      // localStorage.clear()
  assert.strictEqual(d.rank.value, "");
});

test("another key, a focused select or no pane leaves the select alone", () => {
  store.set("rc-pgr-rank-tier", "gold");
  const d = dom({ scaffold: true });
  renderOverlayDsControls({}, SR);
  otherWindow("rc-something-else", "diamond");
  assert.strictEqual(d.rank.value, "gold");
  document.activeElement = d.rank;
  otherWindow("rc-pgr-rank-tier", "diamond");
  assert.strictEqual(d.rank.value, "gold");
  document.getElementById = () => null;
  assert.doesNotThrow(() => otherWindow("rc-pgr-rank-tier", "iron"));
});

test("a rebuilt pane does not stack storage listeners", () => {
  for (let i = 0; i < 3; i++) {
    dom({ scaffold: true });
    renderOverlayDsControls({}, SR);
  }
  assert.strictEqual(storageFns.length, 1);
});
