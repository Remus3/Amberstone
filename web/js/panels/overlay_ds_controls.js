// In-overlay DS fight-model controls (HZ-D1 Phase 4,
// docs/ELECTRON_OVERLAY.md). Overlay-only sibling of the champ-select
// ds_knobs.js panel: mid-match the operator overrides enemy armor /
// enemy MR / gold cap / fight length and the DS build ranking re-ranks
// for that chosen fight model - the re-ranked rows list IS the "build
// reorder" surface. Mounts in #am-pane-ovds (web/index.html, inside
// .am-grid after the BUILD pane); the pane defaults to display:none on
// every surface (overlay_ds_controls.css) and only the
// body[data-shell="overlay"] chain in overlay.css section 4b shows it.
//
// Shares fetchDsKnobs / getCachedDsKnobs with ds_knobs.js - pure
// keyed-cache helpers over GET /api/ds-knobs (item 219C backend; the
// FOUR knobs map 1:1 onto existing rank_items args, zero backend
// change). The champ-select render fn is deliberately NOT imported: it
// carries that panel's singleton wiring (its module wired flag) which
// this surface must never poke.
//
// Inputs differ from champ-select: the live envelope carries a DISPLAY
// champion name (p.champion, e.g. "Tahm Kench"), not a numeric LCU id,
// so canonicalization goes display name -> DDragon slug ("TahmKench")
// against the CHAMPS.byId slug set with the same lowercase + strip
// normalization active_match.js uses for _SPK_NAME_TO_KEY, then through the
// shared alias map for a name that is not its slug ("Wukong"). Mode is the
// lowercase rc mode string (ctx.mode), not a queue id.
//
// Discipline: pure ESM, ASCII only, GPU-light (no canvas, no
// animation), sig-dedup gate on the rows paint so the 1Hz state tick
// does not thrash the DOM, knob re-fetches debounced. Mirrors the
// ds_knobs.js patterns.

import {
  fetchDsKnobs, getCachedDsKnobs, knobRowParts, knobRowsSig, markKnobRowsList,
  dsKnobsFailed, knobRowsState, KNOB_EMPTY_LINES,
} from './ds_knobs.js';
import { CHAMPS, _resolveChampId, _resolveItemId } from '../lib/items_index.js';
import {
  readOverlaySettings, writeOverlaySettings, hydrateOverlaySettings, sendOverlayAction,
  writeBenchmarkRankTier, writeRoleOverride, PGR_RANK_KEY,
} from '../lib/overlay_settings.js';
import { clearItemOverrides } from '../lib/item_overrides.js';

const _OVDS_DEBOUNCE_MS = 350;
const _OVDS_ROW_CAP = 5;

// Overlay item 8: the DS Settings strip is the new home for the stats-panel
// rank-tier benchmark selector + the relocated compare-role override (both were
// previously the in-panel .sp-role select / a PGR-only control). The rank list
// mirrors core.rank_tier_bench.VALID_TIERS + the index.html rank <select>; the
// role list mirrors the stats panel's _ROLES. "" is the off / auto option.
const _OVDS_RANK_TIERS = [
  ["", "- off -"], ["iron", "Iron"], ["bronze", "Bronze"], ["silver", "Silver"],
  ["gold", "Gold"], ["platinum", "Platinum"], ["emerald", "Emerald"],
  ["diamond", "Diamond"], ["master", "Master"], ["grandmaster", "Grandmaster"],
  ["challenger", "Challenger"],
];
const _OVDS_ROLES = [
  ["", "- auto -"], ["top", "Top"], ["jungle", "Jungle"], ["mid", "Mid"],
  ["bot", "Bot"], ["support", "Support"],
];

function _ovdsOptions(pairs, selected) {
  return pairs.map(
    ([v, lab]) =>
      '<option value="' + v + '"' + (v === selected ? " selected" : "") + ">" + lab + "</option>"
  ).join("");
}

// Lowercase rc mode string -> DS engine mode. Unknown modes fall back
// to SR (the engine's default resist curve) rather than hiding the pane.
// S144-U-681: brawl -> SR. RC's brawl mode_key is URF / ARURF / ONEFORALL /
// GAMEMODEX / NEXUSBLITZ on SR items, scored as SR by
// coaches/brawl_coach.py _ds_engine_mode; the engine reads BRAWL as DDragon
// map 35 (Riot's own Brawl, which RC does not coach).
const _OVDS_MODE_MAP = {
  sr: "SR", classic: "SR", aram: "ARAM",
  arena: "ARENA", cherry: "ARENA", brawl: "SR",
};

// Per-champion operator knob overrides (null = auto / no-cap /
// no-reweight). Module-scope so a state tick never wipes a knob the
// operator just set mid-game.
const _OVDS_KNOBS = Object.create(null);  // champ -> {armor, mr, budget, fight_length}

// Memoized norm(slug) -> slug map over CHAMPS.byId values, keyed on
// CHAMPS.version so a patch-bump index reload rebuilds it.
const _OVDS_SLUGS = { ready: false, version: "", map: Object.create(null) };

let _ovdsSig = null;            // last painted knobs+rows signature
let _ovdsDebounceTimer = null;
// Latest envelope, so the debounced knob repaint re-renders with fresh
// level/items instead of the ones captured when the strip was wired.
const _OVDS_LAST = { p: null, ctx: null };
// S144-U-438: the one repaint this pane hands the shared fetchDsKnobs. It
// used to hand in a closure over the envelope of the tick that STARTED the
// request, so an answer for an older build repainted the pane (and reset
// _OVDS_LAST) with that build; one stable function also lets fetchDsKnobs
// keep a single entry for this pane however many ticks ask while it is open.
function _ovdsRepaint() {
  renderOverlayDsControls(_OVDS_LAST.p || {}, _OVDS_LAST.ctx || {});
}

function _modeForCtx(mode) {
  return _OVDS_MODE_MAP[String(mode || "").toLowerCase()] || "SR";
}

function _norm(s) {
  return String(s).toLowerCase().replace(/[^a-z0-9]/g, "");
}

function _canonicalChamp(displayName) {
  if (!displayName) return "";
  if (!CHAMPS.byId || !Object.keys(CHAMPS.byId).length) return "";
  if (!_OVDS_SLUGS.ready || _OVDS_SLUGS.version !== CHAMPS.version) {
    _OVDS_SLUGS.map = Object.create(null);
    for (const slug of Object.values(CHAMPS.byId)) {
      if (slug) _OVDS_SLUGS.map[_norm(slug)] = slug;
    }
    _OVDS_SLUGS.version = CHAMPS.version;
    _OVDS_SLUGS.ready = true;
  }
  // S144-T-2989: "Wukong", "Nunu & Willump" and "Renata Glasc" are not their
  // slugs (MonkeyKing, Nunu, Renata), so those players got no fight model.
  // Not memoized: the alias map may land after the champion index.
  return _OVDS_SLUGS.map[_norm(displayName)]
    || _resolveChampId(displayName) || "";
}

function _clampLevel(raw) {
  const n = parseInt(raw, 10) || 1;
  return Math.min(18, Math.max(1, n));
}

function _knobsFor(champ) {
  if (!_OVDS_KNOBS[champ]) {
    _OVDS_KNOBS[champ] = { armor: null, mr: null, budget: null, fight_length: null };
  }
  return _OVDS_KNOBS[champ];
}

function _numOrNull(raw) {
  if (raw === null || raw === undefined) return null;
  const s = String(raw).trim();
  if (!s) return null;
  const n = Number(s);
  return Number.isFinite(n) ? n : null;
}

// S144-U-739: the opacity slider speaks its value with its unit ("95%"),
// not a bare number. A native number field ignores aria-valuetext in
// Chromium (measured: it reads its own edit text), so the number fields
// carry their unit in their name instead ("Auto-passive (seconds)").
function _speakOpacity(el) {
  if (el && el.value !== "") el.setAttribute("aria-valuetext", `${el.value}%`);
}

// Signature over knobs + rows: knob edits and re-ranks repaint, an
// unchanged payload on the next state tick does not.
function _signature(payload, knobs, failed) {
  const k = knobs || {};
  const head = [k.armor, k.mr, k.budget, k.fight_length]
    .map((v) => (v === null || v === undefined ? "" : v)).join("/");
  // S144-U-437: the shared ds_knobs.js rows state, so a failed route and
  // each terminal reason repaint their own line.
  const state = knobRowsState(payload, failed);
  if (state !== "rows") return head + "#_" + state;
  // S144-U-414: rows keyed on what they paint and speak (shared with the
  // dashboard card), not on item_id plus the rounded gain alone.
  return head + "#" + knobRowsSig(payload.rows);
}

// HTML-escape free-form strings (item names) before innerHTML. Mirrors the
// local _esc pattern in ds_matchup.js / ds_knobs.js.
function _esc(s) {
  return String(s == null ? "" : s)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

// The live coach payload carries item NAMES ("Mortal Reminder") while
// /api/ds-knobs accepts item IDS only (a name in the csv 503s the
// route - probed live 2026-06-10). Numeric strings pass through; names
// bridge via the shared items_index resolver; unresolved entries drop
// (a missing build slot only widens the candidate pool, never errors).
function _itemIds(raw) {
  const out = [];
  for (const entry of (Array.isArray(raw) ? raw : [])) {
    const s = String(entry || "").trim();
    if (!s) continue;
    if (/^\d+$/.test(s)) { out.push(s); continue; }
    const id = _resolveItemId(s);
    if (id) out.push(String(id));
  }
  return out;
}

function _rowsHtml(payload) {
  const rows = Array.isArray(payload.rows) ? payload.rows : [];
  if (!rows.length) {
    return `<div class="ovds-empty">no items rank under this fight model</div>`;
  }
  // S144-U-413: the shared ds_knobs.js formatter - no "+0" / "0g" for an
  // absent value, no "+-4", no bare id or "[object Object]" for a nameless
  // row; the painted delta and gold are aria-hidden and one visually hidden
  // run speaks them in words after the item name.
  return rows.slice(0, _OVDS_ROW_CAP).map((r) => {
    const k = knobRowParts(r);
    return (
      `<div class="ovds-row" role="listitem">`
      + `<span class="ovds-item" title="${_esc(k.name)}">${_esc(k.name)}</span>`
      + `<span class="ovds-delta${k.deltaNa ? " is-na" : ""}" aria-hidden="true">${k.delta}</span>`
      + `<span class="ovds-gold" aria-hidden="true">${k.gold}</span>`
      + `<span class="ovds-sr">${_esc(k.said)}</span>`
      + `</div>`
    );
  }).join("");
}

// S144-T-2989: the "auto 80" placeholder of one resist field, or null when
// there is no auto value to show: the knob is overridden (the route then
// answers with the override itself) or the resolved value is not a number.
// Only a finite number is ever written.
function _autoText(override, resolved) {
  if (override !== null) return null;
  if (typeof resolved !== "number" && typeof resolved !== "string") return null;
  const n = _numOrNull(resolved);
  return n === null ? null : `auto ${n}`;
}

function _stripHtml(knobs) {
  // Override shown as the value; _refreshPlaceholders then fills the resolved
  // auto value in, so an untouched field reads "auto 80".
  const av = knobs.armor === null ? "" : knobs.armor;
  const mv = knobs.mr === null ? "" : knobs.mr;
  const bv = knobs.budget === null ? "" : knobs.budget;
  const fv = knobs.fight_length === null ? "" : knobs.fight_length;
  return (
    // S144-U-739: one group, so its four fields read as the fight model's;
    // each field named in its own words (its painted caption is
    // upper-cased by CSS, which Chromium speaks letter-case and all) and
    // "(s)" spelled out.
    `<div class="ovds-strip" role="group" aria-label="Fight model">`
    + `<label class="ovds-knob"><span>Enemy armor</span>`
    + `<input type="number" id="ovds-armor" min="0" max="500" step="5"`
    + ` value="${av}" placeholder="auto" aria-label="Enemy armor"></label>`
    + `<label class="ovds-knob"><span>Enemy MR</span>`
    + `<input type="number" id="ovds-mr" min="0" max="500" step="5"`
    + ` value="${mv}" placeholder="auto" aria-label="Enemy MR"></label>`
    + `<label class="ovds-knob"><span>Gold cap</span>`
    + `<input type="number" id="ovds-budget" min="0" max="20000" step="250"`
    + ` value="${bv}" placeholder="none" aria-label="Gold cap"></label>`
    + `<label class="ovds-knob"><span>Fight len (s)</span>`
    + `<input type="number" id="ovds-flen" min="0" max="120" step="0.5"`
    + ` value="${fv}" placeholder="auto" aria-label="Fight len (seconds)"></label>`
    + `</div>`
    + `<div class="ovds-rows" id="ovds-rows"></div>`
  );
}

function _refreshPlaceholders(body, resolved, knobs) {
  const a = body.querySelector("#ovds-armor");
  const m = body.querySelector("#ovds-mr");
  const armor = _autoText(knobs.armor, resolved.target_armor);
  const mr = _autoText(knobs.mr, resolved.target_mr);
  if (a && armor !== null && a.placeholder !== armor) a.placeholder = armor;
  if (m && mr !== null && m.placeholder !== mr) m.placeholder = mr;
}

function _wireInputs(body, champ) {
  const onChange = () => {
    const knobs = _knobsFor(champ);
    const a = body.querySelector("#ovds-armor");
    const m = body.querySelector("#ovds-mr");
    const b = body.querySelector("#ovds-budget");
    const f = body.querySelector("#ovds-flen");
    knobs.armor = a ? _numOrNull(a.value) : null;
    knobs.mr = m ? _numOrNull(m.value) : null;
    knobs.budget = b ? _numOrNull(b.value) : null;
    knobs.fight_length = f ? _numOrNull(f.value) : null;
    if (_ovdsDebounceTimer) clearTimeout(_ovdsDebounceTimer);
    _ovdsDebounceTimer = setTimeout(() => {
      // Force a fresh rows paint after a knob change; re-render off the
      // LATEST envelope so the fetch carries current level/items, not
      // the ones captured when the strip was wired.
      _ovdsSig = null;
      renderOverlayDsControls(_OVDS_LAST.p || {}, _OVDS_LAST.ctx || {});
    }, _OVDS_DEBOUNCE_MS);
  };
  ["ovds-armor", "ovds-mr", "ovds-budget", "ovds-flen"].forEach((id) => {
    const el = body.querySelector("#" + id);
    if (el) el.addEventListener("input", onChange);
  });
}

// --- OVL1: overlay settings strip (pulse toggle + ACTIVE auto-revert sec) -----
// Mounted once at the top of the pane, independent of a resolved champion, so
// the operator can set them out of a fight model. Persisted via the shared
// helper (localStorage mirror + rc-shell IPC when inside the Electron shell).
function _settingsHtml() {
  return (
    // S144-U-739: the strip is one group named by its caption.
    `<div class="ovset" id="ovset" role="group" aria-labelledby="ovset-cap">`
    + `<div class="ovset-cap" id="ovset-cap">OVERLAY</div>`
    // Overlay item 8: stats-panel benchmark controls. The rank-tier selector
    // drives the in-game "You vs rank average" panel (mirrors the shared
    // rc-pgr-rank-tier key); the compare-role override is the relocated
    // in-panel .sp-role select. Both persist via the shared settings helper.
    + `<label class="ovset-row ovset-sel"><span>Benchmark rank</span>`
    + `<select id="ovset-rank-tier" aria-label="Benchmark rank tier">`
    + _ovdsOptions(_OVDS_RANK_TIERS, "") + `</select></label>`
    + `<label class="ovset-row ovset-sel"><span>Compare role</span>`
    + `<select id="ovset-role" aria-label="Stats compare role">`
    + _ovdsOptions(_OVDS_ROLES, "") + `</select></label>`
    // RC2 3.4: keep the full dashboard window available in-game + pin it on top,
    // both toggleable WITHOUT a hotkey (writes mirror to the rc-shell over IPC).
    + `<label class="ovset-row ovset-toggle">`
    + `<input type="checkbox" id="ovset-keep">`
    + `<span>Keep dashboard</span></label>`
    + `<label class="ovset-row ovset-toggle">`
    + `<input type="checkbox" id="ovset-pin">`
    + `<span>Pin on top</span></label>`
    // RC2 4.3: on a single monitor, arrange the overlay + kept dashboard as
    // SEPARATED side-by-side windows so the dashboard is not under the HUD.
    + `<label class="ovset-row ovset-toggle">`
    + `<input type="checkbox" id="ovset-separate">`
    + `<span>Separate windows</span></label>`
    + `<label class="ovset-row ovset-toggle">`
    + `<input type="checkbox" id="ovset-pulse">`
    + `<span>Change pulse</span></label>`
    // RC2 4.2: click-through ZONES (hover an overlay control to interact without
    // the ACTIVE hotkey) + opacity (the HUD recedes into the game). Both
    // hotkey-free, mirror to the rc-shell over IPC.
    + `<label class="ovset-row ovset-toggle">`
    + `<input type="checkbox" id="ovset-zones">`
    + `<span>Hover to interact</span></label>`
    + `<label class="ovset-row ovset-range"><span>Opacity</span>`
    // S144-U-739: named for what it sets (the launcher menu beside it has
    // per-panel opacity sliders), keeping the visible "Opacity".
    + `<input type="range" id="ovset-opacity" min="30" max="100" step="5"`
    + ` aria-label="Overlay opacity"></label>`
    + `<label class="ovset-row ovset-num"><span>Auto-passive (s)</span>`
    + `<input type="number" id="ovset-revert" min="3" max="120" step="1" inputmode="numeric"`
    + ` aria-label="Auto-passive (seconds)"></label>`
    // RC2 4.4: no-hotkey control of the overlay's last keyboard-only actions -
    // pick the panel set (was Alt+Shift+C cycle) + interact now (was Alt+Shift+A
    // passive<->active). Both fire one-way overlay ACTIONS at the rc-shell.
    + `<div class="ovset-row ovset-seg" id="ovset-panelset" role="group" aria-label="Panel set">`
    + `<button type="button" class="ovset-seg-btn" data-panelset="coach" aria-pressed="false">Coach</button>`
    + `<button type="button" class="ovset-seg-btn" data-panelset="build" aria-pressed="false">Build</button>`
    + `<button type="button" class="ovset-seg-btn" data-panelset="threat" aria-pressed="false">Threat</button>`
    + `</div>`
    + `<button type="button" class="ovset-row ovset-act" id="ovset-interact">Interact now</button>`
    // RC2 4.5: overlay + dashboard coexistence. Two on-screen buttons, both
    // one-way overlay ACTIONS (no persisted setting): Re-arrange re-separates
    // the overlay + kept dashboard on demand; Show dashboard raises the kept
    // dashboard forward beside the HUD. Neither hides the overlay, so there is
    // no stranding (unlike the Alt+Shift+O clear-both hotkey).
    + `<div class="ovset-row ovset-actpair">`
    + `<button type="button" class="ovset-act" id="ovset-rearrange">Re-arrange</button>`
    + `<button type="button" class="ovset-act" id="ovset-raise">Show dashboard</button>`
    + `</div>`
    // D3: clears the per-match item-override store (shift/defer/keep/silence) that
    // the D2 right-click radial writes + emits one action-log line at the shell.
    + `<button type="button" class="ovset-row ovset-act" id="ovset-reset-items">Reset item status</button>`
    + `</div>`
  );
}

// RC2 4.4: read the overlay's current panel set (the page was loaded at
// ?overlay=1&panelset=NAME; web/js/main.js stamps it on the body). Empty when on
// the default full subset (none of the 3 single sets) - then no segment is lit.
function _currentPanelset() {
  try {
    const ds = document.body && document.body.dataset ? document.body.dataset.panelset : "";
    if (ds) return ds;
    return new URLSearchParams(location.search).get("panelset") || "";
  } catch (_e) {
    return "";
  }
}

// Light the active panel-set segment (visual + aria-pressed) so the selector
// reflects the live overlay state without a shell round-trip.
function _markActivePanelset(body, active) {
  const seg = body.querySelector("#ovset-panelset");
  if (!seg) return;
  seg.querySelectorAll("[data-panelset]").forEach((b) => {
    const on = b.getAttribute("data-panelset") === active;
    b.classList.toggle("is-active", on);
    b.setAttribute("aria-pressed", on ? "true" : "false");
  });
}

function _applySettingsToDom(body, s) {
  const keep = body.querySelector("#ovset-keep");
  const pin = body.querySelector("#ovset-pin");
  const separate = body.querySelector("#ovset-separate");
  const pulse = body.querySelector("#ovset-pulse");
  const zones = body.querySelector("#ovset-zones");
  const opacity = body.querySelector("#ovset-opacity");
  const rev = body.querySelector("#ovset-revert");
  // keepCompanion / companionAlwaysOnTop default ON, so an absent field reads as
  // checked (the dashboard-persist fix is the default state).
  if (keep) keep.checked = s.keepCompanion !== false;
  if (pin) pin.checked = s.companionAlwaysOnTop !== false;
  // RC2 4.3: separateWindows default ON (absent -> checked).
  if (separate) separate.checked = s.separateWindows !== false;
  if (pulse) pulse.checked = !!s.pulseNotify;
  // RC2 4.2: zones default ON (absent -> checked); opacity is a 30-100 percent
  // slider over the 0.3-1.0 setting. Do not clobber the slider while dragging.
  if (zones) zones.checked = s.clickThroughZones !== false;
  if (opacity && document.activeElement !== opacity) {
    const pct = Math.round((s.overlayOpacity == null ? 1 : s.overlayOpacity) * 100);
    opacity.value = String(pct);
  }
  // Do not clobber the seconds field while the operator is typing in it.
  if (rev && document.activeElement !== rev) rev.value = String(s.activeRevertSec);
  _speakOpacity(opacity);
  // Overlay item 8: reflect the shared rank-tier + role override (do not
  // clobber a select the operator has focused / is opening).
  const rank = body.querySelector("#ovset-rank-tier");
  const role = body.querySelector("#ovset-role");
  if (rank && document.activeElement !== rank) rank.value = s.benchmarkRankTier || "";
  if (role && document.activeElement !== role) role.value = s.roleOverride || "";
}

function _wireSettings(body) {
  const keep = body.querySelector("#ovset-keep");
  const pin = body.querySelector("#ovset-pin");
  const pulse = body.querySelector("#ovset-pulse");
  const rev = body.querySelector("#ovset-revert");
  if (keep) {
    keep.addEventListener("change", () => {
      writeOverlaySettings({ keepCompanion: !!keep.checked });
    });
  }
  if (pin) {
    pin.addEventListener("change", () => {
      writeOverlaySettings({ companionAlwaysOnTop: !!pin.checked });
    });
  }
  const separate = body.querySelector("#ovset-separate");
  if (separate) {
    separate.addEventListener("change", () => {
      writeOverlaySettings({ separateWindows: !!separate.checked });
    });
  }
  if (pulse) {
    pulse.addEventListener("change", () => {
      writeOverlaySettings({ pulseNotify: !!pulse.checked });
    });
  }
  const zones = body.querySelector("#ovset-zones");
  if (zones) {
    zones.addEventListener("change", () => {
      writeOverlaySettings({ clickThroughZones: !!zones.checked });
    });
  }
  // Overlay item 8: rank-tier benchmark selector (mirrors rc-pgr-rank-tier both
  // ways + fires the same-origin repaint event) + the relocated compare-role
  // override. Both persist via the shared helper (localStorage + rc-shell IPC).
  const rank = body.querySelector("#ovset-rank-tier");
  if (rank) {
    rank.addEventListener("change", () => {
      writeBenchmarkRankTier(rank.value || "");
    });
  }
  const role = body.querySelector("#ovset-role");
  if (role) {
    role.addEventListener("change", () => {
      writeRoleOverride(role.value || "");
    });
  }
  const opacity = body.querySelector("#ovset-opacity");
  if (opacity) {
    // input (live drag) writes the 0.3-1.0 setting from the 30-100 slider.
    opacity.addEventListener("input", () => {
      const pct = Number(opacity.value);
      if (Number.isFinite(pct)) writeOverlaySettings({ overlayOpacity: pct / 100 });
      _speakOpacity(opacity);
    });
  }
  if (rev) {
    rev.addEventListener("change", () => {
      const next = writeOverlaySettings({ activeRevertSec: rev.value });
      rev.value = String(next.activeRevertSec); // reflect the [3,120] clamp
    });
  }
  // RC2 4.4: panel-set selector (delegated click) + interact-now button. Both
  // fire one-way overlay ACTIONS; the shell validates + reloads the overlay /
  // flips click-through. A plain browser (no rcShell bridge) is a silent no-op.
  const seg = body.querySelector("#ovset-panelset");
  if (seg) {
    seg.addEventListener("click", (e) => {
      const btn = e.target && e.target.closest ? e.target.closest("[data-panelset]") : null;
      if (!btn) return;
      const ps = btn.getAttribute("data-panelset");
      sendOverlayAction({ action: "set-panel", panelSet: ps });
      _markActivePanelset(body, ps); // optimistic; the reload re-stamps it.
    });
  }
  const interact = body.querySelector("#ovset-interact");
  if (interact) {
    interact.addEventListener("click", () => {
      sendOverlayAction({ action: "set-active" });
    });
  }
  // RC2 4.5: coexistence actions - re-separate the windows / raise the kept
  // dashboard. One-way overlay ACTIONS; a plain browser (no rcShell) is a no-op.
  const rearrange = body.querySelector("#ovset-rearrange");
  if (rearrange) {
    rearrange.addEventListener("click", () => {
      sendOverlayAction({ action: "rearrange" });
    });
  }
  const raise = body.querySelector("#ovset-raise");
  if (raise) {
    raise.addEventListener("click", () => {
      sendOverlayAction({ action: "raise-companion" });
    });
  }
  // D3: clear the per-match item-override store (the D2 radial's shift/defer/
  // keep/silence pins) + emit one action-log line. Mirrors the #ovset-interact
  // one-way action; a plain browser (no rcShell bridge) is a silent no-op.
  const resetItems = body.querySelector("#ovset-reset-items");
  if (resetItems) {
    resetItems.addEventListener("click", () => {
      clearItemOverrides();
      sendOverlayAction({ action: "reset-item-status" });
    });
  }
}

// S144-T-2989: the rank tier is shared with the Post Game Review page and the
// desktop Settings row, which run in another window of the origin. The stats
// panel follows their pick through the native storage event; this select kept
// the old tier. Bound once per page; it reads the pane on screen at the time.
let _ovdsStorageBound = false;
function _bindSharedRank() {
  if (_ovdsStorageBound || typeof window === "undefined"
      || typeof window.addEventListener !== "function") return;
  _ovdsStorageBound = true;
  window.addEventListener("storage", (e) => {
    // A null key is localStorage.clear().
    if (!e || (e.key !== null && e.key !== PGR_RANK_KEY)) return;
    const body = document.getElementById("ovds-body");
    if (body) _applySettingsToDom(body, readOverlaySettings());
  });
}

// Build the pane scaffold once: the settings strip + an empty knob-strip wrap.
// data-ovds-init guards the 1Hz tick from re-mounting (stacking settings
// handlers + wiping the knob strip).
function _ensureScaffold(body) {
  if (body.getAttribute("data-ovds-init") === "1") return;
  body.innerHTML = _settingsHtml() + `<div id="ovds-knobwrap"></div>`;
  body.setAttribute("data-ovds-init", "1");
  body.removeAttribute("data-ovds-champ"); // knob strip is (re)built below
  _wireSettings(body);
  _bindSharedRank();
  _applySettingsToDom(body, readOverlaySettings());
  _markActivePanelset(body, _currentPanelset()); // RC2 4.4: reflect the live set
  // Hydrate from the rc-shell config (authoritative across launches), then
  // reflect into the controls. No-op / local-mirror in a plain browser.
  hydrateOverlaySettings().then((s) => _applySettingsToDom(body, s)).catch(() => {});
}

// Render the overlay fight-model pane from the per-mode coach payload p
// (p.champion display name, p.level, p.items) + ctx.mode (lowercase rc
// mode string). Hidden everywhere except the overlay shell with a
// resolved canonical champion.
export function renderOverlayDsControls(p, ctx) {
  const pane = document.getElementById("am-pane-ovds");
  if (!pane) return;
  // Gate 1: overlay-only surface. The normal 1920 dashboard never shows
  // this pane (its CSS base is display:none too - belt and braces).
  if (!document.body || document.body.dataset.shell !== "overlay") {
    pane.hidden = true;
    return;
  }
  p = p || {};
  ctx = ctx || {};
  _OVDS_LAST.p = p;
  _OVDS_LAST.ctx = ctx;

  const body = document.getElementById("ovds-body");
  if (!body) return;

  // S144-U-769: the widget is one group named by its overlay layout label
  // (w-ovds "DS Controls", sentence case), the way the Build pane is "Build",
  // so its OVERLAY and Fight model groups read as the DS controls'. Set here,
  // not in index.html, because the pane only ever shows on the overlay.
  pane.setAttribute("role", "group");
  pane.setAttribute("aria-label", "DS controls");

  // OVL1: the overlay-settings strip mounts once and shows on the overlay shell
  // regardless of a resolved champion - the pane is visible for it. The
  // fight-model knob strip + rows only populate once a champion resolves.
  _ensureScaffold(body);
  pane.hidden = false;
  const knobwrap = body.querySelector("#ovds-knobwrap");

  // Gate 2: display name -> canonical DDragon slug. No champion yet (or CHAMPS
  // index still loading) -> keep just the settings strip; resolves on a later tick.
  const champ = _canonicalChamp(p.champion || "");
  if (!champ) {
    if (knobwrap) knobwrap.innerHTML = "";
    body.removeAttribute("data-ovds-champ");
    _ovdsSig = null;
    return;
  }
  const mode = _modeForCtx(ctx.mode);
  const level = _clampLevel(p.level);
  const items = _itemIds(p.items);
  const knobs = _knobsFor(champ);

  // Kick a (cached/deduped) fetch with the current knob state; the
  // onLand re-render paints the rows off the LATEST envelope when the
  // response arrives (S144-U-438).
  fetchDsKnobs(champ, mode, items, knobs, level, _ovdsRepaint);
  const payload = getCachedDsKnobs(champ, mode, items, knobs, level);
  const failed = dsKnobsFailed(champ, mode, items, knobs, level);

  // Build the knob strip once per champion (data-ovds-champ guard); re-wiring
  // every tick would stack input handlers. It mounts into #ovds-knobwrap so the
  // settings strip above it survives a champion change.
  if (body.getAttribute("data-ovds-champ") !== champ && knobwrap) {
    knobwrap.innerHTML = _stripHtml(knobs);
    body.setAttribute("data-ovds-champ", champ);
    _wireInputs(body, champ);
    _ovdsSig = null;  // force first rows paint for this champion
  }

  // Before the rows gate: two answers can paint the same rows and still
  // resolve different resists (S144-T-2989).
  if (payload && payload.knobs) _refreshPlaceholders(body, payload.knobs, knobs);

  const sig = _signature(payload, knobs, failed);
  if (_ovdsSig === sig) return;
  _ovdsSig = sig;

  const rowsEl = body.querySelector("#ovds-rows");
  if (rowsEl) {
    const state = knobRowsState(payload, failed);
    if (state === "rows") {
      rowsEl.innerHTML = _rowsHtml(payload);
    } else {
      // S144-U-437: one friendly line per state (shared with the dashboard
      // card) - "resolving fight model..." only while nothing has landed
      // or failed, "fight model not available" for a failed route or an
      // unknown answer, and the route's own terminal reasons by name. Raw
      // error strings never reach a coach panel.
      rowsEl.innerHTML = `<div class="ovds-empty">${KNOB_EMPTY_LINES[state]}</div>`;
    }
    markKnobRowsList(rowsEl, !!rowsEl.querySelector(".ovds-row"));
  }
}

// Reset helper for tests (knob overrides + slug memo + sig + timer).
export function _resetOverlayDsControls() {
  for (const k of Object.keys(_OVDS_KNOBS)) delete _OVDS_KNOBS[k];
  _OVDS_SLUGS.ready = false;
  _OVDS_SLUGS.version = "";
  _OVDS_SLUGS.map = Object.create(null);
  _ovdsSig = null;
  if (_ovdsDebounceTimer) clearTimeout(_ovdsDebounceTimer);
  _ovdsDebounceTimer = null;
  _OVDS_LAST.p = null;
  _OVDS_LAST.ctx = null;
}

export const __test = {
  _modeForCtx,
  _canonicalChamp,
  _signature,
  _norm,
  _numOrNull,
  _clampLevel,
  _itemIds,
};
