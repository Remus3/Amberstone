// rc-shell/src/quiet_exec.js
//
// RM-2181 (s186): run a short console tool (tasklist) and collect its stdout
// with NO console host. child_process.execFile with windowsHide sets
// CREATE_NO_WINDOW, which hides the window but still gives the child a
// conhost.exe; the DORMANT Riot Client watcher lists processes every 5 s, so
// that was a tasklist.exe + conhost.exe pair every 5 s (C55 DORMANT run, s185).
// Measured s186 on this PC with tasklist /FO CSV /NH: execFile + windowsHide ->
// a conhost.exe child, about 12 KB of output; spawn with detached: true
// (libuv: DETACHED_PROCESS, so no console at all) + stdout piped -> no
// conhost.exe child, the same output. tasklist writes to the pipe it is given,
// so it needs no console; a tool that does need one (powershell.exe exits at
// once, rc 0, under DETACHED_PROCESS) must not be run through here.
//
// The spawn is injected (main.js passes child_process.spawn), so this module
// requires nothing and is tested with a fake. Same contract as execFile's
// callback: cb(err, stdout) exactly once; a non-zero exit, a spawn error, a
// timeout or an over-cap output is an error and the stdout is null. The only
// process it ever ends is the child it started itself (timeout / over-cap).

"use strict";

const DEFAULT_TIMEOUT_MS = 15000;
const DEFAULT_MAX_BUFFER = 4 * 1024 * 1024;

function isObj(v) {
  return !!v && typeof v === "object" && !Array.isArray(v);
}

function codedError(message, code) {
  const e = new Error(message);
  e.code = code;
  return e;
}

// spawnFn(file, args, options) -> ChildProcess-like {stdout, on, kill}.
// opts: timeout (ms), maxBuffer (chars), setTimer / clearTimer (tests).
function execNoConsole(spawnFn, file, args, opts, cb) {
  const o = isObj(opts) ? opts : {};
  const timeoutMs = Number.isInteger(o.timeout) && o.timeout > 0 ? o.timeout : DEFAULT_TIMEOUT_MS;
  const maxBuffer = Number.isInteger(o.maxBuffer) && o.maxBuffer > 0 ? o.maxBuffer : DEFAULT_MAX_BUFFER;
  const setTimer = typeof o.setTimer === "function" ? o.setTimer : setTimeout;
  const clearTimer = typeof o.clearTimer === "function" ? o.clearTimer : clearTimeout;
  let settled = false;
  let timer = null;
  let child = null;
  let failure = null;
  let out = "";

  function finish(err, stdout) {
    if (settled) {
      return;
    }
    settled = true;
    if (timer !== null) {
      clearTimer(timer);
      timer = null;
    }
    cb(err, err ? null : stdout);
  }

  function endChild(err) {
    if (failure === null) {
      failure = err;
    }
    try {
      child.kill();
    } catch (_e) {
      // already gone
    }
    finish(failure, null);
  }

  try {
    child = spawnFn(file, Array.isArray(args) ? args : [], {
      detached: true, // DETACHED_PROCESS: no console, so no conhost.exe
      windowsHide: true,
      stdio: ["ignore", "pipe", "ignore"],
    });
  } catch (e) {
    finish(e, null);
    return;
  }
  timer = setTimer(() => {
    timer = null;
    endChild(codedError(file + " timed out", "ETIMEDOUT"));
  }, timeoutMs);
  if (child.stdout) {
    if (typeof child.stdout.setEncoding === "function") {
      child.stdout.setEncoding("utf8");
    }
    child.stdout.on("data", (chunk) => {
      if (settled) {
        return;
      }
      out += String(chunk);
      if (out.length > maxBuffer) {
        endChild(codedError(file + " stdout over maxBuffer", "ERR_CHILD_PROCESS_STDIO_MAXBUFFER"));
      }
    });
  }
  child.on("error", (e) => {
    finish(e, null);
  });
  child.on("close", (code) => {
    if (code === 0) {
      finish(null, out);
    } else {
      finish(codedError(file + " exited " + code, "EXIT"), null);
    }
  });
}

module.exports = {
  DEFAULT_TIMEOUT_MS,
  DEFAULT_MAX_BUFFER,
  execNoConsole,
};
