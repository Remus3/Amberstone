// rc-gep/test/forward_true_audit.test.mjs
//
// First true-audit pass of rc-gep/src/forward.js (S144-T-2763..2769).
// Each block pins one finding: send() never rejects or hangs, a token that
// cannot be an HTTP header value is refused, a reply cut off mid-body is
// settled instead of crashing the process, junk options fall back to their
// defaults, one line larger than the cap is never spooled, a failed spool
// write is not reported as spooled, and a replay keeps every line appended
// while it ran. Real loopback HTTP servers and temp spools only; no network
// off-box, no Overwolf. Run: node --test
//
// ASCII only.

import test from "node:test";
import assert from "node:assert/strict";
import http from "node:http";
import fs from "node:fs";
import fsp from "node:fs/promises";
import os from "node:os";
import path from "node:path";
import { EventEmitter } from "node:events";

import { Forwarder, loadToken } from "../src/forward.js";

function tmpSpool() {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "rcgep-ta-"));
  return path.join(dir, "events.jsonl");
}

function listen(server) {
  return new Promise((resolve) => server.listen(0, "127.0.0.1", () => resolve(server.address().port)));
}

function closeServer(server) {
  return new Promise((resolve) => server.close(() => resolve()));
}

async function deadPort() {
  const server = http.createServer(() => {});
  const port = await listen(server);
  await closeServer(server);
  return port;
}

function within(promise, ms, what) {
  let timer;
  const guard = new Promise((_, reject) => {
    timer = setTimeout(() => reject(new Error(what + " did not settle within " + ms + " ms")), ms);
  });
  return Promise.race([promise, guard]).finally(() => clearTimeout(timer));
}

// A request function the Forwarder can be handed (opts.request). behave(body)
// returns {status} or {err}, possibly through a promise, so a test controls
// exactly when each POST settles.
function fakeRequest(behave) {
  const calls = [];
  const fn = (options, cb) => {
    const req = new EventEmitter();
    let body = "";
    req.setTimeout = () => req;
    req.write = (chunk) => {
      body += chunk;
    };
    req.destroy = () => {};
    req.end = () => {
      calls.push({ options, body });
      Promise.resolve(behave(body)).then((r) => {
        if (r.err) {
          req.emit("error", Object.assign(new Error(r.err), { code: r.err }));
          return;
        }
        const resp = new EventEmitter();
        resp.statusCode = r.status;
        cb(resp);
        resp.emit("end");
      });
    };
    return req;
  };
  fn.calls = calls;
  return fn;
}

// ---------------------------------------------------------------------------
// S144-T-2763: send() never rejects on an event JSON cannot encode.
// ---------------------------------------------------------------------------

test("S144-T-2763 send resolves, unsent and unspooled, for an event JSON cannot encode", async () => {
  const cyclic = { type: "x" };
  cyclic.self = cyclic;
  for (const event of [undefined, () => 1, Symbol("s"), { n: 1n }, cyclic]) {
    const spoolPath = tmpSpool();
    const request = fakeRequest(() => ({ status: 200 }));
    const f = new Forwarder({ spoolPath, request, retries: 0, backoffMs: 0 });
    const res = await f.send(event);
    assert.deepEqual(res, { ok: false, spooled: false, reason: "unserialisable" });
    assert.equal(request.calls.length, 0, "nothing reaches RC");
    assert.equal(fs.existsSync(spoolPath), false, "nothing is spooled");
  }
});

test("S144-T-2763 send resolves when the request function itself throws", async () => {
  const spoolPath = tmpSpool();
  const request = () => {
    throw new TypeError("boom");
  };
  const f = new Forwarder({ spoolPath, request, retries: 1, backoffMs: 0 });
  const res = await f.send({ type: "e" });
  assert.equal(res.ok, false);
  assert.equal(res.spooled, true);
  assert.match(res.reason, /ERR_REQUEST/);
});

// ---------------------------------------------------------------------------
// S144-T-2764: a token that is not a header value is refused.
// ---------------------------------------------------------------------------

test("S144-T-2764 loadToken refuses a token no HTTP header can carry", () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "rcgep-ta-tok-"));
  const multi = path.join(dir, "multi");
  fs.writeFileSync(multi, "first-line\nsecond-line\n");
  const spaced = path.join(dir, "spaced");
  fs.writeFileSync(spaced, "has a space");
  const nonAscii = path.join(dir, "nonascii");
  fs.writeFileSync(nonAscii, "tok\u00e9n");
  const good = path.join(dir, "good");
  fs.writeFileSync(good, "  good-token-1\r\n");
  for (const f of [multi, spaced, nonAscii]) {
    assert.equal(loadToken({ env: {}, tokenFile: f }), null, f);
  }
  // A bad first source falls through to the next good one.
  assert.equal(loadToken({ env: {}, rcTokenFiles: [multi], tokenFile: good }), "good-token-1");
  assert.equal(loadToken({ env: { RC_GEP_TOKEN: "a\nb" }, tokenFile: good }), "good-token-1");
  assert.equal(loadToken({ env: { RC_GEP_TOKEN: " env-tok " }, tokenFile: good }), "env-tok");
});

test("S144-T-2764 a JSON token file with no token field is no token, not the JSON text", () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "rcgep-ta-tok-"));
  const other = path.join(dir, "other.json");
  fs.writeFileSync(other, JSON.stringify({ port: 8889, user: "x" }));
  assert.equal(loadToken({ env: {}, rcTokenFiles: [other] }), null);
  const named = path.join(dir, "named.json");
  fs.writeFileSync(named, JSON.stringify({ token: " named-1 " }));
  assert.equal(loadToken({ env: {}, rcTokenFiles: [named] }), "named-1");
  // A non-JSON file that merely starts with "{" stays a bare token only if it
  // is a valid header value; this one has a space, so it is refused.
  const brace = path.join(dir, "brace");
  fs.writeFileSync(brace, "{not json");
  assert.equal(loadToken({ env: {}, tokenFile: brace }), null);
});

test("S144-T-2764 the constructor refuses a token that is not a header value", () => {
  const spoolPath = tmpSpool();
  for (const token of ["a\nb", "a b", "tok\u00e9n", 42, { t: 1 }]) {
    assert.throws(() => new Forwarder({ spoolPath, token }), TypeError, String(token));
  }
  assert.equal(new Forwarder({ spoolPath, token: "ok-1" }).token, "ok-1");
  assert.equal(new Forwarder({ spoolPath, token: "" }).token, null);
  assert.equal(new Forwarder({ spoolPath }).token, null);
});

// ---------------------------------------------------------------------------
// S144-T-2765: a reply cut off mid-body is settled, never an uncaught error.
// ---------------------------------------------------------------------------

test("S144-T-2765 a reply whose socket dies mid-body settles from its status", async () => {
  let hits = 0;
  const server = http.createServer((req, res) => {
    req.resume();
    req.on("end", () => {
      hits += 1;
      const status = req.url.startsWith("/fail") ? 500 : 200;
      res.writeHead(status, { "Content-Length": "100" });
      res.write("x");
      setTimeout(() => res.socket.destroy(), 20);
    });
  });
  const port = await listen(server);
  try {
    const okF = new Forwarder({
      endpoint: "http://127.0.0.1:" + port + "/api/tft/gep",
      spoolPath: tmpSpool(),
      retries: 0,
      backoffMs: 0,
      timeoutMs: 3000,
    });
    const okRes = await within(okF.send({ type: "a" }), 2500, "send after a 200 cut short");
    assert.deepEqual(okRes, { ok: true, spooled: false });

    const badSpool = tmpSpool();
    const badF = new Forwarder({
      endpoint: "http://127.0.0.1:" + port + "/fail",
      spoolPath: badSpool,
      retries: 0,
      backoffMs: 0,
      timeoutMs: 3000,
    });
    const badRes = await within(badF.send({ type: "b" }), 2500, "send after a 500 cut short");
    assert.equal(badRes.ok, false);
    assert.equal(badRes.spooled, true);
    assert.equal(hits, 2);
  } finally {
    server.closeAllConnections();
    await closeServer(server);
  }
});

// ---------------------------------------------------------------------------
// S144-T-2766: junk options fall back to their defaults; endpoint is http.
// ---------------------------------------------------------------------------

test("S144-T-2766 junk numeric options fall back to their defaults", () => {
  const spoolPath = tmpSpool();
  const base = new Forwarder({ spoolPath });
  for (const bad of [NaN, -1, Infinity, "5", null, true, 1e12]) {
    const f = new Forwarder({ spoolPath, timeoutMs: bad, maxSpoolBytes: bad, backoffMs: bad });
    assert.equal(f.timeoutMs, base.timeoutMs, "timeoutMs " + String(bad));
    assert.equal(f.maxSpoolBytes, base.maxSpoolBytes, "maxSpoolBytes " + String(bad));
    assert.equal(f.backoffMs, base.backoffMs, "backoffMs " + String(bad));
  }
  for (const bad of [NaN, -1, Infinity, "2", 1.5, true, 1000]) {
    assert.equal(new Forwarder({ spoolPath, retries: bad }).retries, base.retries, "retries " + String(bad));
  }
  const f = new Forwarder({ spoolPath, timeoutMs: 500, maxSpoolBytes: 120, backoffMs: 0, retries: 0 });
  assert.equal(f.timeoutMs, 500);
  assert.equal(f.maxSpoolBytes, 120);
  assert.equal(f.backoffMs, 0);
  assert.equal(f.retries, 0);
});

test("S144-T-2766 the endpoint must be a loopback http or https URL", () => {
  const spoolPath = tmpSpool();
  for (const endpoint of [
    "https://10.0.0.5:8888/api/tft/gep",
    "ftp://127.0.0.1/x",
    "file:///tmp/x",
    "http://user:pw@127.0.0.1:8888/api/tft/gep",  // rc-credential-scan: allow-fixture
  ]) {
    assert.throws(() => new Forwarder({ spoolPath, endpoint }), Error, endpoint);
  }
  const f = new Forwarder({ spoolPath, endpoint: "http://[::1]:8888/api/tft/gep" });
  assert.equal(f.url.hostname, "[::1]");
});

// ---------------------------------------------------------------------------
// S144-T-2767: one line larger than the cap never breaks the cap.
// ---------------------------------------------------------------------------

test("S144-T-2767 an event larger than the spool cap is not spooled and the spool is kept", async () => {
  const spoolPath = tmpSpool();
  const kept = JSON.stringify({ event: { n: 1 } }) + "\n";
  await fsp.writeFile(spoolPath, kept);
  const port = await deadPort();
  const f = new Forwarder({
    endpoint: "http://127.0.0.1:" + port + "/api/tft/gep",
    spoolPath,
    retries: 0,
    backoffMs: 0,
    maxSpoolBytes: 200,
  });
  const res = await f.send({ event: { pad: "y".repeat(400) } });
  assert.equal(res.ok, false);
  assert.equal(res.spooled, false);
  assert.match(res.reason, /too large to spool/);
  assert.equal(await fsp.readFile(spoolPath, "utf8"), kept);
});

test("S144-T-2767 a spool far over a lowered cap is trimmed to the cap, newest kept", async () => {
  const spoolPath = tmpSpool();
  const lines = [];
  for (let i = 0; i < 5000; i++) lines.push(JSON.stringify({ n: i }));
  await fsp.writeFile(spoolPath, lines.join("\n") + "\n");
  const f = new Forwarder({
    spoolPath,
    request: fakeRequest(() => ({ err: "ECONNREFUSED" })),
    retries: 0,
    backoffMs: 0,
    maxSpoolBytes: 1000,
  });
  const res = await f.send({ n: "last" });
  assert.equal(res.spooled, true);
  const text = await fsp.readFile(spoolPath, "utf8");
  assert.ok(Buffer.byteLength(text) <= 1000, "size " + Buffer.byteLength(text));
  const got = text.trim().split("\n");
  assert.deepEqual(JSON.parse(got[got.length - 1]), { n: "last" });
  assert.deepEqual(JSON.parse(got[got.length - 2]), { n: 4999 });
});

// ---------------------------------------------------------------------------
// S144-T-2768: a failed spool write is not reported as spooled.
// ---------------------------------------------------------------------------

test("S144-T-2768 a spool write that fails reports spooled false with the cause", async () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "rcgep-ta-blk-"));
  const blocker = path.join(dir, "spool");
  fs.writeFileSync(blocker, "a file where the spool dir should be");
  const f = new Forwarder({
    spoolPath: path.join(blocker, "events.jsonl"),
    request: fakeRequest(() => ({ err: "ECONNREFUSED" })),
    retries: 0,
    backoffMs: 0,
  });
  const res = await f.send({ type: "e" });
  assert.equal(res.ok, false);
  assert.equal(res.spooled, false);
  assert.match(res.reason, /ECONNREFUSED/);
  assert.match(res.reason, /spool failed/);
  // The failure does not poison the chain: a later send still resolves.
  const res2 = await f.send({ type: "e2" });
  assert.equal(res2.spooled, false);
});

// ---------------------------------------------------------------------------
// S144-T-2769: replay keeps every line appended while it ran, and never
// rejects.
// ---------------------------------------------------------------------------

test("S144-T-2769 an event spooled during a replay survives the replay's write-back", async () => {
  const spoolPath = tmpSpool();
  await fsp.writeFile(
    spoolPath,
    JSON.stringify({ n: "old-1" }) + "\n" + JSON.stringify({ n: "old-2" }) + "\n",
  );
  let release;
  const gate = new Promise((resolve) => {
    release = resolve;
  });
  const request = fakeRequest((body) => {
    const n = JSON.parse(body).n;
    if (n === "old-1") return gate.then(() => ({ status: 200 }));
    if (n === "old-2") return { status: 503 };
    return { err: "ECONNREFUSED" }; // the live send while the replay runs
  });
  const f = new Forwarder({ spoolPath, request, retries: 0, backoffMs: 0 });
  const replaying = f.replay();
  // Wait until the replay has read its snapshot and is mid-POST.
  while (request.calls.length === 0) await new Promise((resolve) => setImmediate(resolve));
  const sent = await f.send({ n: "during" });
  assert.equal(sent.spooled, true);
  release();
  const res = await replaying;
  assert.equal(res.drained, 1);
  assert.equal(res.remaining, 1);
  const left = (await fsp.readFile(spoolPath, "utf8")).trim().split("\n").map((l) => JSON.parse(l).n);
  assert.deepEqual(left, ["old-2", "during"]);
});

test("S144-T-2769 replay resolves with an error code when the write-back fails", async () => {
  const spoolPath = tmpSpool();
  await fsp.writeFile(spoolPath, JSON.stringify({ n: 1 }) + "\n" + "not json\n");
  const f = new Forwarder({ spoolPath, request: fakeRequest(() => ({ status: 200 })), retries: 0 });
  f._atomicWrite = async () => {
    throw Object.assign(new Error("locked"), { code: "EPERM" });
  };
  const res = await f.replay();
  assert.equal(res.drained, 1);
  assert.equal(res.remaining, 0);
  assert.equal(res.error, "EPERM");
});

test("S144-T-2769 replay drops corrupt lines and keeps undrained ones in order", async () => {
  const spoolPath = tmpSpool();
  await fsp.writeFile(
    spoolPath,
    ["{\"n\":1}", "garbage", "{\"n\":2}", "{\"n\":3}"].join("\n") + "\n",
  );
  const request = fakeRequest((body) => (JSON.parse(body).n === 2 ? { status: 200 } : { status: 500 }));
  const f = new Forwarder({ spoolPath, request, retries: 0 });
  const res = await f.replay();
  assert.deepEqual(res, { drained: 1, remaining: 2 });
  assert.equal(await fsp.readFile(spoolPath, "utf8"), "{\"n\":1}\n{\"n\":3}\n");
});
