// web/js/panels/tft_comps.js
//
// s182 S5: the dashboard Comp Book card - the larger twin of the overlay card
// (web/js/lib/overlay_tft_comps.js). One static reference list of comps to
// build in TFT: label, source badge, sample, carry + three items, early / mid /
// late boards, trait targets, plus the operator's own selection.
//
// RULES THIS FILE HOLDS (docs: s182 rulings R1, R2, R4, R9, R12):
//   - STATIC. The list, each comp's fixed content and the operator's selection
//     are the only things drawn. No board fit, no owned-unit highlight, no
//     contest count, no re-order or filtering by game state (R1, B4). The one
//     fit line ("Nearest to <label>") exists in the post-game phase only and
//     is never drawn while a game is live.
//   - Source labels are fixed (R2): PINNED / OWN-HISTORY / CLUSTER / UNTESTED.
//     A comp with no sample reads UNTESTED and never shows a number.
//   - Selection is the player's own act: POST /api/tft/engine/compbook/select.
//   - Own schedule (R4): fetch on first mount, on a phase change, every 60 s
//     while mounted, and right after a select. /api/state is not touched.
//   - Focus survival: every row is built once (keyed by comp_id) and its text
//     is updated in place when it differs, so a repaint with an unchanged book
//     leaves every node - including the focused button - untouched.
//   - Keyboard (s189 S3): the rows are one roving tab stop; ArrowUp / Down,
//     Home and End move between rows. A refresh that drops the focused comp
//     hands focus to the row taking its place, never to the page body.
//   - Errors never reach the panel raw: a friendly line is drawn, the raw
//     error goes to the console only.
//
// s182 C4c: a comp resting on trait data that is not the set's own game data
// (Riot patch notes, inference over the operator's own matches) carries an
// INFERRED tag beside its sample line and a "Trait data:" foot line naming
// the source. A carry item picked from component data (never seen on a
// board) reads "<name>*" and the items note says so - text, never colour
// alone.
//
// The payload shape is the S3 route response (see the s182 rulings, 3.3).
// The view model reads no `engine` field and no UI text spells the engine.

import { releaseBody } from "../lib/helpers.js";

export const COMPBOOK_URL = "/api/tft/engine/compbook";
export const COMPBOOK_MOCK_URL = "/data/ui_mock/tft_compbook.json";
export const COMPBOOK_SELECT_URL = "/api/tft/engine/compbook/select";
export const COMPBOOK_REFRESH_MS = 60000;
const FETCH_TIMEOUT_MS = 8000;

export const SOURCE_LABELS = Object.freeze({
  operator: "PINNED",
  own: "OWN-HISTORY",
  lobby: "CLUSTER",
  solver: "UNTESTED",
});
// S144-U-846: the sources folded into a comp (the engine's `merged` list) in
// words for the comp's foot ("Also found in: your own games"), never the
// badge codes: a code there is a filter-chip name and read as "this comp
// shows under that filter", which it does not (a row filters on its own
// source only). "past lobbies" is the overlay twin's own gloss of CLUSTER.
const MERGED_WORDS = Object.freeze({
  operator: "your pinned comps",
  own: "your own games",
  lobby: "past lobbies",
  solver: "untested set-data comps",
});
// Display order of the badges / filter chips (precedence, R2).
const LABEL_ORDER = Object.freeze(["PINNED", "OWN-HISTORY", "CLUSTER", "UNTESTED"]);
// S144-U-847: what each badge / filter-chip code means, in words, for their
// hover titles (the app tooltip shows a `title`). The badge and chip text
// stay the codes; nothing else on the card said what CLUSTER or UNTESTED
// meant. Badge: "From past lobbies"; chip: "Show only comps from past
// lobbies", or "No comps from past lobbies" when it has none.
const SOURCE_GLOSS = Object.freeze({
  PINNED: "pinned by you",
  "OWN-HISTORY": "from your own games",
  CLUSTER: "from past lobbies",
  UNTESTED: "from set data, not played yet",
});
const ALL_CHIP_TITLE = "Show every comp";

function _sourceTitle(label) {
  const g = Object.hasOwn(SOURCE_GLOSS, label) ? SOURCE_GLOSS[label] : "";
  return g ? g.charAt(0).toUpperCase() + g.slice(1) : "";
}

function _chipTitle(label, count) {
  return (count > 0 ? "Show only comps " : "No comps ") + SOURCE_GLOSS[label];
}
const ITEMS_NOTE = Object.freeze({
  unit: "most seen on this carry",
  trait: "seen on units sharing its trait",
  global: "most seen on any unit",
  operator: "set by you",
  computed: "* computed from component data, not seen yet",
  none: "no item data yet",
});
const NO_ITEMS_TEXT = "No item data yet";
export const INFERRED_TEXT = "INFERRED";
export const COMPUTED_MARK = "*";
// S144-U-889: what each starred item's "*" means, for a screen reader. The
// star is an aria-hidden span; this word rides a clipped .tcb-sr span right
// after the item, so the tree reads "Gargoyle Stoneplate computed" (the
// overlay twin's COMPUTED_ITEM_WORD, S144-U-888).
export const COMPUTED_ITEM_WORD = "computed";
const BASIS_TEXT = Object.freeze({
  "riot-patch-notes": "Riot patch notes",
  "inferred-own-matches": "inferred from your matches",
});
const STAGES = Object.freeze([["early", "Early"], ["mid", "Mid"], ["late", "Late"]]);
const DASH = "-";
// s189 S3: keyboard row navigation (roving tabindex over the rows).
const ROW_KEYS = "ArrowUp ArrowDown Home End";
const LIST_HINT = "Use the arrow keys, Home and End to move between comps";

// ------------------------------------------------------------ pure model

function _isObj(v) {
  return v !== null && typeof v === "object" && !Array.isArray(v);
}

function _str(v) {
  if (typeof v === "string" && v.trim() !== "") return v.trim();
  if (typeof v === "number" && Number.isFinite(v)) return String(v);
  return "";
}

function _num(v) {
  return typeof v === "number" && Number.isFinite(v) ? v : null;
}

// "DA_19_Ahri" / "TFT18_Item_X" -> "19_Ahri" / "Item_X" when a payload lacks a
// display name. Never invents one; an empty id reads "-".
function _cleanApi(api) {
  const s = _str(api);
  if (!s) return DASH;
  return s.replace(/^(DA_|TFT\d*_)/, "") || DASH;
}

function _unitName(comp, api) {
  const units = _isObj(comp.units) ? comp.units : {};
  const row = _isObj(units[api]) ? units[api] : null;
  return (row && _str(row.name)) || _cleanApi(api);
}

function _stageNames(comp, stage) {
  const boards = _isObj(comp.boards) ? comp.boards : {};
  const list = Array.isArray(boards[stage]) ? boards[stage] : [];
  const names = list.map((a) => _unitName(comp, a));
  return names.length ? names : [DASH];
}

function _labelFor(comp) {
  const origin = _str(comp.source_label);
  if (LABEL_ORDER.includes(origin)) return origin;
  return SOURCE_LABELS[_str(comp.origin)] || DASH;
}

function _sampleText(sample) {
  if (!_isObj(sample)) return { text: "UNTESTED", note: "" };
  const games = _num(sample.games);
  if (games === null) return { text: "UNTESTED", note: "" };
  const avg = _num(sample.avg_placement);
  const top4 = _num(sample.top4_rate);
  // S144-U-834: games, place and rate in words. "6g avg 3.2 - top4 83%" put
  // a "g" for GAMES one line above the carry's "(4g)" for GOLD, and a missing
  // rate painted a bare "-" segment. A missing average or rate adds nothing.
  let text = games + (games === 1 ? " game" : " games");
  if (avg !== null) text += ", average place " + avg.toFixed(1);
  return {
    text,
    top4: top4 === null ? "" : "top 4 rate " + Math.round(top4 * 100) + "%",
    // Risk 9: the MIN_GAMES floor is shown plainly, never hidden.
    note: sample.insufficient ? "insufficient sample" : "",
  };
}

// S144-U-889: items keeps the eye's "<name>*" text; item_names holds the bare
// names and item_calc which slot is computed, so the row paints the star as
// its own aria-hidden span and says "computed" in words.
function _carryItems(carry) {
  const c = _isObj(carry) ? carry : {};
  const ids = Array.isArray(c.items) ? c.items : [];
  const names = Array.isArray(c.item_names) ? c.item_names : [];
  const srcs = Array.isArray(c.item_sources) ? c.item_sources : [];
  const allComputed = srcs.length === 0 && _str(c.items_source) === "computed";
  const items = [];
  const bare = [];
  const calc = [];
  for (let i = 0; i < 3; i += 1) {
    const n = _str(names[i]);
    let text = DASH;
    if (n) text = n;
    else if (ids[i]) text = _cleanApi(ids[i]);
    const isCalc = text !== DASH && (srcs[i] === "computed" || allComputed);
    items.push(isCalc ? text + COMPUTED_MARK : text);
    bare.push(text);
    calc.push(isCalc);
  }
  return { items, item_names: bare, item_calc: calc };
}

function _basisText(comp) {
  const basis = (Array.isArray(comp.data_basis) ? comp.data_basis : [])
    .map((b) => BASIS_TEXT[_str(b)] || "")
    .filter(Boolean);
  return basis.length ? "Trait data: " + basis.join(", ") : "";
}

function _rowModel(comp, selectedId) {
  const carry = _isObj(comp.carry) ? comp.carry : {};
  const cost = _num(carry.cost);
  const carryName = _str(carry.name) || (carry.unit_api ? _cleanApi(carry.unit_api) : "");
  const sample = _sampleText(comp.sample);
  const traits = (Array.isArray(comp.trait_targets) ? comp.trait_targets : [])
    .filter(_isObj)
    .map((t) => (_str(t.trait) || DASH) + " " + (_num(t.count) === null ? DASH : t.count));
  const three = (Array.isArray(comp.three_star) ? comp.three_star : [])
    .map((a) => _unitName(comp, a));
  const merged = (Array.isArray(comp.merged) ? comp.merged : [])
    .map((o) => (typeof o === "string" && Object.hasOwn(MERGED_WORDS, o) ? MERGED_WORDS[o] : ""))
    .filter(Boolean);
  const id = _str(comp.comp_id);
  const carried = _carryItems(carry);
  const carryParts = [carryName || DASH];
  if (carryName && cost !== null) carryParts.push("(" + cost + "-cost)");
  return {
    comp_id: id,
    label: _str(comp.label) || DASH,
    source_label: _labelFor(comp),
    source_title: _sourceTitle(_labelFor(comp)),
    sample_text: sample.text,
    top4_text: sample.top4 || "",
    sample_note: sample.note,
    // S144-U-834: the shop cost as TFT names it ("4-cost", the overlay twin's
    // word), never "(4g)", which read as the sample line's "g" for games.
    carry_text: carryParts.join(" "),
    carry_parts: carryParts,
    items: carried.items,
    item_names: carried.item_names,
    item_calc: carried.item_calc,
    items_note: ITEMS_NOTE[_str(carry.items_source)] || "",
    stages: {
      early: _stageNames(comp, "early"),
      mid: _stageNames(comp, "mid"),
      late: _stageNames(comp, "late"),
    },
    traits,
    three_star: three,
    inferred: comp.inferred === true,
    basis_text: comp.inferred === true ? _basisText(comp) : "",
    merged_text: merged.length ? "Also found in: " + merged.join(", ") : "",
    notes: _str(comp.notes),
    is_selected: id !== "" && id === selectedId,
  };
}

// S144-U-844: the head meta. The count in a word that agrees with it ("1
// comp", as the overlay twin's "Comp Book - 1 comp"), then the set as the
// game and the Post Game Review name it ("Set 19"), joined by " - ". An empty
// book of a known set reads "Set 18" alone, never the no-data dash plus the
// separator ("- - set 18"); "-" only when neither is known.
function _metaText(count, setId) {
  const parts = [];
  if (count > 0) parts.push(count + (count === 1 ? " comp" : " comps"));
  if (setId !== null) parts.push("Set " + setId);
  return parts.length ? parts.join(" - ") : DASH;
}

function _statusText(payload) {
  if (!_isObj(payload)) return "Comp Book unavailable - will retry";
  const status = _str(payload.status);
  if (status === "warming") return "Comp Book loading";
  if (status === "set_not_ingested") {
    // S144-U-844: name the set once, as the game does ("Set 19 data
    // missing"), never "Set data missing for this set (set 19)"; with no
    // live set served, the overlay twin's words.
    const live = _num(payload.live_set);
    return live === null ? "Set data missing for this set" : "Set " + live + " data missing";
  }
  if (status === "empty") return "No comps yet";
  return "";
}

/**
 * The pure view model of the card.
 * @param {object|null} payload GET /api/tft/engine/compbook response (null = fetch failed)
 * @param {string} phase state.tft_context.phase: "lobby" | "match" | "post" | other
 */
export function compBookViewModel(payload, phase) {
  const p = _isObj(payload) ? payload : null;
  const book = p && _isObj(p.book) ? p.book : null;
  // R6: another set's comps never ride under a missing-data banner.
  const usable = book !== null && _str(p.status) !== "set_not_ingested";
  const comps = usable && Array.isArray(book.comps) ? book.comps.filter(_isObj) : [];
  const selectedId = usable ? (_str(book.selected_comp_id) || null) : null;
  const unordered = comps.map((c) => _rowModel(c, selectedId));
  // s182 C5 S5: the picked comp leads the list so it is the first thing read and
  // reaching it never scrolls the lobby off screen; the rest keep book order.
  const selRow = unordered.find((r) => r.is_selected);
  const rows = selRow ? [selRow, ...unordered.filter((r) => r !== selRow)] : unordered;
  let statusText = _statusText(p);
  if (!statusText && rows.length === 0) statusText = "No comps yet";
  if (rows.length > 0) statusText = "";

  // Post-game only (R1/R11): the nearest comp of the newest finished match.
  const fit = p && _isObj(p.last_match_fit) ? p.last_match_fit : null;
  const showFit = phase === "post" && fit !== null && rows.length > 0;
  let fitText = "";
  if (showFit) {
    const hit = rows.find((r) => r.comp_id === _str(fit.comp_id));
    const score = _num(fit.score);
    fitText = "Nearest to " + (hit ? hit.label : DASH)
      + " (fit " + (score === null ? DASH : score.toFixed(2)) + ")";
  }

  const counts = {};
  for (const r of rows) counts[r.source_label] = (counts[r.source_label] || 0) + 1;
  const origins = LABEL_ORDER.map((label) => {
    const count = counts[label] || 0;
    return { label, count, title: _chipTitle(label, count) };
  });

  const setId = p ? _num(p.set_id) : null;
  return {
    status_text: statusText,
    meta_text: _metaText(rows.length, setId),
    show_fit: showFit,
    fit_text: fitText,
    selected_comp_id: selectedId,
    set_id: setId,
    version: usable ? _str(book.version) : "",
    // Source filter chips: lobby / post only (R1: nothing to re-slice live).
    show_filters: phase !== "match" && rows.length > 0,
    rows,
    filters: { origins, all_title: ALL_CHIP_TITLE },
  };
}

// ------------------------------------------------------------ DOM helpers

function _doc(opts) {
  return (opts && opts.doc) || (typeof document !== "undefined" ? document : null);
}

function _el(doc, tag, cls, text) {
  const e = doc.createElement(tag);
  if (cls) e.className = cls;
  if (text !== undefined) e.textContent = text;
  return e;
}

function _setText(el, text) {
  if (el.textContent !== text) el.textContent = text;
}

// S144-U-839: a line of parts paints one .tcb-seg span per part, joined by
// plain spaces, so the text reads exactly as the joined string while the line
// breaks only between parts: "... - insufficient sample" never loses "sample"
// to the next line. `end` (" -", ",", " +" or "") closes every part but the
// last. S144-U-1020: names too, so "Vanguard 2" and "Lux (Coven)" stay whole.
// Rebuilt only when the text changes, like _setText.
function _setSegments(el, bits, end) {
  const text = bits.join(end + " ");
  if (el.textContent === text) return;
  const doc = el.ownerDocument;
  el.textContent = "";
  bits.forEach((bit, i) => {
    if (i) el.appendChild(doc.createTextNode(" "));
    el.appendChild(_el(doc, "span", "tcb-seg", i < bits.length - 1 ? bit + end : bit));
  });
}

function _setHidden(el, hidden) {
  if (Boolean(el.hidden) !== hidden) el.hidden = hidden;
}

function _setAttr(el, name, value) {
  if (el.getAttribute(name) !== value) el.setAttribute(name, value);
}

// A badge with no known source has nothing to explain: no title, and no
// copy the app tooltip stashed in data-tt on an earlier hover.
function _clearTitle(el) {
  for (const name of ["title", "data-tt"]) {
    if (el.getAttribute(name) !== null) el.removeAttribute(name);
  }
}

function _dropAttr(el, name) {
  if (el.getAttribute(name) !== null) el.removeAttribute(name);
}

// S144-U-848: one id per row's source words, unique in the document (a row is
// built once per comp and painted in place; the counter never repeats).
let _srcSeq = 0;

// ------------------------------------------------------------ row skeleton

function _buildRow(doc, comp_id) {
  const li = _el(doc, "li", "tcb-row");
  li.dataset.compId = comp_id;
  const top = _el(doc, "div", "tcb-top");
  const badge = _el(doc, "span", "tcb-badge");
  // S144-U-848: the badge's words for a screen reader, right after the code
  // and drawn nowhere (out of flow, so the header grid is unchanged). The
  // badge title is mouse-only and the app tooltip deletes it on the first
  // hover; this span is also the description of the row's two buttons, the
  // only keyboard stops, so focus says "From past lobbies" too.
  const srcSr = _el(doc, "span", "tcb-src-sr");
  _srcSeq += 1;
  srcSr.setAttribute("id", "tcb-src-" + _srcSeq);
  const label = _el(doc, "span", "tcb-label");
  const sub = _el(doc, "div", "tcb-sub");
  const inf = _el(doc, "span", "tcb-inf", INFERRED_TEXT);
  inf.hidden = true;
  const sample = _el(doc, "span", "tcb-sample");
  sub.append(inf, sample);
  // s182 C5 S5: a per-row expand control collapses every comp to its header
  // (badge + label + carry snippet + sample) so a full book is a short scroll;
  // the picked comp and any the player opens show the full detail.
  const toggle = _el(doc, "button", "tcb-toggle");
  toggle.type = "button";
  toggle.dataset.toggleId = comp_id;
  toggle.setAttribute("aria-expanded", "false");
  const pick = _el(doc, "button", "tcb-pick");
  pick.type = "button";
  pick.dataset.compId = comp_id;
  // s189 S3: roving tabindex - _applyRoving puts one row's pair in the tab
  // order; the arrows, Home and End move between rows.
  for (const b of [toggle, pick]) {
    b.setAttribute("tabindex", "-1");
    b.setAttribute("aria-keyshortcuts", ROW_KEYS);
  }
  top.append(badge, srcSr, label, sub, toggle, pick);

  // the carry snippet rides the header so a collapsed row still names the carry
  const snip = _el(doc, "div", "tcb-snip");

  const detail = _el(doc, "div", "tcb-detail");
  const carryLine = _el(doc, "div", "tcb-carry");
  const carryLab = _el(doc, "span", "tcb-k", "Carry");
  const carryVal = _el(doc, "span", "tcb-v");
  const itemsLab = _el(doc, "span", "tcb-k", "Items");
  const itemsVal = _el(doc, "span", "tcb-v");
  // S144-U-889: the star was part of each item's text, so a screen reader
  // read "Gargoyle Stoneplate*" (the symbol name, or nothing). Each item is a
  // name span plus an aria-hidden star span - the eye's text is unchanged -
  // and a clipped words span after the item says " computed". Built once per
  // row and painted in place; mark and words are empty and hidden on an
  // observed item, so its text reads as before.
  // S144-U-1020: the item, its words and its comma are one .tcb-seg, so the
  // line breaks only between items. S144-U-1021: .tcb-items holds the three
  // slots, hidden as one when the carry has no item at all.
  const itemSlots = [];
  const itemsList = _el(doc, "span", "tcb-items");
  itemsVal.appendChild(itemsList);
  for (let i = 0; i < 3; i += 1) {
    if (i) itemsList.appendChild(doc.createTextNode(" "));
    const seg = _el(doc, "span", "tcb-seg");
    itemsList.appendChild(seg);
    const it = _el(doc, "span", "tcb-item");
    const name = _el(doc, "span", "tcb-item-name", DASH);
    const mark = _el(doc, "span", "tcb-item-mark", "");
    mark.setAttribute("aria-hidden", "true");
    mark.hidden = true;
    it.append(name, mark);
    const words = _el(doc, "span", "tcb-sr tcb-item-words", "");
    words.hidden = true;
    seg.append(it, words);
    if (i < 2) seg.appendChild(doc.createTextNode(","));
    itemSlots.push({ name, mark, words });
  }
  // the items note, " (<note>)": its leading star (the key) is aria-hidden too
  const itemsNote = _el(doc, "span", "tcb-items-note");
  itemsNote.hidden = true;
  const noteMark = _el(doc, "span", "tcb-items-note-mark", "");
  noteMark.setAttribute("aria-hidden", "true");
  noteMark.hidden = true;
  const noteText = _el(doc, "span", "tcb-items-note-text", "");
  const noteOpen = _el(doc, "span", "tcb-items-note-open", "");
  itemsNote.append(noteOpen, noteMark, noteText);
  itemsVal.appendChild(itemsNote);
  carryLine.append(carryLab, carryVal, itemsLab, itemsVal);

  const stages = _el(doc, "dl", "tcb-stages");
  const stageVals = {};
  for (const [key, title] of STAGES) {
    const dt = _el(doc, "dt", "tcb-k", title);
    const dd = _el(doc, "dd", "tcb-v");
    stages.append(dt, dd);
    stageVals[key] = dd;
  }
  const traitsLine = _el(doc, "div", "tcb-traits");
  const traitsLab = _el(doc, "span", "tcb-k", "Traits");
  const traitsVal = _el(doc, "span", "tcb-v");
  traitsLine.append(traitsLab, traitsVal);

  const foot = _el(doc, "div", "tcb-foot");
  detail.append(carryLine, stages, traitsLine, foot);
  li.append(top, snip, detail);
  return {
    li, badge, srcSr, label, inf, sample, toggle, pick, snip, detail,
    carryVal, itemsList, itemSlots, itemsNote, noteOpen, noteMark, noteText,
    stageVals, traitsVal, foot,
  };
}

function _paintRow(parts, r, filter, open) {
  const { li } = parts;
  _setText(parts.badge, r.source_label);
  _setAttr(parts.badge, "data-src", r.source_label);
  if (r.source_title) _setAttr(parts.badge, "title", r.source_title);
  else _clearTitle(parts.badge);
  _setText(parts.srcSr, r.source_title);
  _setHidden(parts.srcSr, !r.source_title);
  // S144-U-850: the same words are the buttons' app tooltip (data-tt, never a
  // native title: no second browser popup, no change to the accessible name),
  // so a keyboard focus on Details or Select paints "From past lobbies"
  // through the focus path of web/js/main.js initTooltips (S144-U-849). The
  // badge is not their ancestor, so before this a focus painted nothing.
  for (const b of [parts.pick, parts.toggle]) {
    if (r.source_title) {
      _setAttr(b, "aria-describedby", parts.srcSr.getAttribute("id"));
      _setAttr(b, "data-tt", r.source_title);
    } else {
      _dropAttr(b, "aria-describedby");
      _dropAttr(b, "data-tt");
    }
  }
  _setSegments(parts.label, r.label.split(" + "), " +");
  _setHidden(parts.inf, !r.inferred);
  _setAttr(parts.inf, "title", r.basis_text || "inferred trait data");
  const sampleBits = [r.sample_text];
  if (r.top4_text) sampleBits.push(r.top4_text);
  if (r.sample_note) sampleBits.push(r.sample_note);
  _setSegments(parts.sample, sampleBits, " -");
  _setAttr(parts.sample, "data-untested", r.sample_text === "UNTESTED" ? "1" : "0");
  _setText(parts.pick, r.is_selected ? "Selected" : "Select");
  _setAttr(parts.pick, "aria-pressed", r.is_selected ? "true" : "false");
  _setAttr(parts.pick, "aria-label",
    (r.is_selected ? "Selected comp: " : "Select comp: ") + r.label);
  _setAttr(li, "data-selected", r.is_selected ? "1" : "0");
  // the carry snippet is the one detail a collapsed row keeps on screen
  _setSegments(parts.snip, r.carry_text === DASH ? [DASH] : ["Carry:", ...r.carry_parts], "");
  _setSegments(parts.carryVal, r.carry_parts, "");
  for (let i = 0; i < parts.itemSlots.length; i += 1) {
    const slot = parts.itemSlots[i];
    const calc = r.item_calc[i] === true;
    _setText(slot.name, r.item_names[i]);
    // empty as well as hidden, so an observed item's text stays "<name>"
    _setText(slot.mark, calc ? COMPUTED_MARK : "");
    _setHidden(slot.mark, !calc);
    _setText(slot.words, calc ? " " + COMPUTED_ITEM_WORD : "");
    _setHidden(slot.words, !calc);
  }
  // the note reads " (<note>)"; a leading "*" key is its own aria-hidden span
  // S144-U-1021: no item at all reads "No item data yet", not "-, -, -".
  const none = r.item_names.every((n) => n === DASH);
  _setHidden(parts.itemsList, none);
  const note = none ? NO_ITEMS_TEXT : r.items_note;
  const keyed = note.startsWith(COMPUTED_MARK);
  // every part is empty as well as hidden when there is no note, so the
  // value's text is the items alone, as before
  _setText(parts.noteOpen, note && !none ? " (" : "");
  _setText(parts.noteMark, keyed ? COMPUTED_MARK : "");
  _setHidden(parts.noteMark, !keyed);
  _setText(parts.noteText, note
    ? (keyed ? note.slice(COMPUTED_MARK.length) : note) + (none ? "" : ")") : "");
  _setHidden(parts.itemsNote, !note);
  for (const [key] of STAGES) _setSegments(parts.stageVals[key], r.stages[key], ",");
  _setSegments(parts.traitsVal, r.traits.length ? r.traits : [DASH], ",");
  const foot = [];
  if (r.three_star.length) foot.push("3-star targets: " + r.three_star.join(", "));
  if (r.merged_text) foot.push(r.merged_text);
  if (r.basis_text) foot.push(r.basis_text);
  if (r.notes) foot.push(r.notes);
  _setText(parts.foot, foot.join(" - "));
  _setHidden(parts.foot, foot.length === 0);
  // open: the selected row, or one the player expanded. Collapsed -> detail out
  // of flow, header + carry snippet only.
  _setHidden(parts.detail, !open);
  _setHidden(parts.snip, open);
  _setAttr(parts.toggle, "aria-expanded", open ? "true" : "false");
  _setText(parts.toggle, open ? "Hide" : "Details");
  _setAttr(parts.toggle, "aria-label",
    (open ? "Hide details for " : "Show details for ") + r.label);
  _setAttr(li, "data-open", open ? "1" : "0");
  _setHidden(li, filter !== "ALL" && r.source_label !== filter);
}

// ------------------------------------------------------------ controller

const _CTLS = new WeakMap();

function _isMockPage(doc) {
  return Boolean(doc && doc.body && doc.body.dataset && doc.body.dataset.uiMock === "1");
}

function _token() {
  try {
    return (typeof localStorage !== "undefined" && localStorage.getItem("rc_dash_token")) || "";
  } catch (_e) {
    return "";
  }
}

function _buildShell(doc) {
  const sec = _el(doc, "section", "tft-compbook");
  sec.setAttribute("aria-label", "Comp Book");
  const head = _el(doc, "div", "tcb-head");
  const title = _el(doc, "h3", "tcb-title", "COMP BOOK");
  const meta = _el(doc, "span", "tcb-meta", DASH);
  const clear = _el(doc, "button", "tcb-clear", "Clear selection");
  clear.type = "button";
  head.append(title, meta, clear);

  const status = _el(doc, "p", "tcb-status");
  status.setAttribute("role", "status");
  const fit = _el(doc, "p", "tcb-fit");
  fit.hidden = true;
  const chips = _el(doc, "div", "tcb-chips");
  chips.setAttribute("role", "group");
  chips.setAttribute("aria-label", "Filter by source");
  chips.hidden = true;
  const empty = _el(doc, "p", "tcb-empty");
  const list = _el(doc, "ul", "tcb-list");
  list.setAttribute("aria-label", "Comp Book list");
  list.setAttribute("aria-description", LIST_HINT);
  sec.append(head, status, fit, chips, empty, list);
  return { sec, meta, clear, status, fit, chips, empty, list };
}

function _chipFor(ctl, label) {
  const { doc } = ctl;
  let chip = ctl.chips.get(label);
  if (!chip) {
    chip = _el(doc, "button", "tcb-chip");
    chip.type = "button";
    chip.dataset.filter = label;
    chip.addEventListener("click", () => {
      // A source with no comps stays focusable but does nothing.
      if (chip.getAttribute("aria-disabled") === "true") return;
      ctl.filter = label;
      _render(ctl);
    });
    ctl.chips.set(label, chip);
    ctl.shell.chips.appendChild(chip);
  }
  return chip;
}

// s189 S3: the row ids in list order, skipping rows a source filter hides.
function _visibleIds(ctl) {
  return ctl.shell.list.children
    ? [...ctl.shell.list.children]
      .filter((li) => !li.hidden && li.dataset && ctl.rows.has(li.dataset.compId))
      .map((li) => li.dataset.compId)
    : [];
}

// The row control (pick or toggle) a node is, or null. The li carries a
// compId too, but it is never focusable, so only buttons answer here.
function _rowControl(ctl, node) {
  if (!node || !node.dataset) return null;
  const tid = node.dataset.toggleId;
  if (tid && ctl.rows.has(tid) && ctl.rows.get(tid).toggle === node) return { id: tid, kind: "toggle" };
  const cid = node.dataset.compId;
  if (cid && ctl.rows.has(cid) && ctl.rows.get(cid).pick === node) return { id: cid, kind: "pick" };
  return null;
}

// Roving tabindex: exactly one visible row's toggle + pick are tabbable. A
// focused row control wins; else the last row moved to; else the first.
function _applyRoving(ctl) {
  const ids = _visibleIds(ctl);
  const here = _rowControl(ctl, ctl.doc.activeElement);
  if (here && ids.includes(here.id)) ctl.activeId = here.id;
  if (!ids.includes(ctl.activeId)) ctl.activeId = ids.length ? ids[0] : null;
  for (const [id, parts] of ctl.rows) {
    const v = id === ctl.activeId ? "0" : "-1";
    _setAttr(parts.pick, "tabindex", v);
    _setAttr(parts.toggle, "tabindex", v);
  }
}

function _onListKey(ctl, ev) {
  const key = ev && ev.key;
  if (key !== "ArrowDown" && key !== "ArrowUp" && key !== "Home" && key !== "End") return;
  const here = _rowControl(ctl, ev.target);
  if (!here) return;
  const ids = _visibleIds(ctl);
  const i = ids.indexOf(here.id);
  if (i < 0) return;
  ev.preventDefault(); // the arrows never scroll the page from a row
  let j = i;
  if (key === "ArrowDown") j = Math.min(ids.length - 1, i + 1);
  else if (key === "ArrowUp") j = Math.max(0, i - 1);
  else if (key === "Home") j = 0;
  else j = ids.length - 1;
  if (j === i) return;
  ctl.activeId = ids[j];
  const target = ctl.rows.get(ids[j])[here.kind];
  // focus first: _applyRoving lets the focused control name the roving row
  if (target && typeof target.focus === "function") target.focus();
  _applyRoving(ctl);
}

function _focusKey(ctl) {
  const a = ctl.doc.activeElement;
  if (!a || !ctl.shell.sec.contains || !ctl.shell.sec.contains(a)) return null;
  if (a === ctl.shell.clear) return { clear: true };
  const here = _rowControl(ctl, a);
  // the visible index lets a dropped row hand focus to the one taking its place
  if (here) return { row: here, index: _visibleIds(ctl).indexOf(here.id) };
  if (a.dataset && a.dataset.filter) return { filter: a.dataset.filter };
  return null;
}

function _hiddenWithin(ctl, node) {
  for (let n = node; n && n !== ctl.shell.sec; n = n.parentNode) if (n.hidden) return true;
  return false;
}

function _restoreFocus(ctl, key) {
  if (!key) return;
  const a = ctl.doc.activeElement;
  if (a && ctl.shell.sec.contains(a)) return; // focus survived
  let target = null;
  if (key.clear) target = ctl.shell.clear;
  else if (key.row) {
    const ids = _visibleIds(ctl);
    let id = ids.includes(key.row.id) ? key.row.id : null;
    // the focused comp left the book (or the view): its neighbour takes focus
    if (id === null && ids.length) id = ids[Math.max(0, Math.min(key.index, ids.length - 1))];
    if (id !== null) {
      target = ctl.rows.get(id)[key.row.kind];
      ctl.activeId = id;
    }
  } else if (key.filter) target = ctl.chips.get(key.filter);
  // a control that is now hidden cannot hold focus: fall back to the roving row
  if (!target || _hiddenWithin(ctl, target)) {
    const row = ctl.activeId !== null && ctl.rows.get(ctl.activeId);
    target = row && !_hiddenWithin(ctl, row.pick) ? row.pick : ctl.shell.clear;
  }
  if (target && typeof target.focus === "function") target.focus();
}

function _render(ctl) {
  const vm = compBookViewModel(ctl.payload, ctl.phase);
  // A transient notice (failed select, failed refresh over a good list).
  let msg = "";
  if (ctl.pickFailed) msg = PICK_FAILED;
  else if (ctl.stale && vm.rows.length > 0) msg = STALE_NOTICE;
  // prune open ids that left the book, so the set cannot grow without bound
  const present = new Set(vm.rows.map((r) => r.comp_id));
  for (const id of [...ctl.open]) if (!present.has(id)) ctl.open.delete(id);
  // S144-U-861: the pick opens its row unless the player hid it (ctl.shut).
  // A hide lasts only while that comp is the pick: picked again later, it
  // opens again.
  const picked = vm.rows.find((r) => r.is_selected);
  ctl.pickedId = picked ? picked.comp_id : null;
  for (const id of [...ctl.shut]) if (id !== ctl.pickedId) ctl.shut.delete(id);
  const openOf = (r) => (r.is_selected
    ? !ctl.shut.has(r.comp_id) : ctl.open.has(r.comp_id));
  const sig = JSON.stringify([vm, ctl.filter, msg, ctl.busy,
    vm.rows.filter(openOf).map((r) => r.comp_id)]);
  if (sig === ctl.sig) return; // unchanged: touch nothing
  ctl.sig = sig;
  const focus = _focusKey(ctl);
  const sh = ctl.shell;

  const count = vm.rows.length;
  _setText(sh.meta, vm.meta_text);
  const selectedRow = vm.rows.find((r) => r.is_selected);
  _setAttr(sh.clear, "aria-disabled", selectedRow ? "false" : "true");
  _setAttr(sh.clear, "data-active", selectedRow ? "1" : "0");

  // With no rows the status text lives in the reserved list region instead.
  // s189 S3: the status slot keeps its one-line box while hidden (css), so a
  // notice landing never pushes the list; a notice too long for the line is
  // cut with an ellipsis and read whole from the title.
  const status = msg || (count === 0 ? "" : vm.status_text);
  _setText(sh.status, status);
  _setHidden(sh.status, status === "");
  _setAttr(sh.status, "title", status);
  _setAttr(sh.sec, "aria-busy", ctl.busy ? "true" : "false");
  _setHidden(sh.fit, !vm.show_fit);
  _setText(sh.fit, vm.fit_text);

  // Filter chips: built once, counts and pressed state updated in place.
  _setHidden(sh.chips, !vm.show_filters);
  if (!vm.show_filters) ctl.filter = "ALL";
  const all = _chipFor(ctl, "ALL");
  _setText(all, "All " + count);
  _setAttr(all, "aria-pressed", ctl.filter === "ALL" ? "true" : "false");
  _setAttr(all, "title", vm.filters.all_title);
  for (const o of vm.filters.origins) {
    const chip = _chipFor(ctl, o.label);
    _setText(chip, o.label + " " + o.count);
    _setAttr(chip, "aria-pressed", ctl.filter === o.label ? "true" : "false");
    _setAttr(chip, "aria-disabled", o.count === 0 ? "true" : "false");
    _setAttr(chip, "title", o.title);
  }

  // Rows: keyed by comp_id, built once, painted in place.
  const want = new Set(vm.rows.map((r) => r.comp_id));
  for (const [id, parts] of ctl.rows) {
    if (!want.has(id)) {
      if (parts.li.parentNode === sh.list) sh.list.removeChild(parts.li);
      ctl.rows.delete(id);
    }
  }
  vm.rows.forEach((r, i) => {
    let parts = ctl.rows.get(r.comp_id);
    if (!parts) {
      parts = _buildRow(ctl.doc, r.comp_id);
      parts.pick.addEventListener("click", () => ctl.onPick(r.comp_id));
      parts.toggle.addEventListener("click", () => ctl.onToggle(r.comp_id));
      ctl.rows.set(r.comp_id, parts);
    }
    _paintRow(parts, r, ctl.filter, openOf(r));
    if (sh.list.children[i] !== parts.li) {
      sh.list.insertBefore(parts.li, sh.list.children[i] || null);
    }
  });
  _setAttr(sh.sec, "data-phase", ctl.phase);
  _setAttr(sh.sec, "data-state", count ? "ready" : "empty");

  // Placeholder inside the reserved list region (no reflow on absence).
  const visible = vm.rows.filter((r) => ctl.filter === "ALL" || r.source_label === ctl.filter);
  let emptyText = "";
  if (count === 0) emptyText = vm.status_text || "No comps yet";
  else if (visible.length === 0) emptyText = "No comps from this source";
  _setText(sh.empty, emptyText);
  _setHidden(sh.empty, emptyText === "");
  _restoreFocus(ctl, focus);
  _applyRoving(ctl);
}

function _fetchJson(ctl, url, init) {
  const f = ctl.fetchImpl;
  const ac = typeof AbortController === "function" ? new AbortController() : null;
  const timer = ac ? setTimeout(() => ac.abort(), FETCH_TIMEOUT_MS) : null;
  const opts = Object.assign({ cache: "no-store" }, init || {});
  if (ac) opts.signal = ac.signal;
  return Promise.resolve()
    .then(() => f(url, opts))
    .then((r) => {
      if (!r || !r.ok) throw (releaseBody(r), new Error("HTTP " + (r ? r.status : "none")));
      return r.json();
    })
    .finally(() => { if (timer !== null) clearTimeout(timer); });
}

// S144-U-862: ctl.wrote counts the picks the server has stored. A book read
// that went on the wire before the latest one landed may answer with the book
// from before it, so a caller that needs the book after the pick waits for
// that read to settle and reads again; it never joins it. (The early reply
// still paints: it is no older than what is on screen, and the card stays
// busy until the fresh read lands.)
function _refresh(ctl) {
  if (ctl.destroyed) return Promise.resolve();
  if (ctl.inflight) {
    if (ctl.inflight.gen === ctl.wrote) return ctl.inflight;
    return ctl.inflight.then(() => _refresh(ctl));
  }
  const url = ctl.mock ? COMPBOOK_MOCK_URL : COMPBOOK_URL;
  const req = _fetchJson(ctl, url)
    .then((data) => {
      if (ctl.destroyed) return;
      if (!_isObj(data)) throw new Error("bad payload");
      ctl.payload = data;
      if (ctl.mockSelected !== undefined && _isObj(data.book)) {
        data.book.selected_comp_id = ctl.mockSelected;
      }
      ctl.stale = false;
      if (ctl.onPayload) ctl.onPayload(data);
    })
    .catch((e) => {
      // Raw error to the console only; the panel draws a friendly line.
      console.warn("tft comp book fetch failed:", e);
      if (ctl.destroyed) return;
      ctl.stale = true;
      // Keep the last good list on screen; with none, show the unavailable line.
      if (!(_isObj(ctl.payload) && _isObj(ctl.payload.book))) ctl.payload = null;
    })
    .finally(() => {
      ctl.inflight = null;
      if (!ctl.destroyed) _render(ctl);
    });
  req.gen = ctl.wrote;
  ctl.inflight = req;
  return req;
}

const PICK_FAILED = "Could not save the selection";
const STALE_NOTICE = "Comp Book update failed - showing the last list";

function _pick(ctl, compId) {
  const p = ctl.payload;
  const book = p && _isObj(p.book) ? p.book : null;
  if (!book || ctl.busy) return Promise.resolve();
  const current = _str(book.selected_comp_id) || null;
  const next = compId === null || compId === current ? null : compId;
  ctl.busy = true;
  ctl.pickFailed = false;
  _render(ctl);
  let done;
  if (ctl.mock) {
    // The mock server has no POST: apply the choice locally so the audit can
    // drive the card.
    ctl.mockSelected = next;
    book.selected_comp_id = next;
    done = Promise.resolve();
  } else {
    const headers = { "Content-Type": "application/json" };
    const tok = _token();
    if (tok) headers["X-RC-Token"] = tok;
    const body = { comp_id: next };
    if (_num(p.set_id) !== null) body.set = p.set_id;
    done = _fetchJson(ctl, COMPBOOK_SELECT_URL, {
      method: "POST", headers, body: JSON.stringify(body),
    }).then(() => {
      ctl.wrote += 1; // any book read already on the wire predates this pick
      return _refresh(ctl);
    });
  }
  return done
    .catch((e) => {
      console.warn("tft comp book select failed:", e);
      ctl.pickFailed = true;
    })
    .finally(() => {
      ctl.busy = false;
      _render(ctl);
    });
}

/**
 * Mount (or update) the Comp Book card inside `containerEl`. Idempotent: the
 * `section.tft-compbook` is created once; later calls only re-read the phase
 * (a phase change refetches) and repaint when something changed.
 * @param {HTMLElement} containerEl
 * @param {{tft_context?: {phase?: string}}} state  phase = state.tft_context.phase
 * @param {object} [opts] test seams: doc, fetchImpl, timers, mock; and
 *   onPayload(payload), called with each route answer the card draws
 */
export function mountTftCompBook(containerEl, state, opts) {
  if (!containerEl) return null;
  const doc = _doc(opts);
  if (!doc) return null;
  const ctxObj = _isObj(state) && _isObj(state.tft_context) ? state.tft_context : {};
  const phase = _str(ctxObj.phase) || "match";
  let ctl = _CTLS.get(containerEl);
  if (!ctl || ctl.destroyed) {
    const shell = _buildShell(doc);
    // Arrow wrappers, not bare references: a browser's window.setInterval
    // throws "Illegal invocation" when called as a method of another object.
    const timers = (opts && opts.timers) || {
      setInterval: (fn, ms) => setInterval(fn, ms),
      clearInterval: (id) => clearInterval(id),
    };
    ctl = {
      el: containerEl, doc, shell, phase, payload: { status: "warming" }, filter: "ALL",
      pickFailed: false, stale: false, busy: false, sig: "", inflight: null, destroyed: false,
      rows: new Map(), chips: new Map(), open: new Set(), shut: new Set(), pickedId: null, wrote: 0,
      timers, timer: null, activeId: null,
      mock: opts && opts.mock !== undefined ? Boolean(opts.mock) : _isMockPage(doc),
      fetchImpl: (opts && opts.fetchImpl) || ((u, i) => fetch(u, i)),
      onPick: null, onToggle: null, onPayload: (opts && opts.onPayload) || null,
    };
    ctl.onPick = (id) => { _pick(ctl, id); };
    // S144-U-861: "Hide" on the picked row hides it. It used to add the
    // row to the hand-expanded set, so the row stayed open (the pick keeps
    // it open) and then stayed open after the pick moved on or was cleared.
    ctl.onToggle = (id) => {
      const picked = id === ctl.pickedId;
      const isOpen = picked ? !ctl.shut.has(id) : ctl.open.has(id);
      if (isOpen) {
        ctl.open.delete(id);
        if (picked) ctl.shut.add(id);
      } else if (picked) ctl.shut.delete(id);
      else ctl.open.add(id);
      _render(ctl);
    };
    shell.list.addEventListener("keydown", (ev) => _onListKey(ctl, ev));
    // a click or Tab into a row makes it the roving row
    shell.list.addEventListener("focusin", () => _applyRoving(ctl));
    shell.clear.addEventListener("click", () => {
      if (shell.clear.getAttribute("aria-disabled") === "true") return;
      _pick(ctl, null);
    });
    containerEl.appendChild(shell.sec);
    _CTLS.set(containerEl, ctl);
    _render(ctl);
    _refresh(ctl);
    ctl.timer = ctl.timers.setInterval(() => {
      if (ctl.destroyed) return;
      if (ctl.doc.hidden) return;
      _refresh(ctl);
    }, COMPBOOK_REFRESH_MS);
  } else if (ctl.phase !== phase) {
    ctl.phase = phase;
    _render(ctl);
    _refresh(ctl);
  }
  _setHidden(containerEl, false);
  return ctl;
}

/** Stop the schedule and hide the card (the host leaves the TFT view). */
export function unmountTftCompBook(containerEl) {
  if (!containerEl) return;
  const ctl = _CTLS.get(containerEl);
  if (ctl) {
    ctl.destroyed = true;
    if (ctl.timer !== null) ctl.timers.clearInterval(ctl.timer);
    if (ctl.shell.sec.parentNode === containerEl) containerEl.removeChild(ctl.shell.sec);
    _CTLS.delete(containerEl);
  }
  if (!containerEl.hidden) containerEl.hidden = true;
}
