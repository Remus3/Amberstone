/* Post-Game lane / role comparison (PGR reframe S4 -
 * docs/PGR_REFRAME_S2.md staging S4).
 *
 * Operator vs lane opponent (same role slot): final gold / cs / damage /
 * kill-participation, each as a head-to-head bar with a +/- delta.
 *
 * IMPORTANT data note (verified live 2026-06-02): the /api/last-match
 * payload carries NO team_position field and NO per-participant @N
 * timeline. enriched.timeline.series is a TEAM-AGGREGATE diff (operator
 * team minus enemy, signed) - not per-lane. So the lane pairing uses the
 * Riot participant-slot convention (roster is in canonical participant
 * order: pid 1-5 = team A in role order TOP/JG/MID/ADC/SUP, 6-10 = team B
 * same order; the same-role enemy is the cross-team slot, pid +/- 5), and
 * the comparison uses FINAL-game stats.
 *
 *   @N (gold@10 / cs@10) is LIVE (PGR S5): the builder now folds a
 *   per-participant snapshot from the Match-V5 timeline (frame nearest the
 *   10-minute mark) onto each roster row as gold_at_n / cs_at_n /
 *   at_n_minute. When present on BOTH me + opponent the card leads with a
 *   gold@N / cs@N head-to-head row; absent (event modes / pre-timeline
 *   rows) it degrades to final stats only. Never fabricated.
 *
 * Mode-aware: SR-style modes pair lanes; ARAM / Arena have no role slots,
 * so the panel hides (fail-soft). Mounts inside the PGR view (Build tab).
 * Idempotent render.
 *
 * S144-T-2967..2971 (true-audit): a stat the payload does not carry is never
 * drawn as 0 (its row is left out, a KDA part reads "-"); a roster row that
 * is not an object is skipped; the slot pairing is used only on a roster
 * whose slots really split 1-5 / 6-10 by team.
 */
import { CHAMPS, DDRAGON_FALLBACK_VERSION } from "../lib/items_index.js";
import { releaseBody } from "../lib/helpers.js";
import { matchFamily } from "../lib/match_family.js";

const MOUNT_ID = "pgr-lane-compare-mount";

// Modes with a lane-opponent pairing. Mirrors the _setPhases SR gate in
// last_match.js - the win-prob model + lane pairing both apply to SR-shape
// games only (CLASSIC / Ranked / Draft / Normal).
const _LANE_MODE_RE = /CLASSIC|SR|RANKED|DRAFT|NORMAL/i;

// S144-U-459: the stored mode is read only as honest text (a trimmed
// string, else ''), the same reader as last_match.js _modeText. String()
// let a list ["Ranked Solo"] pass the gate as SR and a list ["ARAM"] or 5
// hide the card, while _setPhases read the same junk as no mode recorded.
function _textOf(v) {
  return typeof v === "string" ? v.trim() : "";
}

// S144-U-521: an ARAM or Arena game has no lane slots whatever the stored
// mode text says. The store row's mode (ARAM / ARENA) already hides the
// card; with no mode text the enriched queue, game mode or map does it, so
// a payload without one never pairs pid +/- 5 on an ARAM or Arena roster
// (Arena team_id is a 100 / 200 half of the lobby, so its KP would be over
// half a lobby). Maps: 12 Howling Abyss, 30 Arena.
//
// S144-U-914: the queue and game mode are read through lib/match_family.js
// matchFamily, the reader the rest of the review uses (S144-U-911), not a
// hand-kept 450 / 2400 / 1700 / 1710 / 1750 list read only as a number. So
// a 720 ARAM Clash, 920 Poro King or ARAM Mayhem-variant game, a "720" or
// "1750" string id and the store word ARENA as the game mode hide the card,
// as they already read ARAM / ARENA in the pill and the chart above it.
const _NO_LANE_MAPS = Object.freeze([12, 30]);

function _noLaneGame(enriched) {
  const e = enriched || {};
  return matchFamily(e.queue_id, e.game_mode) !== "sr"
    || _NO_LANE_MAPS.includes(e.map_id);
}

function _isMock() {
  return !!(document.body && document.body.dataset.uiMock === "1");
}

// S144-U-554: the output lands inside double-quoted attributes (the icon
// alt / src / onerror), so the double quote is escaped too (the
// pgr_build_wpa.js / pgr_loadout.js form); text content renders the same.
function _escHtml(s) {
  const div = document.createElement("div");
  div.textContent = String(s == null ? "" : s);
  return div.innerHTML.replace(/"/g, "&quot;");
}

function _ddragonVer() {
  return (CHAMPS && CHAMPS.version) || DDRAGON_FALLBACK_VERSION;
}

// A key counts only as text: an id like "constructor" resolves through
// Object.prototype to a function (S144-T-2970).
function _champKey(cid) {
  return _textOf(CHAMPS && CHAMPS.byId && CHAMPS.byId[String(cid)]);
}

function _champIconTag(cid) {
  const key = _champKey(cid);
  if (!key) return '<span class="plc-champ-noimg"></span>';
  const ver = _ddragonVer();
  const local = `/data/ddragon/${ver}/img/champion/${key}.png`;
  const cdn = `https://ddragon.leagueoflegends.com/cdn/${ver}/img/champion/${key}.png`;
  // The CDN path is a JSON string literal inside the handler, and the whole
  // handler is attribute-escaped, so a quote of either kind in the key
  // neither ends the attribute nor the script string (S144-U-554).
  const onErr =
    `if(this.dataset.cdn){this.style.display='none';}` +
    `else{this.dataset.cdn='1';this.src=${JSON.stringify(cdn)};}`;
  return (
    `<img class="plc-champ-icon" src="${_escHtml(local)}" alt="${_escHtml(key)}"` +
    ` loading="lazy" onerror="${_escHtml(onErr)}">`
  );
}

// A stat counts only when it is a finite number >= 0; anything else (absent,
// null, text, NaN) is "not recorded" = null, never 0 (S144-T-2967).
function _stat(v) {
  return typeof v === "number" && Number.isFinite(v) && v >= 0
    ? Math.round(v) : null;
}

function _rowsOf(roster) {
  return Array.isArray(roster)
    ? roster.filter((p) => p && typeof p === "object") : [];
}

function _fmtThousands(n) {
  return n.toLocaleString("en-US");
}

/** "K/D/A", with "-" for a part that is not recorded. */
function _kda(p) {
  return [p.kills, p.deaths, p.assists]
    .map((v) => { const n = _stat(v); return n === null ? "-" : String(n); })
    .join("/");
}

/** Total kills for a team_id across the roster (for KP), or null when a
 *  teammate's kills are not recorded (a short total inflates the KP). */
function _teamKills(roster, teamId) {
  let total = 0;
  for (const p of _rowsOf(roster)) {
    if (p.team_id !== teamId) continue;
    const k = _stat(p.kills);
    if (k === null) return null;
    total += k;
  }
  return total;
}

/** Kill participation percent for one participant against its team total, or
 *  null when it cannot be computed. A team with no kills reads 0. */
function _kpPct(p, roster) {
  const teamK = _teamKills(roster, p.team_id);
  const kills = _stat(p.kills);
  const assists = _stat(p.assists);
  if (teamK === null || kills === null || assists === null) return null;
  if (teamK === 0) return 0;
  const pct = Math.round(((kills + assists) / teamK) * 100);
  return pct > 100 ? null : pct;
}

/**
 * Pick the lane opponent for the operator via the participant-slot
 * convention. Returns the enemy participant at the same role slot, or
 * null when it cannot be resolved (no is_me / no cross-slot match).
 *
 * The convention holds only when slots 1-5 are one team and 6-10 the other.
 * A short custom game numbers its players without gaps (a 3v3 is 1-3 / 4-6),
 * so pid +/- 5 would name an enemy from another slot: no pairing there
 * (S144-T-2969).
 */
function _laneOpponent(roster) {
  const rs = _rowsOf(roster);
  const me = rs.find((p) => p.is_me);
  if (!me) return null;
  const pid = me.participant_id;
  const isSlot = (v) => Number.isInteger(v) && v >= 1 && v <= 10;
  // Every row is checked, the operator's own included.
  for (const p of rs) {
    if (!isSlot(p.participant_id) || p.team_id == null) return null;
    const sameHalf = (p.participant_id <= 5) === (pid <= 5);
    if (sameHalf !== (p.team_id === me.team_id)) return null;
  }
  // Cross-team same-role slot: 1-5 <-> 6-10. The enemy slot is the one
  // on the OTHER team sharing the within-team index.
  const targetPid = pid <= 5 ? pid + 5 : pid - 5;
  return rs.find((p) => p.participant_id === targetPid) || null;
}

/** Build one comparison row: label + two values + a split bar + delta. ""
 *  when either side is not recorded: there is nothing to compare. */
function _rowHtml(label, mineRaw, oppRaw, opts) {
  const o = opts || {};
  const mine = _stat(mineRaw);
  const opp = _stat(oppRaw);
  if (mine === null || opp === null) return "";
  const total = mine + opp;
  const minePct = total > 0 ? (mine / total) * 100 : 50;
  const oppPct = 100 - minePct;
  const fmt = o.thousands ? _fmtThousands : String;
  const delta = mine - opp;
  const lead = delta > 0 ? "ahead" : delta < 0 ? "behind" : "even";
  const suffix = o.suffix || "";
  const deltaStr =
    delta === 0
      ? "even"
      : (delta > 0 ? "+" : "") + fmt(delta) + suffix;
  return (
    `<div class="plc-row" data-lead="${lead}">` +
    `<span class="plc-row-label">${_escHtml(label)}</span>` +
    `<div class="plc-row-body">` +
    `<span class="plc-val plc-val-mine">${_escHtml(fmt(mine) + suffix)}</span>` +
    `<div class="plc-bar">` +
    `<span class="plc-bar-mine" style="width:${minePct.toFixed(1)}%"></span>` +
    `<span class="plc-bar-opp" style="width:${oppPct.toFixed(1)}%"></span>` +
    `</div>` +
    `<span class="plc-val plc-val-opp">${_escHtml(fmt(opp) + suffix)}</span>` +
    `</div>` +
    `<span class="plc-delta plc-${lead}">${_escHtml(deltaStr)}</span>` +
    `</div>`
  );
}

/**
 * @N (gold@10 / cs@10) head-to-head rows from the per-participant timeline
 * snapshot the builder folds onto each roster row (gold_at_n / cs_at_n /
 * at_n_minute). Returns { rows, minute } - a row is left out when its @N is
 * missing on either side; with none the card degrades to final stats only.
 */
function _atNRowsHtml(me, opp) {
  const at = [me.at_n_minute, opp.at_n_minute].map(_stat)
    .find((v) => v !== null);
  const minute = at === undefined ? 10 : at;
  const tag = "@" + minute;
  const rows =
    _rowHtml("Gold " + tag, me.gold_at_n, opp.gold_at_n, { thousands: true }) +
    _rowHtml("CS " + tag, me.cs_at_n, opp.cs_at_n, {});
  return rows ? { rows, minute } : { rows: "", minute: null };
}

/** Build the full card markup for a resolved (me, opponent) pair, or "" when
 *  no stat is recorded on both sides. */
function _cardHtml(me, opp, roster) {
  const myKda = _kda(me);
  const opKda = _kda(opp);
  const myKp = _kpPct(me, roster);
  const opKp = _kpPct(opp, roster);
  const atN = _atNRowsHtml(me, opp);
  const rows =
    atN.rows +
    _rowHtml("Gold", me.gold, opp.gold, { thousands: true }) +
    _rowHtml("CS", me.cs, opp.cs, {}) +
    _rowHtml("Damage", me.damage_to_champs, opp.damage_to_champs, { thousands: true }) +
    _rowHtml("Kill part.", myKp, opKp, { suffix: "%" });
  if (!rows) return "";
  const sub = atN.minute != null
    ? `you vs your role opponent . @${atN.minute} laning + final stats`
    : `you vs your role opponent . final stats`;
  return (
    `<div class="plc-card">` +
    `<div class="plc-head">` +
    `<span class="plc-title">LANE MATCHUP</span>` +
    `<span class="plc-sub">${_escHtml(sub)}</span>` +
    `</div>` +
    `<div class="plc-vs">` +
    `<div class="plc-side plc-side-mine">` +
    _champIconTag(me.champion_id) +
    `<span class="plc-name">${_escHtml(_textOf(me.game_name) || "You")}</span>` +
    `<span class="plc-kda">${_escHtml(myKda)}</span>` +
    `</div>` +
    `<span class="plc-vs-sep">vs</span>` +
    `<div class="plc-side plc-side-opp">` +
    _champIconTag(opp.champion_id) +
    `<span class="plc-name">${_escHtml(_textOf(opp.game_name) || "Opponent")}</span>` +
    `<span class="plc-kda">${_escHtml(opKda)}</span>` +
    `</div>` +
    `</div>` +
    `<div class="plc-rows">${rows}</div>` +
    `</div>`
  );
}

let _drawSeq = 0;

/**
 * Render the lane comparison from the /api/last-match payload. Idempotent.
 * Hides for non-SR modes (no lane pairing) or when the opponent slot
 * cannot be resolved (missing roster / no is_me).
 */
export function renderPgrLaneCompare(data) {
  const mount = document.getElementById(MOUNT_ID);
  if (!mount) return;
  // A mock fixture that lands after a later render is dropped (S144-T-2971).
  const seq = ++_drawSeq;
  const draw = (payload) => {
    try {
      if (!payload || !payload.found || !payload.match) {
        mount.innerHTML = "";
        mount.hidden = true;
        return;
      }
      const m = payload.match;
      const mode = _textOf(m.mode);
      // Mode gate: only SR-shape modes pair lanes.
      if (mode && !_LANE_MODE_RE.test(mode)) {
        mount.innerHTML = "";
        mount.hidden = true;
        return;
      }
      const enriched = m.enriched || {};
      if (_noLaneGame(enriched)) {
        mount.innerHTML = "";
        mount.hidden = true;
        return;
      }
      const roster = _rowsOf(enriched.roster);
      const me = roster.find((p) => p.is_me);
      const opp = _laneOpponent(roster);
      if (!me || !opp) {
        mount.innerHTML = "";
        mount.hidden = true;
        return;
      }
      const html = _cardHtml(me, opp, roster);
      mount.innerHTML = html;
      mount.hidden = !html;
    } catch (_e) {
      mount.innerHTML = "";
      mount.hidden = true;
    }
  };
  // Under ?ui_mock=1 the card draws the payload the PGR draws (the
  // ?mode=<m> fixture), so an ARAM / Arena / Brawl mock hides it and the SR
  // mock pairs its own roster (S144-U-521). Only a payload with no found
  // match falls back to the local lane fixture, so the audit capture still
  // has a card with no mode fixture and no live game.
  if (_isMock() && !(data && data.found && data.match)) {
    fetch("/data/ui_mock/pgr_lane_compare.json", { cache: "no-store" })
      .then((r) => (r && r.ok ? r.json() : releaseBody(r)))
      .catch(() => null)
      .then((mock) => { if (seq === _drawSeq) draw(mock || data); });
    return;
  }
  draw(data);
}

// --- test hooks -----------------------------------------------------
export const __test = {
  _laneOpponent,
  _teamKills,
  _kpPct,
  _rowHtml,
  _atNRowsHtml,
  _cardHtml,
  _fmtThousands,
  _LANE_MODE_RE,
  _textOf,
  _noLaneGame,
};
