// web/js/lib/lol_descriptions_true_audit.test.mjs
//
// S144-T-2995: the words an item / keystone tooltip paints. The markup below
// is copied from DDragon 16.24.1 item.json (Guardian's Horn 2051, Terminus
// 3302, Knight's Vow 3109, Demonic Embrace 4637) and runesReforged.json,
// shortened. Measured there on the prior module:
//   - <li> was dropped with nothing in its place, so list lines ran together
//     ("every 5 seconds.Undaunted: Blocks ...");
//   - an <active> / <passive> name written right after a full stop ran into
//     it ("to champions.Pledge");
//   - Riot's unfilled {{ Name }} and @Name@ placeholders were painted;
//   - descriptions with no stats opened on blank lines, and one holding
//     nothing but breaks hid the item's plaintext;
//   - the request used force-cache, which serves a stored copy past the
//     route's one-day max-age, so a patch's new text could stay unseen.

import test from "node:test";
import assert from "node:assert";

globalThis.document = {
  createElement: () => ({ textContent: "", innerHTML: "" }),
  addEventListener: () => {},
  dispatchEvent: () => {},
};

let ITEMS = {};
let RUNES = [];
let OPTS = [];
globalThis.fetch = async (url, opts) => {
  OPTS.push(opts);
  return { ok: true, status: 200,
    json: async () => (String(url).endsWith("/items") ? { data: ITEMS } : RUNES) };
};

let n = 0;
async function load(items, runes) {
  ITEMS = items || { "1": { name: "Filler" } };
  RUNES = runes || [{ name: "Tree", slots: [{ runes: [{ id: 1, name: "Filler" }] }] }];
  OPTS = [];
  n += 1;
  const mod = await import(`./lol_descriptions.js?ta=${n}`);
  mod.preloadLolDescriptions();
  for (let i = 0; i < 8; i++) await new Promise((r) => setTimeout(r, 0));
  return mod;
}

const { __test } = await import("./lol_descriptions.js");
const clean = __test._cleanLolHtml;

const eq = (name, raw, want) => test(name, () => assert.strictEqual(clean(raw), want));

// --- list lines -----------------------------------------------------------
eq("every list line starts on its own line",
  "<mainText><stats><attention>150</attention> Health</stats><br><br><br><li><passive>Recovery:</passive> Restores <healing>20 Health</healing> every 5 seconds.<li><passive>Undaunted:</passive> Blocks 15 damage.<br></mainText>",
  "<b>150</b> Health<br><br>- <b>Recovery:</b> Restores 20 Health every 5 seconds.<br>- <b>Undaunted:</b> Blocks 15 damage.");
eq("a list line after plain text breaks once",
  "Alternate Attacks against champions: <li><keywordMajor>Light</keywordMajor> Attacks grant Armor for 5s. <li><keywordMajor>Dark</keywordMajor> Attacks grant 10%.",
  "Alternate Attacks against champions: <br>- Light Attacks grant Armor for 5s. <br>- Dark Attacks grant 10%.");
eq("a break already before the list line is not doubled",
  "Omnivamp<br><li>Sear", "Omnivamp<br>- Sear");
eq("a closed list line and its list wrapper leave no text",
  "A<ul><li>B</li><li class='x'>C</li></ul>", "A<br>- B<br>- C");
eq("a tag that only starts with li is not a list line",
  "<lifeSteal>10% Life Steal</lifeSteal>", "10% Life Steal");
eq("a rule line is a break", "A<hr>B<hr/>C", "A<br>B<br>C");

// --- names glued to the sentence before -----------------------------------
eq("an active name right after a full stop starts a line",
  "redirect damage to champions.<active>Pledge</active> (0s)<br>Designate an ally.",
  "redirect damage to champions.<br><b>Pledge</b> (0s)<br>Designate an ally.");
eq("so does one after a closing tag",
  "<rules>One at a time.</rules><active>Active - Consume:</active> Drink.",
  "<i>One at a time.</i><br><b>Active - Consume:</b> Drink.");
eq("a passive name glued to a full stop starts a line too",
  "Done.<passive>Next</passive>", "Done.<br><b>Next</b>");
eq("a name inside a sentence stays inline",
  "gaining <active>Active -</active> <active>Warding</active>. <passive>Gaze</passive> burns.",
  "gaining <b>Active -</b> <b>Warding</b>. <b>Gaze</b> burns.");

// --- unfilled placeholders -------------------------------------------------
eq("a {{ }} placeholder is not painted",
  "burns enemies for {{ Item_Melee_Ranged_Split }} <magicDamage>max Health magic damage</magicDamage> every second",
  "burns enemies for max Health magic damage every second");
eq("an @ @ placeholder is not painted, nor its percent sign, nor a gap before a stop",
  "heals you for @HealAmount@. Slows by @Slow*100@% for @f3@ seconds (@A.B:c@).",
  "heals you for. Slows by for seconds ().");
eq("a rule line holding only a placeholder leaves nothing",
  "Slow.<br><br><rules>{{ Item_Melee_Ranged_Rules }}</rules><br>", "Slow.");
eq("text that only looks like a placeholder is kept",
  "a @ b @ c {x} me@here", "a @ b @ c {x} me@here");
eq("removing a placeholder cannot build a tag",
  "<{{x}}img src=x onerror=alert(1)>y<scr@a@ipt>z", "yz");

// --- blank lines -----------------------------------------------------------
eq("no blank line opens or closes the text",
  "<mainText><stats></stats><br><br>Lucent Singularity<br> <br></mainText>", "Lucent Singularity");
eq("breaks around a dropped tag collapse to one blank line",
  "A<br></stats><br><br>B", "A<br><br>B");
eq("a name split over two lines is still bold",
  "<passive>Magical\nOpus</passive><br>X", "<b>Magical Opus</b><br>X");
test("a value that is not text is no text", () => {
  for (const v of [null, undefined, 0, 7, true, {}, [], ["<b>x</b>"], { a: 1 }]) {
    assert.strictEqual(clean(v), "");
  }
});

// --- tooltips --------------------------------------------------------------
test("a description of nothing but breaks shows the plaintext", async () => {
  const m = await load({ "3117": { name: "Mobility Boots",
    plaintext: "Greatly enhances Move Speed when out of combat",
    description: "<mainText><stats></stats><br><br></mainText>", gold: { total: 1000 } } });
  assert.strictEqual(m.itemTooltipHtml(3117),
    '<div class="lol-tt-title">Mobility Boots<div class="lol-tt-gold">1000g</div></div>'
    + "<i>Greatly enhances Move Speed when out of combat</i>");
});

test("a plaintext that cleans to nothing leaves no empty italic", async () => {
  const m = await load({ "1": { name: "A", plaintext: "{{ X }}", description: "" } });
  assert.strictEqual(m.itemTooltipHtml(1), '<div class="lol-tt-title">A</div>');
});

test("an item or rune with neither name nor text has no tooltip", async () => {
  const m = await load({ "2008": { name: "", description: "<mainText></mainText>" } },
    [{ name: "T", slots: [{ runes: [{ id: 1, name: "!!" }, { id: 2, name: "Real" }] }] }]);
  assert.strictEqual(m.itemTooltipHtml(2008), "");
  assert.strictEqual(m.keystoneTooltipHtml("!!"), "");
  assert.ok(m.keystoneTooltipHtml("Real").includes("Real"));
});

test("a name the page's own objects carry is not an item or a rune", async () => {
  const m = await load();
  for (const k of ["constructor", "toString", "valueOf", "__proto__"]) {
    assert.strictEqual(m.itemTooltipHtml(k), "", k);
    assert.strictEqual(m.keystoneTooltipHtml(k), "", k);
  }
});

test("fields that are not text or a price are not painted", async () => {
  const bad = [{}, [], true, "x", -5, NaN, Infinity, null];
  const items = {};
  bad.forEach((g, i) => { items[String(i + 1)] = { name: "Item", gold: { total: g } }; });
  items["50"] = { name: { a: 1 }, plaintext: ["p"], description: "D", gold: "free" };
  const m = await load(items, [{ name: { t: 1 }, slots: [{ runes: [
    { id: 1, name: "Rune", shortDesc: { s: 1 }, longDesc: "Long" }, { id: 2, name: {} }] }] }]);
  bad.forEach((g, i) => assert.strictEqual(m.itemTooltipHtml(i + 1),
    '<div class="lol-tt-title">Item</div>', String(g)));
  assert.strictEqual(m.itemTooltipHtml(50), '<div class="lol-tt-title"></div>D');
  assert.strictEqual(m.keystoneTooltipHtml("Rune"), '<div class="lol-tt-title">Rune</div>Long');
  assert.strictEqual(m.keystoneTooltipHtml({}), "");
});

test("a short rune text that cleans to nothing falls back to the long one", async () => {
  const m = await load(null, [{ name: "T", slots: [{ runes: [
    { id: 1, name: "R", shortDesc: "<br>{{ X }}", longDesc: "Long" }] }] }]);
  assert.ok(m.keystoneTooltipHtml("R").endsWith("</div>Long"));
});

test("both dictionaries honour the route's max-age", async () => {
  await load();
  assert.strictEqual(OPTS.length, 2);
  for (const o of OPTS) assert.strictEqual(o.cache, "default");
});

// --- the tracked DDragon dictionaries -------------------------------------
test("no tracked item or rune text paints a placeholder, a blank end or a glued line", async () => {
  const { readFileSync } = await import("node:fs");
  const read = (f) => JSON.parse(readFileSync(new URL(`../../../data/meta/${f}`, import.meta.url), "utf8"));
  const raws = [];
  for (const it of Object.values(read("ddragon_items.json").data)) {
    raws.push(it.description, it.plaintext, it.name);
  }
  for (const t of read("ddragon_runes.json")) {
    for (const s of t.slots) for (const r of s.runes) raws.push(r.shortDesc, r.longDesc);
  }
  assert.ok(raws.length > 1500, `only ${raws.length} texts read`);
  let lists = 0;
  for (const raw of raws) {
    const out = clean(raw);
    assert.doesNotMatch(out, /\{\{|\}\}|@\w+@/, out);
    assert.doesNotMatch(out, /^\s*<br>|<br>\s*$|<br>\s*<br>\s*<br>|<([bi])>\s*<\/\1>/, out);
    assert.doesNotMatch(out, /&lt;/, out);
    const li = (String(raw || "").match(/<li>/g) || []).length;
    lists += li;
    assert.ok((out.match(/(?:^|<br>)- /g) || []).length >= li, out);
  }
  assert.ok(lists > 40, `only ${lists} list lines read`);
});
