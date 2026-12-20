// rc-gep/test/consent.test.mjs
//
// Section 2c (a) + (b): the Overwolf CMP launch check, the ads gate, the
// Manage ad-privacy IPC and the preload bridge, all driven with FAKES (no
// Electron, no ow-electron, no network). Run: node --test
//
// ASCII only.

import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import vm from "node:vm";

import {
  CONSENT_STATUS,
  IPC_CONSENT_STATUS,
  IPC_OPEN_AD_PRIVACY,
  createConsentGate,
  ensureConsentBeforeAds,
  runLaunchConsentCheck,
  wireConsentIpc,
} from "../src/consent.js";
import { PRELOAD_PATH } from "../src/window.js";
import { AD_PRIVACY_MESSAGES, openAdPrivacy } from "../renderer/app.js";

const CONSENT_SRC = new URL("../src/consent.js", import.meta.url);
const MAIN_SRC = new URL("../src/main.js", import.meta.url);

// A fake app.overwolf: records every call in order; each answer is a value or
// an Error (rejected). firstLayer may be a promise the test resolves itself.
function fakeApi(opts = {}) {
  const calls = [];
  const answer = (name, v) => {
    calls.push(name);
    if (v instanceof Error) return Promise.reject(v);
    return Promise.resolve(v);
  };
  return {
    calls,
    args: {},
    isCMPRequired() {
      return answer("isCMPRequired", opts.required);
    },
    shouldShowCMPFirstLayer() {
      return answer("shouldShowCMPFirstLayer", opts.show);
    },
    openCMPFirstLayerWindow(o) {
      this.args.openCMPFirstLayerWindow = o;
      calls.push("openCMPFirstLayerWindow");
      if (opts.firstLayer) return opts.firstLayer;
      return opts.firstLayerError ? Promise.reject(opts.firstLayerError) : Promise.resolve();
    },
    openAdPrivacySettingsWindow(o) {
      this.args.openAdPrivacySettingsWindow = o;
      return answer("openAdPrivacySettingsWindow", opts.manageError || undefined);
    },
    rejectAllConsent() {
      return answer("rejectAllConsent", undefined);
    },
    openCMPWindow() {
      return answer("openCMPWindow", undefined);
    },
  };
}

function recLogger() {
  const lines = [];
  const rec = (lvl) => (...a) => lines.push(lvl + ": " + a.join(" "));
  return { lines, info: rec("info"), warn: rec("warn"), error: rec("error") };
}

const tick = () => new Promise((r) => setImmediate(r));

// --- the launch check: order and branches ---------------------------------

test("required + should-show: isCMPRequired, shouldShow, then the first layer", async () => {
  const api = fakeApi({ required: true, show: true });
  const parent = { isDestroyed: () => false };
  const res = await runLaunchConsentCheck(api, { getParent: () => parent });
  assert.deepEqual(api.calls, ["isCMPRequired", "shouldShowCMPFirstLayer", "openCMPFirstLayerWindow"]);
  assert.equal(res.status, CONSENT_STATUS.FIRST_LAYER_SHOWN);
  assert.equal(res.adsAllowed, true);
  assert.equal(res.firstLayerShown, true);
  assert.equal(api.args.openCMPFirstLayerWindow.parent, parent);
  assert.equal(api.args.openCMPFirstLayerWindow.appName, "Amberstone");
});

test("required + not-show (already answered): no first layer, ads allowed", async () => {
  const api = fakeApi({ required: true, show: false });
  const res = await runLaunchConsentCheck(api);
  assert.deepEqual(api.calls, ["isCMPRequired", "shouldShowCMPFirstLayer"]);
  assert.equal(res.status, CONSENT_STATUS.ALREADY_ANSWERED);
  assert.equal(res.adsAllowed, true);
  assert.equal(res.firstLayerShown, false);
});

test("not required: stops after isCMPRequired, ads allowed", async () => {
  const api = fakeApi({ required: false, show: true });
  const res = await runLaunchConsentCheck(api);
  assert.deepEqual(api.calls, ["isCMPRequired"]);
  assert.equal(res.status, CONSENT_STATUS.NOT_REQUIRED);
  assert.equal(res.adsAllowed, true);
});

test("the check never calls the deprecated openCMPWindow or rejectAllConsent", async () => {
  for (const o of [{ required: true, show: true }, { required: true, show: false }, { required: false }]) {
    const api = fakeApi(o);
    await runLaunchConsentCheck(api);
    assert.equal(api.calls.includes("openCMPWindow"), false);
    assert.equal(api.calls.includes("rejectAllConsent"), false);
  }
  const src = readFileSync(CONSENT_SRC, "utf8");
  assert.equal(/openCMPWindow\s*\(/.test(src.replace(/^\/\/.*$/gm, "")), false);
});

test("API missing (plain Electron): gate resolves no-ads, logs ONCE, never throws", async () => {
  for (const api of [null, undefined, {}, { isCMPRequired: () => Promise.resolve(true) }]) {
    const logger = recLogger();
    const gate = createConsentGate({ api, logger });
    const res = await gate.resolved;
    assert.equal(res.status, CONSENT_STATUS.API_MISSING);
    assert.equal(res.adsAllowed, false);
    await gate.resolved;
    await gate.ensureConsentBeforeAds(() => assert.fail("ads must not init"));
    const manage = await gate.openManage();
    assert.deepEqual(manage, { ok: false, reason: "cmp-api-missing" });
    assert.equal(logger.lines.length, 1, logger.lines.join("|"));
    assert.match(logger.lines[0], /^info: Overwolf CMP API not present/);
  }
});

test("API throws or rejects at any step: gate resolves no-ads and never throws", async () => {
  const boom = new Error("cmp page failed to load");
  const cases = [
    { required: boom },
    { required: true, show: boom },
    { required: true, show: true, firstLayerError: boom },
  ];
  for (const o of cases) {
    const logger = recLogger();
    const gate = createConsentGate({ api: fakeApi(o), logger });
    const res = await gate.resolved;
    assert.equal(res.status, CONSENT_STATUS.ERROR);
    assert.equal(res.adsAllowed, false);
    assert.equal(logger.lines.length, 1);
    assert.match(logger.lines[0], /^warn: CMP launch check failed/);
  }
  // A synchronous throw (not a rejection) is caught too.
  const sync = fakeApi({});
  sync.isCMPRequired = () => {
    throw new Error("sync boom");
  };
  const res = await runLaunchConsentCheck(sync);
  assert.equal(res.status, CONSENT_STATUS.ERROR);
});

test("a destroyed parent window is not passed to the first layer", async () => {
  const api = fakeApi({ required: true, show: true });
  await runLaunchConsentCheck(api, { getParent: () => ({ isDestroyed: () => true }) });
  assert.equal("parent" in api.args.openCMPFirstLayerWindow, false);
});

// --- the ads gate: ordering -------------------------------------------------

test("ads cannot init before the first layer resolves", async () => {
  let resolveFirst;
  const firstLayer = new Promise((r) => (resolveFirst = r));
  const api = fakeApi({ required: true, show: true, firstLayer });
  const gate = createConsentGate({ api });
  const order = [];
  gate.start();
  const pending = ensureConsentBeforeAds(gate, () => {
    order.push("ads-init");
    return "ad-units";
  });
  for (let i = 0; i < 5; i++) await tick();
  assert.deepEqual(api.calls, ["isCMPRequired", "shouldShowCMPFirstLayer", "openCMPFirstLayerWindow"]);
  assert.deepEqual(order, [], "ads initialised while the first layer was still open");
  assert.equal(gate.isResolved(), false);
  order.push("first-layer-resolved");
  resolveFirst();
  const out = await pending;
  assert.deepEqual(order, ["first-layer-resolved", "ads-init"]);
  assert.equal(out.initialised, true);
  assert.equal(out.value, "ad-units");
  assert.equal(gate.isResolved(), true);
});

test("ensureConsentBeforeAds starts the check itself, so no caller can skip it", async () => {
  const api = fakeApi({ required: false });
  const gate = createConsentGate({ api });
  let inited = 0;
  const out = await gate.ensureConsentBeforeAds(() => (inited += 1));
  assert.deepEqual(api.calls, ["isCMPRequired"]);
  assert.equal(inited, 1);
  assert.equal(out.consent.status, CONSENT_STATUS.NOT_REQUIRED);
});

test("no-ads outcomes never call the ad init", async () => {
  for (const api of [null, fakeApi({ required: new Error("x") })]) {
    const gate = createConsentGate({ api });
    const out = await ensureConsentBeforeAds(gate, () => assert.fail("ads must not init"));
    assert.equal(out.initialised, false);
    assert.equal(out.consent.adsAllowed, false);
  }
});

// --- every launch, never cached --------------------------------------------

test("the check runs on EVERY launch: a new gate re-runs it, nothing is cached", async () => {
  const api = fakeApi({ required: true, show: false });
  // Launch 1.
  const g1 = createConsentGate({ api });
  await g1.resolved;
  await g1.resolved; // one launch runs the check once
  assert.equal(api.calls.filter((c) => c === "shouldShowCMPFirstLayer").length, 1);
  // Launch 2 (a new process builds a new gate): the check runs again.
  const g2 = createConsentGate({ api });
  await g2.resolved;
  assert.equal(api.calls.filter((c) => c === "isCMPRequired").length, 2);
  assert.equal(api.calls.filter((c) => c === "shouldShowCMPFirstLayer").length, 2);
  // Launch 3 with the user still unanswered: the first layer shows again.
  const api3 = fakeApi({ required: true, show: true });
  await createConsentGate({ api: api3 }).resolved;
  await createConsentGate({ api: api3 }).resolved;
  assert.equal(api3.calls.filter((c) => c === "openCMPFirstLayerWindow").length, 2);
  // No persistence at all: no fs, no storage, no "already shown" flag.
  const src = readFileSync(CONSENT_SRC, "utf8");
  for (const banned of ["node:fs", "require(", "localStorage", "electron-store", "writeFile"]) {
    assert.equal(src.includes(banned), false, banned);
  }
});

test("main.js bootstrap builds a fresh gate per launch and starts it", () => {
  const src = readFileSync(MAIN_SRC, "utf8");
  const boot = src.slice(src.indexOf("async function bootstrap()"));
  assert.match(boot, /createConsentGate\(\{ api: app\.overwolf/);
  assert.match(boot, /wireConsentIpc\(\{ ipcMain: electron\.ipcMain/);
  assert.match(boot, /consentGate\.start\(\);/);
  // The gate is built inside bootstrap (per process), not at module scope.
  assert.equal(src.slice(0, src.indexOf("async function bootstrap()")).includes("createConsentGate("), false);
});

// --- Manage: IPC and preload -----------------------------------------------

function fakeIpcMain() {
  const handlers = {};
  return { handlers, handle: (ch, fn) => (handlers[ch] = fn) };
}

test("Manage IPC calls openAdPrivacySettingsWindow (modal, parented), not gated on isCMPRequired", async () => {
  const api = fakeApi({ required: false });
  const win = { webContents: { id: 1 }, isDestroyed: () => false };
  const gate = createConsentGate({ api, getParent: () => win });
  const ipcMain = fakeIpcMain();
  wireConsentIpc({ ipcMain, gate, window: win });
  const res = await ipcMain.handlers[IPC_OPEN_AD_PRIVACY]({ sender: win.webContents });
  assert.deepEqual(res, { ok: true });
  assert.deepEqual(api.calls, ["openAdPrivacySettingsWindow"]);
  assert.equal(api.args.openAdPrivacySettingsWindow.modal, true);
  assert.equal(api.args.openAdPrivacySettingsWindow.parent, win);
});

test("Manage IPC: a failing open and a foreign sender are reported, never thrown", async () => {
  const api = fakeApi({ manageError: new Error("load failed") });
  const win = { webContents: { id: 1 } };
  const gate = createConsentGate({ api, getParent: () => win, logger: recLogger() });
  const ipcMain = fakeIpcMain();
  wireConsentIpc({ ipcMain, gate, window: win });
  assert.deepEqual(await ipcMain.handlers[IPC_OPEN_AD_PRIVACY]({ sender: win.webContents }), {
    ok: false,
    reason: "cmp-open-failed",
  });
  const before = api.calls.length;
  assert.deepEqual(await ipcMain.handlers[IPC_OPEN_AD_PRIVACY]({ sender: { id: 2 } }), {
    ok: false,
    reason: "untrusted-sender",
  });
  assert.equal(api.calls.length, before);
});

test("consent-status IPC answers only after the gate resolves", async () => {
  const api = fakeApi({ required: true, show: false });
  const gate = createConsentGate({ api });
  const ipcMain = fakeIpcMain();
  wireConsentIpc({ ipcMain, gate });
  assert.deepEqual(await ipcMain.handlers[IPC_CONSENT_STATUS]({}), {
    adsAllowed: true,
    status: CONSENT_STATUS.ALREADY_ANSWERED,
  });
});

test("preload exposes only the two privacy calls over the consent.js channels", async () => {
  const src = readFileSync(PRELOAD_PATH, "utf8");
  const exposed = {};
  const invoked = [];
  const electron = {
    contextBridge: { exposeInMainWorld: (key, api) => (exposed[key] = api) },
    ipcRenderer: { invoke: (ch) => (invoked.push(ch), Promise.resolve({ ok: true })), on: () => {} },
  };
  const sandbox = { require: (m) => (m === "electron" ? electron : assert.fail("preload required " + m)) };
  vm.runInNewContext(src, sandbox, { filename: "preload.cjs" });
  // s185 C33 added the League review bridge (pinned in test/lol_recorder.test.mjs).
  assert.deepEqual(Object.keys(exposed), ["amberstonePrivacy", "amberstoneLeague"]);
  assert.deepEqual(Object.keys(exposed.amberstonePrivacy).sort(), ["consentStatus", "openAdPrivacySettings"]);
  await exposed.amberstonePrivacy.openAdPrivacySettings();
  await exposed.amberstonePrivacy.consentStatus();
  assert.deepEqual(invoked, [IPC_OPEN_AD_PRIVACY, IPC_CONSENT_STATUS]);
});

// --- the renderer Manage button --------------------------------------------

test("renderer Manage action: success is silent, missing or failing bridge shows a friendly line", async () => {
  assert.equal(await openAdPrivacy({ openAdPrivacySettings: async () => ({ ok: true }) }), "");
  assert.equal(await openAdPrivacy(undefined), AD_PRIVACY_MESSAGES.unavailable);
  assert.equal(
    await openAdPrivacy({ openAdPrivacySettings: async () => ({ ok: false, reason: "cmp-api-missing" }) }),
    AD_PRIVACY_MESSAGES.unavailable
  );
  assert.equal(
    await openAdPrivacy({ openAdPrivacySettings: async () => ({ ok: false, reason: "cmp-open-failed" }) }),
    AD_PRIVACY_MESSAGES.failed
  );
  assert.equal(
    await openAdPrivacy({
      openAdPrivacySettings: async () => {
        throw new Error("raw ipc error");
      },
    }),
    AD_PRIVACY_MESSAGES.failed
  );
});

test("the About page carries a Manage ad privacy button for every user (no gate)", () => {
  const src = readFileSync(new URL("../renderer/app.js", import.meta.url), "utf8");
  const about = src.slice(src.indexOf("function renderAbout()"), src.indexOf("// Shell"));
  assert.match(about, /data-action="manage-ad-privacy"/);
  assert.match(about, />Manage ad privacy<\/button>/);
  assert.equal(/\bhidden\b/.test(about), false, "the button area must not start hidden");
  assert.equal(/isCMPRequired|consentStatus/.test(about), false, "the button is not gated");
  assert.equal(src.includes('data-action="consent"'), false, "the old note toggle is gone");
});

// --- s144 true-audit (S144-T-2754..2756) -----------------------------------

test("S144-T-2754: a non-boolean CMP answer is an error, never consent (no fail-open)", async () => {
  // isCMPRequired / shouldShowCMPFirstLayer are documented Promise<boolean>.
  // Anything else used to read as "not required" / "already answered" and
  // allowed ads with no first layer.
  const odd = [undefined, null, "true", "false", 1, 0, {}, { required: true }];
  for (const v of odd) {
    for (const o of [{ required: v, show: true }, { required: true, show: v }]) {
      const api = fakeApi(o);
      const logger = recLogger();
      const res = await runLaunchConsentCheck(api, { logger });
      assert.equal(res.status, CONSENT_STATUS.ERROR, JSON.stringify(o));
      assert.equal(res.adsAllowed, false, JSON.stringify(o));
      assert.equal(api.calls.includes("openCMPFirstLayerWindow"), false);
      assert.equal(logger.lines.length, 1);
      assert.match(logger.lines[0], /^warn: CMP launch check failed/);
    }
  }
  // The real booleans still take their documented branches.
  assert.equal((await runLaunchConsentCheck(fakeApi({ required: false }))).status, CONSENT_STATUS.NOT_REQUIRED);
  assert.equal(
    (await runLaunchConsentCheck(fakeApi({ required: true, show: false }))).status,
    CONSENT_STATUS.ALREADY_ANSWERED,
  );
});

test("S144-T-2755: the check and Manage never throw on an unprintable error, a throwing logger or null opts", async () => {
  const unprintable = Object.create(null); // String(x) throws TypeError
  const throwing = {
    info() {
      throw new Error("log sink down");
    },
    warn() {
      throw new Error("log sink down");
    },
    error() {
      throw new Error("log sink down");
    },
  };
  const api = fakeApi({ required: unprintable });
  api.isCMPRequired = () => Promise.reject(unprintable);
  const res = await runLaunchConsentCheck(api, { logger: recLogger() });
  assert.equal(res.status, CONSENT_STATUS.ERROR);
  assert.equal(res.adsAllowed, false);

  const res2 = await runLaunchConsentCheck(fakeApi({ required: new Error("x") }), { logger: throwing });
  assert.equal(res2.status, CONSENT_STATUS.ERROR);
  const res3 = await runLaunchConsentCheck(fakeApi({ required: false }), null);
  assert.equal(res3.status, CONSENT_STATUS.NOT_REQUIRED);

  const gate = createConsentGate({ api: null, logger: throwing });
  assert.equal((await gate.resolved).status, CONSENT_STATUS.API_MISSING);
  assert.deepEqual(await gate.openManage(), { ok: false, reason: "cmp-api-missing" });
  const api2 = fakeApi({});
  api2.openAdPrivacySettingsWindow = () => Promise.reject(unprintable);
  const gate2 = createConsentGate({ api: api2, logger: throwing });
  assert.deepEqual(await gate2.openManage(), { ok: false, reason: "cmp-open-failed" });
  assert.equal((await createConsentGate(null).resolved).status, CONSENT_STATUS.API_MISSING);
});

test("S144-T-2756: IPC trust fails closed on a missing event and on a destroyed window", async () => {
  const api = fakeApi({ required: true, show: false });
  const destroyed = {
    isDestroyed: () => true,
    get webContents() {
      throw new TypeError("Object has been destroyed");
    },
  };
  const gate = createConsentGate({ api, getParent: () => destroyed, logger: recLogger() });
  const ipcMain = fakeIpcMain();
  wireConsentIpc({ ipcMain, gate, window: destroyed, logger: recLogger() });
  assert.deepEqual(await ipcMain.handlers[IPC_OPEN_AD_PRIVACY]({ sender: {} }), {
    ok: false,
    reason: "untrusted-sender",
  });
  assert.deepEqual(await ipcMain.handlers[IPC_CONSENT_STATUS]({ sender: {} }), {
    adsAllowed: false,
    status: "untrusted-sender",
  });

  // A window whose webContents read throws (no isDestroyed to ask first),
  // and a destroyed window whose stale webContents still matches the sender:
  // both are dropped, each on its own guard.
  const throwingWin = {
    get webContents() {
      throw new TypeError("Object has been destroyed");
    },
  };
  const staleContents = { id: 7 };
  const staleWin = { webContents: staleContents, isDestroyed: () => true };
  for (const [w, sender] of [[throwingWin, {}], [staleWin, staleContents]]) {
    const ipcW = fakeIpcMain();
    wireConsentIpc({ ipcMain: ipcW, gate: createConsentGate({ api: fakeApi({ required: false }) }), window: w });
    assert.deepEqual(await ipcW.handlers[IPC_OPEN_AD_PRIVACY]({ sender }), { ok: false, reason: "untrusted-sender" });
    assert.deepEqual(await ipcW.handlers[IPC_CONSENT_STATUS]({ sender }), {
      adsAllowed: false,
      status: "untrusted-sender",
    });
  }

  const win = { webContents: { id: 1 }, isDestroyed: () => false };
  const ipc2 = fakeIpcMain();
  wireConsentIpc({ ipcMain: ipc2, gate: createConsentGate({ api: fakeApi({ required: false }) }), window: win });
  for (const ev of [undefined, null]) {
    assert.deepEqual(await ipc2.handlers[IPC_OPEN_AD_PRIVACY](ev), { ok: false, reason: "untrusted-sender" });
    assert.deepEqual(await ipc2.handlers[IPC_CONSENT_STATUS](ev), {
      adsAllowed: false,
      status: "untrusted-sender",
    });
  }
  // The window's own sender is still answered.
  assert.deepEqual(await ipc2.handlers[IPC_CONSENT_STATUS]({ sender: win.webContents }), {
    adsAllowed: true,
    status: CONSENT_STATUS.NOT_REQUIRED,
  });
});
