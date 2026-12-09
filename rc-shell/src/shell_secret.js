// rc-shell/src/shell_secret.js
//
// REL-3 secure access (ADR-021 D4, s185 C43): the shell-to-service token.
//
// The shell mints ONE random per-install secret and hands it to the service
// host in its environment (./launcher hostEnvironment, RC_SHELL_TOKEN); the
// host exports it as RC_DASH_TOKEN when the profile's dash_token_gate is on
// (ops/launcher/service_host.py), and the shell's own windows send it as
// X-RC-Token (main.js installTokenHeader). The secret is persisted ONLY as
// Electron safeStorage ciphertext (DPAPI on Windows) in userData. When
// safeStorage cannot encrypt, the token is EPHEMERAL: minted for this run,
// never written - there is no plaintext fallback on disk, ever.
//
// Pure: electron's safeStorage, fs and the random source are injected, so the
// node tests drive every branch without Electron. Never logs a value: the
// result carries a source and a reason, and the token itself.
// ASCII only.

"use strict";

const path = require("path");
const crypto = require("crypto");

const TOKEN_FILE = "shell-token.bin";
const TOKEN_BYTES = 32;
// base64url of 32 bytes is 43 chars; a legal X-RC-Token value is printable
// ASCII (ops/launcher/first_run.py valid_token, ./launcher readToken).
const TOKEN_RE = /^[A-Za-z0-9_-]{43}$/;
const MAX_CIPHER_BYTES = 4096;

function mintToken(randomBytes) {
  const rb = typeof randomBytes === "function" ? randomBytes : crypto.randomBytes;
  const buf = rb(TOKEN_BYTES);
  if (!buf || buf.length !== TOKEN_BYTES) {
    throw new Error("random source returned the wrong length");
  }
  return Buffer.from(buf).toString("base64url");
}

function validToken(t) {
  return typeof t === "string" && TOKEN_RE.test(t);
}

function encryptionAvailable(ss) {
  try {
    return !!(ss && typeof ss.isEncryptionAvailable === "function" && ss.isEncryptionAvailable() === true
      && typeof ss.encryptString === "function" && typeof ss.decryptString === "function");
  } catch (_e) {
    return false;
  }
}

function tokenPath(userDataDir) {
  return typeof userDataDir === "string" && path.isAbsolute(userDataDir) ? path.join(userDataDir, TOKEN_FILE) : null;
}

// The stored token, or null (absent, unreadable, too large, undecryptable,
// or not a token this module minted).
function readStored(ss, fsImpl, p) {
  let raw;
  try {
    const st = fsImpl.statSync(p);
    if (!st.isFile() || st.size > MAX_CIPHER_BYTES) {
      return null;
    }
    raw = fsImpl.readFileSync(p);
  } catch (_e) {
    return null;
  }
  let plain;
  try {
    plain = ss.decryptString(Buffer.from(raw));
  } catch (_e) {
    return null;
  }
  return validToken(plain) ? plain : null;
}

// Write the ciphertext atomically (tmp then rename). Returns true on success.
// The plaintext token never reaches fsImpl.
function writeStored(ss, fsImpl, p, token) {
  let cipher;
  try {
    cipher = ss.encryptString(token);
  } catch (_e) {
    return false;
  }
  if (!cipher || !cipher.length || Buffer.from(cipher).includes(Buffer.from(token, "ascii"))) {
    return false; // never persist anything that carries the plaintext.
  }
  const tmp = p + ".tmp";
  try {
    fsImpl.mkdirSync(path.dirname(p), { recursive: true });
    fsImpl.writeFileSync(tmp, Buffer.from(cipher), { mode: 0o600 });
    fsImpl.renameSync(tmp, p);
    return true;
  } catch (_e) {
    try {
      fsImpl.unlinkSync(tmp);
    } catch (_e2) {
      // nothing to clean up.
    }
    return false;
  }
}

// {token, source: "stored" | "minted" | "ephemeral", persisted, reason}.
// Never throws when the random source works.
function loadOrCreateShellToken(opts) {
  const o = opts && typeof opts === "object" ? opts : {};
  const ss = o.safeStorage;
  const fsImpl = o.fs || require("fs");
  const p = tokenPath(o.userDataDir);
  if (!encryptionAvailable(ss)) {
    return { token: mintToken(o.randomBytes), source: "ephemeral", persisted: false, reason: "safeStorage-unavailable" };
  }
  if (!p) {
    return { token: mintToken(o.randomBytes), source: "ephemeral", persisted: false, reason: "no-userData" };
  }
  const stored = readStored(ss, fsImpl, p);
  if (stored) {
    return { token: stored, source: "stored", persisted: true, reason: "ok" };
  }
  const token = mintToken(o.randomBytes);
  if (writeStored(ss, fsImpl, p, token)) {
    return { token, source: "minted", persisted: true, reason: "ok" };
  }
  return { token, source: "ephemeral", persisted: false, reason: "write-failed" };
}

module.exports = {
  TOKEN_FILE,
  TOKEN_BYTES,
  mintToken,
  validToken,
  encryptionAvailable,
  tokenPath,
  loadOrCreateShellToken,
};
