// rc-gep/src/scrub.js
//
// PURE module. The SINGLE choke point every GEP event passes through before it
// leaves the companion. Two jobs, both security-critical:
//
//   (a) DROP augment data entirely. RC must never receive, store or forward
//       augment / augment-select / picked_augment / god_* fields (operator
//       rule, s182). Dropped means the KEY is removed, not zeroed.
//
//   (b) REDACT session secrets. Tokens, jwt, puuid, encryption keys and the
//       LCU auth token / port values are replaced with the REDACTED sentinel
//       so they never reach RC's loopback endpoint or the local spool.
//
// Invariants the unit tests pin hard:
//   - scrub is PURE: it never mutates its input, returns a fresh structure.
//   - An ABSENT field stays absent. scrub never invents a key and never
//     coerces a missing array (e.g. traits) into 0 or []. An empty array that
//     WAS present stays an empty array.
//   - Nested objects and arrays are walked to any depth.
//
// ASCII only. No em/en dashes, no smart quotes.

"use strict";

export const REDACTED = "[REDACTED]";

// A key is augment data (drop it) if its lowercased form mentions "augment" or
// starts with the god_ reroll-augment prefix. There is no legitimate TFT field
// RC consumes that contains the substring "augment", so a broad match is safe
// and is the intended catch-all for a renamed future GEP augment field.
function isAugmentKey(key) {
  const k = String(key).toLowerCase();
  return k.includes("augment") || k.startsWith("god_");
}

// A key names a session secret (redact its value). Matches tokens, jwt, puuid,
// passwords, generic secrets, encryption keys, credentials, api keys, bare
// auth/authorization, and the LCU port (port, lcu_port, app_port) and pid.
const SECRET_SUBSTRINGS = [
  "token",
  "jwt",
  "puuid",
  "password",
  "secret",
  "encryption",
  "credential",
  "apikey",
  "api_key",
  "api-key",
];
const SECRET_EXACT = new Set([
  "key",
  "auth",
  "authorization",
  "pid",
  "pw",
]);
// LCU port family: port, lcu_port, app_port, appport, etc. Anchored so it does
// NOT hit report / support / teleport.
const PORT_RE = /(^|_)port$/;

function isSecretKey(key) {
  const k = String(key).toLowerCase();
  if (SECRET_EXACT.has(k)) return true;
  if (PORT_RE.test(k)) return true;
  for (const s of SECRET_SUBSTRINGS) {
    if (k.includes(s)) return true;
  }
  return false;
}

function scrubValue(value) {
  if (Array.isArray(value)) {
    // Preserve an empty array as an empty array; scrub each element.
    return value.map((v) => scrubValue(v));
  }
  if (value !== null && typeof value === "object") {
    const out = {};
    for (const key of Object.keys(value)) {
      if (isAugmentKey(key)) {
        // DROP: do not copy the key at all.
        continue;
      }
      if (isSecretKey(key)) {
        out[key] = REDACTED;
        continue;
      }
      out[key] = scrubValue(value[key]);
    }
    return out;
  }
  // Primitive (string / number / boolean / null / undefined) passes through.
  return value;
}

// scrub(event) -> a fresh, scrubbed deep copy of event. Non-object input is
// returned unchanged (after the same primitive rule), so a stray string event
// cannot throw.
export function scrub(event) {
  return scrubValue(event);
}

// Exposed for tests and for callers that want to check a single key.
export const _internals = Object.freeze({
  isAugmentKey,
  isSecretKey,
});
