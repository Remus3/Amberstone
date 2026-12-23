// web/js/lib/overlay_tft.js
//
// S134 N9 - the TFT-centric in-game overlay panels (docs/TFT_PROGRAM.md
// section 4.3 IN-MATCH, the overlay subset).
//
// Match 3 QA (ops/runtime/tft_qa/20261025-085349/QA_REPORT.md N9): the overlay
// was ON from round 1-2 but painted no TFT data, and its panel menu offered only
// SR / ARAM panels. The TFT state the backend serves (hp, standing, board,
// players alive, game time - tft/tft_standalone.py standalone_liveclient_summary,
// copied onto the coach envelope by dashboard/_state_builder.py
// tft_coach_for_standalone) reached the overlay ONLY inside the coach CALL
// widget (active_match.js amLiveFallbackModel), and the operator had that
// widget hidden for SR. So TFT gets its own widgets with their own visibility,
// and in TFT the menu lists only them (lib/overlay_layout.js TFT_WIDGETS).
//
// Three built-in panels, all display-only (the drag handle overlay_layout adds
// is the only interactive part, so the body stays click-through):
//   w-tft-hud    vitals: HP / PLACE / ALIVE, then STAGE / LEVEL / GOLD, with
//                the game clock and the feed kind in the head row. Stage, level,
//                gold and own HP come from the state's tft_hud block (RM-2244),
//                else (HP: live client, then) the coach copy; every cell
//                renders "-" in a fixed grid, so data arriving changes text,
//                never geometry (feedback_no_reflow_on_data_absence).
//   w-tft-board  the local board: up to 12 fixed unit slots (name + star pips).
//   w-tft-lobby  opponents' HP. DATA-GATED: hidden until /api/state carries
//                the lobby rows (see LOBBY_FIELDS).
//   The board and lobby heads carry the per-round file's "as of" clock when
//   the payload has one (RM-953, _asOf); the vitals clock is the game clock.
//
// Default positions live in overlay_layout.js TFT_WIDGETS and are measured
// against the TFT HUD on real 2560x1440 frames (tests/test_overlay_tft_layout.py
// owns the keep-out regions): top-left scenery for the vitals and lobby, the
// bottom-right scenery right of the shop for the board.
//
// Planner hook (TFT-14, NOT built here): registerTftOverlayPanel() adds a panel
// - a widget registry entry plus a per-tick render callback - without editing
// this module; TFT_PLANNER_SLOT is the reserved default box for it.
//
// Styles: web/css/** belongs to the dashboard TFT slice, so the TFT panel rules
// ship here as one injected <style id="ovt-style">, scoped to the overlay shell
// and built only from the overlay.css section-0 tokens (palette law: no color
// literal). The .ovx-widget frame itself still comes from overlay.css.
//
// Pure core (node-testable, no DOM): tftOverlayModel and its helpers. DOM glue
// (renderTftOverlay) touches the document only at call time and only on the
// overlay shell. ASCII only.

import { placeOverlayField, registerOverlayWidget } from "./overlay_layout.js";
import { stampOverlayPhase } from "./overlay_phase.js";

// Mount element ids. overlay_layout.js TFT_WIDGETS selects these ("#ovt-hud"
// etc.); rc-shell/test/overlay_tft.test.js pins the two lists together.
export const TFT_MOUNT_IDS = Object.freeze({
  hud: "ovt-hud",
  lobby: "ovt-lobby",
  board: "ovt-board",
});

// Reserved default box for the TFT-14 prior-top-4 planner picker (design px,
// 1920x1080): bottom-left, under the trait panel and left of the shop.
// tests/test_overlay_tft_layout.py keeps every other default clear of it. A
// picker takes input, so the slot names the binding its reminder shows (MAIN
// ORDER 2215 item 10, docs/OVERLAY_DOCTRINE.md section 11): PASSIVE is
// click-through until the ACTIVE flip.
export const TFT_PLANNER_SLOT = Object.freeze({
  id: "w-tft-planner",
  mountId: "ovt-planner",
  label: "TFT Planner",
  x: 12,
  y: 836,
  w: 210,
  hotkey: "active",
});

// The /api/state lists the lobby panel reads, first with an opponent wins: every
// player's {standing, health, you, board_size} by placement, opponents
// anonymous (tft/tft_standalone.py _lobby). Served by the S134 P0-F
// board-panel slice (liveclient.players, copied to coach.tft_players by
// dashboard/_state_builder.py); empty until every player's HP is known, so
// the panel stays hidden through the start-of-game sentinel window (QA N10)
// and on any build without that slice.
export const LOBBY_FIELDS = Object.freeze(["liveclient.players", "coach.tft_players"]);

export const BOARD_SLOTS = 12;
export const LOBBY_SLOTS = 7;
const DASH = "-";
// S144-U-386: what a screen reader hears for the "-" placeholder (the Active
// Match TFT strip's words, S144-U-383) and the name of the vitals head clock.
const NOT_AVAILABLE = "not available";
const CLOCK_WORDS = "game clock";
// S144-U-388: what the board and lobby head slots say when their count or the
// round file's age is the "-" placeholder.
const BOARD_UNKNOWN_WORDS = "unit count " + NOT_AVAILABLE;
const AGE_UNKNOWN_WORDS = "update time " + NOT_AVAILABLE;

// HP bands for the vitals cell and the lobby chips. Red is the doctrine's ONE
// emergency pop-out.
const HP_CRIT = 20;
const HP_LOW = 40;

// -- pure helpers ---------------------------------------------------------------

function _obj(v) {
  return v && typeof v === "object" && !Array.isArray(v) ? v : {};
}

// An integer in [lo, hi], else null. Only a real whole number counts - a
// numeric string from a hand-edited file is not trusted, and a fraction is
// not rounded (S144-U-718: the producer's own reader, tft/tft_placement.py
// _int, turns a non-integer float into None; rounding made a 0.4 HP lobby
// row read "OUT"). Same law as the dashboard strip, active_match.js _amIntIn.
export function intIn(v, lo, hi) {
  if (!Number.isInteger(v)) return null;
  const n = v === 0 ? 0 : v;
  return n >= lo && n <= hi ? n : null;
}

// The TFT HP band of a live player: "crit" at <= HP_CRIT, "low" at <= HP_LOW,
// else "". Eliminated (<= 0) and unknown HP carry no band - out is not the
// crit pop-out. The ONE source for both screens: the overlay vitals and lobby
// chips here and the dashboard lobby bars (active_match.js _amTftLobbyNode),
// so the same HP reads the same band on each (RM-948, RM-950).
export function tftHpBand(hp) {
  if (typeof hp !== "number" || !Number.isFinite(hp) || hp <= 0) return "";
  if (hp <= HP_CRIT) return "crit";
  return hp <= HP_LOW ? "low" : "";
}

// The first candidate that is a valid integer in [lo, hi]. A -1 start-of-game
// sentinel (QA N10) in an earlier slot falls through to a later valid one.
export function firstIn(cands, lo, hi) {
  for (const c of cands) {
    const n = intIn(c, lo, hi);
    if (n !== null) return n;
  }
  return null;
}

const STAGE_RE = /^\s*(\d)\s*-\s*(\d)\s*$/;

// S144-U-717: a stage-round is named only when the game has it - the RM-615
// gate's structure (core/tft_stage_gate.py ordinal(): stage 1..7, round 1..4
// in stage 1 and 1..7 after), the only reads the producer forwards. "0-0",
// "1-9", "8-1" or a fractional stage number is no stage (null), never painted.
const STAGE_MAX = 7;
const STAGE1_ROUNDS = 4;
const STAGE_ROUNDS = 7;

function _stageLabel(s, r) {
  if (!Number.isInteger(s) || !Number.isInteger(r)) return null;
  if (s < 1 || s > STAGE_MAX) return null;
  if (r < 1 || r > (s === 1 ? STAGE1_ROUNDS : STAGE_ROUNDS)) return null;
  return `${s}-${r}`;
}

// "3-2" from the coach envelope: stage_round first (set only when the RM-615
// gate accepted the read), then a "N-M" stage string, then stage + round
// whole numbers; a candidate outside the structure falls through to the next.
// The ONE stage rule for both screens: the overlay vitals here and the
// dashboard TFT strip (active_match.js _amTftStage).
export function stageOf(c) {
  const p = _obj(c);
  for (const s of [p.stage_round, p.stage]) {
    const m = typeof s === "string" ? STAGE_RE.exec(s) : null;
    const label = m ? _stageLabel(+m[1], +m[2]) : null;
    if (label) return label;
  }
  if (typeof p.stage !== "number" || typeof p.round !== "number") return null;
  return _stageLabel(p.stage, p.round);
}

export function fmtClock(sec) {
  if (typeof sec !== "number" || !Number.isFinite(sec) || sec < 0) return null;
  const t = Math.floor(sec);
  return `${Math.floor(t / 60)}:${String(t % 60).padStart(2, "0")}`;
}

const CLOCK_RE = /^\d{1,3}:[0-5]\d$/;

// RM-953: "as of <clock>" for the rows the standalone client's per-round
// file carries (board, HP, placement, lobby), which it rewrites at combat
// start and on eliminations only - liveclient.as_of (tft/tft_standalone.py),
// copied to coach.tft_as_of (dashboard/_state_builder.py
// _TFT_STANDALONE_COACH_FILL). The dashboard says the same ("as of 17:27",
// active_match.js _amTftAsOf). "" for a live feed (current, not a file) and
// for a missing or malformed clock.
function _asOf(lc, c, source) {
  if (source === "LIVE") return "";
  for (const a of [lc.as_of, c.tft_as_of]) {
    const clock = _obj(a).clock;
    if (typeof clock === "string" && CLOCK_RE.test(clock)) return `as of ${clock}`;
  }
  return "";
}

// S144-U-809: true when the served provenance block (coach.tft_live, stamped
// on every TFT envelope by dashboard/_state_builder.py from
// tft/tft_standalone.py tft_live_status) says the standalone client with no
// Live Client API AND no per-round file yet (eog false) - its own line then
// reads "live data unavailable - vision only", so the vitals are screen
// reads. The dashboard twin is active_match.js _amTftVisionOnly (S144-U-808).
// A missing or malformed block is not provenance (false).
function _visionOnly(c) {
  const t = c.tft_live;
  if (!t || typeof t !== "object" || Array.isArray(t)) return false;
  return t.live_api === false && t.eog === false && t.source === "tft_standalone";
}

// "Akali_AD" -> "Akali AD". Names are already cleaned server-side
// (tft_standalone.clean_unit_name); this only makes them readable and keeps
// them ASCII-safe for the glyph rule.
export function displayUnitName(raw) {
  if (typeof raw !== "string") return "";
  return raw.replace(/_/g, " ").replace(/[^\x20-\x7e]/g, "").trim().slice(0, 24);
}

// S144-U-389: the board's overflow slot paints "+3 more"; a screen reader
// hears it named like the unit chips beside it ("3 more units"). "" for none.
export function overflowWords(n) {
  const k = intIn(n, 1, Number.MAX_SAFE_INTEGER);
  if (k === null) return "";
  return `${k} more ${k === 1 ? "unit" : "units"}`;
}

// "Yorick*1, Xayah*2" -> [{name:"Yorick", star:1}, {name:"Xayah", star:2}].
// The board_str shape is tft_standalone._summary_from_raw. A missing or bad
// star reads as 1 (the server's own default).
export function parseBoardStr(s) {
  if (typeof s !== "string" || !s.trim()) return [];
  const out = [];
  for (const part of s.split(",")) {
    // Split at the last "*" when only digits follow it. One regex for the whole
    // part backtracked in cubic time on a run of blanks (802 ms at 1600).
    const text = part.trim();
    const at = text.lastIndexOf("*");
    const tail = at > 0 ? text.slice(at + 1).trim() : "";
    const starred = /^\d+$/.test(tail);
    const name = displayUnitName(starred ? text.slice(0, at) : text);
    if (!name) continue;
    const star = intIn(starred ? Number(tail) : 1, 1, 4) || 1;
    out.push({ name, star: Math.min(star, 3) });
  }
  return out;
}

// The structured board ([{name, star, items}] - tft_standalone._board, served
// as liveclient.board and copied to coach.tft_board by the S134 P0-F
// board-panel slice) wins over board_str. S144-U-451: read row by row, as the
// dashboard does (_amTftBoard) - a row that is not a plain object with a
// printable name is skipped, never the whole board; the first source that
// yields a unit wins, else board_str (as for an empty list). No row cap: a
// board past BOARD_SLOTS paints the "+N more" slot (S144-U-389).
function _boardUnits(lc, c) {
  for (const b of [lc.board, c.tft_board]) {
    if (!Array.isArray(b)) continue;
    const units = [];
    for (const u of b) {
      if (!u || typeof u !== "object" || Array.isArray(u)) continue;
      const name = displayUnitName(u.name);
      if (!name) continue;
      units.push({ name, star: Math.min(intIn(u.star, 1, 4) || 1, 3) });
    }
    if (units.length) return units;
  }
  const units = parseBoardStr(lc.board_str);
  return units.length ? units : parseBoardStr(c.board_str);
}

// The opponent rows of one served list as {hp, rank}, or null when it has none.
function _opponentRows(list) {
  if (!Array.isArray(list)) return null;
  const rows = [];
  for (const o of list) {
    if (!o || typeof o !== "object" || Array.isArray(o) || o.you === true) continue;
    const hp = intIn(o.health, 0, 100);
    // rank: 0 alive (by HP), 1 unknown, 2 eliminated
    rows.push({ hp, rank: hp === null ? 1 : hp === 0 ? 2 : 0 });
  }
  return rows.length ? rows : null;
}

// The opponents' HP from the lobby rows (LOBBY_FIELDS, the first list that
// holds an opponent row; a list of junk or only the local row falls through):
// the local row (you: true) is dropped - the vitals already carry it. Sorted
// alive by HP, then unknown HP ("-"), then eliminated (health 0 -> "OUT").
// Each chip carries the tftHpBand of its HP, the band the dashboard lobby bar
// paints for the same row (RM-950); "-" and OUT carry none. Each chip also
// carries its spoken label in the dashboard lobby row's words (RM-951,
// active_match.js _amTftLobbyNode), so a bare "8" is never the announcement.
// null when there are no opponent rows (the panel stays hidden).
function _lobby(lc, c) {
  const rows = _opponentRows(lc.players) || _opponentRows(c.tft_players);
  if (!rows) return null;
  rows.sort((a, b) => (a.rank - b.rank) || ((b.hp || 0) - (a.hp || 0)));
  return rows.slice(0, LOBBY_SLOTS).map((r) => ({
    text: r.rank === 2 ? "OUT" : r.hp === null ? DASH : String(r.hp),
    alive: r.rank !== 2,
    band: tftHpBand(r.hp),
    label: r.rank === 2 ? "Opponent, out"
      : r.hp === null ? "Opponent, HP unknown" : `Opponent, ${r.hp} HP`,
  }));
}

// RM-2244: one scalar of /api/state tft_hud (tft/hud/publish.py), the readers'
// own values, served without waiting for the coach file. null when the block has
// never held it: the coach copy is then all there is. Otherwise the last read,
// and `stale` when it is no longer current: a carousel hides gold and level for
// up to 40 s, so the cell keeps the number and says STALE. The server drops an
// older value to null, and the still older coach copy never stands in for it.
function _hudField(s, key) {
  const f = _obj(_obj(_obj(s.tft_hud).fields)[key]);
  return "value" in f ? { value: f.value, stale: f.stale !== false } : null;
}

// TFT-2 (s205): the tft_hud own HP to show, or null to use the live client and
// coach copies. The screen has an HP a second after it changes; those copies are
// the per-round file, written as a combat starts, so a screen value that has gone
// old is still the later one and is shown marked. An old file value here adds
// nothing to the same file in the live client, and the live API is current.
function _hudHp(s, lc) {
  const f = _hudField(s, "hp");
  if (!f || (f.value !== null && intIn(f.value, 0, 100) === null)) return null;
  const fromFile = _obj(s.tft_hud.fields.hp).src === "eog";
  return f.stale && (fromFile || lc.live_api === true) ? null : f;
}

export function isTftState(st) {
  return String(_obj(st).mode_key || "").trim().toLowerCase() === "tft";
}

/**
 * Pure view model for the TFT overlay panels from a full /api/state payload.
 * Every display string is final ("-" when unknown) so the renderer only copies.
 *
 * @param {object} st - /api/state (mode_key, liveclient, coach, tft_hud).
 * @returns {{active:boolean, source:string, time:string, asOf:string,
 *   vitals:{key:string,label:string,text:string,major:boolean,band:string,stale:boolean}[],
 *   board:{count:string, head:string, words:string,
 *     units:{name:string,star:number}[], overflow:number, overflowWords:string},
 *   lobby:null|{text:string,alive:boolean,band:string,label:string}[],
 *   lobbyWords:string}}
 */
export function tftOverlayModel(st) {
  const s = _obj(st);
  const lc = _obj(s.liveclient);
  const c = _obj(s.coach);
  const active = isTftState(s);

  const place = firstIn([lc.standing, c.standing], 1, 8);
  // RM-942: a READ hp <= 0 from the per-round file (or its coach copy) at a
  // valid placement is the elimination - "OUT", and no fall-through: the coach's
  // own health is then a stale vision read (real run: hp -9 at #8 painted
  // "HP 10", later "HP 100"). Without a placement it is the game-start
  // placeholder (QA N10: hp / standing -1) and falls through as before.
  // RM-943: each hp pairs with its OWN source's placement (liveclient
  // first), so a liveclient placeholder never joins the coach's placement.
  const paired = [lc, c].find((o) => typeof o.hp === "number" && Number.isFinite(o.hp)
    && firstIn([o.standing], 1, 8) !== null);
  const hudHp = _hudHp(s, lc);
  const out = (paired !== undefined && paired.hp <= 0) || (hudHp !== null && hudHp.value === 0);
  const hp = out ? null : firstIn(hudHp ? [hudHp.value] : [lc.hp, c.hp, c.health], 1, 100);
  const alive = firstIn([lc.players_alive, c.players_alive], 1, 8);
  const hud = { stage: _hudField(s, "stage"), level: _hudField(s, "level"), gold: _hudField(s, "gold"),
    hp: out ? null : hudHp };
  const stage = hud.stage ? stageOf({ stage_round: hud.stage.value })
    : stageOf({ stage_round: lc.stage_round }) || stageOf(c);
  const level = firstIn(hud.level ? [hud.level.value] : [c.level, lc.level], 1, 10);
  const gold = firstIn(hud.gold ? [hud.gold.value] : [c.gold, lc.gold], 0, 999);

  let time = typeof lc.game_time === "string" && CLOCK_RE.test(lc.game_time) ? lc.game_time : null;
  if (time === null) time = fmtClock(lc.game_time_s) || fmtClock(c.game_time_s);

  // S144-U-809: the standalone client with no per-round file yet is a screen
  // read, never a "ROUND FEED"; an as-of clock (the round file's) still wins.
  let source = "";
  if (lc.live_api === true) source = "LIVE";
  else if (lc.source === "tft_standalone") {
    source = _visionOnly(c) && !_asOf(lc, c, "") ? "SCREEN READ" : "ROUND FEED";
  }

  const d = (v) => (v === null || v === undefined ? DASH : String(v));
  const band = tftHpBand(hp);

  const vitals = [
    { key: "hp", label: "HP", text: out ? "OUT" : d(hp), major: true, band },
    { key: "place", label: "PLACE", text: place === null ? DASH : `#${place}`, major: true, band: "" },
    { key: "alive", label: "ALIVE", text: d(alive), major: true, band: "" },
    { key: "stage", label: "STAGE", text: d(stage), major: false, band: "" },
    { key: "level", label: "LEVEL", text: d(level), major: false, band: "" },
    { key: "gold", label: "GOLD", text: d(gold), major: false, band: "" },
  ].map((v) => ({ ...v, stale: v.text !== DASH && Boolean(hud[v.key] && hud[v.key].stale) }));
  // The board head has no STALE mark, so it takes a current level only.
  const cap = hud.level && hud.level.stale ? null : level;

  // Board. The per-round file can be a start-of-game placeholder (hp / standing
  // -1, players 0, board 0 - QA N10); with no valid standing AND no units the
  // board is unknown, not empty.
  const all = _boardUnits(lc, c);
  const known = all.length > 0 || place !== null;
  const size = firstIn([lc.board_size, c.board_size], 0, 40);
  let count = DASH;
  // S144-U-388: the count as a screen reader hears it ("9 of 9 units" for
  // the painted "9/9", the level being the unit cap; "7 units"; "1 unit").
  let words = BOARD_UNKNOWN_WORDS;
  if (known) {
    const n = all.length || (size !== null ? size : 0);
    count = cap !== null ? `${n}/${cap}` : String(n);
    const noun = Math.max(n, cap !== null ? cap : n) === 1 ? "unit" : "units";
    words = cap !== null ? `${n} of ${cap} ${noun}` : `${n} ${noun}`;
  }
  let units = all.slice(0, BOARD_SLOTS);
  let overflow = 0;
  if (all.length > BOARD_SLOTS) {
    units = all.slice(0, BOARD_SLOTS - 1);
    overflow = all.length - (BOARD_SLOTS - 1);
  }

  // The vitals clock stays the game clock; the board and lobby heads carry
  // the round file's age (RM-953). An unknown board gets no age.
  const asOf = _asOf(lc, c, source);
  const head = asOf && count !== DASH ? `${count} - ${asOf}` : count;
  if (asOf && count !== DASH) words = `${words}, ${asOf}`;

  return {
    active,
    source,
    time: d(time),
    asOf,
    vitals,
    board: { count, head, words, units, overflow, overflowWords: overflowWords(overflow) },
    lobby: _lobby(lc, c),
    lobbyWords: asOf || AGE_UNKNOWN_WORDS,
  };
}

// -- injected styles --------------------------------------------------------------

const STYLE_ID = "ovt-style";

// Overlay-scoped; tokens only (overlay.css section 0 + the RM-139 sub-floor
// type tokens). The widget frame / width / max-height come from .ovx-widget.
// UI audit (S135): the head row sits on the shared 0.58 frame only, and at the
// default top-left spot that is over bright sky - the gold title measured a
// median 2.2:1 across the match-3 frames. It gets the same nested backing as
// the cells (same total height: 4px vertical padding + the 1px rule, as
// before), and a right pad that keeps the clock / count clear of the drag
// handle overlay_layout puts in the top-right corner.
export const TFT_OVERLAY_CSS = [
  'body[data-shell="overlay"] .ovt-panel .ovt-head {',
  "  display: flex; align-items: baseline; gap: 6px;",
  "  padding: 2px 30px 2px 6px; margin: 0 0 5px; border-radius: 4px;",
  "  background: rgba(var(--ovx-bg-nested), 0.9);",
  "  border-bottom: 1px solid rgba(var(--ovx-gold), 0.28);",
  "  white-space: nowrap;",
  "}",
  'body[data-shell="overlay"] .ovt-panel .ovt-title {',
  "  color: rgba(var(--ovx-gold), 0.90); font-size: var(--fs-ov-head);",
  "  font-weight: 700; letter-spacing: 0.15em; text-transform: uppercase;",
  "}",
  'body[data-shell="overlay"] .ovt-panel .ovt-src {',
  "  color: rgba(var(--ovx-cyan), 0.90); font-size: var(--fs-ov-head);",
  "  letter-spacing: 0.08em; text-transform: uppercase;",
  "}",
  'body[data-shell="overlay"] .ovt-panel .ovt-time {',
  "  margin-left: auto; color: rgba(var(--ovx-text), 0.85);",
  "  font-size: var(--fs-ov-chip); font-variant-numeric: tabular-nums;",
  "}",
  // S144-U-386: the grid is a <dl> (dt label, dd value); the margins are set
  // whole so the UA's 1em list margin and 40px dd indent never land.
  'body[data-shell="overlay"] .ovt-panel .ovt-grid {',
  "  display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 4px;",
  "  margin: 0;",
  "}",
  'body[data-shell="overlay"] .ovt-panel .ovt-lab,',
  'body[data-shell="overlay"] .ovt-panel .ovt-val {',
  "  margin: 0;",
  "}",
  // The words a screen reader hears for a "-" value or the clock: a 1x1
  // clipped box out of flow, so nothing they hold is painted or moves a box.
  'body[data-shell="overlay"] .ovt-panel .ovt-sr {',
  "  position: absolute; width: 1px; height: 1px; margin: -1px; padding: 0;",
  "  border: 0; overflow: hidden; clip: rect(0 0 0 0); clip-path: inset(50%);",
  "  white-space: nowrap;",
  "}",
  'body[data-shell="overlay"] .ovt-panel .ovt-cell {',
  "  display: flex; flex-direction: column; min-width: 0;",
  "  padding: 2px 6px; border-radius: 4px;",
  "  background: rgba(var(--ovx-bg-nested), 0.9);",
  "}",
  'body[data-shell="overlay"] .ovt-panel .ovt-lab {',
  "  color: rgba(var(--ovx-text), 0.62); font-size: var(--fs-ov-head);",
  "  letter-spacing: 0.10em; text-transform: uppercase; line-height: 1.25;",
  "}",
  'body[data-shell="overlay"] .ovt-panel .ovt-val {',
  "  color: rgba(var(--ovx-text), 0.95); font-size: var(--fs-xs);",
  "  font-weight: 700; line-height: 1.3; font-variant-numeric: tabular-nums;",
  "  white-space: nowrap; overflow: hidden; text-overflow: ellipsis;",
  "}",
  'body[data-shell="overlay"] .ovt-panel .ovt-cell.ovt-major .ovt-val {',
  "  font-size: var(--fs-sm); line-height: 1.2;",
  "}",
  // S144-U-273: the "-" no-data placeholder takes the overlay dim tier (0.55,
  // as overlay.css's --signal-dim and its 0.55 rules). 0.45 read 4.48:1 on
  // the nested backing live and 3.52 - 3.83:1 in the idle recede (widget
  // opacity 0.85); 0.55 reads 6.06:1 live, 4.63:1 idle, over any game pixel.
  'body[data-shell="overlay"] .ovt-panel .ovt-cell.is-empty .ovt-val {',
  "  color: rgba(var(--ovx-text), 0.55);",
  "}",
  // RM-2244: a value that is no longer current takes the dim tier and the word
  // STALE, in the type and gold of the overlay's own stale tag (overlay.css 6b).
  // On the value's line at line-height 1, so no box moves; read aloud with it.
  'body[data-shell="overlay"] .ovt-panel .ovt-cell.is-stale .ovt-val {',
  "  color: rgba(var(--ovx-text), 0.55);",
  "}",
  'body[data-shell="overlay"] .ovt-panel .ovt-cell.is-stale .ovt-val::after {',
  '  content: " stale"; font-size: var(--fs-ov-head); font-weight: 700;',
  "  line-height: 1; letter-spacing: 0.08em; text-transform: uppercase;",
  "  color: rgba(var(--ovx-gold), 0.90);",
  "}",
  'body[data-shell="overlay"] .ovt-panel .ovt-cell[data-band="low"] .ovt-val {',
  "  color: rgb(var(--ovx-warn));",
  "}",
  // S144-U-297: crit takes --ovx-red-text, the red lifted to the 4.5:1 text
  // floor in the idle recede (--ovx-red read 3.36:1 idle on this backing).
  'body[data-shell="overlay"] .ovt-panel .ovt-cell[data-band="crit"] .ovt-val {',
  "  color: rgb(var(--ovx-red-text));",
  "}",
  'body[data-shell="overlay"] .ovt-panel .ovt-units {',
  "  display: grid; grid-template-columns: repeat(3, minmax(0, 1fr));",
  "  grid-auto-rows: 24px; gap: 3px;",
  "}",
  'body[data-shell="overlay"] .ovt-panel .ovt-unit {',
  "  display: flex; align-items: center; gap: 4px; min-width: 0;",
  "  padding: 0 4px; border-radius: 4px;",
  "  border: 1px solid rgba(var(--ovx-gold), 0.18);",
  "  background: rgba(var(--ovx-bg-nested), 0.9);",
  "}",
  'body[data-shell="overlay"] .ovt-panel .ovt-unit.is-empty {',
  "  border-color: transparent; background: rgba(var(--ovx-bg-nested), 0.35);",
  "}",
  'body[data-shell="overlay"] .ovt-panel .ovt-unit[data-star="3"] {',
  "  border-color: rgba(var(--ovx-gold), 0.85);",
  "}",
  // RM-2212: a 4 px chip pad (was 6) and no letter-spacing: on a face 10 percent
  // wider (the hosted Linux runner) "Lux (Blackthorn)" needed 117 of 112 px.
  'body[data-shell="overlay"] .ovt-panel .ovt-unit-name {',
  "  flex: 1; min-width: 0; color: rgba(var(--ovx-text), 0.92);",
  "  font-size: var(--fs-ov-chip); line-height: 1.2; letter-spacing: 0;",
  "  white-space: nowrap; overflow: hidden; text-overflow: ellipsis;",
  "}",
  // S144-U-794: the pips stack in one column (5px wide, 19px tall at three
  // stars, inside the 22px between the chip borders). Laid in a row they took
  // 19px, so the name box was 98px and "Lux (Blackthorn)" / "Lux (Elderwood)"
  // were ellipsised by 8px / 2px; the column gives the name 14px back.
  'body[data-shell="overlay"] .ovt-panel .ovt-stars {',
  "  display: flex; flex-direction: column; gap: 2px; flex: none;",
  "}",
  'body[data-shell="overlay"] .ovt-panel .ovt-stars > i {',
  "  display: block; width: 5px; height: 5px; border-radius: 50%;",
  "  background: rgba(var(--ovx-text), 0.55);",
  "}",
  'body[data-shell="overlay"] .ovt-panel .ovt-stars > i[hidden] { display: none; }',
  'body[data-shell="overlay"] .ovt-panel .ovt-unit[data-star="2"] .ovt-stars > i {',
  "  background: rgba(var(--ovx-text), 0.95);",
  "}",
  'body[data-shell="overlay"] .ovt-panel .ovt-unit[data-star="3"] .ovt-stars > i {',
  "  background: rgb(var(--ovx-gold));",
  "}",
  'body[data-shell="overlay"] .ovt-panel .ovt-opps {',
  "  display: grid; grid-template-columns: repeat(7, minmax(0, 1fr)); gap: 3px;",
  "}",
  'body[data-shell="overlay"] .ovt-panel .ovt-opp {',
  "  padding: 2px 0; border-radius: 4px; text-align: center;",
  "  background: rgba(var(--ovx-bg-nested), 0.9);",
  "  color: rgba(var(--ovx-text), 0.92); font-size: var(--fs-ov-chip);",
  "  font-weight: 700; line-height: 1.3; font-variant-numeric: tabular-nums;",
  "}",
  // dimmed like the "-" placeholders (the 0.55 overlay dim tier, S144-U-273)
  // at the sibling chips' size - UI audit: 0.40 at 11px measured 3.8:1, and
  // 0.45 fell to 3.52:1 in the idle recede.
  'body[data-shell="overlay"] .ovt-panel .ovt-opp.is-out {',
  "  color: rgba(var(--ovx-text), 0.55); font-weight: 600;",
  "}",
  // RM-950: a crit opponent chip (the dashboard lobby bar's red fill) reads
  // in the caution hue, never red - red is the ONE pop-out (OVERLAY_DOCTRINE
  // rule 4) and on this field it belongs to your own crit HP in the vitals.
  // The low band stays ambient ink (data-band only). 9.0:1 on --ovx-bg-nested.
  'body[data-shell="overlay"] .ovt-panel .ovt-opp[data-band="crit"] {',
  "  color: rgb(var(--ovx-warn));",
  "}",
].join("\n");

// -- DOM glue ---------------------------------------------------------------------

function _doc() {
  return typeof document !== "undefined" ? document : null;
}

function _isOverlayShell(doc) {
  try {
    return !!(doc && doc.body && doc.body.dataset && doc.body.dataset.shell === "overlay");
  } catch (_e) {
    return false;
  }
}

function _el(doc, tag, cls, text) {
  const n = doc.createElement(tag);
  if (cls) n.className = cls;
  if (text !== undefined) n.textContent = text;
  return n;
}

function _setText(node, text) {
  if (node && node.textContent !== text) node.textContent = text;
}

function _setData(node, key, val) {
  if (!node || !node.dataset) return;
  if (val === "" || val === null || val === undefined) {
    if (key in node.dataset) delete node.dataset[key];
  } else if (node.dataset[key] !== String(val)) {
    node.dataset[key] = String(val);
  }
}

// Sets an attribute, or removes it for "" / null (no rewrite when unchanged).
function _setAttr(node, name, val) {
  if (!node || !node.setAttribute) return;
  if (val === "" || val === null || val === undefined) {
    if (node.getAttribute(name) !== null) node.removeAttribute(name);
  } else if (node.getAttribute(name) !== String(val)) {
    node.setAttribute(name, String(val));
  }
}

function _toggleClass(node, cls, on) {
  if (node && node.classList) node.classList.toggle(cls, !!on);
}

function _ensureStyle(doc) {
  if (doc.getElementById(STYLE_ID)) return;
  const st = doc.createElement("style");
  st.id = STYLE_ID;
  st.textContent = TFT_OVERLAY_CSS;
  (doc.head || doc.documentElement || doc.body).appendChild(st);
}

// A panel mount: <div id class="ovt-panel"><div class="ovt-body">...</div></div>.
// overlay_layout appends its drag handle as a sibling of .ovt-body, so a
// re-render never touches the handle. Created hidden; placed before un-hide.
function _ensureMount(doc, id, build) {
  let el = doc.getElementById(id);
  if (el) return { el, created: false };
  el = _el(doc, "div", "ovt-panel");
  el.id = id;
  el.hidden = true;
  el.setAttribute("role", "group");
  const body = _el(doc, "div", "ovt-body");
  el.appendChild(body);
  if (typeof build === "function") build(doc, body);
  doc.body.appendChild(el);
  return { el, created: true };
}

function _body(el) {
  return (el && el.querySelector && el.querySelector(":scope > .ovt-body")) || el;
}

// S144-U-389: a widget's painted title. The panel's role="group" already
// carries the name in its aria-label ("TFT vitals" / "TFT board" / "TFT lobby
// HP"), so the title leaves the tree rather than being read a second time.
function _title(doc, text) {
  const t = _el(doc, "span", "ovt-title", text);
  t.setAttribute("aria-hidden", "true");
  return t;
}

function _buildHud(doc, body) {
  const head = _el(doc, "div", "ovt-head");
  // titled like its menu row ("TFT Vitals") and its aria label
  head.appendChild(_title(doc, "TFT Vitals"));
  head.appendChild(_el(doc, "span", "ovt-src", ""));
  // S144-U-386: the clock is painted bare; a screen reader hears the hidden
  // words beside it instead ("game clock 28:24" / "game clock not available").
  head.appendChild(_el(doc, "span", "ovt-sr", CLOCK_WORDS + " " + NOT_AVAILABLE));
  const clock = _el(doc, "span", "ovt-time", DASH);
  clock.setAttribute("aria-hidden", "true");
  head.appendChild(clock);
  body.appendChild(head);
  // S144-U-386: a description list (each cell a div holding one dt label and
  // its dd value), so a screen reader hears each label with its value inside
  // the panel's "TFT vitals" group. A second, visually hidden dd carries "not
  // available" while the value is the "-" placeholder (then aria-hidden).
  const grid = _el(doc, "dl", "ovt-grid");
  for (const [key, label, major] of [
    ["hp", "HP", true], ["place", "PLACE", true], ["alive", "ALIVE", true],
    ["stage", "STAGE", false], ["level", "LEVEL", false], ["gold", "GOLD", false],
  ]) {
    const cell = _el(doc, "div", "ovt-cell is-empty" + (major ? " ovt-major" : ""));
    cell.dataset.k = key;
    cell.appendChild(_el(doc, "dt", "ovt-lab", label));
    const val = _el(doc, "dd", "ovt-val", DASH);
    val.setAttribute("aria-hidden", "true");
    cell.appendChild(val);
    cell.appendChild(_el(doc, "dd", "ovt-sr", NOT_AVAILABLE));
    grid.appendChild(cell);
  }
  body.appendChild(grid);
}

function _buildBoard(doc, body) {
  const head = _el(doc, "div", "ovt-head");
  head.appendChild(_title(doc, "Board"));
  // S144-U-388: the count is painted bare ("9/9", "-"); a screen reader hears
  // the hidden words beside it ("9 of 9 units" / "unit count not available").
  head.appendChild(_el(doc, "span", "ovt-sr", BOARD_UNKNOWN_WORDS));
  const count = _el(doc, "span", "ovt-time", DASH);
  count.setAttribute("aria-hidden", "true");
  head.appendChild(count);
  body.appendChild(head);
  // RM-951: the chip grids are lists, so each chip's aria-label is read (a
  // label on a bare div, role generic, is prohibited and dropped).
  const grid = _el(doc, "div", "ovt-units");
  grid.setAttribute("role", "list");
  for (let i = 0; i < BOARD_SLOTS; i += 1) {
    const u = _el(doc, "div", "ovt-unit is-empty");
    u.setAttribute("role", "listitem");
    u.appendChild(_el(doc, "span", "ovt-unit-name", ""));
    const stars = _el(doc, "span", "ovt-stars");
    for (let k = 0; k < 3; k += 1) {
      const pip = _el(doc, "i");
      pip.hidden = true;
      stars.appendChild(pip);
    }
    u.appendChild(stars);
    grid.appendChild(u);
  }
  body.appendChild(grid);
}

function _buildLobby(doc, body) {
  const head = _el(doc, "div", "ovt-head");
  head.appendChild(_title(doc, "Lobby HP"));
  // the round file's age (RM-953); "-" when the payload carries none,
  // like the vitals clock and the board count, so the head keeps its height
  // (measured: 18px with an empty slot, 21px with the clock) and the field
  // never reflows when the age lands or clears. S144-U-388: painted bare, read
  // through the hidden words beside it ("update time not available").
  head.appendChild(_el(doc, "span", "ovt-sr", AGE_UNKNOWN_WORDS));
  const age = _el(doc, "span", "ovt-time", DASH);
  age.setAttribute("aria-hidden", "true");
  head.appendChild(age);
  body.appendChild(head);
  const grid = _el(doc, "div", "ovt-opps");
  grid.setAttribute("role", "list");
  for (let i = 0; i < LOBBY_SLOTS; i += 1) {
    const chip = _el(doc, "div", "ovt-opp", DASH);
    chip.setAttribute("role", "listitem");
    grid.appendChild(chip);
  }
  body.appendChild(grid);
}

function _renderHud(el, m) {
  const b = _body(el);
  _setText(b.querySelector(".ovt-src"), m.source);
  _setText(b.querySelector(".ovt-time"), m.time);
  _setText(b.querySelector(".ovt-head > .ovt-sr"),
    `${CLOCK_WORDS} ${m.time === DASH ? NOT_AVAILABLE : m.time}`);
  for (const v of m.vitals) {
    const cell = b.querySelector(`.ovt-cell[data-k="${v.key}"]`);
    if (!cell) continue;
    const empty = v.text === DASH;
    const val = cell.querySelector(".ovt-val");
    _setText(val, v.text);
    // S144-U-386: the "-" is painted, never spoken; its hidden dd speaks.
    _setAttr(val, "aria-hidden", empty ? "true" : "");
    const words = cell.querySelector(":scope > .ovt-sr");
    if (words && words.hidden === empty) words.hidden = !empty;
    _toggleClass(cell, "is-empty", empty);
    _toggleClass(cell, "is-stale", v.stale);
    _setData(cell, "band", v.band);
  }
  el.setAttribute("aria-label", "TFT vitals");
}

function _renderBoard(el, m) {
  const b = _body(el);
  _setText(b.querySelector(".ovt-time"), m.board.head);
  _setText(b.querySelector(".ovt-head > .ovt-sr"), m.board.words);
  const slots = b.querySelectorAll(".ovt-unit");
  let filled = false;
  for (let i = 0; i < slots.length; i += 1) {
    const slot = slots[i];
    const name = slot.querySelector(".ovt-unit-name");
    const pips = slot.querySelectorAll(".ovt-stars > i");
    const u = m.board.units[i];
    let text = "";
    let star = 0;
    if (u) {
      text = u.name;
      star = u.star;
    } else if (i === m.board.units.length && m.board.overflow > 0) {
      text = `+${m.board.overflow} more`;
    }
    _setText(name, text);
    _toggleClass(slot, "is-empty", !text);
    _setData(slot, "star", star || "");
    for (let k = 0; k < pips.length; k += 1) {
      const want = k >= star;
      if (pips[k].hidden !== want) pips[k].hidden = want;
    }
    // S144-U-389: the "+N more" slot is named like the chips ("3 more units").
    const label = u ? `${u.name}, ${u.star} star` : (text ? m.board.overflowWords : "");
    _setAttr(slot, "aria-label", label);
    // an empty geometry slot leaves the list (RM-951)
    _setAttr(slot, "aria-hidden", text ? "" : "true");
    if (text) filled = true;
  }
  // S144-U-388: with every slot empty the list itself leaves the tree, so an
  // unknown or empty board is never read as an empty list.
  _setAttr(b.querySelector(".ovt-units"), "aria-hidden", filled ? "" : "true");
  el.setAttribute("aria-label", "TFT board");
}

function _renderLobby(el, m) {
  const b = _body(el);
  const cells = b.querySelectorAll(".ovt-opp");
  const rows = m.lobby || [];
  _setText(b.querySelector(".ovt-time"), m.asOf || DASH);
  _setText(b.querySelector(".ovt-head > .ovt-sr"), m.lobbyWords);
  for (let i = 0; i < cells.length; i += 1) {
    const r = rows[i];
    _setText(cells[i], r ? r.text : DASH);
    _toggleClass(cells[i], "is-out", !!(r && !r.alive));
    _setData(cells[i], "band", r ? r.band : "");
    // RM-951: named in the dashboard row's words; an unused slot paints "-"
    // but leaves the list, so the list counts only real opponents.
    _setAttr(cells[i], "aria-label", r ? r.label : "");
    _setAttr(cells[i], "aria-hidden", r ? "" : "true");
  }
  el.setAttribute("aria-label", "TFT lobby HP");
}

const BUILTIN = [
  { mountId: TFT_MOUNT_IDS.hud, build: _buildHud, render: _renderHud, gated: false },
  { mountId: TFT_MOUNT_IDS.board, build: _buildBoard, render: _renderBoard, gated: false },
  { mountId: TFT_MOUNT_IDS.lobby, build: _buildLobby, render: _renderLobby, gated: true },
];

// Extra panels registered by later slices (TFT-14 planner). Keyed by widget id.
const _extraPanels = new Map();

/**
 * Planner hook (TFT-14). Adds one TFT overlay panel: a widget-field entry
 * (movable, persisted, listed in the TFT menu) plus a render callback the TFT
 * render pass calls on every state tick with (bodyEl, model, state). The panel
 * owns its own content and marks its own interactive controls [data-rc-zone]
 * (rc-shell clickthrough_zones.js) so the rest stays click-through. Returns
 * false on a malformed spec. Re-registering an id replaces it.
 */
export function registerTftOverlayPanel(spec) {
  const s = _obj(spec);
  const id = typeof s.id === "string" ? s.id : "";
  const mountId = typeof s.mountId === "string" ? s.mountId : "";
  if (!/^w-tft-[a-z0-9-]+$/.test(id) || !/^ovt-[a-z0-9-]+$/.test(mountId)) return false;
  if (typeof s.render !== "function") return false;
  if (Object.values(TFT_MOUNT_IDS).includes(mountId)) return false;
  const label = typeof s.label === "string" && s.label ? s.label : id;
  const ok = registerOverlayWidget({
    id,
    sel: "#" + mountId,
    x: s.x,
    y: s.y,
    w: s.w,
    tier: typeof s.tier === "string" ? s.tier : "ambient",
    label,
    game: "tft",
    // RC-HOTKEY-HINTS: passed through as named; registerOverlayWidget keeps a
    // known action only, so a picker gets its reminder and garbage gets none.
    hotkey: s.hotkey,
  });
  if (!ok) return false;
  // S144-U-818: the mount is a role="group" (_ensureMount); the registered
  // label (the TFT menu's name for it) names it, as the built-ins name theirs
  // on every render.
  _extraPanels.set(id, { mountId, render: s.render, label });
  return true;
}

function _hideAll(doc) {
  const ids = [...BUILTIN.map((p) => p.mountId), ...[..._extraPanels.values()].map((p) => p.mountId)];
  for (const id of ids) {
    const el = doc.getElementById(id);
    if (el && !el.hidden) el.hidden = true;
  }
}

// Stamp which game family the overlay field shows. overlay_layout.js reads it
// (data-ovx-game wins over body[data-mode], which a health tick can flap) to
// pick the TFT or the League widget set and menu.
function _stampGame(doc, tft) {
  const want = tft ? "tft" : "lol";
  if (doc.body.dataset.ovxGame === want) return false;
  doc.body.dataset.ovxGame = want;
  return true;
}

// What is failing now ("pass" or a mount id), so a fault on every state tick
// is logged once per streak; a good render ends the streak.
const _failing = new Set();

function _noteFault(what, err) {
  if (_failing.has(what)) return;
  _failing.add(what);
  console.warn(`[overlay-tft] ${what} failed, panel hidden:`, err);
}

// Run one panel's render. False when it threw: the caller hides that panel, so
// it never keeps painting an earlier tick's numbers and the others still paint.
function _paint(mountId, fn) {
  try {
    fn();
  } catch (e) {
    _noteFault(mountId, e);
    return false;
  }
  _failing.delete(mountId);
  return true;
}

/**
 * Render the TFT overlay panels from a full /api/state payload. No-op off the
 * overlay shell. Outside TFT it hides the panels (and hands the field back to
 * the League set). Never throws into the state stream: a panel that throws is
 * hidden alone, and a pass that fails as a whole hides every TFT panel.
 * @returns {object|null} the model rendered, or null when nothing rendered.
 */
export function renderTftOverlay(st) {
  const doc = _doc();
  if (!_isOverlayShell(doc)) return null;
  try {
    // RC-PHASE-SURFACES: this is the one per-tick full-state seam, for the League
    // field too (docs/OVERLAY_DOCTRINE.md section 10).
    const phaseFlip = stampOverlayPhase(doc, st);
    const m = tftOverlayModel(st);
    const flipped = _stampGame(doc, m.active) || phaseFlip;
    if (!m.active) {
      _hideAll(doc);
      if (flipped) placeOverlayField();
      _failing.delete("pass");
      return null;
    }
    _ensureStyle(doc);
    let created = false;
    const shown = [];
    for (const p of BUILTIN) {
      const r = _ensureMount(doc, p.mountId, p.build);
      created = created || r.created;
      const ok = _paint(p.mountId, () => p.render(r.el, m));
      shown.push([r.el, ok && !(p.gated && !m.lobby)]);
    }
    for (const [, p] of _extraPanels) {
      const r = _ensureMount(doc, p.mountId, null);
      created = created || r.created;
      if (r.el.getAttribute("aria-label") !== p.label) r.el.setAttribute("aria-label", p.label);
      shown.push([r.el, _paint(p.mountId, () => p.render(_body(r.el), m, st))]);
    }
    // Place BEFORE un-hiding so a new mount never paints unpositioned.
    if (created || flipped) placeOverlayField();
    for (const [el, on] of shown) {
      if (el.hidden === on) el.hidden = !on;
    }
    _failing.delete("pass");
    return m;
  } catch (e) {
    _noteFault("pass", e);
    try {
      _hideAll(doc);
    } catch (_e) {
      // the document itself is what failed; nothing left to hide with.
    }
    return null;
  }
}

export const _internals = {
  STYLE_ID,
  BUILTIN,
  HP_CRIT,
  HP_LOW,
  _extraPanels,
  _stampGame,
};
