"use strict";
/**
 * The machine-wide GOVERNOR strip (FLEET-KIT v6, MAIN order 2026-10-04 2237,
 * section 4b): `Governor 2/7 - RC, CS - queue 1`.
 *
 * Source of truth: fleet_lanes.py (vendored at ops/fleet_kit/ by the kit
 * adoption). The governor is `governor_width` slots, <slot root>/0.lock ..
 * <width-1>.lock, on-disk compatible with ops/loop/slots.py; waiters file
 * tickets in the slot root's SIBLING `queue` directory.
 *
 * WIDTH (kit v25): the width is load_config()["governor_width"] from the
 * machine config ~/.fleet/lanes.json (FLEET_LANES_CONFIG names another file;
 * named empty = the defaults), an int in 1..32, default 3. configPath and
 * governorWidth mirror config_path / load_config / _valid for that one key;
 * the poller reads the file and passes `width` to governorFor. A fixed width
 * of 3 hid every holder in slot 3 and up once MAIN raised the width
 * (S144-T-973). Residual, by design: a holder at an index ABOVE a narrowed
 * width (the kit's _indices extra) is not shown, because the poller never
 * lists the slot root; and a governor_width written as a float (7.0), which
 * the kit rejects, reads as 7 here (JSON.parse cannot tell them apart).
 *
 * Mirrors, rule for rule:
 *   parseRecord <- fleet_lanes._parse (a UTF-8 BOM is accepted: python
 *                 json.loads on bytes decodes utf-8-sig; S144-T-974)
 *   slotState  <- fleet_lanes._slot_stale  (empty slot judged by mtime; past
 *                 2x stale_after always stale; else stale unless pid or
 *                 child_pid is live and not a start-time stranger)
 *   ticketLive <- fleet_lanes._ticket_live (empty ticket live inside the write
 *                 grace; heartbeat older than TICKET_HEARTBEAT_S is dead; else
 *                 a live, non-stranger pid)
 *   live       <- fleet_lanes._live / pid_alive / holder_is_a_stranger
 * Numbers in a payload are coerced as python coerces them (S144-T-975): `ts`
 * and `*_started` like float() (bool is 0/1, "nan" / "inf" / digit
 * underscores accepted, junk refused), a pid like int() (a float truncates,
 * "12.0" and "0x1F" are refused).
 *
 * LEAK RULE: a slot payload's `repo` is whatever the holder passed - RC's own
 * loop_controller passes repo=str(ROOT), a FULL PATH. repoLabel maps a path
 * to its roster CODE, passes a kit-shaped code (a letter, then up to 7
 * letters or digits) through, and renders anything else as "?" - never the
 * path.
 *
 * Pure and READ-ONLY: the texts, mtimes, clock (epoch SECONDS) and both
 * process probes arrive as parameters. Nothing here writes, reaps or unlinks.
 */

const path = require("path");

const GOVERNOR_WIDTH = 3; // fleet_lanes CONFIG_DEFAULTS["governor_width"]
const GOVERNOR_WIDTH_MIN = 1; // fleet_lanes CONFIG_BOUNDS["governor_width"]
const GOVERNOR_WIDTH_MAX = 32;
const CONFIG_ENV = "FLEET_LANES_CONFIG"; // fleet_lanes.CONFIG_ENV
const CONFIG_KEY = "governor_width";
const LANE_CAP_KEY = "lane_cap_max";
const LANE_CAP_MAX = 3; // fleet_lanes CONFIG_DEFAULTS["lane_cap_max"]
const LANE_CAP_MAX_LIMIT = 32; // fleet_lanes CONFIG_BOUNDS["lane_cap_max"] high
const DEFAULT_STALE_AFTER_S = 3.0 * 5400.0; // fleet_lanes.DEFAULT_STALE_AFTER
const HARD_STALE_MULTIPLE = 2.0;
const WRITE_GRACE_S = 30.0;
const TICKET_HEARTBEAT_S = 120.0;
const PID_IDENTITY_EPS_S = 1.0;
const TICKET_SUFFIX = ".ticket";
// A queue deeper than this is a defect, not a workload; the poller stops
// reading tickets past it so one runaway directory cannot grow a tick.
const MAX_TICKETS_READ = 32;
// governorLine bounds: the strip is one line in a small widget.
const MAX_COUNT = 9999;
const MAX_REPOS_SHOWN = 32;
const MAX_CODE_CHARS = 16;

const FREE = "FREE";
const RUNNING = "RUNNING";
const RECLAIMABLE = "RECLAIMABLE";

// python float() / int() string grammars: optional sign, digits with single
// underscores between them; float adds a fraction, an exponent, inf / nan.
const PY_DIGITS = "\\d(?:_?\\d)*";
const PY_FLOAT_RE = new RegExp(
  "^[+-]?(?:" + PY_DIGITS + "(?:\\.(?:" + PY_DIGITS + ")?)?|\\.(?:" + PY_DIGITS + "))(?:[eE][+-]?" + PY_DIGITS + ")?$"
);
const PY_FLOAT_SPECIAL_RE = /^([+-]?)(inf|infinity|nan)$/i;
const PY_INT_RE = new RegExp("^[+-]?" + PY_DIGITS + "$");
// fleet_lanes._CODE_RE, matched case-insensitively and printed upper-cased.
const CODE_RE = /^[A-Za-z][A-Za-z0-9]{0,7}$/;

function isObject(v) {
  return typeof v === "object" && v !== null && !Array.isArray(v);
}

function finiteOrNull(v) {
  const n = typeof v === "string" && v.trim() !== "" ? Number(v) : v;
  return typeof n === "number" && Number.isFinite(n) ? n : null;
}

/** python float(v) for a JSON value: a number (inf / nan possible), or null where float() raises. */
function pyFloat(v) {
  if (typeof v === "boolean") return v ? 1 : 0;
  if (typeof v === "number") return v;
  if (typeof v !== "string") return null;
  const s = v.trim();
  const special = PY_FLOAT_SPECIAL_RE.exec(s);
  if (special) {
    if (special[2].toLowerCase() === "nan") return NaN;
    return special[1] === "-" ? -Infinity : Infinity;
  }
  return PY_FLOAT_RE.test(s) ? Number(s.replace(/_/g, "")) : null;
}

/** python int(v) for a JSON value: a safe integer, or null where int() raises (or would overflow a pid). */
function pyInt(v) {
  let n = null;
  if (typeof v === "boolean") n = v ? 1 : 0;
  else if (typeof v === "number") n = Number.isFinite(v) ? Math.trunc(v) : null;
  else if (typeof v === "string" && PY_INT_RE.test(v.trim())) n = Number(v.trim().replace(/_/g, ""));
  return n !== null && Number.isSafeInteger(n) ? n : null;
}

function validWidth(v) {
  return typeof v === "number" && Number.isInteger(v) && v >= GOVERNOR_WIDTH_MIN && v <= GOVERNOR_WIDTH_MAX;
}

function safeCall(fn, arg, fallback) {
  if (typeof fn !== "function") return fallback;
  try {
    return fn(arg);
  } catch (_err) {
    return fallback;
  }
}

/** fleet_lanes._parse: the non-empty JSON object in a slot / ticket text, else null. */
function parseRecord(text) {
  if (typeof text !== "string") return null;
  const body = text.charCodeAt(0) === 0xfeff ? text.slice(1) : text;
  if (body.trim() === "") return null;
  try {
    const rec = JSON.parse(body);
    return isObject(rec) && Object.keys(rec).length > 0 ? rec : null;
  } catch (_err) {
    return null;
  }
}

/** fleet_lanes.governor_root: %ProgramData%/lw-loop/slots. null = no strip. */
function governorRoot(env) {
  const e = isObject(env) ? env : {};
  const base = e.ProgramData || e.PROGRAMDATA;
  if (typeof base !== "string" || base === "") return null;
  return path.join(base, "lw-loop", "slots");
}

/** fleet_lanes.queue_root: the slot root's sibling `queue` directory. null in, null out. */
function queueRoot(root) {
  if (typeof root !== "string" || root === "") return null;
  return path.join(path.dirname(root), "queue");
}

/**
 * fleet_lanes.config_path: FLEET_LANES_CONFIG names the file (quotes and
 * spaces stripped; named empty = null, the defaults), else
 * <home>/.fleet/lanes.json. null = read nothing, use the defaults.
 */
function configPath(env, home) {
  const e = isObject(env) ? env : {};
  if (CONFIG_ENV in e) {
    const raw = e[CONFIG_ENV];
    const v = (typeof raw === "string" ? raw : "").trim().replace(/^"+|"+$/g, "");
    return v === "" ? null : v;
  }
  if (typeof home !== "string" || home === "") return null;
  return path.join(home, ".fleet", "lanes.json");
}

/**
 * load_config()[key] from the config text for one of the kit's (int, 1, 32)
 * keys: an ASCII JSON object whose `key` is an int in 1..32 (never a bool),
 * else `dflt`. Both governor_width and lane_cap_max share these bounds
 * (fleet_lanes CONFIG_BOUNDS).
 */
function configInt(text, key, dflt) {
  // The kit decodes the file as ASCII; any other byte (a BOM too) = defaults.
  if (typeof text !== "string" || /[^\x00-\x7f]/.test(text)) return dflt;
  let doc = null;
  try {
    doc = JSON.parse(text);
  } catch (_err) {
    return dflt;
  }
  if (!isObject(doc) || !Object.prototype.hasOwnProperty.call(doc, key)) return dflt;
  return validWidth(doc[key]) ? doc[key] : dflt;
}

/** load_config()["governor_width"]: an int in 1..32, else the default 3. */
function governorWidth(text) {
  return configInt(text, CONFIG_KEY, GOVERNOR_WIDTH);
}

/**
 * load_config()["lane_cap_max"] (kit v25; S144-T-1276): the per-tree lane cap
 * ceiling that lanes.lane_cap() returns, an int in 1..32, else the default 3.
 * The poller reads it from the SAME config text as the governor width, so a
 * lane held at index 3 and up (lanes/<i>.lock) is read and shown.
 */
function laneCapMax(text) {
  return configInt(text, LANE_CAP_KEY, LANE_CAP_MAX);
}

/** The named slot files 0.lock .. <width-1>.lock; a junk width is the default 3. */
function slotNames(width) {
  const w = validWidth(width) ? width : GOVERNOR_WIDTH;
  const out = [];
  for (let i = 0; i < w; i += 1) out.push(i + ".lock");
  return out;
}

const SLOT_NAMES = slotNames(GOVERNOR_WIDTH);

/** holder_is_a_stranger: true only when the live pid is PROVABLY not the recorded process. */
function stranger(pid, started, o) {
  const want = pyFloat(started);
  if (want === null) return false;
  const actual = finiteOrNull(safeCall(o.procStarted, pid, null));
  if (actual === null) return false;
  return Math.abs(actual - want) > PID_IDENTITY_EPS_S; // NaN never compares past it
}

/** fleet_lanes._live: a truthy pid, alive, and not provably a reused pid. */
function live(pid, started, o) {
  const p = pyInt(pid);
  if (p === null || p <= 0) return false;
  // A pid we cannot query counts as ALIVE (wait rather than double-book).
  if (safeCall(o.pidAlive, p, true) === false) return false;
  return !stranger(p, started, o);
}

/** slotState({ text, mtimeS, now, pidAlive, procStarted, staleAfterS }) -> FREE|RUNNING|RECLAIMABLE */
function slotState(opts) {
  const o = isObject(opts) ? opts : {};
  if (typeof o.text !== "string") return FREE;
  const now = finiteOrNull(o.now);
  const sa = o.staleAfterS;
  const staleAfter = typeof sa === "number" && Number.isFinite(sa) && sa > 0 ? sa : DEFAULT_STALE_AFTER_S;
  const rec = parseRecord(o.text);
  if (rec === null) {
    const mt = finiteOrNull(o.mtimeS);
    if (mt === null || now === null) return RECLAIMABLE;
    return now - mt > staleAfter ? RECLAIMABLE : RUNNING;
  }
  const ts = pyFloat(Object.prototype.hasOwnProperty.call(rec, "ts") ? rec.ts : 0);
  // python: float(None / junk) raises -> age inf; a nan age is never past the ceiling.
  const age = ts === null || now === null ? Infinity : now - ts;
  if (age > staleAfter * HARD_STALE_MULTIPLE) return RECLAIMABLE;
  const pid = Object.prototype.hasOwnProperty.call(rec, "pid") ? rec.pid : 0;
  const child = Object.prototype.hasOwnProperty.call(rec, "child_pid") ? rec.child_pid : 0;
  if (live(pid, rec.pid_started, o) || live(child, rec.child_started, o)) return RUNNING;
  return RECLAIMABLE;
}

/** ticketLive({ text, mtimeS, now, pidAlive, procStarted }) -> boolean */
function ticketLive(opts) {
  const o = isObject(opts) ? opts : {};
  const beat = finiteOrNull(o.mtimeS);
  const now = finiteOrNull(o.now);
  if (beat === null || now === null) return false;
  const rec = parseRecord(o.text);
  if (rec === null) return now - beat <= WRITE_GRACE_S;
  if (now - beat > TICKET_HEARTBEAT_S) return false;
  return live(Object.prototype.hasOwnProperty.call(rec, "pid") ? rec.pid : 0, rec.pid_started, o);
}

function normPath(p) {
  return String(p).replace(/\//g, "\\").replace(/\\+$/, "").toLowerCase();
}

/**
 * The CODE to print for a slot's `repo` field. A roster root (any case, any
 * separator, trailing separator or not) maps to its code; a kit-shaped code
 * (a letter, then up to 7 letters or digits) passes through upper-cased;
 * anything else is "?".
 */
function repoLabel(repo, roster) {
  if (typeof repo !== "string" || repo.trim() === "") return "?";
  const r = repo.trim();
  const list = Array.isArray(roster) ? roster : [];
  for (const entry of list) {
    if (!isObject(entry) || typeof entry.code !== "string") continue;
    if (entry.code.toUpperCase() === r.toUpperCase()) return entry.code;
    if (typeof entry.root !== "string") continue;
    const root = normPath(entry.root);
    // A root that normalises to nothing ("\\", "/") names no checkout.
    if (root !== "" && root === normPath(r)) return entry.code;
  }
  if (CODE_RE.test(r)) return r.toUpperCase();
  return "?";
}

/**
 * governorFor({ width, slots: [{text, mtimeS}] x width, tickets: [{text, mtimeS}],
 *               roster, now, pidAlive, procStarted })
 * -> { width, held, stale, repos: [code per RUNNING slot, slot order], queue }
 * width = the governorWidth() of the machine config; absent or junk = 3.
 */
function governorFor(opts) {
  const o = isObject(opts) ? opts : {};
  const width = validWidth(o.width) ? o.width : GOVERNOR_WIDTH;
  const slots = Array.isArray(o.slots) ? o.slots : [];
  const out = { width: width, held: 0, stale: 0, repos: [], queue: 0 };
  for (let i = 0; i < width; i += 1) {
    const s = isObject(slots[i]) ? slots[i] : {};
    const state = slotState(Object.assign({}, o, { text: s.text, mtimeS: s.mtimeS }));
    if (state === RUNNING) {
      out.held += 1;
      const rec = parseRecord(s.text);
      out.repos.push(repoLabel(rec === null ? null : rec.repo, o.roster));
    } else if (state === RECLAIMABLE) {
      out.stale += 1;
    }
  }
  const tickets = Array.isArray(o.tickets) ? o.tickets : [];
  for (const t of tickets) {
    if (!isObject(t)) continue;
    if (ticketLive(Object.assign({}, o, { text: t.text, mtimeS: t.mtimeS }))) out.queue += 1;
  }
  return out;
}

/** A whole, non-negative count for the strip, capped at MAX_COUNT. */
function count(v) {
  const n = finiteOrNull(v);
  return n === null || n < 0 ? 0 : Math.min(MAX_COUNT, Math.floor(n));
}

/** `Governor 2/7 - RC, CS - queue 1[ - N stale]`, alarm on a stale slot. null in, null out. */
function governorLine(g) {
  if (!isObject(g)) return null;
  const width = validWidth(g.width) ? g.width : GOVERNOR_WIDTH;
  const held = count(g.held);
  const stale = count(g.stale);
  const queue = count(g.queue);
  const repos = Array.isArray(g.repos)
    ? g.repos
      .filter((c) => typeof c === "string")
      .map((c) => c.replace(/[^\x20-\x7e]/g, "").trim().slice(0, MAX_CODE_CHARS))
      .filter((c) => c !== "")
      .slice(0, MAX_REPOS_SHOWN)
    : [];
  const parts = [`Governor ${held}/${width}`];
  if (repos.length > 0) parts.push(repos.join(", "));
  parts.push(`queue ${queue}`);
  if (stale > 0) parts.push(`${stale} stale`);
  return { text: parts.join(" - "), alarm: stale > 0 };
}

module.exports = {
  GOVERNOR_WIDTH,
  GOVERNOR_WIDTH_MAX,
  CONFIG_ENV,
  SLOT_NAMES,
  DEFAULT_STALE_AFTER_S,
  TICKET_HEARTBEAT_S,
  TICKET_SUFFIX,
  MAX_TICKETS_READ,
  governorRoot,
  queueRoot,
  configPath,
  governorWidth,
  LANE_CAP_MAX,
  LANE_CAP_MAX_LIMIT,
  laneCapMax,
  slotNames,
  parseRecord,
  slotState,
  ticketLive,
  repoLabel,
  governorFor,
  governorLine,
};
