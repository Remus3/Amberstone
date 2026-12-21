// rc-gep/src/forward.js
//
// Forwards scrubbed GEP events to RC over LOOPBACK only
// (http://127.0.0.1:8888/api/tft/gep) and spools to a local jsonl file when RC
// is down, for later --replay.
//
// Design rules:
//   - LOOPBACK ONLY. The default endpoint is 127.0.0.1; a caller may override
//     host/port, but the endpoint must be an http:// or https:// URL on a
//     loopback host with no credentials, or the constructor throws. https is
//     for RC's dev dashboard, whose certificate is self-made: it is not
//     verified, which is safe only because the host is this machine.
//     main.js passes env RC_GEP_ENDPOINT.
//   - The X-RC-Token header comes from env RC_GEP_TOKEN, else RC's token
//     source file, else a token file the caller names (main.js passes
//     RC_GEP_TOKEN_FILE; the gitignored rc-gep/.rc-token is the usual one).
//     Only a value an HTTP header can carry (printable ASCII, no spaces, at
//     most 4096 chars) is a token; anything else is skipped. The token value
//     is NEVER logged.
//   - On a refused connection (RC down) or a non-2xx reply, the scrubbed event
//     is appended to the spool (serialised, size-capped) instead of being
//     lost. send() reports spooled:true only when that append really landed.
//   - The spool lives under the app's userData directory (s185 C42): the
//     caller injects dataDir (main.js passes app.getPath("userData")) and
//     data_dir.js refuses any dir inside the app bundle, which is a read-only
//     asar in a packaged build.
//   - Nothing here blocks the event loop: all I/O is async with a timeout and
//     bounded retry/backoff. send() and replay() never reject.
//
// This module assumes the event handed to send() is ALREADY scrubbed
// (scrub.js is the single choke point; main.js scrubs before calling send).
//
// First true-audit pass (S144-T-2763..2769): send() resolved nothing (an
// event JSON cannot encode, a throwing request) or hung (a reply cut off
// mid-body never ended, and its unhandled response 'error' could crash the
// process); a multi-line or non-ASCII token reached the header and made every
// send reject unspooled; junk numeric options and a non-http endpoint were
// taken; one event larger than the cap broke the cap; a failed spool write
// read as spooled; and replay's write-back erased any event spooled while it
// ran. Pinned by test/forward_true_audit.test.mjs.
//
// ASCII only. No em/en dashes, no smart quotes.

"use strict";

import http from "node:http";
import https from "node:https";
import fs from "node:fs";
import fsp from "node:fs/promises";
import path from "node:path";

import { assertDataDir } from "./data_dir.js";

export const DEFAULT_ENDPOINT = "http://127.0.0.1:8888/api/tft/gep";
export const DEFAULT_MAX_SPOOL_BYTES = 5 * 1024 * 1024; // 5 MiB cap.
const DEFAULT_TIMEOUT_MS = 2000;
const DEFAULT_RETRIES = 2; // attempts beyond the first before spooling.
const DEFAULT_BACKOFF_MS = 150;

// Upper bounds a caller-supplied option must sit under; anything outside
// (or not a finite number of the right kind) falls back to the default.
const MAX_TIMEOUT_MS = 10 * 60 * 1000;
const MAX_SPOOL_BYTES = 256 * 1024 * 1024;
const MAX_BACKOFF_MS = 60 * 1000;
const MAX_RETRIES = 10;

// A token must be a valid HTTP header value with no whitespace: printable
// ASCII 0x21-0x7e. Node's http.request throws synchronously on a CR / LF or a
// non-latin1 char, which used to make every send() reject before spooling.
const MAX_TOKEN_CHARS = 4096;
const TOKEN_RE = /^[\x21-\x7e]+$/;
const TOKEN_FIELDS = ["token", "vision_token", "rc_token", "command_token", "X-RC-Token"];

function sleep(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

function isLoopbackHost(host) {
  return (
    host === "127.0.0.1" ||
    host === "::1" ||
    host === "localhost" ||
    host === "[::1]"
  );
}

function isHeaderToken(value) {
  return typeof value === "string" && value.length <= MAX_TOKEN_CHARS && TOKEN_RE.test(value);
}

// A number option: a finite number in [min, max] (an integer when asked),
// else the default. A string, bool, null, NaN or Infinity is the default.
function numberOption(value, fallback, min, max, integer = false) {
  if (typeof value !== "number" || !Number.isFinite(value)) return fallback;
  if (value < min || value > max) return fallback;
  if (integer && !Number.isInteger(value)) return fallback;
  return value;
}

function errCode(err, fallback) {
  return err && typeof err.code === "string" && err.code ? err.code : fallback;
}

// ---------------------------------------------------------------------------
// Token resolution. Order:
//   1. env RC_GEP_TOKEN
//   2. the first readable path in rcTokenFiles (RC's vision/command token
//      source) that holds a usable token
//   3. tokenFile, if the caller names one (no default here; main.js passes
//      RC_GEP_TOKEN_FILE)
// A source whose value is not a header token (isHeaderToken) is skipped.
// Returns the token string, or null if none is found. NEVER logs the value.
// ---------------------------------------------------------------------------
function readTokenFromFile(file) {
  let raw;
  try {
    raw = fs.readFileSync(file, "utf8");
  } catch {
    return null;
  }
  const trimmed = raw.trim();
  if (!trimmed) return null;
  // RC's token source may be JSON carrying a named field, or a bare token.
  if (trimmed.startsWith("{")) {
    let obj;
    try {
      obj = JSON.parse(trimmed);
    } catch {
      obj = undefined; // not JSON: judged as a bare token below
    }
    if (obj !== undefined) {
      // A JSON object is never itself the token: only a named field is.
      if (obj && typeof obj === "object") {
        for (const k of TOKEN_FIELDS) {
          const v = typeof obj[k] === "string" ? obj[k].trim() : "";
          if (isHeaderToken(v)) return v;
        }
      }
      return null;
    }
  }
  return isHeaderToken(trimmed) ? trimmed : null;
}

export function loadToken(opts = {}) {
  const env = opts.env || process.env;
  const fromEnv = typeof env.RC_GEP_TOKEN === "string" ? env.RC_GEP_TOKEN.trim() : "";
  if (isHeaderToken(fromEnv)) return fromEnv;
  const rcTokenFiles = Array.isArray(opts.rcTokenFiles) ? opts.rcTokenFiles : [];
  for (const f of rcTokenFiles) {
    const t = readTokenFromFile(f);
    if (t) return t;
  }
  const tokenFile = opts.tokenFile;
  if (tokenFile) {
    const t = readTokenFromFile(tokenFile);
    if (t) return t;
  }
  return null;
}

let tmpCounter = 0;

export class Forwarder {
  constructor(opts = {}) {
    this.endpoint = opts.endpoint || DEFAULT_ENDPOINT;
    const u = new URL(this.endpoint);
    if (u.protocol !== "http:" && u.protocol !== "https:") {
      throw new Error("rc-gep: forward endpoint must be http:// or https://, got " + u.protocol);
    }
    if (u.username || u.password) {
      throw new Error("rc-gep: forward endpoint must not carry credentials");
    }
    if (!isLoopbackHost(u.hostname)) {
      throw new Error("rc-gep: forward endpoint must be loopback, got " + u.hostname);
    }
    this.url = u;
    this._tls = u.protocol === "https:";
    const token = opts.token;
    if (token === undefined || token === null || token === "") {
      this.token = null;
    } else if (isHeaderToken(token)) {
      this.token = token;
    } else {
      // The message never echoes the value.
      throw new TypeError("rc-gep: forward token must be printable ASCII with no spaces");
    }
    // opts.spoolPath (tests, explicit callers) or <dataDir>/spool/events.jsonl.
    // Either way the directory must be outside the app bundle.
    if (opts.spoolPath) {
      assertDataDir(path.dirname(opts.spoolPath), "forward spool");
      this.spoolPath = path.resolve(opts.spoolPath);
    } else {
      this.spoolPath = spoolPathFor(opts.dataDir);
    }
    this.maxSpoolBytes = numberOption(opts.maxSpoolBytes, DEFAULT_MAX_SPOOL_BYTES, 1, MAX_SPOOL_BYTES, true);
    this.timeoutMs = numberOption(opts.timeoutMs, DEFAULT_TIMEOUT_MS, 1, MAX_TIMEOUT_MS);
    this.retries = numberOption(opts.retries, DEFAULT_RETRIES, 0, MAX_RETRIES, true);
    this.backoffMs = numberOption(opts.backoffMs, DEFAULT_BACKOFF_MS, 0, MAX_BACKOFF_MS);
    // Injectable for tests; defaults to the endpoint's own node client.
    this._request = opts.request || (this._tls ? https.request : http.request);
    this._sleep = opts.sleep || sleep;
    // Every spool read-modify-write (append, trim, replay write-back) runs
    // through this one chain, so no two interleave (Windows O_APPEND is not
    // atomic; a single serialised writer sidesteps that entirely). The chain
    // itself never rejects, so one failed write cannot poison the next.
    this._spoolChain = Promise.resolve();
  }

  _serial(fn) {
    const p = this._spoolChain.then(fn);
    this._spoolChain = p.then(
      () => undefined,
      () => undefined,
    );
    return p;
  }

  _headers(body) {
    const h = {
      "Content-Type": "application/json",
      "Content-Length": Buffer.byteLength(body),
    };
    if (this.token) h["X-RC-Token"] = this.token;
    return h;
  }

  // One POST of the JSON text body. Resolves {ok, status} on a reply, or
  // {ok:false, err} on a transport error / timeout. Never rejects. A reply
  // whose body is cut off (socket reset after the status line) is settled by
  // its status: RC sends the status after handling the event.
  _post(body) {
    return new Promise((resolve) => {
      let settled = false;
      const done = (res) => {
        if (settled) return;
        settled = true;
        resolve(res);
      };
      try {
        const req = this._request(
          {
            hostname: this.url.hostname,
            port: this.url.port || (this._tls ? 443 : 80),
            // Loopback only (checked above): RC's dev certificate is self-made.
            ...(this._tls ? { rejectUnauthorized: false } : {}),
            path: this.url.pathname + this.url.search,
            method: "POST",
            headers: this._headers(body),
          },
          (resp) => {
            const status = resp.statusCode || 0;
            const byStatus = () => done({ ok: status >= 200 && status < 300, status });
            // Drain the response so the socket can be reused / freed.
            resp.on("data", () => {});
            resp.on("end", byStatus);
            resp.on("error", byStatus);
            resp.on("close", byStatus);
          },
        );
        req.on("error", (err) => done({ ok: false, err: errCode(err, "ERR") }));
        req.setTimeout(this.timeoutMs, () => {
          done({ ok: false, err: "ETIMEDOUT" });
          req.destroy(new Error("timeout"));
        });
        req.write(body);
        req.end();
      } catch {
        done({ ok: false, err: "ERR_REQUEST" });
      }
    });
  }

  // send(event): try to POST with bounded retry/backoff; spool on failure.
  // Returns {ok, spooled, reason}. Never rejects.
  async send(event) {
    let body;
    try {
      body = JSON.stringify(event);
    } catch {
      body = undefined; // a cycle or a BigInt
    }
    if (typeof body !== "string") {
      // undefined, a function or a symbol stringify to undefined.
      return { ok: false, spooled: false, reason: "unserialisable" };
    }
    let last = { ok: false, err: "ERR" };
    for (let attempt = 0; attempt <= this.retries; attempt++) {
      if (attempt > 0) await this._sleep(this.backoffMs * attempt);
      last = await this._post(body);
      if (last.ok) return { ok: true, spooled: false };
    }
    const reason = last.err || "status " + last.status;
    // JSON.stringify escapes every newline, so body is exactly one line.
    const line = body + "\n";
    if (Buffer.byteLength(line) > this.maxSpoolBytes) {
      return { ok: false, spooled: false, reason: reason + "; too large to spool" };
    }
    const spoolErr = await this._appendSpool(line);
    if (spoolErr) {
      return { ok: false, spooled: false, reason: reason + "; spool failed " + spoolErr };
    }
    return { ok: false, spooled: true, reason };
  }

  // Serialised, size-capped append of one line. Resolves null when the line
  // landed, else an error code. Never rejects.
  _appendSpool(line) {
    return this._serial(() => this._appendLine(line)).then(
      () => null,
      (err) => errCode(err, "ESPOOL"),
    );
  }

  async _appendLine(line) {
    await fsp.mkdir(path.dirname(this.spoolPath), { recursive: true });
    let size = 0;
    try {
      size = (await fsp.stat(this.spoolPath)).size;
    } catch (err) {
      if (errCode(err, "") !== "ENOENT") throw err;
    }
    const lineBytes = Buffer.byteLength(line);
    if (size + lineBytes > this.maxSpoolBytes) {
      await this._trimSpool(this.maxSpoolBytes - lineBytes);
    }
    await fsp.appendFile(this.spoolPath, line, "utf8");
  }

  // Keep the newest whole lines that fit in budgetBytes, dropping the oldest.
  // One pass from the end, so the cost is linear in the spool size.
  async _trimSpool(budgetBytes) {
    let content;
    try {
      content = await fsp.readFile(this.spoolPath, "utf8");
    } catch (err) {
      if (errCode(err, "") === "ENOENT") return;
      throw err;
    }
    const lines = content.split("\n").filter((l) => l.length > 0);
    const budget = Math.max(budgetBytes, 0);
    let used = 0;
    let start = lines.length;
    while (start > 0) {
      const cost = Buffer.byteLength(lines[start - 1]) + 1;
      if (used + cost > budget) break;
      used += cost;
      start -= 1;
    }
    const kept = lines.slice(start);
    await this._atomicWrite(this.spoolPath, kept.length ? kept.join("\n") + "\n" : "");
  }

  async _atomicWrite(target, data) {
    const dir = path.dirname(target);
    await fsp.mkdir(dir, { recursive: true });
    tmpCounter += 1;
    const tmp = path.join(
      dir,
      "." + path.basename(target) + "." + process.pid + "." + Date.now() + "." + tmpCounter + ".tmp",
    );
    try {
      await fsp.writeFile(tmp, data, "utf8");
      await fsp.rename(tmp, target);
    } catch (err) {
      await fsp.rm(tmp, { force: true }).catch(() => {});
      throw err;
    }
  }

  // --replay: drain the spool to RC. Each line is re-POSTed; a corrupt line
  // is dropped, not retried forever; lines that still fail are kept in order.
  // The write-back removes only the lines this replay drained or dropped,
  // from the spool as it stands THEN, so an event spooled by a send() while
  // the replay ran is kept. Returns {drained, remaining} (remaining = lines
  // of the replayed snapshot still spooled), plus {error} when the spool
  // could not be read or written back. Never rejects.
  async replay() {
    let content;
    try {
      content = await fsp.readFile(this.spoolPath, "utf8");
    } catch (err) {
      const code = errCode(err, "ESPOOL");
      return code === "ENOENT" ? { drained: 0, remaining: 0 } : { drained: 0, remaining: 0, error: code };
    }
    const lines = content.split("\n").filter((l) => l.length > 0);
    const remove = new Map(); // line -> how many copies to remove
    const forget = (line) => remove.set(line, (remove.get(line) || 0) + 1);
    let drained = 0;
    let remaining = 0;
    for (const line of lines) {
      try {
        JSON.parse(line);
      } catch {
        forget(line); // corrupt: dropped
        continue;
      }
      const res = await this._post(line);
      if (res.ok) {
        drained += 1;
        forget(line);
      } else {
        remaining += 1;
      }
    }
    if (remove.size === 0) return { drained, remaining };
    try {
      await this._serial(async () => {
        let current;
        try {
          current = await fsp.readFile(this.spoolPath, "utf8");
        } catch (err) {
          if (errCode(err, "") !== "ENOENT") throw err;
          current = "";
        }
        const out = [];
        for (const line of current.split("\n")) {
          if (line.length === 0) continue;
          const n = remove.get(line) || 0;
          if (n > 0) {
            remove.set(line, n - 1);
            continue;
          }
          out.push(line);
        }
        await this._atomicWrite(this.spoolPath, out.length ? out.join("\n") + "\n" : "");
      });
    } catch (err) {
      return { drained, remaining, error: errCode(err, "ESPOOL") };
    }
    return { drained, remaining };
  }
}

// The spool path under an app userData dir. Throws if dataDir is missing or
// inside the app bundle (data_dir.js assertDataDir).
export function spoolPathFor(dataDir) {
  return path.join(assertDataDir(dataDir, "forward spool"), "spool", "events.jsonl");
}

export { isLoopbackHost, sleep };
