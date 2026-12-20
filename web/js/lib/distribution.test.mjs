// RM-2164: the distribution flag reader. Run: node --test web/js/lib/distribution.test.mjs
import test from "node:test";
import assert from "node:assert/strict";
import { isDistribution, unlessDistribution } from "./distribution.js";

const page = (dataset) => ({ body: { dataset } });

test("a personal-tool page (no attribute) is not a distribution", () => {
  assert.equal(isDistribution(page({})), false);
  assert.equal(isDistribution(page({ distribution: "0" })), false);
  assert.equal(isDistribution(page({ distribution: "" })), false);
});

test("only data-distribution=1 marks a distributed build", () => {
  assert.equal(isDistribution(page({ distribution: "1" })), true);
  assert.equal(isDistribution(page({ distribution: "true" })), false);
});

test("a missing document or body never throws and reads as personal", () => {
  assert.equal(isDistribution(null), false);
  assert.equal(isDistribution(undefined), false);
  assert.equal(isDistribution({}), false);
  assert.equal(isDistribution({ body: {} }), false);
});

test("unlessDistribution passes the value through on the personal tool", () => {
  assert.equal(unlessDistribution("L6 hit", page({})), "L6 hit");
  assert.equal(unlessDistribution("L6 hit", page({ distribution: "1" })), null);
});

// S144-T-2770 (true-audit s144t689): the flag is the exact string the server
// stamps (dashboard/_static.py inject_distribution_flag writes
// data-distribution="1"). A coerced or padded value is not a stamp, and a
// non-object document or dataset never throws.
test("only the exact stamped string marks a distribution - no coercion", () => {
  for (const v of [1, true, " 1", "1 ", "01", "1.0", ["1"], { toString: () => "1" }]) {
    assert.equal(isDistribution(page({ distribution: v })), false, String(v));
  }
});

test("a non-object document, body or dataset reads as personal and never throws", () => {
  for (const doc of [0, 5, "", "x", true, false, Symbol("d")]) {
    assert.equal(isDistribution(doc), false);
  }
  assert.equal(isDistribution({ body: null }), false);
  assert.equal(isDistribution({ body: "x" }), false);
  assert.equal(isDistribution({ body: { dataset: null } }), false);
  assert.equal(isDistribution({ body: { dataset: "1" } }), false);
});

test("unlessDistribution keeps a falsy value as is on the personal tool", () => {
  for (const v of [undefined, null, 0, "", false]) {
    assert.equal(unlessDistribution(v, page({})), v);
  }
  assert.equal(unlessDistribution(0, page({ distribution: "1" })), null);
});

// S144-T-2770: the header says the distribution state "is decided once when
// the page is served and never changes while it is open". isDistribution()
// re-reads the DOM on every call, so that claim holds only while no web/js
// source writes the attribute; a writer (a debug query flag, a mock toggle)
// would turn the gate off from the client. Pin it.
test("no web/js source writes, removes or toggles the distribution flag", async () => {
  const fs = await import("node:fs");
  const path = await import("node:path");
  const { fileURLToPath } = await import("node:url");
  const root = fileURLToPath(new URL("../", import.meta.url));
  const files = [];
  const walk = (d) => {
    for (const e of fs.readdirSync(d, { withFileTypes: true })) {
      const p = path.join(d, e.name);
      if (e.isDirectory()) {
        if (e.name !== "node_modules") walk(p);
      } else if (/\.m?js$/.test(e.name) && !/\.test\.mjs$/.test(e.name)) {
        files.push(p);
      }
    }
  };
  walk(root);
  // An empty walk would pass the scan vacuously: anchor it on the callers.
  assert.ok(files.length > 50, `only ${files.length} web/js sources found`);
  for (const caller of ["main.js", path.join("panels", "right_now.js"),
    path.join("panels", "active_match.js"), path.join("lib", "distribution.js")]) {
    assert.ok(files.includes(path.join(root, caller)), caller);
  }
  const writers = [
    /dataset\s*(?:\.\s*distribution|\[\s*["'`]distribution["'`]\s*\])\s*(?:[-+*/|&?]{0,3})=(?!=)/,
    /(?:set|remove|toggle)Attribute(?:NS)?\s*\([^)]*["'`]data-distribution["'`]/,
    /delete\s+[\w$.\[\]"'`]*\bdistribution\b/,
    /Object\.assign\s*\(\s*[\w$.]*dataset\b/,
  ];
  const hits = [];
  for (const f of files) {
    const src = fs.readFileSync(f, "utf8");
    for (const rx of writers) {
      if (rx.test(src)) hits.push(`${path.relative(root, f)} ${rx}`);
    }
  }
  assert.deepEqual(hits, []);
});
