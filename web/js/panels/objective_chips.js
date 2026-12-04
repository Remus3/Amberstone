// web/js/panels/objective_chips.js
//
// QA4 (RC2 overlay): objective respawn-timer chips. A compact glance strip in
// the overlay CALL pane - "BARON 1:30 / DRAKE UP" - so the operator sees when
// the next neutral objective comes back up without opening the (overlay-hidden)
// map pane. The "biggest glance win" item.
//
// Data: dashboard/_liveclient.py ships liveclient.objective_events, the neutral
// objective KILL events Live Client emits ({name: dragon|baron|herald,
// killer_team, down_at_s}). The respawn ETA is the latest kill of each objective
// plus its respawn cycle (OBJ_CYCLE below, the core/sr_schedule.py values).
// Live Client emits NO jungle-camp events, so camps are intentionally out of scope here (the same
// event gap that blocks live ward tracking) - this is objective-only.
//
// No local countdown timer: the /api/state-stream SSE re-pushes ~every second
// (game_time_s changes the payload hash), so a per-push render already gives ~1s
// chip granularity - consistent with the other overlay panels and GPU-light.
//
// Discipline (mirrors ward_cue.js / overlay_ds_controls.js): pure ESM, ASCII
// only, sig-dedup so an unchanged tick does not thrash the DOM, self-gates on
// body[data-shell="overlay"] - a cheap no-op on the 1920 dashboard.

// Respawn seconds after a take, mirroring core/sr_schedule.py (dragon_respawn
// 300, baron_respawn 360, elder_respawn / elder_after_soul 360, a soul at 4
// elemental drakes). The dashboard Map State rows that once mirrored this
// table are retired (S144-U-262); objective_chips.test.mjs pins every value
// to objective_gauges.js OG_SCHED, which tests/test_sr_schedule_s156.py pins
// to the schedule, so a schedule change cannot leave the chips behind.
// S144-T-1852: no herald row. Rift Herald spawns ONCE (15:00) and is gone by
// Baron (20:00), so a take has no respawn; the old 360 s herald cycle counted
// to a spawn that never comes and then read "HERALD UP" for the rest of the
// game.
const OBJ_CYCLE = {
  dragon: 300,
  baron: 360,
  elder: 360,
  elderAfterSoul: 360,
  soulStacks: 4,
};
Object.freeze(OBJ_CYCLE);
// Tracked take names (dashboard/_liveclient.py objective_events `name`).
// Own keys of a frozen null-prototype map, so an inherited name ("toString",
// "__proto__") or a non-string that coerces to a key (["dragon"]) is not one.
const OBJ_TRACKED = Object.freeze(Object.assign(Object.create(null),
  { dragon: true, baron: true }));
const OBJ_LABEL = Object.freeze({ dragon: "DRAKE", elder: "ELDER", baron: "BARON" });

// A plain ASCII decimal number (mirror of objective_gauges.js OG_DECIMAL_RE).
const OBJ_DECIMAL_RE = /^[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?$/;

// S144-T-1854: a FINITE number or null (mirror of objective_gauges.js _finite
// and core/event_callouts._finite). A bare Number() read null, "", " ", false
// and [] as 0 and true as 1, so a null clock or take time fabricated a kill
// or a clock at 0:00.
function _finite(v) {
  let n = null;
  if (typeof v === "number") n = v;
  else if (typeof v === "string") {
    const s = v.trim();
    if (OBJ_DECIMAL_RE.test(s)) n = Number(s);
  }
  return n !== null && Number.isFinite(n) ? n : null;
}

// S144-T-1853: an Elder take is a dragon event whose dragon_type is "Elder"
// (mirror of objective_gauges.js _isElementalDrake).
function _isElder(ev) {
  const dt = ev.dragon_type;
  return typeof dt === "string" && dt.trim().toLowerCase() === "elder";
}

// When the first Dragon Soul was secured, or null (mirror of
// objective_gauges.js _soulSecuredAt): the soulStacks-th elemental drake of
// whichever side got there first; with an unresolved killer, the
// soulStacks-th elemental drake overall (a possible soul).
function _soulSecuredAt(elementals) {
  const need = OBJ_CYCLE.soulStacks;
  const bySide = { ally: [], enemy: [] };
  let unresolved = false;
  for (const { t, team } of elementals) {
    if (team === "ally" || team === "enemy") bySide[team].push(t);
    else unresolved = true;
  }
  const byTime = (x, y) => x - y;
  const secured = [];
  for (const ts of [bySide.ally, bySide.enemy]) {
    if (ts.length >= need) secured.push(ts.slice().sort(byTime)[need - 1]);
  }
  if (secured.length) return Math.min(...secured);
  if (unresolved && elementals.length >= need) {
    return elementals.map((e) => e.t).sort(byTime)[need - 1];
  }
  return null;
}

function _chip(name, label, nextS, now) {
  const eta = nextS - now;
  // S144-T-1856: a pending countdown rounds UP, so it never reads 0:00 while
  // the objective is still down (Math.round showed "0:00" for up to 0.5 s).
  return { name, label, etaS: eta > 0 ? Math.ceil(eta) : 0, up: eta <= 0 };
}

// Compute the respawn ETA per objective that has been taken at least once.
// objectiveEvents is liveclient.objective_events; gameTimeS is the live game
// clock (liveclient.game_time_s). Returns [{name, label, etaS, up}] in
// render order: baron first (the bigger glance), then the dragon pit.
// Defensive: garbage in -> [] (this rides the per-tick render).
// The dragon chip keeps name "dragon" (its CSS hook) and reads ELDER once the
// pit's next spawn is the Elder: after an Elder take (+ elder 360) or after a
// soul (+ elderAfterSoul 360), never the elemental 300.
function objectiveEtas(objectiveEvents, gameTimeS) {
  const now = _finite(gameTimeS);
  if (!Array.isArray(objectiveEvents) || now === null || now < 0) {
    return [];
  }
  let lastBaron = null;
  let lastElder = null;
  let lastElemental = null;
  const elementals = [];
  for (const ev of objectiveEvents) {
    if (!ev || typeof ev !== "object") continue;
    const name = ev.name;
    if (typeof name !== "string" || !OBJ_TRACKED[name]) continue;
    const t = _finite(ev.down_at_s);
    if (t === null || t < 0) continue;
    if (name === "baron") {
      if (lastBaron === null || t > lastBaron) lastBaron = t;
    } else if (_isElder(ev)) {
      if (lastElder === null || t > lastElder) lastElder = t;
    } else {
      elementals.push({ t, team: ev.killer_team });
      if (lastElemental === null || t > lastElemental) lastElemental = t;
    }
  }
  const out = [];
  if (lastBaron !== null) {
    out.push(_chip("baron", OBJ_LABEL.baron, lastBaron + OBJ_CYCLE.baron, now));
  }
  let soulT = null;
  if (lastElder !== null) {
    out.push(_chip("dragon", OBJ_LABEL.elder, lastElder + OBJ_CYCLE.elder, now));
  } else if ((soulT = _soulSecuredAt(elementals)) !== null) {
    out.push(_chip("dragon", OBJ_LABEL.elder, soulT + OBJ_CYCLE.elderAfterSoul, now));
  } else if (lastElemental !== null) {
    out.push(_chip("dragon", OBJ_LABEL.dragon, lastElemental + OBJ_CYCLE.dragon, now));
  }
  return out;
}

// M:SS, never negative. A pending ETA rounds UP to the whole second (the
// one rule for the overlay objective surfaces, S144-U-619; objective_gauges.js
// fmtEta does the same). _chip already hands it whole seconds, so this only
// keeps a direct caller from reading 0:00 while an objective is still down.
function fmtEta(etaS) {
  const s = Math.max(0, Math.ceil(Number(etaS) || 0));
  const m = Math.floor(s / 60);
  const ss = String(s % 60).padStart(2, "0");
  return `${m}:${ss}`;
}

// Render the chip markup (pure). Empty string when nothing is pending. No
// untrusted strings flow in (name/label are from our own constant maps; etaS is
// a number), so the markup is safe to assemble directly.
function objectiveChipsHtml(chips) {
  if (!Array.isArray(chips) || !chips.length) {
    return "";
  }
  return chips
    .map(
      (c) =>
        `<span class="obj-chip ${c.name}${c.up ? " is-up" : ""}" data-obj="${c.name}">` +
        `<span class="obj-label">${c.label}</span>` +
        `<span class="obj-eta">${c.up ? "UP" : fmtEta(c.etaS)}</span></span>`
    )
    .join("");
}

// Signature over the rendered chips so an unchanged tick skips the DOM write.
function objectiveChipsSig(chips) {
  if (!Array.isArray(chips) || !chips.length) {
    return "_empty";
  }
  return chips.map((c) => `${c.name}:${c.up ? "up" : c.etaS}`).join("|");
}

// --- DOM render (overlay-only) -----------------------------------------------
let _sig = null;

// Render from the raw liveclient block (lc.objective_events + lc.game_time_s).
// Hidden everywhere except the overlay shell; the 1920 dashboard shows objective
// timing in the full map pane instead.
export function renderObjectiveChips(lc) {
  const mount = document.getElementById("am-obj-chips");
  if (!mount) {
    return;
  }
  if (!document.body || document.body.dataset.shell !== "overlay") {
    mount.hidden = true;
    // S144-T-1856: forget the painted signature, so a return to the overlay
    // with an unchanged tick repaints instead of leaving the chips hidden.
    _sig = null;
    return;
  }
  const block = lc && typeof lc === "object" ? lc : {};
  const chips = objectiveEtas(block.objective_events, block.game_time_s);
  const sig = objectiveChipsSig(chips);
  if (sig === _sig) {
    return;
  }
  _sig = sig;
  if (!chips.length) {
    mount.innerHTML = "";
    mount.hidden = true;
    return;
  }
  mount.innerHTML = objectiveChipsHtml(chips);
  mount.hidden = false;
}

// Test reset (module-scope sig).
export function _resetObjectiveChips() {
  _sig = null;
}

export const __test = {
  OBJ_CYCLE,
  OBJ_LABEL,
  _finite,
  objectiveEtas,
  fmtEta,
  objectiveChipsHtml,
  objectiveChipsSig,
};
