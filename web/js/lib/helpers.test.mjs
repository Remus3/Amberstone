// web/js/lib/helpers.test.mjs
//
// True-audit S144-T-1650..1653 - behaviour pins for the shared dashboard
// helpers (lib/helpers.js). Pure functions, no DOM: a tiny fake document
// stands in for renderTooltipHtml. Run with `node --test`. ASCII only.

import test from "node:test";
import assert from "node:assert";

const helpers = await import("./helpers.js");
const {
  _to12, _formatRelativeAge, classifyAction, renderTooltipHtml,
  escHtml, safe, stripTags, htmlToText, isArenaPayload, _opGlyph,
} = helpers;

// ---------------------------------------------------------------------------
// S144-T-1650 renderTooltipHtml: a tag named after an Object.prototype key
// ("constructor") must not be looked up through the prototype chain. Before
// the fix _TT_SKIP["constructor"] was the inherited Object function (truthy),
// so <constructor> opened a raw-text skip and every following word of the
// tooltip vanished; an allowlist hit on it would have thrown from
// createElement.
// ---------------------------------------------------------------------------
class FakeNode {
  constructor(name, text) {
    this.localName = name; this.text = text; this.attrs = {}; this.childNodes = [];
  }
  get firstChild() { return this.childNodes[0] || null; }
  appendChild(n) { this.childNodes.push(n); return n; }
  removeChild(n) { this.childNodes.splice(this.childNodes.indexOf(n), 1); return n; }
  setAttribute(k, v) { this.attrs[k] = String(v); }
}
const fakeDoc = {
  createElement: (t) => {
    if (typeof t !== "string" || !/^[a-z]+$/.test(t)) throw new Error("InvalidCharacterError " + String(t));
    return new FakeNode(t, null);
  },
  createTextNode: (t) => new FakeNode("#text", t),
};
const ser = (n) => (n.localName === "#text" ? n.text
  : `<${n.localName}${Object.entries(n.attrs).map(([k, v]) => ` ${k}="${v}"`).join("")}>` +
    (n.localName === "br" ? "" : n.childNodes.map(ser).join("") + `</${n.localName}>`));
const tip = (html) => {
  const t = new FakeNode("div", null);
  t.ownerDocument = fakeDoc;
  renderTooltipHtml(t, html);
  return t.childNodes.map(ser).join("");
};

test("renderTooltipHtml: a <constructor> tag is dropped, its text and the rest kept", () => {
  assert.strictEqual(tip("<b>A</b> <constructor>x</constructor> tail"), "<b>A</b> x tail");
  assert.strictEqual(tip("a <CONSTRUCTOR> b <i>c</i>"), "a  b <i>c</i>");
});

test("renderTooltipHtml: the lookup tables are frozen null-prototype maps", () => {
  // Behaviour proof that no prototype key reaches any table: every
  // lower-case Object.prototype member that is a valid tag name.
  for (const name of Object.getOwnPropertyNames(Object.prototype)) {
    if (!/^[a-z][a-z0-9-]*$/.test(name)) continue;
    assert.strictEqual(tip(`<${name}>keep</${name}> end`), "keep end", name);
  }
});

test("renderTooltipHtml: allowlist, skip and entity behaviour unchanged", () => {
  assert.strictEqual(tip('<div class="a" onclick="x()">t<script>bad()</script></div><br>u'),
    '<div class="a">t</div><br>u');
  assert.strictEqual(tip("&amp;&lt;&#65;&#x42;&bogus;&#0;"), "&<AB&bogus;&#0;");
  assert.strictEqual(tip(null), "");
  assert.doesNotThrow(() => renderTooltipHtml(null, "<b>x</b>"));
});

// ---------------------------------------------------------------------------
// S144-T-1651 _to12: an invalid Date rendered "NaN:NaN:NaN AM" (the WS
// heartbeat builds new Date(env.t * 1000) from a server field), and an
// out-of-range or signed "HH:MM" string rendered a bogus clock ("25:99" ->
// "1:99 PM", "-1:30" -> "-1:30 AM"). Contract: an invalid Date -> "", a
// string that is not a real clock time -> returned unchanged.
// ---------------------------------------------------------------------------
test("_to12 formats real clock times", () => {
  assert.strictEqual(_to12("00:05"), "12:05 AM");
  assert.strictEqual(_to12("12:00"), "12:00 PM");
  assert.strictEqual(_to12("13:07:09"), "1:07:09 PM");
  assert.strictEqual(_to12("23:59:59"), "11:59:59 PM");
  assert.strictEqual(_to12("9:3"), "9:03 AM");
  assert.strictEqual(_to12(new Date(2026, 0, 2, 15, 4, 5)), "3:04:05 PM");
  assert.strictEqual(_to12(""), "");
  assert.strictEqual(_to12("abc"), "abc");
  assert.strictEqual(_to12(123), "");
  assert.strictEqual(_to12(null), "");
});

test("_to12: an invalid Date renders empty, never NaN", () => {
  assert.strictEqual(_to12(new Date(NaN)), "");
  assert.strictEqual(_to12(new Date("not a date")), "");
});

test("_to12: an out-of-range or malformed time string is returned unchanged", () => {
  for (const bad of ["25:99", "24:00", "-1:30", "12:60", "12:30:61", "1e1:00", "12:3x",
                     "12 :30", "+1:30", "12:30:", "12:30:ab", " 9:30"]) {
    assert.strictEqual(_to12(bad), bad, bad);
  }
});

// ---------------------------------------------------------------------------
// S144-T-1652 _formatRelativeAge: any truthy non-number (a string, NaN,
// Infinity, an object) rendered "NaNd ago"; a negative stamp rendered "0s
// ago". The rounding boundaries rendered "60s ago", "60m ago" and "24.0h
// ago" instead of rolling to the next unit.
// ---------------------------------------------------------------------------
const withNow = (nowSec, fn) => {
  const real = Date.now;
  Date.now = () => nowSec * 1000;
  try { return fn(); } finally { Date.now = real; }
};

test("_formatRelativeAge: a non-finite or non-positive stamp renders the no-data dash", () => {
  withNow(1_700_000_000, () => {
    for (const bad of [0, null, undefined, "", "abc", NaN, Infinity, -Infinity, -5, {}, [], true]) {
      assert.strictEqual(_formatRelativeAge(bad), "-", String(bad));
    }
  });
});

test("_formatRelativeAge: units and boundaries", () => {
  withNow(1_700_000_000, () => {
    const at = (ago) => _formatRelativeAge(1_700_000_000 - ago);
    assert.strictEqual(at(0), "0s ago");
    assert.strictEqual(at(-30), "0s ago");             // future stamp clamps
    assert.strictEqual(at(12), "12s ago");
    assert.strictEqual(at(59.4), "59s ago");
    assert.strictEqual(at(59.6), "1m ago");
    assert.strictEqual(at(90), "2m ago");
    assert.strictEqual(at(3569), "59m ago");
    assert.strictEqual(at(3599), "1.0h ago");
    assert.strictEqual(at(5400), "1.5h ago");
    assert.strictEqual(at(86000), "23.9h ago");
    assert.strictEqual(at(86399), "1d ago");
    assert.strictEqual(at(3 * 86400), "3d ago");
    // A numeric string still works (server JSON may carry one).
    assert.strictEqual(_formatRelativeAge(String(1_700_000_000 - 120)), "2m ago");
  });
});

// ---------------------------------------------------------------------------
// S144-T-1653 classifyAction: a truthy non-string (number, object) threw a
// TypeError from (text || "").toUpperCase(), out of the RIGHT NOW render.
// ---------------------------------------------------------------------------
test("classifyAction never throws on a non-string and keeps its bands", () => {
  for (const v of [5, {}, [], true, Symbol("x"), { toString() { throw new Error("boom"); } }]) {
    assert.doesNotThrow(() => classifyAction(v));
    assert.strictEqual(classifyAction(v), "fight");
  }
  assert.strictEqual(classifyAction(null), "fight");
  assert.strictEqual(classifyAction("RECALL NOW"), "urgent");
  assert.strictEqual(classifyAction("recalling soon"), "urgent");
  assert.strictEqual(classifyAction("Dragon SECURED"), "good");
  assert.strictEqual(classifyAction("Trade on cooldown"), "fight");
});

// ---------------------------------------------------------------------------
// Characterization pins for the untouched helpers (no behaviour change).
// ---------------------------------------------------------------------------
test("unchanged helpers keep their contracts", () => {
  assert.strictEqual(escHtml(`<a href="x">'&'</a>`), "&lt;a href=&quot;x&quot;&gt;&#39;&amp;&#39;&lt;/a&gt;");
  assert.strictEqual(escHtml(null), "");
  assert.strictEqual(safe("  Back [t]14s[/t] now "), "Back now");
  assert.strictEqual(safe("Mid - 45g  to  next"), "Mid - 45g  to  next");
  assert.strictEqual(stripTags("a<b>b</b>c"), "abc");
  assert.strictEqual(htmlToText("<i>x</i> &amp;lt; y"), "x &lt; y");
  assert.strictEqual(isArenaPayload({ mode: "arena" }), true);
  assert.strictEqual(isArenaPayload({ mode: "aram", teams: [{}] }), false);
  assert.strictEqual(isArenaPayload(null), false);
  assert.strictEqual(_opGlyph(null).length, 1);
});

test("the dead exports fitText and fmtList are gone", () => {
  assert.strictEqual("fitText" in helpers, false);
  assert.strictEqual("fmtList" in helpers, false);
});
