// rc-shell/src/redact.js
//
// REL-3 log redaction for the shell (ADR-021 D4 "keys and tokens redacted in
// every log", s185 C43). The JS twin of core/log_scrub.py redact_secrets:
//   - an Anthropic key (sk-ant-...) and a Riot key (RGAPI-...);
//   - the value of a header- or env-shaped credential (X-RC-Token,
//     X-Riot-Token, X-Api-Key, Authorization, ANTHROPIC_API_KEY,
//     RIOT_API_KEY, RC_DASH_TOKEN, RC_VISION_TOKEN, RC_SHELL_TOKEN), with an
//     optional auth scheme (Bearer, Basic, ...);
//   - a bare "Bearer <value>";
//   - every KNOWN secret value the caller names (the shell token), wherever it
//     appears.
// installConsoleRedaction wraps console.log / info / warn / error / debug so
// every string argument (and the message of an Error) is redacted before it
// is printed. Idempotent. ASCII only.

"use strict";

const REDACTED = "[redacted]";
const HEADER_NAMES = "x-rc-token|x-riot-token|x-api-key|authorization|anthropic_api_key|riot_api_key|rc_dash_token|rc_vision_token|rc_shell_token";
const HEADER_RE = new RegExp(
  "(" + HEADER_NAMES + ")" +
  "(\\\\?[\"']?[ \\t]*[:=][ \\t]*(?:\\\\?[\"'])?)" +
  "((?:bearer|basic|token|digest|negotiate|apikey)[ \\t]+)?" +
  "[^\\s\"',;{}()\\\\]+",
  "gi");
const BEARER_RE = /\b(bearer)([ \t]+)[A-Za-z0-9._~+/=-]{8,}/gi;
const KEY_RES = [
  [/sk-ant-[A-Za-z0-9_-]{8,}/g, "sk-ant-" + REDACTED],
  [/RGAPI-[A-Za-z0-9-]{8,}/g, "RGAPI-" + REDACTED],
];
// A known value shorter than this is not redacted literally (it would eat
// ordinary words); every shell secret is far longer.
const MIN_LITERAL = 16;
const WRAPPED = Symbol.for("amberstone.redact.wrapped");
const METHODS = ["log", "info", "warn", "error", "debug"];

function escapeRe(s) {
  return s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

function redactSecrets(text, known) {
  if (typeof text !== "string") {
    return text;
  }
  let out = text;
  const values = Array.isArray(known) ? known : [];
  for (const v of values) {
    if (typeof v === "string" && v.length >= MIN_LITERAL) {
      out = out.replace(new RegExp(escapeRe(v), "g"), REDACTED);
    }
  }
  out = out.replace(HEADER_RE, (_m, name, sep, scheme) => name + sep + (scheme || "") + REDACTED);
  out = out.replace(BEARER_RE, (m, word, gap) => (m.slice(word.length + gap.length) === REDACTED ? m : word + gap + REDACTED));
  for (const [re, marker] of KEY_RES) {
    out = out.replace(re, marker);
  }
  return out;
}

function redactArg(arg, known) {
  if (typeof arg === "string") {
    return redactSecrets(arg, known);
  }
  if (arg instanceof Error) {
    const text = typeof arg.stack === "string" && arg.stack ? arg.stack : arg.name + ": " + String(arg.message);
    return redactSecrets(text, known);
  }
  return arg;
}

// Wrap the console's printing methods. getKnown() returns the current known
// secret values (it is called per line, so a token minted after install is
// covered). Returns the console.
function installConsoleRedaction(con, getKnown) {
  const c = con && typeof con === "object" ? con : null;
  if (!c || c[WRAPPED]) {
    return c;
  }
  const known = typeof getKnown === "function" ? getKnown : () => [];
  for (const m of METHODS) {
    const orig = c[m];
    if (typeof orig !== "function") {
      continue;
    }
    c[m] = function redactedConsole(...args) {
      let k;
      try {
        k = known();
      } catch (_e) {
        k = [];
      }
      return orig.apply(c, args.map((a) => redactArg(a, k)));
    };
  }
  Object.defineProperty(c, WRAPPED, { value: true });
  return c;
}

module.exports = {
  REDACTED,
  redactSecrets,
  installConsoleRedaction,
};
