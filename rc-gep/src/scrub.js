// rc-gep/src/scrub.js
//
// PURE module. The SINGLE choke point every GEP event passes through before it
// leaves the companion. Three jobs, all security-critical:
//
//   (a) DROP augment data entirely. RC must never receive, store or forward
//       augment / augment-select / picked_augment / god_* fields (operator
//       rule, s182). Dropped means the KEY is removed, not zeroed.
//
//   (b) FORWARD ONLY KEYS LISTED IN INFO_MAP (RM-2161, docs/AMBERSTONE_PUBLIC_APP.md
//       2a RULING A). An info update leaves the companion only if its
//       "<feature>.<key>" is an INFO_MAP key; scrubInfoUpdate returns null for
//       anything else (the opponent roster, an unknown key, a malformed shape),
//       so an opponent field folded into another feature cannot leak.
//
//   (c) REDACT session secrets. Tokens, jwt, puuid, encryption keys and the
//       LCU auth token / port values are replaced with the REDACTED sentinel
//       so they never reach RC's loopback endpoint or the local spool.
//
// Invariants the unit tests pin hard:
//   - scrub is PURE: it never mutates its input, returns a fresh structure.
//   - An ABSENT field stays absent. scrub never invents a key and never
//     coerces a missing array (e.g. traits) into 0 or []. An empty array that
//     WAS present stays an empty array.
//   - Nested objects and arrays are walked down to MAX_DEPTH containers. A
//     subtree past that depth, or one that cycles back to an ancestor, is
//     replaced by REDACTED (fail closed), and so is a value whose getter or
//     Proxy trap throws: scrub never throws (S144-T-2784). scrubInfoUpdate
//     never throws either; an unreadable update forwards nothing (S144-T-2785).
//   - A string that is a JSON object or array (classic GEP sends info values
//     as JSON strings) is parsed, scrubbed the same way and re-serialised, so
//     augment keys and secrets inside it are caught too. A string with
//     nothing to scrub, or that is not JSON, is returned byte for byte
//     (S144-T-2782).
//   - Every key is copied as an OWN property, "__proto__" included; the copy
//     never gets a foreign prototype (S144-T-2783).
//
// ASCII only. No em/en dashes, no smart quotes.

"use strict";

import { INFO_MAP } from "./features.js";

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

// Containers deeper than this are cut to REDACTED. GEP payloads are a few
// levels deep; the cap only exists so a hostile or broken payload cannot blow
// the stack out of the GEP handler.
export const MAX_DEPTH = 64;

// Own data property, so a "__proto__" key is copied as a key and never sets
// the prototype of the fresh copy.
function defineOwn(out, key, value) {
  Object.defineProperty(out, key, {
    value,
    writable: true,
    enumerable: true,
    configurable: true,
  });
}

// A string whose first non-blank character opens a JSON object or array.
function looksLikeJsonContainer(str) {
  const t = str.trimStart();
  return t.startsWith("{") || t.startsWith("[");
}

// Scrub a JSON-string value. Not JSON (SyntaxError): returned unchanged, since
// no JSON reader can see a field in it either. Any other parse failure (a
// nesting RangeError) fails closed to REDACTED. Nothing scrubbed: the original
// string is returned byte for byte.
function scrubJsonString(str, depth, ancestors) {
  let parsed;
  try {
    parsed = JSON.parse(str);
  } catch (err) {
    return err instanceof SyntaxError ? str : REDACTED;
  }
  const cleaned = scrubValue(parsed, depth, ancestors);
  if (cleaned === REDACTED) return REDACTED;
  let before;
  let after;
  try {
    before = JSON.stringify(parsed);
    after = JSON.stringify(cleaned);
  } catch {
    return REDACTED;
  }
  return before === after ? str : after;
}

// depth = containers already entered above value; ancestors = the containers
// on the current path (cycle check). A shared, non-cyclic subtree is copied
// each time it appears.
function scrubValue(value, depth, ancestors) {
  if (typeof value === "string") {
    return looksLikeJsonContainer(value) ? scrubJsonString(value, depth, ancestors) : value;
  }
  if (value === null || typeof value !== "object") {
    // Primitive (number / boolean / null / undefined / bigint / symbol).
    return value;
  }
  if (depth >= MAX_DEPTH || ancestors.has(value)) return REDACTED;
  ancestors.add(value);
  try {
    if (Array.isArray(value)) {
      // Preserve an empty array as an empty array; scrub each element.
      return value.map((v) => scrubValue(v, depth + 1, ancestors));
    }
    const out = {};
    for (const key of Object.keys(value)) {
      if (isAugmentKey(key)) {
        // DROP: do not copy the key at all.
        continue;
      }
      if (isSecretKey(key)) {
        defineOwn(out, key, REDACTED);
        continue;
      }
      let child;
      try {
        child = value[key];
      } catch {
        // A throwing getter: the value is unreadable, so it is cut.
        defineOwn(out, key, REDACTED);
        continue;
      }
      defineOwn(out, key, scrubValue(child, depth + 1, ancestors));
    }
    return out;
  } catch {
    // An exotic object (a Proxy whose ownKeys or get trap throws): fail
    // closed on the whole container rather than throw out of the handler.
    return REDACTED;
  } finally {
    ancestors.delete(value);
  }
}

// scrub(event) -> a fresh, scrubbed deep copy of event. A primitive is returned
// unchanged and a string by the JSON-string rule above; scrub never throws.
export function scrub(event) {
  return scrubValue(event, 0, new Set());
}

// The update's { feature, key } when "<feature>.<key>" is an INFO_MAP key, else
// null. Each field is read ONCE, so a getter cannot pass the check with one
// value and be copied with another, and any throw (a revoked Proxy, a
// throwing getter) reads as "not forwardable" (S144-T-2785).
// Own-property check: "constructor.prototype" and friends are never allowed.
function infoName(event) {
  try {
    if (event === null || typeof event !== "object" || Array.isArray(event)) return null;
    const feature = event.feature;
    const key = event.key;
    if (typeof feature !== "string" || typeof key !== "string") return null;
    return Object.prototype.hasOwnProperty.call(INFO_MAP, feature + "." + key)
      ? { feature, key }
      : null;
  } catch {
    return null;
  }
}

// True only for an info update whose "<feature>.<key>" is an INFO_MAP key.
export function isForwardableInfo(event) {
  return infoName(event) !== null;
}

// scrubInfoUpdate(event) -> the scrubbed copy, or null when the update's
// feature.key is not an INFO_MAP key or the event cannot be read (the caller
// must then forward nothing). Never throws.
export function scrubInfoUpdate(event) {
  const name = infoName(event);
  if (name === null) return null;
  const out = scrubValue(event, 0, new Set());
  if (out === null || typeof out !== "object" || Array.isArray(out)) return null;
  // "key" is the generic secret-name match, but here it is the GEP info key,
  // already proven to be an INFO_MAP name: keep it so RC can read the update.
  // Both come from the single read the check used.
  defineOwn(out, "feature", name.feature);
  defineOwn(out, "key", name.key);
  return out;
}

// Exposed for tests and for callers that want to check a single key.
export const _internals = Object.freeze({
  isAugmentKey,
  isSecretKey,
});
