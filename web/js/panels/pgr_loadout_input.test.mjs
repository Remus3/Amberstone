// web/js/panels/pgr_loadout_input.test.mjs
//
// S144-T-2973..2975: true-audit of the Post Game Review LOADOUT card
// (web/js/panels/pgr_loadout.js). pgr_loadout_dicts.test.mjs drives the two
// dictionary requests and pgr_loadout_rune_label.test.mjs the rune box names;
// these drive unset and junk ids, junk dictionary rows and augments the
// dictionary cannot fully name. Synthetic payloads only.
//
// ASCII only. Run with `node --test`.

import test from "node:test";
import assert from "node:assert";

// S144-U-1100: the card marks itself aria-busy while its answers load.
const mount = { hidden: true, innerHTML: "", setAttribute() {}, removeAttribute() {} };
globalThis.document = {
  createElement: () => {
    let text = "";
    return {
      set textContent(v) { text = String(v); },
      get innerHTML() {
        return text.replace(/&/g, "&amp;").replace(/</g, "&lt;")
          .replace(/>/g, "&gt;");
      },
    };
  },
  getElementById: (id) => (id === "pgr-loadout-mount" ? mount : null),
  addEventListener: () => {},
  dispatchEvent: () => true,
};
let trees = null;
let augs = null;
globalThis.fetch = async (url) => {
  const body = url === "/api/dictionary/runes" ? trees
    : url === "/api/dictionary/augments" ? { augments: augs } : null;
  return { ok: body !== null, body: null, json: async () => body };
};

const { renderPgrLoadout, _resetPgrLoadoutDicts } =
  await import("./pgr_loadout.js");

const rune = (id) => ({ id, name: "R" + id, icon: `perk/${id}.png` });
const goodTrees = () => [
  { id: 8000, name: "S8000", icon: "perk/s1.png",
    slots: [{ runes: [rune(1), rune(2)] }, { runes: [rune(3), rune(4)] }] },
  { id: 8200, name: "S8200", icon: "perk/s2.png",
    slots: [{ runes: [rune(5), rune(6)] }] },
];
const goodAugs = () => ({
  11: { name: "A11", icon_url: "/a/11.png", rarity: "kGold" },
  12: { name: "A12", icon_url: "/a/12.png", rarity: "kSilver" },
});
const PAGE = { keystone: 1, primary: [1, 2, 3, 4], secondary: [5, 6],
  sub_style: 8200 };

async function draw(enriched, mode = "SR") {
  _resetPgrLoadoutDicts();
  renderPgrLoadout({ found: true, match: { mode, champion: "Jinx", enriched } });
  for (let i = 0; i < 40; i++) await Promise.resolve();
  return mount.innerHTML;
}
const all = (re) => [...mount.innerHTML.matchAll(re)].map((m) => m[1]);
const runeNames = () => all(/class="pld-rune[^>]* title="([^"]*)"/g);
const augNames = () => all(/pld-aug-name">([^<]*)</g);
const sub = () => all(/pld-sub">([^<]*)</g)[0];
const FULL = ["R1", "R2", "R3", "R4", "S8200", "R5", "R6"];

test.beforeEach(() => { trees = goodTrees(); augs = goodAugs(); });

test("a whole rune page paints every box in order", async () => {
  await draw({ runes: PAGE, spell1_id: 4, spell2_id: 14 });
  assert.deepStrictEqual(runeNames(), FULL);
  assert.strictEqual(sub(), "Jinx . runes + spells (descriptive)");
});

test("ids sent as digit strings paint the same page", async () => {
  await draw({ runes: { keystone: "1", primary: ["1", "2", "3", "4"],
    secondary: ["5", "6"], sub_style: "8200" } });
  assert.deepStrictEqual(runeNames(), FULL);
});

const JUNK = [0, "0", -1, 1.5, NaN, Infinity, true, "", "0x1", "1e0",
  "constructor", "__proto__", [1], {}, null, undefined];

// --- S144-T-2973: an id that names no rune draws no box ---------------
for (const junk of JUNK) {
  const label = Array.isArray(junk) ? "[1]" : String(junk);
  test(`an unset or junk rune id (${label}) draws no box`, async () => {
    await draw({ runes: { ...PAGE, sub_style: junk } });
    assert.deepStrictEqual(runeNames(), ["R1", "R2", "R3", "R4", "R5", "R6"]);
    await draw({ runes: { ...PAGE, primary: [1, junk, 3, 4] } });
    assert.deepStrictEqual(runeNames(), FULL.filter((n) => n !== "R2"));
    await draw({ runes: { ...PAGE, secondary: [junk, 6] } });
    assert.deepStrictEqual(runeNames(), FULL.filter((n) => n !== "R5"));
    await draw({ runes: { ...PAGE, keystone: junk } });
    assert.deepStrictEqual(runeNames(), FULL, "primary[0] is the keystone");
  });
}

test("a rune page of zeros is no rune page", async () => {
  const zeros = { keystone: 0, primary: [0, 0, 0, 0], secondary: [0, 0],
    sub_style: 0 };
  await draw({ runes: zeros });
  assert.strictEqual(mount.hidden, true);
  assert.strictEqual(mount.innerHTML, "");
  await draw({ runes: zeros, spell1_id: 4 });
  assert.ok(!mount.innerHTML.includes("pld-row-runes"));
  assert.strictEqual(all(/(pld-spell)"/g).length, 1);
});

test("minors without a keystone take no keystone box", async () => {
  await draw({ runes: { keystone: 0, primary: [0, 2], secondary: [] } });
  assert.deepStrictEqual(runeNames(), ["R2"]);
  assert.ok(!mount.innerHTML.includes("pld-rune-key"));
});

test("a keystone on its own still paints", async () => {
  await draw({ runes: { keystone: 1 } });
  assert.deepStrictEqual(runeNames(), ["R1"]);
});

// --- S144-T-2974: one bad dictionary row costs only itself ------------
test("a junk tree, slot or rune does not cost the other runes", async () => {
  trees = [null, 7, { id: 1, slots: { a: 1 } }, { id: 2, slots: "xy" },
    { id: 3, slots: [null, { runes: { a: 1 } }, { runes: 5 },
      { runes: [null, 5] }] },
    ...goodTrees()];
  await draw({ runes: PAGE });
  assert.deepStrictEqual(runeNames(), FULL);
});

test("a rune name or icon that is not text is not painted", async () => {
  trees[0].slots[0].runes[0].name = { a: 1 };
  trees[0].slots[0].runes[1].icon = { a: 1 };
  trees[1].name = 5;
  trees[1].icon = ["x"];
  await draw({ runes: PAGE });
  assert.deepStrictEqual(runeNames(), ["Keystone - name unavailable", "R2",
    "R3", "R4", "Secondary tree - name unavailable", "R5", "R6"]);
  assert.ok(!mount.innerHTML.includes("[object"));
  assert.strictEqual(all(/(pld-rune-noimg)/g).length, 2);
});

// --- S144-T-2975: a picked augment is never silently dropped ----------
test("an augment without an icon keeps its name", async () => {
  augs[12].icon_url = "";
  await draw({ arena_augments: [11, 12, 0, 0] }, "ARENA");
  assert.deepStrictEqual(augNames(), ["A11", "A12"]);
  assert.deepStrictEqual(all(/pld-aug-icon" src="([^"]*)"/g), ["/a/11.png"]);
});

test("an augment the dictionary lacks says so", async () => {
  for (const row of [undefined, null, 5, {},
    { name: { a: 1 }, icon_url: 5, rarity: ["kGold"] }]) {
    augs[12] = row;
    await draw({ arena_augments: [11, 12] }, "ARENA");
    assert.deepStrictEqual(augNames(), ["A11", "Augment - name unavailable"]);
    assert.deepStrictEqual(all(/data-rarity="([^"]*)"/g), ["gold", ""]);
    assert.strictEqual(all(/(pld-aug-icon)/g).length, 1);
  }
});

test("without any augment dictionary the row stays out", async () => {
  for (const none of [{}, null]) {
    augs = none;
    await draw({ arena_augments: [11, 12], spell1_id: 4 }, "ARENA");
    assert.deepStrictEqual(augNames(), []);
    assert.strictEqual(mount.hidden, false);
  }
});

test("a junk augment id is no augment and no augment game", async () => {
  for (const junk of JUNK) {
    await draw({ arena_augments: [junk, 11] }, "ARENA");
    assert.deepStrictEqual(augNames(), ["A11"]);
    await draw({ arena_augments: [junk], runes: PAGE });
    assert.deepStrictEqual(runeNames(), FULL);
  }
});

test("picked augments head the card whatever the mode says", async () => {
  await draw({ arena_augments: [11], runes: PAGE }, "ARAM");
  assert.deepStrictEqual(augNames(), ["A11"]);
  assert.deepStrictEqual(runeNames(), []);
});
