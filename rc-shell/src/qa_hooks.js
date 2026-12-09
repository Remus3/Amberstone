// rc-shell/src/qa_hooks.js
//
// REL-8 (ADR-021 D8, s185 C46): the two headless control hooks the release-QA
// workflow (.github/workflows/release-qa.yml) drives the installed app with,
// so CI never has to click. Pure: no electron, no fs of its own (main.js
// passes fs in), so node tests load it directly.
//
//   --quit                    Sent to the RUNNING app through the
//                             single-instance second-instance handler, it runs
//                             the tray's Quit (quitApp: the watcher ends,
//                             before-quit stops the service host, whose job
//                             takes every service). A --quit launch with no
//                             app running exits at once and starts nothing.
//   --qa-ready-file=<path>    Writes one small JSON (timings, pid, version;
//                             nothing secret) once BOTH the first window has
//                             loaded and the services answered /api/health.
//                             The path must be absolute and end in .json; any
//                             other value is refused and nothing is written.
//                             The space-separated spelling also parses, but a
//                             second launch's argv can be reordered by
//                             Chromium, so the workflow uses the = form.
//
// Both are inert unless passed, and neither appears in a menu or the tray.

"use strict";

const path = require("path");

const QUIT_FLAG = "--quit";
const READY_FLAG = "--qa-ready-file";
const READY_SCHEMA = 1;
const REQUIRED_MARKS = Object.freeze(["window", "services"]);

function checkReadyPath(value) {
  const v = typeof value === "string" ? value : "";
  if (!v) {
    return "empty path";
  }
  if (v.startsWith("--")) {
    return "missing path";
  }
  if (v.includes("\u0000")) {
    return "NUL in path";
  }
  if (!(path.isAbsolute(v) || path.win32.isAbsolute(v))) {
    return "path not absolute";
  }
  if (!v.toLowerCase().endsWith(".json")) {
    return "path not .json";
  }
  return null;
}

// argv -> { quit, readyFile, refused }. refused is a short reason when the
// ready flag was passed with an unusable value (readyFile then stays null).
function parseQaArgs(argv) {
  const list = Array.isArray(argv) ? argv.map((a) => String(a)) : [];
  let quit = false;
  let readyFile = null;
  let refused = null;
  for (let i = 0; i < list.length; i++) {
    const a = list[i];
    if (a === QUIT_FLAG) {
      quit = true;
      continue;
    }
    let value = null;
    if (a === READY_FLAG) {
      value = i + 1 < list.length ? list[i + 1] : "";
      if (!value.startsWith("--")) {
        i += 1;
      }
    } else if (a.startsWith(READY_FLAG + "=")) {
      value = a.slice(READY_FLAG.length + 1);
    } else {
      continue;
    }
    const why = checkReadyPath(value);
    if (why) {
      readyFile = null;
      refused = why;
    } else {
      readyFile = value;
      refused = null;
    }
  }
  return { quit, readyFile, refused };
}

function round3(n) {
  return Math.round(Number(n) * 1000) / 1000;
}

// The JSON the ready file holds. marks = { window, services } seconds of
// process uptime; info = { pid, version, hidden, host, mode }.
function readyPayload(marks, info, nowMs) {
  const i = info && typeof info === "object" ? info : {};
  return {
    schema: READY_SCHEMA,
    pid: typeof i.pid === "number" ? i.pid : null,
    version: typeof i.version === "string" ? i.version : null,
    hidden: i.hidden === true,
    host: i.host === true,
    mode: typeof i.mode === "string" ? i.mode : null,
    window_s: marks.window,
    services_s: marks.services,
    ready_s: Math.max(marks.window, marks.services),
    written_at: new Date(nowMs).toISOString(),
  };
}

// deps: { file, uptime() -> s, now() -> ms, write(file, payload), info() }.
// mark(name) records the FIRST time of each mark; once every REQUIRED_MARKS
// entry is in, it writes once and returns true. No file = never writes.
function createReadyReporter(deps) {
  const d = deps || {};
  const marks = {};
  let written = false;
  return {
    mark(name) {
      if (!d.file || written) {
        return false;
      }
      if (!Object.prototype.hasOwnProperty.call(marks, name)) {
        marks[name] = round3(d.uptime());
      }
      if (!REQUIRED_MARKS.every((k) => Object.prototype.hasOwnProperty.call(marks, k))) {
        return false;
      }
      written = true;
      d.write(d.file, readyPayload(marks, d.info ? d.info() : {}, d.now()));
      return true;
    },
    written() {
      return written;
    },
  };
}

// Atomic: the reader (the workflow) polls for the file, so it must never see
// a half-written one.
function writeReadyFile(fsMod, file, payload) {
  const tmp = file + ".tmp";
  fsMod.writeFileSync(tmp, JSON.stringify(payload) + "\n", "ascii");
  fsMod.renameSync(tmp, file);
}

module.exports = {
  QUIT_FLAG,
  READY_FLAG,
  READY_SCHEMA,
  REQUIRED_MARKS,
  parseQaArgs,
  readyPayload,
  createReadyReporter,
  writeReadyFile,
};
