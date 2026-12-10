// rc-shell/test/secure_access.test.js
//
// REL-3 secure access (ADR-021 D4, s185 C43):
//   1. src/shell_secret.js - the shell-to-service secret is stored ONLY as
//      safeStorage ciphertext; no safeStorage = an ephemeral token, nothing
//      written; a corrupt or foreign file is replaced, never trusted;
//   2. src/launcher.js hostEnvironment / pickDashToken - the secret reaches the
//      host in its environment only, and the shell sends its own secret once it
//      launched the host;
//   3. src/redact.js - keys, tokens and auth headers never reach a console
//      line, with a positive control (an unwrapped console leaks);
//   4. source contracts on src/main.js (the wiring).
// ASCII only.

"use strict";

const test = require("node:test");
const assert = require("node:assert");
const fs = require("fs");
const os = require("os");
const path = require("path");

const ss = require("../src/shell_secret");
const lch = require("../src/launcher");
const rd = require("../src/redact");

const SRC = path.join(__dirname, "..", "src");
const MAIN = fs.readFileSync(path.join(SRC, "main.js"), "utf8");

// A stand-in for electron's safeStorage: XOR "ciphertext" with a marker, so a
// test can tell ciphertext from plaintext and decrypt only what it wrote.
function fakeSafeStorage(available) {
  const MARK = Buffer.from("DPAPI:");
  return {
    isEncryptionAvailable: () => available,
    encryptString: (s) => Buffer.concat([MARK, Buffer.from(Buffer.from(s, "utf8").map((b) => b ^ 0x5a))]),
    decryptString: (buf) => {
      if (!buf.subarray(0, MARK.length).equals(MARK)) {
        throw new Error("Error while decrypting the ciphertext provided to safeStorage.decryptString.");
      }
      return Buffer.from(buf.subarray(MARK.length).map((b) => b ^ 0x5a)).toString("utf8");
    },
  };
}

function tmpDir() {
  return fs.mkdtempSync(path.join(os.tmpdir(), "rc-c43-"));
}

function allBytes(dir) {
  const out = [];
  for (const name of fs.readdirSync(dir)) {
    out.push(fs.readFileSync(path.join(dir, name)));
  }
  return Buffer.concat(out);
}

// ---- 1. shell_secret ---------------------------------------------------------

test("mintToken: 32 random bytes as base64url, a legal header value", () => {
  const t = ss.mintToken();
  assert.ok(ss.validToken(t), t.length);
  assert.strictEqual(lch.readToken(t), t, "a legal X-RC-Token value");
  assert.notStrictEqual(ss.mintToken(), t, "random per call");
  assert.throws(() => ss.mintToken(() => Buffer.alloc(3)), /wrong length/);
});

test("first run with safeStorage: minted, stored as ciphertext only", () => {
  const dir = tmpDir();
  const r = ss.loadOrCreateShellToken({ safeStorage: fakeSafeStorage(true), userDataDir: dir });
  assert.strictEqual(r.source, "minted");
  assert.strictEqual(r.persisted, true);
  assert.ok(ss.validToken(r.token));
  const disk = allBytes(dir);
  assert.ok(disk.length > 0, "something was stored");
  assert.ok(!disk.includes(Buffer.from(r.token)), "the plaintext token is never on disk");
  assert.deepStrictEqual(fs.readdirSync(dir), [ss.TOKEN_FILE], "no tmp file left behind");
});

test("second run reads the same token back (per-install, stable)", () => {
  const dir = tmpDir();
  const a = ss.loadOrCreateShellToken({ safeStorage: fakeSafeStorage(true), userDataDir: dir });
  const b = ss.loadOrCreateShellToken({ safeStorage: fakeSafeStorage(true), userDataDir: dir });
  assert.strictEqual(b.source, "stored");
  assert.strictEqual(b.token, a.token);
});

test("safeStorage unavailable: an ephemeral token and NOTHING written", () => {
  const dir = tmpDir();
  const r = ss.loadOrCreateShellToken({ safeStorage: fakeSafeStorage(false), userDataDir: dir });
  assert.strictEqual(r.source, "ephemeral");
  assert.strictEqual(r.persisted, false);
  assert.strictEqual(r.reason, "safeStorage-unavailable");
  assert.ok(ss.validToken(r.token));
  assert.deepStrictEqual(fs.readdirSync(dir), [], "no plaintext fallback on disk");
  const none = ss.loadOrCreateShellToken({ safeStorage: undefined, userDataDir: dir });
  assert.strictEqual(none.source, "ephemeral");
  const throws = { isEncryptionAvailable: () => { throw new Error("x"); } };
  assert.strictEqual(ss.loadOrCreateShellToken({ safeStorage: throws, userDataDir: dir }).source, "ephemeral");
  assert.deepStrictEqual(fs.readdirSync(dir), []);
});

test("a corrupt or plaintext file is replaced, never trusted", () => {
  const dir = tmpDir();
  const planted = ss.mintToken();
  fs.writeFileSync(path.join(dir, ss.TOKEN_FILE), planted); // plaintext, not ciphertext.
  const r = ss.loadOrCreateShellToken({ safeStorage: fakeSafeStorage(true), userDataDir: dir });
  assert.strictEqual(r.source, "minted");
  assert.notStrictEqual(r.token, planted);
  assert.ok(!allBytes(dir).includes(Buffer.from(r.token)));
});

test("encryptString returning the plaintext is refused: ephemeral, not written", () => {
  const dir = tmpDir();
  const leaky = { isEncryptionAvailable: () => true, encryptString: (s) => Buffer.from(s), decryptString: (b) => b.toString() };
  const r = ss.loadOrCreateShellToken({ safeStorage: leaky, userDataDir: dir });
  assert.strictEqual(r.source, "ephemeral");
  assert.strictEqual(r.reason, "write-failed");
  assert.deepStrictEqual(fs.readdirSync(dir), []);
});

test("a write failure keeps the token for this run only", () => {
  const failing = {
    statSync: () => { throw Object.assign(new Error("x"), { code: "ENOENT" }); },
    readFileSync: () => { throw new Error("x"); },
    mkdirSync: () => {},
    writeFileSync: () => { throw Object.assign(new Error("x"), { code: "EACCES" }); },
    renameSync: () => {},
    unlinkSync: () => {},
  };
  const r = ss.loadOrCreateShellToken({ safeStorage: fakeSafeStorage(true), userDataDir: tmpDir(), fs: failing });
  assert.strictEqual(r.source, "ephemeral");
  assert.strictEqual(r.reason, "write-failed");
  assert.ok(ss.validToken(r.token));
});

test("a relative or missing userData path is ephemeral", () => {
  assert.strictEqual(ss.tokenPath("relative/dir"), null);
  const r = ss.loadOrCreateShellToken({ safeStorage: fakeSafeStorage(true), userDataDir: "relative" });
  assert.strictEqual(r.source, "ephemeral");
  assert.strictEqual(r.reason, "no-userData");
});

// ---- 2. launcher hand-off ------------------------------------------------------

test("hostEnvironment: the secret in env, inherited spellings replaced", () => {
  const t = ss.mintToken();
  const env = lch.hostEnvironment({ PATH: "p", rc_shell_token: "stale", Rc_Shell_Token: "x" }, t);
  assert.strictEqual(env.RC_SHELL_TOKEN, t);
  assert.strictEqual(env.PATH, "p");
  assert.deepStrictEqual(Object.keys(env).filter((k) => k.toUpperCase() === "RC_SHELL_TOKEN"), ["RC_SHELL_TOKEN"]);
  const none = lch.hostEnvironment({ RC_SHELL_TOKEN: "stale" }, null);
  assert.ok(!("RC_SHELL_TOKEN" in none), "no token = the variable is removed, never inherited");
  assert.ok(!("RC_SHELL_TOKEN" in lch.hostEnvironment({}, "bad token\n")), "an illegal value is never handed over");
});

test("hostLaunchPlan never carries the secret on the command line", () => {
  assert.ok(!/RC_SHELL_TOKEN|shellToken|token/i.test(lch.hostLaunchPlan.toString().replace(/\/\/[^\n]*/g, "")),
    "hostLaunchPlan argv has no token");
});

test("pickDashToken: own secret once the host was launched, else the file token", () => {
  const shell = ss.mintToken();
  const file = "file-token-0123456789";
  assert.strictEqual(lch.pickDashToken({ shellToken: shell, hostLaunched: true, fileToken: file }), shell);
  assert.strictEqual(lch.pickDashToken({ shellToken: shell, hostLaunched: false, fileToken: file }), file);
  assert.strictEqual(lch.pickDashToken({ shellToken: null, hostLaunched: true, fileToken: file }), file);
  assert.strictEqual(lch.pickDashToken({ shellToken: null, hostLaunched: true, fileToken: null }), null);
  assert.strictEqual(lch.pickDashToken({ shellToken: "a b", hostLaunched: true, fileToken: null }), null);
});

// ---- 3. redaction ----------------------------------------------------------------

const SAMPLES = [
  "key sk-ant-api03-AAAAbbbbCCCCdddd", // rc-credential-scan: allow-fixture
  "riot RGAPI-12345678-abcd-ef01",
  "X-RC-Token: abcdef0123456789",
  "headers {\"x-rc-token\":\"abcdef0123456789\"}",
  "Authorization: Bearer abc.def.ghi-123",
  "got bearer abcdefghijkl",
  "RC_DASH_TOKEN=abcdef0123456789",
  "RC_SHELL_TOKEN=abcdef0123456789",
  "RC_VISION_TOKEN: abcdef0123456789",
];

test("redactSecrets removes every secret shape", () => {
  for (const s of SAMPLES) {
    const out = rd.redactSecrets(s);
    assert.ok(out.includes(rd.REDACTED), s);
    assert.ok(!/abcdef0123456789|AAAAbbbbCCCCdddd|12345678-abcd|abc\.def\.ghi|abcdefghijkl/.test(out), out);
    assert.strictEqual(rd.redactSecrets(out), out, "idempotent: " + out);
  }
  assert.strictEqual(rd.redactSecrets("service host started (profile dev)"), "service host started (profile dev)");
});

test("a known secret value is redacted wherever it appears", () => {
  const t = ss.mintToken();
  assert.strictEqual(rd.redactSecrets("x " + t + " y", [t]), "x " + rd.REDACTED + " y");
  assert.strictEqual(rd.redactSecrets("short ab", ["ab"]), "short ab", "short values are not literal-redacted");
});

function captureConsole() {
  const lines = [];
  const con = {};
  for (const m of ["log", "info", "warn", "error", "debug"]) {
    con[m] = (...a) => lines.push(a.map(String).join(" "));
  }
  return { con, lines };
}

function leaks(lines, secrets) {
  return lines.some((l) => secrets.some((s) => l.includes(s)));
}

test("console redaction: positive control leaks, the wrapped console does not", () => {
  const t = ss.mintToken();
  const secretsOut = [t, "AAAAbbbbCCCCdddd", "abcdef0123456789"];
  const emit = (con) => {
    con.log("token " + t);
    con.warn("key sk-ant-api03-AAAAbbbbCCCCdddd"); // rc-credential-scan: allow-fixture
    con.error(new Error("X-RC-Token: abcdef0123456789"));
    con.info("Authorization: Bearer " + t);
  };
  const raw = captureConsole();
  emit(raw.con);
  assert.ok(leaks(raw.lines, secretsOut), "positive control: an unredacted console must leak, or this test proves nothing");
  const wrapped = captureConsole();
  rd.installConsoleRedaction(wrapped.con, () => [t]);
  rd.installConsoleRedaction(wrapped.con, () => []); // idempotent: the first wrap stays.
  emit(wrapped.con);
  assert.strictEqual(wrapped.lines.length, 4);
  assert.ok(!leaks(wrapped.lines, secretsOut), wrapped.lines.join("\n"));
});

// ---- 4. main.js wiring --------------------------------------------------------------

test("main.js: console redaction installed at load, before any window", () => {
  const at = MAIN.indexOf("redact.installConsoleRedaction(console");
  assert.ok(at > 0);
  assert.ok(at < MAIN.indexOf("app.whenReady()"));
});

test("main.js: the secret is loaded before the host spawn and the header hook", () => {
  const ready = MAIN.slice(MAIN.indexOf("app.whenReady().then("));
  const load = ready.indexOf("loadShellSecret();");
  assert.ok(load > 0);
  // RM-2181: the header hook goes in lazily with the first window
  // (ensureSessionSetup); every window path starts after the secret is loaded.
  assert.ok(!ready.slice(0, load).includes("ensureSessionSetup()"));
  assert.ok(load < ready.indexOf("createTray();"));
  assert.ok(load < ready.indexOf('activateServices("app launch")'));
  assert.ok(load < ready.indexOf("startRiotWatcher();"));
  assert.ok(/safeStorage: require\("electron"\)\.safeStorage/.test(MAIN), "electron safeStorage, DPAPI on Windows");
});

test("main.js: the host gets the secret by environment, never argv; the header uses pickDashToken", () => {
  assert.ok(/env: lch\.hostEnvironment\(process\.env, shellToken, stateRelocated \? stateRoot : null\)/.test(MAIN));
  assert.ok(/lch\.pickDashToken\(\{ shellToken,/.test(MAIN));
  assert.ok(!/console\.\w+\([^)]*shellToken/.test(MAIN), "the secret is never passed to a console call");
});
