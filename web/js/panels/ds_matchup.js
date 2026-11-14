// DS-Matchup card. Surfaces the EXISTING 1v1 matchup engine for the
// operator's champion against the ROLE-MATCHED lane opponent - a one-glance
// "all-in / trade / back-off / even" read at the level the engine simulates -
// plus a danger grid covering every committed enemy. Pure presentation over
// the existing engine; no new compute lives here.
//
// BACKLOG F5 (2026-07-20): the headline pairing used to be the LEADING pick
// on the enemy roster (index zero), which is the operator's actual laner only
// by coincidence. It now matches on ROLE. Role is already client-side on both
// feeds this panel is driven from - champ-select cells carry
// `assignedPosition` (the role pip in web/js/panels/champ_select.js renders
// off it) and the live roster carries `liveclient.players[].position`, an LCU
// ROLE STRING built by `liveclient_summary()` in dashboard/_liveclient.py
// from the same allPlayers
// array. No new route and no new backend field.
//
// BACKLOG F1 (2026-07-20): the same per-pair cached /api/ds-matchup call is
// fanned out over all committed enemies and binned into a severity grid, so
// the whole enemy team is readable at a glance and not just the laner.
//
// C-09 (2026-07-24): F1 shipped, but the card still collapsed WHOLE whenever
// the headline (lane) pairing had not landed or came back not-ok - taking the
// four renderable enemy rows down with it and popping the block back in when
// the lane fetch resolved. Per feedback_no_reflow_on_data_absence a scaffold
// whose rows exist keeps its geometry and renders the "-" sentinel; only a
// truly-empty enemy roster is allowed to collapse. The card now scaffolds off
// the grid and hides only when there is nothing at all to show.
//
// Backend wire:
//   GET /api/ds-matchup?champ_a=<slug-or-numeric>&champ_b=<slug-or-numeric>&mode=SR
//   Response (ok=true): {
//     ok, champ_a, champ_b, level_a, level_b, mode,
//     verdict("all_in"|"trade"|"back_off"|"even"),
//     net_swing(-1..1), swing_pct(int 0-100, 50=even),
//     favored("A"|"B"|"even"),
//     pct_a_removed(0..1), pct_b_removed(0..1),
//     dmg_a_to_b, dmg_b_to_a,
//     a_can_full_combo(bool), b_can_full_combo(bool),
//     notes(list[str]), elapsed_ms, cached
//   }
//   Failure: ok=false (reason "no_matchup") or non-200 -> panel hides.
//
// champ_a is read from the champ-select-shaped state (cs.my_champion, the
// operator's own numeric LCU id); champ_b is drawn per enemy from
// cs.their_team. Every id resolves to a DDragon slug via resolveChampNames
// (imported from cc_conditional_pressure.js, exactly as ds_profile.js does).
// S144-U-393: the slug is the KEY (fetch, cache, sig); every name a person
// paints or hears goes through champDisplayName ("Kaisa" -> "Kai'Sa").
//
// Discipline: pure ESM, ASCII only, per-key cache + TTL, sig-dedup gate,
// inflight guard, no DOM writes outside renderDsMatchup(). Fail-soft on
// null / empty / not-ok payloads (hide via the hidden attr). Mirrors the
// ds_profile.js module shape. ASCII only - no unicode arrows / em-dashes.

import { resolveChampNames } from './cc_conditional_pressure.js';
import { findLocalCell } from '../lib/local_cell.js';
import { champDisplayName } from '../lib/items_index.js';

const _DSM_CACHE = Object.create(null);     // cacheKey -> response JSON
const _DSM_INFLIGHT = Object.create(null);
const _DSM_TS = Object.create(null);
const _DSM_SIG = Object.create(null);       // mount-id -> last-rendered sig
const _DSM_TTL_MS = 5 * 60 * 1000;          // matches backend TTL

// The repo-wide no-data sentinel (CLAUDE.md: empty dashboard cells render
// "-"). A single hyphen, never a double - the double reads as a truncation.
const _EMPTY = "-";

// S144-U-391: the words a screen reader hears in place of the "-" sentinel
// (the U-383 wording). Painted nowhere: .dsm-sr is a 1px clipped box.
const _SR_ABSENT = "not available";

// S144-U-393: the name a person reads for a DDragon id ("Kaisa" -> "Kai'Sa",
// "DrMundo" -> "Dr. Mundo", "MonkeyKing" -> "Wukong"), via champDisplayName
// (S144-U-318, champions_index.json nameById). An id the index does not
// hold keeps the id; empty and the "-" sentinel pass through. Idempotent:
// no display name is another champion's id (measured over the index).
function _display(slug) {
  const t = String(slug == null ? "" : slug).trim();
  if (!t || t === _EMPTY) return t;
  return champDisplayName(t);
}

// S144-U-391: a champion name for the head or a grid row. A slug that has not
// resolved off the CHAMPS index yet still paints the "-" sentinel, but hidden
// from a screen reader, which hears "unknown champion" instead of a dash.
function _nameHtml(text) {
  const t = String(text == null ? "" : text);
  if (t && t !== _EMPTY) return _esc(t);
  return `<span aria-hidden="true">${_EMPTY}</span>`
    + `<span class="dsm-sr">unknown champion</span>`;
}

// S144-U-392: a champion name inside spoken words (an aria-label or a .dsm-sr
// sentence), never shortened and never the "-" sentinel.
function _plainName(text) {
  const t = _display(text);
  return (t && t !== _EMPTY) ? t : "unknown champion";
}

// S144-U-392: which side a landed pairing favours - "A", "B" or "even". The
// backend's own `favored` wins (routes_ds_matchup.py _favored: net_swing at
// or past +-_FAVOR_BAND 0.05, so swing about 48-52 is "even"); a payload
// without it falls back to the same band over net_swing, then to the side of
// 50 the painted swing sits on. Mirrors the backend so the words never
// contradict it (verifier round 1).
const _FAVOR_BAND = 0.05;
function _favouredSide(payload, swing) {
  const f = String((payload && payload.favored) || "").toLowerCase();
  if (f === "a") return "A";
  if (f === "b") return "B";
  if (f === "even") return "even";
  const ns = payload ? payload.net_swing : null;
  if (ns != null && ns !== "" && isFinite(+ns)) {
    if (+ns >= _FAVOR_BAND) return "A";
    if (+ns <= -_FAVOR_BAND) return "B";
    return "even";
  }
  return swing > 50 ? "A" : swing < 50 ? "B" : "even";
}

// S144-U-392: whose swing a painted "62%" is. swing_pct is champ A's reading
// on a 0-100 scale, 50 = even (routes_ds_matchup.py: positive net_swing =
// A favored), so the words name A as the owner and say who it favours.
// swing is the clamped integer the marker and the row paint; side is
// _favouredSide's answer.
function _swingWords(swing, champA, champB, side) {
  const a = _plainName(champA);
  const who = side === "A" ? `favours ${a}`
    : side === "B" ? `favours ${_plainName(champB)}` : "even";
  return `${a}'s swing ${swing}%, ${who}`;
}

// S144-U-392: the name of a landed swing bar - the swing, then whose health
// each painted "removed" figure is. The figure under A's end label is
// pct_b_removed (A's combo into B), the one under B's is pct_a_removed.
function _swingBarLabel(payload) {
  const a = _plainName(payload.champ_a);
  const b = _plainName(payload.champ_b);
  const swing = _clampSwing(payload.swing_pct);
  return `${_swingWords(swing, a, b, _favouredSide(payload, swing))}.`
    + ` ${a}'s combo removes ${_pctRemoved(payload.pct_b_removed)}% of ${b}'s health;`
    + ` ${b}'s combo removes ${_pctRemoved(payload.pct_a_removed)}% of ${a}'s health`;
}

function _cacheKey(champA, champB, mode) {
  return `${champA || ""}|${champB || ""}|${(mode || "SR").toUpperCase()}`;
}

// Map a verdict string onto its chip modifier class. Unknown / missing
// verdicts fall back to the neutral "even" tint so a partial payload still
// renders a chip.
function _verdictClass(verdict) {
  const v = String(verdict || "").toLowerCase();
  if (v === "all_in") return "dsm-all_in";
  if (v === "trade") return "dsm-trade";
  if (v === "back_off") return "dsm-back_off";
  return "dsm-even";
}

// Human label for the verdict chip. ASCII only (no arrows).
function _verdictLabel(verdict) {
  const v = String(verdict || "").toLowerCase();
  if (v === "all_in") return "ALL IN";
  if (v === "trade") return "TRADE";
  if (v === "back_off") return "BACK OFF";
  return "EVEN";
}

// Clamp swing_pct into 0..100 so a stray out-of-range value never positions
// the marker outside the bar. Non-numeric collapses to 50 (even / center).
function _clampSwing(pct) {
  const n = +pct;
  if (!isFinite(n)) return 50;
  if (n < 0) return 0;
  if (n > 100) return 100;
  return Math.round(n);
}

// Convert a 0..1 removed fraction into a clamped integer percent for the
// end labels. Non-numeric collapses to 0 (fail-soft).
function _pctRemoved(frac) {
  const n = +frac;
  if (!isFinite(n)) return 0;
  if (n < 0) return 0;
  if (n > 1) return 100;
  return Math.round(n * 100);
}

// Short display name for the bar end labels and the grid rows. Keeps the
// label compact so both ends fit the bar width (and the grid's champion
// column, test_ds_matchup_grid_fits.py) at 10 characters. S144-U-393: it
// shortens the DISPLAY name, cutting on a word where one fits ("Twisted
// Fate" -> "Twisted", "Nunu & Willump" -> "Nunu"), else at 10 characters
// ("Mordekaiser" -> "Mordekaise"). ASCII only.
const _SHORT_MAX = 10;
function _shortName(name) {
  const s = _display(name);
  if (!s) return "-";
  if (s.length <= _SHORT_MAX) return s;
  const cut = s.lastIndexOf(" ", _SHORT_MAX);
  const word = cut > 0 ? s.slice(0, cut).replace(/[^A-Za-z0-9.']+$/, "") : "";
  return word.length >= 3 ? word : s.slice(0, _SHORT_MAX);
}

// S144-U-393: a short painted name a screen reader must not hear cut. A
// name that fits paints and speaks once; a cut one paints the short form
// aria-hidden and speaks the whole name in a .dsm-sr beside it.
function _shortNameHtml(name) {
  const full = _display(name);
  if (!full || full === _EMPTY) return _nameHtml(full);
  const short = _shortName(full);
  if (short === full) return _esc(full);
  return `<span aria-hidden="true">${_esc(short)}</span>`
    + `<span class="dsm-sr">${_esc(full)}</span>`;
}

// --- F5 role matching -------------------------------------------------
//
// Both feeds speak the same LCU role vocabulary (TOP / JUNGLE / MIDDLE /
// BOTTOM / UTILITY) with case drift plus a "NONE" sentinel in the role-less
// modes (ARAM, Arena). Aliases fold the short spellings RC renders elsewhere
// (_ROLE_FROM_LCU in champ_select.js). An unknown or NONE role returns "",
// which is the signal to fall back to pick order.
const _ROLE_ALIASES = {
  TOP: "TOP",
  JUNGLE: "JUNGLE", JUNGLER: "JUNGLE", JNG: "JUNGLE",
  MIDDLE: "MIDDLE", MID: "MIDDLE",
  BOTTOM: "BOTTOM", BOT: "BOTTOM", ADC: "BOTTOM",
  UTILITY: "UTILITY", SUPPORT: "UTILITY", SUP: "UTILITY",
};

const _ROLE_SHORT = {
  TOP: "TOP", JUNGLE: "JNG", MIDDLE: "MID", BOTTOM: "BOT", UTILITY: "SUP",
};

function _normRole(pos) {
  const s = String(pos == null ? "" : pos).trim().toUpperCase();
  if (!s || s === "NONE") return "";
  return _ROLE_ALIASES[s] || "";
}

// Compact role label for the grid pip. "" when the role is unknown so the
// pip collapses rather than rendering a placeholder.
function _roleShort(pos) {
  return _ROLE_SHORT[_normRole(pos)] || "";
}

// The operator's own role. The active-match synthetic cs mirrors the live
// is_active roster row onto cs.my_position; a champ-select cs carries it on
// the local cell (mirrors _csvResolveRole in champ_select.js). Neither is
// required - "" degrades to pick order, the pre-F5 behavior.
function _myRole(cs) {
  if (!cs) return "";
  const direct = _normRole(cs.my_position);
  if (direct) return direct;
  // S144-T-1714: the -1 "no local cell" sentinel matches no row.
  const mine = findLocalCell(cs);
  return _normRole(mine && mine.assignedPosition);
}

// Normalize cs.their_team into [{id, role}] rows, dropping uncommitted cells
// (championId 0) and capping at a full roster. Reads assignedPosition (the
// champ-select cell field) with `position` as the alternate spelling.
function _enemyRows(cs) {
  const raw = (cs && Array.isArray(cs.their_team)) ? cs.their_team : [];
  const out = [];
  for (const p of raw) {
    if (!p || typeof p !== "object") continue;
    const id = (p.championId | 0) || 0;
    if (id <= 0) continue;
    out.push({ id: id, role: _normRole(p.assignedPosition || p.position) });
    if (out.length >= 5) break;
  }
  return out;
}

// F5: index of the ROLE-MATCHED lane opponent. Falls back to the first
// committed enemy when the operator's role is unknown (ARAM / Arena report
// NONE) or no enemy declares the matching role - which reproduces the
// pre-fix leading-pick behavior exactly rather than hiding the card.
function _laneOpponentIdx(rows, myRole) {
  const want = _normRole(myRole);
  if (want) {
    for (let i = 0; i < rows.length; i += 1) {
      if (rows[i].role === want) return i;
    }
  }
  return rows.length ? 0 : -1;
}

// --- F1 danger binning ------------------------------------------------
//
// verdict is the primary signal (it is the engine's own call); swing_pct only
// breaks ties inside "even" so a lopsided-but-even cell still leans. Returns
// a modifier suffix read red -> green from the OPERATOR's point of view.
function _severity(payload) {
  if (!payload || !payload.ok) return "unknown";
  const v = String(payload.verdict || "").toLowerCase();
  if (v === "all_in") return "good";
  if (v === "trade") return "lean-good";
  if (v === "back_off") return "bad";
  const swing = _clampSwing(payload.swing_pct);
  if (swing >= 58) return "lean-good";
  if (swing <= 42) return "lean-bad";
  return "even";
}

// Fetch + memoize. Returns nothing - caller re-renders on next tick when the
// cache lands. ``onLand`` is an optional re-render callback.
export function fetchDsMatchup(champA, champB, mode, onLand) {
  if (!champA || !champB) return;
  const key = _cacheKey(champA, champB, mode);
  const fresh = _DSM_CACHE[key] && _DSM_TS[key]
                && (Date.now() - _DSM_TS[key]) < _DSM_TTL_MS;
  if (fresh || _DSM_INFLIGHT[key]) return;
  _DSM_INFLIGHT[key] = true;
  const qs = new URLSearchParams({
    champ_a: String(champA),
    champ_b: String(champB),
    mode: String(mode || "SR").toUpperCase(),
  });
  fetch("/api/ds-matchup?" + qs.toString(), { cache: "no-store" })
    .then((r) => (r.ok ? r.json() : null))
    .then((data) => {
      _DSM_INFLIGHT[key] = false;
      if (data) {
        _DSM_CACHE[key] = data;
        _DSM_TS[key] = Date.now();
        if (typeof onLand === "function") onLand();
      }
    })
    .catch(() => { _DSM_INFLIGHT[key] = false; });
}

export function getCachedDsMatchup(champA, champB, mode) {
  return _DSM_CACHE[_cacheKey(champA, champB, mode)] || null;
}

export function getDsMatchupCacheCount() {
  return Object.keys(_DSM_CACHE).length;
}

// Pure-function signature builder for the sig-dedup gate. Anything that
// changes the rendered card (champs, verdict, swing, removed pcts) should
// change the sig so an unchanged payload skips the innerHTML rebuild.
function _signature(payload, grid) {
  const head = (!payload || !payload.ok)
    ? (payload && payload.reason ? `_${payload.reason}` : "_empty")
    : [
      payload.champ_a || "",
      payload.champ_b || "",
      String(payload.verdict || ""),
      _clampSwing(payload.swing_pct),
      _pctRemoved(payload.pct_a_removed),
      _pctRemoved(payload.pct_b_removed),
      // S144-U-392: the spoken side can move while the painted swing does not
      // (backend band edge), so it rides the sig.
      _favouredSide(payload, _clampSwing(payload.swing_pct)),
    ].join("|");
  // The grid re-renders on any cell landing / changing, so its own shape has
  // to be part of the sig or a late-landing enemy fetch would be swallowed.
  // C-09: champA rides the tail because a pending headline draws its names off
  // the lane CELL, so a champ change while the fetch is still in flight has to
  // move the sig or the dedup gate would pin the stale pairing.
  const cells = Array.isArray(grid) ? grid : [];
  const tail = cells.map((c) => [
    c && c.champ ? c.champ : "",
    c && c.champA ? c.champA : "",
    c && c.role ? c.role : "",
    c && c.isLane ? "L" : "",
    _severity(c && c.payload),
    (c && c.payload && c.payload.ok) ? _clampSwing(c.payload.swing_pct) : "-",
    (c && c.payload && c.payload.ok)
      ? _favouredSide(c.payload, _clampSwing(c.payload.swing_pct)) : "-",
  ].join(":")).join(",");
  return head + "#" + tail;
}

// HTML-escape the small free-form strings (champ names, notes) the backend
// passes through. Mirrors the defensive escaping the sibling champ-select
// panels use before innerHTML.
function _esc(s) {
  return String(s == null ? "" : s)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

// Build the casts-gate note lines. The backend notes list is rendered
// verbatim (escaped); a full-combo marker is appended per side when the
// engine reports the champ can land its full combo. Returns an HTML string.
// S144-U-392: the "full combo" chip is aria-hidden - the sentence beside it
// already says it, so a screen reader hears "full combo" once, not twice.
function _notesHtml(payload) {
  const lines = [];
  // S144-U-393: a sentence, so the whole display name (spoken and painted).
  const aName = _plainName(payload.champ_a);
  const bName = _plainName(payload.champ_b);
  const chip = `<span class="dsm-cast" aria-hidden="true">full combo</span>`;
  if (payload.a_can_full_combo) {
    lines.push(
      `<div class="dsm-note dsm-note-cast">`
      + `${chip} ${_esc(aName)} lands full combo`
      + `</div>`
    );
  }
  if (payload.b_can_full_combo) {
    lines.push(
      `<div class="dsm-note dsm-note-cast">`
      + `${chip} ${_esc(bName)} lands full combo`
      + `</div>`
    );
  }
  const notes = Array.isArray(payload.notes) ? payload.notes : [];
  for (const n of notes) {
    const t = _esc(n);
    if (t) lines.push(`<div class="dsm-note">${t}</div>`);
  }
  return lines.join("");
}

// F1 danger grid. One row per committed enemy: role pip, champion, verdict,
// swing. The role-matched laner is flagged so the grid and the headline card
// visibly agree about which pairing the swing bar above describes. A cell
// whose fetch has not landed renders a muted placeholder rather than
// reflowing the grid when it arrives (no-reflow-on-data-absence).
function _gridHtml(grid) {
  const cells = Array.isArray(grid) ? grid : [];
  if (cells.length < 2) return "";  // a lone enemy IS the headline card
  // C-09: every handed row renders, INCLUDING one whose fetch is still in
  // flight and one whose slug has not resolved off the CHAMPS index yet. The
  // row keeps its footprint and shows the sentinel; it never waits to exist.
  // AUDIT (HIERARCHY): only claim a lane match when one actually happened.
  // In the role-less modes (ARAM / Arena) _laneOpponentIdx falls back to pick
  // order, so marking that row "lane opponent" and tinting it would assert a
  // pairing the data never established. Without a resolved role the grid is a
  // flat threat list - no marker, no claim.
  const roleMatched = cells.some((c) => c && c.isLane && _normRole(c.role));
  const rows = cells.map((c) => {
    const p = c && c.payload;
    const ok = !!(p && p.ok);
    const sev = _severity(p);
    const role = _roleShort(c && c.role);
    const lane = (roleMatched && c && c.isLane) ? " is-lane" : "";
    const nm = _shortNameHtml(c && c.champ);
    const verdict = ok ? _esc(_verdictLabel(p.verdict)) : _EMPTY;
    const swingN = ok ? _clampSwing(p.swing_pct) : 50;
    const swing = ok ? `${swingN}%` : _EMPTY;
    const empty = ok ? "" : " is-empty";
    // S144-U-391: a row whose pairing has not landed keeps its two painted
    // "-" sentinels but hides them from a screen reader, which hears the
    // champion followed by "not available" instead of "Garen - -".
    const hide = ok ? "" : ` aria-hidden="true"`;
    const sr = ok ? "" : `<span class="dsm-sr">${_SR_ABSENT}</span>`;
    // S144-U-394: the title promises "lane opponent marked"; the tint is the
    // mark a sighted user gets, this hidden word is the one a reader hears.
    const laneSr = lane ? `<span class="dsm-sr">lane opponent</span>` : "";
    // S144-U-392: a landed row paints "62%" but says whose swing it is and
    // who it favours ("Jinx's swing 62%, favours Jinx"), once.
    const swingSr = ok
      ? `<span class="dsm-sr">${_esc(_swingWords(
        swingN, (c && c.champA) || p.champ_a, (c && c.champ) || p.champ_b,
        _favouredSide(p, swingN)))}</span>`
      : "";
    return (
      `<li class="dsm-grid-cell dsm-sev-${sev}${lane}${empty}">`
      + `<span class="dsm-grid-role">${_esc(role)}</span>`
      + `<span class="dsm-grid-champ">${nm}</span>`
      + laneSr
      + sr
      + `<span class="dsm-grid-verdict"${hide}>${verdict}</span>`
      + `<span class="dsm-grid-swing" aria-hidden="true">${swing}</span>`
      + swingSr
      + `</li>`
    );
  }).join("");
  const title = roleMatched
    ? "Enemy team - lane opponent marked"
    : "Enemy team";
  // S144-U-394: the list is named by the title it paints (an aria-label, not
  // an id reference: the card can mount in more than one block), and the
  // painted title is aria-hidden so a reader hears it once, as the list's
  // name, not again as loose text run on after the notes.
  return (
    `<div class="dsm-grid">`
    + `<div class="dsm-grid-title" aria-hidden="true">${title}</div>`
    + `<ul class="dsm-grid-list" aria-label="${title}">${rows}</ul>`
    + `</div>`
  );
}

// Render the matchup card into the provided element. payload is the backend
// response for the LANE opponent (may be null on cold-load); grid is the
// optional per-enemy severity list. Hides on null / not-ok payloads.
export function renderDsMatchup(blockEl, payload, grid) {
  if (!blockEl) return;
  const cells = Array.isArray(grid) ? grid : [];
  const sigKey = blockEl.id || "_dsm_default";
  const sig = _signature(payload, cells);
  const ok = !!(payload && payload.ok);
  // C-09 no-reflow gate. Collapsing is correct ONLY for truly-no-data-anywhere
  // (no committed enemies at all, and the plain two-arg call every existing
  // caller still makes). A pending or dead HEADLINE over a populated roster is
  // a scaffold: it keeps its geometry and renders sentinels.
  const collapse = !ok && !cells.length;
  // S144-U-427: renderDsMatchupForChampSelect() and active_match.js
  // _amRenderDsCluster hide this card themselves, without a render() call.
  // Skip only when the card already shows what this payload paints, so the
  // same pairing coming back with the same cached payload brings it back.
  if (_DSM_SIG[sigKey] === sig && blockEl.hidden === collapse) return;
  _DSM_SIG[sigKey] = sig;

  if (collapse) {
    blockEl.hidden = true;
    return;
  }
  blockEl.hidden = false;

  // Role of the pairing the swing bar describes, so the operator can see the
  // headline is their LANE and not just whoever picked first (F5). The cell
  // also carries the names, which is what lets the pending head still say
  // WHICH pairing it is waiting on instead of going blank.
  const laneCell = cells.find((c) => c && c.isLane) || cells[0] || null;
  const champA = ok ? payload.champ_a : (laneCell && laneCell.champA);
  const champB = ok ? payload.champ_b : (laneCell && laneCell.champ);
  const aName = _nameHtml(_display(champA));
  const bName = _nameHtml(_display(champB));
  // The end labels are aria-hidden drawing (the bar's own name speaks).
  const aShort = _esc(_shortName(champA));
  const bShort = _esc(_shortName(champB));
  const verdictCls = ok ? _verdictClass(payload.verdict) : "dsm-even is-empty";
  const verdictLbl = ok ? _esc(_verdictLabel(payload.verdict)) : _EMPTY;
  const swing = ok ? _clampSwing(payload.swing_pct) : 50;
  const swingCls = ok ? "dsm-swing" : "dsm-swing is-empty";
  const aRemoved = ok ? `${_pctRemoved(payload.pct_a_removed)}% removed` : _EMPTY;
  const bRemoved = ok ? `${_pctRemoved(payload.pct_b_removed)}% removed` : _EMPTY;
  const notes = ok ? _notesHtml(payload) : "";
  const gridHtml = _gridHtml(cells);
  const laneRole = _esc(_roleShort(laneCell && laneCell.role));
  const laneTag = laneRole
    ? `<span class="dsm-head-lane">${laneRole} lane</span>`
    : "";

  // S144-U-391: a pending headline hides its "-" chip and its placeholder
  // swing bar (names and "-" pcts only, no reading) from a screen reader,
  // which hears "DS matchup <a> vs <b> not available".
  const hide = ok ? "" : ` aria-hidden="true"`;
  const sr = ok ? "" : `<span class="dsm-sr">${_SR_ABSENT}</span>`;
  // S144-U-392: a landed swing bar is one named image (the swing, then whose
  // health each "removed" figure is); its track and painted end labels are
  // drawing only, so a reader no longer hears two bare "% removed" figures.
  const bar = ok
    ? ` role="img" aria-label="${_esc(_swingBarLabel(payload))}"`
    : hide;

  blockEl.innerHTML = (
    `<div class="dsm-head">`
    + `<span class="dsm-head-title">DS matchup</span>`
    + `<span class="dsm-head-sub">${aName} vs ${bName}</span>`
    + laneTag
    + `<span class="dsm-verdict ${verdictCls}"${hide}>${verdictLbl}</span>`
    + sr
    + `</div>`
    + `<div class="${swingCls}"${bar}>`
    + `<div class="dsm-swing-track" aria-hidden="true">`
    + `<span class="dsm-swing-mid"></span>`
    + `<span class="dsm-swing-marker" style="--dsm-swing:${swing}%"></span>`
    + `</div>`
    + `<div class="dsm-swing-ends" aria-hidden="true">`
    + `<span class="dsm-swing-end dsm-swing-end-a">`
    + `${aShort} <span class="dsm-swing-pct">${bRemoved}</span>`
    + `</span>`
    + `<span class="dsm-swing-end dsm-swing-end-b">`
    + `<span class="dsm-swing-pct">${aRemoved}</span> ${bShort}`
    + `</span>`
    + `</div>`
    + `</div>`
    + (notes ? `<div class="dsm-notes">${notes}</div>` : "")
    + gridHtml
  );
}

// Entry point. Mirrors renderDsProfileForChampSelect(cs): read the operator's
// champion (champ_a = cs.my_champion) plus every committed enemy from
// cs.their_team, resolve the slugs, fetch each pairing, and render the
// ROLE-MATCHED laner as the headline card (F5) over a per-enemy danger grid
// (F1). ``blockId`` defaults to the DS-cluster mount but is overridable for
// tests. Every pairing rides the SAME per-pair cached /api/ds-matchup route -
// no new route, no new backend field.
export function renderDsMatchupForChampSelect(cs, blockId) {
  const block = document.getElementById(blockId || "csv-sugg-ds-matchup");
  if (!block) return;
  const myId = (cs && (cs.my_champion | 0)) || 0;
  if (myId <= 0) {
    block.hidden = true;
    return;
  }
  const rows = _enemyRows(cs);
  if (!rows.length) {
    block.hidden = true;
    return;
  }
  const champA = resolveChampNames([myId])[0] || "";
  if (!champA) {
    // CHAMPS index not yet loaded - keep hidden, resolves next tick.
    block.hidden = true;
    return;
  }
  const mode = "SR";
  const laneIdx = _laneOpponentIdx(rows, _myRole(cs));
  const grid = [];
  for (let i = 0; i < rows.length; i += 1) {
    const champB = resolveChampNames([rows[i].id])[0] || "";
    // C-09: a committed enemy whose slug has not resolved off the CHAMPS index
    // yet still OCCUPIES a row - dropping it and re-adding it when the index
    // lands is exactly the reflow this slice removes. No slug means no fetch,
    // so the row simply carries the sentinel until the next tick resolves it.
    if (champB) fetchDsMatchup(champA, champB, mode, _dsmOnLand);
    grid.push({
      champ: champB,
      champA: champA,
      role: rows[i].role,
      isLane: (i === laneIdx),
      payload: champB ? getCachedDsMatchup(champA, champB, mode) : null,
    });
  }
  if (!grid.length) {
    block.hidden = true;
    return;
  }
  // The lane row can drop out if its slug failed to resolve; the leading
  // resolved enemy is the same fallback _laneOpponentIdx already uses.
  const lane = grid.find((c) => c.isLane) || grid[0];
  lane.isLane = true;
  renderDsMatchup(block, lane.payload, grid);
}

// Re-render hook fired when a fetch lands. The orchestrator wires the real
// champ-select scheduler in champ_select.js; this module-local default is a
// no-op so the panel is safe to import standalone (tests + cold mount).
let _dsmScheduleRender = null;
function _dsmOnLand() {
  if (typeof _dsmScheduleRender === "function") _dsmScheduleRender();
}
export function setDsMatchupScheduler(fn) {
  _dsmScheduleRender = (typeof fn === "function") ? fn : null;
}

// Reset helper for tests (clears in-memory cache + sig stamps).
export function _resetDsMatchup() {
  for (const k of Object.keys(_DSM_CACHE))    delete _DSM_CACHE[k];
  for (const k of Object.keys(_DSM_INFLIGHT)) delete _DSM_INFLIGHT[k];
  for (const k of Object.keys(_DSM_TS))       delete _DSM_TS[k];
  for (const k of Object.keys(_DSM_SIG))      delete _DSM_SIG[k];
}

export const __test = {
  _cacheKey,
  _verdictClass,
  _verdictLabel,
  _clampSwing,
  _pctRemoved,
  _shortName,
  _shortNameHtml,
  _display,
  _signature,
  _notesHtml,
  _esc,
  _nameHtml,
  _plainName,
  _favouredSide,
  _swingWords,
  _swingBarLabel,
  _normRole,
  _roleShort,
  _myRole,
  _enemyRows,
  _laneOpponentIdx,
  _severity,
  _gridHtml,
  _DSM_TTL_MS,
};
