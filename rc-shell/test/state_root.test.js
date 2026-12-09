// rc-shell/test/state_root.test.js
//
// WA9 shell wiring (ADR-021 D7, s185 C47). C45a moved the backend's runtime
// state out of the install dir: in the packaged profile the service host
// writes launcher_status.json, the hotkey signal files and its logs under
// RC_STATE_ROOT. The shell must (1) hand that root to the host and (2) read
// those files from the same root, or an installed shell waits on a status
// file the host no longer writes. Dev behaviour is unchanged: the checkout is
// the state root and no RC_STATE_ROOT is passed.

"use strict";

const test = require("node:test");
const assert = require("node:assert");
const fs = require("fs");
const path = require("path");

const lch = require("../src/launcher");
const rcRoot = require("../src/rc_root");
const svc = require("../src/service_status");

const SRC = path.join(__dirname, "..", "src");
const MAIN = fs.readFileSync(path.join(SRC, "main.js"), "utf8");
const REPO = path.join(__dirname, "..", "..");
const RUNTIME_PATHS = fs.readFileSync(path.join(REPO, "core", "runtime_paths.py"), "utf8");

const BACKEND = path.resolve("C:/Program Files/Amberstone/resources/backend");
const USERDATA = path.resolve("D:/fixtures/AppData/Roaming/Amberstone");

test("the env name and folder match core/runtime_paths.py", () => {
  assert.strictEqual(lch.STATE_ROOT_ENV, "RC_STATE_ROOT");
  assert.ok(RUNTIME_PATHS.includes('STATE_ROOT_ENV = "' + lch.STATE_ROOT_ENV + '"'));
  assert.ok(RUNTIME_PATHS.includes('BACKEND_DIR = "' + lch.BACKEND_STATE_DIR + '"'));
});

test("stateRootFor: an installed packaged build relocates to <userData>/backend", () => {
  const s = lch.stateRootFor({ profile: "packaged", isPackaged: true, env: {}, userDataDir: USERDATA, root: BACKEND });
  assert.deepStrictEqual(s, { root: path.join(USERDATA, "backend"), source: "userData", relocated: true });
});

test("stateRootFor: dev is the backend root, whatever the env says", () => {
  for (const isPackaged of [true, false]) {
    const s = lch.stateRootFor({ profile: "dev", isPackaged, env: { RC_STATE_ROOT: "D:/elsewhere" }, userDataDir: USERDATA, root: BACKEND });
    assert.deepStrictEqual(s, { root: BACKEND, source: "backend", relocated: false });
  }
});

test("stateRootFor: an inherited absolute RC_STATE_ROOT wins in packaged (QA isolation); a relative one is ignored", () => {
  const qa = path.resolve("E:/test/qa/state");
  const s = lch.stateRootFor({ profile: "packaged", isPackaged: true, env: { RC_STATE_ROOT: qa }, userDataDir: USERDATA, root: BACKEND });
  assert.deepStrictEqual(s, { root: qa, source: "env", relocated: true });
  const rel = lch.stateRootFor({ profile: "packaged", isPackaged: true, env: { RC_STATE_ROOT: "rel/dir" }, userDataDir: USERDATA, root: BACKEND });
  assert.strictEqual(rel.source, "userData");
  const unc = lch.stateRootFor({ profile: "packaged", isPackaged: true, env: { RC_STATE_ROOT: "\\\\srv\\share" }, userDataDir: USERDATA, root: BACKEND });
  assert.strictEqual(unc.source, "userData", "no state root on a network share");
});

test("stateRootFor: a checkout run of the packaged profile never touches the real per-user folder", () => {
  const s = lch.stateRootFor({ profile: "packaged", isPackaged: false, env: {}, userDataDir: USERDATA, root: BACKEND });
  assert.deepStrictEqual(s, { root: BACKEND, source: "backend", relocated: false });
  assert.strictEqual(lch.stateRootFor({ profile: "packaged", isPackaged: true, env: {}, root: null }).root, null);
});

test("hostEnvironment: RC_STATE_ROOT set only when handed over; inherited spellings stripped", () => {
  const st = path.join(USERDATA, "backend");
  const env = lch.hostEnvironment({ PATH: "p", rc_state_root: "stale", Rc_State_Root: "x" }, null, st);
  assert.strictEqual(env.RC_STATE_ROOT, st);
  assert.deepStrictEqual(Object.keys(env).sort(), ["PATH", "RC_STATE_ROOT"]);
  const dev = lch.hostEnvironment({ PATH: "p", RC_STATE_ROOT: "stale" }, null, null);
  assert.ok(!("RC_STATE_ROOT" in dev), "dev passes none");
  assert.ok(!("RC_STATE_ROOT" in lch.hostEnvironment({}, null, "relative/dir")), "never a relative root");
});

test("the shell reads the status and signal files from the state root it handed over", () => {
  const st = lch.stateRootFor({ profile: "packaged", isPackaged: true, env: {}, userDataDir: USERDATA, root: BACKEND }).root;
  const env = lch.hostEnvironment({}, null, st);
  // The host writes <RC_STATE_ROOT>/ops/runtime/launcher_status.json (service_host.py).
  const hostWrites = path.join(env.RC_STATE_ROOT, "ops", "runtime", svc.STATUS_FILE_NAME);
  assert.strictEqual(rcRoot.runtimeFile(st, svc.STATUS_FILE_NAME), hostWrites);
  assert.strictEqual(rcRoot.signalPaths(st).activeToggle,
    path.join(env.RC_STATE_ROOT, "ops", "runtime", rcRoot.SIGNAL_FILES.activeToggle));
});

test("main.js wiring: one stateRoot feeds the host env, the status reads, the signal watch and the token", () => {
  assert.ok(MAIN.includes("lch.stateRootFor({"), "the state root is resolved by the pure helper");
  assert.ok(MAIN.includes("userDataDir: app.getPath(\"userData\")"));
  assert.ok(MAIN.includes("lch.hostEnvironment(process.env, shellToken, stateRelocated ? stateRoot : null)"));
  assert.ok(MAIN.includes("rcRoot.signalPaths(stateRoot)"));
  assert.ok(MAIN.includes("lch.dashTokenPath(stateRoot)"));
  const statusReads = MAIN.match(/svc\.readStatus\(rcRoot\.runtimeFile\((\w+), svc\.STATUS_FILE_NAME\)\)/g) || [];
  assert.ok(statusReads.length >= 2, "both status reads found");
  for (const r of statusReads) {
    assert.ok(r.includes("runtimeFile(stateRoot,"), "status read from the state root: " + r);
  }
  assert.ok(!MAIN.includes("rcRoot.signalPaths(backendRoot)"));
  assert.ok(!/console\.\w+\([^)]*stateRoot\)/.test(MAIN), "the state root path is never logged");
});
