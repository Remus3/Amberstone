// rc-gep/src/window.js
//
// The Amberstone DESKTOP window (RM-2154 look-and-feel prototype). This is the
// one surface that may carry Overwolf Ads (docs/AMBERSTONE_PUBLIC_APP.md
// section 2: ads in the desktop window ONLY, never in game). The renderer is
// plain HTML/CSS/JS under rc-gep/renderer/ and runs on preview data until GEP
// and the Overwolf key land.
//
// Pure and injectable: createDesktopWindow takes the BrowserWindow class and a
// shell, so node --test drives it with fakes and no Electron install.
//
// ASCII only.

"use strict";

import { fileURLToPath } from "node:url";

export const RENDERER_INDEX = fileURLToPath(new URL("../renderer/index.html", import.meta.url));
// Sandboxed CommonJS preload: exposes only the ad-privacy bridge (consent.js).
export const PRELOAD_PATH = fileURLToPath(new URL("./preload.cjs", import.meta.url));

// 1920x1080 is the design baseline; 1280x720 is the smallest supported window.
export const WINDOW_SIZE = Object.freeze({
  width: 1920,
  height: 1080,
  minWidth: 1280,
  minHeight: 720,
});

// Only these origins may open, and only in the user's own browser.
export const EXTERNAL_ALLOW = Object.freeze(["https://amberstone.lol/"]);

export function isAllowedExternal(url) {
  return typeof url === "string" && EXTERNAL_ALLOW.some((prefix) => url.startsWith(prefix));
}

export function desktopWindowOptions() {
  return {
    width: WINDOW_SIZE.width,
    height: WINDOW_SIZE.height,
    minWidth: WINDOW_SIZE.minWidth,
    minHeight: WINDOW_SIZE.minHeight,
    title: "Amberstone",
    backgroundColor: "#16130e",
    show: false,
    autoHideMenuBar: true,
    webPreferences: {
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
      webSecurity: true,
      preload: PRELOAD_PATH,
    },
  };
}

// deps: { BrowserWindow, shell, indexPath?, logger? }. Returns the window.
export function createDesktopWindow(deps) {
  const BrowserWindow = deps.BrowserWindow;
  const shell = deps.shell;
  const indexPath = deps.indexPath || RENDERER_INDEX;
  const win = new BrowserWindow(desktopWindowOptions());
  const contents = win.webContents;

  // New windows never open inside the app; allow-listed links go to the
  // user's browser, everything else is dropped.
  contents.setWindowOpenHandler(({ url }) => {
    if (isAllowedExternal(url) && shell && typeof shell.openExternal === "function") {
      shell.openExternal(url);
    }
    return { action: "deny" };
  });

  // The window never navigates away from its own renderer (hash routes are
  // in-page and do not fire will-navigate).
  contents.on("will-navigate", (event, url) => {
    event.preventDefault();
    if (isAllowedExternal(url) && shell && typeof shell.openExternal === "function") {
      shell.openExternal(url);
    }
  });

  win.once("ready-to-show", () => win.show());
  win.loadFile(indexPath);
  return win;
}
