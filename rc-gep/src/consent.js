// rc-gep/src/consent.js
//
// Overwolf CMP (consent management platform) wiring for the Amberstone desktop
// window. docs/AMBERSTONE_PUBLIC_APP.md section 2c, gap items (a) and (b):
//   (a) the CMP first layer is shown before the first ad: the built-in check
//       runs on EVERY launch and ad units initialise only after it resolves;
//   (b) a Manage button in the app's privacy settings opens the ad-privacy
//       settings window (visible to every user, not gated on isCMPRequired).
//
// API (app.overwolf, @overwolf/ow-electron 44.11.3 or later; every call is a
// Promise), per https://dev.overwolf.com/ow-electron/reference/ads/consent-management-platform
//   isCMPRequired()                     -> Promise<boolean>
//   shouldShowCMPFirstLayer()           -> Promise<boolean>
//   openCMPFirstLayerWindow(options)    -> Promise (resolves when the user
//                                          answers, or the parent closes)
//   openAdPrivacySettingsWindow(options)-> Promise (the second layer)
//   rejectAllConsent()                  -> Promise (not used here)
//   openCMPWindow()                     -> DEPRECATED, never called here
//
// Testability: the API object is INJECTED, so node --test drives every branch
// with a fake and no ow-electron install. Nothing is persisted: there is no
// "already shown" flag on disk or in memory across launches (the docs forbid
// one), so a new process always runs the check again.
//
// Failure policy: the gate NEVER throws. A missing API (plain Electron dev
// mode) or a thrown / rejected call resolves the gate as "no ads" for this
// launch, logged once, so an ad can never load ahead of the first layer.
//
// ASCII only. No em/en dashes, no smart quotes.

"use strict";

// IPC channels shared with src/preload.cjs (CommonJS, so it repeats these two
// literals; test/consent.test.mjs pins that they match).
export const IPC_OPEN_AD_PRIVACY = "amberstone:open-ad-privacy-settings";
export const IPC_CONSENT_STATUS = "amberstone:consent-status";

export const CONSENT_STATUS = Object.freeze({
  API_MISSING: "api-missing",
  NOT_REQUIRED: "not-required",
  ALREADY_ANSWERED: "already-answered",
  FIRST_LAYER_SHOWN: "first-layer-shown",
  ERROR: "error",
});

const APP_NAME = "Amberstone";

const silentLogger = { info: () => {}, warn: () => {}, error: () => {} };

function errMessage(err) {
  return (err && err.message) || String(err);
}

// True only when every call the launch check needs is present.
export function hasLaunchCheckApi(api) {
  return (
    !!api &&
    typeof api.isCMPRequired === "function" &&
    typeof api.shouldShowCMPFirstLayer === "function" &&
    typeof api.openCMPFirstLayerWindow === "function"
  );
}

// A usable parent window, or undefined (a destroyed window is dropped).
function usableParent(getParent) {
  const win = typeof getParent === "function" ? getParent() : null;
  if (!win) return undefined;
  if (typeof win.isDestroyed === "function" && win.isDestroyed()) return undefined;
  return win;
}

// The launch check, in the documented order. Returns a plain result object;
// never throws. adsAllowed is true only when the CMP is not required, the user
// already answered, or the first layer was shown and resolved.
export async function runLaunchConsentCheck(api, opts = {}) {
  const logger = opts.logger || silentLogger;
  if (!hasLaunchCheckApi(api)) {
    return { status: CONSENT_STATUS.API_MISSING, adsAllowed: false, required: null, firstLayerShown: false };
  }
  try {
    const required = (await api.isCMPRequired()) === true;
    if (!required) {
      return { status: CONSENT_STATUS.NOT_REQUIRED, adsAllowed: true, required: false, firstLayerShown: false };
    }
    const show = (await api.shouldShowCMPFirstLayer()) === true;
    if (!show) {
      return { status: CONSENT_STATUS.ALREADY_ANSWERED, adsAllowed: true, required: true, firstLayerShown: false };
    }
    const options = { appName: APP_NAME };
    const parent = usableParent(opts.getParent);
    if (parent) options.parent = parent;
    await api.openCMPFirstLayerWindow(options);
    return { status: CONSENT_STATUS.FIRST_LAYER_SHOWN, adsAllowed: true, required: true, firstLayerShown: true };
  } catch (err) {
    logger.warn("CMP launch check failed; ads stay off this launch: " + errMessage(err));
    return { status: CONSENT_STATUS.ERROR, adsAllowed: false, required: null, firstLayerShown: false };
  }
}

// One gate per launch. deps: { api, logger?, getParent? }.
//   start()                     runs the launch check once for THIS gate.
//   resolved                    Promise of the check result (starts it).
//   isResolved()                true once the check has settled.
//   ensureConsentBeforeAds(fn)  the ONLY way to initialise ads: awaits the
//                               gate, then calls fn() only if adsAllowed.
//   openManage()                opens the ad-privacy settings window.
export function createConsentGate(deps = {}) {
  const api = deps.api || null;
  const logger = deps.logger || silentLogger;
  const getParent = deps.getParent;
  let promise = null;
  let settled = null;
  let missingLogged = false;

  const logMissingOnce = () => {
    if (missingLogged) return;
    missingLogged = true;
    logger.info("Overwolf CMP API not present (plain Electron dev mode?): no ads this launch");
  };

  const start = () => {
    if (promise) return promise;
    promise = runLaunchConsentCheck(api, { logger, getParent }).then((result) => {
      if (result.status === CONSENT_STATUS.API_MISSING) logMissingOnce();
      settled = result;
      return result;
    });
    return promise;
  };

  const ensureConsentBeforeAds = async (initAds) => {
    const result = await start();
    if (!result.adsAllowed) return { initialised: false, consent: result };
    if (typeof initAds !== "function") return { initialised: false, consent: result };
    const value = await initAds(result);
    return { initialised: true, consent: result, value };
  };

  const openManage = async () => {
    if (!api || typeof api.openAdPrivacySettingsWindow !== "function") {
      logMissingOnce();
      return { ok: false, reason: "cmp-api-missing" };
    }
    try {
      const options = { modal: true };
      const parent = usableParent(getParent);
      if (parent) options.parent = parent;
      await api.openAdPrivacySettingsWindow(options);
      return { ok: true };
    } catch (err) {
      logger.warn("openAdPrivacySettingsWindow failed: " + errMessage(err));
      return { ok: false, reason: "cmp-open-failed" };
    }
  };

  return {
    start,
    get resolved() {
      return start();
    },
    isResolved: () => settled !== null,
    ensureConsentBeforeAds,
    openManage,
  };
}

// Named hook for any future ad init: callers MUST go through this (or the
// gate method of the same name). Returns { initialised, consent, value? }.
export function ensureConsentBeforeAds(gate, initAds) {
  return gate.ensureConsentBeforeAds(initAds);
}

// Main-process IPC for the renderer's privacy setting. Only the desktop
// window's own webContents is answered. deps: { ipcMain, gate, window?, logger? }.
export function wireConsentIpc(deps) {
  const ipcMain = deps.ipcMain;
  const gate = deps.gate;
  const win = deps.window || null;
  const logger = deps.logger || silentLogger;
  const trusted = (event) => !win || !event || event.sender === win.webContents;

  const onOpenAdPrivacy = async (event) => {
    if (!trusted(event)) {
      logger.warn("ad-privacy request from an unknown sender was dropped");
      return { ok: false, reason: "untrusted-sender" };
    }
    return gate.openManage();
  };
  const onConsentStatus = async (event) => {
    if (!trusted(event)) return { adsAllowed: false, status: "untrusted-sender" };
    const result = await gate.resolved;
    return { adsAllowed: result.adsAllowed, status: result.status };
  };

  ipcMain.handle(IPC_OPEN_AD_PRIVACY, onOpenAdPrivacy);
  ipcMain.handle(IPC_CONSENT_STATUS, onConsentStatus);
  return { onOpenAdPrivacy, onConsentStatus };
}
