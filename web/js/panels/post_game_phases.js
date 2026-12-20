/* s220 PGR S2: phases-that-mattered panel.
 *
 * Renders the top-3 timeline events ranked by absolute Win Probability
 * Added (WPA) for the most-recent match. WPA is computed server-side
 * by core.post_game_score over the Match-V5 timeline cached in
 * rewind_history.db. Backend endpoint: GET /api/post-game-wpa.
 *
 * The panel mounts inside #lm-wpa-wrap which lives under the AI
 * Analysis tab of the Last Match (Post Game Review) view (s220 S4
 * reframe; pre-S4 it was the Timeline tab). It holds its room and reads
 * "loading..." until the first answer (waitPhases) - the route fails-soft
 * to ok=false on matches without timeline coverage (event modes, very old
 * matches, pre-Match-V5 imports), and then the panel leaves the page.
 *
 * Card layout per phase:
 *   [#1] [game_time]  EVENT TYPE  +X.X% wpa
 *        prob: P_before -> P_after
 *        actor team 100/200 (ally/enemy if we knew the operator's side)
 *
 * The route's wpa / prob_before / prob_after are the team-100 win chance.
 * All three are turned into the operator's own before they are drawn, as
 * pgr_winprob.js does (S144-T-3080); when the side is unknown they stay
 * team-100 and the footer says so (S144-T-3081).
 *
 * Actor-team -> "ally"/"enemy" mapping is derived from the operator's
 * team in /api/last-match (data.match.tracked_side is 100 or 200).
 *
 * Junk-input contract (s144 lane-8 true audit, S144-T-1830..1835; pinned
 * by post_game_phases.test.mjs):
 *   - a number is read only when it is finite or a non-blank numeric
 *     string (_num); null, "", a boolean, NaN or Infinity is unknown and
 *     prints "-" (clock) or "?" (probability, wpa, counts), never 0%,
 *     "NaN%" or "Infinity:NaN";
 *   - a probability is clamped into 0..100%;
 *   - a team is 100 or 200 or unknown; an unknown actor or operator team
 *     reads neutral, never "Enemy";
 *   - a non-array top_phases hides the panel, a non-object row is skipped;
 *   - a superseded, cleared or non-2xx fetch never redraws the panel.
 */

import { releaseBody } from "../lib/helpers.js";

function _escHtml(s) {
  const div = document.createElement("div");
  div.textContent = String(s == null ? "" : s);
  return div.innerHTML;
}

/** Finite number, or a non-blank numeric string; anything else is null. */
function _num(v) {
  if (typeof v === "number") return Number.isFinite(v) ? v : null;
  if (typeof v === "string" && v.trim() !== "") {
    const n = Number(v);
    return Number.isFinite(n) ? n : null;
  }
  return null;
}

/** A non-negative whole number, or null. */
function _count(v) {
  const n = _num(v);
  return n !== null && n >= 0 && Number.isInteger(n) ? n : null;
}

/** 100 or 200, else 0 (unknown). Accepts the numeric string form. */
function _team(v) {
  const n = _num(v);
  return n === 100 || n === 200 ? n : 0;
}

function _fmtMmSs(seconds) {
  const v = _num(seconds);
  if (v === null) return "-";
  const n = Math.max(0, Math.floor(v));
  const m = Math.floor(n / 60);
  const s = n % 60;
  return `${m}:${s < 10 ? "0" : ""}${s}`;
}

function _fmtPct(p) {
  const v = _num(p);
  if (v === null) return "?";
  return `${Math.round(Math.min(1, Math.max(0, v)) * 100)}%`;
}

/** A team-100 win chance as the operator's own; an unknown one stays null. */
function _myProb(prob100, mirror) {
  const v = _num(prob100);
  return v !== null && mirror ? 1 - v : v;
}

/** A team-100 wpa as the operator's own; an unknown one stays null. */
function _myWpa(wpa100, mirror) {
  const v = _num(wpa100);
  return v !== null && mirror ? -v : v;
}

/**
 * WPA text plus its sign ("pos" / "neg" / "zero"), both taken from the
 * value as DISPLAYED: one decimal below 10%, none at or above it (a value
 * that rounds up to 10.0 drops the decimal too), and a value that rounds
 * to 0.0 prints "0.0%" with no sign and the zero tint.
 */
function _wpa(wpa) {
  const v = _num(wpa);
  if (v === null) return { text: "?", sign: "zero" };
  const abs = Math.abs(v) * 100;
  const tenth = Math.round(abs * 10) / 10;
  if (tenth === 0) return { text: "0.0%", sign: "zero" };
  const sign = v > 0 ? "pos" : "neg";
  const mark = v > 0 ? "+" : "-";
  const body = tenth >= 10 ? String(Math.round(abs)) : tenth.toFixed(1);
  return { text: `${mark}${body}%`, sign };
}

function _typeLabel(t, subtype) {
  const sub = typeof subtype === "string" ? subtype.toUpperCase() : "";
  switch (t) {
    case "CHAMPION_KILL":     return "Kill";
    case "BUILDING_KILL":
      return sub.includes("INHIB") ? "Inhibitor" : "Tower";
    case "ELITE_MONSTER_KILL": {
      if (sub.includes("BARON"))    return "Baron";
      if (sub.includes("HERALD"))   return "Herald";
      if (sub.includes("HORDE"))    return "Grubs";
      if (sub.includes("ATAKHAN"))  return "Atakhan";
      if (sub.includes("DRAGON"))   return "Dragon";
      return "Objective";
    }
    default:
      return typeof t === "string" && t ? t : "Event";
  }
}

/**
 * Map actor team (100/200) to "ally" / "enemy" relative to the
 * operator's side. Returns "neutral" when either side is unknown
 * (anything but 100 or 200).
 */
function _teamSide(actorTeam, operatorTeam) {
  const actor = _team(actorTeam);
  const me = _team(operatorTeam);
  if (!actor || !me) return "neutral";
  return actor === me ? "ally" : "enemy";
}

function _isRow(p) {
  return p !== null && typeof p === "object" && !Array.isArray(p);
}

function _footText(payload, operatorTeam) {
  let evCount = _count(payload.event_count);
  if (evCount === null && Array.isArray(payload.events)) evCount = payload.events.length;
  let modelTag = "fallback estimator";
  if (payload.model === "trained") {
    const version = _count(payload.model_version);
    const n = _count(payload.n_samples);
    modelTag = `model v${version === null ? "?" : version}`
      + (n === null ? "" : ` (n=${n})`);
  }
  const whose = _team(operatorTeam) ? "" : " - blue side win chance";
  return `${evCount === null ? "?" : evCount} event${evCount === 1 ? "" : "s"} analyzed - ${modelTag}${whose}`;
}

/**
 * Render the top phases into #lm-wpa-list. Idempotent - safe to call
 * repeatedly; cleans up the container each invocation.
 */
export function renderPhases(payload, operatorTeam) {
  const wrap = document.getElementById("lm-wpa-wrap");
  const list = document.getElementById("lm-wpa-list");
  const foot = document.getElementById("lm-wpa-foot");
  if (!wrap || !list) return;
  wrap.ariaBusy = null;

  const ok = _isRow(payload) && payload.ok === true;
  const phases = ok && Array.isArray(payload.top_phases)
    ? payload.top_phases.filter(_isRow)
    : [];
  if (!phases.length) {
    wrap.hidden = true;
    list.innerHTML = "";
    if (foot) foot.textContent = "";
    return;
  }

  // The numbers are from the team-100 perspective. When the operator was on
  // team 200, mirror them, so text and colour both mean "good for us".
  const mirror = _team(operatorTeam) === 200;
  const rows = phases.map((p, idx) => {
    const rank      = idx + 1;
    const clock     = _fmtMmSs(p.game_time);
    const label     = _typeLabel(p.type, p.subtype);
    const wpa       = _wpa(_myWpa(p.wpa, mirror));
    const probLine  = `${_fmtPct(_myProb(p.prob_before, mirror))} -> `
                    + _fmtPct(_myProb(p.prob_after, mirror));
    const side      = _teamSide(p.actor_team, operatorTeam);
    const sideLabel = side === "ally" ? "Ally"
                    : (side === "enemy" ? "Enemy" : "");
    return `<li class="lm-wpa-row" data-side="${side}" data-sign="${wpa.sign}">
      <span class="lm-wpa-rank">#${rank}</span>
      <span class="lm-wpa-clock">${_escHtml(clock)}</span>
      <span class="lm-wpa-label">${_escHtml(label)}</span>
      <span class="lm-wpa-wpa">${_escHtml(wpa.text)}</span>
      <span class="lm-wpa-prob">${_escHtml(probLine)}</span>
      <span class="lm-wpa-side">${_escHtml(sideLabel)}</span>
    </li>`;
  }).join("");
  list.innerHTML = rows;
  wrap.hidden = false;

  if (foot) foot.textContent = _footText(payload, operatorTeam);
}

// Request generation: every fetch, clear or empty-id call bumps it, and a
// fetch only renders (or hides on failure) while it is still the newest.
let _gen = 0;
// S144-U-1089: the last list drawn and its match id. A request that fails
// (refused, a 5xx, a body that is not JSON) says nothing about the match, so
// a failed refresh of the same match draws this again instead of hiding it.
let _kept = null;

/**
 * Fetch /api/post-game-wpa for the given match id and render. The
 * operatorTeam (100 or 200) lets the panel label phases ally/enemy.
 * Caller is expected to know operatorTeam from the /api/last-match
 * response (data.match.tracked_side). A non-2xx answer hides the panel,
 * except that a 5xx keeps the list already drawn for this match; a fetch
 * superseded by a newer call or by clearPhases() is dropped.
 */
export function fetchAndRenderPhases(matchId, operatorTeam) {
  const gen = ++_gen;
  if (_kept && _kept.matchId !== matchId) {
    _kept = null;
    // S144-U-1090: the list on the page is another game's. Until this game's
    // answer lands it only holds the room (pgr_winprob.css, aria-busy).
    const wrap = document.getElementById("lm-wpa-wrap");
    if (wrap) wrap.ariaBusy = "true";
  }
  if (!matchId) {
    renderPhases({ ok: false }, operatorTeam);
    return;
  }
  const url = `/api/post-game-wpa?match_id=${encodeURIComponent(matchId)}`;
  fetch(url, { headers: { "Accept": "application/json" } })
    .then((r) => {
      if (r && r.ok) return r.json();
      if (r && r.status < 500 && gen === _gen) _kept = null;
      throw (releaseBody(r), new Error(`HTTP ${r ? r.status : "?"}`));
    })
    .then((data) => {
      if (gen !== _gen) return;
      _kept = null;
      renderPhases(data, operatorTeam);
      _kept = { matchId, data };
    })
    .catch((err) => {
      if (gen !== _gen) return;
      try { console.warn("[post-game-phases] fetch failed:", err); } catch (_) {}
      renderPhases(_kept ? _kept.data : { ok: false }, operatorTeam);
    });
}

/**
 * S144-U-1101: the list before its first answer, a full one that is hidden
 * but for its title and "loading..." (pgr_winprob.css, aria-busy), so the
 * parts under it do not drop when the answer lands.
 */
export function waitPhases() {
  const row = { type: "CHAMPION_KILL", game_time: 0, wpa: 0, prob_before: 0.5,
                prob_after: 0.5, actor_team: 100 };
  renderPhases({ ok: true, top_phases: [row, row, row], event_count: 0 }, 100);
  const wrap = document.getElementById("lm-wpa-wrap");
  if (wrap) wrap.ariaBusy = "true";
}

/**
 * Hide the panel. Used when the operator switches to a non-SR match
 * (TFT / Arena) where WPA is not meaningful. Voids any fetch in flight.
 */
export function clearPhases() {
  _gen += 1;
  _kept = null;
  renderPhases({ ok: false });
}
