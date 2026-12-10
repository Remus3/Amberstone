// rc-shell/test/hardening.test.js
//
// REL-3 lockdown + REL-2 icon + the D5/D7 installer (ADR-021 D4-D7, s185 C38):
//   1. the pure policy in src/hardening.js (debug switches, devtools, the
//      loopback navigation rule, external links, the permission rule, the
//      shell-page CSP);
//   2. source contracts on src/main.js (every window, the pre-lock refusal,
//      the session handlers, the icon);
//   3. electron-builder.yml (fuses, the assisted NSIS installer, its license
//      page and the uninstaller include, the icon keys, exe metadata);
//   4. installer/uninstaller.nsh (the user-data prompt) and
//      installer/license.txt (ASCII, LF, both public URLs).
// ASCII only.

"use strict";

const test = require("node:test");
const assert = require("node:assert");
const fs = require("fs");
const path = require("path");

const hd = require("../src/hardening");

const SHELL = path.join(__dirname, "..");
const SRC = path.join(SHELL, "src");
const MAIN_SRC = fs.readFileSync(path.join(SRC, "main.js"), "utf8");
const BUILDER_YML = fs.readFileSync(path.join(SHELL, "electron-builder.yml"), "utf8");
const PKG = JSON.parse(fs.readFileSync(path.join(SHELL, "package.json"), "utf8"));
const ORIGIN = "https://127.0.0.1:8888";

function fnBody(name) {
  const at = MAIN_SRC.indexOf("function " + name + "(");
  assert.ok(at !== -1, "main.js defines " + name);
  const rest = MAIN_SRC.slice(at);
  return rest.slice(0, rest.indexOf("\n}\n"));
}

// The indented block under a top-level YAML key (two-space children).
function yamlBlock(key) {
  const m = new RegExp("^" + key + ":\\s*\\n((?:[ ]{2,}.*\\n|\\s*\\n)+)", "m").exec(BUILDER_YML);
  assert.ok(m, "electron-builder.yml has a " + key + " block");
  return m[1];
}

function yamlValue(block, key) {
  const m = new RegExp("^\\s+" + key + ":\\s*(.+?)\\s*$", "m").exec(block);
  return m ? m[1] : null;
}

// ---- 1. pure policy ----------------------------------------------------------

test("lockdownPolicy: a packaged non-dev run is locked; dev and checkout runs keep devtools", () => {
  const prod = hd.lockdownPolicy({ isPackaged: true, profile: "packaged" });
  assert.deepStrictEqual(prod, { locked: true, allowDevTools: false, refuseDebugSwitches: true });
  const devPackaged = hd.lockdownPolicy({ isPackaged: true, profile: "dev" });
  assert.strictEqual(devPackaged.allowDevTools, true, "the dev profile keeps devtools");
  assert.strictEqual(devPackaged.locked, false);
  assert.strictEqual(devPackaged.refuseDebugSwitches, true, "a shipped exe never opens a debug port, any profile");
  const checkout = hd.lockdownPolicy({ isPackaged: false, profile: "dev" });
  assert.deepStrictEqual(checkout, { locked: false, allowDevTools: true, refuseDebugSwitches: false });
  assert.strictEqual(hd.lockdownPolicy({}).locked, false, "no facts = a checkout run");
  assert.strictEqual(hd.lockdownPolicy({ isPackaged: true }).locked, true, "packaged with no profile = locked");
});

test("debugSwitches: remote-debugging and inspect switches are found in any spelling", () => {
  assert.deepStrictEqual(hd.debugSwitches(["app.exe"]), []);
  assert.deepStrictEqual(hd.debugSwitches(["app.exe", "--remote-debugging-port=9222"]), ["remote-debugging-port"]);
  assert.deepStrictEqual(hd.debugSwitches(["app.exe", "--remote-debugging-port", "9222"]), ["remote-debugging-port"]);
  assert.deepStrictEqual(hd.debugSwitches(["app.exe", "--remote-debugging-pipe"]), ["remote-debugging-pipe"]);
  assert.deepStrictEqual(hd.debugSwitches(["app.exe", "--inspect"]), ["inspect"]);
  assert.deepStrictEqual(hd.debugSwitches(["app.exe", "--inspect=9229"]), ["inspect"]);
  assert.deepStrictEqual(hd.debugSwitches(["app.exe", "--inspect-brk=0"]), ["inspect-brk"]);
  assert.deepStrictEqual(hd.debugSwitches(["app.exe", "--INSPECT-PORT=1"]), ["inspect-port"]);
  assert.deepStrictEqual(hd.debugSwitches(["app.exe", "-inspect"]), ["inspect"], "Chromium also takes one dash");
  assert.deepStrictEqual(
    hd.debugSwitches(["app.exe", "--hidden", "--profile", "packaged", "--dormant"]),
    [],
    "the shell's own flags are not debug switches"
  );
  assert.deepStrictEqual(hd.debugSwitches(["app.exe", "--inspector-mode"]), [], "a prefix is not a match");
  assert.deepStrictEqual(hd.debugSwitches(null), []);
  for (const s of hd.DEBUG_SWITCHES) {
    assert.deepStrictEqual(hd.debugSwitches(["x", "--" + s]), [s], s);
  }
});

test("debugRefusal: only a run whose policy refuses debug switches quits on one", () => {
  const locked = hd.lockdownPolicy({ isPackaged: true, profile: "packaged" });
  const checkout = hd.lockdownPolicy({ isPackaged: false, profile: "dev" });
  assert.deepStrictEqual(hd.debugRefusal(locked, ["x", "--inspect"], []), { refuse: true, found: ["inspect"] });
  assert.deepStrictEqual(hd.debugRefusal(locked, ["x"], ["remote-debugging-port"]), {
    refuse: true,
    found: ["remote-debugging-port"],
  });
  assert.deepStrictEqual(hd.debugRefusal(locked, ["x"], []), { refuse: false, found: [] });
  assert.deepStrictEqual(hd.debugRefusal(checkout, ["x", "--inspect"], []), { refuse: false, found: ["inspect"] });
});

test("navigationAllowed: same origin AND loopback, nothing else", () => {
  assert.strictEqual(hd.navigationAllowed(ORIGIN + "/#tft", ORIGIN), true);
  assert.strictEqual(hd.navigationAllowed("https://localhost:8888/x", "https://localhost:8888"), true);
  assert.strictEqual(hd.navigationAllowed("https://127.0.0.1:8889/", ORIGIN), false, "another port");
  assert.strictEqual(hd.navigationAllowed("https://example.com/", ORIGIN), false);
  assert.strictEqual(hd.navigationAllowed("https://example.com/a", "https://example.com"), false, "same origin, not loopback");
  assert.strictEqual(hd.navigationAllowed("file:///C:/x.html", ORIGIN), false);
  assert.strictEqual(hd.navigationAllowed("", ORIGIN), false);
  assert.strictEqual(hd.navigationAllowed(ORIGIN, ""), false);
});

test("externalAllowed: a locked run opens https only; a checkout run http(s)", () => {
  const locked = { locked: true };
  const open = { locked: false };
  assert.strictEqual(hd.externalAllowed("https://amberstone.lol/terms.html", locked), true);
  assert.strictEqual(hd.externalAllowed("http://example.com/", locked), false);
  assert.strictEqual(hd.externalAllowed("http://example.com/", open), true);
  for (const p of [locked, open]) {
    assert.strictEqual(hd.externalAllowed("file:///C:/Windows/notepad.exe", p), false);
    assert.strictEqual(hd.externalAllowed("ms-settings:privacy", p), false);
    assert.strictEqual(hd.externalAllowed("javascript:alert(1)", p), false);
    assert.strictEqual(hd.externalAllowed("", p), false);
  }
});

test("permissionAllowed: deny by default; clipboard write only for the loopback RC origin", () => {
  assert.deepStrictEqual([...hd.ALLOWED_PERMISSIONS], ["clipboard-sanitized-write"]);
  assert.strictEqual(hd.permissionAllowed("clipboard-sanitized-write", ORIGIN + "/", ORIGIN), true);
  assert.strictEqual(hd.permissionAllowed("clipboard-sanitized-write", "https://example.com/", ORIGIN), false);
  assert.strictEqual(hd.permissionAllowed("clipboard-sanitized-write", "", ORIGIN), false);
  for (const p of ["media", "geolocation", "notifications", "openExternal", "clipboard-read", "fullscreen",
    "pointerLock", "midi", "hid", "serial", "usb", "display-capture", "unknown", ""]) {
    assert.strictEqual(hd.permissionAllowed(p, ORIGIN + "/", ORIGIN), false, p + " is denied");
  }
});

test("SHELL_PAGE_CSP: no script but the page's own file, no network, no forms, no base", () => {
  const csp = hd.SHELL_PAGE_CSP;
  assert.ok(csp.startsWith("default-src 'none';"));
  for (const part of ["base-uri 'none'", "form-action 'none'", "object-src 'none'", "script-src 'self' file:"]) {
    assert.ok(csp.includes(part), part);
  }
  assert.ok(!/unsafe-eval|unsafe-inline'[^;]*script|https?:/.test(csp.replace("style-src 'unsafe-inline'", "")));
  assert.ok(/^[\x20-\x7e]+$/.test(csp), "ASCII, one line");
});

// ---- 2. main.js wiring --------------------------------------------------------

test("main.js: every shell page carries exactly the shared CSP meta", () => {
  const pages = fs.readdirSync(SRC).filter((f) => f.endsWith(".html"));
  assert.ok(pages.length >= 2, "premise: starting.html and overlay_toggle.html");
  for (const f of pages) {
    const html = fs.readFileSync(path.join(SRC, f), "utf8");
    const metas = html.match(/<meta http-equiv="Content-Security-Policy" content="([^"]*)">/g) || [];
    assert.strictEqual(metas.length, 1, f + " has one CSP meta");
    assert.ok(metas[0].includes('content="' + hd.SHELL_PAGE_CSP + '"'), f + " uses hd.SHELL_PAGE_CSP");
  }
});

test("main.js: every BrowserWindow is isolated, sandboxed, node-free, devtools by policy", () => {
  const sites = MAIN_SRC.split("new BrowserWindow(").length - 1;
  assert.strictEqual(sites, 5, "premise: companion, overlay, toggle, starting, REL-4 update prompt");
  const prefs = MAIN_SRC.match(/webPreferences: \{[\s\S]*?\n\s{4,6}\},/g) || [];
  assert.strictEqual(prefs.length, sites, "one webPreferences block per window");
  for (const p of prefs) {
    assert.ok(p.includes("contextIsolation: true"), p);
    assert.ok(p.includes("nodeIntegration: false"), p);
    assert.ok(p.includes("sandbox: true"), p);
    assert.ok(p.includes("devTools: lockdown.allowDevTools"), p);
    assert.ok(!/webviewTag:\s*true|webSecurity:\s*false|allowRunningInsecureContent:\s*true/.test(p), p);
  }
  assert.ok(!/openDevTools\(/.test(MAIN_SRC), "no openDevTools call anywhere");
});

test("main.js: the policy is computed once, before the single-instance lock, and a debug switch quits", () => {
  const policyAt = MAIN_SRC.indexOf("const lockdown = hd.lockdownPolicy(");
  const lockAt = MAIN_SRC.indexOf("app.requestSingleInstanceLock()");
  assert.ok(policyAt !== -1 && lockAt !== -1 && policyAt < lockAt, "policy before the lock");
  assert.ok(MAIN_SRC.slice(policyAt, policyAt + 300).includes("lch.resolveProfile("), "from the launcher profile");
  const refusalAt = MAIN_SRC.indexOf("hd.debugRefusal(lockdown,");
  assert.ok(refusalAt !== -1 && refusalAt < lockAt, "the debug refusal runs before the lock");
  assert.ok(MAIN_SRC.includes("app.commandLine.hasSwitch("), "Chromium-parsed switches are asked too");
  const gate = MAIN_SRC.slice(lockAt - 200, lockAt + 200);
  assert.ok(/debugRefused/.test(gate), "a refused run never takes the lock");
  assert.ok(MAIN_SRC.includes("app.exit(1)"), "a refused run exits");
});

test("main.js: navigation and window.open go through the hardening policy", () => {
  const body = fnBody("guardNavigation");
  assert.ok(body.includes("setWindowOpenHandler("), "window.open is handled");
  assert.ok(body.includes('return { action: "deny" }'), "never a new Electron window");
  assert.ok(body.includes("hd.navigationAllowed("), "will-navigate asks the loopback same-origin rule");
  assert.ok(fnBody("openExternalSafe").includes("hd.externalAllowed("), "external opens go through the policy");
});

test("main.js: session handlers deny every permission but the allow-listed one, and no webview", () => {
  const body = fnBody("installSessionHardening");
  assert.ok(body.includes("setPermissionRequestHandler("), "request handler");
  assert.ok(body.includes("setPermissionCheckHandler("), "check handler");
  assert.strictEqual((body.match(/hd\.permissionAllowed\(/g) || []).length, 2, "both ask the pure rule");
  assert.ok(MAIN_SRC.includes('"will-attach-webview"'), "webviews are refused");
  assert.ok(MAIN_SRC.includes('app.on("web-contents-created"'), "for every webContents");
});

// RM-2181 (s186): the first touch of session.defaultSession starts a renderer
// process even with no window (measured on Electron 45: an empty app 3
// processes / 169 MB working set; the same app touching defaultSession 4 / 233
// MB; a non-default partition does not do it). So the session hooks go in
// lazily, once, before the first window - and a DORMANT start never touches it.
test("main.js RM-2181: the default session is set up once, before every window, never by a DORMANT start", () => {
  const code = MAIN_SRC.split("\n").filter((l) => !/^\s*\/\//.test(l)).join("\n");
  const ensure = fnBody("ensureSessionSetup");
  assert.ok(/if \(sessionReady\) \{\s*return;\s*\}\s*sessionReady = true;/.test(ensure), "once");
  assert.ok(ensure.includes("installSessionHardening();") && ensure.includes("installTokenHeader();"), "both hooks");
  assert.strictEqual((code.match(/installSessionHardening\(\);/g) || []).length, 1, "hardening only via ensureSessionSetup");
  assert.strictEqual((code.match(/installTokenHeader\(\);/g) || []).length, 1, "token header only via ensureSessionSetup");
  assert.strictEqual((code.match(/session\.defaultSession/g) || []).length, 2, "the session is touched only by the two installers");
  assert.ok(fnBody("installSessionHardening").includes("session.defaultSession"));
  assert.ok(fnBody("installTokenHeader").includes("session.defaultSession"));
  const creators = ["createWindow", "createOverlayWindow", "createToggleWindow", "createStartingWindow", "createUpdatePromptWindow"];
  for (const name of creators) {
    const body = fnBody(name);
    const at = body.indexOf("ensureSessionSetup();");
    assert.ok(at !== -1 && at < body.indexOf("new BrowserWindow("), name + " sets the session up before its window");
  }
  assert.strictEqual((code.match(/new BrowserWindow\(/g) || []).length, creators.length, "no other window creator");
  const ready = MAIN_SRC.slice(MAIN_SRC.indexOf("app.whenReady().then("));
  const readyBody = ready.slice(0, ready.indexOf("\n  });\n"));
  for (const call of ["ensureSessionSetup()", "installSessionHardening()", "installTokenHeader()", "session.defaultSession"]) {
    assert.ok(!readyBody.includes(call), "the ready block never touches the session: " + call);
  }
  const act = fnBody("activateServices");
  assert.ok(act.includes("ensureSessionSetup();") && act.indexOf("ensureSessionSetup();") < act.indexOf("startServiceHost();"),
    "ACTIVE sets the session up first");
});

test("main.js: the companion and starting windows and the tray use the app icon (REL-2)", () => {
  assert.ok(fnBody("appIconPath").includes('"assets", "icon.ico"'), "one icon path");
  const companion = MAIN_SRC.slice(MAIN_SRC.indexOf("const opts = {"), MAIN_SRC.indexOf("mainWindow = new BrowserWindow(opts)"));
  assert.ok(companion.includes("icon: appIconPath()"), "companion window icon");
  assert.ok(fnBody("createStartingWindow").includes("icon: appIconPath()"), "starting window icon");
  assert.ok(fnBody("trayIconImage").includes("appIconPath()"), "tray icon");
});

test("main.js: the product-rename migration runs before the lock and before any userData read", () => {
  const migAt = MAIN_SRC.indexOf("migrateProductRename();");
  const lockAt = MAIN_SRC.indexOf("app.requestSingleInstanceLock()");
  assert.ok(migAt !== -1 && migAt < lockAt, "before the single-instance lock (it writes into userData)");
  const body = fnBody("migrateProductRename");
  assert.ok(body.includes("lch.productRenameMigration("), "the pure plan decides");
  assert.ok(body.includes("lch.copyTreeMissing("), "copy, never move");
  assert.ok(!/rmSync|unlinkSync|rmdirSync|renameSync/.test(body), "the old folder is never deleted");
});

// ---- 3. electron-builder.yml ---------------------------------------------------

test("builder: productName is Amberstone and package.json agrees (D7)", () => {
  assert.strictEqual(/^productName:\s*(.+?)\s*$/m.exec(BUILDER_YML)[1], "Amberstone");
  assert.strictEqual(PKG.productName, "Amberstone");
  assert.ok(/^appId: com\.amberstone\.shell$/m.test(BUILDER_YML), "appId stays (a new one never upgrades in place)");
});

test("builder: electron fuses lock the binary (D4)", () => {
  const f = yamlBlock("electronFuses");
  const want = {
    runAsNode: "false",
    enableNodeOptionsEnvironmentVariable: "false",
    enableNodeCliInspectArguments: "false",
    enableEmbeddedAsarIntegrityValidation: "true",
    onlyLoadAppFromAsar: "true",
    enableCookieEncryption: "true",
  };
  for (const [k, v] of Object.entries(want)) {
    assert.strictEqual(yamlValue(f, k), v, k);
  }
  assert.ok(!/^asar:\s*false/m.test(BUILDER_YML), "OnlyLoadAppFromAsar needs the asar");
});

test("builder: the icon ships in the asar and feeds the exe, installer and uninstaller (D6)", () => {
  assert.ok(/^files:\s*\n(?:[ ]+(?:-\s|#).*\n)*[ ]+-\s+assets\/icon\.ico\s*$/m.test(BUILDER_YML), "files carries the icon");
  assert.strictEqual(yamlValue(yamlBlock("win"), "icon"), "assets/icon.ico");
  const n = yamlBlock("nsis");
  for (const k of ["installerIcon", "uninstallerIcon", "installerHeaderIcon"]) {
    assert.strictEqual(yamlValue(n, k), "assets/icon.ico", k);
  }
  assert.ok(fs.existsSync(path.join(SHELL, "assets", "icon.ico")));
});

test("builder: exe metadata - ASCII copyright, company from the author, version from package.json", () => {
  const c = /^copyright:\s*"?(.+?)"?\s*$/m.exec(BUILDER_YML);
  assert.ok(c, "an explicit copyright (the default carries a non-ASCII sign)");
  assert.ok(/^[\x20-\x7e]+$/.test(c[1]) && c[1].includes("Amberstone"), c[1]);
  assert.strictEqual(PKG.author, "Amberstone", "CompanyName comes from the author");
  assert.ok(!/^\s*extraMetadata:/m.test(BUILDER_YML), "no version override (REL-1)");
  // s185 C45b (ADR-021 D2): buildVersion is the exe FileVersion, four numeric
  // parts whose first three are the package.json version core
  // (tools/stamp_version.py windows_file_version holds the exact mapping and
  // its tests; `stamp_version.py --check` fails on drift).
  const bv = /^buildVersion:\s*"?(\d+)\.(\d+)\.(\d+)\.(\d+)"?\s*$/m.exec(BUILDER_YML);
  assert.ok(bv, "a numeric four-part buildVersion");
  assert.strictEqual(bv.slice(1, 4).join("."), PKG.version.split("-")[0], "same X.Y.Z as package.json");
  assert.ok(bv.slice(1).every((p) => Number(p) <= 65535), "each part fits a WORD");
});

test("builder: an assisted per-user NSIS installer with the Terms / Privacy page (D5, D7)", () => {
  const n = yamlBlock("nsis");
  assert.strictEqual(yamlValue(n, "oneClick"), "false", "a license page needs the assisted installer");
  assert.strictEqual(yamlValue(n, "perMachine"), "false", "per-user, no admin");
  assert.strictEqual(yamlValue(n, "allowToChangeInstallationDirectory"), "false", "%LOCALAPPDATA%\\Programs\\Amberstone");
  assert.strictEqual(yamlValue(n, "deleteAppDataOnUninstall"), "false", "user data is asked about, never auto-deleted");
  assert.strictEqual(yamlValue(n, "shortcutName"), "Amberstone");
  assert.strictEqual(yamlValue(n, "license"), "installer/license.txt", "explicit: never auto-discovered (BOM rewrite)");
  assert.strictEqual(yamlValue(n, "include"), "installer/uninstaller.nsh");
  assert.ok(fs.existsSync(path.join(SHELL, "installer", "license.txt")));
  assert.ok(fs.existsSync(path.join(SHELL, "installer", "uninstaller.nsh")));
});

// ---- 4. installer files ----------------------------------------------------------

test("installer/license.txt: ASCII, LF, no BOM, names both public URLs", () => {
  const raw = fs.readFileSync(path.join(SHELL, "installer", "license.txt"));
  assert.ok(raw.length > 2000, "the full Terms and Privacy text");
  assert.notDeepStrictEqual([...raw.subarray(0, 3)], [0xef, 0xbb, 0xbf], "no BOM");
  assert.ok(!raw.includes(13), "LF only");
  for (const b of raw) {
    assert.ok(b === 10 || (b >= 0x20 && b <= 0x7e), "ASCII byte " + b);
  }
  const text = raw.toString("utf8");
  assert.ok(text.includes("https://amberstone.lol/terms.html"));
  assert.ok(text.includes("https://amberstone.lol/privacy.html"));
});

test("installer/uninstaller.nsh: asks before deleting user data, default No; silent and update runs keep it", () => {
  const nsh = fs.readFileSync(path.join(SHELL, "installer", "uninstaller.nsh"), "utf8");
  assert.ok(/^[\x0a\x20-\x7e]*$/.test(nsh), "ASCII + LF only");
  const macro = /!macro customUnInstall\n([\s\S]*?)!macroend/.exec(nsh);
  assert.ok(macro, "the customUnInstall macro");
  const body = macro[1];
  assert.ok(body.includes("${ifNot} ${isUpdated}"), "an updater-driven uninstall keeps data");
  assert.ok(body.includes("${ifNot} ${Silent}"), "a silent (/S) uninstall keeps data");
  assert.ok(/MessageBox MB_YESNO\|MB_ICONQUESTION\|MB_DEFBUTTON2 /.test(body), "Yes / No, No preselected");
  assert.ok(/\/SD IDNO/.test(body), "the silent default is No");
  assert.ok(body.includes('RMDir /r "$APPDATA\\${PRODUCT_FILENAME}"'), "the productName folder only");
  assert.strictEqual((body.match(/RMDir/g) || []).length, 1, "one delete, nothing else");
  assert.ok(body.includes("SetShellVarContext current"), "user data is always per user");
  for (const re of [/CurrentVersion\\Run/i, /schtasks/i, /\$SMSTARTUP/i, /WriteRegStr/i]) {
    assert.ok(!re.test(nsh), "the include must not match " + re);
  }
});

test("installer/uninstaller.nsh REL-8: /DELETEDATA deletes silently for automation; the prompt is unchanged", () => {
  const nsh = fs.readFileSync(path.join(SHELL, "installer", "uninstaller.nsh"), "utf8");
  const body = /!macro customUnInstall\n([\s\S]*?)!macroend/.exec(nsh)[1];
  // The interactive prompt stays byte-for-byte what s185 C38 shipped.
  assert.ok(body.includes(
    'MessageBox MB_YESNO|MB_ICONQUESTION|MB_DEFBUTTON2 "Also delete your Amberstone settings and data?' +
    "$\\r$\\n$\\r$\\nThis removes your saved settings, overlay layout and logs. Choose No to keep them " +
    'for a later reinstall." /SD IDNO IDNO amberstoneKeepUserData'), "the prompt text and default are unchanged");
  // The switch is read from the uninstaller's own parameters, documented in the header.
  assert.ok(body.includes("${GetParameters}"), "reads the command line");
  assert.ok(/\$\{GetOptions\} \S+ "\/DELETEDATA" /.test(body), "the /DELETEDATA option");
  assert.ok(/\/DELETEDATA/.test(nsh.slice(0, nsh.indexOf("!macro customUnInstall"))), "documented in the header");
  // Ordering: the switch is checked inside the not-updated branch, so an
  // updater run keeps the data even if the switch is passed.
  const upd = body.indexOf("${ifNot} ${isUpdated}");
  assert.ok(upd !== -1 && upd < body.indexOf("/DELETEDATA"), "an update never deletes");
  // Without the switch a silent run still never asks and keeps the data.
  const opt = body.indexOf("/DELETEDATA");
  const silent = body.indexOf("${ifNot} ${Silent}");
  assert.ok(silent > opt, "the silent check guards the prompt in the no-switch branch");
  assert.strictEqual((body.match(/RMDir/g) || []).length, 1, "still one delete, shared by both paths");
});
