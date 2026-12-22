// web/js/lib/overlay_tft_comps.js
//
// s182 S4 - the in-game TFT "Comp Book" card: the comps worth building this
// set, readable at a glance while the game runs (operator goal: comp builds to
// follow WHILE IN GAME). It fills the reserved overlay planner slot
// (overlay_tft.js TFT_PLANNER_SLOT) through registerTftOverlayPanel().
//
// What it shows (docs rulings R1 / R2 / R4, section 3.4):
//   PASSIVE (click-through, no [data-rc-zone] anywhere)
//     - with a pick: the comp's label, its SOURCE badge and sample, the carry
//       and its three items, the Early / Mid / Late unit names, trait targets;
//     - without a pick: "Comp Book - N comps" and up to three labels + badges.
//   ACTIVE (the operator flipped the overlay interactive)
//     - the list, up to eight rows, each a button with badge + sample; a row
//       press picks that comp (POST COMPBOOK_SELECT_URL), the clear control
//       drops the pick. Rows and the clear control carry [data-rc-zone].
//
// s182 C4c: a comp whose trait data comes from the Riot patch notes or from
// inference over the operator's own matches (not the set's game data) carries
// an INFERRED badge: in the head row beside the title while the card shows
// that comp (no extra line, so the 228-px slot keeps its slack), and beside
// the source badge in the brief and list rows. An item picked from component
// data, never seen on a board, reads "<name>*" and the carry row adds "*calc".
//
// The four source labels are fixed by the route (R2): PINNED (the operator's
// own file), OWN-HISTORY, CLUSTER (past lobbies, aggregate) and UNTESTED (the
// trait-math seeds). UNTESTED never shows a number; a thin own sample says so
// plainly ("only 2 games, avg place 4.5").
//
// R1 - STATIC. The card never reads game state: no board fit, no owned-unit
// highlight, no contest count, no re-ordering. render() takes the TFT overlay
// model and the /api/state envelope only to read the phase for the fetch
// schedule. Nothing it paints depends on the board, gold, HP or lobby, and a
// test pins that the text is identical for any state.
//
// R4 - its own fetch schedule, NO /api/state change: on the first render, when
// state.tft_context.phase changes, every COMPBOOK_REFRESH_MS while the panel
// is rendering, and right after a pick. The payload's book.version is the key:
// rows are reused by comp_id and every node is updated in place, so a repaint
// never rebuilds a control (an innerHTML rebuild kills keyboard focus).
//
// A fetch error never reaches the screen raw. With no book yet the panel stays
// hidden while PASSIVE (it throws the documented hide signal) and reads "Comp
// Book unavailable" once ACTIVE; with a book already held it keeps painting it
// (the book is frozen for a live game anyway).
//
// No UI file may spell the engine's internal name (tests/test_tft_engine_guards
// guard 1): the payload's engine field is never read here.
//
// Styles are one injected <style id="ovt-comps-style">, scoped to the overlay
// shell, built only from the overlay.css section-0 tokens (palette law: no
// color literal; an undefined var fails silently). The widget frame and the
// .ovt-head row come from overlay.css and overlay_tft.js. ASCII only.

import { registerTftOverlayPanel, renderTftOverlay, TFT_PLANNER_SLOT } from "./overlay_tft.js";
import { releaseBody } from "./helpers.js";

export const COMPBOOK_URL = "/api/tft/engine/compbook";
export const COMPBOOK_MOCK_URL = "/data/ui_mock/tft_compbook.json";
export const COMPBOOK_SELECT_URL = "/api/tft/engine/compbook/select";
export const COMPBOOK_REFRESH_MS = 60000;
// After a failed fetch the next try is soon, not a full minute: the common
// failure is RC still starting while the overlay is already up.
const ERROR_RETRY_MS = 10000;

export const SOURCE_LABELS = Object.freeze(["PINNED", "OWN-HISTORY", "CLUSTER", "UNTESTED"]);
export const INFERRED_TEXT = "INFERRED";
export const COMPUTED_MARK = "*";
export const COMPUTED_NOTE = "*calc";
// S144-U-855: what the "*calc" key means, in words, for a screen reader. The
// key is aria-hidden; these words ride a clipped .ovc-sr span right after it.
export const COMPUTED_WORDS = "starred items computed from component data, not seen on a board";
// S144-U-888: what each starred item's "*" means, for a screen reader. The
// star is an aria-hidden span; this word rides a clipped .ovc-sr span right
// after the item, so the tree reads "Gargoyle Stoneplate computed".
export const COMPUTED_ITEM_WORD = "computed";
// S144-U-853: what each source badge code means, in words, for the ACTIVE
// rows' accessible names (the rows are the card's only focus stops). The
// dashboard twin's glosses (web/js/panels/tft_comps.js SOURCE_GLOSS), so a
// Tab user hears "from past lobbies", never "CLUSTER" or "own dash history".
// The badge text the eye reads stays the code.
const SOURCE_WORDS = Object.freeze({
  PINNED: "pinned by you",
  "OWN-HISTORY": "from your own games",
  CLUSTER: "from past lobbies",
  UNTESTED: "from set data, not played yet",
});
export const STATUS_TEXT = Object.freeze({
  loading: "Comp Book loading",
  warming: "Comp Book loading",
  set_not_ingested: "Set data missing for this set",
  empty: "No comps yet",
  error: "Comp Book unavailable",
});

const DASH = "-";
const TITLE = "Comp Book";
const LIST_MAX = 8;
const BRIEF_MAX = 3;
const ITEM_SLOTS = 3;
const LABEL_MAX = 40;
const NAME_MAX = 28;
const ID_MAX = 48;
const STAGES = Object.freeze([["early", "Early"], ["mid", "Mid"], ["late", "Late"]]);
// s182 C5 M1: the compact in-game card paints the opener and the FINAL board
// only (the target), dropping the transitional Mid row to free the height M2's
// 13 px text needs; Mid stays in the model (the dashboard twin and tests read
// it). "Start" = early, "Final" = late.
const CARD_STAGES = Object.freeze([["early", "Start"], ["late", "Final"]]);
// The signal render() throws when the panel has nothing to show: the TFT render
// pass hides a panel whose render throws (overlay_tft.js renderTftOverlay).
const IDLE_MESSAGE = "comp book idle";

// -- pure model ------------------------------------------------------------------

function _obj(v) {
  return v && typeof v === "object" && !Array.isArray(v) ? v : {};
}

// 7-bit printable ASCII only (a stray glyph from a hand-edited file must never
// reach the screen), whitespace collapsed, clamped. "" for a non-string.
function _ascii(v, max) {
  if (typeof v !== "string") return "";
  return v.replace(/[^\x20-\x7e]/g, "").replace(/\s+/g, " ").trim().slice(0, max);
}

function _int(v, lo, hi) {
  return typeof v === "number" && Number.isFinite(v) && Math.round(v) >= lo && Math.round(v) <= hi
    ? Math.round(v) : null;
}

// A payload the card can read: the route answers 200 always, a body that is not
// a status object (the audit server's {}, an {ok:false}) is "unavailable".
function _usable(p) {
  const o = _obj(p);
  return typeof o.status === "string" && o.status !== "" && o.ok !== false;
}

function _sourceLabel(c) {
  if (c.origin === "solver") return "UNTESTED";
  return SOURCE_LABELS.includes(c.source_label) ? c.source_label : "UNTESTED";
}

// "6 games, avg place 3.2" for a measured comp, "UNTESTED" for an untested one
// (never a number), "only 2 games, avg place 4.5" when the sample sits under
// the games floor (Risk 9, said plainly). S144-U-835: the old "6g avg 3.2" /
// "2g avg 4.5 (low)" named neither games nor place, and "(low)" said low what.
// "avg place", not the dashboard's "average place": the ACTIVE row is 178 px
// wide. A missing average adds no segment, never a "-".
// S144-U-838: the PASSIVE pick card paints this same line. S144-U-835 cut it
// to games only while the worst card used 225 of 226 px. S144-U-837 freed
// that height, and a line that does not fit beside the badges drops whole to
// the row's second line (S144-U-835), the line an OWN-HISTORY + INFERRED card
// already spends, so no card grows past that case (189.9 px at 1080, 251.0 px
// at 1440, measured).
function _sampleText(c, label) {
  if (label === "UNTESTED") return "UNTESTED";
  const s = _obj(c.sample);
  const games = _int(s.games, 0, 9999);
  if (games === null) return DASH;
  const avg = typeof s.avg_placement === "number" && Number.isFinite(s.avg_placement)
    ? s.avg_placement.toFixed(1) : null;
  const n = `${s.insufficient === true ? "only " : ""}${games} ${games === 1 ? "game" : "games"}`;
  return avg === null ? n : `${n}, avg place ${avg}`;
}

function _traits(c) {
  const out = [];
  for (const t of Array.isArray(c.trait_targets) ? c.trait_targets : []) {
    const o = _obj(t);
    const name = _ascii(o.trait, 24);
    const n = _int(o.count, 1, 99);
    if (name && n !== null) out.push(`${name} ${n}`);
  }
  return out;
}

function _carryName(c) {
  const k = _obj(c.carry);
  const fromUnits = _obj(_obj(c.units)[k.unit_api]).name;
  return _ascii(k.name, NAME_MAX) || _ascii(fromUnits, NAME_MAX) || DASH;
}

function _label(c) {
  const own = _ascii(c.label, LABEL_MAX);
  if (own) return own;
  const t = _traits(c).slice(0, 2);
  if (t.length) return t.join(" + ");
  return _carryName(c);
}

function _stageNames(c, key) {
  const b = _obj(c.boards)[key];
  const units = _obj(c.units);
  return (Array.isArray(b) ? b : []).map((api) => _ascii(_obj(units[api]).name, NAME_MAX) || DASH);
}

function _inferred(c) {
  return c.inferred === true;
}

// s182 C5 S1: the picked row leads the ACTIVE picker so it is reachable without
// scrolling; the rest keep book order (stable). No pick -> book order unchanged.
function _selectedFirst(rows, hit) {
  if (!hit) return rows;
  return [hit, ...rows.filter((r) => r !== hit)];
}

function _selectedModel(c, label, sample) {
  const k = _obj(c.carry);
  const names = Array.isArray(k.item_names) ? k.item_names : [];
  const srcs = Array.isArray(k.item_sources) ? k.item_sources : [];
  const items = [];
  const itemText = [];
  const itemCalc = [];
  let computed = false;
  for (let i = 0; i < ITEM_SLOTS; i += 1) {
    const name = _ascii(names[i], NAME_MAX) || DASH;
    const calc = name !== DASH && (srcs[i] === "computed" || (srcs.length === 0 && k.items_source === "computed"));
    computed = computed || calc;
    items.push(name);
    itemText.push(calc ? name + COMPUTED_MARK : name);
    itemCalc.push(calc);
  }
  const stages = {};
  const stageText = {};
  for (const [key] of STAGES) {
    stages[key] = _stageNames(c, key);
    stageText[key] = stages[key].length ? stages[key].join(", ") : DASH;
  }
  const traits = _traits(c);
  const units = _obj(c.units);
  const lateCosts = (Array.isArray(_obj(c.boards).late) ? c.boards.late : [])
    .map((api) => _int(_obj(units[api]).cost, 1, 9) || 0);
  return {
    comp_id: _ascii(c.comp_id, ID_MAX),
    label: _label(c),
    source_label: label,
    sample_text: sample,
    carry: { name: _carryName(c), cost: _int(k.cost, 1, 9), items, item_text: itemText, item_calc: itemCalc, computed },
    inferred: _inferred(c),
    stages,
    stage_text: stageText,
    late_costs: lateCosts,
    traits,
    traits_text: traits.length ? traits.join(", ") : DASH,
  };
}

/**
 * Pure view model of the Comp Book card from a GET /api/tft/engine/compbook
 * body. Every display string is final ("-" for anything unknown), ASCII, and
 * free of the payload's engine field. The card never reads game state (R1).
 *
 * @param {object|null} payload - the route body, or null when none is held.
 * @param {{active?:boolean, loading?:boolean, error?:boolean}} [opts] - active:
 *   the overlay is interactive; loading / error: the fetch state while no
 *   payload is held.
 * @returns {{visible:boolean, active:boolean, status:string, status_text:string,
 *   head_text:string, selected:null|object, list:object[], brief:object[], more:number}}
 */
export function compCardModel(payload, opts) {
  const o = _obj(opts);
  const active = o.active === true;
  const base = {
    visible: false, active, status: "", status_text: "", head_text: TITLE,
    selected: null, list: [], brief: [], more: 0,
  };
  const say = (status) => ({ ...base, visible: true, status, status_text: STATUS_TEXT[status] });

  if (!_usable(payload)) {
    if (!active) return base; // nothing to say yet, and a HUD does not nag
    // a body that arrived but is not a book (the audit server's {}, an ok:false)
    // is the same "unavailable" as a failed fetch
    const held = payload !== null && payload !== undefined;
    return say(o.error === true || held ? "error" : "loading");
  }
  const p = _obj(payload);
  if (p.status === "warming") return say("warming");
  if (p.status === "set_not_ingested") {
    // S144-U-845: name the set the route serves as live_set, as the dashboard
    // twin does ("Set 19 data missing"); "this set" named nothing. The generic
    // words stay for a body without a usable live set, never "Set null".
    const live = Number.isInteger(p.live_set) && p.live_set > 0 ? p.live_set : null;
    const miss = say("set_not_ingested");
    return live === null ? miss : { ...miss, status_text: `Set ${live} data missing` };
  }
  const comps = (Array.isArray(_obj(p.book).comps) ? p.book.comps : [])
    .filter((c) => c && typeof c === "object" && _ascii(c.comp_id, ID_MAX));
  if (p.status === "empty" || !comps.length) return say(p.status === "ready" || p.status === "empty" ? "empty" : "error");

  const pick = _ascii(_obj(p.book).selected_comp_id, ID_MAX);
  const rows = comps.map((c) => {
    const label = _sourceLabel(c);
    return {
      comp: c,
      row: {
        comp_id: _ascii(c.comp_id, ID_MAX),
        label: _label(c),
        source_label: label,
        sample_text: _sampleText(c, label),
        inferred: _inferred(c),
        is_selected: false,
      },
    };
  });
  const hit = rows.find((r) => r.row.comp_id === pick);
  if (hit) hit.row.is_selected = true;
  const n = rows.length;
  return {
    ...base,
    visible: true,
    head_text: `${TITLE} - ${n} ${n === 1 ? "comp" : "comps"}`,
    selected: hit ? _selectedModel(hit.comp, hit.row.source_label, hit.row.sample_text) : null,
    // s182 C5 S1: the ACTIVE picker lists EVERY comp (the .ovc-list scrolls), so
    // comps past the old 8-row cap can be picked in game; the list is ordered
    // selected-first so the picked comp is reachable without scrolling.
    list: _selectedFirst(rows, hit).map((r) => r.row),
    brief: rows.slice(0, BRIEF_MAX).map((r) => ({
      comp_id: r.row.comp_id, label: r.row.label, source_label: r.row.source_label,
      inferred: r.row.inferred,
    })),
    more: 0,
  };
}

// -- injected styles ----------------------------------------------------------------

const STYLE_ID = "ovt-comps-style";
const P = 'body[data-shell="overlay"] .ovt-panel ';

export const COMPS_OVERLAY_CSS = [
  // The widget's usable height is the slot (y 836) down to 16 px above the screen
  // bottom (overlay_layout _applyPos --ovx-maxh = 228 design px); the tallest
  // card (OWN-HISTORY + INFERRED with its sample wrapped, a 9-unit late board)
  // is measured at 212 of 226 (S144-U-837, RM-2212), so nothing scrolls or clips.
  P + ".ovc-root { display: flex; flex-direction: column; gap: 2px; min-width: 0; }",
  P + ".ovc-root [hidden] { display: none; }",
  P + ".ovc-root .ovt-head { margin: 0; display: flex; align-items: center; justify-content: space-between; gap: 5px; }",
  // S144-U-836: the pick card and the brief hide the title head (s182 C5 N5),
  // but the display: flex above tied ".ovc-root [hidden]" and came later, so
  // the head painted anyway and the brief read "COMP BOOK" over "Comp Book -
  // 7 comps". The child rule outranks it. The card or brief that follows then
  // starts under the planner's hotkey hint (overlay.css .ovx-hotkey-hint: one
  // --fs-ov-sigil line at top 6 px, the widget's own top pad) plus a 2 px gap,
  // the lane the hidden head used to lend it.
  P + ".ovc-root > .ovt-head[hidden] { display: none; }",
  P + ".ovc-root > .ovt-head[hidden] ~ .ovc-card,",
  P + ".ovc-root > .ovt-head[hidden] ~ .ovc-brief { margin-top: calc(var(--fs-ov-sigil) + 2px); }",
  P + ".ovc-status {",
  "  padding: 4px 6px; border-radius: 4px; background: rgba(var(--ovx-bg-nested), 0.9);",
  "  color: rgba(var(--ovx-text), 0.85); font-size: var(--fs-ov-chip); line-height: 1.3;",
  "}",
  P + ".ovc-badge {",
  "  flex: none; padding: 0 5px; border-radius: 3px; border: 1px solid rgba(var(--ovx-text), 0.35);",
  "  background: rgba(var(--ovx-bg-nested), 0.9); color: rgba(var(--ovx-text), 0.92);",
  "  font-size: var(--fs-ov-head); font-weight: 700; letter-spacing: 0.06em;",
  "  line-height: 1.35; text-transform: uppercase; white-space: nowrap;",
  "}",
  P + '.ovc-badge[data-src="PINNED"] {',
  "  border-color: rgba(var(--ovx-gold), 0.85); color: rgb(var(--ovx-gold));",
  "}",
  P + '.ovc-badge[data-src="OWN-HISTORY"] {',
  "  border-color: rgba(var(--ovx-cyan), 0.85); color: rgb(var(--ovx-cyan));",
  "}",
  // untested: dashed amber, so it never reads as a measured comp
  P + '.ovc-badge[data-src="UNTESTED"] {',
  "  border-style: dashed; border-color: rgba(var(--ovx-warn), 0.9); color: rgb(var(--ovx-warn));",
  "}",
  // INFERRED: dotted cyan, the word itself is the signal (never colour alone)
  P + ".ovc-badge.ovc-inf { border-style: dotted; border-color: rgba(var(--ovx-cyan), 0.85);",
  "  color: rgb(var(--ovx-cyan)); letter-spacing: 0.02em; padding: 0 3px; }",
  P + ".ovc-badges { display: flex; align-items: center; gap: 3px; min-width: 0; }",
  // S144-U-854: the badge words for a screen reader, clipped to 1x1 and out of
  // flow, so the flex rows they sit in (gap, space-between) never see them
  P + ".ovc-sr { position: absolute; width: 1px; height: 1px; margin: -1px; padding: 0;",
  "  border: 0; overflow: hidden; clip: rect(0 0 0 0); clip-path: inset(50%); white-space: nowrap; }",
  P + ".ovc-carry-note { flex: none; color: rgba(var(--ovx-warn), 0.95); font-size: var(--fs-ov-head);",
  "  font-weight: 700; line-height: 1; }",
  // the card text sits on the nested 0.9 backing like every other TFT cell: on the
  // bare 0.58 frame the 11 px names measured under contrast over bright game pixels
  P + ".ovc-card { display: flex; flex-direction: column; min-width: 0; padding: 2px 6px;",
  "  border-radius: 4px; background: rgba(var(--ovx-bg-nested), 0.9); }",
  // S144-U-835: the row wraps, so a sample that does not fit beside its badges
  // (OWN-HISTORY + INFERRED, 38 px left) drops WHOLE to its own line; no-wrap,
  // it ran 52 px past the row and the widget's overflow-x cut it ("(low)" was
  // the cut part).
  P + ".ovc-id { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between;",
  "  gap: 0 5px; min-width: 0; }",
  // s182 C5: the label is ONE line in the compact in-game card (the full label
  // rides the ACTIVE list row and the dashboard); a long one ellipsises rather
  // than spend a second line of the 228 px budget M1/M2 need.
  P + ".ovc-label {",
  "  min-width: 0; color: rgba(var(--ovx-text), 0.96);",
  "  font-size: var(--fs-ov-chip); font-weight: 700; line-height: 1.25;",
  "  display: -webkit-box; -webkit-box-orient: vertical; -webkit-line-clamp: 1; overflow: hidden;",
  "  overflow-wrap: anywhere;",
  "}",
  // the ACTIVE list row keeps a 2-line label (that list scrolls, so no budget)
  P + ".ovc-row .ovc-label { -webkit-line-clamp: 2; }",
  P + ".ovc-sample {",
  "  flex: none; color: rgba(var(--ovx-text), 0.80);",
  "  font-size: var(--fs-ov-head); font-variant-numeric: tabular-nums; white-space: nowrap;",
  "}",
  // S144-U-837: the carry row is ONE line - "Carry Aurelion Sol 5-cost" - and
  // never breaks a name or a cost inside itself. With the "*calc" key on it the
  // row needed ~188 of its 180 px, so "Aurelion / Sol" and "5- / cost" split
  // over two lines and cost the card the 13 px an OWN-HISTORY + INFERRED card
  // needs for its wrapped sample. The key now ends the items row, beside the
  // starred items it explains; a cost that still does not fit drops WHOLE.
  P + ".ovc-carry {",
  "  display: flex; flex-wrap: wrap; align-items: baseline; gap: 0 6px; min-width: 0;",
  "  color: rgba(var(--ovx-text), 0.95); font-size: var(--fs-ov-chip); line-height: 1.25;",
  "}",
  P + ".ovc-carry-lab { color: rgba(var(--ovx-gold), 0.85); font-size: var(--fs-ov-head); font-weight: 700; }",
  P + ".ovc-carry-name { min-width: 0; font-weight: 700; white-space: nowrap; overflow: hidden;",
  "  text-overflow: ellipsis; }",
  P + ".ovc-carry-cost { flex: none; color: rgba(var(--ovx-text), 0.70); font-size: var(--fs-ov-head);",
  "  font-variant-numeric: tabular-nums; white-space: nowrap; }",
  // RM-2212: text 10 percent wider (the hosted Linux face) dropped the "*calc"
  // key under the last item, +15 px, and the slot clipped 5. The block takes no
  // letter-spacing, so the key stays beside the item there; and where a wider
  // face still drops it, the 1 px row gap and tight lines keep the card whole.
  P + ".ovc-items { display: flex; flex-wrap: wrap; align-items: center; gap: 1px 3px; letter-spacing: 0; }",
  // s182 C5 M2: carry items are payload the player reads in game, so >= 13px
  P + ".ovc-item {",
  "  padding: 0 4px; border-radius: 3px; border: 1px solid rgba(var(--ovx-gold), 0.18);",
  "  background: rgba(var(--ovx-bg-nested), 0.9); color: rgba(var(--ovx-text), 0.92);",
  "  font-size: var(--fs-ov-chip); line-height: 1.2;",
  "}",
  P + ".ovc-stages { margin: 0; display: flex; flex-direction: column; gap: 1px; }",
  P + ".ovc-stage { display: grid; grid-template-columns: 36px minmax(0, 1fr); gap: 4px; align-items: start; }",
  // the Final (late) board is the target: the stage label stays small, the unit
  // names it carries are 13px. S144-U-1017: no line clamp here or on the traits -
  // _fitLines drops whole names and counts them ("+N"), it never cuts one.
  // RM-2278: the names take no letter-spacing (the widget lends them 0.27 px a
  // letter). On the hosted Linux face, about 9.5 percent wider, that spacing
  // put an 8-unit Final on 6 lines, so Start lost 3 names to "+3"; without it
  // Start takes 2 lines and Final 5 in the same 140 px column and height.
  P + ".ovc-stage-lab { margin: 0; color: rgba(var(--ovx-gold), 0.85); font-size: var(--fs-ov-head);",
  "  font-weight: 700; line-height: 1.3; }",
  P + ".ovc-stage-names { margin: 0; color: rgba(var(--ovx-text), 0.92); font-size: var(--fs-ov-chip);",
  "  line-height: 1.22; overflow-wrap: anywhere; letter-spacing: 0; }",
  P + ".ovc-traits { color: rgba(var(--ovx-cyan), 0.92); font-size: var(--fs-ov-chip);",
  "  line-height: 1.25; font-variant-numeric: tabular-nums; }",
  P + ".ovc-cut { color: rgba(var(--ovx-text), 0.80); font-weight: 700; white-space: nowrap; }",
  P + ".ovc-brief { display: flex; flex-direction: column; gap: 3px; }",
  // s182 C5 S4: a nested 0.9 backing so the brief head clears contrast over
  // bright game pixels (on the bare 0.58 frame it read 3.25:1 over white)
  P + ".ovc-brief-head { padding: 2px 6px; border-radius: 4px;",
  "  background: rgba(var(--ovx-bg-nested), 0.9); color: rgba(var(--ovx-text), 0.80);",
  "  font-size: var(--fs-ov-head); line-height: 1.25; font-variant-numeric: tabular-nums; }",
  P + ".ovc-brief-row { display: flex; flex-direction: column; gap: 1px; min-width: 0;",
  "  padding: 2px 6px; border-radius: 4px; background: rgba(var(--ovx-bg-nested), 0.9); }",
  P + ".ovc-brief-row .ovc-badges { align-self: flex-start; }",
  P + ".ovc-list { display: flex; flex-direction: column; gap: 2px; max-height: 176px; overflow-y: auto; }",
  P + ".ovc-rows { display: flex; flex-direction: column; gap: 2px; }",
  P + ".ovc-row, " + P + ".ovc-clear {",
  "  display: flex; flex-direction: column; justify-content: center; gap: 1px; width: 100%;",
  "  min-height: var(--hit-min); margin: 0; padding: 2px 6px; text-align: left; cursor: pointer;",
  "  border-radius: 4px; border: 1px solid rgba(var(--ovx-gold), 0.18);",
  "  background: rgba(var(--ovx-bg-nested), 0.9); color: rgba(var(--ovx-text), 0.95);",
  "  font-family: inherit;",
  "}",
  P + ".ovc-row[aria-pressed=\"true\"] { border-color: rgb(var(--ovx-cyan)); }",
  P + ".ovc-row:focus-visible, " + P + ".ovc-clear:focus-visible {",
  "  outline: 2px solid rgb(var(--ovx-cyan)); outline-offset: 1px;",
  "}",
  P + ".ovc-row-top { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between;",
  "  gap: 1px 5px; min-width: 0; }",
  P + ".ovc-row-sample { color: rgba(var(--ovx-text), 0.80); font-size: var(--fs-ov-head);",
  "  font-variant-numeric: tabular-nums; }",
  P + ".ovc-clear { min-height: var(--hit-min); align-items: center; color: rgba(var(--ovx-text), 0.80);",
  "  font-size: var(--fs-ov-chip); }",
  P + ".ovc-more { padding: 2px 6px; color: rgba(var(--ovx-text), 0.62); font-size: var(--fs-ov-head); }",
].join("\n");

// -- DOM glue --------------------------------------------------------------------------

function _doc(deps) {
  return deps.doc || (typeof document !== "undefined" ? document : null);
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

function _setAttr(node, name, val) {
  if (!node || !node.setAttribute) return;
  if (val === "" || val === null || val === undefined) {
    if (node.getAttribute(name) !== null) node.removeAttribute(name);
  } else if (node.getAttribute(name) !== String(val)) {
    node.setAttribute(name, String(val));
  }
}

function _setHidden(node, hidden) {
  if (node && node.hidden !== !!hidden) node.hidden = !!hidden;
}

function _ensureStyle(doc) {
  if (!doc.getElementById || doc.getElementById(STYLE_ID)) return;
  const st = doc.createElement("style");
  st.id = STYLE_ID;
  st.textContent = COMPS_OVERLAY_CSS;
  (doc.head || doc.documentElement || doc.body).appendChild(st);
}

// S144-U-854: both badges are aria-hidden. They are plain spans, so browse
// mode read their text, the code ("CLUSTER", "OWN-HISTORY INFERRED"), and a
// name on a generic span never reached the tree. The words a screen reader
// hears ride a clipped .ovc-sr span instead (_srWords); the eye still reads
// the code.
function _badge(doc) {
  const b = _el(doc, "span", "ovc-badge", DASH);
  b.setAttribute("aria-hidden", "true");
  return b;
}

// a 1x1 clipped span out of flow: words for a screen reader, no painted box
function _srWords(doc) {
  return _el(doc, "span", "ovc-sr", "");
}

function _paintBadge(node, label) {
  _setText(node, label);
  _setAttr(node, "data-src", label);
}

function _infBadge(doc) {
  const b = _el(doc, "span", "ovc-badge ovc-inf", INFERRED_TEXT);
  b.setAttribute("aria-hidden", "true");
  b.hidden = true;
  return b;
}

// a source badge and its INFERRED partner on one line
function _badges(doc) {
  const wrap = _el(doc, "span", "ovc-badges");
  const src = _badge(doc);
  const inf = _infBadge(doc);
  wrap.appendChild(src);
  wrap.appendChild(inf);
  return { wrap, src, inf };
}

// Builds the card once into a panel body and returns the node refs the painter
// updates in place. Nothing here is ever rebuilt (focus survival).
function _build(doc, body, handlers) {
  // S144-U-818: the card is NOT a second group. Its panel mount (#ovt-planner,
  // a role="group") is named "Comp Book" by the registered label, so a group
  // here was read as a nested twin of the same name.
  const root = _el(doc, "div", "ovc-root");

  const head = _el(doc, "div", "ovt-head");
  const title = _el(doc, "span", "ovt-title", TITLE);
  title.setAttribute("aria-hidden", "true");
  head.appendChild(title);
  const headInf = _infBadge(doc);
  head.appendChild(headInf);
  root.appendChild(head);

  const status = _el(doc, "div", "ovc-status", "");
  status.hidden = true;
  root.appendChild(status);

  // PASSIVE, with a pick
  const card = _el(doc, "section", "ovc-card");
  card.hidden = true;
  const id = _el(doc, "div", "ovc-id");
  const cardBadge = _badge(doc);
  // s182 C5 N5: INFERRED rides the card's own metadata line (the in-card title
  // head is dropped on the pick card - the widget frame already labels it - to
  // free the ~20 px the 13 px payload needs within the 228 px slot, M1).
  // S144-U-836: the head only really hides since U-836, and the card keeps a
  // --fs-ov-sigil + 2 px lane for the hotkey hint, so the measured saving is 6 px.
  const cardInf = _infBadge(doc);
  const cardLabel = _el(doc, "span", "ovc-label", DASH);
  const cardSample = _el(doc, "span", "ovc-sample", DASH);
  // S144-U-854: the words sit between the label and the sample, the ACTIVE
  // row name's order (compRowName)
  const cardWords = _srWords(doc);
  id.appendChild(cardBadge);
  id.appendChild(cardInf);
  id.appendChild(cardWords);
  id.appendChild(cardSample);
  // s182 C5 S3: the comp LABEL leads the card (what to build); the source badge
  // and sample follow as metadata - the eye lands on the comp, not provenance.
  card.appendChild(cardLabel);
  card.appendChild(id);
  const carry = _el(doc, "div", "ovc-carry");
  carry.appendChild(_el(doc, "span", "ovc-carry-lab", "Carry"));
  const carryName = _el(doc, "span", "ovc-carry-name", DASH);
  const carryCost = _el(doc, "span", "ovc-carry-cost", DASH);
  const carryNote = _el(doc, "span", "ovc-carry-note", COMPUTED_NOTE);
  // S144-U-855: the key is a plain span, so browse mode read "*calc" and an
  // aria-label on it never reached the tree; the words span says the meaning
  carryNote.setAttribute("aria-hidden", "true");
  carryNote.hidden = true;
  const calcWords = _el(doc, "span", "ovc-sr ovc-calc-words", COMPUTED_WORDS);
  calcWords.hidden = true;
  carry.appendChild(carryName);
  carry.appendChild(carryCost);
  card.appendChild(carry);
  const itemsEl = _el(doc, "div", "ovc-items");
  const items = [];
  for (let i = 0; i < ITEM_SLOTS; i += 1) {
    // S144-U-888: the star was part of the item's text, so a screen reader
    // read "Gargoyle Stoneplate*" (the symbol name, or nothing). The name and
    // the star are now two spans - the eye's text is unchanged - the star is
    // aria-hidden, and a clipped words span after the item says "computed".
    const it = _el(doc, "span", "ovc-item");
    const name = _el(doc, "span", "ovc-item-name", DASH);
    const mark = _el(doc, "span", "ovc-item-mark", "");
    mark.setAttribute("aria-hidden", "true");
    mark.hidden = true;
    it.appendChild(name);
    it.appendChild(mark);
    const words = _el(doc, "span", "ovc-sr ovc-item-words", COMPUTED_ITEM_WORD);
    words.hidden = true;
    items.push({ el: it, name, mark, words });
    itemsEl.appendChild(it);
    itemsEl.appendChild(words);
  }
  // S144-U-837: the "*calc" key ends the items row, after the starred items it
  // explains, so the carry row above stays one whole line.
  itemsEl.appendChild(carryNote);
  itemsEl.appendChild(calcWords);
  card.appendChild(itemsEl);
  const stagesEl = _el(doc, "dl", "ovc-stages");
  const stages = {};
  for (const [key, text] of CARD_STAGES) {
    const row = _el(doc, "div", "ovc-stage");
    row.appendChild(_el(doc, "dt", "ovc-stage-lab", text));
    stages[key] = _nameLine(doc, "dd", "ovc-stage-names");
    stages[key].el.setAttribute("data-stage", key);
    row.appendChild(stages[key].el);
    stagesEl.appendChild(row);
  }
  card.appendChild(stagesEl);
  const traits = _nameLine(doc, "div", "ovc-traits");
  card.appendChild(traits.el);
  root.appendChild(card);

  // PASSIVE, no pick: a short brief
  const brief = _el(doc, "section", "ovc-brief");
  brief.hidden = true;
  const briefHead = _el(doc, "div", "ovc-brief-head", TITLE);
  brief.appendChild(briefHead);
  const briefRows = [];
  for (let i = 0; i < BRIEF_MAX; i += 1) {
    const r = _el(doc, "div", "ovc-brief-row");
    const b = _badges(doc);
    const l = _el(doc, "span", "ovc-label", DASH);
    // S144-U-854: the words follow the label ("KDA 4 + Arcanist 2 from your
    // own games, inferred"), so the comp is heard before its provenance
    const w = _srWords(doc);
    r.appendChild(b.wrap);
    r.appendChild(l);
    r.appendChild(w);
    r.hidden = true;
    briefRows.push({ el: r, badge: b.src, inf: b.inf, label: l, words: w });
    brief.appendChild(r);
  }
  root.appendChild(brief);

  // ACTIVE: the picker. Rows are built per comp_id and reused (see _syncRows).
  const list = _el(doc, "section", "ovc-list");
  list.hidden = true;
  const clear = _el(doc, "button", "ovc-clear", "Clear pick");
  clear.setAttribute("type", "button");
  clear.hidden = true;
  clear.addEventListener("click", () => handlers.pick(null));
  const rowsEl = _el(doc, "div", "ovc-rows");
  const more = _el(doc, "div", "ovc-more", "");
  more.hidden = true;
  // s182 C5 S2: the Clear control sits ABOVE the rows so it never falls below
  // the scroll fold; the rows (selected-first, S1) follow and scroll on their own.
  list.appendChild(clear);
  list.appendChild(rowsEl);
  list.appendChild(more);
  root.appendChild(list);

  body.appendChild(root);
  return {
    root, head, title, headInf, status, card, cardBadge, cardInf, cardWords, cardLabel, cardSample,
    carryName, carryCost, carryNote, calcWords, items,
    stages, traits, brief, briefHead, briefRows, list, clear, rowsEl, more, rows: new Map(), doc,
    fit: null, fitKey: "",
  };
}

// -- whole names (S144-U-1017) -----------------------------------------------------------
// The card is click-through in a game, so nothing can open a title: a name the
// eye cannot read is lost. A line shows whole names and counts the rest ("+2").
// A screen reader skips the count and hears the dropped names instead.

function _nameLine(doc, tag, cls) {
  const el = _el(doc, tag, cls);
  const names = _el(doc, "span", "ovc-names", DASH);
  const cut = _el(doc, "span", "ovc-cut", "");
  cut.setAttribute("aria-hidden", "true");
  const rest = _el(doc, "span", "ovc-sr ovc-rest", "");
  for (const n of [names, cut, rest]) el.appendChild(n);
  _setHidden(cut, true);
  _setHidden(rest, true);
  return { el, names, cut, rest };
}

function _paintNames(line, all, drop) {
  const kept = all.filter((_n, i) => !drop.has(i));
  const gone = all.filter((_n, i) => drop.has(i));
  _setText(line.names, kept.join(", ") || DASH);
  _setText(line.cut, gone.length ? ` +${gone.length}` : "");
  _setText(line.rest, gone.length ? `, ${gone.join(", ")}` : "");
  _setHidden(line.cut, !gone.length);
  _setHidden(line.rest, !gone.length);
}

// Drops whole names in `order` until fits() holds; the last name always stays.
function _dropUntil(line, all, order, fits) {
  const drop = new Set();
  _paintNames(line, all, drop);
  for (const i of order) {
    if (drop.size >= all.length - 1 || fits()) break;
    drop.add(i);
    _paintNames(line, all, drop);
  }
  return drop;
}

// The order Final gives its units up in: first the ones the card names
// elsewhere (the Start line as painted, the carry), then the rest; the cheaper
// unit first in each group, the later one on a tie.
export function finalDropOrder(names, costs, named) {
  return names.map((_n, i) => i).sort((a, b) => (named.has(names[b]) - named.has(names[a]))
    || ((costs[a] || 0) - (costs[b] || 0)) || (b - a));
}

const _fromEnd = (all) => all.map((_n, i) => i).reverse();

// Start and the traits hold to one line each while Final takes the height the
// slot has left, two lines at the least. Room still spare after that gives
// Start, then the traits, their dropped names back. Runs when the pick or the
// slot's size changes, so a later state tick writes nothing. With no layout to
// read (hidden, or the node tests) every name stays.
function _fitLines(dom) {
  const s = dom.fit;
  if (!s) return;
  const w = typeof dom.root.closest === "function" ? dom.root.closest(".ovx-widget") : null;
  const wide = w && !dom.card.hidden ? w.clientWidth : 0;
  const key = JSON.stringify([s.stages, s.late_costs, s.traits, s.carry, s.label, s.sample_text,
    s.source_label, s.inferred, wide, wide ? getComputedStyle(w).maxHeight : "", wide ? dom.card.offsetHeight : 0]);
  if (key === dom.fitKey) return;
  const none = new Set();
  const start = s.stages.early;
  const late = s.stages.late;
  _paintNames(dom.stages.early, start, none);
  _paintNames(dom.stages.late, late, none);
  _paintNames(dom.traits, s.traits, none);
  if (!wide) {
    dom.fitKey = key;
    return;
  }
  const lines = (l) => l.el.offsetHeight / parseFloat(getComputedStyle(l.el).lineHeight);
  const one = (l) => () => lines(l) < 1.5;
  const fits = () => w.scrollHeight <= w.clientHeight;
  const gone = _dropUntil(dom.stages.early, start, _fromEnd(start), one(dom.stages.early));
  const goneTraits = _dropUntil(dom.traits, s.traits, _fromEnd(s.traits), one(dom.traits));
  const named = new Set(start.filter((_n, i) => !gone.has(i)));
  named.add(s.carry.name);
  _dropUntil(dom.stages.late, late, finalDropOrder(late, s.late_costs, named),
    () => fits() || lines(dom.stages.late) < 2.5);
  for (const [line, all, drop] of [[dom.stages.early, start, gone], [dom.traits, s.traits, goneTraits]]) {
    if (!drop.size) continue;
    _paintNames(line, all, none);
    if (!fits()) _paintNames(line, all, drop);
  }
  dom.fitKey = JSON.stringify([...JSON.parse(key).slice(0, -1), dom.card.offsetHeight]);
}

// The panel is painted while still hidden and un-hidden after (overlay_tft.js),
// and a face can load late: fit again when the card's own size changes, before
// the frame is shown.
function _watchFit(dom) {
  if (typeof ResizeObserver !== "function") return;
  new ResizeObserver(() => _fitLines(dom)).observe(dom.card);
}

function _buildRow(dom, compId, handlers) {
  const doc = dom.doc;
  const row = _el(doc, "button", "ovc-row");
  row.setAttribute("type", "button");
  row.setAttribute("data-rc-zone", "1");
  row.setAttribute("data-comp-id", compId);
  const top = _el(doc, "span", "ovc-row-top");
  top.appendChild(_badges(doc).wrap);
  top.appendChild(_el(doc, "span", "ovc-row-sample", DASH));
  row.appendChild(top);
  row.appendChild(_el(doc, "span", "ovc-label", DASH));
  row.addEventListener("click", () => {
    handlers.pick(row.getAttribute("aria-pressed") === "true" ? null : compId);
  });
  return row;
}

function _paintRow(row, r) {
  const top = row.children[0];
  const badges = top.children[0];
  _paintBadge(badges.children[0], r.source_label);
  _setHidden(badges.children[1], !r.inferred);
  _setText(top.children[1], r.sample_text);
  _setText(row.children[1], r.label);
  _setAttr(row, "aria-pressed", r.is_selected ? "true" : "false");
  _setAttr(row, "aria-label", compRowName(r));
}

// S144-U-853: "<label>, <source in words>[, inferred][, <sample>]". An
// UNTESTED row's sample IS the code, and a "-" sample says nothing, so
// neither adds a segment.
export function compRowName(r) {
  const parts = [r.label, compSourceWords(r)];
  if (r.source_label !== "UNTESTED" && r.sample_text && r.sample_text !== DASH) {
    parts.push(r.sample_text);
  }
  return parts.join(", ");
}

// S144-U-854: "<source in words>[, inferred]" - what the PASSIVE card's and
// brief rows' .ovc-sr span says in place of the aria-hidden badges, and the
// middle of an ACTIVE row's name.
export function compSourceWords(r) {
  const w = SOURCE_WORDS[r.source_label] || SOURCE_WORDS.UNTESTED;
  return r.inferred ? `${w}, ${INFERRED_TEXT.toLowerCase()}` : w;
}

// Keyed reconcile: a row node lives as long as its comp_id is in the list, and
// moves only when the order really differs - a focused row is never rebuilt or
// needlessly re-inserted (either one drops focus).
function _syncRows(dom, list, handlers) {
  const want = new Set(list.map((r) => r.comp_id));
  for (const [id, node] of [...dom.rows]) {
    if (!want.has(id)) {
      dom.rowsEl.removeChild(node);
      dom.rows.delete(id);
    }
  }
  let i = 0;
  for (const r of list) {
    let node = dom.rows.get(r.comp_id);
    if (!node) {
      node = _buildRow(dom, r.comp_id, handlers);
      dom.rows.set(r.comp_id, node);
    }
    const cur = dom.rowsEl.children[i];
    if (cur !== node) dom.rowsEl.insertBefore(node, cur || null);
    _paintRow(node, r);
    i += 1;
  }
}

function _dropRows(dom) {
  for (const [id, node] of [...dom.rows]) {
    dom.rowsEl.removeChild(node);
    dom.rows.delete(id);
  }
}

function _paint(dom, m, handlers) {
  const ok = !!m.status_text;
  _setText(dom.status, m.status_text);
  _setHidden(dom.status, !ok);
  const hasList = !ok && m.list.length > 0;
  const showCard = hasList && !m.active && !!m.selected;
  const showBrief = hasList && !m.active && !m.selected;
  const showList = hasList && m.active;
  _setText(dom.briefHead, m.head_text);
  _setHidden(dom.card, !showCard);
  // the in-card title head is only for the ACTIVE picker / status line; the pick
  // card and the brief carry their own heading (N5, and the M1 height budget)
  _setHidden(dom.head, showCard || showBrief);
  _setHidden(dom.headInf, true);
  _setHidden(dom.brief, !showBrief);
  _setHidden(dom.list, !showList);

  if (m.selected) {
    const s = m.selected;
    _paintBadge(dom.cardBadge, s.source_label);
    _setHidden(dom.cardInf, !s.inferred);
    _setText(dom.cardWords, compSourceWords(s));
    _setText(dom.cardLabel, s.label);
    // the label is clamped and the name lines count what they drop, to bound
    // the card (M1); the whole text stays on title
    _setAttr(dom.cardLabel, "title", s.label);
    // an UNTESTED comp's badge already says it; the slot then stays empty
    _setText(dom.cardSample, s.source_label === "UNTESTED" ? "" : s.sample_text);
    _setText(dom.carryName, s.carry.name);
    // an ellipsised carry name keeps its whole text on title (S144-U-837)
    _setAttr(dom.carryName, "title", s.carry.name);
    _setText(dom.carryCost, s.carry.cost === null ? DASH : `${s.carry.cost}-cost`);
    _setHidden(dom.carryNote, !s.carry.computed);
    _setHidden(dom.calcWords, !s.carry.computed);
    for (let i = 0; i < dom.items.length; i += 1) {
      const slot = dom.items[i];
      const calc = s.carry.item_calc[i] === true;
      _setText(slot.name, s.carry.items[i]);
      // empty as well as hidden, so the item's textContent stays "<name>*" /
      // "<name>", the text the eye reads
      _setText(slot.mark, calc ? COMPUTED_MARK : "");
      _setHidden(slot.mark, !calc);
      _setHidden(slot.words, !calc);
    }
    for (const [key] of CARD_STAGES) _setAttr(dom.stages[key].el, "title", s.stage_text[key]);
    _setAttr(dom.traits.el, "title", s.traits_text);
    dom.fit = s;
  }
  for (let i = 0; i < dom.briefRows.length; i += 1) {
    const r = m.brief[i];
    const slot = dom.briefRows[i];
    _setHidden(slot.el, !(showBrief && r));
    if (r) {
      _paintBadge(slot.badge, r.source_label);
      _setHidden(slot.inf, !r.inferred);
      _setText(slot.label, r.label);
      _setText(slot.words, compSourceWords(r));
    }
  }
  // PASSIVE paints no zone at all: the picker's rows exist only while ACTIVE,
  // and the clear control carries its zone only while it is shown.
  if (showList) _syncRows(dom, m.list, handlers);
  else _dropRows(dom);
  const showClear = showList && !!m.selected;
  _setHidden(dom.clear, !showClear);
  _setAttr(dom.clear, "data-rc-zone", showClear ? "1" : "");
  _setText(dom.more, m.more > 0 ? `${m.more} more not shown` : "");
  _setHidden(dom.more, !(showList && m.more > 0));
  _fitLines(dom);
}

// -- controller: fetch schedule, pick, paint ------------------------------------------------

function _defaultActive() {
  try {
    return document.documentElement.classList.contains("rc-shell-active");
  } catch (_e) {
    return false; // headless / locked-down document: PASSIVE (safe)
  }
}

function _defaultMock() {
  try {
    return document.body.dataset.uiMock === "1" || document.body.getAttribute("data-ui-mock") === "1";
  } catch (_e) {
    return false;
  }
}

function _phaseOf(state) {
  const ctx = _obj(_obj(state).tft_context);
  return typeof ctx.phase === "string" ? ctx.phase : "";
}

function _withPick(payload, id) {
  if (!payload || !payload.book) return payload;
  return { ...payload, book: { ...payload.book, selected_comp_id: id } };
}

/**
 * The card's stateful half. Every external input is injectable so the tests
 * need no browser: fetchFn, now (ms), isActive, isMock, doc.
 * render(bodyEl, overlayModel, state) paints and returns whether the panel has
 * anything to show.
 */
export function createCompsController(deps = {}) {
  const fetchFn = deps.fetchFn || (typeof fetch === "function" ? (...a) => fetch(...a) : null);
  const now = deps.now || (() => Date.now());
  const isActive = deps.isActive || _defaultActive;
  const isMock = deps.isMock || _defaultMock;
  // Re-runs the TFT render pass with the last state seen. The pass only un-hides
  // a panel on a state tick; a book that lands between ticks while the panel is
  // idle (hidden) would otherwise wait for the next one.
  const rerender = typeof deps.rerender === "function" ? deps.rerender : null;

  const S = {
    idle: true,
    lastState: undefined,
    payload: null,
    fetchState: "idle", // idle -> loading -> ok | error
    lastAt: null,
    retryAt: 0,
    inflight: false,
    refetch: false,
    // S144-U-863: picks made (picks) and picks whose POST is still out (posting).
    // A read that started before a pick, or while one was still being stored,
    // carries the old stored pick; its book is kept but the pick shown stays the
    // one the player made, until a read started after the store says otherwise.
    picks: 0,
    posting: 0,
    // S144-U-864: the pick the server last said it holds (a clean read, or a
    // POST it accepted). A refused pick rolls the card back to it only when no
    // newer pick was made - never to an older pick that may itself be refused,
    // and never over a newer pick still on the wire.
    stored: undefined,
    // S144-U-865: the card shows a rollback to the stored pick (no pick made
    // since), so an older POST the server accepts later repaints to that pick
    // at once instead of waiting for the follow-up read.
    rolledBack: false,
    phase: undefined,
    mockPick: undefined,
    dom: null,
    body: null,
  };

  const model = () => compCardModel(S.payload, {
    active: isActive(),
    loading: S.fetchState !== "error",
    error: S.fetchState === "error",
  });

  // Repaint from async work (a fetch landed, a pick applied) without waiting
  // for the next state tick; a no-op until the card has been mounted.
  function repaint() {
    if (!S.dom) return;
    const m = model();
    if (m.visible) _paint(S.dom, m, handlers);
  }

  async function load() {
    if (!fetchFn) return;
    if (S.inflight) {
      S.refetch = true;
      return;
    }
    S.inflight = true;
    S.lastAt = now();
    if (S.fetchState === "idle") S.fetchState = "loading";
    const picksAtStart = S.picks;
    const cleanAtStart = S.posting === 0;
    try {
      const r = await fetchFn(isMock() ? COMPBOOK_MOCK_URL : COMPBOOK_URL, {
        headers: { Accept: "application/json" },
        cache: "no-store",
      });
      if (!r || !r.ok) { releaseBody(r); throw new Error("http"); }  // RM-2174
      const body = await r.json();
      if (!_usable(body)) throw new Error("shape");
      const stalePick = !cleanAtStart || S.picks !== picksAtStart;
      if (isMock() && S.mockPick !== undefined) S.payload = _withPick(body, S.mockPick);
      else if (stalePick && S.payload && S.payload.book) {
        S.payload = _withPick(body, S.payload.book.selected_comp_id);
      } else {
        // a clean read (no pick since it started, none still being stored)
        S.payload = body;
        S.stored = body.book && body.book.selected_comp_id != null ? body.book.selected_comp_id : null;
      }
      S.fetchState = "ok";
      S.retryAt = 0;
    } catch (_e) {
      // the raw error stays out of the UI; the last good book (if any) stays up
      S.fetchState = "error";
      S.retryAt = now() + ERROR_RETRY_MS;
    } finally {
      S.inflight = false;
    }
    repaint();
    if (S.idle && rerender && S.lastState !== undefined && model().visible) {
      try {
        rerender(S.lastState);
      } catch (_e) {
        // a failed re-run waits for the next state tick
      }
    }
    if (S.refetch) {
      S.refetch = false;
      await load();
    }
  }

  async function pick(compId) {
    const prev = S.payload && S.payload.book ? S.payload.book.selected_comp_id : null;
    S.payload = _withPick(S.payload, compId);
    S.rolledBack = false;
    repaint();
    if (isMock() || !fetchFn) {
      S.mockPick = compId;
      return;
    }
    S.picks += 1;
    const mine = S.picks;
    S.posting += 1;
    try {
      const r = await fetchFn(COMPBOOK_SELECT_URL, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ comp_id: compId }),
      });
      releaseBody(r); if (!r || !r.ok) throw new Error("select");  // RM-2174: reply never read
      S.stored = compId;
      // S144-U-865: the card shows a rollback and no pick was made since: it
      // follows the pick the server now holds
      if (S.rolledBack) {
        S.payload = _withPick(S.payload, compId);
        repaint();
      }
    } catch (_e) {
      // S144-U-864: a newer pick owns the card; only the newest pick rolls back
      if (S.picks === mine) {
        const back = S.stored !== undefined ? S.stored : prev;
        S.payload = _withPick(S.payload, back === undefined ? null : back);
        S.rolledBack = true;
        repaint();
      }
    } finally {
      S.posting -= 1;
    }
    await load(); // R4 (d): the book (and its version) after a pick
  }

  const handlers = { pick: (id) => { void pick(id); } };

  function schedule(state) {
    const t = now();
    const phase = _phaseOf(state);
    const phaseChanged = S.phase !== undefined && phase !== S.phase;
    S.phase = phase;
    let due = S.lastAt === null || phaseChanged;
    if (!due) {
      due = S.fetchState === "error" ? t >= S.retryAt : t - S.lastAt >= COMPBOOK_REFRESH_MS;
    }
    if (due) void load();
  }

  function render(bodyEl, _overlayModel, state) {
    S.lastState = state;
    schedule(state);
    const m = model();
    S.idle = !m.visible;
    if (!m.visible) return false;
    const doc = _doc(deps) || bodyEl.ownerDocument;
    if (!S.dom || S.body !== bodyEl) {
      _ensureStyle(doc);
      S.dom = _build(doc, bodyEl, handlers);
      _watchFit(S.dom);
      S.body = bodyEl;
    }
    _paint(S.dom, m, handlers);
    return true;
  }

  // The overlay flipped PASSIVE <-> ACTIVE between state ticks: paint now rather
  // than on the next tick, and re-run the pass when the panel's visibility moved.
  function notifyActive() {
    if (!S.dom) return;
    const m = model();
    if (m.visible) _paint(S.dom, m, handlers);
    if (m.visible === S.idle && rerender && S.lastState !== undefined) {
      try {
        rerender(S.lastState);
      } catch (_e) {
        // the next state tick re-runs it
      }
    }
  }

  return { render, load, pick, notifyActive, _state: S };
}

/**
 * Registers the card into the reserved planner slot of the TFT overlay.
 * Called once from main.js. Returns false when the host refused the spec.
 */
export function registerTftCompsPanel() {
  const ctl = createCompsController({ rerender: renderTftOverlay });
  // rc-shell lights ACTIVE with the "rc-shell-active" class on <html>
  // (overlay_layout.js _isActiveMode); watch it so the picker appears on the flip.
  try {
    if (typeof MutationObserver === "function" && typeof document !== "undefined" && document.documentElement) {
      new MutationObserver(() => ctl.notifyActive()).observe(document.documentElement, {
        attributes: true, attributeFilter: ["class"],
      });
    }
  } catch (_e) {
    // a locked-down document keeps the per-tick path
  }
  return registerTftOverlayPanel({
    id: TFT_PLANNER_SLOT.id,
    mountId: TFT_PLANNER_SLOT.mountId,
    label: "Comp Book",
    x: TFT_PLANNER_SLOT.x,
    y: TFT_PLANNER_SLOT.y,
    w: TFT_PLANNER_SLOT.w,
    hotkey: "active",
    render(bodyEl, model, state) {
      // Nothing to show: throw the documented hide signal (renderTftOverlay
      // keeps a throwing extra panel hidden and still paints the built-ins).
      if (!ctl.render(bodyEl, model, state)) throw new Error(IDLE_MESSAGE);
    },
  });
}

export const _internals = { STYLE_ID, IDLE_MESSAGE, LIST_MAX, BRIEF_MAX };
