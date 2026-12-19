// web/js/panels/objective_gauges.js
//
// OQ16 (OQ3 variant A "Radial Ring Cluster"): peripheral objective gauge
// cluster - a row of full ring dials (DRAKE / BARON / ELDER) with the exact
// ETA in each ring center; the ring arc fills toward ready (full ring = UP).
// Source mockup: web/mock/oq3_variant_a.html; hues per the operator OQ3 pick
// over docs/OVERLAY_DOCTRINE.md sec 5: BARON gold #C8AA6E (--ovx-gold), DRAKE
// warn #E8A33D, ELDER red #E84057 (--ovx-red). CSS:
// web/css/panels/objective_gauges.css. (SUMMS dial removed 2026-07-05: the
// Live Client API exposes no summoner cooldowns, so it always read UP.)
//
// Data (all EXISTING /api/state fields - nothing added server-side):
//   - mode (mode_key)                      -> the SR-only gate.
//   - liveclient.game_time_s               -> `out["game_time_s"]` in
//     `liveclient_summary()` (dashboard/_liveclient.py).
//   - liveclient.objective_events          -> `out["objective_events"]` in the
//     same function ({name, killer_team, down_at_s, dragon_type?}).
//
// The objective schedule MIRRORS core/sr_schedule.py (the ONE cited SR
// schedule, s156 S5 / RM-518) via core/event_callouts.py - no timer is
// fabricated beyond that schedule + game_time arithmetic:
//   DRAGON first/respawn 300/300, BARON first/respawn 1200/360, ELDER after
//   soul / respawn 360/360 (both UNVERIFIED in sr_schedule, kept as legacy),
//   _OBJ_ACTIVE_WINDOW_S 30, soul secured at 4 elemental drakes.
//   tests/test_sr_schedule_s156.py pins these copies against the Python
//   constants so drift fails CI. The old 35:00 "nominal Elder" marker is GONE:
//   it was invented (Elder exists only after a soul), and the Atakhan-era
//   assumptions (Baron 25:00) are not the 26.1+ rules.
// Path mirror (`_dynamic_epic_callouts` / `_objective_callouts` in
// core/event_callouts.py):
//   - drake: soul secured (>= 4 elemental drakes one side) -> the pit is
//     Elder, elemental row suppressed -> "-"; else a real elemental take
//     anchors last_kill + 300; else the static first spawn at 300. Past 300
//     with NO take, RM-308(b) decides: event data present (objective_events
//     is a list, even []) -> the first drake is still standing -> UP until a
//     take (drakes respawn 5:00 after a TAKE, never on a game-start grid);
//     no event data (null / not a list) -> UP only inside the 30s active
//     window, then "-" (whether it was taken is unknowable; Python emits no
//     row). S144-T-874: this used to count down to a fabricated 5:00 grid.
//   - baron: a real take anchors last_kill + 360; else the static one-shot
//     at 1200, UP from then on until a take (RM-305: Baron is in
//     _PERSISTENT_UNTIL_S with no despawn, with or without event data).
//     S144-T-875: this used to drop to "-" 30s after 20:00.
//   - elder: no soul yet -> "-" (it cannot exist). Soul secured -> counts
//     down to soul_time + 360 (`_soul_secured_at`); after an Elder take it
//     counts down to last_elder + 360 (`_SR_ELDER_RESPAWN_S`).
//   - kill-anchored respawns keep UP until the next kill event lands (the
//     objective really is up - same convention as `up: eta <= 0` in
//     objective_chips.js).
//   - Voidgrubs / Rift Herald are not dials; their callout rows live in
//     core/event_callouts.py (grubs 8:00 once, herald 15:00). Atakhan was
//     removed in patch 26.1 and plates are permanent, so neither has a row.
//
// DOUBLE-ALERT CADENCE (BACKLOG "Overlay HUD micro-lifts"): each counting-down
// dial also carries an alert tier - "soon" at eta <= 90s, "imminent" at
// eta <= 10s - emitted as data-og-alert and styled in the CSS (steady tint
// then a slow pulse). Derived from the SAME etaS the ring already shows, so it
// adds no data source and cannot drift from the schedule mirror. UP and "-"
// dials never alert (UP is already the loud green state; "-" has no clock).
//
// HONEST NO-DATA: outside a live SR game (mode not "sr", or no liveclient
// game clock) the widget hides ENTIRELY - no placeholder ghosts. A single
// dial without data mid-game renders the approved "-" sentinel.
//
// NUMBERS (S144-T-876): every clock and take time goes through _finite, the
// mirror of core/event_callouts._finite. A bare Number() read null, "", " ",
// false and [] as 0 and true as 1, so a null clock painted the widget at a
// fabricated 0:00 and a null take time anchored a respawn on a kill at 0:00
// that never happened. A negative clock is not a live clock either (the
// server clamps the clock to >= 0), so the widget hides on it.
//
// Discipline (mirrors objective_chips.js / ward_cue.js): pure ESM, ASCII
// only, sig-dedup so an unchanged tick does not thrash the DOM, self-gates
// on body[data-shell="overlay"] - a cheap no-op on the 1920 dashboard.

// Canonical SR schedule mirror - see the module head + the CI drift pin.
const OG_SCHED = {
  drakeFirstS: 300,
  drakeRespawnS: 300,
  baronFirstS: 1200,
  baronRespawnS: 360,
  elderAfterSoulS: 360,
  elderRespawnS: 360,
  activeWindowS: 30,
  soulSecuredStacks: 4,
  // Double-alert cadence (BACKLOG "Overlay HUD micro-lifts"): a dial that is
  // counting down crosses two precomputed thresholds - 90s (rotate/reset, the
  // window where a team actually starts walking) then 10s (contest now). Pure
  // arithmetic on the SAME etaS the ring already shows: nothing fetched, no
  // new field, no timer invented beyond the canonical schedule mirror above.
  alertSoonS: 90,
  alertImminentS: 10,
};

// Ring geometry: r=36 in an 88x88 viewBox; circumference = 2*pi*36.
const OG_RING_C = 226.19;

// Render order matches the mockup: DRAKE, BARON, ELDER.
const OG_ORDER = ["drake", "baron", "elder"];
const OG_LABEL = { drake: "DRAKE", baron: "BARON", elder: "ELDER" };
// The spoken objective name (S144-U-740): the painted label is upper-case
// text, which a screen reader may spell out letter by letter.
const OG_SPOKEN = { drake: "Drake", baron: "Baron", elder: "Elder" };

// --- pure helpers -------------------------------------------------------------

// A plain ASCII decimal number: optional sign, digits with an optional point
// (or a leading point), optional exponent. Hex, "1,000", "inf" / "nan" and
// trailing junk are rejected. Narrower than Python float(), which also takes
// "1_000" and non-ASCII digits; the server sends neither.
const OG_DECIMAL_RE = /^[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?$/;

// Coerce to a FINITE number, or null (mirror of core/event_callouts._finite:
// a bool is rejected, a number or a decimal string is accepted, everything
// else - null, "", arrays, objects, bigint, NaN, +/-Infinity - is null).
function _finite(v) {
  let n = null;
  if (typeof v === "number") n = v;
  else if (typeof v === "string") {
    const s = v.trim();
    if (OG_DECIMAL_RE.test(s)) n = Number(s);
  }
  return n !== null && Number.isFinite(n) ? n : null;
}

// Elemental (soul-counting) drake: a dragon kill that is NOT the Elder
// (mirror of core/event_callouts._is_elemental_drake).
function _isElementalDrake(ev) {
  if (!ev || typeof ev !== "object" || ev.name !== "dragon") return false;
  const dt = ev.dragon_type;
  return !(typeof dt === "string" && dt.trim().toLowerCase() === "elder");
}

// Latest down_at_s of a kill matching pred, or null (fail-soft on garbage).
function _lastKillT(events, pred) {
  if (!Array.isArray(events)) return null;
  let last = null;
  for (const ev of events) {
    if (!ev || typeof ev !== "object" || !pred(ev)) continue;
    const t = _finite(ev.down_at_s);
    if (t === null) continue;
    if (last === null || t > last) last = t;
  }
  return last;
}

// Elemental-drake kills per side (mirror of _elemental_drake_counts).
function _elementalCounts(events) {
  const counts = { ally: 0, enemy: 0 };
  if (!Array.isArray(events)) return counts;
  for (const ev of events) {
    if (!_isElementalDrake(ev)) continue;
    if (ev.killer_team === "ally" || ev.killer_team === "enemy") {
      counts[ev.killer_team] += 1;
    }
  }
  return counts;
}

// Double-alert tier for a counting-down dial: "" (quiet) | "soon" (<= 90s)
// | "imminent" (<= 10s). Only an "eta" dial alerts - an UP dial is already the
// loud green state and a "-" dial has no clock, so neither escalates.
function _alertTier(state, etaS) {
  if (state !== "eta") return "";
  const t = Number(etaS);
  if (!Number.isFinite(t) || t <= 0) return "";
  if (t <= OG_SCHED.alertImminentS) return "imminent";
  if (t <= OG_SCHED.alertSoonS) return "soon";
  return "";
}

// One dial descriptor: state "eta" (counting down) | "up" | "none" ("-").
// frac = ring fill toward ready in [0,1] (up = 1, none = 0).
// alert = the double-alert tier (see _alertTier).
function _dial(key, state, etaS, windowS) {
  if (state === "eta") {
    const w = Number.isFinite(windowS) && windowS > 0 ? windowS : etaS;
    const frac = Math.max(0, Math.min(1, 1 - etaS / (w > 0 ? w : 1)));
    return {
      key, label: OG_LABEL[key], state, etaS, frac,
      alert: _alertTier(state, etaS),
    };
  }
  return {
    key, label: OG_LABEL[key], state, etaS: 0,
    frac: state === "up" ? 1 : 0, alert: "",
  };
}

// `events` is the raw objective_events value: a list is event DATA (even an
// empty one - "no take seen" is a fact), anything else is NO DATA (RM-308(b)).
function _drakeDial(events, gt) {
  const counts = _elementalCounts(events);
  if (Math.max(counts.ally, counts.enemy) >= OG_SCHED.soulSecuredStacks) {
    return _dial("drake", "none"); // soul locked: pit is Elder (`_soul_secured_at`)
  }
  const last = _lastKillT(events, _isElementalDrake);
  if (last !== null) {
    const eta = last + OG_SCHED.drakeRespawnS - gt;
    return eta > 0
      ? _dial("drake", "eta", eta, OG_SCHED.drakeRespawnS)
      : _dial("drake", "up");
  }
  // No elemental take on record: the static first spawn (`_objective_callouts`).
  const eta = OG_SCHED.drakeFirstS - gt;
  if (eta > 0) return _dial("drake", "eta", eta, OG_SCHED.drakeFirstS);
  // Data says untaken -> the first drake is still standing (UP until a take).
  // Without data only the just-spawned window is a fact; after it, "-".
  if (Array.isArray(events) || eta >= -OG_SCHED.activeWindowS) {
    return _dial("drake", "up");
  }
  return _dial("drake", "none");
}

function _baronDial(events, gt) {
  const last = _lastKillT(events, (ev) => ev.name === "baron");
  if (last !== null) {
    const eta = last + OG_SCHED.baronRespawnS - gt;
    return eta > 0
      ? _dial("baron", "eta", eta, OG_SCHED.baronRespawnS)
      : _dial("baron", "up");
  }
  // Static one-shot at 20:00 (`_objective_callouts`, RM-305): Baron has no
  // despawn, so once spawned it stays UP until a take lands - never "-".
  const eta = OG_SCHED.baronFirstS - gt;
  if (eta > 0) return _dial("baron", "eta", eta, OG_SCHED.baronFirstS);
  return _dial("baron", "up");
}

// Time the first Dragon Soul was secured, or null (mirror of
// core/event_callouts._soul_secured_at): the 4th elemental drake of whichever
// side got there first; when some killers are unresolved, the 4th elemental
// drake overall (a possible soul keeps Elder visible).
function _soulSecuredAt(events) {
  if (!Array.isArray(events)) return null;
  const bySide = { ally: [], enemy: [] };
  const every = [];
  let unresolved = false;
  for (const ev of events) {
    if (!_isElementalDrake(ev)) continue;
    const t = _finite(ev.down_at_s);
    if (t === null) continue;
    every.push(t);
    if (ev.killer_team === "ally" || ev.killer_team === "enemy") {
      bySide[ev.killer_team].push(t);
    } else {
      unresolved = true;
    }
  }
  const need = OG_SCHED.soulSecuredStacks;
  const secured = [];
  for (const ts of [bySide.ally, bySide.enemy]) {
    if (ts.length >= need) secured.push(ts.slice().sort((x, y) => x - y)[need - 1]);
  }
  if (secured.length) return Math.min(...secured);
  if (unresolved && every.length >= need) {
    return every.slice().sort((x, y) => x - y)[need - 1];
  }
  return null;
}

function _elderDial(events, gt) {
  // Elder is soul-driven (`_dynamic_epic_callouts`): no soul and no Elder take
  // means no Elder exists -> honest "-". A secured soul anchors the first
  // spawn; an Elder take anchors the respawn. Both are UNVERIFIED legacy
  // 360s values (core/sr_schedule.py) and stay UP until the next kill lands.
  const lastElder = _lastKillT(events, (ev) =>
    ev.name === "dragon" && !_isElementalDrake(ev));
  let next = null;
  if (lastElder !== null) next = lastElder + OG_SCHED.elderRespawnS;
  else {
    const soulT = _soulSecuredAt(events);
    if (soulT !== null) next = soulT + OG_SCHED.elderAfterSoulS;
  }
  if (next === null) return _dial("elder", "none");
  const eta = next - gt;
  if (eta > 0) {
    const w = lastElder !== null ? OG_SCHED.elderRespawnS : OG_SCHED.elderAfterSoulS;
    return _dial("elder", "eta", eta, w);
  }
  return _dial("elder", "up");
}

// Compute all 3 dials, or null when the widget must hide entirely
// (HONEST NO-DATA: not SR, or no live game clock).
function computeGauges(mode, lc) {
  if (mode !== "sr") return null;
  const block = lc && typeof lc === "object" ? lc : {};
  const gt = _finite(block.game_time_s);
  if (gt === null || gt < 0) return null;
  // Kept RAW: a list is event data, anything else is no data (RM-308(b)); every
  // helper below reads a non-list as "no takes", and _drakeDial needs the
  // difference to decide what an untaken drake past 5:00 shows.
  const events = block.objective_events;
  const elder = _elderDial(events, gt);
  // Operator 2026-07-05: once Elder is up (available) or has been taken, the
  // pit is Elder - the elemental drake dial is redundant, so suppress it to "-".
  const elderTaken = _lastKillT(
    events, (ev) => ev.name === "dragon" && !_isElementalDrake(ev)) !== null;
  const drake = (elder.state === "up" || elderTaken)
    ? _dial("drake", "none")
    : _drakeDial(events, gt);
  return [drake, _baronDial(events, gt), elder];
}

// Longest ETA the ring prints (99:59). Every real one is at most the 20:00
// Baron first spawn; a larger value only comes from a junk take time.
const OG_MAX_ETA_S = 5999;

// M:SS, never negative. A pending ETA rounds UP to the whole second, the
// objective_chips.js rule (S144-T-1856): a dial still counting never reads
// 0:00, it reads what the chip beside it reads, and it shows 0:10 or less
// exactly when the "imminent" alert is on (S144-U-619; flooring read a
// second below the chip on every non-whole tick). A non-numeric eta or one
// past OG_MAX_ETA_S is the approved "-" sentinel, never "NaN:NaN" or
// exponent text like "1.6666666666666667e+298:00" (S144-T-877).
function fmtEta(etaS) {
  if (typeof etaS !== "number" || Number.isNaN(etaS) || etaS > OG_MAX_ETA_S) {
    return "-";
  }
  const s = Math.max(0, Math.ceil(etaS));
  const m = Math.floor(s / 60);
  const ss = String(s % 60).padStart(2, "0");
  return `${m}:${ss}`;
}

// A pending ETA in words, the SAME whole second fmtEta paints (rounded up):
// "4 minutes", "1 minute 1 second", "9 seconds". null where fmtEta paints
// the "-" sentinel, so the name never claims a time the ring does not show.
function spokenEta(etaS) {
  if (fmtEta(etaS) === "-") return null;
  const s = Math.max(0, Math.ceil(etaS));
  const m = Math.floor(s / 60);
  const r = s % 60;
  const part = (n, unit) => `${n} ${unit}${n === 1 ? "" : "s"}`;
  const out = [];
  if (m) out.push(part(m, "minute"));
  if (r || !m) out.push(part(r, "second"));
  return out.join(" ");
}

// The dial's accessible name (S144-U-740): its objective and its state in
// words. Painted "UP" -> "<Obj> up"; "M:SS" -> "<Obj> up in <spokenEta>";
// "-" -> "<Obj> no timer" (a dash read aloud says nothing).
function dialName(d) {
  const obj = OG_SPOKEN[d.key] || d.label;
  if (d.state === "up") return `${obj} up`;
  const when = d.state === "eta" ? spokenEta(d.etaS) : null;
  return when ? `${obj} up in ${when}` : `${obj} no timer`;
}

// Render one dial (pure). No untrusted strings flow in - key/label come
// from our own constant maps, everything else is a number - so the markup
// is safe to assemble directly.
// S144-U-1064: a dial that reads "-" gets no arc. Its arc had zero length, and
// round line ends paint a dot there, at 12 o'clock.
function dialHtml(d) {
  const arc = (Math.max(0, Math.min(1, d.frac)) * OG_RING_C).toFixed(1);
  const eta = d.state === "up" ? "UP" : d.state === "none" ? "-" : fmtEta(d.etaS);
  return (
    `<div class="og-dial og-${d.key}" data-obj="${d.key}" data-og-state="${d.state}"`
    + ` data-og-alert="${d.alert || ""}" role="img" aria-label="${dialName(d)}">`
    + `<svg viewBox="0 0 88 88" width="88" height="88" aria-hidden="true">`
    + `<circle class="og-track" cx="44" cy="44" r="36"></circle>`
    + (eta === "-" ? "" : `<circle class="og-arc" cx="44" cy="44" r="36"`
      + ` stroke-dasharray="${arc} ${OG_RING_C}"></circle>`)
    + `</svg>`
    + `<div class="og-inner"><div class="og-label">${d.label}</div>`
    + `<div class="og-eta${d.state === "up" ? " is-up" : ""}">${eta}</div>`
    + `</div></div>`
  );
}

function gaugesHtml(dials) {
  // S144-U-740: one named group, so the three dial images read as a set.
  return (
    `<div class="og-grid" role="group" aria-label="Objective timers">`
    + `${dials.map(dialHtml).join("")}</div>`
  );
}

// Signature for the sig-dedup gate: the rendered dial markup itself
// (S144-U-616), so an unchanged tick skips the DOM write and any painted
// change repaints. It used to ROUND etaS and cut frac to 0.01 while the dial
// painted a FLOORED eta (fmtEta, rounded up since S144-U-619) and the arc at
// 0.1 of OG_RING_C, so a tick from 45.4 s to 44.6 s left kept the ring
// reading 0:45.
function gaugesSig(dials) {
  return gaugesHtml(dials);
}

// --- DOM render (overlay-only) -------------------------------------------------
let _sig = null;

// env = { mode, liveclient, cooldowns } - threaded by main.js at both the
// ui_mock and live active-match dispatch sites (beside renderObjectiveChips).
export function renderObjectiveGauges(env) {
  const mount = document.getElementById("am-obj-gauges");
  if (!mount) return;
  if (!document.body || document.body.dataset.shell !== "overlay") {
    mount.hidden = true;
    // S144-U-616: forget the painted signature, as objective_chips.js does
    // (S144-T-1856), so a return to the overlay with an unchanged tick
    // repaints instead of leaving the dials hidden.
    _sig = null;
    return;
  }
  const e = env && typeof env === "object" ? env : {};
  const dials = computeGauges(e.mode, e.liveclient);
  if (!dials) {
    if (_sig !== "_hidden") {
      mount.innerHTML = "";
      mount.hidden = true;
      _sig = "_hidden";
    }
    return;
  }
  const sig = gaugesSig(dials);
  if (sig === _sig) return;
  _sig = sig;
  mount.innerHTML = sig;
  mount.hidden = false;
}

// Test reset (module-scope sig).
export function _resetObjectiveGauges() {
  _sig = null;
}

export const __test = {
  OG_SCHED,
  OG_RING_C,
  OG_MAX_ETA_S,
  _finite,
  computeGauges,
  _alertTier,
  _drakeDial,
  _soulSecuredAt,
  fmtEta,
  spokenEta,
  dialName,
  dialHtml,
  gaugesHtml,
  gaugesSig,
};
