// rc-gep/test/data_dir.test.mjs
//
// s185 C42 (REL-6 follow-up): every runtime write in rc-gep lands under the
// app's userData directory, never inside the app bundle. In a packaged build
// the bundle is a read-only app.asar, so a spool or review written next to
// src/ would fail on the first RC-down event. Pins:
//   - src/data_dir.js assertDataDir refuses an empty dir, the source tree, the
//     install / resources dir and the executable's dir;
//   - the Forwarder needs an injected dataDir (or spoolPath) and refuses one
//     inside the bundle; its spool lands at <dataDir>/spool/events.jsonl;
//   - main.js resolveDataDir reads app.getPath("userData"), and the plain-node
//     --replay path mirrors Electron's default (or RC_GEP_USER_DATA);
//   - a static sweep: no shipped file that writes to disk derives a path from
//     its own location (import.meta.url, __dirname, getAppPath, resourcesPath,
//     execPath), and every writer goes through assertDataDir.
// Run: node --test
//
// ASCII only.

import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";

import { assertDataDir, defaultUserDataDir, APP_NAME } from "../src/data_dir.js";
import { Forwarder, spoolPathFor } from "../src/forward.js";
import { resolveDataDir } from "../src/main.js";

const GEP_ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const REPO_ROOT = path.resolve(GEP_ROOT, "..");
const PKG = JSON.parse(fs.readFileSync(path.join(GEP_ROOT, "package.json"), "utf8"));

function tmpDir() {
  return fs.mkdtempSync(path.join(os.tmpdir(), "rcgep-data-"));
}

// --- assertDataDir ----------------------------------------------------------

test("assertDataDir refuses empty, bundle, repo and executable dirs", () => {
  for (const bad of [undefined, null, "", "   "]) {
    assert.throws(() => assertDataDir(bad, "spool"), /userData/, String(bad));
  }
  for (const bad of [
    GEP_ROOT,
    path.join(GEP_ROOT, "spool"),
    path.join(GEP_ROOT, "src"),
    REPO_ROOT,
    path.dirname(process.execPath),
    path.join(path.dirname(process.execPath), "data"),
  ]) {
    assert.throws(() => assertDataDir(bad, "spool"), /userData/, bad);
  }
});

test("assertDataDir accepts a directory outside the bundle", () => {
  const dir = tmpDir();
  try {
    assert.equal(assertDataDir(dir, "spool"), path.resolve(dir));
  } finally {
    fs.rmSync(dir, { recursive: true, force: true });
  }
});

// --- Forwarder spool --------------------------------------------------------

test("Forwarder without a dataDir or spoolPath refuses to construct", () => {
  assert.throws(() => new Forwarder({}), /userData/);
  assert.throws(() => new Forwarder(), /userData/);
});

test("Forwarder refuses a spool inside the app bundle", () => {
  assert.throws(() => new Forwarder({ dataDir: GEP_ROOT }), /userData/);
  assert.throws(() => new Forwarder({ dataDir: path.join(GEP_ROOT, "src") }), /userData/);
  assert.throws(
    () => new Forwarder({ spoolPath: path.join(GEP_ROOT, "spool", "events.jsonl") }),
    /userData/
  );
  assert.throws(
    () => new Forwarder({ spoolPath: path.join(path.dirname(process.execPath), "events.jsonl") }),
    /userData/
  );
});

test("Forwarder spool lands under the injected dataDir, never the bundle", async () => {
  const dir = tmpDir();
  const bundleSpool = path.join(GEP_ROOT, "spool");
  const hadBundleSpool = fs.existsSync(bundleSpool);
  try {
    const f = new Forwarder({
      // A loopback port nothing listens on: the send fails fast and spools.
      endpoint: "http://127.0.0.1:1/api/tft/gep",
      dataDir: dir,
      retries: 0,
      timeoutMs: 500,
    });
    assert.equal(f.spoolPath, path.join(dir, "spool", "events.jsonl"));
    assert.equal(spoolPathFor(dir), f.spoolPath);
    const res = await f.send({ type: "new-game-event", event: { name: "round_start" } });
    assert.equal(res.spooled, true);
    assert.ok(fs.existsSync(f.spoolPath), "spool file missing under dataDir");
    assert.equal(fs.existsSync(bundleSpool), hadBundleSpool, "a spool appeared inside rc-gep/");
  } finally {
    fs.rmSync(dir, { recursive: true, force: true });
  }
});

// --- main.js resolveDataDir -------------------------------------------------

test("resolveDataDir reads app.getPath('userData') when an app is given", () => {
  const dir = tmpDir();
  try {
    const asked = [];
    const app = { getPath: (name) => (asked.push(name), dir) };
    assert.equal(resolveDataDir({ app }), path.resolve(dir));
    assert.deepEqual(asked, ["userData"]);
  } finally {
    fs.rmSync(dir, { recursive: true, force: true });
  }
});

test("resolveDataDir refuses an app whose userData points into the bundle", () => {
  const app = { getPath: () => path.join(GEP_ROOT, "userData") };
  assert.throws(() => resolveDataDir({ app }), /userData/);
});

test("plain-node --replay mirrors Electron's default userData", () => {
  assert.equal(APP_NAME, PKG.productName);
  const home = path.join(os.tmpdir(), "rcgep-home");
  assert.equal(
    defaultUserDataDir({ env: { APPDATA: path.join(home, "Roaming") }, platform: "win32", homedir: home }),
    path.join(home, "Roaming", APP_NAME)
  );
  assert.equal(
    defaultUserDataDir({ env: {}, platform: "darwin", homedir: home }),
    path.join(home, "Library", "Application Support", APP_NAME)
  );
  assert.equal(
    defaultUserDataDir({ env: { XDG_CONFIG_HOME: path.join(home, "cfg") }, platform: "linux", homedir: home }),
    path.join(home, "cfg", APP_NAME)
  );
  assert.equal(
    defaultUserDataDir({ env: {}, platform: "linux", homedir: home }),
    path.join(home, ".config", APP_NAME)
  );
  // An explicit override wins.
  assert.equal(
    defaultUserDataDir({ env: { RC_GEP_USER_DATA: path.join(home, "x") }, platform: "win32", homedir: home }),
    path.join(home, "x")
  );
  const viaMain = resolveDataDir({ env: { RC_GEP_USER_DATA: path.join(home, "y") } });
  assert.equal(viaMain, path.resolve(path.join(home, "y")));
});

// --- static sweep: no shipped writer targets the bundle ---------------------

const WRITE_CALL =
  /\b(writeFile|writeFileSync|appendFile|appendFileSync|mkdir|mkdirSync|createWriteStream|rename|renameSync|copyFile|copyFileSync|unlink|unlinkSync|rm|rmSync|truncate|truncateSync|symlink|cp|cpSync)\s*\(/;
const SELF_PATH = /import\.meta\.url|__dirname|__filename|getAppPath|resourcesPath|process\.execPath|MODULE_DIR|APP_ROOT/;

function shippedCode() {
  const out = [];
  for (const top of ["src", "renderer"]) {
    const walk = (dir) => {
      for (const ent of fs.readdirSync(dir, { withFileTypes: true })) {
        const full = path.join(dir, ent.name);
        if (ent.isDirectory()) walk(full);
        else if (/\.(m?js|cjs)$/.test(ent.name)) out.push(full);
      }
    };
    walk(path.join(GEP_ROOT, top));
  }
  return out;
}

// Strip // line comments and /* */ blocks so prose does not count as a call.
function codeOnly(text) {
  return text.replace(/\/\*[\s\S]*?\*\//g, "").replace(/(^|[^:"'])\/\/.*$/gm, "$1");
}

function sweepViolations(name, text) {
  const code = codeOnly(text);
  if (!WRITE_CALL.test(code)) return [];
  const out = [];
  if (SELF_PATH.test(code)) out.push(name + ": writes to disk and derives a path from its own location");
  if (!/\bassertDataDir\s*\(/.test(code)) out.push(name + ": writes to disk without assertDataDir");
  return out;
}

test("sweep positive control: a bundle-relative writer is flagged", () => {
  const bad = [
    'const d = path.dirname(fileURLToPath(import.meta.url));',
    'await fsp.appendFile(path.join(d, "..", "spool", "e.jsonl"), line);',
  ].join("\n");
  assert.equal(sweepViolations("bad.js", bad).length, 2);
  const cjs = 'fs.writeFileSync(path.join(__dirname, "x.json"), "{}");';
  assert.ok(sweepViolations("bad.cjs", cjs).length >= 1);
  const good = 'const dir = assertDataDir(opts.dataDir, "x"); await fsp.mkdir(dir);';
  assert.deepEqual(sweepViolations("good.js", good), []);
  // A reader with no write call is not a writer.
  assert.deepEqual(sweepViolations("reader.js", 'const p = path.join(__dirname, "a.html");'), []);
});

test("no shipped file writes into the app bundle", () => {
  const files = shippedCode();
  assert.ok(files.length >= 10, "walk found " + files.length);
  const writers = [];
  const problems = [];
  for (const f of files) {
    const rel = path.relative(GEP_ROOT, f).split(path.sep).join("/");
    const text = fs.readFileSync(f, "utf8");
    if (WRITE_CALL.test(codeOnly(text))) writers.push(rel);
    problems.push(...sweepViolations(rel, text));
  }
  // An empty writer list would pass vacuously: the two known writers anchor it.
  assert.ok(writers.includes("src/forward.js"), writers.join(","));
  assert.ok(writers.includes("src/lol_recorder.js"), writers.join(","));
  assert.deepEqual(problems, []);
});

test("main.js passes the resolved userData dir to every writer", () => {
  const text = codeOnly(fs.readFileSync(path.join(GEP_ROOT, "src", "main.js"), "utf8"));
  assert.doesNotMatch(text, /defaultSpoolPath/);
  assert.match(text, /new Forwarder\(\{[^}]*dataDir[^}]*\}\)/);
  assert.match(text, /createLolStore\(\{[^}]*userDataDir:\s*dataDir/);
  assert.match(text, /resolveDataDir\(/);
  for (const f of shippedCode()) {
    assert.doesNotMatch(fs.readFileSync(f, "utf8"), /defaultSpoolPath/, f);
  }
});
