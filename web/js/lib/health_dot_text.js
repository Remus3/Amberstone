// web/js/lib/health_dot_text.js
//
// S144-U-829: the footer health dot's tooltip in words.
//
// The dot (web/js/main.js rcAuditUiEnhancements -> refreshHealth) paints the
// /api/health/all rollup (dashboard/routes_state.py _serve_health_all). Its
// tooltip used to be built inline from the raw keys, with "?" for every
// value it did not find:
//   "RC ? (pid ?)"
//   "supervisor pid ? . run_id ? . no-lock"
//   "vision down" / "DS engine DOWN" / "cost $0.00 . ok"
//   "unmeasured: daemon_slayer, rc_fatal"
// so a sub-probe that errored read as a confident value: an unreadable
// supervisor lock file said "no-lock", a cost probe that raised said
// "cost $0.00 . ok", an absent vision block said "vision down". The verdict
// itself was colour only (green / yellow / red), with no words.
//
// healthDotView(j) returns {cls, lines}:
// - cls: the dot class, "green" | "yellow" | "red", or "unknown" (the Y-13
//   hollow ring) when the answer carries no recognised status;
// - lines: the tooltip, verdict first, then one short line per sub-probe.
//   A block that is absent, empty or carries an "error" reads "not read",
//   never a "?" or a default; so does an RC, vision or Daemon Slayer block
//   whose "alive" is not true or false. A field of the wrong type is
//   dropped, never coerced to a number or painted as it came. Lines stay at
//   six words or fewer where they can, because the app tooltip wraps every
//   six words (main.js wrapSixWords).
// healthDotText(j) is the lines joined by "\n".
//
// Pinned by web/js/lib/health_dot_text.test.mjs and
// tests/snapshot_panels/test_health_dot_words_s144u829.py.

const _VERDICT = Object.freeze({
  green: "Health: all checks passed",
  yellow: "Health: needs a look",
  red: "Health: RC or vision failed",
  unknown: "Health: not measured",
});

// Y-13 sub-probe keys (routes_state.py _HEALTH_SUBPROBES) in words.
const _PROBE_WORDS = Object.freeze({
  vision: "vision",
  daemon_slayer: "Daemon Slayer",
  supervisor: "supervisor",
  cost: "Claude cost",
  agent6: "audit agent",
  rc_fatal: "RC crash record",
});

function _obj(v) {
  return v && typeof v === "object" && !Array.isArray(v) ? v : null;
}

// A block the reader can trust: present, not empty, no "error".
function _readable(v) {
  const o = _obj(v);
  if (!o || !Object.keys(o).length || o.error) return null;
  return o;
}

function _int(v) {
  return Number.isSafeInteger(v) && v > 0 ? v : null;
}

// A real, finite, non-negative number, else null. Number() would read null,
// true, "600" and [600] as numbers.
function _num(v) {
  return typeof v === "number" && Number.isFinite(v) && v >= 0 ? v : null;
}

// Text on one line (the tooltip breaks at "\n") and short, else null.
const _TEXT_MAX = 40;
function _text(v) {
  if (typeof v !== "string") return null;
  return v.replace(/\s+/g, " ").trim().slice(0, _TEXT_MAX) || null;
}

// A why entry in words, or null for one that is not text. Own keys only:
// "constructor" must not find Object.prototype's.
function _probeWord(k) {
  if (typeof k !== "string") return null;
  return Object.prototype.hasOwnProperty.call(_PROBE_WORDS, k)
    ? _PROBE_WORDS[k] : _text(k.replace(/_/g, " "));
}

function _rcLines(j) {
  const rc = _readable(j.rc);
  const ver = _text(j.rc_version);
  if (!rc) return ["RC: not read"];
  const pid = _int(rc.pid);
  const out = [];
  if (rc.alive === false) {
    out.push("RC not running");
  } else if (rc.alive !== true) {
    out.push("RC: not read");
  } else {
    const head = ver ? `RC ${ver}` : "RC";
    out.push(pid ? `${head}, process ${pid}` : head);
  }
  if (j.rc_stale === true) {
    const age = _num(j.rc_heartbeat_age_s);
    out.push(age
      ? `RC heartbeat ${Math.round(age)} s old`
      : "RC heartbeat is stale");
  }
  return out;
}

// S144-U-843: a DevRuntime fault (ops/rc_dev_runtime.py write_fatal) in the
// server's recent window turns the rollup yellow; the rollup serves that flag
// as rc_fatal_recent and the fault's age as rc_fatal_age_s
// (dashboard/routes_state.py _serve_health_all). Before it was served the dot
// went yellow with every line reading healthy. Only an explicit true adds the
// line; the window is the server's, never rebuilt here. The fault is read
// in-process, so it shows even when the RC heartbeat file is not read.
function _rcFaultLines(j) {
  if (j.rc_fatal_recent !== true) return [];
  const age = _num(j.rc_fatal_age_s);
  if (age === null) return ["RC fault logged recently"];
  if (age < 60) return ["RC fault logged just now"];
  return [`RC fault logged ${Math.floor(age / 60)} min ago`];
}

function _supervisorLines(j) {
  const sup = _readable(j.supervisor);
  if (!sup) return ["Supervisor: not read"];
  const pid = _int(sup.pid);
  const run = _text(sup.run_id);
  const parts = [pid ? `Supervisor process ${pid}` : "Supervisor process not recorded"];
  if (run) parts.push(`run ${run.slice(0, 8)}`);
  const out = [parts.join(", ")];
  if (typeof sup.oslock_present === "boolean") {
    out.push(sup.oslock_present ? "Supervisor OS lock: held"
                                : "Supervisor OS lock: not held");
  }
  return out;
}

function _visionLines(j) {
  const v = _obj(j.vision);
  if (!v || typeof v.alive !== "boolean") return ["Vision: not read"];
  if (!v.alive) return ["Vision down"];
  const up = _num(v.uptime_s);
  const out = [up !== null && up >= 60
    ? `Vision up for ${Math.round(up / 60)} min`
    : "Vision up"];
  // S144-U-841: vision /health carries api_key_ok (vision_server/_http.py
  // _route_get). Without its key the server cannot ask Claude to read the
  // screen, and RC's vision proxy skips it for screen reads
  // (core/moon_proxy.py MoonProxy._ping: alive AND api_key_ok); its frame
  // and live-client relays still serve, so it is up, not unused. Only an
  // explicit false says so; a block that does not carry the key adds no
  // line. The dot colour is the server's verdict (S144-U-842: yellow).
  if (v.api_key_ok === false) out.push("Vision API key: not loaded");
  return out;
}

function _dsLines(j) {
  const ds = _obj(j.daemon_slayer);
  if (!ds || typeof ds.alive !== "boolean") return ["Daemon Slayer: not read"];
  // S144-U-840: DS answers /health with status "loading" while its data
  // cache warms up (agents/daemon_slayer/server.py _route_health), and the
  // rollup marks that alive false. It is running, so it is not "down".
  if (!ds.alive && ds.status === "loading" && !ds.error) {
    return ["Daemon Slayer starting up"];
  }
  if (!ds.alive) return ["Daemon Slayer down"];
  const ver = _text(ds.engine_version);
  const out = [ver ? `Daemon Slayer engine ${ver} up` : "Daemon Slayer up"];
  const items = _int(ds.items);
  const champs = _int(ds.champions);
  const data = [];
  if (items) data.push(`${items.toLocaleString("en-US")} items`);
  if (champs) data.push(`${champs.toLocaleString("en-US")} champions`);
  if (data.length) out.push(`Engine data: ${data.join(", ")}`);
  return out;
}

function _costLine(j) {
  const cost = _readable(j.cost);
  const usd = cost ? _num(cost.today_usd) : null;
  if (usd === null || typeof cost.banner !== "string") {
    return "Claude cost today: not read";
  }
  const head = `Claude cost today $${usd.toFixed(2)}`;
  if (cost.banner === "over") return `${head}, over budget`;
  if (cost.banner === "warn") return `${head}, near budget`;
  return head;
}

export function healthDotView(j) {
  const o = _obj(j) || {};
  const cls = Object.prototype.hasOwnProperty.call(_VERDICT, o.status)
    && o.status !== "unknown" ? o.status : "unknown";
  const lines = [_VERDICT[cls]];
  lines.push(..._rcLines(o));
  lines.push(..._rcFaultLines(o));
  lines.push(..._supervisorLines(o));
  lines.push(..._visionLines(o));
  lines.push(..._dsLines(o));
  lines.push(_costLine(o));
  const a6 = _obj(o.agent6);
  if (a6 && a6.status === "yellow") {
    lines.push("Audit agent: last two runs failed");
  }
  const named = Array.isArray(o.why) ? o.why.map(_probeWord).filter(Boolean) : [];
  if (named.length) lines.push(`Not measured: ${named.join(", ")}`);
  return { cls, lines };
}

export function healthDotText(j) {
  return healthDotView(j).lines.join("\n");
}
