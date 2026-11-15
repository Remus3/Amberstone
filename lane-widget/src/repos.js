"use strict";
/**
 * Resolve the repo roster the widget observes.
 *
 * Pure: the clock and every filesystem read arrive as parameters. No electron,
 * no top-level IO, no writes ever - this widget is a READ-ONLY observer.
 *
 * LEAK RULE. Sibling identity is host CONFIG, never repo content. It is read at
 * runtime from the gitignored ops/moon_sync_repos.json and rendered as the
 * participant CODE only. A checkout directory BASENAME is itself a sibling
 * name, so an unmapped root gets a POSITIONAL placeholder instead - see
 * `codeFor`. Mirrors the intent of `code_for` in tools/moon_sync_poller.py,
 * whose own comment says "leaf name is NEVER used".
 *
 * Schema, from tracked ops/moon_sync_repos.example.json:
 *   { repos: ["<abs path>", ...], participants: { "<CODE>": "<abs path>" },
 *     roster: { "<CODE>": { display, order, tick_s, attended_only } } }
 * `roster` is optional and additive - `participants` keeps its code->path
 * string shape because the inbox responder reads it too.
 * RC_MOON_SYNC_REPOS (os.pathsep separated) OVERRIDES the file -
 * `_load_repo_roots` in tools/moon_sync_poller.py.
 */

// <rcRoot>/ops/moon_sync_repos.json
const REPO_CONFIG_REL = ["ops", "moon_sync_repos.json"];

// os.pathsep on win32. `_load_repo_roots` in tools/moon_sync_poller.py splits
// on os.pathsep.
const PATH_DELIM = ";";

const SELF_CODE = "RC";

function isObject(v) {
  return typeof v === "object" && v !== null && !Array.isArray(v);
}

/** Join with whichever separator the root already uses - no path module, so
 *  a POSIX test run produces the same string a Windows one does. */
function joinPath(root, ...parts) {
  const base = String(root === undefined || root === null ? "" : root);
  const sep = base.indexOf("\\") >= 0 || /^[A-Za-z]:$/.test(base) ? "\\" : "/";
  const trimmed = base.replace(/[\\/]+$/, "");
  const tail = parts
    .map((p) => String(p === undefined || p === null ? "" : p).replace(/^[\\/]+|[\\/]+$/g, ""))
    .filter((p) => p.length > 0);
  if (tail.length === 0) return trimmed;
  return [trimmed, ...tail].join(sep);
}

/**
 * The comparison form of a repo root. Case and separators differ freely between
 * the config, an env override and a Path round trip - mirrors
 * `_norm_root` in tools/moon_sync_poller.py.
 */
function normRoot(path) {
  if (typeof path !== "string") return "";
  const unified = path.replace(/\//g, "\\").replace(/\\+/g, "\\");
  return unified.replace(/\\+$/, "").toLowerCase();
}

function readJson(readFile, absPath) {
  if (typeof readFile !== "function") return null;
  let raw;
  try {
    raw = readFile(absPath);
  } catch (_err) {
    return null; // fail soft - a missing or unreadable config is not an error
  }
  if (typeof raw !== "string" || raw.trim() === "") return null;
  let blob;
  try {
    blob = JSON.parse(raw);
  } catch (_err) {
    return null;
  }
  return isObject(blob) ? blob : null;
}

/** { normalised root -> CODE }. Non-string values are ignored. */
function participantsOf(blob) {
  const map = new Map();
  if (!isObject(blob) || !isObject(blob.participants)) return map;
  for (const [code, path] of Object.entries(blob.participants)) {
    if (typeof path !== "string" || path.trim() === "") continue;
    if (typeof code !== "string" || code.trim() === "") continue;
    map.set(normRoot(path), code);
  }
  return map;
}

function rootsFromEnv(env) {
  if (!isObject(env) && typeof env !== "function") return null;
  const raw = env.RC_MOON_SYNC_REPOS;
  if (typeof raw !== "string") return null;
  const parts = raw.split(PATH_DELIM).map((p) => p.trim()).filter((p) => p !== "");
  return parts.length > 0 ? parts : null;
}

function rootsFromBlob(blob) {
  if (!isObject(blob) || !Array.isArray(blob.repos)) return [];
  return blob.repos
    .filter((p) => typeof p === "string" && p.trim() !== "")
    .map((p) => p.trim());
}

/**
 * The rendered code for a root.
 *
 * A participant match wins. Otherwise the code is the POSITIONAL string
 * "REPO-<n>" where n is the 1-based roster index - never the directory
 * basename, which would leak a sibling name onto a rendered surface.
 */
function codeFor(root, participants, index) {
  const mapped = participants.get(normRoot(root));
  if (typeof mapped === "string" && mapped.trim() !== "") return mapped;
  return index === 0 ? SELF_CODE : `REPO-${index + 1}`;
}

// A display name is operator config rendered as a row title. Capped so one
// config typo cannot push the row past the panel width.
const MAX_DISPLAY_CHARS = 32;

/**
 * { CODE -> { display, order, tickS, attendedOnly } } from the optional
 * "roster" key. Every field is optional and every junk shape is ignored.
 *
 *   roster: { "<CODE>": { "display": "<name>", "order": <n>,
 *                         "tick_s": <seconds>, "attended_only": true } }
 *
 * Display names are sibling NAMES, so they live only in the gitignored file.
 */
function rosterOf(blob) {
  const map = new Map();
  if (!isObject(blob) || !isObject(blob.roster)) return map;
  for (const [code, rec] of Object.entries(blob.roster)) {
    if (typeof code !== "string" || code.trim() === "" || !isObject(rec)) continue;
    const display = typeof rec.display === "string" ? rec.display.trim().slice(0, MAX_DISPLAY_CHARS).trim() : "";
    const order = typeof rec.order === "number" && Number.isFinite(rec.order) ? rec.order : null;
    const tick = typeof rec.tick_s === "number" && Number.isFinite(rec.tick_s) && rec.tick_s > 0
      ? rec.tick_s
      : null;
    map.set(code, {
      display: display === "" ? null : display,
      order,
      tickS: tick,
      attendedOnly: rec.attended_only === true,
    });
  }
  return map;
}

/** { CODE -> raw path } - the inverse view of participantsOf. */
function participantPaths(blob) {
  const map = new Map();
  if (!isObject(blob) || !isObject(blob.participants)) return map;
  for (const [code, path] of Object.entries(blob.participants)) {
    if (typeof path !== "string" || path.trim() === "") continue;
    map.set(code, path.trim());
  }
  return map;
}

function decorate(entry, roster) {
  const rec = roster.get(entry.code) || null;
  return Object.assign(entry, {
    display: rec && rec.display ? rec.display : entry.code,
    order: rec ? rec.order : null,
    attendedOnly: rec ? rec.attendedOnly : false,
    tickS: rec ? rec.tickS : null,
    noLane: typeof entry.root !== "string",
  });
}

/**
 * resolveRepos({ rcRoot, env, readFile })
 *   -> [ { code, root, isSelf, display, order, attendedOnly, tickS, noLane } ]
 *
 * readFile: (absPath) => string | null   (null on any error - fail soft)
 *
 * RC is ALWAYS index 0. A missing or corrupt config yields RC only, which is
 * the CORRECT fresh-clone answer and not an error. Total: every junk shape
 * returns at least the RC row rather than throwing.
 *
 * A code named in "roster" but absent from the polled roots is APPENDED, so
 * the ALL tab can give every rostered repo a row: at its participants path if
 * it has one, otherwise root-less (root null, noLane true - nothing is read).
 * Display order is NOT applied here; model.js sorts its per-repo rows by
 * `order`, which keeps RC-at-index-0 true for every existing caller.
 */
function resolveRepos(opts) {
  const o = isObject(opts) ? opts : {};
  const rcRoot = typeof o.rcRoot === "string" ? o.rcRoot : "";
  const env = isObject(o.env) ? o.env : {};
  const readFile = o.readFile;

  const blob = readJson(readFile, joinPath(rcRoot, ...REPO_CONFIG_REL));
  const participants = participantsOf(blob);

  // The env override replaces the FILE's repo list, but the participants map
  // is still the only place a code can come from, so it is read either way.
  const extra = rootsFromEnv(env) || rootsFromBlob(blob);

  const out = [];
  const seen = new Set();

  const rcKey = normRoot(rcRoot);
  seen.add(rcKey);
  out.push({ code: codeFor(rcRoot, participants, 0), root: rcRoot, isSelf: true });

  for (const root of extra) {
    const key = normRoot(root);
    if (seen.has(key)) continue; // dedupe, and RC is never re-added
    seen.add(key);
    out.push({ code: codeFor(root, participants, out.length), root, isSelf: false });
  }

  const roster = rosterOf(blob);
  const paths = participantPaths(blob);
  const codes = new Set(out.map((r) => r.code));
  for (const code of roster.keys()) {
    if (codes.has(code)) continue;
    codes.add(code);
    const path = paths.get(code);
    const key = typeof path === "string" ? normRoot(path) : null;
    const root = key !== null && !seen.has(key) ? path : null;
    if (key !== null) seen.add(key);
    out.push({ code, root, isSelf: false });
  }
  return out.map((entry) => decorate(entry, roster));
}

const DEFAULT_PROBE_S = 300;

/**
 * resolveAccounts({ rcRoot, env, readFile })
 *   -> { stateFile, probeS, roles: [ { account_uuid, role } ] } | null
 *
 * The optional, additive "accounts" key of the same gitignored roster file,
 * read by the ACCOUNTS strip (src/accounts.js):
 *
 *   accounts: { "state_file": "<abs path to the proxy's state file>",
 *               "probe_s": <the proxy's quota probe interval, seconds>,
 *               "roles": [ { "account_uuid": "<id>", "role": "Headless" } ] }
 *
 * The path and the account ids are host config and identifiers, so they live
 * ONLY in the gitignored file; nothing here ever renders them. null (strip
 * off) when the key or its state_file is absent - a fresh clone has neither.
 */
function resolveAccounts(opts) {
  const o = isObject(opts) ? opts : {};
  const rcRoot = typeof o.rcRoot === "string" ? o.rcRoot : "";
  const blob = readJson(o.readFile, joinPath(rcRoot, ...REPO_CONFIG_REL));
  const acc = isObject(blob) && isObject(blob.accounts) ? blob.accounts : null;
  if (acc === null) return null;
  const stateFile = typeof acc.state_file === "string" ? acc.state_file.trim() : "";
  if (stateFile === "") return null;
  const probe = acc.probe_s;
  const probeS = typeof probe === "number" && Number.isFinite(probe) && probe > 0 ? probe : DEFAULT_PROBE_S;
  const roles = (Array.isArray(acc.roles) ? acc.roles : [])
    .filter((r) => isObject(r) && typeof r.account_uuid === "string" && r.account_uuid.trim() !== "" &&
      typeof r.role === "string" && r.role.trim() !== "")
    .map((r) => ({ account_uuid: r.account_uuid.trim(), role: r.role.trim() }));
  return { stateFile, probeS, roles };
}

module.exports = {
  resolveAccounts,
  REPO_CONFIG_REL,
  PATH_DELIM,
  SELF_CODE,
  joinPath,
  normRoot,
  codeFor,
  resolveRepos,
};
