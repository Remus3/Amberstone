// Player-GPI radar panel. Renders the operator's cross-game "GPI" profile as an
// eight-spoke radar (octagon) - one axis per play dimension (aggression /
// farming / vision / objectives / survival / tempo / versatility /
// consistency) scored 0..100 against the operator's own rolling baseline. A
// one-glance read on which dimensions the operator over- vs under-indexes,
// independent of any single game. Pure presentation over an existing backend
// aggregate; no compute lives here.
//
// Backend wire:
//   GET /api/player-profile?mode=<sr|aram|arena>
//   Response: {
//     ok, mode, champion, n_games, window, min_games,
//     confidence: "high" | "low" | "insufficient",
//     axes: [{key, label, unit, scoring, higher_is_better,
//             score, recent_value, baseline_p50, sample_n}, ... 8 ...],
//     overall,
//     reference: {kind, label, n, min_games,
//                 axes: [{key, score}, ... 8 ...]} | null
//   }
//   reference is the target-profile polygon - the same 8 axes scored over the
//   operator's OWN winning games - drawn behind the recent-form polygon. Null
//   (too few wins) renders the shipped radar unchanged.
//   confidence == "insufficient" -> axes == [] and overall == null: the panel
//   renders an empty-state ("not enough games yet - N/min_games") rather than a
//   degenerate zero-area radar.
//   Route 503 / not-ok / network error -> a muted "profile unavailable" line
//   (never a raw error string - repo Error-Handling rule).
//
// Discipline mirrors ds_profile.js: pure ESM, ASCII only (no unicode glyphs /
// em-dashes / smart quotes), per-key cache + TTL, a guarded GET
// (lib/guarded_fetch.js: timeout, back-off, bounded retry), sig-dedup
// gate so an unchanged payload skips the innerHTML+SVG rebuild, and no DOM
// writes outside renderPlayerGpi(). The radar is SVG so the polygon scales
// crisply at the 1920x1080 baseline with no raster blur.
//
// S144-T-3107..3111 (true-audit): the repaint signature is the whole answer
// minus its transport keys; a failed key keeps its mode's champion picker; a
// null list entry never throws and a score with no reading paints "-", never
// "0"; an answer stamped after now is asked again; a legend shows only with
// the shape it names.

import { CHAMPS, champDisplayName } from '../lib/items_index.js';
import { createGuardedFetch } from '../lib/guarded_fetch.js';

const _GPI_CACHE = Object.create(null);     // mode|champ -> response JSON
const _GPI_TS = Object.create(null);
// S144-U-640: keys whose last ask failed and that hold no answer yet; they
// read back as the not-ok envelope (the muted unavailable line).
const _GPI_UNAVAIL = Object.create(null);
// S144-U-640: mount id -> the mode|champ key that mount shows now, so a late
// answer or failure for a key the operator has left never paints over it.
const _GPI_WANT = Object.create(null);
const _GPI_GUARD = createGuardedFetch();
const _GPI_SIG = Object.create(null);       // mount-id -> last-rendered sig
// S144-U-709: mount-id -> the last renderPlayerGpi arguments, so the radar
// repaints its champion names once the champion index lands.
const _GPI_LAST = Object.create(null);
const _GPI_TTL_MS = 5 * 60 * 1000;

const _DEFAULT_MOUNT = "player-gpi-panel";
// S144-U-1084: the modes the route serves. Arena was missing, so an Arena card's
// "View Profile" opened the Rift radar.
const _MODES = ["sr", "aram", "arena"];

// Cache key: one profile per (mode, champion-filter). An empty champion is the
// all-games profile; keeping both in the key lets the drilldown selector switch
// champions without clobbering the all-games view. _mode() is hoisted below.
function _key(mode, champion) {
  const c = (champion == null || champion === "") ? "" : String(champion);
  return _mode(mode) + "|" + c;
}

// SVG geometry. The viewBox is wider than it is tall so the left/right axis
// labels (the longest words - CONSISTENCY / VERSATILITY / OBJECTIVES) have
// horizontal run-off room and do not clip at the box edge. The radar is
// centred in the box; the outer radius leaves a vertical+horizontal margin for
// the labels + score chips drawn just outside each vertex. Eight grid rings at
// 25/50/75/100 give a read-off scale.
const _VB_W = 280;
const _VB_H = 210;
const _CX = _VB_W / 2;         // 140
const _CY = _VB_H / 2;         // 105
const _R = 66;                 // outer radius (score 100) inside the viewBox
const _RINGS = [25, 50, 75, 100];

function _mode(mode) {
  const m = String(mode || "sr").toLowerCase();
  return _MODES.indexOf(m) >= 0 ? m : "sr";
}

// S144-T-3109: a score that can be read (a finite number, or its text), else
// null. +null, +"", +true and +[] are numbers, so a bare cast painted a
// missing score as a real one.
function _num(v) {
  const n = typeof v === "string" && v.trim() !== "" ? Number(v) : v;
  return typeof n === "number" && isFinite(n) ? n : null;
}

// S144-T-3109: the entries of an axis list that are objects; [] for any
// other value.
function _axisList(v) {
  return Array.isArray(v)
    ? v.filter((a) => a && typeof a === "object" && !Array.isArray(a)) : [];
}

// Clamp a score into 0..100 so a stray out-of-range value never pushes a
// vertex outside the grid. An unreadable one is 0; callers that paint ask
// _num() first.
function _clampScore(score) {
  const n = _num(score);
  if (n === null) return 0;
  if (n < 0) return 0;
  if (n > 100) return 100;
  return n;
}

// Vertex on the octagon for axis index i of n, at radius-fraction frac (0..1).
// Angle starts at -90deg (straight up) and walks clockwise so axis 0 sits at
// twelve-o-clock - the conventional radar read.
function _vertex(i, n, frac) {
  const ang = (-Math.PI / 2) + (2 * Math.PI * i / n);
  const r = _R * frac;
  return [
    _round(_CX + r * Math.cos(ang)),
    _round(_CY + r * Math.sin(ang)),
  ];
}

function _round(x) {
  return Math.round(x * 100) / 100;
}

// Fetch + memoize for one mode. ``onLand`` fires once the payload lands, and
// once when an ask fails while the key holds no answer (it then reads back as
// the not-ok envelope, so the panel paints the muted unavailable line instead
// of spinning forever). ``onRetry`` (optional) runs once after a failure's
// back-off, so the caller can ask again.
//
// S144-U-640: the GET runs through web/js/lib/guarded_fetch.js. Before, the
// key was marked in flight until the request answered and any non-2xx or
// network error cached a not-ok envelope for the full 5 min TTL, so a hung
// request pinned the key for the page life, a failed one was asked again by
// nobody for 5 min (not even a second "View Profile" click), and a refresh
// past the TTL that failed replaced a painted radar with the unavailable
// line. Now a request settles as failed after 15 s, only an ok:true body is
// an answer, a failed key is held off 15 s then onRetry runs (at most 3 in a
// row), and a failed refresh keeps the cached answer.
export function fetchPlayerProfile(mode, champion, onLand, onRetry) {
  const key = _key(mode, champion);
  // S144-T-3110: a negative age (the clock stepped back) is not fresh.
  const age = Date.now() - _GPI_TS[key];      // NaN when never answered
  if (_GPI_CACHE[key] && age >= 0 && age < _GPI_TTL_MS) return;
  const params = { mode: _mode(mode) };
  if (champion != null && champion !== "") params.champion = String(champion);
  const qs = new URLSearchParams(params);
  _GPI_GUARD.get(
    key,
    "/api/player-profile?" + qs.toString(),
    (data) => data.ok === true,
    (data) => {
      _GPI_CACHE[key] = data;
      _GPI_TS[key] = Date.now();
      delete _GPI_UNAVAIL[key];
      if (typeof onLand === "function") onLand();
    },
    () => { if (typeof onRetry === "function") onRetry(); },
    () => {
      // A failed refresh keeps the answer already painted.
      if (_GPI_CACHE[key]) return;
      _GPI_UNAVAIL[key] = true;
      if (typeof onLand === "function") onLand();
    });
}

// S144-T-3108: a failed key's envelope carries the mode's champion pool, as
// the loading one does, so a champion whose profile failed keeps the picker
// it was picked in.
export function getCachedPlayerProfile(mode, champion) {
  const key = _key(mode, champion);
  if (_GPI_CACHE[key]) return _GPI_CACHE[key];
  return _GPI_UNAVAIL[key]
    ? { ok: false, reason: "unavailable", champions: _championPool(mode) } : null;
}

export function getPlayerProfileCacheCount() {
  return Object.keys(_GPI_CACHE).length;
}

// HTML-escape the small free-form strings the backend passes through (axis
// labels, mode). Defensive - mirrors the sibling panels before innerHTML.
function _esc(s) {
  return String(s == null ? "" : s)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

// Round a score for display (one decimal, trailing-zero trimmed); "-" when it
// has no reading (S144-T-3109).
function _fmtScore(score) {
  if (_num(score) === null) return "-";
  const n = _clampScore(score);
  return String(Math.round(n * 10) / 10);
}

// Pick a tier class from a 0..100 score so the polygon + overall chip tint
// reads strong / mid / weak at a glance. Thresholds match the operator's
// at-a-glance read: >=60 strong, >=40 mid, else weak; no class (the neutral
// tint) without a reading.
function _scoreTier(score) {
  if (_num(score) === null) return "";
  const n = _clampScore(score);
  if (n >= 60) return "gpi-tier-high";
  if (n >= 40) return "gpi-tier-med";
  return "gpi-tier-low";
}

// Signature for the sig-dedup gate: the whole answer, minus the two keys the
// route adds per request, plus the last-game legend (its age moves with the
// clock). S144-T-3107: it used to name the scores and the match id only, so a
// refresh that moved the game count, window, confidence, tip, champion pool or
// a label kept the old text. A new game that posts the same scores still
// repaints: its match_id is in the answer.
function _signature(payload) {
  if (!payload || typeof payload !== "object") return "_empty";
  return JSON.stringify(payload, (k, v) =>
    (k === "elapsed_ms" || k === "cached" ? undefined : v))
    + "|" + _matchLegend(payload.this_match);
}

// Build the grid rings (concentric octagons) + radial spokes as one SVG string.
function _gridSvg(n) {
  let out = "";
  for (const pct of _RINGS) {
    const pts = [];
    for (let i = 0; i < n; i++) {
      const [x, y] = _vertex(i, n, pct / 100);
      pts.push(x + "," + y);
    }
    out += '<polygon class="gpi-ring" points="' + pts.join(" ") + '" />';
  }
  for (let i = 0; i < n; i++) {
    const [x, y] = _vertex(i, n, 1);
    out += '<line class="gpi-spoke" x1="' + _CX + '" y1="' + _CY
         + '" x2="' + x + '" y2="' + y + '" />';
  }
  return out;
}

// Build the filled data polygon + per-vertex dots from the axis scores. An
// axis with no reading gets no dot, and then no polygon either: a partial
// shape would read as a real one (the _refPolySvg rule, S144-T-3109).
function _dataSvg(axes, tierCls) {
  const n = axes.length;
  const pts = [];
  let dots = "";
  for (let i = 0; i < n; i++) {
    if (_num(axes[i].score) === null) continue;
    const [x, y] = _vertex(i, n, _clampScore(axes[i].score) / 100);
    pts.push(x + "," + y);
    dots += '<circle class="gpi-dot" cx="' + x + '" cy="' + y + '" r="1.6" />';
  }
  if (pts.length < n) return dots;
  return '<polygon class="gpi-area ' + tierCls + '" points="'
       + pts.join(" ") + '" />' + dots;
}

// Overlay dots for the operator's LAST game on the same eight axes. Matched
// by axis KEY (not position) so a backend axis reorder cannot mis-plot a dot;
// axes with a null this-match score (versatility / consistency by contract)
// draw nothing. Returns "" when the payload carries no this_match block so
// the shipped radar renders byte-identical without it.
function _matchDotsSvg(axes, thisMatch) {
  if (!thisMatch) return "";
  const byKey = Object.create(null);
  for (const a of _axisList(thisMatch.axes)) {
    if (a.key != null) byKey[String(a.key)] = a;
  }
  const n = axes.length;
  let out = "";
  for (let i = 0; i < n; i++) {
    const key = axes[i] && axes[i].key;
    const entry = key == null ? null : byKey[String(key)];
    if (!entry || _num(entry.score) === null) continue;
    const [x, y] = _vertex(i, n, _clampScore(entry.score) / 100);
    out += '<circle class="gpi-match-dot" cx="' + x + '" cy="' + y
         + '" r="2.4" />';
  }
  return out;
}

// Target-profile reference polygon: the same eight axes scored over the
// operator's own WINNING games, drawn BEHIND the recent-form polygon so the
// gap between the two reads as "what my winning games look like vs now".
// Matched by axis KEY (not position) so a backend axis reorder cannot skew the
// shape. All-or-nothing: unless every axis resolves to a finite reference
// score the polygon is skipped entirely - a partial ring would read as a real
// shape while silently dropping vertices. Returns "" without a reference block
// so the shipped radar renders byte-identical without it.
function _refPolySvg(axes, reference) {
  if (!reference) return "";
  const byKey = Object.create(null);
  for (const a of _axisList(reference.axes)) {
    if (a.key != null) byKey[String(a.key)] = a;
  }
  const n = axes.length;
  if (n < 3) return "";
  const pts = [];
  for (let i = 0; i < n; i++) {
    const key = axes[i] && axes[i].key;
    const entry = key == null ? null : byKey[String(key)];
    if (!entry || _num(entry.score) === null) return "";
    const [x, y] = _vertex(i, n, _clampScore(entry.score) / 100);
    pts.push(x + "," + y);
  }
  return '<polygon class="gpi-ref-area" points="' + pts.join(" ") + '" />';
}

// One-line legend for the reference polygon, rendered only when the polygon
// actually draws. The count is the number of winning games behind the shape so
// the operator can weigh it (a 5-win reference is thinner than a 20-win one).
function _refLegend(reference) {
  if (!reference || !Array.isArray(reference.axes) || !reference.axes.length) {
    return "";
  }
  const label = reference.label ? String(reference.label) : "winning games";
  const n = reference.n | 0;
  const text = "reference - " + label + (n > 0 ? " (" + n + ")" : "");
  return '<div class="gpi-ref-legend">'
    + '<span class="gpi-ref-swatch"></span>'
    + '<span class="gpi-ref-text">' + _esc(text) + "</span>"
    + "</div>";
}

// Build the axis labels + per-vertex score chips placed just outside the outer
// ring. Label anchoring flips by horizontal position so text does not overrun
// the viewBox edge. These are SVG <text> nodes so they ride the same scale.
function _labelsSvg(axes) {
  const n = axes.length;
  let out = "";
  for (let i = 0; i < n; i++) {
    const ax = axes[i] || {};
    const [x, y] = _vertex(i, n, 1.18);
    const dx = x - _CX;
    let anchor = "middle";
    if (dx > 6) anchor = "start";
    else if (dx < -6) anchor = "end";
    const label = _esc(ax.label || ax.key || "");
    const score = _esc(_fmtScore(ax.score));
    out += '<text class="gpi-axis-label" x="' + x + '" y="' + y
         + '" text-anchor="' + anchor + '">' + label + "</text>";
    out += '<text class="gpi-axis-score" x="' + x + '" y="' + (y + 7)
         + '" text-anchor="' + anchor + '">' + score + "</text>";
  }
  return out;
}

// Build the mode toggle. One button per mode (SR / ARAM / ARENA); the active mode is pressed.
// Each button is --hit-min tall (CSS) so the click target clears the floor.
function _toggleSvgless(activeMode) {
  const m = _mode(activeMode);
  let out = '<div class="gpi-modes" role="group" aria-label="profile mode">';
  for (const mode of _MODES) {
    const on = mode === m ? " gpi-mode-on" : "";
    out += '<button type="button" class="gpi-mode' + on
         + '" data-gpi-mode="' + mode + '"'
         + (mode === m ? ' aria-pressed="true"' : ' aria-pressed="false"')
         + ">" + mode.toUpperCase() + "</button>";
  }
  out += "</div>";
  return out;
}

// S144-U-709: what a person reads for a champion id with no name: the
// index lacks it (Riot shipped the champion after the local DDragon mirror)
// or has not landed yet (the radar repaints on rc:champs-ready). The same
// label champ select uses (S144-U-708); the internal "cid:<n>" token never
// reaches a reader. Option values keep the id. The champion picker is
// capped at 150px (player_gpi.css), where "Unknown champion (12)" measures
// 185px at its font and clips, so its options take the short form; the
// picker's own "All champions" says what the list holds.
const _GPI_UNKNOWN_CHAMP = "Unknown champion";
const _GPI_UNKNOWN_SHORT = "Unknown";

// Resolve a numeric champion id to the name a person reads ("Lee Sin",
// "Wukong", "Kai'Sa"): CHAMPS.byId gives the DDragon id ("LeeSin",
// "MonkeyKing", "Kaisa"), champDisplayName turns it into the display name
// (S144-U-318, as champ select does). Own text keys only. ``short`` asks
// for the picker's short no-name label.
function _champName(cid, short) {
  const m = CHAMPS && CHAMPS.byId;
  const k = cid == null ? "" : String(cid);
  const id = k && m && typeof m === "object" && Object.hasOwn(m, k)
    ? m[k] : null;
  return typeof id === "string" && id
    ? champDisplayName(id) : (short ? _GPI_UNKNOWN_SHORT : _GPI_UNKNOWN_CHAMP);
}

// Coarse relative age for the match legend ("3h ago"). Coarse on purpose -
// the read is "how recent was that game", not a precise timestamp.
function _relAge(ts) {
  const d = Date.now() - ts;
  if (!isFinite(d) || d < 60 * 1000) return "just now";
  const mins = Math.floor(d / 60000);
  if (mins < 60) return mins + "m ago";
  const hours = Math.floor(mins / 60);
  if (hours < 24) return hours + "h ago";
  return Math.floor(hours / 24) + "d ago";
}

// One-line legend for the this-match overlay, rendered under the caption ONLY
// when at least one axis actually drew a dot (an all-null this_match would
// otherwise advertise an invisible overlay). The age suffix requires a real
// epoch-ms timestamp (> 1e12) - seconds / null / garbage omit it fail-soft.
function _matchLegend(thisMatch) {
  if (!thisMatch || !Array.isArray(thisMatch.axes)) return "";
  const any = thisMatch.axes.some((a) => a && a.score != null);
  if (!any) return "";
  let text = "last game - " + _champName(thisMatch.champion_id);
  const ts = thisMatch.game_creation_ts;
  if (typeof ts === "number" && ts > 1e12) {
    text += " - " + _relAge(ts);
  }
  return '<div class="gpi-match-legend">'
    + '<span class="gpi-match-swatch"></span>'
    + '<span class="gpi-match-text">' + _esc(text) + "</span>"
    + "</div>";
}

// Champion drilldown <select>: an "All champions" default plus one option per
// played champ (name + game count), the active champion pre-selected. Populated
// from the payload's mode-wide champions[] pool so every option persists after
// a drilldown. activeChampion "" == the all-games view.
// S144-U-715: two or more options with no name ("Unknown") each take an
// ordinal in pool order ("Unknown 1 (9)", "Unknown 2 (9)"), so no two read
// the same; a lone one keeps "Unknown (n)". In the closed 150px picker the
// "Unknown <k>" part reads whole (up to k = 40); its count may end in an
// ellipsis there, as a long name's does ("Aurelion Sol (12)"), and the open
// list shows it whole.
function _champSelect(champions, activeChampion) {
  const list = Array.isArray(champions) ? champions : [];
  const active = (activeChampion == null ? "" : String(activeChampion));
  const rows = list.map((c) => {
    const cid = String(c && c.champion_id);
    return { cid, n: (c && c.n_games) | 0, name: _champName(cid, true) };
  });
  const unnamed = rows.filter((r) => r.name === _GPI_UNKNOWN_SHORT).length;
  let k = 0;
  let out = '<select class="gpi-champ-select" data-gpi-champ'
          + ' aria-label="filter profile by champion">';
  out += '<option value=""' + (active === "" ? " selected" : "")
       + ">All champions</option>";
  for (const r of rows) {
    const name = unnamed > 1 && r.name === _GPI_UNKNOWN_SHORT
      ? _GPI_UNKNOWN_SHORT + " " + (++k) : r.name;
    out += '<option value="' + _esc(r.cid) + '"'
         + (r.cid === active ? " selected" : "") + ">"
         + _esc(name) + " (" + r.n + ")</option>";
  }
  out += "</select>";
  return out;
}

// Render the panel into ``blockEl``. ``payload`` is the backend response (may
// be null on cold-load -> hidden). ``activeMode`` drives the toggle highlight
// and is read back by the click handler the host wires via onModeChange.
export function renderPlayerGpi(blockEl, payload, activeMode, activeChampion) {
  if (!blockEl) return;
  const sigKey = blockEl.id || "_gpi_default";
  const mode = _mode(activeMode || (payload && payload.mode));
  const champ = (activeChampion == null ? "" : String(activeChampion));
  // S144-U-709: the champion index's arrival changes every name, so it
  // is part of the signature (the rc:champs-ready repaint is not skipped).
  const sig = mode + "::" + champ + "::" + (CHAMPS.ready ? "n" : "-")
    + "::" + _signature(payload);
  _GPI_LAST[sigKey] = { blockEl, payload, activeMode, activeChampion };
  // Cold load (no payload yet) keeps the panel hidden so it does not flash an
  // empty card before the first fetch lands.
  const hide = !payload;
  // S144-U-427: main.js's "View profile" click sets hidden = false on this
  // host before showPlayerGpi(), without a render() call. Skip only when the
  // panel already shows what this payload paints, so a click before the
  // profile lands does not leave an empty visible box.
  if (_GPI_SIG[sigKey] === sig && blockEl.hidden === hide) return;
  _GPI_SIG[sigKey] = sig;

  if (hide) {
    blockEl.hidden = true;
    blockEl.removeAttribute("aria-busy");
    return;
  }
  blockEl.hidden = false;
  // S144-U-695: a key whose ask is still out says so (aria-busy), and a
  // rebuild keeps keyboard focus on the head control that had it.
  const loading = !payload.ok && payload.reason === "loading";
  if (loading) blockEl.setAttribute("aria-busy", "true");
  else blockEl.removeAttribute("aria-busy");
  const refocus = _focusedControl(blockEl);
  _paintBody(blockEl, payload, mode, champ, loading);
  _restoreFocus(blockEl, refocus);
}

// S144-U-695: the head control (mode button or champion picker) that holds
// keyboard focus inside the mount, as a selector that finds its rebuilt
// twin; null when focus is elsewhere. An innerHTML rebuild drops focus to
// the page, so a keyboard press would otherwise lose its place twice: on
// the loading paint and again on the answer's.
function _focusedControl(blockEl) {
  const a = typeof document !== "undefined" ? document.activeElement : null;
  if (!a || !blockEl.contains || !blockEl.contains(a) || !a.getAttribute) {
    return null;
  }
  const m = a.getAttribute("data-gpi-mode");
  if (m) return '[data-gpi-mode="' + _mode(m) + '"]';
  if (a.hasAttribute && a.hasAttribute("data-gpi-champ")) {
    return "[data-gpi-champ]";
  }
  return null;
}

function _restoreFocus(blockEl, selector) {
  if (!selector || !blockEl.querySelector) return;
  const el = blockEl.querySelector(selector);
  if (el && typeof el.focus === "function") el.focus();
}

function _paintBody(blockEl, payload, mode, champ, loading) {

  const champs = (payload && Array.isArray(payload.champions))
    ? payload.champions : [];
  const head = '<div class="gpi-head">'
    + '<span class="gpi-head-title">GPI radar</span>'
    + '<div class="gpi-controls">'
    + _toggleSvgless(mode)
    + (champs.length ? _champSelect(champs, champ) : "")
    + "</div>"
    + "</div>";

  // S144-U-695: a key with no answer yet, ask out -> the head over a
  // loading line naming the key, instead of a hidden mount.
  if (loading) {
    const who = champ ? " for " + _champName(champ) : "";
    blockEl.innerHTML = head
      + '<div class="gpi-msg gpi-msg-dim gpi-loading">Loading '
      + _esc(mode.toUpperCase()) + " profile" + _esc(who) + "...</div>";
    return;
  }

  // Not-ok (503 / network) -> muted unavailable line, never a raw error.
  if (!payload.ok) {
    blockEl.innerHTML = head
      + '<div class="gpi-msg gpi-msg-dim">profile unavailable</div>';
    return;
  }

  // Insufficient sample -> empty-state with the games/min_games read.
  if (payload.confidence === "insufficient") {
    const have = payload.n_games | 0;
    const need = payload.min_games | 0;
    blockEl.innerHTML = head
      + '<div class="gpi-msg">not enough games yet - '
      + have + "/" + need + "</div>";
    return;
  }

  // S144-T-3109: enough games but no radar to draw is not "not enough games".
  const axes = _axisList(payload.axes);
  const n = axes.length;
  if (n < 3) {
    blockEl.innerHTML = head
      + '<div class="gpi-msg gpi-msg-dim">profile unavailable</div>';
    return;
  }
  const overallTier = _scoreTier(payload.overall);
  // S144-T-3111: each legend names a shape, so it shows only with its shape.
  const refPoly = _refPolySvg(axes, payload.reference);
  const matchDots = _matchDotsSvg(axes, payload.this_match);

  const svg = '<svg class="gpi-radar" viewBox="0 0 ' + _VB_W + " " + _VB_H
    + '" preserveAspectRatio="xMidYMid meet" role="img"'
    + ' aria-label="eight-axis player profile radar">'
    + _gridSvg(n)
    + refPoly
    + _dataSvg(axes, overallTier)
    + matchDots
    + _labelsSvg(axes)
    + "</svg>";

  const conf = _esc(String(payload.confidence || ""));
  const caption = '<div class="gpi-caption">'
    + '<span class="gpi-cap-mode">' + _esc(_mode(payload.mode).toUpperCase())
    + "</span>"
    + '<span class="gpi-cap-sep">-</span>'
    + '<span class="gpi-cap-games">' + (payload.n_games | 0) + " games</span>"
    + '<span class="gpi-cap-sep">-</span>'
    + '<span class="gpi-cap-window">last ' + (payload.window | 0) + "</span>"
    + '<span class="gpi-cap-sep">-</span>'
    + '<span class="gpi-cap-conf gpi-conf-' + conf + '">' + conf + "</span>"
    + "</div>";

  const overallBlock = '<div class="gpi-overall ' + overallTier + '">'
    + '<span class="gpi-overall-num">' + _fmtScore(payload.overall) + "</span>"
    + '<span class="gpi-overall-lbl">overall</span>'
    + "</div>";

  // Weakest-axis improvement tip (static, no LLM). Rendered only when the
  // backend names a weakest axis; the axis label is surfaced as the lead chip.
  let tipBlock = "";
  if (payload.tip && payload.weakest_axis) {
    const wax = axes.find((a) => a.key === payload.weakest_axis);
    const waxLabel = wax ? wax.label : payload.weakest_axis;
    tipBlock = '<div class="gpi-tip">'
      + '<span class="gpi-tip-axis">' + _esc(String(waxLabel)) + "</span>"
      + '<span class="gpi-tip-text">' + _esc(String(payload.tip)) + "</span>"
      + "</div>";
  }

  blockEl.innerHTML = head
    + '<div class="gpi-body">'
    + '<div class="gpi-radar-wrap">' + svg + "</div>"
    + overallBlock
    + "</div>"
    + caption
    + (refPoly ? _refLegend(payload.reference) : "")
    + (matchDots ? _matchLegend(payload.this_match) : "")
    + tipBlock;
}

// Standalone entry point. Fetches the profile for ``mode`` and renders into the
// default mount (or ``blockId``). The host that owns the mode toggle wires a
// click handler onto [data-gpi-mode] and re-invokes this with the new mode.
export function showPlayerGpi(mode, blockId, champion) {
  const id = blockId || _DEFAULT_MOUNT;
  const block = document.getElementById(id);
  if (!block) return;
  const m = _mode(mode);
  const c = (champion == null ? "" : String(champion));
  const key = _key(m, c);
  _GPI_WANT[id] = key;
  // S144-U-640: a landing or failure paints, and a retry asks again, only
  // while this mount still shows this key.
  const still = () => _GPI_WANT[id] === key;
  fetchPlayerProfile(m, c,
    () => { if (still()) renderPlayerGpi(block, getCachedPlayerProfile(m, c), m, c); },
    () => { if (still()) showPlayerGpi(m, id, c); });
  // S144-U-695: a key with no answer and no held-off failure paints a
  // loading line now. Before, the null payload HID the mount, so the first
  // "View Profile" click showed nothing and a pressed mode or champion made
  // the whole radar (its toggle and picker too) vanish until the answer
  // landed, up to 15 s on a hung route. A held-off failure still reads back
  // as the unavailable envelope; a direct renderPlayerGpi(el, null) caller
  // keeps the cold-load hide.
  renderPlayerGpi(block,
    getCachedPlayerProfile(m, c) || _loadingPayload(m),
    m, c);
  _wireControls(block);
}

// S144-U-695: the loading stand-in for a key with no answer. It carries the
// mode's champion pool, so a picked champion keeps the picker it was picked in.
function _loadingPayload(mode) {
  return { ok: false, reason: "loading", mode: _mode(mode),
    champions: _championPool(mode) };
}

// The mode's champion pool from any answer already held for that mode (the
// pool is mode-wide), [] when none is.
function _championPool(mode) {
  const prefix = _mode(mode) + "|";
  let champions = [];
  const all = _GPI_CACHE[prefix];
  if (all && Array.isArray(all.champions)) {
    champions = all.champions;
  } else {
    for (const k of Object.keys(_GPI_CACHE)) {
      const p = _GPI_CACHE[k];
      if (k.indexOf(prefix) === 0 && p && Array.isArray(p.champions)) {
        champions = p.champions;
        break;
      }
    }
  }
  return champions;
}

// Read the currently-active mode back from the rendered toggle so the champion
// change handler (which has no mode in scope) re-shows in the right mode.
function _activeMode(block) {
  const on = block && block.querySelector
    ? block.querySelector(".gpi-mode.gpi-mode-on[data-gpi-mode]") : null;
  return _mode(on ? on.getAttribute("data-gpi-mode") : "sr");
}

// Delegate-style wiring for the head controls. Idempotent: one click listener
// (mode toggle) + one change listener (champion drilldown) on the block, stamped
// so repeated showPlayerGpi calls do not stack handlers. Switching mode resets
// the champion filter (the champ pool is per-mode).
function _wireControls(block) {
  if (!block || block.dataset.gpiWired === "1") return;
  block.dataset.gpiWired = "1";
  block.addEventListener("click", (ev) => {
    const btn = ev.target && ev.target.closest
      ? ev.target.closest("[data-gpi-mode]") : null;
    if (!btn) return;
    const next = _mode(btn.getAttribute("data-gpi-mode"));
    showPlayerGpi(next, block.id || _DEFAULT_MOUNT, "");
  });
  block.addEventListener("change", (ev) => {
    const sel = ev.target && ev.target.closest
      ? ev.target.closest("[data-gpi-champ]") : null;
    if (!sel) return;
    showPlayerGpi(_activeMode(block), block.id || _DEFAULT_MOUNT,
                  sel.value || "");
  });
}

// S144-U-709: a radar painted before the champion index landed names every
// champion "Unknown champion"; repaint each shown mount once it lands, with
// the arguments it last painted (focus is kept by renderPlayerGpi).
function _repaintNames() {
  for (const k of Object.keys(_GPI_LAST)) {
    const a = _GPI_LAST[k];
    if (!a || !a.payload || !a.blockEl || a.blockEl.hidden) continue;
    renderPlayerGpi(a.blockEl, a.payload, a.activeMode, a.activeChampion);
  }
}
if (typeof document !== "undefined" && document.addEventListener) {
  document.addEventListener("rc:champs-ready", _repaintNames);
}

// Reset helper for tests (clears in-memory cache + sig stamps).
export function _resetPlayerGpi() {
  for (const k of Object.keys(_GPI_CACHE))    delete _GPI_CACHE[k];
  for (const k of Object.keys(_GPI_TS))       delete _GPI_TS[k];
  for (const k of Object.keys(_GPI_UNAVAIL))  delete _GPI_UNAVAIL[k];
  for (const k of Object.keys(_GPI_WANT))     delete _GPI_WANT[k];
  for (const k of Object.keys(_GPI_SIG))      delete _GPI_SIG[k];
  for (const k of Object.keys(_GPI_LAST))     delete _GPI_LAST[k];
  _GPI_GUARD.reset();
}

export const __test = {
  _mode,
  _key,
  _clampScore,
  _vertex,
  _scoreTier,
  _signature,
  _fmtScore,
  _esc,
  _champName,
  _GPI_UNKNOWN_CHAMP,
  _GPI_UNKNOWN_SHORT,
  _champSelect,
  _matchDotsSvg,
  _matchLegend,
  _refPolySvg,
  _refLegend,
  _GPI_TTL_MS,
  _R,
  _CX,
  _CY,
};
