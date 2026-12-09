// rc-gep/src/forward.js
//
// Forwards scrubbed GEP events to RC over LOOPBACK only
// (http://127.0.0.1:8888/api/tft/gep) and spools to a local jsonl file when RC
// is down, for later --replay.
//
// Design rules:
//   - LOOPBACK ONLY. The default endpoint is 127.0.0.1; a caller may override
//     host/port but the companion is never meant to talk off-box.
//   - The X-RC-Token header is read from RC's existing token source if a config
//     file is reachable, else from the gitignored rc-gep/.rc-token file. The
//     token value is NEVER logged.
//   - On a refused connection (RC down) or a non-2xx reply, the scrubbed event
//     is appended to the spool (atomic, size-capped) instead of being lost.
//   - The spool lives under the app's userData directory (s185 C42): the
//     caller injects dataDir (main.js passes app.getPath("userData")) and
//     data_dir.js refuses any dir inside the app bundle, which is a read-only
//     asar in a packaged build.
//   - Nothing here blocks the event loop: all I/O is async with a timeout and
//     bounded retry/backoff.
//
// This module assumes the event handed to send() is ALREADY scrubbed
// (scrub.js is the single choke point; main.js scrubs before calling send).
//
// ASCII only. No em/en dashes, no smart quotes.

"use strict";

import http from "node:http";
import fs from "node:fs";
import fsp from "node:fs/promises";
import path from "node:path";

import { assertDataDir } from "./data_dir.js";

export const DEFAULT_ENDPOINT = "http://127.0.0.1:8888/api/tft/gep";
export const DEFAULT_MAX_SPOOL_BYTES = 5 * 1024 * 1024; // 5 MiB cap.
const DEFAULT_TIMEOUT_MS = 2000;
const DEFAULT_RETRIES = 2; // attempts beyond the first before spooling.
const DEFAULT_BACKOFF_MS = 150;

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

// ---------------------------------------------------------------------------
// Token resolution. Order:
//   1. env RC_GEP_TOKEN
//   2. the first readable path in rcTokenFiles (RC's vision/command token
//      source), if one is reachable
//   3. the gitignored tokenFile (default rc-gep/.rc-token)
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
    try {
      const obj = JSON.parse(trimmed);
      for (const k of [
        "token",
        "vision_token",
        "rc_token",
        "command_token",
        "X-RC-Token",
      ]) {
        if (typeof obj[k] === "string" && obj[k].trim()) {
          return obj[k].trim();
        }
      }
    } catch {
      // fall through to treat as a bare token
    }
  }
  return trimmed;
}

export function loadToken(opts = {}) {
  const env = opts.env || process.env;
  if (env.RC_GEP_TOKEN && env.RC_GEP_TOKEN.trim()) {
    return env.RC_GEP_TOKEN.trim();
  }
  const rcTokenFiles = opts.rcTokenFiles || [];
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

export class Forwarder {
  constructor(opts = {}) {
    this.endpoint = opts.endpoint || DEFAULT_ENDPOINT;
    const u = new URL(this.endpoint);
    if (!isLoopbackHost(u.hostname)) {
      throw new Error("rc-gep: forward endpoint must be loopback, got " + u.hostname);
    }
    this.url = u;
    this.token = opts.token || null;
    // opts.spoolPath (tests, explicit callers) or <dataDir>/spool/events.jsonl.
    // Either way the directory must be outside the app bundle.
    if (opts.spoolPath) {
      assertDataDir(path.dirname(opts.spoolPath), "forward spool");
      this.spoolPath = path.resolve(opts.spoolPath);
    } else {
      this.spoolPath = spoolPathFor(opts.dataDir);
    }
    this.maxSpoolBytes = opts.maxSpoolBytes || DEFAULT_MAX_SPOOL_BYTES;
    this.timeoutMs = opts.timeoutMs || DEFAULT_TIMEOUT_MS;
    this.retries = opts.retries == null ? DEFAULT_RETRIES : opts.retries;
    this.backoffMs = opts.backoffMs == null ? DEFAULT_BACKOFF_MS : opts.backoffMs;
    // Injectable for tests; defaults to node:http.request.
    this._request = opts.request || http.request;
    this._sleep = opts.sleep || sleep;
    // Serialise all spool writes through one promise chain so appends from
    // back-to-back events never interleave (Windows O_APPEND is not atomic;
    // a single serialised writer sidesteps that entirely).
    this._spoolChain = Promise.resolve();
  }

  _headers(body) {
    const h = {
      "Content-Type": "application/json",
      "Content-Length": Buffer.byteLength(body),
    };
    if (this.token) h["X-RC-Token"] = this.token;
    return h;
  }

  // One POST attempt. Resolves {ok, status} on a reply, or {ok:false, err} on
  // a transport error / timeout. Never rejects.
  _post(event) {
    const body = JSON.stringify(event);
    const options = {
      hostname: this.url.hostname,
      port: this.url.port || 80,
      path: this.url.pathname + this.url.search,
      method: "POST",
      headers: this._headers(body),
    };
    return new Promise((resolve) => {
      let settled = false;
      const done = (res) => {
        if (settled) return;
        settled = true;
        resolve(res);
      };
      const req = this._request(options, (resp) => {
        // Drain the response so the socket can be reused / freed.
        resp.on("data", () => {});
        resp.on("end", () => {
          const status = resp.statusCode || 0;
          done({ ok: status >= 200 && status < 300, status });
        });
      });
      req.on("error", (err) => done({ ok: false, err: err && err.code ? err.code : "ERR" }));
      req.setTimeout(this.timeoutMs, () => {
        req.destroy(new Error("timeout"));
        done({ ok: false, err: "ETIMEDOUT" });
      });
      req.write(body);
      req.end();
    });
  }

  // send(event): try to POST with bounded retry/backoff; spool on failure.
  // Returns {ok, spooled, reason}. Never throws.
  async send(event) {
    let last = { ok: false, err: "ERR" };
    for (let attempt = 0; attempt <= this.retries; attempt++) {
      if (attempt > 0) await this._sleep(this.backoffMs * attempt);
      last = await this._post(event);
      if (last.ok) return { ok: true, spooled: false };
    }
    await this._appendSpool(event);
    return { ok: false, spooled: true, reason: last.err || ("status " + last.status) };
  }

  // Atomic, size-capped append of one event line to the spool.
  _appendSpool(event) {
    const line = JSON.stringify(event) + "\n";
    this._spoolChain = this._spoolChain.then(() => this._appendLine(line)).catch(() => {});
    return this._spoolChain;
  }

  async _appendLine(line) {
    await fsp.mkdir(path.dirname(this.spoolPath), { recursive: true });
    let size = 0;
    try {
      size = (await fsp.stat(this.spoolPath)).size;
    } catch {
      size = 0;
    }
    const lineBytes = Buffer.byteLength(line);
    if (size + lineBytes > this.maxSpoolBytes) {
      await this._trimSpool(this.maxSpoolBytes - lineBytes);
    }
    await fsp.appendFile(this.spoolPath, line, "utf8");
  }

  // Drop oldest lines until the spool fits under budgetBytes.
  async _trimSpool(budgetBytes) {
    let content;
    try {
      content = await fsp.readFile(this.spoolPath, "utf8");
    } catch {
      return;
    }
    const lines = content.split("\n").filter((l) => l.length > 0);
    let kept = lines;
    while (kept.length > 0 && Buffer.byteLength(kept.join("\n") + "\n") > Math.max(budgetBytes, 0)) {
      kept = kept.slice(1);
    }
    const out = kept.length ? kept.join("\n") + "\n" : "";
    await this._atomicWrite(this.spoolPath, out);
  }

  async _atomicWrite(target, data) {
    const dir = path.dirname(target);
    await fsp.mkdir(dir, { recursive: true });
    const tmp = path.join(dir, "." + path.basename(target) + "." + process.pid + "." + Date.now() + ".tmp");
    await fsp.writeFile(tmp, data, "utf8");
    await fsp.rename(tmp, target);
  }

  // --replay: drain the spool to RC. Each line is re-POSTed; lines that still
  // fail are kept (in order) and written back. Returns {drained, remaining}.
  async replay() {
    let content;
    try {
      content = await fsp.readFile(this.spoolPath, "utf8");
    } catch {
      return { drained: 0, remaining: 0 };
    }
    const lines = content.split("\n").filter((l) => l.length > 0);
    const survivors = [];
    let drained = 0;
    for (const line of lines) {
      let event;
      try {
        event = JSON.parse(line);
      } catch {
        // A corrupt line is dropped, not retried forever.
        continue;
      }
      const res = await this._post(event);
      if (res.ok) {
        drained += 1;
      } else {
        survivors.push(line);
      }
    }
    const out = survivors.length ? survivors.join("\n") + "\n" : "";
    await this._atomicWrite(this.spoolPath, out);
    return { drained, remaining: survivors.length };
  }
}

// The spool path under an app userData dir. Throws if dataDir is missing or
// inside the app bundle (data_dir.js assertDataDir).
export function spoolPathFor(dataDir) {
  return path.join(assertDataDir(dataDir, "forward spool"), "spool", "events.jsonl");
}

export { isLoopbackHost, sleep };
