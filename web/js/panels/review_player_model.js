// web/js/panels/review_player_model.js
//
// RM-641 (directive X-41, ADR-016): pure interaction model for the S5 Replay
// video lane. Behaviour observed in external reference E and re-implemented
// clean-room; no code or constants were copied. Every number below is our own
// and says where it came from. No DOM, no fetch, no clock: the thin render in
// review_player.js owns all of that. Tests: review_player_model.test.mjs.
//
// Sidecar keys consumed (written by core/obs_recorder.py _write_sidecar,
// RM-637): game_time_offset_s, bookmarks[] {name, game_time, video_time,
// own_death}. Convention from core/vod_alignment.py:
// video_time = game_time + offset, clamped to >= 0.

// Our own: equal to the 24 px marker button width (WCAG 2.5.8 minimum
// target, web/css/panels/review_player.css). Cluster origins are then more
// than one button apart, so two rendered markers never overlap; markers
// closer than that share one cluster.
export const CLUSTER_RADIUS_PX = 24;

// Directive X-41 behaviour: open at the aligned game start minus 2 s. The
// file is never trimmed (trimming is a recorded non-goal, ADR-016 / X-41).
export const OPEN_LEAD_S = 2;

// Our own: a seek lands a fraction past its target, so "previous" must skip a
// marker the playhead is sitting on. A quarter second is well below the
// spacing of two distinct Live Client events on the same lane pixel.
const NAV_EPS_S = 0.25;

// Our own defaults for the PGR cost lane: the five biggest drops of at least
// 2 percentage points of win probability (smaller swings are model noise on
// a 13-feature estimator, core/post_game_score.py).
const COST_LIMIT = 5;
const COST_MIN_DROP = 0.02;

// Icon priority, first match wins. Ordered by what a reviewer jumps to first:
// their own death, then an epic objective, then a takedown, then structures.
// Each row is frozen too (S144-T-1675): freezing only the array left a
// row's test writable, so one assignment changed every lane's icons.
export const ICON_PRIORITY = Object.freeze([
  { icon: "death", test: (m) => m.own_death === true },
  { icon: "objective", test: (m) => /^(BaronKill|DragonKill|HeraldKill|HordeKill|AtakhanKill)$/.test(m.name || "") },
  { icon: "kill", test: (m) => /^(ChampionKill|Multikill|Ace|FirstBlood)$/.test(m.name || "") },
  { icon: "structure", test: (m) => /^(TurretKilled|InhibKilled|FirstBrick)$/.test(m.name || "") },
  { icon: "event", test: () => true },
].map((row) => Object.freeze(row)));

// A plain decimal number, optionally signed, with an optional exponent.
const _DECIMAL_RE = /^[+-]?(\d+\.?\d*|\.\d+)([eE][+-]?\d+)?$/;

// Reads a finite number from a number or a decimal string, else null
// (S144-T-1671). Number() alone read [] and "  " as 0, [7] as 7 and "0x1A"
// as 26, so a junk sidecar or WPA field placed a phantom marker at 0:00 or
// shifted the open time instead of reading as no data.
function _num(v) {
  let n;
  if (typeof v === "number") n = v;
  else if (typeof v === "string" && _DECIMAL_RE.test(v.trim())) n = Number(v);
  else return null;
  return Number.isFinite(n) ? n : null;
}

function _list(v) {
  return Array.isArray(v) ? v : [];
}

export function markerX(t, durationS, widthPx) {
  const d = _num(durationS);
  const w = _num(widthPx);
  const tt = _num(t);
  if (!d || d <= 0 || !w || w <= 0 || tt === null) return 0;
  return Math.min(w, Math.max(0, (tt / d) * w));
}

export function pickIcon(members) {
  const list = Array.isArray(members) ? members : [];
  for (const row of ICON_PRIORITY) {
    if (list.some((m) => m && row.test(m))) return row.icon;
  }
  return "event";
}

// Origin-anchored clustering: a cluster's ORIGIN is its first (earliest)
// marker, and a later marker joins only while it is within radiusPx of that
// origin. Measuring from the last member instead would let a dense run of
// evenly spaced markers chain into one cluster of unbounded width.
// S144-T-1672: a cluster's t is the number the filter validated, never the raw
// field, and a radius that is not a finite non-negative number uses the
// default (a NaN radius made every marker its own overlapping button).
export function clusterMarkers(markers, durationS, widthPx, radiusPx = CLUSTER_RADIUS_PX) {
  const r = _num(radiusPx);
  const radius = r !== null && r >= 0 ? r : CLUSTER_RADIUS_PX;
  const pts = _list(markers)
    .map((m) => ({ m, t: m ? _num(m.t) : null }))
    .filter((p) => p.t !== null)
    .map((p) => ({ ...p, x: markerX(p.t, durationS, widthPx) }))
    .sort((a, b) => a.t - b.t);
  const out = [];
  let cur = null;
  for (const p of pts) {
    if (cur && p.x - cur.x <= radius) {
      cur.members.push(p.m);
      continue;
    }
    cur = { x: p.x, t: p.t, members: [p.m] };
    out.push(cur);
  }
  for (const c of out) c.icon = pickIcon(c.members);
  return out;
}

export function videoTimeFor(gameTime, offset) {
  const g = _num(gameTime);
  if (g === null) return null;
  return Math.max(0, g + (_num(offset) ?? 0));
}

export function markersFromSidecar(sidecar) {
  const bms = sidecar && Array.isArray(sidecar.bookmarks) ? sidecar.bookmarks : [];
  const off = sidecar ? _num(sidecar.game_time_offset_s) : null;
  const out = [];
  for (const b of bms) {
    if (!b || typeof b !== "object") continue;
    let t = _num(b.video_time);
    if (t === null) t = videoTimeFor(b.game_time, off);
    if (t === null) continue;
    out.push({ t: Math.max(0, t), name: String(b.name || ""),
               game_time: _num(b.game_time), own_death: b.own_death === true });
  }
  return out.sort((a, b) => a.t - b.t);
}

export function openTimeS(sidecar) {
  const off = sidecar ? _num(sidecar.game_time_offset_s) : null;
  if (off === null) return 0;
  return Math.max(0, off - OPEN_LEAD_S);
}

// Input types that do not take text: a plain key on them is ours.
const _NON_TEXT_INPUTS = new Set(["checkbox", "radio", "range", "button",
  "submit", "reset", "color", "file", "image"]);

// target: {tag, type, editable, marker} - a plain description of
// document.activeElement built by the render layer.
export function isTypingTarget(target) {
  if (!target) return false;
  if (target.editable === true) return true;
  const tag = String(target.tag || "").toUpperCase();
  if (tag === "TEXTAREA" || tag === "SELECT") return true;
  if (tag === "INPUT") return !_NON_TEXT_INPUTS.has(String(target.type || "text").toLowerCase());
  return false;
}

// Controls a plain Space ACTIVATES (click / toggle). Once the hotkeys went
// live (RM-1062) a plain Space here must stay the control's, or a keyboard
// user can no longer tick the Replay filters or press a header button while
// a recording shows. Marker buttons are the one exception (Space plays).
const _SPACE_INPUTS = new Set(["checkbox", "radio", "button", "submit",
  "reset", "color", "file", "image"]);
const _SPACE_ROLES = new Set(["button", "checkbox", "switch", "radio",
  "link", "menuitem", "menuitemcheckbox", "menuitemradio", "tab", "option"]);

export function isSpaceActivated(target) {
  if (!target || target.marker === true) return false;
  const tag = String(target.tag || "").toUpperCase();
  if (tag === "BUTTON" || tag === "SUMMARY") return true;
  if (tag === "A" && target.href === true) return true;
  if (tag === "INPUT" && _SPACE_INPUTS.has(String(target.type || "").toLowerCase())) return true;
  // A role list falls back left to right; the first token is the one we read.
  return _SPACE_ROLES.has(String(target.role || "").trim().toLowerCase().split(/\s+/)[0]);
}

// ev: {key, ctrlKey, altKey, metaKey, shiftKey, target, defaultPrevented,
// menuOpen, modalOpen}. Returns an action or null (null = not ours, let the browser have
// it). A key a closer handler already consumed (defaultPrevented, e.g. Space on
// a Replay row that seeks or loads) is never ours too (RM-1062).
// RM-1324: with a menu rendered (menuOpen) the plain keys do nothing behind
// it. A Space the focus does not activate returns hold-space, which the render
// layer prevents and does nothing else with: a right-click on a spot that takes
// no focus leaves a menu open with focus on the body, and the browser would then
// scroll the pane behind it.
// Escape and modifier+Space sit above that check on purpose: the dispatcher
// consumes an Escape that closes a menu, and no menu reads a modified Space.
// RM-1364: with a modal rendered (modalOpen: the task modal; RM-1427 retired the
// digest popout) the plain keys do nothing either, and Space is not held: it is
// left to the browser, which with focus on the body scrolled nothing behind the
// modal (measured on five views) and may scroll the modal's own content. A menu
// painted over the modal is checked first, so its hold still applies.
export function hotkeyAction(ev) {
  if (!ev || ev.defaultPrevented) return null;
  const key = ev.key;
  const mod = !!(ev.ctrlKey || ev.altKey || ev.metaKey);
  if (key === "Escape") return { type: "release-focus" };
  const isSpace = key === " " || key === "Spacebar";
  if (isSpace && mod) return { type: "toggle-play" };
  if (mod) return null;
  if (isTypingTarget(ev.target)) return null;
  if (ev.menuOpen) {
    return isSpace && !isSpaceActivated(ev.target) ? { type: "hold-space" } : null;
  }
  if (ev.modalOpen) return null;
  // Space toggles play and never seeks, even when a marker button has focus
  // (the render layer preventDefaults so the button does not activate).
  if (isSpace) return isSpaceActivated(ev.target) ? null : { type: "toggle-play" };
  if (key === "]") return { type: "next-marker" };
  if (key === "[") return { type: "prev-marker" };
  if (key === "d") return { type: "next-death" };
  if (key === "D") return { type: "prev-death" };
  return null;
}

function _next(times, cur) {
  let best = null;
  for (const t of times) if (t > cur + NAV_EPS_S && (best === null || t < best)) best = t;
  return best;
}

function _prev(times, cur) {
  let best = null;
  for (const t of times) if (t < cur - NAV_EPS_S && (best === null || t > best)) best = t;
  return best;
}

// state: {markers: [t], deaths: [t], current: t}. Returns a seek time or null.
export function seekTarget(action, state) {
  if (!action || !state) return null;
  const cur = _num(state.current) ?? 0;
  // S144-T-1674: a list that is not an array reads as empty, never a TypeError.
  const markers = _list(state.markers).map(_num).filter((t) => t !== null);
  const deaths = _list(state.deaths).map(_num).filter((t) => t !== null);
  switch (action.type) {
    case "next-marker": return _next(markers, cur);
    case "prev-marker": return _prev(markers, cur);
    case "next-death": return _next(deaths, cur);
    case "prev-death": return _prev(deaths, cur);
    default: return null;
  }
}

// PGR cost moments from GET /api/post-game-wpa events (wpa is signed for
// team 100, the `core/post_game_score.py` module docstring). A cost is a drop for trackedTeam.
// S144-T-1673: a cost is a STRICT drop - a non-positive minDrop no longer
// admits a zero swing or a gain as a "cost" (rendered "--10% win chance") -
// and a null opts reads as the defaults instead of throwing.
export function costMoments(events, trackedTeam, opts = {}) {
  const team = _num(trackedTeam);
  if (team !== 100 && team !== 200) return [];
  const o = opts && typeof opts === "object" ? opts : {};
  const limit = _num(o.limit) ?? COST_LIMIT;
  const minDrop = _num(o.minDrop) ?? COST_MIN_DROP;
  const sign = team === 100 ? 1 : -1;
  const rows = [];
  for (const e of _list(events)) {
    if (!e) continue;
    const w = _num(e.wpa);
    const gt = _num(e.game_time);
    if (w === null || gt === null) continue;
    const signed = sign * w;
    if (signed < 0 && signed <= -minDrop) rows.push({ game_time: gt, cost: -signed, type: String(e.type || "") });
  }
  rows.sort((a, b) => b.cost - a.cost);
  return rows.slice(0, Math.max(0, limit)).sort((a, b) => a.game_time - b.game_time);
}
