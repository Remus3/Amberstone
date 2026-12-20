/* Post-Game win-prob "phases that mattered" graph (PGR reframe S3 -
 * docs/PGR_REFRAME_S2.md staging S3).
 *
 * The aggregator-G-style "what swung the game" curve. post_game_phases.js
 * already renders the top-3 swing events as CARDS under the AI Analysis
 * tab; this panel adds the GRAPH - an inline SVG line of the team win
 * probability over game time, with the high-impact swing events plotted
 * as annotated dots.
 *
 * Source: GET /api/post-game-wpa (the same route post_game_phases.js
 * fetches). It returns events[] (each {game_time, type, wpa, prob_before,
 * prob_after, actor_team, victim, subtype}), top_phases[], frame_count,
 * model. prob_after is the team-100 win-probability AFTER the event.
 *
 * Win-prob is intrinsically team-100 from the model. We map team-100 ->
 * ally/enemy via the operator's side so the curve reads "MY win prob":
 * when the operator is on team 200 we plot 1 - prob_after (and the
 * baseline stays at 50%). The shade above/below 50% is therefore always
 * "ahead / behind for US".
 *
 * Inline SVG only - no external chart lib. Idempotent render. Fail-soft
 * hidden when ok=false or events empty (event modes, very old matches,
 * pre-Match-V5 imports) - the same fail-soft contract as the phases
 * cards next to it.
 */

import { releaseBody } from "../lib/helpers.js";

const MOUNT_ID = "pgr-winprob-mount";

// SVG geometry (unitless). Only the curve's box stretches to the card; the
// labels, dots and flag marks are placed beside it by percentage, so nothing
// scales them (S144-U-1060).
const VB_W = 600;
const VB_H = 180;
const PAD_L = 40; // y-axis labels
const PAD_R = 12;
const PAD_T = 12;
const PAD_B = 22; // x-axis time labels
const PLOT_W = VB_W - PAD_L - PAD_R;
const PLOT_H = VB_H - PAD_T - PAD_B;

// A swing event is "annotatable" when its absolute WPA clears this. The
// top_phases the route already ranks always qualify; this catches extra
// big swings if the route did not surface enough.
const _DOT_ABS_WPA = 0.03;
const _MAX_DOTS = 6;

function _escHtml(s) {
  const div = document.createElement("div");
  div.textContent = String(s == null ? "" : s);
  return div.innerHTML;
}

function _isMock() {
  return !!(document.body && document.body.dataset.uiMock === "1");
}

function _fmtMmSs(seconds) {
  const n = Math.max(0, Math.floor(Number(seconds) || 0));
  const m = Math.floor(n / 60);
  const s = n % 60;
  return `${m}:${s < 10 ? "0" : ""}${s}`;
}

function _fmtSignedPP(wpa) {
  const pp = Number(wpa) * 100;
  const sign = pp >= 0 ? "+" : "";
  return `${sign}${pp.toFixed(1)}pp`;
}

function _typeLabel(t, subtype) {
  switch (t) {
    case "CHAMPION_KILL":
      return "Kill";
    case "BUILDING_KILL":
      return subtype && /INHIB/i.test(subtype) ? "Inhibitor" : "Tower";
    case "ELITE_MONSTER_KILL": {
      if (!subtype) return "Objective";
      const s = String(subtype).toUpperCase();
      if (s.includes("BARON")) return "Baron";
      if (s.includes("HERALD")) return "Herald";
      if (s.includes("HORDE")) return "Grubs";
      if (s.includes("DRAGON")) return "Dragon";
      return "Objective";
    }
    default:
      return String(t || "Event");
  }
}

/**
 * S144-T-1824 / 1825: a payload number, or null. Only a finite number or a
 * non-blank numeric string counts. `Number("")`, `Number(" ")`,
 * `Number(null)` and `Number(false)` are all 0 and `Number(true)` is 1, so a
 * bare Number() read a blank prob_after as a 0% win chance; a non-numeric or
 * infinite game_time turned every curve coordinate into NaN.
 */
function _num(v) {
  if (typeof v === "number") return isFinite(v) ? v : null;
  if (typeof v === "string" && v.trim() !== "") {
    const n = Number(v);
    return isFinite(n) ? n : null;
  }
  return null;
}

/**
 * S144-T-1827: the operator's side as 100 / 200, or 0 when unknown. Every
 * consumer (curve mirror, dot sign, header label, chart class) reads this
 * ONE value, so a string "200" can no longer mirror the curve while the
 * header still says "team-100 win probability".
 */
function _side(operatorTeam) {
  const n = _num(operatorTeam);
  return n === 100 || n === 200 ? n : 0;
}

/**
 * Map an event's actor team to "ally" / "enemy" relative to the operator.
 * Returns "neutral" when either side is unknown.
 */
function _eventSide(actorTeam, operatorTeam) {
  const me = _side(operatorTeam);
  const actor = _side(actorTeam);
  if (!actor || !me) return "neutral";
  return actor === me ? "ally" : "enemy";
}

/**
 * Convert the model's team-100 win-prob into the operator's "MY win prob".
 * When the operator is on team 200 the value is mirrored about 0.5. An
 * absent or non-numeric probability reads as unknown (0.5), never as 0.
 */
function _myWinProb(prob100, operatorTeam) {
  const p = _num(prob100);
  if (p === null) return 0.5;
  if (_side(operatorTeam) === 200) return 1 - p;
  return p;
}

/**
 * Normalize one event / phase row for plotting: {row, t, p}, or null when
 * its game_time or prob_after is not a finite number (S144-T-1824 / 1825).
 */
function _plottable(row) {
  if (!row || typeof row !== "object") return null;
  const t = _num(row.game_time);
  const p = _num(row.prob_after);
  if (t === null || p === null) return null;
  return { row, t, p };
}

/** Build the {x,y} pixel point for a (game_time, win_prob) pair. */
function _point(t, prob, tMin, tSpan) {
  const fx = tSpan > 0 ? (t - tMin) / tSpan : 0;
  const x = PAD_L + fx * PLOT_W;
  // y inverted: prob 1.0 at top, 0.0 at bottom.
  const y = PAD_T + (1 - Math.max(0, Math.min(1, prob))) * PLOT_H;
  return { x, y };
}

/** The same point as percentages of the plot box, for the unscaled marks. */
function _pct(p) {
  return {
    x: `${(((p.x - PAD_L) / PLOT_W) * 100).toFixed(2)}%`,
    y: `${(((p.y - PAD_T) / PLOT_H) * 100).toFixed(2)}%`,
  };
}

/**
 * S144-U-1077: the fill between the curve and the 50% line, cut at that line,
 * so the part above it takes the "ahead" colour and the part below it the
 * "behind" colour, as the legend says. One polygon took the colour of the last
 * value, and painted a lost lead as behind from the first minute.
 */
function _areaHtml(pts, yMid) {
  const edge = [{ x: PAD_L, y: yMid }, ...pts, { x: PAD_L + PLOT_W, y: yMid }];
  const cut = [];
  edge.forEach((p, i) => {
    const o = edge[i - 1];
    if (o && (o.y - yMid) * (p.y - yMid) < 0) {
      const k = (yMid - o.y) / (p.y - o.y);
      cut.push({ x: o.x + (p.x - o.x) * k, y: yMid });
    }
    cut.push(p);
  });
  const part = (cls, pick) => {
    const ps = cut.map((p) => ({ x: p.x, y: pick(p.y, yMid) }));
    if (ps.every((p) => p.y === yMid)) return "";
    const at = ps.map((p) => `${p.x.toFixed(1)},${p.y.toFixed(1)}`).join(" ");
    return `<polygon class="pwp-area ${cls}" points="${at}"></polygon>`;
  };
  // y grows downward: the smaller y is the part above the line.
  return part("pwp-area-ally", Math.min) + part("pwp-area-enemy", Math.max);
}

/**
 * Build the SVG markup string for the win-prob curve.
 * `events` is the ascending-by-time event list; operatorTeam 100/200/0.
 */
const FLAG_LABEL = "you flagged";

/**
 * RM-638: one vertical marker per in-game "mark this moment" press
 * (payload.you_flagged, core/moment_marks.py) at its game_time_s, clamped
 * into the plotted time range. A <title> carries the "you flagged M:SS"
 * label (same hover contract as the swing dots); .pwp-flag-hit is the
 * unpainted strip that makes the thin line easy to hover. Pure string build.
 */
function _flagMarksHtml(flags, tMin, tMax, tSpan) {
  return (flags || [])
    .filter((f) => f && isFinite(Number(f.game_time_s)))
    .map((f) => {
      const t = Math.max(tMin, Math.min(tMax, Number(f.game_time_s)));
      const { x } = _pct(_point(t, 0.5, tMin, tSpan));
      const title = `${FLAG_LABEL} ${_fmtMmSs(f.game_time_s)}`;
      return (
        `<g class="pwp-flag-mark"><title>${_escHtml(title)}</title>` +
        `<svg x="${x}" aria-hidden="true">` +
        `<rect class="pwp-flag-hit" x="-6" y="0" width="12" height="100%"></rect>` +
        `<line class="pwp-flag" x1="0" y1="0" x2="0" y2="100%"></line>` +
        `<polygon class="pwp-flag-head" points="0,6 -4,0 4,0"></polygon>` +
        `</svg></g>`
      );
    })
    .join("");
}

function _svgHtml(events, topPhases, operatorTeam, flags) {
  const side = _side(operatorTeam);
  const evs = (Array.isArray(events) ? events : [])
    .map(_plottable)
    .filter(Boolean)
    .sort((a, b) => a.t - b.t);
  if (evs.length < 2) return "";

  const times = evs.map((e) => e.t);
  const tMin = Math.min(...times, 0);
  const tMax = Math.max(...times);
  const tSpan = tMax - tMin || 1;

  // Curve points (operator-perspective win prob over time).
  const pts = evs.map((e) => _point(e.t, _myWinProb(e.p, side), tMin, tSpan));
  const polyPts = pts.map((p) => `${p.x.toFixed(1)},${p.y.toFixed(1)}`).join(" ");

  // 50% baseline.
  const yMid = PAD_T + 0.5 * PLOT_H;

  // Swing dots: top_phases first, then any extra big swing not already in.
  // A phase row is plotted only with a finite game_time AND prob_after
  // (S144-T-1824 / 1825: a missing prob_after drew the dot at 0%), clamped
  // into the plotted time range, and de-duplicated on the NUMERIC time so
  // 300 and "300" are one swing, not two stacked dots.
  const dotSrc = [];
  const seen = new Set();
  (Array.isArray(topPhases) ? topPhases : []).forEach((raw) => {
    const d = _plottable(raw);
    if (!d || seen.has(d.t)) return;
    dotSrc.push(d);
    seen.add(d.t);
  });
  evs.forEach((e) => {
    if (dotSrc.length >= _MAX_DOTS) return;
    if (seen.has(e.t)) return;
    if (Math.abs(_num(e.row.wpa) || 0) >= _DOT_ABS_WPA) {
      dotSrc.push(e);
      seen.add(e.t);
    }
  });

  const dots = dotSrc
    .slice(0, _MAX_DOTS)
    .map((d) => {
      const e = d.row;
      const t = Math.max(tMin, Math.min(tMax, d.t));
      const p = _pct(_point(t, _myWinProb(d.p, side), tMin, tSpan));
      // good for us when our prob rose: ally-killed or enemy-objective
      // is already encoded in the wpa sign from team-100 perspective.
      const wpa = _num(e.wpa) || 0;
      const wpaMine = side === 200 ? -wpa : wpa;
      const sign = wpaMine > 0 ? "pos" : wpaMine < 0 ? "neg" : "zero";
      const label = _typeLabel(e.type, e.subtype);
      const title = `${label} ${_fmtMmSs(d.t)} ${_fmtSignedPP(wpaMine)}`;
      return (
        `<circle class="pwp-dot pwp-dot-${sign}" cx="${p.x}" ` +
        `cy="${p.y}" r="5"><title>${_escHtml(title)}</title></circle>`
      );
    })
    .join("");

  const yTop = PAD_T;
  const yBot = PAD_T + PLOT_H;
  // x-axis end-time label.
  const tMaxLabel = _fmtMmSs(tMax);

  return (
    `<svg class="pwp-svg" role="img" ` +
    `aria-label="win probability over game time">` +
    `<svg class="pwp-plot" viewBox="${PAD_L} ${PAD_T} ${PLOT_W} ${PLOT_H}" ` +
    `preserveAspectRatio="none" width="100%" height="100%" aria-hidden="true">` +
    // axis frame
    `<line class="pwp-axis" x1="${PAD_L}" y1="${yTop}" x2="${PAD_L}" y2="${yBot}"></line>` +
    `<line class="pwp-axis" x1="${PAD_L}" y1="${yBot}" x2="${PAD_L + PLOT_W}" y2="${yBot}"></line>` +
    // 50% baseline
    `<line class="pwp-baseline" x1="${PAD_L}" y1="${yMid.toFixed(1)}" ` +
    `x2="${(PAD_L + PLOT_W).toFixed(1)}" y2="${yMid.toFixed(1)}"></line>` +
    // shaded area
    _areaHtml(pts, yMid) +
    // the curve
    `<polyline class="pwp-line" points="${polyPts}"></polyline>` +
    `</svg>` +
    // RM-638 "you flagged" markers (under the dots so a dot stays hoverable)
    _flagMarksHtml(flags, tMin, tMax, tSpan) +
    // swing dots
    dots +
    // y labels
    `<text class="pwp-ylab" x="-6" y="0%" dy="0.35em">100%</text>` +
    `<text class="pwp-ylab" x="-6" y="50%" dy="0.35em">50%</text>` +
    `<text class="pwp-ylab" x="-6" y="100%" dy="0.35em">0%</text>` +
    // x labels
    `<text class="pwp-xlab" x="0%" y="100%" dy="1.3em">0:00</text>` +
    `<text class="pwp-xlab pwp-xlab-end" x="100%" y="100%" dy="1.3em">` +
    `${_escHtml(tMaxLabel)}</text>` +
    `</svg>`
  );
}

function _cardHtml(payload, operatorTeam) {
  const events = Array.isArray(payload && payload.events) ? payload.events : [];
  const topPhases = Array.isArray(payload && payload.top_phases) ? payload.top_phases : [];
  const flags = Array.isArray(payload && payload.you_flagged) ? payload.you_flagged : [];
  const side = _side(operatorTeam);
  const svg = _svgHtml(events, topPhases, side, flags);
  if (!svg) return "";
  const flagHint = flags.length
    ? `<span class="pwp-legend-hint">dashed marker = ${FLAG_LABEL} (${flags.length})</span>`
    : "";
  const modelTag =
    payload.model === "trained"
      ? `model v${payload.model_version || "?"}`
      : "fallback estimator";
  // S144-T-1826: event_count reached innerHTML raw. Only a non-negative
  // whole number is shown; anything else falls back to the events length.
  const rawCount = _num(payload.event_count);
  const evCount =
    rawCount !== null && rawCount >= 0 && Number.isInteger(rawCount)
      ? rawCount
      : events.length;
  const sideNote = side ? "your win probability" : "team-100 win probability";
  return (
    `<div class="pwp-card">` +
    `<div class="pwp-head">` +
    `<span class="pwp-title">WIN PROBABILITY - PHASES THAT MATTERED</span>` +
    `<span class="pwp-sub">${_escHtml(sideNote)} over the match . ${_escHtml(evCount)} event${evCount === 1 ? "" : "s"} . ${_escHtml(modelTag)}</span>` +
    `</div>` +
    `<div class="pwp-chart pwp-${side ? "sided" : "neutral"}">` +
    svg +
    `</div>` +
    `<div class="pwp-legend">` +
    `<span class="pwp-legend-item pwp-ally">above 50% = ahead</span>` +
    `<span class="pwp-legend-item pwp-enemy">below 50% = behind</span>` +
    `<span class="pwp-legend-hint">hover a dot for the swing</span>` +
    flagHint +
    `</div>` +
    `</div>`
  );
}

/**
 * Render the win-prob graph from a /api/post-game-wpa payload. Idempotent.
 * operatorTeam (100/200/0) controls the ally/enemy perspective.
 */
export function renderWinprob(payload, operatorTeam) {
  const mount = document.getElementById(MOUNT_ID);
  if (!mount) return;
  mount.ariaBusy = null;
  const ok = payload && payload.ok;
  const events = Array.isArray(payload && payload.events) ? payload.events : [];
  if (!ok || events.length < 2) {
    mount.innerHTML = "";
    mount.hidden = true;
    return;
  }
  try {
    const html = _cardHtml(payload, operatorTeam);
    mount.innerHTML = html;
    mount.hidden = !html;
  } catch (_e) {
    mount.innerHTML = "";
    mount.hidden = true;
  }
}

/**
 * Fetch /api/post-game-wpa for the given match + render the graph. Under
 * ?ui_mock=1 the fetch short-circuits to the local fixture so the audit
 * capture stands without a populated corpus. operatorTeam (100/200) lets
 * the curve read as "MY win prob"; caller derives it from the
 * /api/last-match enriched.team_id (the reliable operator-side source).
 */
// S144-T-1828: request generation. Every renderPgrWinprob() / clearWinprob()
// call takes a new one, and a fetch only renders while its generation is still
// the latest, so a slow answer for an earlier match (or one that lands after
// a mode switch cleared the panel) never redraws or hides the newer state.
let _gen = 0;
// S144-U-1089: the last graph drawn and its match id. A request that fails
// (refused, a 5xx, a body that is not JSON) says nothing about the match, so
// a failed refresh of the same match draws this again instead of hiding it.
let _kept = null;

export function renderPgrWinprob(matchId, operatorTeam) {
  const mount = document.getElementById(MOUNT_ID);
  if (!mount) return;
  const gen = ++_gen;
  if (_kept && _kept.matchId !== matchId) {
    _kept = null;
    // S144-U-1090: the graph on the page is another game's. Until this game's
    // answer lands it only holds the room (pgr_winprob.css, aria-busy).
    mount.ariaBusy = "true";
  }
  const renderIfCurrent = (data) => {
    if (gen !== _gen) return;
    _kept = { matchId, data };
    renderWinprob(data, operatorTeam);
  };
  if (_isMock()) {
    fetch("/data/ui_mock/pgr_winprob.json", { cache: "no-store" })
      .then((r) => (r && r.ok ? r.json() : releaseBody(r)))
      .then((data) => renderIfCurrent(data || { ok: false }))
      .catch(() => renderIfCurrent({ ok: false }));
    return;
  }
  if (!matchId) {
    renderWinprob({ ok: false }, operatorTeam);
    return;
  }
  const url = `/api/post-game-wpa?match_id=${encodeURIComponent(matchId)}`;
  fetch(url, { headers: { Accept: "application/json" } })
    // S144-T-1829: a non-2xx answer is a failure, never a payload to draw.
    .then((r) => {
      if (r && r.ok) return r.json();
      releaseBody(r);
      if (r && r.status >= 500) throw new Error(`HTTP ${r.status}`);
      return { ok: false };
    })
    .then((data) => renderIfCurrent(data))
    .catch((err) => {
      if (gen !== _gen) return;
      try {
        console.warn("[pgr-winprob] fetch failed:", err);
      } catch (_) {}
      renderWinprob(_kept ? _kept.data : { ok: false }, operatorTeam);
    });
}

/** S144-U-1101: the graph before its first answer, a full card that is hidden
 *  but for its title and "loading..." (pgr_winprob.css, aria-busy), so the
 *  lists under it do not drop when the answer lands. */
export function waitWinprob() {
  const at = (game_time) => ({ game_time, prob_after: 0.5 });
  renderWinprob({ ok: true, events: [at(0), at(60)], event_count: 10,
                  model: "trained", model_version: 1 }, 100);
  const mount = document.getElementById(MOUNT_ID);
  if (mount) mount.ariaBusy = "true";
}

/** Hide the panel (non-SR modes / no timeline) and void any in-flight fetch. */
export function clearWinprob() {
  _gen += 1;
  _kept = null;
  renderWinprob({ ok: false }, 0);
}

// --- test hooks -----------------------------------------------------
export const __test = {
  _num,
  _side,
  _plottable,
  _myWinProb,
  _eventSide,
  _point,
  _svgHtml,
  _cardHtml,
  _flagMarksHtml,
  FLAG_LABEL,
  _typeLabel,
  _fmtMmSs,
  _fmtSignedPP,
  VB_W,
  VB_H,
};
