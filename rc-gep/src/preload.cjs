// rc-gep/src/preload.cjs
//
// Preload for the Amberstone desktop window. The window runs with
// contextIsolation, sandbox and no node integration (src/window.js), so a
// sandboxed preload must be CommonJS and may only reach contextBridge and
// ipcRenderer. It exposes exactly two calls to the page, nothing else:
//   window.amberstonePrivacy.openAdPrivacySettings()
//     -> Promise<{ ok, reason? }>  (main opens the Overwolf ad-privacy window)
//   window.amberstonePrivacy.consentStatus()
//     -> Promise<{ adsAllowed, status }>  (resolves after the launch CMP check)
// The channel strings repeat IPC_OPEN_AD_PRIVACY / IPC_CONSENT_STATUS from
// src/consent.js; test/consent.test.mjs pins that they match.
//
// ASCII only.

"use strict";

const { contextBridge, ipcRenderer } = require("electron");

const IPC_OPEN_AD_PRIVACY = "amberstone:open-ad-privacy-settings";
const IPC_CONSENT_STATUS = "amberstone:consent-status";

contextBridge.exposeInMainWorld("amberstonePrivacy", {
  openAdPrivacySettings: () => ipcRenderer.invoke(IPC_OPEN_AD_PRIVACY),
  consentStatus: () => ipcRenderer.invoke(IPC_CONSENT_STATUS),
});
