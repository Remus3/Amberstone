// web/js/panels/pgr_loadout_rune_label.test.mjs
//
// S144-U-728: every rune box on the Post Game Review LOADOUT card
// (#pgr-loadout-mount, pgr_loadout.js _runeIconTag) has a name a person can
// read on hover and a screen reader can announce.
//
// MEASURED on the prior module (this file, red): a rune the dictionary does
// not name - the rune dictionary failed (the routes answer 404 / 500 on a
// missing or unreadable file, S144-U-444) or the id is not in it - painted
// as a blank box with title="" and no accessible name: a <span> carries no
// role, so its title is not a name a screen reader is bound to read, and an
// empty one is nothing at all. The Runes row of the card then said nothing
// about the seven boxes it drew. A rune the dictionary names but whose icon
// path is missing painted its name on the span title only.
//
// Now: the no-image box is role="img" with aria-label and title equal to
// the rune's name when the dictionary has one, else to what the box is
// ("Keystone", "Secondary tree", "Rune") followed by " - name unavailable".
// An icon whose dictionary row has no name takes the same fallback for alt
// and title. A named icon is unchanged.

import test from "node:test";
import assert from "node:assert";

function escText(v) {
  return String(v).replace(/&/g, "&amp;").replace(/</g, "&lt;")
    .replace(/>/g, "&gt;");
}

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
  getElementById: () => null,
  querySelector: () => null,
  querySelectorAll: () => [],
  addEventListener: () => {},
  dispatchEvent: () => {},
};
// The items index loaders never answer; the tag builders need no fetch.
globalThis.fetch = () => new Promise(() => {});

const { __test: T } = await import("./pgr_loadout.js");

// Every tag in an HTML string, as {tag, attrs}.
function tags(html) {
  const out = [];
  const re = /<(span|img)\b([^>]*)>/g;
  let m;
  while ((m = re.exec(html))) {
    const attrs = {};
    const ar = /([a-z-]+)="([^"]*)"/g;
    let a;
    while ((a = ar.exec(m[2]))) attrs[a[1]] = a[2];
    out.push({ tag: m[1], attrs });
  }
  return out;
}

const DICT = {
  "8021": { name: "Fleet Footwork", icon: "perk-images/ff.png" },
  "8009": { name: "Presence of Mind", icon: "" },
  "8014": { name: "", icon: "perk-images/cdg.png" },
  "style:8200": { name: "Sorcery", icon: "perk-images/s.png" },
};

test("a rune the dictionary does not name says what the box is", () => {
  const cases = [
    [T._runeIconTag(8021, {}, { key: true }), "Keystone - name unavailable"],
    [T._runeIconTag(8009, {}, {}), "Rune - name unavailable"],
    [T._runeIconTag("style:8200", {}, { style: true }),
      "Secondary tree - name unavailable"],
  ];
  for (const [html, want] of cases) {
    const [t] = tags(html);
    assert.equal(t.tag, "span", html);
    assert.match(t.attrs.class, /pld-rune-noimg/, html);
    assert.equal(t.attrs.role, "img", html);
    assert.equal(t.attrs["aria-label"], want, html);
    assert.equal(t.attrs.title, want, html);
  }
});

test("a named rune without an icon names itself to a screen reader too", () => {
  const [t] = tags(T._runeIconTag(8009, DICT, {}));
  assert.equal(t.tag, "span");
  assert.equal(t.attrs.role, "img");
  assert.equal(t.attrs["aria-label"], "Presence of Mind");
  assert.equal(t.attrs.title, "Presence of Mind");
});

test("an icon whose dictionary row has no name takes the fallback name", () => {
  const [t] = tags(T._runeIconTag(8014, DICT, {}));
  assert.equal(t.tag, "img");
  assert.equal(t.attrs.alt, "Rune - name unavailable");
  assert.equal(t.attrs.title, "Rune - name unavailable");
});

test("a named icon is unchanged: its name on alt and title, no role", () => {
  const [t] = tags(T._runeIconTag(8021, DICT, { key: true }));
  assert.equal(t.tag, "img");
  assert.equal(t.attrs.alt, "Fleet Footwork");
  assert.equal(t.attrs.title, "Fleet Footwork");
  assert.equal(t.attrs.role, undefined);
  assert.equal(t.attrs["aria-label"], undefined);
});

test("a whole rune row with a failed dictionary names every box", () => {
  const html = T._runeRowHtml({
    keystone: 8021, primary: [8021, 8009, 9103, 8014],
    secondary: [8226, 8237], sub_style: 8200,
  }, {});
  const boxes = tags(html).filter((t) => /pld-rune\b/.test(t.attrs.class || ""));
  assert.equal(boxes.length, 7);
  assert.deepEqual(boxes.map((b) => b.attrs["aria-label"]), [
    "Keystone - name unavailable",
    "Rune - name unavailable",
    "Rune - name unavailable",
    "Rune - name unavailable",
    "Secondary tree - name unavailable",
    "Rune - name unavailable",
    "Rune - name unavailable",
  ]);
  for (const b of boxes) {
    assert.equal(b.attrs.role, "img");
    assert.equal(b.attrs.title, b.attrs["aria-label"]);
  }
});
