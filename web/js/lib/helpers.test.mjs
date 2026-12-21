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
  wholeWordsHtml,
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

// ---------------------------------------------------------------------------
// RM-2174 (s185 C53): a polled fetch whose non-2xx Response is dropped unread
// leaked renderer handles in Chromium (the packaged profile's 502s from
// /api/trending, /api/activity, /api/env, /api/locked-champion and
// /api/advisories: about 1773 handles/h in C50's soak). releaseBody cancels
// the unread body; every poller below must call it on its non-ok branch.
// ---------------------------------------------------------------------------
test("releaseBody cancels an unread body and returns null", async () => {
  const { releaseBody } = helpers;
  assert.strictEqual(typeof releaseBody, "function");
  const r = new Response('{"error":"supervisor_unreachable"}', { status: 502 });
  assert.strictEqual(r.bodyUsed, false);
  assert.strictEqual(releaseBody(r), null);
  await new Promise((res) => setTimeout(res, 0));
  assert.strictEqual(r.bodyUsed, true, "the body was left unread");
});

test("releaseBody never throws on null, a read body or a body-less fake", async () => {
  const { releaseBody } = helpers;
  assert.strictEqual(releaseBody(null), null);
  assert.strictEqual(releaseBody(undefined), null);
  assert.strictEqual(releaseBody({ ok: false, status: 500 }), null);
  const read = new Response("x", { status: 500 });
  await read.text();
  assert.strictEqual(releaseBody(read), null);
  const locked = new Response("y", { status: 500 });
  locked.body.getReader();
  assert.strictEqual(releaseBody(locked), null);
});

test("every polled fetch releases its non-ok body (RM-2174 sibling sweep)", async () => {
  const fs = await import("node:fs");
  const read = (rel) => fs.readFileSync(new URL(rel, import.meta.url), "utf8");
  // [the main.js poller's fetch call head, how many such calls]. The s144
  // uiux lane (S144-U-645..U-652) rewrote these pollers with a timeout and
  // an AbortController, so a call can span lines; the release rides on the
  // call itself, within its first three lines. The trending and adaptation
  // panels ask through lib/guarded_fetch.js (asserted below), and the
  // health / ui-version reads through _getJsonBounded's one fetch(url, init).
  const sites = [
    ['fetch("/api/activity?limit=6",', 1],
    ['fetch("/api/locked-champion",', 1],
    ['fetch("/api/env",', 1],
    ['fetch("/api/advisories",', 1],
    ['fetch("/api/asset-stamp",', 1],
    ['fetch("/api/state",', 2],    // pollIfStale, _fetchStatePoll (pollLcu, pollMinimap)
    ['fetch("/api/health",', 1],   // pollIfStale
    ["fetch(url, init)", 1],       // _getJsonBounded (fetchRcVersion, ui-version)
  ];
  const lines = read("../main.js").split("\n");
  for (const [needle, want] of sites) {
    const hits = lines.map((l, i) => [l, i]).filter(([l]) => l.includes(needle));
    assert.strictEqual(hits.length, want, `main.js: ${needle} sites`);
    for (const [, i] of hits) {
      assert.ok(lines.slice(i, i + 3).join("\n").includes(".then(releaseUnlessOk)"),
        `main.js:${i + 1} drops a non-ok body unread: ${needle}`);
    }
  }
  const all = lines.findIndex((l) => l.includes('fetch("/api/health/all",'));
  assert.ok(all > 0 && lines[all + 1].includes("r.ok ? r.json() : releaseBody(r)"),
    "health/all footer poll");
  assert.ok(read("./guarded_fetch.js").includes("(r && r.ok) ? r.json() : _releaseBody(r)"),
    "guarded_fetch.js (trending, adaptation and the panel guards)");
  assert.ok(read("../panels/branch_review.js").includes("(r && r.ok) ? r.json() : releaseBody(r)"),
    "branch_review fetch");
  const home = lines.findIndex((l) => l.includes('fetch("/api/home/summary"'));
  assert.ok(home > 0 && lines[home + 2].includes(".then(releaseUnlessOk)"), "home summary poll");
  assert.ok(read("../panels/coach_decisions.js").includes("if (!r || !r.ok) { releaseBody(r); return; }"),
    "coach_decisions 1.5s poll");
  assert.ok(read("../panels/active_match.js").includes(".then((r) => r.ok ? r.json() : releaseBody(r))"),
    "active_match vision-state poll");
});

test("releaseUnlessOk releases a non-ok body, passes an ok one through untouched", async () => {
  const { releaseUnlessOk } = helpers;
  const bad = new Response("{}", { status: 502 });
  assert.strictEqual(releaseUnlessOk(bad), bad);
  await new Promise((res) => setTimeout(res, 0));
  assert.strictEqual(bad.bodyUsed, true);
  const good = new Response('{"a":1}', { status: 200 });
  assert.strictEqual(releaseUnlessOk(good), good);
  assert.deepStrictEqual(await good.json(), { a: 1 });
  assert.strictEqual(releaseUnlessOk(null), null);
});

// ---------------------------------------------------------------------------
// RM-2174 (s185 C56): the C53 fix covered the main.js pollers by name; this is
// the repo-wide sweep of every web/js module for the two syntactic shapes that
// drop a Response unread - `r.ok ? r.json() : <anything but releaseBody>` and
// `if (!r.ok) return|throw ...` with no releaseBody on that line or the next.
// Response variables only (r / res / resp / response / mockResp), so a payload
// check like `if (!data.ok)` is never read as one. RM-2178 adds the shape that
// sweep fixed by hand, a `fetch(...)` statement whose reply nobody takes, and
// the classic-script page web/legacy_index.html. A reply bound to a name and
// then ignored is not seen by any of the three.
// ---------------------------------------------------------------------------
const _RESP = "(?:r|res|resp|response|mockResp)";
const _LEAK_TERNARY = new RegExp(
  `\\b(${_RESP})\\s*(?:&&\\s*\\1\\s*)?\\.ok\\s*\\?\\s*(?:await\\s+)?\\1\\.(?:json|text)\\(\\)\\s*:(?!\\s*\\(?releaseBody\\()`);
const _LEAK_IF = new RegExp(
  `if\\s*\\(\\s*(?:!\\s*${_RESP}\\s*\\|\\|\\s*)?!\\s*${_RESP}\\.ok\\s*\\)`);

// The index just past the `)` closing the `(` at `open`; strings and comments are
// skipped.
function _closeParen(text, open) {
  let depth = 0;
  for (let i = open; i < text.length; i++) {
    const c = text[i];
    if (c === '"' || c === "'" || c === "`") {
      for (i++; i < text.length && text[i] !== c; i++) if (text[i] === "\\") i++;
    } else if (c === "/" && text[i + 1] === "/") {
      while (i + 1 < text.length && text[i + 1] !== "\n") i++;
    } else if (c === "(") depth++;
    else if (c === ")" && --depth === 0) return i + 1;
  }
  return text.length;
}

// The next `.name(` of a call chain, past whitespace and whole `//` comments. A
// comment runs to its newline, so there is one way to consume it, and a call
// that is commented out is not part of the chain.
const _CHAIN_CALL_RE = /^(?:\s|\/\/[^\n]*\n)*\.\s*(\w+)\s*\(/;

// 1-based lines of each `fetch(...)` statement with no `.then(` in its chain.
function _bareFetchLines(text) {
  const out = [];
  for (const m of text.matchAll(/(?:^|[;{}])\s*(?:await\s+|void\s+)?fetch\(/gm)) {
    const open = m.index + m[0].length - 1;
    let end = _closeParen(text, open);
    let taken = false;
    for (let c; (c = _CHAIN_CALL_RE.exec(text.slice(end)));) {
      taken = taken || c[1] === "then";
      end = _closeParen(text, end + c[0].length - 1);
    }
    if (!taken) out.push(text.slice(0, open).split("\n").length);
  }
  return out;
}

// 1-based lines of `text` that drop a Response unread, in any of the shapes.
function _unreadLines(text) {
  const bad = _bareFetchLines(text);
  const lines = text.split("\n");
  lines.forEach((l, i) => {
    // A fetch already piped through releaseUnlessOk (the C53 pollers, up to
    // three lines above) hands a non-ok Response on with its body released.
    if (lines.slice(Math.max(0, i - 3), i + 1).join("\n").includes("releaseUnlessOk")) return;
    if (_LEAK_TERNARY.test(l)) bad.push(i + 1);
    if (_LEAK_IF.test(l) && !(l + (lines[i + 1] || "")).includes("releaseBody(")) bad.push(i + 1);
  });
  return bad.sort((a, b) => a - b);
}

test("the C56 leak patterns match the bad shapes and pass the released ones", () => {
  assert.ok(_LEAK_TERNARY.test(".then((r) => r.ok ? r.json() : null)"));
  assert.ok(_LEAK_TERNARY.test(".then((r) => (r && r.ok ? r.json() : null))"));
  assert.ok(_LEAK_TERNARY.test("(r.ok ? r.json() : Promise.reject(r.status))"));
  assert.ok(!_LEAK_TERNARY.test(".then((r) => r.ok ? r.json() : releaseBody(r))"));
  assert.ok(!_LEAK_TERNARY.test("(r.ok ? r.json() : (releaseBody(r), Promise.reject(r.status)))"));
  assert.ok(!_LEAK_TERNARY.test("if (data && data.ok ? data.json() : null)"));
  assert.ok(_LEAK_IF.test("if (!r.ok) return;"));
  assert.ok(_LEAK_IF.test("if (!res || !res.ok) {"));
  assert.ok(!_LEAK_IF.test("if (!data || !data.ok) return;"));
});

test("no web/js module drops a fetch Response unread (RM-2174 C56 sweep)", async () => {
  const fs = await import("node:fs");
  const path = await import("node:path");
  const { fileURLToPath } = await import("node:url");
  const root = fileURLToPath(new URL("../", import.meta.url));
  const files = [];
  (function walk(d) {
    for (const e of fs.readdirSync(d, { withFileTypes: true })) {
      const p = path.join(d, e.name);
      if (e.isDirectory()) walk(p);
      else if (e.name.endsWith(".js")) files.push(p);
    }
  })(root);
  assert.ok(files.length > 50, `walk found only ${files.length} modules`);
  const bad = files.flatMap((f) => {
    const rel = path.relative(root, f).split(path.sep).join("/");
    return _unreadLines(fs.readFileSync(f, "utf8")).map((n) => `${rel}:${n}`);
  });
  assert.deepStrictEqual(bad, [], `${bad.length} sites drop a non-ok body unread`);
});

// ---------------------------------------------------------------------------
// S144-U-1052 wholeWordsHtml: each word holding a hyphen is kept on one line,
// every other character (the U+00B7 separators too) stays, and the text is
// escaped before any tag is added.
// ---------------------------------------------------------------------------
test("wholeWordsHtml keeps a hyphenated word whole and escapes the rest", () => {
  const nw = (w) => `<span class="nw">${w}</span>`;
  assert.strictEqual(wholeWordsHtml("2026-05-22 23:14:08"), `${nw("2026-05-22")} 23:14:08`);
  assert.strictEqual(wholeWordsHtml("MATCHES \u00b7 2026-05-22 \u00b7 4g \u00b7 2W-2L"),
    `MATCHES \u00b7 ${nw("2026-05-22")} \u00b7 4g \u00b7 ${nw("2W-2L")}`);
  assert.strictEqual(wholeWordsHtml("Jarvan IV"), "Jarvan IV");
  for (const v of ["", null, undefined]) assert.strictEqual(wholeWordsHtml(v), "");
  const xss = wholeWordsHtml('<img src=x onerror=a-b> "q-r" &');
  assert.ok(!xss.includes("<img") && !xss.includes('"q'), xss);
  assert.strictEqual(stripTags(xss), "&lt;img src=x onerror=a-b&gt; &quot;q-r&quot; &amp;");
});

test("a fetch statement whose reply nobody takes is an unread body (RM-2178)", () => {
  const lines = (src) => _bareFetchLines(src);
  assert.deepStrictEqual(lines("await fetch(u);"), [1]);
  assert.deepStrictEqual(lines("a();\ntry {\n  await fetch(u, {method:'POST',\n    body: f(x)});\n} catch {}"), [3]);
  assert.deepStrictEqual(lines("try { fetch(u).catch(() => {}); } catch (_) {}"), [1]);
  assert.deepStrictEqual(lines("void fetch(')' + u);"), [1]);
  assert.deepStrictEqual(lines("fetch(u)\n  .catch(g)\n  .then(releaseBody);"), []);
  assert.deepStrictEqual(lines("await fetch(u, {body: f(x)}).then(releaseBody);"), []);
  assert.deepStrictEqual(lines("fetch(u)\n  // isn't read (yet\n  .then(g);"), []);
  assert.deepStrictEqual(lines("fetch(u, { // it's (one\n  a})\n  .then(g);"), []);
  assert.deepStrictEqual(lines("const r = await fetch(u);"), []);
  assert.deepStrictEqual(lines("return fetch(u);"), []);
  assert.deepStrictEqual(lines("// fetch(u) is polled"), []);
});

test("the call-chain scan skips whole comments, in bounded time", () => {
  // A commented-out reader takes nothing; a real one after comments does.
  assert.deepStrictEqual(_bareFetchLines("fetch(u)\n  // .then(g)\n  ;"), [1]);
  assert.deepStrictEqual(_bareFetchLines("fetch(u) // a // b\n\n  // c\n  .then(g);"), []);
  // Compare growth, not seconds, so box load does not decide the verdict.
  const time = (n) => {
    const s = "//".repeat(n);
    let best = Infinity;
    for (let i = 0; i < 3; i++) {
      const t0 = performance.now();
      _CHAIN_CALL_RE.exec(s);
      best = Math.min(best, performance.now() - t0);
    }
    return best;
  };
  const small = time(10);
  const big = time(20);
  assert.ok(big < small * 20 + 50, `growth small=${small}ms big=${big}ms`);
});

test("the sweep reports each unread shape by line and passes the released twins (RM-2178)", () => {
  assert.deepStrictEqual(_unreadLines([
    "fetch(a);",
    "go(r.ok ? r.json() : null);",
    "if (!r.ok) throw e;",
    "x();",
  ].join("\n")), [1, 2, 3]);
  assert.deepStrictEqual(_unreadLines([
    "fetch(a).then(releaseBody);",
    "go(r.ok ? r.json() : releaseBody(r));",
    "if (!r.ok) { releaseBody(r); throw e; }",
    "x();",
  ].join("\n")), []);
});

// ---------------------------------------------------------------------------
// RM-2178: web/legacy_index.html (served at ?ui=legacy and as the index
// fallback) is a classic script outside web/js, so the sweep never read it.
// lcuCmd never read its reply and postJSON threw past a non-2xx one.
// ---------------------------------------------------------------------------
const _legacyPage = async () => (await import("node:fs")).readFileSync(
  new URL("../../legacy_index.html", import.meta.url), "utf8");

test("web/legacy_index.html drops no fetch Response unread (RM-2178)", async () => {
  const page = await _legacyPage();
  assert.ok((page.match(/\bfetch\(/g) || []).length >= 5, "the page's fetch calls were not found");
  assert.deepStrictEqual(_unreadLines(page), []);
});

test("the legacy page's POST helpers release the reply and keep their contract (RM-2178)", async () => {
  const page = await _legacyPage();
  const fn = (name) => {
    const m = page.match(new RegExp(`^(?:async )?function ${name}\\([\\s\\S]*?\\n\\}`, "m"));
    return m ? m[0] : "";
  };
  const src = ["releaseBody", "lcuCmd", "postJSON"].map(fn).join("\n");
  const run = async (reply, call) => {
    const toasts = [];
    const api = new Function("fetch", "toast", `${src}; return {lcuCmd, postJSON};`)(
      async () => { if (reply instanceof Error) throw reply; return reply; },
      (msg) => { toasts.push(msg); });
    let value, error;
    try { value = await call(api); } catch (e) { error = e.message; }
    await new Promise((res) => setTimeout(res, 0));
    return { value, error, toasts };
  };
  const post = (api) => api.postJSON("/api/command", { command: "refresh" });
  const lcu = (api) => api.lcuCmd({ cmd: "set_config" });

  for (const status of [200, 502]) {
    const r = new Response("{}", { status });
    const got = await run(r, lcu);
    assert.strictEqual(r.bodyUsed, true, `lcuCmd left a ${status} body unread`);
    assert.deepStrictEqual(got, { value: undefined, error: undefined, toasts: [] });
  }
  assert.deepStrictEqual((await run(new Error("down"), lcu)).toasts, ["LCU cmd failed"]);

  const bad = new Response("{}", { status: 502 });
  assert.strictEqual((await run(bad, post)).error, "HTTP 502");
  assert.strictEqual(bad.bodyUsed, true, "postJSON left a 502 body unread");
  assert.deepStrictEqual((await run(new Response('{"ok":true}'), post)).value, { ok: true });
});
