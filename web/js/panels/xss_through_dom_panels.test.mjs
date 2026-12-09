// web/js/panels/xss_through_dom_panels.test.mjs
//
// s185 C31a: CodeQL js/xss-through-dom alerts #111 (champ_benchmarks.js
// _swap), #112 / #113 (duration_winrate.js _swap and its template parse) and
// #114 (perf_curve.js _swap). The flow CodeQL followed: a mode / metric
// button's attribute text (DOM text) became the panel state, and that state
// reached the innerHTML string raw (the tabpanel's aria-labelledby). The fix
// keeps DOM text out of the state (allow-list onto the constants), escapes
// every interpolation, validates the champion icon URLs against a scheme +
// DDragon path allow-list, and drops the inline onerror handler.
//
// Hostile values: element injection, attribute breakout, javascript: URLs.
// Each must be refused or rendered as literal text. Run with `node --test`
// (gated by tests/test_web_panels_node_suite.py).

import test from "node:test";
import assert from "node:assert";

globalThis.document = {
  createElement: () => ({ dataset: {}, style: {}, children: [],
    appendChild() {}, addEventListener() {}, setAttribute() {} }),
  getElementById: () => null,
  querySelector: () => null,
  querySelectorAll: () => [],
  addEventListener: () => {},
  dispatchEvent: () => {},
  activeElement: null,
};

const { CHAMPS } = await import("../lib/items_index.js");
const cb = (await import("./champ_benchmarks.js")).__test;
const dw = (await import("./duration_winrate.js")).__test;
const pf = (await import("./perf_curve.js")).__test;

const IMG = "<img src=x onerror=alert(1)>";
const BREAK = '"><script>alert(1)</script>';
const JS_URL = "javascript:alert(1)";
const HOSTILE = [IMG, BREAK, JS_URL, "sr\" onfocus=\"alert(1)", "SR", " sr", "constructor"];

// Raw markup an injection would leave in the HTML string. Escaped text still
// SPELLS "onerror=alert(1)", so the text itself is not the test: the tags
// and their attributes are (assertNoInjection below).
const INJECTED = /<img src=x|<script|="javascript:/i;

// Every tag in the string, so a test can assert the tag set did not grow.
function tags(html) {
  return (html.match(/<([a-z]+)[\s>]/gi) || []).map((t) => t.slice(1, -1).trim().toLowerCase());
}

// Every attribute of every opening tag. Escaped values hold no raw quote or
// angle bracket, so a tag-level split is exact for this markup.
function attrs(html) {
  const out = [];
  for (const [, body] of html.matchAll(/<[a-z]+((?:\s[^<>]*)?)>/gi)) {
    for (const [, name, val] of body.matchAll(/\s([a-zA-Z_:][-a-zA-Z0-9_:.]*)(?:="([^"]*)")?/g)) {
      out.push([name.toLowerCase(), val === undefined ? "" : val]);
    }
  }
  return out;
}

function assertNoInjection(html) {
  assert.doesNotMatch(html, INJECTED, html);
  assert.ok(!tags(html).includes("script"), html);
  for (const [name, val] of attrs(html)) {
    assert.ok(!name.startsWith("on"), `event-handler attribute ${name}: ${html}`);
    assert.ok(!/^\s*javascript:/i.test(val), `javascript: value in ${name}: ${html}`);
    assert.ok(!/[<>"]/.test(val), `raw markup in ${name}: ${html}`);
  }
}

// ---------------------------------------------------------------------------
// Mode / metric state: only the constants get in.
// ---------------------------------------------------------------------------
for (const [name, mod, modes] of [
  ["champ_benchmarks", cb, ["sr", "aram", "arena"]],
  ["duration_winrate", dw, ["aram", "sr", "arena"]],
  ["perf_curve", pf, ["aram", "sr", "arena"]],
]) {
  test(`${name}: a hostile mode attribute never becomes the panel mode`, () => {
    for (const v of HOSTILE) assert.strictEqual(mod._pickMode(v), null, v);
    for (const m of modes) assert.strictEqual(mod._pickMode(m), m);
    const before = mod._setMode(modes[0]);
    for (const v of HOSTILE) assert.strictEqual(mod._setMode(v), before, v);
  });

  test(`${name}: focus restore builds its selector from constants only`, () => {
    const mount = { contains: () => true };
    const ae = (attrs) => ({
      getAttribute: (a) => (a in attrs ? attrs[a] : null),
      classList: { contains: () => false },
    });
    const pre = name === "champ_benchmarks" ? "cb" : name === "duration_winrate" ? "dw" : "pf";
    for (const v of HOSTILE) {
      document.activeElement = ae({ [`data-${pre}-mode`]: v });
      assert.strictEqual(mod._focusSel(mount), "", v);
    }
    document.activeElement = ae({ [`data-${pre}-mode`]: modes[1] });
    assert.strictEqual(mod._focusSel(mount), `[data-${pre}-mode="${modes[1]}"]`);
    document.activeElement = null;
  });
}

test("perf_curve: a hostile metric attribute never becomes the metric", () => {
  for (const v of HOSTILE) assert.strictEqual(pf._pickMetric(v), null, v);
  assert.strictEqual(pf._pickMetric("cs"), "cs");
  assert.strictEqual(pf._setMetric("gold"), "gold");
  for (const v of HOSTILE) assert.strictEqual(pf._setMetric(v), "gold", v);
  const bar = pf._modeBar();
  assertNoInjection(bar);
  assert.deepStrictEqual(tags(bar), ["div", "div", "button", "button", "button",
    "div", "button", "button"]);
});

// ---------------------------------------------------------------------------
// champ_benchmarks: champion name, icon URL and version.
// ---------------------------------------------------------------------------
test("champ_benchmarks: a hostile champion renders as literal text, no icon", () => {
  for (const name of [IMG, BREAK, JS_URL]) {
    const html = cb._row({ champion: name, games: 4, stats: {} });
    assertNoInjection(html);
    assert.ok(!html.includes("<img"), html);
    assert.ok(html.includes(`<span class="cb-champ-name">${cb._esc(name)}</span>`), html);
  }
});

test("champ_benchmarks: a hostile row stays inside the table markup", () => {
  cb._setMode("sr");
  const html = cb._html({ n: 2, rows: [
    { champion: IMG, games: BREAK, stats: { cs_at_10: { p50: BREAK, p25: IMG, p75: 1, n: IMG } } },
    { champion: "Vayne", games: 3, stats: {} },
  ] });
  assertNoInjection(html);
  assert.ok(!tags(html).includes("script"), html);
  assert.strictEqual(tags(html).filter((t) => t === "img").length, 1, html);
  assert.ok(html.includes('aria-labelledby="bi-bench-tab-sr"'), html);
});

test("champ_benchmarks: icon URLs pass the scheme + DDragon path allow-list", () => {
  const html = cb._champImgTag("Vayne");
  assert.match(html, /^<img class="cb-champ-icon" src="\/data\/ddragon\/[0-9]+\.[0-9]+\.[0-9]+\/img\/champion\/Vayne\.png" alt="" loading="lazy">$/);
  assert.ok(!html.includes("onerror"), html);
  for (const u of [JS_URL, "data:image/png;base64,AA", "//evil.example/x.png",
    "https://evil.example/cdn/1.1.1/img/champion/Vayne.png",
    "http://ddragon.leagueoflegends.com/cdn/1.1.1/img/champion/Vayne.png",
    "/data/ddragon/1.1.1/img/champion/../x.png", `/data/ddragon/1.1.1/img/champion/${IMG}.png`]) {
    assert.strictEqual(cb._safeImgUrl(u), false, u);
  }
  assert.ok(cb._safeImgUrl("/data/ddragon/16.1.1/img/champion/Vayne.png"));
  assert.ok(cb._safeImgUrl("https://ddragon.leagueoflegends.com/cdn/16.1.1/img/champion/Vayne.png"));
});

test("champ_benchmarks: a hostile DDragon version falls back, never reaches the src", () => {
  const was = CHAMPS.version;
  try {
    for (const v of [BREAK, JS_URL, "1.1.1/../../x", "1.1.1\"onerror=\"alert(1)"]) {
      CHAMPS.version = v;
      const html = cb._champImgTag("Vayne");
      assertNoInjection(html);
      assert.ok(!html.includes(v), html);
      assert.ok(cb._safeImgUrl(html.match(/src="([^"]*)"/)[1]), html);
    }
  } finally {
    CHAMPS.version = was;
  }
});

test("champ_benchmarks: the error handler swaps only to the allow-listed CDN, then hides", () => {
  const img = (src) => ({
    tagName: "IMG", dataset: {}, style: {}, src,
    classList: { contains: (c) => c === "cb-champ-icon" },
    getAttribute: (a) => (a === "src" ? src : null),
  });
  const ok = img("/data/ddragon/16.1.1/img/champion/Vayne.png");
  cb._onImgError({ target: ok });
  assert.strictEqual(ok.src, "https://ddragon.leagueoflegends.com/cdn/16.1.1/img/champion/Vayne.png");
  assert.strictEqual(ok.dataset.cdn, "1");
  cb._onImgError({ target: ok });
  assert.strictEqual(ok.style.display, "none");
  for (const s of [JS_URL, `/data/ddragon/1.1.1/img/champion/${BREAK}.png`, "x"]) {
    const bad = img(s);
    cb._onImgError({ target: bad });
    assert.strictEqual(bad.src, s, s);
    assert.strictEqual(bad.style.display, "none", s);
  }
});

// ---------------------------------------------------------------------------
// duration_winrate: champion filter text, slug index, bucket labels.
// ---------------------------------------------------------------------------
test("duration_winrate: typed hostile text never becomes the champion filter", () => {
  const was = { byId: CHAMPS.byId, byName: CHAMPS.byName };
  try {
    CHAMPS.byId = { 67: "Vayne", 666: BREAK };
    CHAMPS.byName = { vayne: "Vayne", scriptalert1script: BREAK };
    dw._resetSlugIndex();
    for (const v of [IMG, BREAK, JS_URL, "constructor", "__proto__"]) {
      assert.strictEqual(dw._resolveChamp(v), null, v);
    }
    assert.deepStrictEqual(dw._resolveChamp("vayne"), { id: 67, slug: "Vayne" });
  } finally {
    CHAMPS.byId = was.byId; CHAMPS.byName = was.byName;
    dw._resetSlugIndex();
  }
});

test("duration_winrate: hostile champion / label / option values render literally", () => {
  const was = CHAMPS.byId;
  try {
    CHAMPS.byId = { 1: IMG, 2: BREAK };
    dw._setMode("aram");
    dw._setChampState(null, IMG);
    const html = dw._html({ n: 3, buckets: [
      { label: IMG, lo_s: 0, hi_s: 900, wins: 1, games: 3, winrate: 33.3 },
      { label: BREAK, lo_s: "x", hi_s: null, wins: 0, games: BREAK, winrate: IMG },
    ] });
    assertNoInjection(html);
    assert.ok(!tags(html).includes("script") && !tags(html).includes("img"), html);
    assert.ok(html.includes(`value="${dw._esc(IMG)}"`), html);
    assert.ok(html.includes(`<option value="${dw._esc(BREAK)}">`), html);
    assert.ok(html.includes('aria-labelledby="bi-duration-tab-aram"'), html);
  } finally {
    CHAMPS.byId = was;
    dw._setChampState(null, "");
  }
});

test("duration_winrate: the datalist sync moves nodes, never re-parses markup", () => {
  let parsed = false;
  const moved = [{ n: 1 }, { n: 2 }];
  const dl = {
    get innerHTML() { return "<option value=\"A\"></option>"; },
    set innerHTML(_v) { parsed = true; },
    replaceChildren(...nodes) { this.got = nodes; },
  };
  const ndl = { innerHTML: "<option value=\"B\"></option>", childNodes: moved };
  const mk = (list) => ({ className: "", querySelector: (s) => (s === "datalist" ? list : null) });
  dw._syncPicker(mk(dl), mk(ndl));
  assert.strictEqual(parsed, false);
  assert.deepStrictEqual(dl.got, moved);
});

// ---------------------------------------------------------------------------
// perf_curve: the whole panel string under hostile payload values.
// ---------------------------------------------------------------------------
test("perf_curve: hostile payload values render no element or attribute", () => {
  pf._setMode("sr");
  pf._setMetric("cs");
  const html = pf._html({ n_games: BREAK, min_games_n: IMG, minutes: [
    { minute: 0, win_avg: 0, loss_avg: 0 },
    { minute: 5, win_avg: IMG, loss_avg: 40 },
    { minute: BREAK, win_avg: 1, loss_avg: 1 },
    { minute: 10, win_avg: 90, loss_avg: JS_URL },
  ] });
  assertNoInjection(html);
  assert.ok(!tags(html).includes("script") && !tags(html).includes("img"), html);
  assert.ok(html.includes('aria-labelledby="bi-flow-tab-sr"'), html);
  assert.ok(html.includes('data-pf-metric="cs" aria-pressed="true"'), html);
  pf._setMetric("gold");
  pf._setMode("aram");
});
