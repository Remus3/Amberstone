// rc-gep/test/data_dir_true_audit.test.mjs
//
// First true-audit pass over rc-gep/src/data_dir.js (S144-T-2771..2773).
// assertDataDir is the one guard that keeps every rc-gep runtime write out of
// the app bundle, the install dir and the source tree. Pins:
//   - S144-T-2771: a child whose NAME starts with ".." (for example
//     "<repo>/..spool") is INSIDE its parent; the old prefix test
//     rel.startsWith("..") read it as outside and let the write through;
//   - S144-T-2772: a directory reached through a junction / symlink that
//     points into a forbidden root is refused (the lexical check alone saw
//     only the link's own location);
//   - S144-T-2773: defaultUserDataDir tolerates a null opts and treats a
//     blank APPDATA / XDG_CONFIG_HOME / RC_GEP_USER_DATA as unset instead of
//     building a whitespace-relative path.
// Run: node --test
//
// ASCII only.

import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";

import { assertDataDir, defaultUserDataDir, forbiddenRoots, APP_NAME } from "../src/data_dir.js";

const GEP_ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const REPO_ROOT = path.resolve(GEP_ROOT, "..");

function tmpDir() {
  return fs.mkdtempSync(path.join(os.tmpdir(), "rcgep-dd-audit-"));
}

// --- characterization -------------------------------------------------------

test("forbiddenRoots names the repo / resources dir and the executable dir", () => {
  const roots = forbiddenRoots();
  assert.ok(roots.includes(REPO_ROOT), roots.join(","));
  assert.ok(roots.includes(path.dirname(process.execPath)), roots.join(","));
});

test("a dot-dot walk back into the bundle is refused after resolve", () => {
  const dir = tmpDir();
  try {
    const sneaky = path.join(dir, path.relative(dir, path.join(GEP_ROOT, "spool")));
    assert.throws(() => assertDataDir(sneaky, "spool"), /userData/);
  } finally {
    fs.rmSync(dir, { recursive: true, force: true });
  }
});

test("a sibling of the repo root that shares its name prefix is accepted", () => {
  // "<parent>/<repo>-data" is NOT inside "<parent>/<repo>": no prefix match.
  const dir = tmpDir();
  try {
    assert.equal(assertDataDir(dir + "x", "spool"), path.resolve(dir + "x"));
  } finally {
    fs.rmSync(dir, { recursive: true, force: true });
  }
});

test("on win32 a case-variant of the bundle path is still refused", { skip: process.platform !== "win32" }, () => {
  assert.throws(() => assertDataDir(GEP_ROOT.toUpperCase(), "spool"), /userData/);
  assert.throws(() => assertDataDir(path.join(GEP_ROOT, "src").toLowerCase(), "spool"), /userData/);
});

// --- S144-T-2771: ".."-prefixed child names -----------------------------------

test("S144-T-2771: a child named '..x' inside a forbidden root is refused", () => {
  for (const bad of [
    path.join(REPO_ROOT, "..spool"),
    path.join(GEP_ROOT, "..data", "spool"),
    path.join(path.dirname(process.execPath), "...", "x"),
  ]) {
    assert.throws(() => assertDataDir(bad, "spool"), /userData/, bad);
  }
});

test("S144-T-2771: a real parent-walk out of a forbidden root is still accepted", () => {
  const dir = tmpDir();
  try {
    const inner = path.join(dir, "..x", "y");
    assert.equal(assertDataDir(inner, "spool"), path.resolve(inner));
  } finally {
    fs.rmSync(dir, { recursive: true, force: true });
  }
});

// --- S144-T-2772: links into a forbidden root ------------------------------

test("S144-T-2772: a junction / symlink pointing into the bundle is refused", () => {
  const dir = tmpDir();
  try {
    const link = path.join(dir, "link");
    fs.symlinkSync(GEP_ROOT, link, "junction");
    assert.throws(() => assertDataDir(link, "spool"), /userData/);
    // A not-yet-created child under the link resolves through it too.
    assert.throws(() => assertDataDir(path.join(link, "spool", "deeper"), "spool"), /userData/);
  } finally {
    fs.rmSync(dir, { recursive: true, force: true });
  }
});

test("S144-T-2772: a link to a directory outside every root is accepted", () => {
  const dir = tmpDir();
  const target = tmpDir();
  try {
    const link = path.join(dir, "link");
    fs.symlinkSync(target, link, "junction");
    assert.equal(assertDataDir(link, "spool"), path.resolve(link));
    // A path that does not exist at all is still judged (lexically) and accepted.
    const missing = path.join(dir, "not", "yet", "made");
    assert.equal(assertDataDir(missing, "spool"), path.resolve(missing));
  } finally {
    fs.rmSync(dir, { recursive: true, force: true });
    fs.rmSync(target, { recursive: true, force: true });
  }
});

// --- S144-T-2773: defaultUserDataDir input validation -------------------------

test("S144-T-2773: defaultUserDataDir(null) does not throw", () => {
  const got = defaultUserDataDir(null);
  assert.equal(typeof got, "string");
  assert.ok(got.length > 0);
});

test("S144-T-2773: blank env values are treated as unset", () => {
  const home = path.join(os.tmpdir(), "rcgep-home");
  assert.equal(
    defaultUserDataDir({ env: { APPDATA: "   " }, platform: "win32", homedir: home }),
    path.join(home, "AppData", "Roaming", APP_NAME)
  );
  assert.equal(
    defaultUserDataDir({ env: { XDG_CONFIG_HOME: "  " }, platform: "linux", homedir: home }),
    path.join(home, ".config", APP_NAME)
  );
  assert.equal(
    defaultUserDataDir({ env: { RC_GEP_USER_DATA: "  ", APPDATA: path.join(home, "R") }, platform: "win32", homedir: home }),
    path.join(home, "R", APP_NAME)
  );
  // A non-string env value (a test double, a bad shim) is ignored, not called.
  assert.equal(
    defaultUserDataDir({ env: { RC_GEP_USER_DATA: 42, APPDATA: path.join(home, "R") }, platform: "win32", homedir: home }),
    path.join(home, "R", APP_NAME)
  );
});

test("S144-T-2773: a surrounding-space APPDATA is trimmed, not kept", () => {
  const home = path.join(os.tmpdir(), "rcgep-home");
  assert.equal(
    defaultUserDataDir({ env: { APPDATA: "  " + path.join(home, "R") + "  " }, platform: "win32", homedir: home }),
    path.join(home, "R", APP_NAME)
  );
});
