// rc-gep/src/data_dir.js
//
// The one place rc-gep decides where it may write (s185 C42, REL-6).
//
// In a packaged build the app code lives in a read-only <resources>/app.asar,
// so every runtime write (the forward spool, League reviews, anything later)
// goes under the app's userData directory. The main process resolves it with
// app.getPath("userData") and passes it in; modules take it as an injected
// dir so node --test can hand them a temp dir.
//
// assertDataDir refuses an empty dir and any dir inside the source tree, the
// install / resources dir or the executable's dir. This module reads its own
// location only to know what to refuse; it never writes.
//
// ASCII only. No em/en dashes, no smart quotes.

"use strict";

import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";

// Electron names the userData folder after package.json productName. Pinned
// equal to it by test/data_dir.test.mjs.
export const APP_NAME = "Amberstone";

// rc-gep/ in a checkout, <resources>/app(.asar) in an installed build. Its
// parent is the repo root in a checkout and the resources dir in a build.
const APP_ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");

export function forbiddenRoots() {
  return [path.resolve(APP_ROOT, ".."), path.dirname(process.execPath)];
}

function isInside(child, parent) {
  const norm = (p) => (process.platform === "win32" ? path.resolve(p).toLowerCase() : path.resolve(p));
  const rel = path.relative(norm(parent), norm(child));
  return rel === "" || (!rel.startsWith("..") && !path.isAbsolute(rel));
}

// Returns the resolved dir, or throws. `what` names the caller in the error.
export function assertDataDir(dir, what = "data") {
  const s = typeof dir === "string" ? dir.trim() : "";
  if (!s) throw new Error("rc-gep: " + what + " needs the app userData directory");
  if (forbiddenRoots().some((root) => isInside(s, root))) {
    throw new Error("rc-gep: " + what + " must live in userData, not the install or source directory");
  }
  return path.resolve(s);
}

// Electron's default userData for this app, for the plain-node --replay drain
// that runs without an app object. RC_GEP_USER_DATA overrides it.
export function defaultUserDataDir(opts = {}) {
  const env = opts.env || process.env;
  const platform = opts.platform || process.platform;
  const home = opts.homedir || os.homedir();
  if (env.RC_GEP_USER_DATA && env.RC_GEP_USER_DATA.trim()) return env.RC_GEP_USER_DATA.trim();
  let appData;
  if (platform === "win32") {
    appData = env.APPDATA || path.join(home, "AppData", "Roaming");
  } else if (platform === "darwin") {
    appData = path.join(home, "Library", "Application Support");
  } else {
    appData = env.XDG_CONFIG_HOME || path.join(home, ".config");
  }
  return path.join(appData, APP_NAME);
}
