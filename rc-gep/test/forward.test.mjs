// rc-gep/test/forward.test.mjs
//
// Forwarder: spools on a refused connection, drains on replay, enforces
// loopback, and resolves the X-RC-Token without logging it. Uses a real
// in-process HTTP server on 127.0.0.1 and a temp spool - no live game, no
// Overwolf, no real network off-box. Run: node --test
//
// ASCII only.

import test from "node:test";
import assert from "node:assert/strict";
import crypto from "node:crypto";
import http from "node:http";
import https from "node:https";
import fs from "node:fs";
import fsp from "node:fs/promises";
import os from "node:os";
import path from "node:path";

import { DEFAULT_ENDPOINT, Forwarder, loadToken, isLoopbackHost } from "../src/forward.js";

function tmpSpool() {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "rcgep-"));
  return path.join(dir, "events.jsonl");
}

// A fake RC endpoint that records every received body + token header.
function fakeRc() {
  const received = [];
  const server = http.createServer((req, res) => {
    let body = "";
    req.on("data", (c) => (body += c));
    req.on("end", () => {
      received.push({ body, token: req.headers["x-rc-token"], path: req.url });
      res.statusCode = 200;
      res.end("ok");
    });
  });
  return { server, received };
}

function listen(server) {
  return new Promise((resolve) => server.listen(0, "127.0.0.1", () => resolve(server.address().port)));
}
function closeServer(server) {
  return new Promise((resolve) => server.close(resolve));
}

test("loopback guard: a non-loopback endpoint is refused at construction", () => {
  assert.throws(() => new Forwarder({ endpoint: "http://10.0.0.5:8888/api/tft/gep" }));
  assert.equal(isLoopbackHost("127.0.0.1"), true);
  assert.equal(isLoopbackHost("8.8.8.8"), false);
});

// A throwaway self-signed certificate, built here so that no key is committed.
// DER by hand: node can sign but not issue one.
function selfSigned() {
  const { publicKey, privateKey } = crypto.generateKeyPairSync("ec", { namedCurve: "prime256v1" });
  const der = (tag, ...parts) => {
    const body = Buffer.concat(parts);
    const n = body.length;
    const len = n < 128 ? [n] : n < 256 ? [0x81, n] : [0x82, n >> 8, n & 255];
    return Buffer.concat([Buffer.from([tag, ...len]), body]);
  };
  const oid = (hex) => der(0x06, Buffer.from(hex, "hex"));
  const seq = (...parts) => der(0x30, ...parts);
  const ecdsaSha256 = seq(oid("2a8648ce3d040302"));
  const name = seq(der(0x31, seq(oid("550403"), der(0x0c, Buffer.from("rc-gep test")))));
  const utc = (text) => der(0x17, Buffer.from(text));
  const tbs = seq(
    der(0x02, Buffer.from([1])), ecdsaSha256, name,
    seq(utc("200101000000Z"), utc("491231235959Z")), name,
    publicKey.export({ type: "spki", format: "der" }),
  );
  const sig = crypto.sign("sha256", tbs, privateKey);
  const cert = seq(tbs, ecdsaSha256, der(0x03, Buffer.from([0]), sig));
  return {
    key: privateKey.export({ type: "pkcs8", format: "pem" }),
    cert: "-----BEGIN CERTIFICATE-----\n" + cert.toString("base64") + "\n-----END CERTIFICATE-----\n",
  };
}

test("send delivers over TLS to RC's self-made certificate (RC_GEP_ENDPOINT)", async () => {
  const received = [];
  const server = https.createServer(selfSigned(), (req, res) => {
    let body = "";
    req.on("data", (c) => (body += c));
    req.on("end", () => {
      received.push(JSON.parse(body));
      res.statusCode = 202;
      res.end("{}");
    });
  });
  const port = await listen(server);
  const f = new Forwarder({ endpoint: "https://127.0.0.1:" + port + "/api/tft/gep", spoolPath: tmpSpool(), retries: 0 });
  const res = await f.send({ type: "new-info-update", event: { gold: 5 } });
  assert.deepEqual(res, { ok: true, spooled: false });
  assert.deepEqual(received, [{ type: "new-info-update", event: { gold: 5 } }]);
  await closeServer(server);
});

test("https is loopback only, and with no override the endpoint is the packaged dashboard's", () => {
  assert.throws(() => new Forwarder({ endpoint: "https://10.0.0.5:8888/api/tft/gep", spoolPath: tmpSpool() }), /loopback/);
  assert.equal(new Forwarder({ endpoint: undefined, spoolPath: tmpSpool() }).endpoint, DEFAULT_ENDPOINT);
  const main = fs.readFileSync(new URL("../src/main.js", import.meta.url), "utf8");
  assert.match(main, /new Forwarder\(\{[^}]*endpoint: process\.env\.RC_GEP_ENDPOINT \|\| undefined/);
});

test("send delivers to a live RC with the X-RC-Token header", async () => {
  const { server, received } = fakeRc();
  const port = await listen(server);
  const f = new Forwarder({
    endpoint: "http://127.0.0.1:" + port + "/api/tft/gep",
    token: "tok-123",
    spoolPath: tmpSpool(),
    retries: 0,
  });
  const res = await f.send({ type: "new-info-update", event: { gold: 5 } });
  assert.equal(res.ok, true);
  assert.equal(res.spooled, false);
  assert.equal(received.length, 1);
  assert.equal(received[0].token, "tok-123");
  assert.equal(received[0].path, "/api/tft/gep");
  assert.deepEqual(JSON.parse(received[0].body).event, { gold: 5 });
  await closeServer(server);
});

test("send SPOOLS on a refused connection (RC down)", async () => {
  // Grab a port, then close it so nothing listens -> ECONNREFUSED.
  const { server } = fakeRc();
  const port = await listen(server);
  await closeServer(server);

  const spoolPath = tmpSpool();
  const f = new Forwarder({
    endpoint: "http://127.0.0.1:" + port + "/api/tft/gep",
    spoolPath,
    retries: 0,
    backoffMs: 0,
  });
  const res = await f.send({ type: "new-game-event", event: { name: "round_start" } });
  assert.equal(res.ok, false);
  assert.equal(res.spooled, true);
  const spooled = (await fsp.readFile(spoolPath, "utf8")).trim().split("\n");
  assert.equal(spooled.length, 1);
  assert.equal(JSON.parse(spooled[0]).event.name, "round_start");
});

test("replay DRAINS a seeded spool to RC and empties it", async () => {
  const { server, received } = fakeRc();
  const port = await listen(server);
  const spoolPath = tmpSpool();
  // Seed two events as if a prior RC-down run had spooled them.
  await fsp.writeFile(
    spoolPath,
    JSON.stringify({ event: { gold: 1 } }) + "\n" + JSON.stringify({ event: { gold: 2 } }) + "\n"
  );
  const f = new Forwarder({
    endpoint: "http://127.0.0.1:" + port + "/api/tft/gep",
    spoolPath,
    retries: 0,
  });
  const res = await f.replay();
  assert.equal(res.drained, 2);
  assert.equal(res.remaining, 0);
  assert.equal(received.length, 2);
  // Spool is now empty.
  const left = await fsp.readFile(spoolPath, "utf8");
  assert.equal(left, "");
  await closeServer(server);
});

test("replay keeps events that still fail (RC still down)", async () => {
  const { server } = fakeRc();
  const port = await listen(server);
  await closeServer(server); // nothing listening
  const spoolPath = tmpSpool();
  await fsp.writeFile(spoolPath, JSON.stringify({ event: { gold: 7 } }) + "\n");
  const f = new Forwarder({
    endpoint: "http://127.0.0.1:" + port + "/api/tft/gep",
    spoolPath,
    retries: 0,
    backoffMs: 0,
  });
  const res = await f.replay();
  assert.equal(res.drained, 0);
  assert.equal(res.remaining, 1);
  const left = (await fsp.readFile(spoolPath, "utf8")).trim();
  assert.equal(JSON.parse(left).event.gold, 7);
});

test("spool is size-capped: oldest lines are trimmed", async () => {
  const { server } = fakeRc();
  const port = await listen(server);
  await closeServer(server); // force spooling
  const spoolPath = tmpSpool();
  const f = new Forwarder({
    endpoint: "http://127.0.0.1:" + port + "/api/tft/gep",
    spoolPath,
    retries: 0,
    backoffMs: 0,
    maxSpoolBytes: 120, // tiny cap so a few events force a trim
  });
  for (let i = 0; i < 20; i++) {
    await f.send({ event: { n: i, pad: "xxxxxxxxxx" } });
  }
  const size = (await fsp.stat(spoolPath)).size;
  assert.ok(size <= 120, "spool must stay under the cap, got " + size);
  // The newest event must survive the trim.
  const lines = (await fsp.readFile(spoolPath, "utf8")).trim().split("\n").filter(Boolean);
  const last = JSON.parse(lines[lines.length - 1]);
  assert.equal(last.event.n, 19);
});

test("loadToken precedence: env > rc token file > .rc-token file", async () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "rcgep-tok-"));
  const rcFile = path.join(dir, "rc_token.json");
  const dotFile = path.join(dir, ".rc-token");
  fs.writeFileSync(rcFile, JSON.stringify({ vision_token: "from-rc" }));
  fs.writeFileSync(dotFile, "from-dotfile\n");

  // env wins
  assert.equal(
    loadToken({ env: { RC_GEP_TOKEN: "from-env" }, rcTokenFiles: [rcFile], tokenFile: dotFile }),
    "from-env"
  );
  // rc token source next
  assert.equal(loadToken({ env: {}, rcTokenFiles: [rcFile], tokenFile: dotFile }), "from-rc");
  // .rc-token last
  assert.equal(loadToken({ env: {}, rcTokenFiles: [], tokenFile: dotFile }), "from-dotfile");
  // nothing reachable -> null
  assert.equal(loadToken({ env: {}, rcTokenFiles: [], tokenFile: path.join(dir, "nope") }), null);
});
