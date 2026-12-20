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
// Containment is judged twice and either hit refuses (S144-T-2771..2772):
//   - lexically, on path.resolve, where a child NAMED "..x" is inside its
//     parent (only ".." itself or a "../" lead is a walk out);
//   - on the real path of the deepest existing ancestor (realpath.native, so
//     a junction / symlink or an 8.3 short name pointing into a forbidden
//     root is followed). A missing path keeps its lexical tail; an unreadable
//     ancestor falls back to the lexical answer, never to "accept".
//
// ASCII only. No em/en dashes, no smart quotes.

"use strict";

import fs from "node:fs";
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
  if (rel === "") return true;
  if (path.isAbsolute(rel)) return false;
  // "..spool" is a child; only ".." itself or a "../" lead walks out.
  return rel !== ".." && !rel.startsWith(".." + path.sep);
}

// The real path of `p`: realpath.native of its deepest existing ancestor with
// the missing tail re-joined. Returns null when an ancestor exists but cannot
// be read (the caller then keeps the lexical verdict only).
function realPathOf(p) {
  let head = path.resolve(p);
  const tail = [];
  for (;;) {
    try {
      return path.join(fs.realpathSync.native(head), ...tail);
    } catch (err) {
      if (!err || (err.code !== "ENOENT" && err.code !== "ENOTDIR")) return null;
    }
    const parent = path.dirname(head);
    if (parent === head) return null;
    tail.unshift(path.basename(head));
    head = parent;
  }
}

function insideAny(candidate, roots) {
  return roots.some((root) => isInside(candidate, root));
}

// Returns the resolved dir, or throws. `what` names the caller in the error.
export function assertDataDir(dir, what = "data") {
  const s = typeof dir === "string" ? dir.trim() : "";
  if (!s) throw new Error("rc-gep: " + what + " needs the app userData directory");
  const roots = forbiddenRoots();
  let refused = insideAny(s, roots);
  if (!refused) {
    const real = realPathOf(s);
    if (real) {
      const realRoots = roots.map((r) => realPathOf(r) || path.resolve(r));
      refused = insideAny(real, realRoots) || insideAny(real, roots);
    }
  }
  if (refused) {
    throw new Error("rc-gep: " + what + " must live in userData, not the install or source directory");
  }
  return path.resolve(s);
}

// Electron's default userData for this app, for the plain-node --replay drain
// that runs without an app object. RC_GEP_USER_DATA overrides it.
// A null opts is the defaults; a blank or non-string env value is unset
// (S144-T-2773), so it never becomes a whitespace-relative path.
export function defaultUserDataDir(opts = {}) {
  const o = opts && typeof opts === "object" ? opts : {};
  const env = o.env && typeof o.env === "object" ? o.env : process.env;
  const platform = o.platform || process.platform;
  const home = o.homedir || os.homedir();
  const val = (k) => (typeof env[k] === "string" ? env[k].trim() : "");
  if (val("RC_GEP_USER_DATA")) return val("RC_GEP_USER_DATA");
  let appData;
  if (platform === "win32") {
    appData = val("APPDATA") || path.join(home, "AppData", "Roaming");
  } else if (platform === "darwin") {
    appData = path.join(home, "Library", "Application Support");
  } else {
    appData = val("XDG_CONFIG_HOME") || path.join(home, ".config");
  }
  return path.join(appData, APP_NAME);
}
