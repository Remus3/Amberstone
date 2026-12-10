// rc-shell/test/launcher_wiring.test.js
//
// PKG-6 (docs/PACKAGING_PLAN.md section 4): the shell becomes the launcher.
// Two layers, like nav_guard.test.js:
//   1. the pure decisions in src/launcher.js (no electron, real asserts), and
//   2. source contracts on src/main.js, electron-builder.yml and package.json
//      (main.js imports electron, so node cannot load it; the wiring is pinned
//      by its text instead).
//
// Every path here is COMPUTED at runtime (os.tmpdir() based) - no drive-root
// literal lives in this file (pre-push sweep). The filesystem is a fake probe.
// NO electron. Run with: npm test

"use strict";

const test = require("node:test");
const assert = require("node:assert");
const fs = require("fs");
const os = require("os");
const path = require("path");

const lch = require("../src/launcher");
const svc = require("../src/service_status");

const SRC = path.join(__dirname, "..", "src");
const MAIN_SRC = fs.readFileSync(path.join(SRC, "main.js"), "utf8");
const BUILDER_YML = fs.readFileSync(path.join(__dirname, "..", "electron-builder.yml"), "utf8");
const PKG = JSON.parse(fs.readFileSync(path.join(__dirname, "..", "package.json"), "utf8"));

const BASE = path.join(os.tmpdir(), "rc-pkg6-fixture");
const ROOT = path.join(BASE, "backend");
const HOST = path.join(ROOT, "ops", "launcher", "service_host.py");
const EMBED = path.join(ROOT, "python-embed", "python.exe");
const LOCALAPPDATA = path.join(BASE, "localappdata");
const DEV_PY = path.join(LOCALAPPDATA, "Programs", "Python", "Python314", "python.exe");
const OVERRIDE_PY = path.join(BASE, "custom", "python.exe");
const ORIGIN = "https://127.0.0.1:8888";
// A45b: the embedded runtime is used only when its build stamp
// (tools/build_python_embed.py STAMP_NAME) names this tree's lock.
const STAMP = path.join(ROOT, "python-embed", "EMBED_STAMP.json");
const LOCK = path.join(ROOT, "requirements.txt");
const LOCK_TEXT = "anthropic==1.11.0 \\\r\n    --hash=sha256:0123\r\n";

function fakeFs(files) {
  const set = new Set(files);
  return (p) => (set.has(p) ? "file" : null);
}

function sha256Hex(text) {
  return require("crypto").createHash("sha256").update(Buffer.from(text, "utf8")).digest("hex");
}

function stampFor(lockText) {
  return JSON.stringify({
    tool: "tools/build_python_embed.py",
    cpython: { version: "3.14.4" },
    requirements_sha256: sha256Hex(lockText),
  });
}

// path -> file bytes (Buffer) or null, like the module's default reader.
function fakeRead(files) {
  return (p) => (Object.prototype.hasOwnProperty.call(files, p) ? Buffer.from(files[p], "utf8") : null);
}

const FIT = fakeRead({ [STAMP]: stampFor(LOCK_TEXT), [LOCK]: LOCK_TEXT });
const UNSTAMPED = fakeRead({ [LOCK]: LOCK_TEXT });

// ---- profile + opt-out ---------------------------------------------------------

test("resolveProfile: packaged by default when packaged, dev for a checkout launch", () => {
  assert.deepStrictEqual(lch.resolveProfile({ isPackaged: true }).profile, "packaged");
  assert.deepStrictEqual(lch.resolveProfile({ isPackaged: false }).profile, "dev");
  assert.strictEqual(lch.resolveProfile({}).profile, "packaged", "unknown = the safe loopback profile");
});

test("resolveProfile: argv beats env beats default; a bad value is skipped and reported", () => {
  const r = lch.resolveProfile({
    isPackaged: true,
    argv: ["x", "--profile=dev"],
    env: { RC_LAUNCHER_PROFILE: "packaged" },
  });
  assert.strictEqual(r.profile, "dev");
  assert.strictEqual(r.source, "argv");
  const e = lch.resolveProfile({ isPackaged: true, argv: ["--profile", "evil"], env: { RC_LAUNCHER_PROFILE: "dev" } });
  assert.strictEqual(e.profile, "dev");
  assert.strictEqual(e.source, "env");
  assert.deepStrictEqual(e.rejected, [{ source: "argv", reason: "unknown-profile" }]);
});

test("hostDisabled: --no-host or RC_SHELL_NO_HOST=1 turns the host off, nothing else does", () => {
  assert.strictEqual(lch.hostDisabled({ argv: ["a", "--no-host"] }), "argv");
  assert.strictEqual(lch.hostDisabled({ env: { RC_SHELL_NO_HOST: "1" } }), "env");
  assert.strictEqual(lch.hostDisabled({ env: { RC_SHELL_NO_HOST: "true" } }), "env");
  assert.strictEqual(lch.hostDisabled({ env: { RC_SHELL_NO_HOST: "0" } }), null);
  assert.strictEqual(lch.hostDisabled({ env: { RC_SHELL_NO_HOST: "" } }), null);
  assert.strictEqual(lch.hostDisabled({ argv: ["--no-hostile"] }), null);
});

// ---- interpreter ----------------------------------------------------------------

test("resolvePython: RC_PYTHON, then a checkout takes the canonical interpreter BEFORE python-embed; packaged = embed only", () => {
  const all = fakeFs([OVERRIDE_PY, EMBED, DEV_PY]);
  const env = { RC_PYTHON: OVERRIDE_PY, LOCALAPPDATA };
  assert.strictEqual(lch.resolvePython({ root: ROOT, env, isPackaged: true, probe: all, read: FIT }).source, "env");
  assert.strictEqual(lch.resolvePython({ root: ROOT, env, isPackaged: false, probe: all, read: FIT }).source, "env");
  const noOverride = { LOCALAPPDATA };
  const embedded = lch.resolvePython({ root: ROOT, env: noOverride, isPackaged: true, probe: all, read: FIT });
  assert.strictEqual(embedded.python, EMBED);
  assert.strictEqual(embedded.source, "embedded");
  // A45b: a checkout launch (dev profile) runs the checkout's canonical
  // interpreter even when a python-embed (fit or not) sits in the checkout.
  const checkout = lch.resolvePython({ root: ROOT, env: noOverride, isPackaged: false, probe: all, read: FIT });
  assert.strictEqual(checkout.python, DEV_PY);
  assert.strictEqual(checkout.source, "canonical");
  assert.deepStrictEqual(checkout.rejected, []);
  const checkoutEmbedOnly = lch.resolvePython({ root: ROOT, env: noOverride, isPackaged: false, probe: fakeFs([EMBED]), read: FIT });
  assert.strictEqual(checkoutEmbedOnly.source, "embedded", "no canonical: a FIT embed is the checkout fallback");
  assert.deepStrictEqual(checkoutEmbedOnly.rejected, [{ source: "canonical", reason: "missing" }]);
  const devOnly = fakeFs([DEV_PY]);
  assert.strictEqual(lch.resolvePython({ root: ROOT, env: noOverride, isPackaged: false, probe: devOnly }).python, DEV_PY);
  const packagedNone = lch.resolvePython({ root: ROOT, env: noOverride, isPackaged: true, probe: devOnly });
  assert.strictEqual(packagedNone.python, null, "a packaged build never falls back to a machine interpreter");
  assert.strictEqual(packagedNone.reason, "no-interpreter");
});

test("resolvePython: an unstamped python-embed (the s146 stale 3.11 runtime) is refused by name, never picked", () => {
  const noOverride = { LOCALAPPDATA };
  const packaged = lch.resolvePython({ root: ROOT, env: noOverride, isPackaged: true, probe: fakeFs([EMBED]), read: UNSTAMPED });
  assert.strictEqual(packaged.python, null);
  assert.strictEqual(packaged.reason, "no-interpreter");
  assert.deepStrictEqual(packaged.rejected, [{ source: "embedded", reason: "no-stamp" }]);
  const checkout = lch.resolvePython({ root: ROOT, env: noOverride, isPackaged: false, probe: fakeFs([EMBED]), read: UNSTAMPED });
  assert.strictEqual(checkout.python, null, "a checkout with no canonical interpreter does not fall to a stale embed");
  assert.deepStrictEqual(checkout.rejected, [
    { source: "canonical", reason: "missing" },
    { source: "embedded", reason: "no-stamp" },
  ]);
});

test("resolvePython: an embed built from another lock, a malformed stamp or a missing lock is refused", () => {
  const env = { LOCALAPPDATA };
  const probe = fakeFs([EMBED]);
  const cases = [
    [{ [STAMP]: stampFor("anthropic==0.94.1\n"), [LOCK]: LOCK_TEXT }, "stale-lock"],
    [{ [STAMP]: stampFor(LOCK_TEXT.replace(/\r\n/g, "\n")), [LOCK]: LOCK_TEXT }, "stale-lock"],
    [{ [STAMP]: "not json", [LOCK]: LOCK_TEXT }, "bad-stamp"],
    [{ [STAMP]: JSON.stringify({ requirements_sha256: "abc" }), [LOCK]: LOCK_TEXT }, "bad-stamp"],
    [{ [STAMP]: JSON.stringify([sha256Hex(LOCK_TEXT)]), [LOCK]: LOCK_TEXT }, "bad-stamp"],
    [{ [STAMP]: stampFor(LOCK_TEXT) }, "no-lock"],
  ];
  for (const [files, reason] of cases) {
    const r = lch.resolvePython({ root: ROOT, env, isPackaged: true, probe, read: fakeRead(files) });
    assert.strictEqual(r.python, null, reason);
    assert.deepStrictEqual(r.rejected, [{ source: "embedded", reason }]);
  }
});

test("embedFitness: ok only for a python.exe whose stamp hashes this root's requirements.txt bytes", () => {
  assert.deepStrictEqual(lch.embedFitness({ root: ROOT, probe: fakeFs([EMBED]), read: FIT }), { fit: true, reason: "ok" });
  assert.deepStrictEqual(lch.embedFitness({ root: ROOT, probe: fakeFs([]), read: FIT }), { fit: false, reason: "missing" });
  assert.deepStrictEqual(lch.embedFitness({ root: "relative", probe: fakeFs([EMBED]), read: FIT }), { fit: false, reason: "no-root" });
  assert.strictEqual(lch.EMBED_STAMP_NAME, "EMBED_STAMP.json", "tools/build_python_embed.py STAMP_NAME");
});

test("embedFitness: the default reader hashes the real files byte-for-byte (CRLF kept)", () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "rc-a45b-"));
  try {
    fs.mkdirSync(path.join(dir, "python-embed"));
    fs.writeFileSync(path.join(dir, "python-embed", "python.exe"), "");
    fs.writeFileSync(path.join(dir, "requirements.txt"), Buffer.from(LOCK_TEXT, "utf8"));
    fs.writeFileSync(path.join(dir, "python-embed", "EMBED_STAMP.json"), stampFor(LOCK_TEXT));
    assert.deepStrictEqual(lch.embedFitness({ root: dir }), { fit: true, reason: "ok" });
    fs.writeFileSync(path.join(dir, "requirements.txt"), Buffer.from(LOCK_TEXT.replace(/\r\n/g, "\n"), "utf8"));
    assert.deepStrictEqual(lch.embedFitness({ root: dir }), { fit: false, reason: "stale-lock" });
    fs.unlinkSync(path.join(dir, "python-embed", "EMBED_STAMP.json"));
    assert.deepStrictEqual(lch.embedFitness({ root: dir }), { fit: false, reason: "no-stamp" });
  } finally {
    fs.rmSync(dir, { recursive: true, force: true });
  }
});

test("resolvePython: a relative or missing RC_PYTHON is refused, not trusted", () => {
  const r = lch.resolvePython({ root: ROOT, env: { RC_PYTHON: "python.exe" }, isPackaged: true, probe: fakeFs([EMBED]), read: FIT });
  assert.strictEqual(r.source, "embedded");
  assert.deepStrictEqual(r.rejected, [{ source: "env", reason: "not-absolute" }]);
  const m = lch.resolvePython({ root: ROOT, env: { RC_PYTHON: OVERRIDE_PY }, isPackaged: true, probe: fakeFs([EMBED]), read: FIT });
  assert.deepStrictEqual(m.rejected, [{ source: "env", reason: "missing" }]);
});

// ---- host launch plan -----------------------------------------------------------

test("hostLaunchPlan: the documented argv (-I, the host script, root, profile, parent pid)", () => {
  const plan = lch.hostLaunchPlan({
    root: ROOT, isPackaged: true, env: {}, argv: [], parentPid: 4242, probe: fakeFs([HOST, EMBED]), read: FIT,
  });
  assert.strictEqual(plan.enabled, true);
  assert.strictEqual(plan.command, EMBED);
  assert.deepStrictEqual(plan.args, ["-I", HOST, "--root", ROOT, "--profile", "packaged", "--parent-pid", "4242"]);
  assert.strictEqual(plan.cwd, ROOT);
  assert.strictEqual(plan.profile, "packaged");
});

test("hostLaunchPlan: each missing piece disables the host with a reason (the shell then runs as before)", () => {
  const base = { isPackaged: true, env: {}, argv: [], parentPid: 1, read: FIT };
  assert.strictEqual(lch.hostLaunchPlan(Object.assign({}, base, { root: null, probe: fakeFs([]) })).reason, "no-root");
  assert.strictEqual(lch.hostLaunchPlan(Object.assign({}, base, { root: ROOT, probe: fakeFs([EMBED]) })).reason, "no-host-script");
  assert.strictEqual(lch.hostLaunchPlan(Object.assign({}, base, { root: ROOT, probe: fakeFs([HOST]) })).reason, "no-interpreter");
  const off = lch.hostLaunchPlan(Object.assign({}, base, { root: ROOT, argv: ["--no-host"], probe: fakeFs([HOST, EMBED]) }));
  assert.strictEqual(off.enabled, false);
  assert.strictEqual(off.reason, "disabled:argv");
});

test("hostLaunchPlan: a checkout launch starts the host only when a profile is named (pre-cutover safety)", () => {
  const probe = fakeFs([HOST, DEV_PY]);
  const env = { LOCALAPPDATA };
  const bare = lch.hostLaunchPlan({ root: ROOT, isPackaged: false, env, argv: ["electron", "."], parentPid: 9, probe });
  assert.strictEqual(bare.enabled, false);
  assert.strictEqual(bare.reason, "checkout-launch-needs-profile");
  const dev = lch.hostLaunchPlan({ root: ROOT, isPackaged: false, env, argv: ["electron", ".", "--profile", "dev"], parentPid: 9, probe });
  assert.strictEqual(dev.enabled, true);
  assert.strictEqual(dev.profile, "dev");
  assert.strictEqual(dev.command, DEV_PY);
  assert.strictEqual(dev.pythonSource, "canonical");
  const viaEnv = lch.hostLaunchPlan({
    root: ROOT, isPackaged: false, env: { LOCALAPPDATA, RC_LAUNCHER_PROFILE: "dev" }, argv: [], parentPid: 9, probe,
  });
  assert.strictEqual(viaEnv.enabled, true);
  const bad = lch.hostLaunchPlan({ root: ROOT, isPackaged: false, env, argv: ["--profile=nope"], parentPid: 9, probe });
  assert.strictEqual(bad.enabled, false, "an unknown profile is not an opt-in");
});

test("hostLaunchPlan: a bogus parent pid is left out instead of passed through", () => {
  const plan = lch.hostLaunchPlan({ root: ROOT, isPackaged: true, env: {}, argv: [], parentPid: -3, probe: fakeFs([HOST, EMBED]), read: FIT });
  assert.ok(!plan.args.includes("--parent-pid"));
});

test("hostLaunchPlan: a --profile dev checkout launch beside a stale python-embed runs the canonical interpreter (A45b)", () => {
  const env = { LOCALAPPDATA };
  const argv = ["electron", ".", "--profile", "dev"];
  const dev = lch.hostLaunchPlan({ root: ROOT, isPackaged: false, env, argv, parentPid: 9, probe: fakeFs([HOST, EMBED, DEV_PY]), read: UNSTAMPED });
  assert.strictEqual(dev.enabled, true);
  assert.strictEqual(dev.command, DEV_PY);
  assert.strictEqual(dev.pythonSource, "canonical");
  assert.deepStrictEqual(dev.rejected, []);
  const stale = lch.hostLaunchPlan({ root: ROOT, isPackaged: true, env: {}, argv: [], parentPid: 9, probe: fakeFs([HOST, EMBED]), read: UNSTAMPED });
  assert.strictEqual(stale.enabled, false);
  assert.strictEqual(stale.reason, "no-interpreter");
  assert.deepStrictEqual(stale.rejected, [{ source: "embedded", reason: "no-stamp" }]);
  const warned = lch.hostLaunchPlan({
    root: ROOT, isPackaged: true, env: { RC_PYTHON: "python.exe" }, argv: [], parentPid: 9, probe: fakeFs([HOST, EMBED]), read: FIT,
  });
  assert.strictEqual(warned.enabled, true);
  assert.deepStrictEqual(warned.rejected, [{ source: "env", reason: "not-absolute" }], "an enabled plan still carries its refusals");
  const unnamed = lch.hostLaunchPlan({
    root: ROOT, isPackaged: false, env: { LOCALAPPDATA, RC_PYTHON: "python.exe" }, argv: ["electron", "."], parentPid: 9, probe: fakeFs([HOST, DEV_PY]),
  });
  assert.strictEqual(unnamed.reason, "checkout-launch-needs-profile");
  assert.deepStrictEqual(unnamed.rejected, [{ source: "env", reason: "not-absolute" }], "the no-profile refusal keeps them too");
});

test("bundledBackendDir: <resources>/backend, never inside an asar", () => {
  const res = path.join(BASE, "install", "resources");
  assert.strictEqual(lch.bundledBackendDir(res), path.join(res, "backend"));
  assert.strictEqual(lch.bundledBackendDir(""), null);
  assert.strictEqual(lch.bundledBackendDir("relative/resources"), null);
});

// ---- token header ----------------------------------------------------------------

test("readToken: first line, printable ASCII only, else null", () => {
  assert.strictEqual(lch.readToken("ab12cd\r\nignored"), "ab12cd");
  assert.strictEqual(lch.readToken("  tok  \n"), "tok");
  assert.strictEqual(lch.readToken(""), null);
  assert.strictEqual(lch.readToken("has space"), null);
  assert.strictEqual(lch.readToken("caf" + String.fromCharCode(0xe9)), null);
  assert.strictEqual(lch.readToken("x".repeat(lch.MAX_TOKEN_CHARS + 1)), null);
  assert.strictEqual(lch.readToken(null), null);
});

test("withTokenHeader: added for the shell's own origin only, replacing any page-set spelling", () => {
  const own = lch.withTokenHeader({ "x-rc-token": "stale", Accept: "a" }, ORIGIN + "/api/lcu-cmd", ORIGIN, "tok");
  assert.strictEqual(own.added, true);
  assert.deepStrictEqual(own.headers, { Accept: "a", "X-RC-Token": "tok" });
  const port = lch.withTokenHeader({}, "https://127.0.0.1:9999/x", ORIGIN, "tok");
  assert.strictEqual(port.added, false, "another port is another origin");
  assert.strictEqual(lch.withTokenHeader({}, ORIGIN + "/x", ORIGIN, null).added, false);
  assert.strictEqual(lch.withTokenHeader({}, ORIGIN + "/x", ORIGIN, "bad token").added, false);
});

// SF1 (verifier s142): Chromium keeps a header added on the first hop across a
// redirect, so a request redirected off the RC origin re-enters the hook still
// carrying X-RC-Token. Every non-RC origin has the header STRIPPED, never
// passed through.
test("withTokenHeader: X-RC-Token is stripped from every non-RC origin (SF1)", () => {
  const foreign = { Accept: "a", "X-RC-Token": "tok" };
  const other = lch.withTokenHeader(foreign, "https://example.com/x", ORIGIN, "tok");
  assert.strictEqual(other.added, false);
  assert.strictEqual(other.stripped, true);
  assert.deepStrictEqual(other.headers, { Accept: "a" }, "a redirected foreign request loses the token");
  assert.deepStrictEqual(foreign, { Accept: "a", "X-RC-Token": "tok" }, "the caller's object is not mutated");
  const port = lch.withTokenHeader({ "X-RC-Token": "tok" }, "https://127.0.0.1:9999/x", ORIGIN, "tok");
  assert.deepStrictEqual(port.headers, {}, "another port is another origin: stripped");
  const plain = lch.withTokenHeader({ "X-RC-Token": "tok" }, ORIGIN.replace("https:", "http:") + "/x", ORIGIN, "tok");
  assert.deepStrictEqual(plain.headers, {}, "another scheme is another origin: stripped");
  const clean = lch.withTokenHeader({ Accept: "a" }, "https://example.com/x", ORIGIN, "tok");
  assert.strictEqual(clean.stripped, false);
  assert.deepStrictEqual(clean.headers, { Accept: "a" }, "other headers survive");
});

test("withTokenHeader: the strip matches every case spelling of the header (SF1)", () => {
  const spellings = { "x-rc-token": "a", "X-Rc-Token": "b", "X-RC-TOKEN": "c", "x-RC-token": "d", Accept: "keep" };
  const r = lch.withTokenHeader(spellings, "https://example.com/x", ORIGIN, "tok");
  assert.deepStrictEqual(r.headers, { Accept: "keep" });
  assert.strictEqual(r.stripped, true);
});

test("withTokenHeader: stripped on a foreign origin whatever the token state (SF1)", () => {
  for (const tok of ["tok", null, "bad token", undefined]) {
    const r = lch.withTokenHeader({ "x-rc-token": "leak" }, "https://example.com/x", ORIGIN, tok);
    assert.deepStrictEqual(r.headers, {}, "token " + String(tok));
    assert.strictEqual(r.added, false);
  }
  for (const o of [null, "", "not a url"]) {
    const r = lch.withTokenHeader({ "X-RC-Token": "leak" }, ORIGIN + "/x", o, "tok");
    assert.deepStrictEqual(r.headers, {}, "no resolved origin = every origin is foreign: " + String(o));
  }
  assert.deepStrictEqual(lch.withTokenHeader({ "X-RC-Token": "leak" }, "not a url", ORIGIN, "tok").headers, {});
  assert.deepStrictEqual(lch.withTokenHeader(null, "https://example.com/x", ORIGIN, "tok").headers, {});
});

test("stripTokenHeader: pure, case-insensitive, copies (SF1)", () => {
  const src = { "X-RC-TOKEN": "x", Accept: "a" };
  const out = lch.stripTokenHeader(src);
  assert.deepStrictEqual(out, { Accept: "a" });
  assert.notStrictEqual(out, src);
  assert.deepStrictEqual(src, { "X-RC-TOKEN": "x", Accept: "a" });
  assert.deepStrictEqual(lch.stripTokenHeader(null), {});
});

// ---- IPC sender ------------------------------------------------------------------

test("senderAllowed: a known bridge window on the RC origin only (S3)", () => {
  assert.strictEqual(lch.senderAllowed({ frameUrl: ORIGIN + "/?overlay=1", origin: ORIGIN, knownWindow: true }), true);
  assert.strictEqual(lch.senderAllowed({ frameUrl: ORIGIN + "/", origin: ORIGIN, knownWindow: false }), false);
  assert.strictEqual(lch.senderAllowed({ frameUrl: "https://evil.example/", origin: ORIGIN, knownWindow: true }), false);
  assert.strictEqual(lch.senderAllowed({ frameUrl: "file:///starting.html", origin: ORIGIN, knownWindow: true }), false);
  assert.strictEqual(lch.senderAllowed({ frameUrl: null, origin: ORIGIN, knownWindow: true }), false);
  assert.strictEqual(lch.senderAllowed({ frameUrl: ORIGIN + "/", origin: "", knownWindow: true }), false);
});

// ---- health + boot view ----------------------------------------------------------

test("healthOk: 200 with an alive health document only", () => {
  assert.strictEqual(lch.healthOk(200, '{"alive": true, "pid": 1}'), true);
  assert.strictEqual(lch.healthOk(200, '{"alive": false}'), false);
  assert.strictEqual(lch.healthOk(503, '{"alive": true}'), false);
  assert.strictEqual(lch.healthOk(200, "not json"), false);
  assert.strictEqual(lch.healthOk(200, "[true]"), false);
});

test("bootView: a dead host is an error view unless health already answers", () => {
  const starting = { view: "starting", reason: "no-status", degraded: false, failing: [] };
  assert.strictEqual(lch.bootView({ view: starting, hostEnabled: true, hostRunning: false, hostExitCode: 2 }).reason, "host-exit-2");
  assert.strictEqual(lch.bootView({ view: starting, hostEnabled: true, hostRunning: true, hostExitCode: null }).view, "starting");
  const app = { view: "app", reason: "health-ok", degraded: false, failing: [] };
  assert.strictEqual(lch.bootView({ view: app, hostEnabled: true, hostRunning: false, hostExitCode: 1 }).view, "app");
  assert.strictEqual(
    lch.bootView({ view: starting, hostEnabled: true, hostRunning: false, hostExitCode: 3 }).view,
    "starting",
    "exit 3 = another host owns the services; keep waiting on its status"
  );
});

test("statusHostPid: the status file is filtered by our host pid, except when another host owns it", () => {
  assert.strictEqual(lch.statusHostPid({ hostPid: 77, hostExitCode: null }), 77);
  assert.strictEqual(lch.statusHostPid({ hostPid: 77, hostExitCode: 3 }), null);
  assert.strictEqual(lch.statusHostPid({ hostPid: null, hostExitCode: null }), null);
});

test("startingModel: ASCII text for each view, service rows from the status file", () => {
  const status = svc.parseStatus(
    JSON.stringify({
      schema: 1,
      updated: 1800000000,
      mode: "owned",
      host_pid: 5,
      services: [{ name: "supervisor", state: "running" }, { name: "lcu_agent", state: "failed", last_error: "boom" }],
    }),
    { now: 1800000000 * 1000 }
  );
  const view = svc.shellView({ status, healthOk: false, sinceLaunchMs: 10, hostPid: 5 });
  const m = lch.startingModel(view, status);
  assert.strictEqual(m.view, "error");
  assert.ok(/lcu_agent/.test(m.detail));
  assert.strictEqual(m.rows.length, 2);
  for (const s of [m.title, m.detail].concat(m.rows.map((r) => r.name + r.row + r.word))) {
    assert.ok(/^[\x20-\x7e]*$/.test(s), "printable ASCII only: " + s);
  }
  const start = lch.startingModel({ view: "starting", reason: "no-status", failing: [] }, null);
  assert.strictEqual(start.view, "starting");
  assert.deepStrictEqual(start.rows, []);
  const dead = lch.startingModel({ view: "error", reason: "host-exit-2", failing: [] }, null);
  assert.ok(/code 2/.test(dead.detail));
});

// ---- starting page (DOM stub) ------------------------------------------------------

function fakeDoc() {
  const make = (tag) => ({
    tag,
    className: "",
    textContent: "",
    children: [],
    get firstChild() {
      return this.children[0] || null;
    },
    appendChild(c) {
      this.children.push(c);
      return c;
    },
    removeChild(c) {
      this.children.splice(this.children.indexOf(c), 1);
      return c;
    },
  });
  const ids = { view: make("main"), title: make("h1"), detail: make("p"), rows: make("ul") };
  return { ids, getElementById: (id) => ids[id] || null, createElement: make };
}

test("starting_page.render: text only - markup in the model is never interpreted", () => {
  const page = require("../src/starting_page");
  const doc = fakeDoc();
  doc.ids.rows.appendChild({ tag: "li" }); // a previous render's row is replaced
  const ok = page.render(doc, {
    view: "error",
    title: "<b>t</b>",
    detail: "d",
    rows: [{ name: "<img src=x>", row: "[x]", word: "failed" }, null],
  });
  assert.strictEqual(ok, true);
  assert.strictEqual(doc.ids.view.className, "error");
  assert.strictEqual(doc.ids.title.textContent, "<b>t</b>");
  assert.strictEqual(doc.ids.rows.children.length, 1);
  assert.strictEqual(doc.ids.rows.children[0].textContent, "[x] <img src=x> ");
  assert.strictEqual(doc.ids.rows.children[0].children[0].textContent, "failed");
  assert.strictEqual(page.render(doc, null), false);
  const pageSrc = fs.readFileSync(path.join(SRC, "starting_page.js"), "utf8");
  assert.ok(!/innerHTML|outerHTML|insertAdjacentHTML|document\.write/.test(pageSrc), "no HTML sinks");
});

// ---- relaunch when idle ----------------------------------------------------------

test("relaunchDecision: only an armed, downloaded shell update, on a fresh not-in-game state", () => {
  const ok = { pending: "1.2.0", armed: true, inGame: false, stateFresh: true };
  assert.deepStrictEqual(lch.relaunchDecision(ok), { relaunch: true, reason: "idle" });
  assert.strictEqual(lch.relaunchDecision(Object.assign({}, ok, { pending: null })).reason, "no-update");
  assert.strictEqual(lch.relaunchDecision(Object.assign({}, ok, { armed: false })).reason, "not-armed");
  assert.strictEqual(lch.relaunchDecision(Object.assign({}, ok, { stateFresh: false })).reason, "state-unknown");
  assert.strictEqual(lch.relaunchDecision(Object.assign({}, ok, { inGame: true })).reason, "game-live");
});

// ---- state-file migration (S6) ---------------------------------------------------

test("userDataMigration: copy the old rc-shell state once into the productName folder", () => {
  const appData = path.join(BASE, "appdata");
  const oldFile = path.join(appData, "rc-shell", "rc-shell-state.json");
  const newDir = path.join(appData, "Amberstone");
  const newFile = path.join(newDir, "rc-shell-state.json");
  const m = lch.userDataMigration({ userDataDir: newDir, appDataDir: appData, probe: fakeFs([oldFile]) });
  assert.deepStrictEqual(m, { migrate: true, from: oldFile, to: newFile, reason: "migrate" });
  assert.strictEqual(
    lch.userDataMigration({ userDataDir: newDir, appDataDir: appData, probe: fakeFs([oldFile, newFile]) }).reason,
    "already-migrated"
  );
  assert.strictEqual(lch.userDataMigration({ userDataDir: newDir, appDataDir: appData, probe: fakeFs([]) }).reason, "nothing-to-migrate");
  assert.strictEqual(
    lch.userDataMigration({ userDataDir: path.join(appData, "rc-shell"), appDataDir: appData, probe: fakeFs([oldFile]) }).reason,
    "same-dir"
  );
});

// ---- product-rename migration (s185 C38, ADR-021 D7) -----------------------------

test("productRenameMigration: copy <appData>/Amberstone Shell into <appData>/Amberstone once", () => {
  const appData = path.join(BASE, "appdata");
  const oldDir = path.join(appData, "Amberstone Shell");
  const newDir = path.join(appData, "Amberstone");
  const newState = path.join(newDir, "rc-shell-state.json");
  assert.strictEqual(lch.PRE_RENAME_USERDATA_DIR, "Amberstone Shell");
  const dirFs = (dirs, files) => (p) => (dirs.includes(p) ? "dir" : files.includes(p) ? "file" : null);
  assert.deepStrictEqual(
    lch.productRenameMigration({ userDataDir: newDir, appDataDir: appData, probe: dirFs([oldDir], []) }),
    { migrate: true, from: oldDir, to: newDir, reason: "migrate" }
  );
  // Chromium may already have made the new folder (a lockfile): still migrate
  // until the new folder holds real shell state.
  assert.strictEqual(
    lch.productRenameMigration({ userDataDir: newDir, appDataDir: appData, probe: dirFs([oldDir, newDir], []) }).reason,
    "migrate"
  );
  assert.strictEqual(
    lch.productRenameMigration({ userDataDir: newDir, appDataDir: appData, probe: dirFs([oldDir, newDir], [newState]) })
      .reason,
    "already-migrated"
  );
  assert.strictEqual(
    lch.productRenameMigration({ userDataDir: newDir, appDataDir: appData, probe: dirFs([], []) }).reason,
    "nothing-to-migrate"
  );
  assert.strictEqual(
    lch.productRenameMigration({ userDataDir: oldDir, appDataDir: appData, probe: dirFs([oldDir], []) }).reason,
    "same-dir"
  );
  assert.strictEqual(lch.productRenameMigration({ userDataDir: "rel", appDataDir: appData }).reason, "no-paths");
});

test("copyTreeMissing: copies what is missing, never overwrites, skips locks and caches, never deletes", () => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), "rc-c38-"));
  try {
    const from = path.join(root, "Amberstone Shell");
    const to = path.join(root, "Amberstone");
    fs.mkdirSync(path.join(from, "Local Storage", "leveldb"), { recursive: true });
    fs.mkdirSync(path.join(from, "Cache", "Cache_Data"), { recursive: true });
    fs.writeFileSync(path.join(from, "rc-shell-state.json"), "{\"old\":1}");
    fs.writeFileSync(path.join(from, "Local Storage", "leveldb", "000003.log"), "ls");
    fs.writeFileSync(path.join(from, "Cache", "Cache_Data", "data_0"), "cache");
    fs.writeFileSync(path.join(from, "lockfile"), "");
    fs.writeFileSync(path.join(from, "Preferences"), "old-prefs");
    fs.mkdirSync(to, { recursive: true });
    fs.writeFileSync(path.join(to, "Preferences"), "new-prefs");
    const r = lch.copyTreeMissing(from, to, fs);
    assert.strictEqual(fs.readFileSync(path.join(to, "rc-shell-state.json"), "utf8"), "{\"old\":1}");
    assert.strictEqual(fs.readFileSync(path.join(to, "Local Storage", "leveldb", "000003.log"), "utf8"), "ls");
    assert.strictEqual(fs.readFileSync(path.join(to, "Preferences"), "utf8"), "new-prefs", "never overwrites");
    assert.ok(!fs.existsSync(path.join(to, "lockfile")), "no Chromium lock copied");
    assert.ok(!fs.existsSync(path.join(to, "Cache")), "no regenerable cache copied");
    assert.ok(fs.existsSync(path.join(from, "rc-shell-state.json")), "the old folder is kept");
    assert.strictEqual(r.copied, 2);
    assert.ok(r.skipped >= 3);
    assert.strictEqual(r.failed, 0);
    assert.deepStrictEqual(lch.copyTreeMissing(path.join(root, "nope"), to, fs), { copied: 0, skipped: 0, failed: 0 });
  } finally {
    fs.rmSync(root, { recursive: true, force: true });
  }
});

// ---- TLS mode + pin refresh ------------------------------------------------------

test("pollTlsMode: plain http, pinned https, or normal verification without a pin", () => {
  assert.strictEqual(lch.pollTlsMode("http://127.0.0.1:8888", []), "plain");
  assert.strictEqual(lch.pollTlsMode(ORIGIN, ["a".repeat(64)]), "pin");
  assert.strictEqual(lch.pollTlsMode(ORIGIN, []), "verify");
  assert.strictEqual(lch.pollTlsMode("ftp://x", []), "invalid");
  assert.strictEqual(lch.pollTlsMode("", []), "invalid");
});

test("refreshDue: a secret file is re-read at most once per refresh window", () => {
  assert.strictEqual(lch.refreshDue(null, 1000), true);
  assert.strictEqual(lch.refreshDue(1000, 1000 + lch.SECRET_REFRESH_MS - 1), false);
  assert.strictEqual(lch.refreshDue(1000, 1000 + lch.SECRET_REFRESH_MS), true);
});

test("quitNeedsHostStop: hold the quit only while an owned host still runs", () => {
  assert.strictEqual(lch.quitNeedsHostStop({ running: true, stopped: false }), true);
  assert.strictEqual(lch.quitNeedsHostStop({ running: true, stopped: true }), false);
  assert.strictEqual(lch.quitNeedsHostStop({ running: false, stopped: false }), false);
});

// ---- main.js wiring (source contract) --------------------------------------------

function fnBody(name) {
  const at = MAIN_SRC.indexOf("function " + name + "(");
  assert.ok(at !== -1, "main.js defines " + name);
  const rest = MAIN_SRC.slice(at);
  return rest.slice(0, rest.indexOf("\n}\n"));
}

test("main.js: the hotkey signal files come from rc_root, never from __dirname (M3)", () => {
  assert.ok(!/__dirname,\s*"\.\.",\s*"\.\.",\s*"ops"/.test(MAIN_SRC), "no __dirname/../../ops path left");
  // WA9 (s185 C47): from the resolved STATE root (= backendRoot in dev).
  assert.ok(MAIN_SRC.includes("rcRoot.signalPaths(stateRoot)"), "signal paths from the resolved state root");
  assert.ok(MAIN_SRC.includes("rcRoot.resolveRcRoot("), "the root is resolved, not derived");
  assert.ok(MAIN_SRC.includes("lch.bundledBackendDir(process.resourcesPath)"), "packaged root = resources/backend");
});

test("main.js: the service host is spawned from the pure plan, windowless, with a stdin quit channel", () => {
  const body = fnBody("startServiceHost");
  assert.ok(body.includes("lch.hostLaunchPlan("), "the plan decides");
  assert.ok(body.includes("windowsHide: true"), "no console window");
  assert.ok(/stdio:\s*\[\s*"pipe"/.test(body), "stdin is the quit channel");
  assert.ok(MAIN_SRC.includes("startServiceHost();"), "called at launch");
});

test("main.js: every refused interpreter candidate is logged (source + reason only), started or not (A45b)", () => {
  const body = fnBody("startServiceHost");
  const logAt = body.indexOf("interpreter candidates refused");
  assert.ok(logAt >= 0, "a named log line for the refusals");
  assert.ok(logAt < body.indexOf("if (!plan.enabled)"), "logged before the disabled early return, so a stale embed is never silent");
  assert.ok(/plan\.rejected/.test(body.slice(0, body.indexOf("if (!plan.enabled)"))), "the plan's own refusals are what is logged");
});

test("main.js: quit stops the host first (stop line, bounded grace, then kill)", () => {
  const stop = fnBody("stopServiceHost");
  assert.ok(stop.includes('.write("stop\\n")'), "the documented stop line");
  assert.ok(stop.includes("lch.HOST_STOP_GRACE_MS"), "bounded wait");
  assert.ok(stop.includes(".kill()"), "a host that does not exit is ended (its job object takes the services)");
  assert.ok(/app\.on\("before-quit"/.test(MAIN_SRC), "a before-quit hook exists");
  const hook = MAIN_SRC.slice(MAIN_SRC.indexOf('app.on("before-quit"'));
  assert.ok(hook.slice(0, 600).includes("lch.quitNeedsHostStop("), "the hook holds the quit only while needed");
});

test("main.js: certificate trust and the https poll go through the leaf pin (S1)", () => {
  const cert = MAIN_SRC.slice(MAIN_SRC.indexOf('app.on("certificate-error"'));
  const certBody = cert.slice(0, cert.indexOf("\n});\n"));
  assert.ok(certBody.includes("pinTrust("), "certificate-error asks the pin");
  assert.ok(!certBody.includes("host === originHost"), "the any-cert-for-the-host rule is gone");
  assert.ok(fnBody("pinTrust").includes("tls.pinDecision("), "through tls_pin.pinDecision");
  const poll = fnBody("originRequest");
  assert.ok(poll.includes("lch.pollTlsMode("), "the request picks plain / pin / verify");
  assert.ok(poll.includes("getPeerCertificate"), "a pinned response is checked before it is read");
  assert.ok(fnBody("pollState").includes("originRequest("), "the state poll uses the pinned request");
});

test("main.js: every rcShell IPC channel checks its sender (S3)", () => {
  const re = /ipcMain\.(?:handle|on)\("(rc-shell:[^"]+)",\s*\(([^)]*)\)\s*=>\s*\{([\s\S]*?)\n  \}\);/g;
  let m;
  let count = 0;
  while ((m = re.exec(MAIN_SRC)) !== null) {
    count += 1;
    const head = m[3].split("\n").slice(0, 4).join("\n");
    const guarded = head.includes("trustedSender(") || head.includes("event.sender !== toggleWindow.webContents");
    assert.ok(guarded, m[1] + " checks its sender first");
  }
  assert.ok(count >= 12, "found the IPC handlers (" + count + ")");
  assert.ok(fnBody("trustedSender").includes("lch.senderAllowed("), "through the pure rule");
});

test("main.js: X-RC-Token is injected for the own origin only", () => {
  assert.ok(MAIN_SRC.includes("onBeforeSendHeaders("), "a request hook exists");
  assert.ok(fnBody("installTokenHeader").includes("lch.withTokenHeader("), "through the pure own-origin rule");
});

test("main.js: the token hook sees EVERY url and fails closed (SF1)", () => {
  const body = fnBody("installTokenHeader");
  // No filter argument: a URL filter would skip the foreign hop of a redirect,
  // and the strip would never run on it.
  assert.ok(/onBeforeSendHeaders\(\(details, callback\) =>/.test(body), "registered without a URL filter");
  assert.strictEqual((MAIN_SRC.match(/onBeforeSendHeaders\(/g) || []).length, 1, "one hook, no second unfiltered path");
  const catchBody = body.slice(body.indexOf("catch"));
  assert.ok(catchBody.includes("lch.stripTokenHeader("), "an error strips the header, never forwards it");
});

test("main.js: will-redirect and will-frame-navigate apply the navigation policy (V2)", () => {
  const body = fnBody("guardNavigation");
  assert.ok(body.includes('"will-redirect"'), "redirects are checked");
  assert.ok(body.includes('"will-frame-navigate"'), "frame navigations are checked");
});

test("main.js: the origin resolves loopback-only with the host-served origin (S2, M4)", () => {
  const body = fnBody("resolveShellConfig");
  assert.ok(body.includes("cfgmod.resolveConfig("), "one resolver");
  assert.ok(!MAIN_SRC.includes("localHosts"), "no per-host allow-list (loopback-only order)");
  assert.ok(body.includes("servedOrigin"), "the host-served origin is passed");
  assert.strictEqual((MAIN_SRC.match(/cfgmod\.resolveConfig\(/g) || []).length, 1, "no second, unvalidated resolve");
  assert.ok(fnBody("bootTick").includes("resolveShellConfig("), "the boot watch resolves with the served origin");
});

test("main.js: a starting view is shown until /api/health answers", () => {
  assert.ok(MAIN_SRC.includes("svc.shellView("), "the pure view decision");
  assert.ok(MAIN_SRC.includes('"starting.html"'), "the local starting page");
  assert.ok(fs.existsSync(path.join(SRC, "starting.html")), "starting.html exists");
  const page = fs.readFileSync(path.join(SRC, "starting.html"), "utf8");
  assert.ok(page.includes("Content-Security-Policy"), "the starting page carries a CSP");
  assert.ok(scriptTags(page).length > 0, "premise: the page loads its script by src");
  assert.ok(!hasInlineScript(page), "no inline script");
});

// Every opening script tag in an HTML text.
function scriptTags(html) {
  return html.match(/<script\b[^>]*>/gi) || [];
}

// True when the HTML carries a script tag with no src attribute. A bare
// /<script>/ missed <SCRIPT> and <script type=...> (CodeQL js/bad-tag-filter).
function hasInlineScript(html) {
  return scriptTags(html).some((tag) => !/\bsrc\s*=/i.test(tag));
}

test("hasInlineScript: any case, any attribute, src-less = inline (CodeQL alert 73)", () => {
  const inline = [
    "<script>x()</script>",
    "<SCRIPT>x()</SCRIPT>",
    "<Script>x()</Script>",
    '<script type="module">x()</script>',
    "<script type='text/javascript'>x()</script>",
    "<script\n>x()</script>",
    "<script defer>x()</script>",
  ];
  for (const html of inline) {
    assert.ok(hasInlineScript(html), "must trip on " + JSON.stringify(html));
  }
  const external = [
    '<script src="starting_page.js"></script>',
    "<SCRIPT SRC='starting_page.js'></SCRIPT>",
    '<script type="module" src = "a.js"></script>',
    "<noscript>no script</noscript>",
    "<p>a script tag is described here</p>",
  ];
  for (const html of external) {
    assert.ok(!hasInlineScript(html), "must not trip on " + JSON.stringify(html));
  }
});

test("main.js: shell updates relaunch only when idle, through the pure decision", () => {
  assert.ok(MAIN_SRC.includes("lch.relaunchDecision("), "pure decision");
  assert.ok(MAIN_SRC.includes("quitAndInstall("), "the relaunch installs");
  const fn = fnBody("maybeRelaunchForUpdate");
  assert.ok(fn.indexOf("stopServiceHost(") < fn.indexOf("quitAndInstall("), "the host stops before the installer runs");
});

test("main.js + builder: the app user model id equals the builder appId (N3)", () => {
  const id = /^appId:\s*(\S+)\s*$/m.exec(BUILDER_YML)[1];
  assert.ok(MAIN_SRC.includes('app.setAppUserModelId("' + id + '")'));
});

// ---- never at login (intent 3) ----------------------------------------------------

// REL-7 (ADR-021 D7) narrowed this guard, never deleted it: a login item is
// allowed ONLY in src/login_item.js (the opt-in tray options), and only with
// both options default OFF (asserted in the REL-7 section below). Every other
// boot route stays banned in every file, login_item.js included.
const LOGIN_ITEM_MODULE = "login_item.js";

test("no shell code or builder option starts the app at login or boot", () => {
  const loginItem = [/setLoginItemSettings/, /openAtLogin/];
  const banned = [/CurrentVersion\\\\Run/i, /Startup\\\\/i, /schtasks/i];
  let allowedSeen = 0;
  for (const f of fs.readdirSync(SRC)) {
    const text = fs.readFileSync(path.join(SRC, f), "utf8");
    for (const re of banned) {
      assert.ok(!re.test(text), f + " must not match " + re);
    }
    for (const re of loginItem) {
      if (f === LOGIN_ITEM_MODULE) {
        allowedSeen += re.test(text) ? 1 : 0;
      } else {
        assert.ok(!re.test(text), f + " must not match " + re + " (only " + LOGIN_ITEM_MODULE + " may)");
      }
    }
  }
  assert.strictEqual(allowedSeen, loginItem.length, "the allow-listed module is the one that registers it");
  for (const re of [/runAtStartup/i, /openAtLogin/i, /^\s*script:/m, /CurrentVersion/i]) {
    assert.ok(!re.test(BUILDER_YML), "electron-builder.yml must not match " + re);
  }
  // s185 C38 narrowed (never deleted) the include ban: exactly ONE NSIS
  // include, the uninstaller user-data prompt (ADR-021 D5 / D7), and it is
  // scanned for every boot route the shell code is.
  const includes = BUILDER_YML.match(/^\s*include:\s*(\S+)\s*$/gm) || [];
  assert.deepStrictEqual(includes.map((l) => l.trim()), ["include: installer/uninstaller.nsh"], "one allow-listed include");
  const nsh = fs.readFileSync(path.join(__dirname, "..", "installer", "uninstaller.nsh"), "utf8");
  for (const re of [/CurrentVersion\\Run/i, /\$SMSTARTUP/i, /schtasks/i, /openAtLogin/i, /runAtStartup/i]) {
    assert.ok(!re.test(nsh), "installer/uninstaller.nsh must not match " + re);
  }
});

// ---- builder + package -----------------------------------------------------------

test("builder: extraResources carry the built backend (with python-embed) to resources/backend", () => {
  assert.ok(/extraResources:/.test(BUILDER_YML));
  assert.ok(/from:\s*\.\.\/dist\/portable_staging/.test(BUILDER_YML), "from the PKG-4 staging folder");
  assert.ok(/to:\s*backend\b/.test(BUILDER_YML), "to resources/backend (lch.BUNDLED_BACKEND_DIR)");
  assert.strictEqual(lch.BUNDLED_BACKEND_DIR, "backend");
});

test("builder + package: productName aligned (S6) and an RC-own icon declared (S5)", () => {
  const product = /^productName:\s*(.+?)\s*$/m.exec(BUILDER_YML)[1];
  assert.strictEqual(PKG.productName, product);
  const icon = /^\s*icon:\s*(\S+)\s*$/m.exec(BUILDER_YML);
  assert.ok(icon, "an icon is declared");
  const iconPath = path.join(__dirname, "..", icon[1]);
  assert.ok(fs.existsSync(iconPath), "the icon file is tracked");
  const head = fs.readFileSync(iconPath).subarray(0, 4);
  assert.deepStrictEqual([...head], [0, 0, 1, 0], "a Windows .ico");
});

// ---- REL-7 app lifecycle: tray, Quit, login item, Riot-Client trigger (ADR-021 D7) --
//
// Pure decisions in src/tray.js, src/login_item.js and src/riot_watcher.js are
// asserted directly; the main.js wiring is pinned by its text (as above).

const tr = require("../src/tray");
const li = require("../src/login_item");
const rw = require("../src/riot_watcher");
const upd = require("../src/update_channel");
const bu = require("../src/backend_update");

// -- close to tray vs quit

test("REL-7 close: X hides to the tray; a quit, a missing tray or the setting off really close", () => {
  assert.strictEqual(tr.closeDecision({ quitting: false, closeToTray: true, trayAlive: true }), "hide");
  assert.strictEqual(tr.closeDecision({ quitting: true, closeToTray: true, trayAlive: true }), "close");
  assert.strictEqual(tr.closeDecision({ quitting: false, closeToTray: true, trayAlive: false }), "close");
  assert.strictEqual(tr.closeDecision({ quitting: false, closeToTray: false, trayAlive: true }), "close");
  assert.strictEqual(tr.closeDecision({}), "close", "no tray known = close");
  assert.strictEqual(tr.LIFECYCLE_DEFAULTS.closeToTray, true, "close to tray defaults ON (D7)");
});

test("REL-7 close: the one-time notice shows on the first hide only", () => {
  assert.strictEqual(tr.closeNoticeDue({ decision: "hide", noticeShown: false }), true);
  assert.strictEqual(tr.closeNoticeDue({ decision: "hide", noticeShown: true }), false);
  assert.strictEqual(tr.closeNoticeDue({ decision: "close", noticeShown: false }), false);
  const s1 = tr.mergeLifecyclePatch({ window: { x: 1 } }, { closeNoticeShown: true });
  assert.strictEqual(tr.prefsFrom(s1).closeNoticeShown, true, "persisted");
  assert.deepStrictEqual(s1.window, { x: 1 }, "other saved keys survive the merge");
  assert.ok(/still running in the tray/.test(tr.CLOSE_NOTICE.message));
  assert.ok(/Quit Amberstone/.test(tr.CLOSE_NOTICE.detail), "the notice names the way out");
});

test("REL-7 close: window-all-closed quits only without a tray (or while quitting)", () => {
  assert.strictEqual(tr.quitOnAllClosed({ quitting: false, trayAlive: true }), false);
  assert.strictEqual(tr.quitOnAllClosed({ quitting: false, trayAlive: false }), true);
  assert.strictEqual(tr.quitOnAllClosed({ quitting: true, trayAlive: true }), true);
});

test("REL-7 close: a tray-resident companion stays hidden; overlay and icon untouched", () => {
  const a = { companion: "show", overlay: "show", toggle: "show" };
  assert.deepStrictEqual(tr.applyTrayHide(a, true), { companion: "hide", overlay: "show", toggle: "show" });
  assert.strictEqual(tr.applyTrayHide(a, false), a);
  assert.ok(fnBody("applySurface").includes("tr.applyTrayHide("), "the surface machine applies it");
});

test("main.js REL-7: the companion X goes through closeDecision, hides, and keeps the services", () => {
  assert.ok(MAIN_SRC.includes('mainWindow.on("close", onCompanionClose)'), "the close hook");
  const fn = fnBody("onCompanionClose");
  assert.ok(fn.includes("persistWindowStateNow()"), "window state still flushed on close");
  assert.ok(fn.includes("tr.closeDecision(") && fn.includes("quitting: shellQuitting"), "a quit always closes");
  assert.ok(fn.indexOf("event.preventDefault()") < fn.indexOf("mainWindow.hide()"), "prevent, then hide");
  assert.ok(fn.includes("tr.closeNoticeDue("), "the one-time notice");
  assert.ok(!fn.includes("stopServiceHost") && !fn.includes("app.quit"), "close to tray never stops a service");
  assert.ok(fnBody("showCloseNotice").includes("closeNoticeShown: true"), "the notice is persisted as shown");
  const all = MAIN_SRC.slice(MAIN_SRC.indexOf('app.on("window-all-closed"'));
  assert.ok(all.slice(0, 400).includes("tr.quitOnAllClosed("), "window-all-closed asks the pure rule");
});

// -- single instance

test("main.js REL-7: single instance - a second launch opens the running app", () => {
  // s185 C38: a REL-3 debug-switch refusal never takes the lock either.
  assert.ok(
    /const gotLock = !debugRefused && app\.requestSingleInstanceLock\(\);\s*if \(!gotLock\) \{\s*app\.quit\(\);/.test(MAIN_SRC),
    "a second process quits at once"
  );
  const si = MAIN_SRC.slice(MAIN_SRC.indexOf('app.on("second-instance"'));
  assert.ok(si.slice(0, 500).includes("openApp();"), "and the first one opens");
  const open = fnBody("openApp");
  assert.ok(open.includes("mainWindow.show()") && open.includes("mainWindow.focus()"), "un-hide + focus");
  assert.ok(open.includes("mainWindow.restore()"), "a minimized window is restored");
  assert.ok(open.includes("companionTrayed = false"), "it leaves the tray");
  assert.ok(open.includes('appMode === "dormant"') && open.includes("activateServices("), "a DORMANT app goes ACTIVE");
});

// -- tray menu

test("REL-7 tray menu: the five items in order, both options unchecked by default", () => {
  const m = tr.trayMenuModel({ prefs: {} });
  const real = m.filter((i) => i.type !== "separator");
  assert.deepStrictEqual(real.map((i) => i.label), [
    "Open Amberstone", "Check for updates", "Launch at Windows startup",
    "Launch when Riot Client opens", "Quit Amberstone",
  ]);
  const byId = Object.fromEntries(m.map((i) => [i.id, i]));
  assert.strictEqual(byId["launch-at-startup"].type, "checkbox");
  assert.strictEqual(byId["launch-at-startup"].checked, false);
  assert.strictEqual(byId["launch-with-riot"].checked, false);
  assert.strictEqual(m[m.length - 1].id, "quit", "Quit is last");
});

test("REL-7 tray menu: the checkboxes follow the saved prefs", () => {
  for (const [a, b] of [[true, false], [false, true], [true, true]]) {
    const byId = Object.fromEntries(
      tr.trayMenuModel({ prefs: { launchAtStartup: a, launchWithRiot: b } }).map((i) => [i.id, i]));
    assert.strictEqual(byId["launch-at-startup"].checked, a);
    assert.strictEqual(byId["launch-with-riot"].checked, b);
  }
  // Junk never reads as ON.
  const junk = tr.prefsFrom({ lifecycle: { launchAtStartup: "yes", launchWithRiot: 1 } });
  assert.strictEqual(junk.launchAtStartup, false);
  assert.strictEqual(junk.launchWithRiot, false);
});

test("main.js REL-7: every tray item is wired, the toggles persist and re-register the login item", () => {
  const fn = fnBody("refreshTrayMenu");
  assert.ok(fn.includes("tr.trayMenuModel({ prefs: lifecycle })"), "built from the pure model");
  for (const item of tr.trayMenuModel({ prefs: {} }).filter((i) => i.type !== "separator")) {
    assert.ok(fn.includes('"' + item.id + '"') || fn.includes(" " + item.id + ":"), "click bound: " + item.id);
  }
  assert.ok(fn.includes("checkForShellUpdates()"), "Check for updates = the existing updater call");
  assert.ok(fnBody("checkForShellUpdates").includes("autoUpdater.checkForUpdates()"));
  assert.ok(fn.includes("quitApp()"), "Quit");
  const set = fnBody("setLaunchOption");
  assert.ok(set.indexOf("saveLifecycle(") < set.indexOf("syncLoginItem()"), "persist, then register");
  assert.ok(set.includes("refreshTrayMenu()"), "the checkbox redraws");
  assert.ok(fnBody("saveLifecycle").includes("tr.mergeLifecyclePatch(store.load(statePath()"), "a merge into userData state");
  assert.ok(MAIN_SRC.includes("createTray();"), "the tray is created at launch");
});

// -- login item

test("REL-7 login item: both options default OFF = no login item", () => {
  assert.strictEqual(tr.LIFECYCLE_DEFAULTS.launchAtStartup, false);
  assert.strictEqual(tr.LIFECYCLE_DEFAULTS.launchWithRiot, false);
  const plan = li.loginItemPlan({ prefs: tr.prefsFrom({}), isPackaged: true, exePath: "A.exe" });
  assert.deepStrictEqual(plan, { openAtLogin: false, path: "A.exe", args: [] });
});

test("REL-7 login item: startup = --hidden; Riot = --hidden --dormant; both = startup wins", () => {
  const plan = (prefs) => li.loginItemPlan({ prefs, isPackaged: true, exePath: "A.exe" });
  assert.deepStrictEqual(plan({ launchAtStartup: true }), { openAtLogin: true, path: "A.exe", args: ["--hidden"] });
  assert.deepStrictEqual(plan({ launchWithRiot: true }),
    { openAtLogin: true, path: "A.exe", args: ["--hidden", "--dormant"] });
  assert.deepStrictEqual(plan({ launchAtStartup: true, launchWithRiot: true }).args, ["--hidden"]);
  // A checkout launch runs electron.exe, which needs the app dir first.
  const dev = li.loginItemPlan({ prefs: { launchAtStartup: true }, isPackaged: false, exePath: "electron.exe", appPath: "APP" });
  assert.deepStrictEqual(dev.args, ["APP", "--hidden"]);
});

test("REL-7 login item: apply sets and unsets through the app object, never throws", () => {
  const calls = [];
  const app = { setLoginItemSettings: (s) => calls.push(s) };
  assert.strictEqual(li.applyLoginItem(app, li.loginItemPlan({ prefs: { launchAtStartup: true }, isPackaged: true, exePath: "A.exe" })), true);
  assert.strictEqual(li.applyLoginItem(app, li.loginItemPlan({ prefs: {}, isPackaged: true, exePath: "A.exe" })), true);
  assert.deepStrictEqual(calls, [
    { openAtLogin: true, args: ["--hidden"], path: "A.exe" },
    { openAtLogin: false, args: [], path: "A.exe" },
  ]);
  const boom = { setLoginItemSettings: () => { throw new Error("x"); } };
  assert.strictEqual(li.applyLoginItem(boom, { openAtLogin: true, args: [] }), false);
  assert.strictEqual(li.applyLoginItem(null, {}), false);
});

test("REL-7 launch flags and start mode: DORMANT only for --dormant with the Riot option on", () => {
  assert.deepStrictEqual(li.parseLaunchArgs(["x.exe", "--hidden", "--dormant"]), { hidden: true, dormant: true });
  assert.deepStrictEqual(li.parseLaunchArgs(["x.exe"]), { hidden: false, dormant: false });
  const mode = (flags, prefs) => tr.startMode({ flags, prefs });
  assert.strictEqual(mode({ dormant: true }, { launchWithRiot: true }), "dormant");
  assert.strictEqual(mode({ dormant: true }, { launchWithRiot: false }), "active", "a stale login item starts ACTIVE");
  assert.strictEqual(mode({ dormant: true }, { launchWithRiot: true, launchAtStartup: true }), "active");
  assert.strictEqual(mode({}, { launchWithRiot: true }), "active", "a manual launch is always ACTIVE");
});

test("main.js REL-7: the login item is synced from the saved prefs through login_item.js only", () => {
  const sync = fnBody("syncLoginItem");
  assert.ok(sync.includes("li.loginItemPlan(") && sync.includes("li.applyLoginItem(app, plan)"));
  assert.ok(sync.includes("prefs: lifecycle"));
  assert.ok(MAIN_SRC.includes("syncLoginItem(); // the login item always matches the saved prefs"));
  const ready = MAIN_SRC.slice(MAIN_SRC.indexOf("app.whenReady()"));
  assert.ok(ready.includes("li.parseLaunchArgs(process.argv)") && ready.includes("startHidden = launchFlags.hidden"));
  assert.ok(fnBody("startBootWatch").includes("!startHidden"), "a --hidden start shows no starting view");
});

// -- the DORMANT watcher

function fakeClock() {
  const q = [];
  return {
    schedule: (fn, ms) => { const h = { fn, ms }; q.push(h); return h; },
    cancel: (h) => { const i = q.indexOf(h); if (i >= 0) q.splice(i, 1); },
    pending: () => q.length,
    fire: () => { const h = q.shift(); assert.ok(h, "a tick was scheduled"); h.fn(); },
  };
}

function riotHarness(opts) {
  const o = opts || {};
  const clock = fakeClock();
  const seen = { active: 0, dormant: 0, listed: 0 };
  let answer = [];
  const w = rw.createRiotWatcher({
    listProcesses: (cb) => {
      seen.listed += 1;
      if (answer instanceof Error) cb(answer, null);
      else cb(null, new Set(answer));
    },
    schedule: clock.schedule,
    cancel: clock.cancel,
    onActive: () => { seen.active += 1; return true; },
    onDormant: () => { seen.dormant += 1; return o.dormantRefused ? false : true; },
  });
  return { w, clock, seen, set: (a) => { answer = a; } };
}

test("REL-7 watcher: Riot appears -> ACTIVE; disappears (2 polls) -> DORMANT", () => {
  const h = riotHarness();
  h.w.start("dormant");
  assert.strictEqual(h.seen.listed, 1, "the first listing runs at once");
  assert.strictEqual(h.w.state(), "dormant");
  h.set(["explorer.exe", "riotclientservices.exe"]);
  h.clock.fire();
  assert.strictEqual(h.w.state(), "active");
  assert.strictEqual(h.seen.active, 1, "services started once");
  h.clock.fire();
  assert.strictEqual(h.seen.active, 1, "no second start while present");
  h.set(["explorer.exe"]);
  h.clock.fire();
  assert.strictEqual(h.w.state(), "active", "one absent poll is a blink, not a close");
  h.clock.fire();
  assert.strictEqual(h.w.state(), "dormant");
  assert.strictEqual(h.seen.dormant, 1, "services stopped once");
  h.set(["riot client.exe"]);
  h.clock.fire();
  assert.strictEqual(h.w.state(), "active", "the Riot Client UI image counts too");
});

test("REL-7 watcher: a live game keeps it ACTIVE after the client closes", () => {
  const h = riotHarness();
  h.set(["leagueclient.exe"]);
  h.w.start("dormant");
  assert.strictEqual(h.w.state(), "active");
  h.set(["league of legends.exe"]);
  h.clock.fire();
  h.clock.fire();
  assert.strictEqual(h.w.state(), "active");
  assert.strictEqual(h.seen.dormant, 0);
});

test("REL-7 watcher: a failed listing never flips the state", () => {
  const h = riotHarness();
  h.set(["riotclientservices.exe"]);
  h.w.start("dormant");
  h.set(new Error("tasklist failed"));
  for (let i = 0; i < 5; i += 1) h.clock.fire();
  assert.strictEqual(h.w.state(), "active");
  assert.strictEqual(h.seen.dormant, 0);
});

test("REL-7 watcher: a refused stop (busy) keeps ACTIVE and retries next poll", () => {
  const h = riotHarness({ dormantRefused: true });
  h.set(["riotclientservices.exe"]);
  h.w.start("dormant");
  h.set([]);
  h.clock.fire();
  h.clock.fire();
  assert.strictEqual(h.w.state(), "active");
  h.clock.fire();
  assert.strictEqual(h.seen.dormant, 2, "asked again");
});

test("REL-7 watcher: Quit stops it - no tick pending, no listing after stop", () => {
  const h = riotHarness();
  h.w.start("dormant");
  assert.strictEqual(h.clock.pending(), 1);
  h.w.stop();
  assert.strictEqual(h.clock.pending(), 0, "the pending tick is cancelled");
  assert.strictEqual(h.w.running(), false);
  const before = h.seen.listed;
  h.w.stop(); // idempotent
  assert.strictEqual(h.seen.listed, before);
});

test("REL-7 watcher: a listing that has not answered is never stacked", () => {
  const clock = fakeClock();
  let calls = 0;
  const w = rw.createRiotWatcher({
    listProcesses: () => { calls += 1; }, // never answers
    schedule: clock.schedule, cancel: clock.cancel,
    onActive: () => true, onDormant: () => true,
  });
  w.start("dormant");
  clock.fire();
  clock.fire();
  assert.strictEqual(calls, 1);
  w.stop();
});

test("REL-7 watcher: the poll interval is 5 s (ADR-021 D7: at most once every 5 s)", () => {
  assert.strictEqual(rw.POLL_MS, 5000);
  const clock = fakeClock();
  const w = rw.createRiotWatcher({
    listProcesses: (cb) => cb(null, new Set()), schedule: clock.schedule, cancel: clock.cancel,
    onActive: () => true, onDormant: () => true,
  });
  w.start("dormant");
  w.stop();
  const w2 = rw.createRiotWatcher({
    listProcesses: (cb) => cb(null, new Set()), schedule: (fn, ms) => { assert.ok(ms >= 5000, "interval " + ms); return 1; },
    cancel: () => {}, onActive: () => true, onDormant: () => true,
  });
  w2.start("dormant");
  w2.stop();
});

test("REL-7 watcher: tasklist CSV parsing and the image lists", () => {
  const text = '"System Idle Process","0","Services","0","8 K"\r\n' +
    '"Riot Client.exe","4242","Console","1","90,000 K"\r\n' +
    '"RiotClientServices.exe","4243","Console","1","50,000 K"\r\n' +
    "garbage line\r\n";
  const set = rw.imagesFromTasklist(text);
  assert.ok(set.has("riot client.exe") && set.has("riotclientservices.exe"));
  assert.ok(!set.has("garbage line"));
  assert.strictEqual(rw.riotPresent(set), true);
  assert.strictEqual(rw.riotPresent(new Set(["vgtray.exe", "vgc.exe"])), false, "Vanguard is never a trigger");
  assert.deepStrictEqual([...rw.GAME_IMAGES], [...bu.GAME_PROCESS_NAMES], "one game list");
  assert.ok(rw.RIOT_CLIENT_IMAGES.includes("riotclientservices.exe"));
  assert.ok(rw.RIOT_CLIENT_IMAGES.includes("leagueclient.exe"));
});

test("REL-7 watcher guard: it touches nothing but the injected lister and timer", () => {
  const src = fs.readFileSync(path.join(SRC, "riot_watcher.js"), "utf8");
  const code = src.split("\n").filter((l) => !/^\s*\/\//.test(l)).join("\n");
  for (const re of [/\brequire\s*\(/, /\bprocess\./, /\bglobalThis\b/, /\bchild_process\b/, /(?<![.\w])exec(File|Sync)?\s*\(/,
    /\bspawn\s*\(/, /\bkill\s*\(/, /OpenProcess/i, /\bffi\b/i]) {
    assert.ok(!re.test(code), "riot_watcher.js must not match " + re);
  }
  // A run reads only the documented deps - nothing else is reachable.
  const touched = new Set();
  const clock = fakeClock();
  const real = {
    listProcesses: (cb) => cb(null, new Set(["riotclientservices.exe"])),
    schedule: clock.schedule, cancel: clock.cancel,
    onActive: () => true, onDormant: () => true,
  };
  const deps = new Proxy(real, { get(t, k) { touched.add(String(k)); return t[k]; } });
  const w = rw.createRiotWatcher(deps);
  w.start("dormant");
  clock.fire();
  w.stop();
  const allowed = new Set(["listProcesses", "schedule", "cancel", "onActive", "onDormant", "intervalMs", "absentPolls"]);
  for (const k of touched) {
    assert.ok(allowed.has(k), "the watcher reached for " + k);
  }
  assert.ok(touched.has("listProcesses"));
});

test("main.js REL-7: the watcher's lister is one read-only tasklist snapshot", () => {
  const fn = fnBody("listProcessImages");
  assert.ok(fn.includes('qx.execNoConsole(spawn, "tasklist", ["/FO", "CSV", "/NH"]'), "image names only");
  assert.ok(!/\/V\b/.test(fn), "no /V (owner / window title)");
  // RM-2181: execFile's CREATE_NO_WINDOW child still gets a conhost.exe (measured
  // s186: one per poll, every 5 s); execNoConsole runs it with no console at all.
  assert.ok(!/execFile\(/.test(fn), "no execFile: a console host per poll");
  assert.ok(!/kill|taskkill|OpenProcess|spawn\(/.test(fn), "reads, never acts");
  const start = fnBody("startRiotWatcher");
  assert.ok(start.includes("listProcesses: listProcessImages"));
  assert.ok(start.includes("activateServices(") && start.includes("deactivateServices("));
  const ready = MAIN_SRC.slice(MAIN_SRC.indexOf("app.whenReady()"));
  assert.ok(ready.slice(0, 2500).includes('tr.startMode({ flags: launchFlags, prefs: lifecycle }) === "dormant"'));
  const dormantBranch = ready.slice(ready.indexOf('=== "dormant"'), ready.indexOf("} else {", ready.indexOf('=== "dormant"')));
  assert.ok(dormantBranch.includes("startRiotWatcher()"), "DORMANT starts the watcher");
  assert.ok(!dormantBranch.includes("startServiceHost") && !dormantBranch.includes("activateServices"), "and no service");
});

// -- Quit stops everything

test("main.js REL-7: Quit ends the watcher and holds until the service host stopped", () => {
  const quit = fnBody("quitApp");
  assert.ok(quit.indexOf("stopRiotWatcher()") < quit.indexOf("app.quit()"));
  const hook = MAIN_SRC.slice(MAIN_SRC.indexOf('app.on("before-quit"'));
  const body = hook.slice(0, hook.indexOf("\n  });\n"));
  assert.ok(body.indexOf("shellQuitting = true") < body.indexOf("lch.quitNeedsHostStop("), "closes stop hiding first");
  assert.ok(body.includes("stopRiotWatcher()"), "the app-menu quit ends the watcher too");
  assert.ok(body.includes('stopServiceHost("quit").then(() => app.quit())'), "the host (its job: every service) stops first");
  const wq = MAIN_SRC.slice(MAIN_SRC.indexOf('app.on("will-quit"'));
  assert.ok(wq.slice(0, wq.indexOf("\n  });\n")).includes("tray.destroy()"), "no stale tray icon");
});

test("main.js REL-7: DORMANT again = the host stops and every window goes", () => {
  const fn = fnBody("deactivateServices");
  assert.ok(fn.includes("stopServiceHost(reason)"), "the host stops (KILL_ON_JOB_CLOSE takes the rest)");
  assert.ok(fn.includes("stopBackendCycles()"), "no backend cycle left scheduled");
  assert.ok(fn.includes("hostRespawning") && fn.includes("shellQuitting"), "refused mid-respawn / mid-quit");
  assert.ok(fn.includes("pollTimer"), "the state poll stops");
  const act = fnBody("activateServices");
  assert.ok(act.includes("startServiceHost()") && act.includes("hostStopPromise = null"), "a fresh host each time");
});

// -- update channel (REL-1 leftover)

test("REL-7 channel menu: stable and beta only, the resolved channel checked", () => {
  const items = tr.channelMenuModel("beta", upd.CHANNELS);
  assert.deepStrictEqual(items.map((i) => i.channel), ["stable", "beta"]);
  assert.deepStrictEqual(items.map((i) => i.checked), [false, true]);
  assert.deepStrictEqual(items.map((i) => i.label), ["Update channel: Stable", "Update channel: Beta"]);
  const legacy = upd.resolveChannel({ updateChannel: "dev" }, {});
  assert.deepStrictEqual(tr.channelMenuModel(legacy, upd.CHANNELS).map((i) => i.checked), [false, true],
    "a saved legacy dev reads as beta");
  assert.deepStrictEqual(tr.channelMenuModel("nonsense", upd.CHANNELS).map((i) => i.checked), [true, false]);
});

test("main.js REL-7: no dev channel menu item is left", () => {
  assert.ok(!/Update channel: Dev/.test(MAIN_SRC));
  assert.ok(!/setUpdateChannel\("dev"\)/.test(MAIN_SRC));
  assert.ok(MAIN_SRC.includes("tr.channelMenuModel(updateChannel, upd.CHANNELS)"));
});

// ---- REL-8 (ADR-021 D8, s185 C46): headless QA control hooks ---------------------
// --quit (sent to the running app through the single-instance handler) runs the
// tray's Quit; --qa-ready-file=<abs .json> writes one small JSON once the window
// and the services are up. Both are inert unless passed and never in a menu.

const qa = require("../src/qa_hooks");
const QA_DIR = path.join(os.tmpdir(), "rc-rel8-qa-fixture");
const QA_FILE = path.join(QA_DIR, "ready.json");

test("REL-8 qa_hooks: no flag = inert (no quit, no ready file)", () => {
  for (const argv of [[], ["Amberstone.exe"], ["electron", ".", "--hidden"], null, undefined, "x"]) {
    const a = qa.parseQaArgs(argv);
    assert.strictEqual(a.quit, false);
    assert.strictEqual(a.readyFile, null);
    assert.strictEqual(a.refused, null);
  }
});

test("REL-8 qa_hooks: --quit is an exact flag, never a prefix or a value", () => {
  assert.strictEqual(qa.parseQaArgs(["app.exe", "--quit"]).quit, true);
  assert.strictEqual(qa.parseQaArgs(["app.exe", "--hidden", "--quit"]).quit, true);
  for (const bad of ["--quit=1", "--quitx", "-quit", "/quit", "--QUIT-NOW", "quit"]) {
    assert.strictEqual(qa.parseQaArgs(["app.exe", bad]).quit, false, bad);
  }
  assert.strictEqual(qa.QUIT_FLAG, "--quit");
});

test("REL-8 qa_hooks: --qa-ready-file takes an absolute .json path, both spellings", () => {
  assert.strictEqual(qa.parseQaArgs(["a", "--qa-ready-file=" + QA_FILE]).readyFile, QA_FILE);
  assert.strictEqual(qa.parseQaArgs(["a", "--qa-ready-file", QA_FILE]).readyFile, QA_FILE);
  assert.strictEqual(qa.parseQaArgs(["a", "--qa-ready-file", QA_FILE, "--quit"]).quit, true);
  assert.strictEqual(qa.READY_FLAG, "--qa-ready-file");
});

test("REL-8 qa_hooks: a relative, non-.json, empty or missing ready path is refused, never used", () => {
  for (const argv of [
    ["a", "--qa-ready-file=ready.json"],
    ["a", "--qa-ready-file", path.join("rel", "ready.json")],
    ["a", "--qa-ready-file=" + path.join(QA_DIR, "ready.txt")],
    ["a", "--qa-ready-file="],
    ["a", "--qa-ready-file"],
    ["a", "--qa-ready-file", "--quit"],
    ["a", "--qa-ready-file=" + QA_FILE + "\u0000x"],
  ]) {
    const r = qa.parseQaArgs(argv);
    assert.strictEqual(r.readyFile, null, JSON.stringify(argv));
    assert.ok(typeof r.refused === "string" && r.refused.length > 0, "a reason: " + JSON.stringify(argv));
  }
});

test("REL-8 qa_hooks: the reporter writes ONCE, only after both window and services", () => {
  const writes = [];
  let t = 0.5;
  const rep = qa.createReadyReporter({
    file: QA_FILE,
    uptime: () => t,
    now: () => Date.UTC(2026, 11, 9, 12, 0, 0),
    write: (f, p) => writes.push([f, p]),
    info: () => ({ pid: 42, version: "1.0.0-beta.1", hidden: true, host: true, mode: "active" }),
  });
  t = 1.25;
  assert.strictEqual(rep.mark("window"), false);
  assert.strictEqual(rep.mark("window"), false, "a repeat mark keeps the first time");
  assert.strictEqual(writes.length, 0, "not before the services");
  t = 7.5;
  assert.strictEqual(rep.mark("services"), true);
  assert.strictEqual(rep.mark("services"), false);
  assert.strictEqual(writes.length, 1, "exactly one write");
  const [file, payload] = writes[0];
  assert.strictEqual(file, QA_FILE);
  assert.strictEqual(payload.schema, qa.READY_SCHEMA);
  assert.strictEqual(payload.window_s, 1.25);
  assert.strictEqual(payload.services_s, 7.5);
  assert.strictEqual(payload.ready_s, 7.5);
  assert.strictEqual(payload.pid, 42);
  assert.strictEqual(payload.version, "1.0.0-beta.1");
  assert.strictEqual(payload.hidden, true);
  assert.strictEqual(payload.written_at, "2026-12-09T12:00:00.000Z");
  assert.ok(!/token|secret|key/i.test(JSON.stringify(payload)), "nothing secret rides along");
  assert.ok(/^[\x20-\x7e]*$/.test(JSON.stringify(payload)), "ASCII");
});

test("REL-8 qa_hooks: no file = a reporter that never writes; unknown marks never complete it", () => {
  const writes = [];
  const off = qa.createReadyReporter({ file: null, uptime: () => 1, now: () => 0, write: (f, p) => writes.push(p), info: () => ({}) });
  assert.strictEqual(off.mark("window"), false);
  assert.strictEqual(off.mark("services"), false);
  const on = qa.createReadyReporter({ file: QA_FILE, uptime: () => 1, now: () => 0, write: (f, p) => writes.push(p), info: () => ({}) });
  assert.strictEqual(on.mark("window"), false);
  assert.strictEqual(on.mark("bogus"), false);
  assert.strictEqual(writes.length, 0);
  assert.deepStrictEqual([...qa.REQUIRED_MARKS], ["window", "services"]);
});

test("REL-8 qa_hooks: writeReadyFile is atomic (tmp then rename) and leaves no tmp", () => {
  fs.rmSync(QA_DIR, { recursive: true, force: true });
  fs.mkdirSync(QA_DIR, { recursive: true });
  qa.writeReadyFile(fs, QA_FILE, { schema: 1, window_s: 1 });
  assert.deepStrictEqual(JSON.parse(fs.readFileSync(QA_FILE, "ascii")), { schema: 1, window_s: 1 });
  assert.deepStrictEqual(fs.readdirSync(QA_DIR), ["ready.json"]);
  const calls = [];
  const fakeFs = {
    writeFileSync: (f, d, e) => calls.push(["write", f, e]),
    renameSync: (a, b) => calls.push(["rename", a, b]),
  };
  qa.writeReadyFile(fakeFs, QA_FILE, {});
  assert.deepStrictEqual(calls.map((c) => c[0]), ["write", "rename"]);
  assert.strictEqual(calls[0][1], QA_FILE + ".tmp");
  assert.strictEqual(calls[1][2], QA_FILE);
  fs.rmSync(QA_DIR, { recursive: true, force: true });
});

test("main.js REL-8: --quit from a second launch runs the tray's Quit, anything else opens", () => {
  const si = MAIN_SRC.slice(MAIN_SRC.indexOf('app.on("second-instance"'));
  const body = si.slice(0, si.indexOf("\n  });\n"));
  assert.ok(/app\.on\("second-instance", \(_event, argv\) => \{/.test(si), "reads the second launch's argv");
  assert.ok(body.includes("qa.parseQaArgs(argv).quit"), "the pure parser decides");
  const q = body.indexOf("quitApp();");
  const o = body.indexOf("openApp();");
  assert.ok(q !== -1 && o !== -1 && q < o, "quit first, open otherwise");
  assert.ok(body.slice(q, o).includes("return;"), "a quit never also opens");
  // The tray's Quit is the same function.
  assert.ok(MAIN_SRC.includes("quit: () => quitApp(),"));
});

test("main.js REL-8: a --quit launch with nothing running exits at once, starting nothing", () => {
  assert.ok(MAIN_SRC.includes("const qaArgs = qa.parseQaArgs(process.argv);"));
  assert.ok(
    /if \(!gotLock\) \{\s*app\.quit\(\);\s*\} else if \(qaArgs\.quit\) \{[^}]*app\.exit\(0\);\s*\} else \{/.test(MAIN_SRC),
    "no lock = the running app got the --quit; lock + --quit = nothing to quit"
  );
});

test("main.js REL-8: the ready file is marked at the first window load and at /api/health", () => {
  assert.ok(/startingWindow\.webContents\.once\("did-finish-load", \(\) => qaMark\("window"\)\);/.test(fnBody("createStartingWindow")));
  const cw = fnBody("createWindow");
  assert.ok(cw.slice(cw.indexOf('mainWindow.webContents.on("did-finish-load"')).includes('qaMark("window");'));
  assert.ok(fnBody("enterAppView").includes('qaMark("services");'), "services = /api/health answered");
  assert.ok(fnBody("activateServices").includes('qaMark("services");'), "the no-host path too");
  const mark = fnBody("qaMark");
  assert.ok(mark.includes("if (!qaReady)"), "inert without the flag");
  assert.ok(/catch \(/.test(mark), "a failed write never breaks the app");
  const ready = MAIN_SRC.indexOf("qaReady = qa.createReadyReporter(");
  assert.ok(ready !== -1 && ready < MAIN_SRC.indexOf('activateServices("app launch")'), "armed before the services start");
});

test("main.js REL-8: no menu or tray item exposes the QA hooks", () => {
  for (const name of ["buildMenu", "refreshTrayMenu"]) {
    const fn = fnBody(name);
    assert.ok(!/qa\.|--quit|qa-ready/.test(fn), name + " carries no QA hook");
  }
  for (const item of tr.trayMenuModel({ prefs: {} })) {
    assert.ok(!/qa/i.test(String(item.id || "")), "tray item " + item.id);
  }
});

// -- RM-2181: the watcher's process list runs with no console host (src/quiet_exec.js)

const qx = require("../src/quiet_exec");
const { EventEmitter } = require("events");

// A fake spawn: records its call, hands back a child whose stdout the test drives.
function fakeSpawn(opts) {
  const o = opts || {};
  const seen = { calls: [], killed: 0, child: null };
  const fn = (file, args, options) => {
    seen.calls.push({ file, args, options });
    if (o.throws) {
      throw o.throws;
    }
    const child = new EventEmitter();
    child.stdout = new EventEmitter();
    child.stdout.setEncoding = (enc) => { seen.encoding = enc; };
    child.kill = () => { seen.killed += 1; return true; };
    seen.child = child;
    return child;
  };
  return { fn, seen };
}

function fakeTimers() {
  const t = { pending: [], cleared: 0 };
  t.set = (fn, ms) => { const h = { fn, ms }; t.pending.push(h); return h; };
  t.clear = (h) => { t.cleared += 1; t.pending = t.pending.filter((x) => x !== h); };
  return t;
}

test("RM-2181 execNoConsole: detached + hidden, stdin and stderr ignored, no shell", () => {
  const sp = fakeSpawn();
  const tm = fakeTimers();
  qx.execNoConsole(sp.fn, "tasklist", ["/FO", "CSV", "/NH"], { setTimer: tm.set, clearTimer: tm.clear }, () => {});
  assert.strictEqual(sp.seen.calls.length, 1);
  const c = sp.seen.calls[0];
  assert.strictEqual(c.file, "tasklist");
  assert.deepStrictEqual(c.args, ["/FO", "CSV", "/NH"]);
  assert.strictEqual(c.options.detached, true, "DETACHED_PROCESS: no console, so no conhost.exe");
  assert.strictEqual(c.options.windowsHide, true);
  assert.deepStrictEqual(c.options.stdio, ["ignore", "pipe", "ignore"]);
  assert.ok(!c.options.shell, "never a shell");
  assert.strictEqual(sp.seen.encoding, "utf8");
});

test("RM-2181 execNoConsole: the whole stdout on a clean exit, exactly one callback", () => {
  const sp = fakeSpawn();
  const tm = fakeTimers();
  const got = [];
  qx.execNoConsole(sp.fn, "tasklist", [], { setTimer: tm.set, clearTimer: tm.clear }, (err, out) => got.push([err, out]));
  sp.seen.child.stdout.emit("data", '"a.exe","1"\r\n');
  sp.seen.child.stdout.emit("data", '"b.exe","2"\r\n');
  sp.seen.child.emit("exit", 0, null);
  sp.seen.child.emit("close", 0, null);
  assert.strictEqual(got.length, 1);
  assert.strictEqual(got[0][0], null);
  assert.strictEqual(got[0][1], '"a.exe","1"\r\n"b.exe","2"\r\n');
  assert.strictEqual(tm.pending.length, 0, "the timeout is cleared");
  assert.strictEqual(sp.seen.killed, 0);
});

test("RM-2181 execNoConsole: a non-zero exit, a spawn error or a throw is an error, once", () => {
  for (const drive of [
    (child) => child.emit("close", 1, null),
    (child) => { child.emit("error", Object.assign(new Error("x"), { code: "ENOENT" })); child.emit("close", -4058, null); },
  ]) {
    const sp = fakeSpawn();
    const tm = fakeTimers();
    const got = [];
    qx.execNoConsole(sp.fn, "tasklist", [], { setTimer: tm.set, clearTimer: tm.clear }, (err, out) => got.push([err, out]));
    drive(sp.seen.child);
    assert.strictEqual(got.length, 1);
    assert.ok(got[0][0] instanceof Error);
    assert.strictEqual(got[0][1], null);
    assert.strictEqual(tm.pending.length, 0, "the timeout is cleared");
  }
  const sp = fakeSpawn({ throws: Object.assign(new Error("boom"), { code: "EPERM" }) });
  const got = [];
  qx.execNoConsole(sp.fn, "tasklist", [], {}, (err, out) => got.push([err, out]));
  assert.strictEqual(got.length, 1);
  assert.strictEqual(got[0][0].code, "EPERM");
});

test("RM-2181 execNoConsole: a timeout or an over-cap output ends the child and errors once", () => {
  const sp = fakeSpawn();
  const tm = fakeTimers();
  const got = [];
  qx.execNoConsole(sp.fn, "tasklist", [], { timeout: 15000, setTimer: tm.set, clearTimer: tm.clear }, (err) => got.push(err));
  assert.strictEqual(tm.pending.length, 1);
  assert.strictEqual(tm.pending[0].ms, 15000);
  tm.pending[0].fn();
  sp.seen.child.emit("close", null, "SIGTERM");
  assert.strictEqual(got.length, 1);
  assert.strictEqual(got[0].code, "ETIMEDOUT");
  assert.strictEqual(sp.seen.killed, 1, "only its own child");

  const sp2 = fakeSpawn();
  const tm2 = fakeTimers();
  const got2 = [];
  qx.execNoConsole(sp2.fn, "tasklist", [], { maxBuffer: 8, setTimer: tm2.set, clearTimer: tm2.clear }, (err) => got2.push(err));
  sp2.seen.child.stdout.emit("data", "0123456789");
  sp2.seen.child.stdout.emit("data", "more");
  sp2.seen.child.emit("close", null, "SIGTERM");
  assert.strictEqual(got2.length, 1);
  assert.strictEqual(got2[0].code, "ERR_CHILD_PROCESS_STDIO_MAXBUFFER");
  assert.strictEqual(sp2.seen.killed, 1);
  assert.strictEqual(tm2.pending.length, 0);
});

test("RM-2181 sibling: the B3 game check lists with no console host; no execFile tasklist left in src", () => {
  const fn = fnBody("checkGameProcess");
  assert.ok(fn.includes('qx.execNoConsole(spawn, "tasklist", ["/FO", "CSV", "/NH"]'), "B3 uses the no-console helper");
  assert.ok(!/execFile\(/.test(fn), "no execFile in B3");
  assert.ok(fn.includes("cb(err ? true : bu.gameInTasklist(stdout).running)"), "a failed listing still reads as a game (fail safe)");
  for (const name of fs.readdirSync(SRC).filter((f) => f.endsWith(".js"))) {
    const code = fs.readFileSync(path.join(SRC, name), "utf8").split("\n").filter((l) => !/^\s*\/\//.test(l)).join("\n");
    assert.ok(!/execFile(Sync)?\(\s*["']tasklist/.test(code), name + ": no execFile tasklist (a conhost.exe per call)");
    assert.ok(!/spawn(Sync)?\(\s*["']tasklist/.test(code), name + ": tasklist only through quiet_exec");
  }
});

test("RM-2181 quiet_exec.js requires nothing (the spawn is injected); main.js wires it", () => {
  const src = fs.readFileSync(path.join(SRC, "quiet_exec.js"), "utf8");
  const code = src.split("\n").filter((l) => !/^\s*\/\//.test(l)).join("\n");
  assert.ok(!/\brequire\s*\(/.test(code), "no require");
  assert.ok(MAIN_SRC.includes('const qx = require("./quiet_exec");'), "main.js wires it");
});
