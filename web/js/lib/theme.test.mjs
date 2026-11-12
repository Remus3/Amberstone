// web/js/lib/theme.test.mjs
//
// s144 true-audit cycle 382 (S144-T-1266..1269) - the theme resolver and the
// two inline pre-paint copies of it (web/index.html, web/ops.html). Run with
// `node --test`. The browser half (a real page boot, the Settings picker) is
// pinned in headless Chromium by
// tests/snapshot_panels/test_settings_theme_picker.py and
// tests/snapshot_panels/test_ops_page_state_text_contrast.py.

import test from "node:test";
import assert from "node:assert";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import vm from "node:vm";

import {
  applyTheme, DEFAULT_THEME, queryTheme, readStoredTheme, resolveBootTheme,
  saveTheme, THEME_KEY, THEMES,
} from "./theme.js";

const WEB = join(dirname(fileURLToPath(import.meta.url)), "..", "..");

// A minimal <html> element: the attribute map is the observable state.
function fakeRoot() {
  const attrs = new Map();
  const root = {
    attrs,
    setAttribute(k, v) { attrs.set(k, String(v)); },
    removeAttribute(k) { attrs.delete(k); },
    getAttribute(k) { return attrs.has(k) ? attrs.get(k) : null; },
  };
  root.dataset = new Proxy({}, {
    set(_t, k, v) { attrs.set("data-" + String(k), String(v)); return true; },
    get(_t, k) { return attrs.get("data-" + String(k)); },
  });
  return root;
}

function fakeStorage(seed) {
  const m = new Map(seed === undefined ? [] : [[THEME_KEY, seed]]);
  return {
    m,
    getItem(k) { return m.has(k) ? m.get(k) : null; },
    setItem(k, v) { m.set(k, String(v)); },
  };
}

function install({ search = "", stored, storageThrows = false } = {}) {
  const root = fakeRoot();
  const storage = fakeStorage(stored);
  globalThis.document = { documentElement: root };
  globalThis.location = { search };
  Object.defineProperty(globalThis, "localStorage", {
    configurable: true,
    get() {
      if (storageThrows) throw new Error("SecurityError: storage disabled");
      return storage;
    },
  });
  return { root, storage };
}

// --- S144-T-1266: ?theme= takes the WHOLE value, never a whitelisted prefix.

test("queryTheme: a whitelisted name is taken", () => {
  install({ search: "?theme=moonlit" });
  assert.strictEqual(queryTheme(), "moonlit");
  install({ search: "?overlay=1&theme=ember" });
  assert.strictEqual(queryTheme(), "ember");
});

test("queryTheme: a longer value is not cut down to a whitelisted prefix", () => {
  for (const search of [
    "?theme=terminal2", "?theme=ember-old", "?theme=arcane;x",
    "?theme=moonlit_v2", "?theme=hextech.css", "?theme=bloodmoon%20",
    "?theme=arcane%00",
  ]) {
    install({ search });
    assert.strictEqual(queryTheme(), null, search);
  }
});

test("queryTheme: the value is percent-decoded like any query parameter", () => {
  install({ search: "?theme=%61rcane" });
  assert.strictEqual(queryTheme(), "arcane");
});

test("queryTheme: the FIRST theme= wins, a later one never rescues it", () => {
  install({ search: "?theme=terminal2&theme=arcane" });
  assert.strictEqual(queryTheme(), null);
  install({ search: "?theme=ember&theme=arcane" });
  assert.strictEqual(queryTheme(), "ember");
});

test("queryTheme: absent, empty, other keys and case variants are null", () => {
  for (const search of ["", "?", "?theme=", "?xtheme=arcane",
    "?themes=arcane", "?theme=Arcane", "?THEME=arcane"]) {
    install({ search });
    assert.strictEqual(queryTheme(), null, search);
  }
});

test("queryTheme: no location (non-window realm) is null, not a throw", () => {
  install();
  delete globalThis.location;
  assert.strictEqual(queryTheme(), null);
});

// --- S144-T-1267: the whitelist is read-only.

test("THEMES is frozen, so an importer cannot widen the whitelist", () => {
  assert.ok(Object.isFrozen(THEMES));
  assert.throws(() => { THEMES.push("evil"); }, TypeError);
  assert.throws(() => { THEMES[0] = "evil"; }, TypeError);
  assert.deepStrictEqual([...THEMES],
    ["hextech", "terminal", "ember", "bloodmoon", "moonlit", "arcane"]);
  const { root } = install();
  applyTheme("evil");
  assert.strictEqual(root.getAttribute("data-theme"), null);
});

// --- characterization of the rest of the module (unchanged behaviour).

test("applyTheme: hextech clears the attribute, others stamp it, junk is ignored", () => {
  const { root } = install();
  applyTheme("ember");
  assert.strictEqual(root.getAttribute("data-theme"), "ember");
  applyTheme("not-a-theme");
  assert.strictEqual(root.getAttribute("data-theme"), "ember");
  applyTheme(undefined);
  assert.strictEqual(root.getAttribute("data-theme"), "ember");
  applyTheme("hextech");
  assert.strictEqual(root.getAttribute("data-theme"), null);
});

test("readStoredTheme: whitelisted only; garbage and a throwing store are null", () => {
  install({ stored: "bloodmoon" });
  assert.strictEqual(readStoredTheme(), "bloodmoon");
  install({ stored: "bloodmoon " });
  assert.strictEqual(readStoredTheme(), null);
  install();
  assert.strictEqual(readStoredTheme(), null);
  install({ stored: "arcane", storageThrows: true });
  assert.strictEqual(readStoredTheme(), null);
});

test("saveTheme: persists whitelisted names only; a throwing store is silent", () => {
  const { storage } = install();
  saveTheme("terminal");
  assert.strictEqual(storage.m.get(THEME_KEY), "terminal");
  saveTheme("terminal2");
  assert.strictEqual(storage.m.get(THEME_KEY), "terminal");
  install({ storageThrows: true });
  assert.doesNotThrow(() => saveTheme("ember"));
});

test("resolveBootTheme: query > stored > default; a query never writes storage", () => {
  let env = install({ search: "?theme=moonlit", stored: "ember" });
  assert.strictEqual(resolveBootTheme(), "moonlit");
  assert.strictEqual(env.storage.m.get(THEME_KEY), "ember");
  install({ search: "?theme=terminal2", stored: "ember" });
  assert.strictEqual(resolveBootTheme(), "ember");
  install({ search: "?theme=terminal2" });
  assert.strictEqual(resolveBootTheme(), DEFAULT_THEME);
  env = install({ stored: "junk" });
  assert.strictEqual(resolveBootTheme(), DEFAULT_THEME);
  assert.ok(THEMES.includes(DEFAULT_THEME));
});

// --- S144-T-1269: the two inline pre-paint guards resolve exactly what the
// module resolves. They run in a plain <script> before the module graph, so
// they are hand copies; this runs each one against the same corpus.

function guardSource(file) {
  const html = readFileSync(join(WEB, file), "utf8");
  const m = html.match(/<script>\s*(\(function \(\) \{\s*var T = \[[\s\S]*?\}\)\(\);)\s*<\/script>/);
  assert.ok(m, `${file}: inline theme guard not found`);
  return m[1];
}

function runGuard(src, { search, stored, storageThrows }) {
  const root = fakeRoot();
  const storage = fakeStorage(stored);
  // A fresh vm realm carries only the ECMAScript builtins; URLSearchParams is
  // a host (window) API, so hand the guard the same one the page has.
  const ctx = {
    URLSearchParams,
    location: { search },
    document: { documentElement: root },
  };
  Object.defineProperty(ctx, "localStorage", {
    get() {
      if (storageThrows) throw new Error("SecurityError: storage disabled");
      return storage;
    },
  });
  vm.runInNewContext(src, ctx);
  return root.getAttribute("data-theme");
}

const CORPUS_SEARCH = [
  "", "?theme=moonlit", "?overlay=1&theme=ember", "?theme=terminal2",
  "?theme=ember-old", "?theme=arcane;x", "?theme=%61rcane",
  "?theme=terminal2&theme=arcane", "?theme=hextech", "?theme=Arcane",
  "?xtheme=moonlit", "?theme=", "?theme=bloodmoon%20",
];
const CORPUS_STORED = [undefined, "ember", "hextech", "junk", "terminal "];

for (const file of ["index.html", "ops.html"]) {
  test(`${file} pre-paint guard stamps what the module resolves`, () => {
    const src = guardSource(file);
    for (const search of CORPUS_SEARCH) {
      for (const stored of CORPUS_STORED) {
        for (const storageThrows of [false, true]) {
          const env = install({ search, stored, storageThrows });
          applyTheme(resolveBootTheme());
          const want = env.root.getAttribute("data-theme");
          const got = runGuard(src, { search, stored, storageThrows });
          assert.strictEqual(got, want,
            `${file} search=${search} stored=${stored} throws=${storageThrows}`);
        }
      }
    }
  });
}
