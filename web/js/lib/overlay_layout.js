// web/js/lib/overlay_layout.js
//
// RC Overlay Doctrine (docs/OVERLAY_DOCTRINE.md section 2-4) - the movable,
// position-PERSISTENT widget field. Replaces the old monolithic 460px right-edge
// dock: each in-game cue is an independently absolute-positioned widget the
// operator drags to where their eye rests, and the (x,y) is saved + reloaded so
// it never moves on its own again (rule 9: fixed/learnable beats smart/moving).
//
// Self-gates on body[data-shell="overlay"] - a no-op on the 1920 dashboard
// (retired as a user surface, but it still renders for headless audits, so this
// must not touch it). The CSS (.ovx-widget in overlay.css) owns position:fixed +
// the Hextech shell; this module owns ONLY the dynamic left/top + the drag +
// the persistence, so the look and the layout logic never drift.
//
// Drag is grabbed by a small handle marked data-rc-zone so the rc-shell
// click-through machine (clickthrough_zones.js) makes JUST the handle
// interactive while the widget body stays click-through during play; in a plain
// browser (no rc-shell bridge) everything is clickable, so drag still works for
// preview / headless audit captures.
//
// Persistence: localStorage["rc-overlay-layout"] = { <id>: {x,y,hidden,scale} }.
// When the rc-shell bridge exposes setWidgetLayout/getWidgetLayout the layout is
// ALSO mirrored to the shell's on-disk state (durable across a localStorage
// wipe + hand-editable); absent the bridge it degrades to localStorage-only,
// which already survives a reload since the overlay shares the dashboard origin.

import { registerEscapeLayer } from "./escape_layers.js";
import { widgetAllowedInPhase } from "./overlay_phase.js";
import {
  HOTKEY_DEFAULTS,
  HOTKEY_REFERENCE,
  hotkeyActionFor,
  hotkeyFor,
  hydrateOverlayHotkeys,
} from "./overlay_hotkeys.js";

const LS_KEY = "rc-overlay-layout";

// Widget registry: id -> mount selector + default 1080p (x,y) + tier. Defaults
// push urgent cues toward the eye (minimap / champion HUD / combat center) per
// OVERLAY_DOCTRINE section 4. (x,y) is the widget top-left in 1920x1080 game px;
// the body zoom (--rc-overlay-scale / ovscale) scales them with the window.
const WIDGETS = [
  // Default 1080p positions = the EYE-LINE ANCHORS (OVERLAY_DOCTRINE section 4).
  // Operator chose near-the-eye over the old left-edge column (2026-06-22): each
  // cue defaults to where the eye already rests rather than a tidy out-of-play
  // gutter, so the most time-critical call is not in the corner furthest from the
  // combat center-of-mass (rule 9). Placement map: the CALL sits upper-center
  // above combat; the A/B choices sit lower-center above the ability bar; the
  // objective/spike callouts sit at the minimap; the macro-lead pill sits under
  // the top score bar; the spike cue sits bottom-left by the champion stats; the
  // trinket glyph sits by the avatar. Drag still OVERRIDES + PERSISTS per widget
  // (rule 9), and Alt+Shift+R resets the field to THESE defaults (section 3).
  // (x,y) is design-px in 1920x1080; the fullscreen window's body zoom scales them
  // with the resolution.
  // Operator 2026-06-27 nudge: CALL (760,140 -> 180,130) + the WARD/trinket glyph
  // (920,540 -> 340,600) moved OFF the center combat column - they were rendering
  // over the champion / top play lane in-game. The rest keep the near-eye anchors;
  // drag still overrides per-widget (Ctrl+Shift+A then drag; Alt+Shift+R resets).
  // S144-U-820: `w` is the width overlay.css paints each widget at (its
  // --ovx-w, else the .ovx-widget 210 px default); _fitDefault needs it to tell
  // which third of the field a box sits in. tests/snapshot_panels/
  // test_overlay_league_defaults_on_small_field_s144u820.py pins it to the CSS.
  // S144-U-1023: `minX` is the x an unmoved default never slides under on a
  // field smaller than design (_posFor). w-lead and w-choices are middle third
  // and slid left into w-ovds (x 490..750), which stays put: on a 1600 px field
  // the A/B choices covered 150 px of it in champ select. 760 is 10 px right of
  // its edge. w-choices then crosses w-nextbuy's column there, but the two never
  // paint together (next buy needs the live feed that blanks the coach cues).
  // tests/snapshot_panels/test_overlay_coach_cues_clear_ds_controls_s144u1023.py
  { id: "w-lead", sel: "#rn-lead", x: 786, y: 44, w: 210, minX: 760, tier: "ambient", label: "Macro Lead" },
  { id: "w-call", sel: "#view-active-match .am-pane-call", x: 180, y: 130, w: 210, tier: "primary", label: "Coach Call" },
  { id: "w-choices", sel: "#rn-choices", x: 760, y: 815, w: 210, minX: 760, tier: "urgent", label: "A/B Choices" },
  { id: "w-callouts", sel: "#rn-callouts", x: 1486, y: 780, w: 210, tier: "ambient", label: "Callouts" },
  // w-threat (Threat / CDs, .am-pane-cd) removed 2026-07-05 (operator): the enemy
  // CD ledger guessed at cooldowns the Live Client API does not expose - not needed.
  // S144-U-282: y is a LOWER-HALF flag for this TALL widget, not a top edge.
  // _applyPos bottom-anchors a tall widget only when y > H * 0.5. The old y 470
  // was the lower half at H 920 but the UPPER half at the real overlay height
  // (H 1080, any screen through ovscale), so there it was top-anchored at
  // --ovx-maxh 594 and the .am-pane clip at y 1064 sliced the THREATS eyebrow
  // (sr, under the capability-gap chip) and the third Arena enemy row. 600 takes
  // the bottom-anchored path at every H below 1200: bottom 16 px, growing upward
  // with its content. tests/test_overlay_default_layout_collision.py models the
  // grown box and keeps it clear of w-call.
  { id: "w-build", sel: "#view-active-match .am-pane-build", x: 70, y: 600, w: 412, tier: "ambient", label: "Build", tall: true },
  // 2026-07-27 collision sweep (see the registry recheck note below): 430 put
  // this 210px column 52px UNDER w-build's 412px box (right edge 482) for 537px
  // of height, which truncated build text in-game. 490 clears that edge by 8px
  // and is still left of the centre combat column.
  { id: "w-ovds", sel: "#am-pane-ovds", x: 490, y: 80, w: 260, tier: "ambient", label: "DS Controls" },
  // New doctrine cue (OVERLAY_DOCTRINE section 4). Data-gated (its renderer
  // un-hides the mount only when actionable) + coach-core. Mounted as a direct
  // am-grid child (NOT inside a pane) so position:fixed is viewport-relative, not
  // trapped by a transformed pane. (w-trinket / Ward Cue removed 2026-07-05: it
  // could not turn off on ward cooldown - Live Client exposes no cooldowns.)
  // 2026-07-27 collision sweep: (360,840) sat INSIDE w-build's box (70..482 x,
  // 470..1064 y - a populated build module fills its whole 594px cap), so the
  // glyph landed on top of the build rows. The bottom-left is w-build's for as
  // long as w-build anchors there, so the cue moves to the free strip between
  // the ability bar and the minimap - still low + near the eye, still out of
  // the champion / ability-bar lane.
  // Operator 2026-06-28: the enemy summoner-spell tap-tracker (zone -> tappable
  // mid-game) + the API-backed HP/mana/stats mini-panel. Both overlay-only.
  // 2026-07-27 collision sweep: (1500,120) ran its 280x~210 box into the ARAM
  // balance grid's top edge (y 290) and into w-objgauges. Moving it up + left
  // keeps the upper-right urgent anchor while clearing both.
  // 2026-07-27 collision sweep: (40,250) is unusable. The 240px-wide panel
  // cannot clear w-call (180..390 x) on either side inside the 482px left
  // gutter, and its bottom ran into w-build. The peripheral upper-right edge is
  // the only slot that fits 240x240 without entering the combat column or the
  // minimap (top ~y 720).
  { id: "w-stats", sel: "#am-statspanel", x: 1670, y: 220, w: 240, tier: "ambient", label: "Stats" },
  // OQ16 (OQ3 variant A): peripheral objective gauge cluster (DRAKE/BARON/
  // ELDER ring dials, panels/objective_gauges.js). Display-only + data-gated
  // (SR in-game only); peripheral right-edge default, clear of the minimap
  // (1600,760). (The SUMMS dial was removed 2026-07-05: no Live Client CD data.)
  // 2026-07-27 collision sweep: x 1690 + the 288px widen-to-fit width put the
  // right edge at 1978, i.e. 58px OFF a 1920 screen (the 3rd dial was clipped
  // by the viewport, not by the widget). 1632 lands the edge exactly on 1920.
  // y 400 -> 90 as well: a 288px-wide box cannot sit RIGHT of the ARAM grid
  // (1670 + 288 > 1920), so it clears that grid by staying ABOVE its y 290 top
  // instead. Still the peripheral right edge, still well clear of the minimap.
  { id: "w-objgauges", sel: "#am-obj-gauges", x: 1632, y: 90, w: 288, tier: "ambient", label: "Objective Gauges" },
  // NEXT BUY rule lines (panels/next_buy.js): gold-to-next-DS-item + the free
  // trinket upgrade. Display-only + data-gated (a live game with a build path).
  // 2026-07-27 collision sweep: "low-left under the Stats panel" put its
  // 260x~90 box squarely inside w-build (70..482 x, 470..1064 y), so a
  // populated build module rendered straight through it. Moved to the free
  // low-centre-right strip, which is the side the in-game gold / shop readout
  // actually lives on and is above the ability bar.
  // S144-U-1018: 330 -> 350 wide for Arena's longest item name, grown to the
  // left (x 1010 -> 990), so the right edge keeps its gap to w-callouts.
  { id: "w-nextbuy", sel: "#am-next-buy", x: 990, y: 790, w: 350, tier: "ambient", label: "Next Buy" },
  // ARAM balance grid (panels/aram_balance.js). Promoted OUT of the BUILD pane
  // to its own widget 2026-07-20 (operator): once the champion-resolution fix
  // made it actually populate, its ~11 rows pushed META BUILD / the DS item row
  // into a scroll region inside .am-pane-build and clipped them in-game. It is
  // glanceable REFERENCE data, not read line-by-line beside the build order, so
  // it earns its own freely-positionable surface. tier "ambient" (never urgent).
  // Self-gates to ARAM in its own renderer (renderAramBalance hides the mount
  // outside _AB_ARAM_MODES), so it occupies nothing in SR / Arena.
  //
  // Default anchor: right-of-center playfield. --ovx-w is 620 (overlay.css - a
  // 3-chip row needs ~615px or the chips wrap and DOUBLE the height of all 11
  // rows), and the populated grid MEASURES 436px tall at 10 rows (headless
  // overlay probe), so budget ~480 for a full 11-row ARAM lobby: the box is
  // x 1050..1670, y 290..~770. Drag still overrides + persists. (S144-U-822:
  // in the overlay the cap is the room above the bottom row, 478 px at design
  // (y 290..768, 12 px above w-callouts 780); see _applyRoom. The dashboard
  // keeps the active_match.css 320 px cap.)
  //
  // REGISTRY RECHECK 2026-07-27. The claim that used to sit here - that this
  // anchor was "deliberately checked against EVERY other default" - was only
  // ever true one way round: the OTHERS were checked against w-arambalance, and
  // no default was ever checked against the rest of the left-side cluster.
  // A headless 1920x1080 render measured w-build (x 70, --ovx-w 412 -> right
  // edge 482, and a populated build module fills its whole 594px --ovx-maxh cap
  // so the box is y 470..1064) sitting 52px UNDER w-ovds for 537px of height,
  // truncating build text in-game. The same sweep found four more:
  // w-nextbuy + w-spike were both anchored INSIDE w-build's box, w-stats could
  // not clear w-call in the 482px left gutter, and w-enemyspells clipped the
  // ARAM grid's top edge. w-objgauges was also 58px off the right of a 1920
  // screen (1690 + 288). Six defaults moved; the eye-line tiers are unchanged.
  // tests/test_overlay_default_layout_collision.py is now the machine version
  // of the promise this comment used to make by hand - it crosses this array
  // with the overlay.css --ovx-w map and fails on ANY overlapping or
  // off-screen default pair, so the claim cannot rot again. The one exempt
  // pair is w-arambalance vs w-objgauges (ARAM-only vs SR-only, so they can
  // never paint together).
  //
  // S144-U-821: `h` is the height the grid paints at, populated: the
  // #view-active-match #aram-balance-panel max-height of 320 (active_match.css;
  // it self-scrolls past that), measured y 290..610 headless with a full
  // ten-player lobby. _posFor fits the y of an entry with an `h` by its box
  // centre (450, the middle third) the way it fits x by `w`: the grid then
  // keeps its offset from the field's centre on a short field. With no `h` the
  // y was classed by its top (290, near third) and never moved while the
  // bottom-row cues rose, so at 1280x720 (field H 900) its bottom edge 610 ran
  // 10 px into the data-gated w-callouts (y 600) and met w-nextbuy (610).
  // tests/snapshot_panels/test_overlay_aram_grid_on_short_field_s144u821.py
  // pins `h` to the dashboard cap. S144-U-822: in the overlay `h` is also the
  // FLOOR of the room cap (ROOM_IDS, _applyRoom); the fit still classes the y
  // by the 320 px box, and the grown box stops above the bottom row.
  //
  // S144-U-1024: `minW` lets a default box give up width instead of sliding
  // under its `minX`. On a 1600 px field w-ovds ends at 750 and w-stats starts
  // at 1350, so the 620 px grid covered 20 px of the DS Controls pane; there it
  // paints 600 px wide, edge to edge with both. Cost, over the 132 champions of
  // the shipped map: 2 rows (Segoe UI) wrap their chips one more line.
  // tests/snapshot_panels/test_overlay_aram_grid_clears_ds_controls_s144u1024.py
  { id: "w-arambalance", sel: "#aram-balance-panel", x: 1050, y: 290, w: 620, h: 320, minX: 750, minW: 600, tier: "ambient", label: "ARAM Balance" },
];

// TFT widget set (S134 N9, docs/TFT_PROGRAM.md 4.3). The WIDGETS above are the
// League set; in a TFT match the field shows ONLY these and the menu lists ONLY
// these (see _isTftNow / _inGame). Mounts are created by lib/overlay_tft.js,
// which also renders them. `w` is the fixed width in design px, applied as the
// widget's --ovx-w (web/css/** is the dashboard slice's, so the width rides
// the registry instead of overlay.css). `game: "tft"` scopes the entry.
//
// Defaults are measured against the TFT HUD on real 2560x1440 frames (match 3,
// ops/runtime/tft_qa/20261025-085349/frames, mapped to 1920x1080 design px).
// tests/test_overlay_tft_layout.py holds the keep-out regions (stage strip,
// FPS block, scoreboard, trait panel, board + bench, shop, augment cards) and
// fails on any default box that enters one, leaves the screen, or overlaps the
// launcher, the rc-shell ON/OFF icon, another TFT widget or the reserved
// TFT-14 planner slot (overlay_tft.js TFT_PLANNER_SLOT, bottom-left).
//   w-tft-hud    top-left scenery, right of the launcher + ON/OFF icon and
//                above the trait panel (y 240), left of the board corner.
//   w-tft-lobby  directly under it (data-gated: hidden until opponents' HP
//                exists in /api/state).
//   w-tft-board  bottom-right scenery: right of the shop (x 1465), under the
//                scoreboard (y 850).
const TFT_WIDGETS = [
  { id: "w-tft-hud", sel: "#ovt-hud", x: 70, y: 10, w: 296, tier: "primary", label: "TFT Vitals", game: "tft" },
  { id: "w-tft-lobby", sel: "#ovt-lobby", x: 70, y: 140, w: 296, tier: "ambient", label: "TFT Lobby HP", game: "tft" },
  { id: "w-tft-board", sel: "#ovt-board", x: 1476, y: 864, w: 428, tier: "ambient", label: "TFT Board", game: "tft" },
];

// Widgets registered at runtime by later slices (overlay_tft.js
// registerTftOverlayPanel - the TFT-14 planner hook). Same entry shape.
const _extraWidgets = [];

// The whole runtime registry: League set + TFT set + registered extras.
function _registry() {
  return WIDGETS.concat(TFT_WIDGETS, _extraWidgets);
}

// Which game family the field is showing. lib/overlay_tft.js stamps
// body[data-ovx-game] ("tft" | "lol") from /api/state.mode_key on every state
// tick; that wins because body[data-mode] can flap on a health tick. Before the
// first state lands the body mode tag is the fallback.
function _isTftNow() {
  try {
    const ds = document.body.dataset || {};
    if (ds.ovxGame) return ds.ovxGame === "tft";
    return String(ds.mode || "").toLowerCase() === "tft";
  } catch (_e) {
    return false;
  }
}

// Does widget w belong on the field right now? game "*" = every game (the
// launcher), "tft" = TFT only, absent = the League set (every non-TFT mode).
function _inGame(w, tft) {
  if (!w) return false;
  if (w.game === "*") return true;
  return w.game === "tft" ? tft === true : tft !== true;
}

// Which game phase the field is in (docs/OVERLAY_DOCTRINE.md section 10).
// lib/overlay_phase.js stamps body[data-ovx-phase] on every state tick; "" before
// the first tick, which fails open like "unknown".
function _phaseNow() {
  try {
    return (document.body.dataset || {}).ovxPhase || "";
  } catch (_e) {
    return "";
  }
}

// The panel rows the launcher menu offers for a game family, in registry order.
function _menuWidgets(tft) {
  return _registry().filter((w) => _inGame(w, tft));
}

// The launcher is a CONTROL widget, not a panel: a small always-visible square
// (HUD summoner-spell sized) the operator drags anywhere and taps (in ACTIVE) to
// open the layout control center - per-panel show/hide + reset + panel-set. It is
// the in-game escape hatch back to a panel that was right-click-hidden: the only
// other un-hide path (Alt+Shift+R resetOverlayLayout) is Electron-globalShortcut-
// only and so dead while League holds foreground focus. Deliberately NOT in
// WIDGETS - it is never itself hideable and never appears in its own panel list.
// Its position rides the same _layout mirror under its own id; a reset clears that
// entry, so it returns to the default corner (and stays visible) like every panel.
const LAUNCHER = { id: "w-launcher", sel: "#w-launcher", x: 24, y: 24, tier: "control", label: "Overlay menu", game: "*" };

// Panel sets the menu can switch to (mirror of rc-shell overlay_state PANEL_SETS;
// the shell's normOverlayAction re-validates, so this list is only the UI source).
const PANEL_SETS = ["coach", "build", "threat"];

// Set by initOverlayLayout; placeOverlayField / registerOverlayWidget only
// place once the field exists (a plain dashboard never initializes it).
let _inited = false;

// Widgets that anchor by their BOTTOM (growing upward) when dropped in the lower
// half - only the tall content panels that would otherwise shrink against the
// maxh floor or overflow when top-anchored near the screen bottom (operator
// 2026-06-29: BUILD). Every OTHER widget is free-placed exactly where dropped, so
// dragging one near the bottom-right minimap no longer flings it to the bottom
// corner. See _applyPos.
const TALL_IDS = new Set(WIDGETS.filter((w) => w.tall).map((w) => w.id));

// S144-U-283: a bottom-anchored TALL widget grows upward with its content, and
// live w-build adds two data-gated sections no fixture painted (the s171.6
// DEFENSE row, the R102 COUNTER row): measured headless at 1920x1080 they grew
// the sr box to top 59, over w-call (130 - 320), the doctrine's ONE primary
// widget. So the grown box stops TALL_FLOOR_GAP design px below any visible
// PRIMARY widget that shares its column (_tallFloorTop), and _fitDropGroups
// drops the trailing [data-ovx-drop] sections whole until the content fits.
// A primary widget too low to leave TALL_MIN_H of room is ignored: the operator
// put it there, and capping under it would collapse the build to nothing.
const TALL_FLOOR_GAP = 12;
const TALL_MIN_H = 140;
const PRIMARY_WIDGETS = WIDGETS.filter((w) => w.tier === "primary");

// Pure: the top edge (design px) a bottom-anchored tall widget spanning
// [left, right] with its bottom edge at `anchor` may grow up to, given the
// design-px boxes of the visible primary widgets; null when none applies.
function _tallFloorTop(left, right, anchor, boxes, gap = TALL_FLOOR_GAP) {
  let floor = null;
  for (const b of boxes || []) {
    if (!b || !(Math.min(right, b.right) - Math.max(left, b.left) > 0)) continue;
    const top = b.bottom + gap;
    if (!(b.top < anchor) || top > anchor - TALL_MIN_H) continue;
    if (floor === null || top > floor) floor = top;
  }
  return floor;
}

// S144-U-822: a registry entry with an `h` (the ARAM grid) is a capped box that
// self-scrolls past its cap. In the overlay that scroll is unusable: the field
// is click-through outside ACTIVE, so a row past the cap is a row the player
// never sees. The fixed 320 px cap hid 116 px of a stock 16.12.1 lobby (435 px
// of content) and 261 px of the real 16.23.1 roster (580 px) at 1920x1080,
// while the field held 478 px of free room above the bottom-row cues. So the
// overlay cap is that room: down to TALL_FLOOR_GAP above the nearest widget
// placed below the box's top in its column, never past the screen bottom
// margin, and never under the registry `h` (the old cap, so no box shrinks).
// overlay.css reads it as --ovx-roomh; the dashboard keeps its 320 px cap.
const ROOM_IDS = new Set(WIDGETS.filter((w) => Number.isFinite(w.h) && w.h > 0).map((w) => w.id));

// Pure: the design-px height a top-anchored box spanning [left, right] from
// `top` may grow to before the nearest box below its top that crosses its
// column, less `gap`; null when no box applies.
function _roomBelow(left, right, top, boxes, gap = TALL_FLOOR_GAP) {
  let room = null;
  for (const b of boxes || []) {
    if (!b || !(Math.min(right, b.right) - Math.max(left, b.left) > 0)) continue;
    if (!(b.top > top)) continue;
    const r = b.top - gap - top;
    if (room === null || r < room) room = r;
  }
  return room;
}

// Design-px boxes (left / right / top) of every other widget of the field's
// game family where it is PLACED (_posFor, clamped like _applyPos), shown or
// still data-gated: a cue that has not painted yet will, so the room leaves its
// place free. An operator-hidden widget never paints and is skipped. A TALL
// widget bottom-anchored in the lower half reads its rendered top.
function _placedBoxes(id, W, H, z) {
  const tft = _isTftNow();
  const out = [];
  for (const w of _registry()) {
    if (w.id === id || !_inGame(w, tft)) continue;
    const p = _posFor(w);
    if (p.hidden) continue;
    const s = Number.isFinite(p.scale) && p.scale > 0 ? p.scale : 1;
    const c = _clampXY(p.x, p.y, W, H);
    let top = c.y;
    if (TALL_IDS.has(w.id) && p.y > H * 0.5) {
      const el = document.querySelector(w.sel);
      const r = el ? el.getBoundingClientRect() : null;
      if (!r || !(r.height >= 1)) continue;
      top = r.top / z;
    }
    out.push({ left: c.x, right: c.x + (p.w || 0) * s, top });
  }
  return out;
}

// S144-U-822: set (or clear) the overlay cap of a ROOM_IDS widget from where
// it is placed now. Called by _applyPos for the widget itself and, after any
// other widget moves, for every room widget, so a cue dropped under the grid
// re-caps it at once.
function _applyRoom(el, w, refit) {
  if (!el || !w) return;
  const p = _posFor(w);
  if (el.dataset.ovxAnchor !== "top") {
    el.style.removeProperty("--ovx-roomh");
    el.removeAttribute("data-ovx-tight");
    return;
  }
  const z = _bodyZoom() || 1;
  const H = (window.innerHeight / z) || 1080;
  const W = (window.innerWidth / z) || 1920;
  const s = Number.isFinite(p.scale) && p.scale > 0 ? p.scale : 1;
  const c = _clampXY(p.x, p.y, W, H);
  const avail = H - c.y - 16;
  const room = _roomBelow(c.x, c.x + p.w * s, c.y, _placedBoxes(w.id, W, H, z));
  const cap = Math.max(w.h * s, Math.min(avail, room === null ? avail : room));
  const roomh = Math.floor(cap / s) + "px";
  const moved = el.style.getPropertyValue("--ovx-roomh") !== roomh;
  if (moved) el.style.setProperty("--ovx-roomh", roomh);
  if (refit || moved) _fitTight(el);
}

// S144-U-1025: rows past the room cap are rows the player never sees (the field
// is click-through), so a room widget whose content runs past its cap takes the
// compact rows its sheet paints under [data-ovx-tight]
// (web/css/panels/aram_balance.css). Measured from scratch each time, so the
// full rows come back as soon as they fit. 1 px of slack absorbs the rounding
// of scrollHeight against clientHeight.
function _fitTight(el) {
  el.removeAttribute("data-ovx-tight");
  if (el.classList.contains("ovx-hidden")) return false;
  if (!(el.scrollHeight - el.clientHeight > 1)) return false;
  el.setAttribute("data-ovx-tight", "");
  return true;
}

// `placed` is the widget _applyPos just placed: a room widget re-fits its rows
// when it is the one placed, or when the move of another changed its cap.
function _refreshRooms(placed) {
  for (const w of WIDGETS) {
    if (!ROOM_IDS.has(w.id)) continue;
    const el = document.querySelector(w.sel);
    if (el && el.dataset.ovxId === w.id) _applyRoom(el, w, el === placed);
  }
}

// Design-px boxes of the visible primary widgets other than `el`.
function _primaryBoxes(el, z) {
  const out = [];
  for (const w of PRIMARY_WIDGETS) {
    const p = document.querySelector(w.sel);
    if (!p || p === el || p.classList.contains("ovx-hidden")) continue;
    if (typeof p.checkVisibility === "function" && !p.checkVisibility()) continue;
    const r = p.getBoundingClientRect();
    if (!(r.height >= 1)) continue;
    out.push({ left: r.left / z, right: r.right / z, top: r.top / z, bottom: r.bottom / z });
  }
  return out;
}

// True when `el` clips content: its own box, or a direct child that clips (the
// .am-pane widgets are flex columns, so #am-build-body shrinks to the cap and
// overflows inside its own overflow box while the widget itself reads full).
function _overflows(el) {
  if (el.scrollHeight > el.clientHeight) return true;
  for (const k of el.children) {
    if (!(k.clientHeight > 0) || k.scrollHeight <= k.clientHeight) continue;
    if (getComputedStyle(k).overflowY !== "visible") return true;
  }
  return false;
}

// S144-U-283: all-or-nothing trailing sections. The tall widget's clip used to
// slice whatever ran past its max-height (S144-U-282 measured the THREATS
// eyebrow cut through). Every node carrying data-ovx-drop="<key>" belongs to
// the section <key>; sections are dropped (data-ovx-dropped, display:none in
// overlay.css) from the LAST one in document order up, until the content fits
// the clip. Unmarked content (the rerank module) is never dropped. Recomputed
// from scratch on every _applyPos, which _watchTall (S144-U-284) re-runs on
// any re-render or row resize, so a section comes back as soon as it fits.
function _fitDropGroups(el) {
  for (const n of el.querySelectorAll("[data-ovx-dropped]")) n.removeAttribute("data-ovx-dropped");
  if (el.classList.contains("ovx-hidden") || !_overflows(el)) return 0;
  const groups = new Map();
  for (const n of el.querySelectorAll("[data-ovx-drop]")) {
    const k = n.dataset.ovxDrop;
    if (!groups.has(k)) groups.set(k, []);
    groups.get(k).push(n);
  }
  const anchor = el.dataset.ovxAnchor || "";
  const first = new Set();
  for (const [k, nodes] of groups) {
    if (nodes.some((n) => _dropsFirstAt(n, anchor))) first.add(k);
  }
  const dropped = [];
  for (const k of _dropOrder([...groups.keys()], first)) {
    if (!_overflows(el)) break;
    const nodes = groups.get(k);
    // A section that paints nothing (its renderer hid it) frees no room.
    if (!nodes.some((n) => n.getBoundingClientRect().height > 0)) continue;
    for (const n of nodes) n.setAttribute("data-ovx-dropped", "");
    dropped.push(k);
  }
  // S144-U-378: give back a drop-first section the later drops made room for.
  let kept = dropped.length;
  for (const k of _giveBackOrder(dropped, first)) {
    const nodes = groups.get(k);
    for (const n of nodes) n.removeAttribute("data-ovx-dropped");
    if (_overflows(el)) {
      for (const n of nodes) n.setAttribute("data-ovx-dropped", "");
    } else {
      kept -= 1;
    }
  }
  return kept;
}

// S144-U-378 (S144-U-377 FUTURE 1; adjudicated, option G): the greedy pass
// drops the drop-first GAP chip before anything else, so when a later section
// still had to go (DEFENSE / COUNTER landing in a live game) the chip could be
// gone for nothing. Measured headless at 1920x1080 with w-call at y 60 (cap
// 802): DEFENSE alone left the pane at 628 px while chip + DEFENSE measured
// 748. After the greedy pass each drop-first section dropped BEFORE the last
// drop comes back if it fits. Only those: in a bottom-pinned widget they sit
// above the LIVE row, so their return never moves it; a section below the row
// coming back would. The result depends on the payload and the cap only, never
// on what painted first. Pure: `dropped` in drop order, `first` the drop-first
// keys; returns the keys to try, in drop order.
function _giveBackOrder(dropped, first) {
  const ks = [...(dropped || [])];
  return ks.slice(0, -1).filter((k) => !!first && first.has(k));
}

// S144-U-377: the drop order. Sections go last in document order first (the
// S144-U-283 order: THREATS, COUNTER, DEFENSE, then the GAP chip), except a
// section marked to drop FIRST at the edge the widget is pinned at, which goes
// before all of them. The GAP chip (#am-sugg-capability-gap, web/index.html)
// carries data-ovx-drop-first="bottom": it paints after the build body, when
// its own fetch lands, and sits ABOVE the Daemon Slayer LIVE row. In a widget
// pinned by its BOTTOM at its cap the LIVE row holds still only if nothing
// above it changes height, so the chip evicting a section painted the LIVE row
// lower (measured 475 -> 590 at 1920x1080, 634 -> 788 at 2560x1440 ovscale
// 1.333). There the chip yields and shows only in free room. Pinned by its top
// (S144-U-376 orders the chip under the body) every drop is below the LIVE
// row, so the S144-U-283 order stands. Pure: `keys` in document order,
// `first` the set of keys that drop first.
function _dropOrder(keys, first) {
  const rev = [...(keys || [])].reverse();
  const has = (k) => !!first && first.has(k);
  return [...rev.filter(has), ...rev.filter((k) => !has(k))];
}

// True when node `n` is marked to drop first at the pinned edge `anchor`
// (data-ovx-drop-first holds a space-separated list of edges).
function _dropsFirstAt(n, anchor) {
  const v = (n && n.dataset && n.dataset.ovxDropFirst) || "";
  return !!anchor && v.split(/\s+/).includes(anchor);
}

// S144-U-284: refit a tall widget the moment its fit inputs change, not only
// through the body-wide observer's 150 ms _placeAll. Measured headless: a
// rebuilt build body (innerHTML = "" plus fresh nodes without the dropped
// mark) painted its trailing sections sliced for up to 150 ms; a row that grew
// with no childList change (a late image, a font swap, a class toggle) and a
// w-call that grew ran no fit at all. Two observers per tall widget:
// - a MutationObserver on its own subtree (childList only - the fit writes
//   attributes and styles, never children, so it cannot re-trigger itself),
//   whose callback runs as a microtask, before the next frame paints;
// - a ResizeObserver on the widget, its rows (children and grandchildren) and
//   the primary widgets, whose refit is deferred to the next animation frame:
//   refitting inside the callback would resize observed rows at the same
//   depth and raise a ResizeObserver loop error. The fit is deterministic, so
//   the size change it causes settles after one more frame.
// A refit is skipped mid-drag (the drag owns top/left; the drop re-applies).
const _tallWatch = new Map();

// S144-U-285: the ids of the widgets being dragged right now, written by the
// drag's begin / end (_installDrag). Every re-place path - _placeAll (the
// body-wide and game-family observers), the resize handler and the tall
// refit - asks _midDrag before calling _applyPos. _applyPos bottom-anchors a
// tall widget whose stored y is in the lower half, while the drag tracks the
// cursor by top, so an unguarded re-place snapped a held widget away from the
// cursor on every panel repaint. Keyed by id as well as by the class, so a
// mount swapped mid-drag (none is today; _liveEl guards it) stays held: a
// fresh node carries no ovx-dragging class.
const _dragIds = new Set();

function _midDrag(el, id) {
  if (_dragIds.has(id)) return true;
  try {
    return !!(el && el.classList && el.classList.contains("ovx-dragging"));
  } catch (_e) {
    return false;
  }
}

function _tallTargets(el) {
  const out = [el];
  for (const k of el.children) {
    out.push(k);
    for (const g of k.children) out.push(g);
  }
  return out;
}

function _primaryNodes(el) {
  const out = [];
  for (const w of PRIMARY_WIDGETS) {
    const n = document.querySelector(w.sel);
    if (n && n !== el) out.push(n);
  }
  return out;
}

function _watchTall(el, w) {
  const hasMO = typeof MutationObserver === "function";
  const hasRO = typeof ResizeObserver === "function";
  if (!hasMO && !hasRO) return; // headless stub: _placeAll still re-fits
  let st = _tallWatch.get(w.id);
  if (st && st.el === el) {
    // Same widget node: re-sync only if a primary node was replaced.
    const prim = _primaryNodes(el);
    if (prim.length !== st.prim.length || prim.some((n, i) => n !== st.prim[i])) st.sync();
    return;
  }
  if (st) {
    if (st.mo) st.mo.disconnect();
    if (st.ro) st.ro.disconnect();
    if (st.raf) cancelAnimationFrame(st.raf);
  }
  st = { el, mo: null, ro: null, raf: 0, prim: [], sync: () => {} };
  _tallWatch.set(w.id, st);
  const refit = () => {
    if (!el.isConnected || _midDrag(el, w.id)) return;
    _applyPos(el, _posFor(w));
  };
  if (hasRO) {
    st.ro = new ResizeObserver(() => {
      if (st.raf) return;
      st.raf = requestAnimationFrame(() => {
        st.raf = 0;
        refit();
      });
    });
    st.sync = () => {
      st.ro.disconnect();
      st.prim = _primaryNodes(el);
      // border-box: a padding or border change moves the painted edge but
      // not the content box, which is all the default observation reports.
      for (const t of _tallTargets(el)) st.ro.observe(t, { box: "border-box" });
      for (const t of st.prim) st.ro.observe(t, { box: "border-box" });
    };
  }
  if (hasMO) {
    st.mo = new MutationObserver(() => {
      refit();
      st.sync(); // the rows were replaced: observe the new ones
    });
    st.mo.observe(el, { childList: true, subtree: true });
  }
  st.sync();
}

// Keep at least this many design-px of a widget's top-left corner (where the drag
// handle lives) on-screen so a drag - or a stale saved position - can NEVER strand
// a panel off-screen / fully behind the minimap with no grabbable handle (operator
// 2026-06-29: "un-retrievable" panels). Pure; clamps the stored (x,y) before it is
// applied or persisted.
const MIN_VISIBLE = 48;
function _clampXY(x, y, W, H, minVis = MIN_VISIBLE) {
  const nx = Number.isFinite(x) ? x : 0;
  const ny = Number.isFinite(y) ? y : 0;
  return {
    x: Math.min(Math.max(nx, 0), Math.max(0, W - minVis)),
    y: Math.min(Math.max(ny, 0), Math.max(0, H - minVis)),
  };
}

// A per-panel `zoom: var(--ovx-scale)` (overlay.css) scales a FIXED element's
// top/left/bottom by the scale as well as its size (empirically verified: a
// zoom:0.5 fixed element with top:500 renders at viewport 250). So a scaled-down
// panel's applied position collapses toward the top-left and the operator can no
// longer drag it to the screen bottom - the draggable "floor" appears to shift
// up with scale (operator 2026-07-11). Dividing the design-px position by the
// panel scale cancels the zoom so the panel lands where dropped at ANY scale;
// size (width / --ovx-maxh) is intentionally left to zoom so the panel shrinks.
// _scalePos(v, 1) returns v unchanged, so every unscaled panel is untouched.
function _scalePos(v, scale) {
  const s = Number.isFinite(scale) && scale > 0 ? scale : 1;
  return s === 1 ? v : v / s;
}

// Where a widget actually PAINTS for a given stored (x,y) - the same decision
// _applyPos makes: clamp on-screen, and bottom-anchor a tall widget dropped in
// the lower half (top = H - 16 - rendered height). Pure so it is unit-testable.
// The drag used to anchor at the RAW stored (x,y); whenever that differed from
// the render (stale off-field save, or the tall bottom-anchor) the first move
// tick teleported the panel away from the cursor or dead-zoned the drag until
// the cursor crossed the gap (RM-05 round-2 symptom a).
function _effectiveXY(id, x, y, W, H, hDesign) {
  const c = _clampXY(x, y, W, H);
  const ny = Number.isFinite(y) ? y : 0;
  if (TALL_IDS.has(id) && ny > H * 0.5 && Number.isFinite(hDesign) && hDesign > 0) {
    return { x: c.x, y: _clampXY(0, H - 16 - hDesign, W, H).y };
  }
  return c;
}

let _layout = {};
let _saveTimer = 0;

function _readLayout() {
  try {
    const o = JSON.parse(localStorage.getItem(LS_KEY) || "{}");
    return o && typeof o === "object" ? o : {};
  } catch (_e) {
    return {};
  }
}

function _persist() {
  // Debounced write: a drag fires many pointermove ticks; only the settled
  // position needs to hit storage. localStorage is synchronous + origin-shared.
  if (_saveTimer) clearTimeout(_saveTimer);
  _saveTimer = setTimeout(() => {
    try {
      localStorage.setItem(LS_KEY, JSON.stringify(_layout));
    } catch (_e) {
      // best-effort; a full / disabled storage must not break dragging.
    }
    try {
      if (window.rcShell && typeof window.rcShell.setWidgetLayout === "function") {
        Promise.resolve(window.rcShell.setWidgetLayout(_layout)).catch(() => {});
      }
    } catch (_e) {
      // no bridge (plain browser) - localStorage already holds the value.
    }
  }, 400);
}

// S144-U-819: the design field every default (x,y) is authored on.
const DESIGN_W = 1920;
const DESIGN_H = 1080;

// The live field in design px (the window divided by the body zoom).
function _fieldWH() {
  try {
    const z = _bodyZoom() || 1;
    return {
      W: (window.innerWidth / z) || DESIGN_W,
      H: (window.innerHeight / z) || DESIGN_H,
    };
  } catch (_e) {
    return { W: DESIGN_W, H: DESIGN_H }; // no window (node): the design field
  }
}

// S144-U-819: one axis of a DEFAULT place on a field SMALLER than design. The
// shell clamps ovscale at 0.8 (rc-shell overlay_state.js OVERLAY_SCALE_MIN), so
// a display under 1536x864 DIP gets a field under 1920x1080 (1366x768 -> 1707.5
// x 960) and _applyPos keeps only 48 px on screen: the TFT board default ran
// 157 px off the right of a 1366x768 screen. S144-U-820 (the League set) cut
// the field into THIRDS by the box centre: a near-third (left / top) box is
// unchanged, a far-third (right / bottom) box keeps its gap to the far edge,
// and a middle-third box keeps its offset from the field's centre (half the
// shift). The middle zone is what keeps a row of cues apart: the League bottom
// row is w-choices (centre 865), w-nextbuy (1165) and w-callouts (1591); two
// middle boxes keep their gap exactly, unless one has a `minX` floor (the A/B
// choices, S144-U-1023: they never share the screen with next buy). Every field at or
// above design is returned unchanged. Pure, so it is unit-testable.
function _fitDefault(v, size, design, field) {
  if (!Number.isFinite(v) || !Number.isFinite(field) || !(field < design)) return v;
  const s = Number.isFinite(size) && size > 0 ? size : 0;
  const c = v + s / 2;
  const d = design - field;
  if (c <= design / 3) return v;
  if (c >= (design * 2) / 3) return Math.max(0, Math.round(v - d));
  return Math.max(0, Math.round(v - d / 2));
}

// S144-U-1024: a default box held right of `minX`. With a `minW` it keeps its
// design-scale right edge and takes the slot between the two, as long as the
// slot holds `minW` at this panel scale; otherwise it is left as fitted. With no
// `minW` it keeps its width and slides right (S144-U-1023), unless it would then
// run off the field's far edge. Pure: returns {x, w}.
function _floorDefault(e, x, scale, fieldW) {
  const full = e.w || 0;
  if (!Number.isFinite(e.minX) || x >= e.minX) return { x, w: e.w };
  if (Number.isFinite(e.minW)) {
    const slot = Math.floor((x + full - e.minX) / scale);
    return slot >= e.minW ? { x: e.minX, w: Math.min(full, slot) } : { x, w: e.w };
  }
  return { x: Math.max(x, Math.min(e.minX, Math.floor(fieldW - full * scale))), w: e.w };
}

function _posFor(w) {
  const saved = _layout[w.id] || {};
  let width = w.w;
  let x = Number.isFinite(saved.x) ? saved.x : w.x;
  let y = Number.isFinite(saved.y) ? saved.y : w.y;
  // S144-U-819 (TFT) + S144-U-820 (League): an axis still on its default is
  // fitted to a field smaller than design; an operator's drop is never moved.
  // The box width is the registry `w` (the CSS width) times the panel scale. A
  // TALL widget's y is a lower-half flag that _applyPos bottom-anchors, so it
  // is never fitted (600 -> 480 on H 960 would flip it to top-anchored).
  if (!Number.isFinite(saved.x) || !Number.isFinite(saved.y)) {
    const f = _fieldWH();
    const k = Number.isFinite(saved.scale) && saved.scale > 0 ? saved.scale : 1;
    if (!Number.isFinite(saved.x)) {
      const fit = _floorDefault(w, _fitDefault(w.x, (w.w || 0) * k, DESIGN_W, f.W), k, f.W);
      x = fit.x;
      width = fit.w;
    }
    // S144-U-821: an entry with a registry `h` (a widget whose painted height
    // is capped) is classed by its box centre; every other y by its top edge.
    if (!Number.isFinite(saved.y) && !TALL_IDS.has(w.id)) y = _fitDefault(w.y, (w.h || 0) * k, DESIGN_H, f.H);
  }
  return {
    x,
    y,
    w: width,
    hidden: saved.hidden === true,
    scale: Number.isFinite(saved.scale) ? saved.scale : 1,
    // Per-panel opacity (operator 2026-06-28): a 0.3-1.0 multiplier so each cue
    // can recede independently of the global window opacity. Absent -> 1 (opaque).
    opacity: Number.isFinite(saved.opacity) ? saved.opacity : 1,
    // S134 N9: out of its game family (a League widget in TFT, a TFT widget
    // outside TFT) a widget is off the field. Computed, never persisted, so the
    // operator's own per-widget hide survives a game switch untouched.
    modeOff: !_inGame(w, _isTftNow()),
    // RC-PHASE-SURFACES: same contract as modeOff. Computed, never persisted, so
    // the operator's hide survives every phase; the launcher (game "*") is the
    // escape hatch and is never phase-gated.
    phaseOff: w.game !== "*" && !widgetAllowedInPhase(w.id, _phaseNow()),
  };
}

// The fixed frame width: the registry `w` (the League set's matches its
// overlay.css --ovx-w), or the narrower slot _floorDefault found for it.
function _applyWidth(el, p) {
  if (Number.isFinite(p.w) && p.w > 0) el.style.setProperty("--ovx-w", p.w + "px");
}

function _applyPos(el, p) {
  _applyWidth(el, p);
  // CSS owns position:fixed; this sets only the dynamic values.
  // design-px viewport box (the field is design-px; the body zoom is ovscale).
  const z = _bodyZoom() || 1;
  const H = (window.innerHeight / z) || 1080;
  const W = (window.innerWidth / z) || 1920;
  // Bottom-corner anchoring (operator 2026-06-29): a content-TALL panel (BUILD)
  // positioned by its TOP near the screen bottom either shrinks against the maxh
  // floor (140px) or overflows off-screen - so it could not sit in the bottom-left
  // corner ("keeps auto shrinking"). For a TALL widget dropped in the LOWER half,
  // anchor it by its BOTTOM (16px margin) so it grows UPWARD at full height; cap
  // maxh to the room from the top margin to that anchor. Every OTHER widget is
  // free-placed exactly where dropped (operator 2026-06-29: the snap-everything
  // rule flung panels to the bottom when dragged near the minimap). Either way the
  // (x,y) is clamped on-screen so the panel stays grabbable. The drag handler
  // clears `bottom` while moving and re-applies this on drop. Recomputed on resize.
  const isTall = TALL_IDS.has(el.dataset && el.dataset.ovxId);
  if (isTall && p.y > H * 0.5) {
    const left = _clampXY(p.x, 0, W, H).x;
    el.style.left = _scalePos(left, p.scale) + "px";
    el.style.top = "auto";
    el.style.bottom = _scalePos(16, p.scale) + "px";
    // S144-U-283: stop below a primary widget in the same column. The cap is a
    // screen distance, so it is divided by the panel scale (zoom multiplies it).
    const s = Number.isFinite(p.scale) && p.scale > 0 ? p.scale : 1;
    const right = left + el.getBoundingClientRect().width / z;
    const floor = _tallFloorTop(left, right, H - 16, _primaryBoxes(el, z));
    const room = floor === null ? Infinity : (H - 16 - floor) / s;
    el.style.setProperty("--ovx-maxh", Math.max(TALL_MIN_H, Math.round(Math.min(H - 32, room))) + "px");
    el.dataset.ovxAnchor = "bottom";
  } else {
    const c = _clampXY(p.x, p.y, W, H);
    el.style.left = _scalePos(c.x, p.scale) + "px";
    el.style.bottom = "auto";
    el.style.top = _scalePos(c.y, p.scale) + "px";
    const availH = H - c.y - 16;
    el.style.setProperty("--ovx-maxh", Math.max(140, Math.round(availH)) + "px");
    // S144-U-376: name the edge the widget is pinned at, so its CSS can make
    // late content grow AWAY from it (overlay.css orders the w-build GAP chip
    // after the build body when top-anchored; a chip landing above the LIVE
    // row pushed it 121 px down).
    el.dataset.ovxAnchor = "top";
  }
  if (p.scale && p.scale !== 1) {
    el.style.setProperty("--ovx-scale", String(p.scale));
  } else {
    el.style.removeProperty("--ovx-scale");
  }
  // Per-panel opacity is an inline style (composes with the Electron window-level
  // global opacity); only set it when dimmed so the default stays clean.
  if (Number.isFinite(p.opacity) && p.opacity < 1) {
    el.style.opacity = String(p.opacity);
  } else {
    el.style.opacity = ""; // standard prop - clearing the string removes it
  }
  el.classList.toggle("ovx-hidden", p.hidden || p.modeOff === true || p.phaseOff === true);
  if (isTall) _fitDropGroups(el);
  // S144-U-822: this widget, or one placed under it, may change a room cap.
  _refreshRooms(el);
}

function _bodyZoom() {
  const z = parseFloat(getComputedStyle(document.body).zoom);
  return Number.isFinite(z) && z > 0 ? z : 1;
}

// ACTIVE-mode signal (doctrine section 2/3): the rc-shell main process lights
// the overlay ACTIVE (Alt+Shift+A) by adding the "rc-shell-active" class to
// <html> (rc-shell/src/active_indicator.js activeIndicatorSetJS). That class is
// present in the page DOM EXACTLY while the overlay is interactive, so it is the
// authoritative page-side ACTIVE check - the same gate the drag affordance lives
// behind (the drag handle is only grabbable when click-through is off / ACTIVE).
// PASSIVE (click-through) => the class is absent => this returns false and the
// hide menu stays a pure no-op so right-clicks pass through to the game.
function _isActiveMode() {
  try {
    return document.documentElement.classList.contains("rc-shell-active");
  } catch (_e) {
    return false; // headless / locked-down document: treat as PASSIVE (safe).
  }
}

// Per-widget HIDE affordance (doctrine section 2: "A widget the operator never
// wants is hidden via a per-widget toggle"; section 3: "A per-widget reset is
// the right-click affordance in ACTIVE mode"). Sets hidden:true on this widget's
// layout entry, persists via the EXISTING mirror, and applies the hide through
// the SAME read-side path (_applyPos toggles .ovx-hidden). hidden != deleted -
// the mount + its wiring stay; the field just stops painting it. Restored by the
// existing Alt+Shift+R resetOverlayLayout (clears _layout -> hidden:false again).
function _hideWidget(el, w) {
  _layout[w.id] = { ...(_layout[w.id] || {}), hidden: true };
  _applyPos(el, _posFor(w));
  _persist();
}

// Bidirectional show/hide for the launcher menu's per-panel toggles. _hideWidget
// only sets hidden:true (the right-click affordance); the menu must also bring a
// panel BACK - the whole reason the launcher exists. Same read-side path
// (_applyPos -> .ovx-hidden) and same persistence (mirror) as every other layout
// mutation. The mount is looked up fresh (the menu has no el in hand).
function _setHidden(w, hidden) {
  _layout[w.id] = { ...(_layout[w.id] || {}), hidden: !!hidden };
  const el = document.querySelector(w.sel);
  if (el) _applyPos(el, _posFor(w));
  _persist();
}

// Toggle one panel's visibility; returns the new hidden state (for the menu row).
function _toggleHidden(w) {
  const next = !_posFor(w).hidden;
  _setHidden(w, next);
  return next;
}

// Per-panel opacity (0.3-1.0) + scale (0.5-1.6) setters for the menu sliders.
// Same read-side path (_applyPos) + persistence (mirror) as hide/position.
function _clampNum(v, lo, hi, dflt) {
  const n = Number(v);
  if (!Number.isFinite(n)) return dflt;
  return Math.max(lo, Math.min(hi, n));
}
function _setOpacity(w, value) {
  _layout[w.id] = { ...(_layout[w.id] || {}), opacity: _clampNum(value, 0.3, 1, 1) };
  const el = document.querySelector(w.sel);
  if (el) _applyPos(el, _posFor(w));
  _persist();
}
function _setScale(w, value) {
  _layout[w.id] = { ...(_layout[w.id] || {}), scale: _clampNum(value, 0.5, 1.6, 1) };
  const el = document.querySelector(w.sel);
  if (el) _applyPos(el, _posFor(w));
  _persist();
}

// Fire an overlay action through the rc-shell bridge (set-panel / set-active).
// Degrades to a no-op in a plain browser (no bridge); returns whether it fired.
// best-effort: a missing/locked bridge must never throw into a click handler.
function _shellAction(msg) {
  try {
    if (window.rcShell && typeof window.rcShell.overlayAction === "function") {
      window.rcShell.overlayAction(msg);
      return true;
    }
  } catch (_e) {
    // swallow: the click is a convenience, never a crash surface.
  }
  return false;
}

// Right-click hide, mirroring _installDrag's structure. STRICTLY gated on ACTIVE:
// in PASSIVE mode the handler does NOTHING - no preventDefault, no capture - so
// the contextmenu event is never consumed and never blocks/leaks to the game
// underneath the click-through overlay (doctrine: never require a mid-fight
// dismissal, never obstruct). Only in ACTIVE does it preventDefault + hide.
function _installHideMenu(el, w) {
  el.addEventListener("contextmenu", (e) => {
    if (!_isActiveMode()) return; // PASSIVE: pure no-op, let it fall through.
    e.preventDefault();
    _hideWidget(el, w);
  });
}

// Guarded window-level listener helpers. The drag attaches its move/up
// tracking to `window` for the drag's duration (see _installDrag); a headless
// or locked-down host without add/removeEventListener must degrade to the
// el-level listeners instead of throwing out of a pointer handler.
function _winOn(type, fn) {
  try {
    if (typeof window !== "undefined" && typeof window.addEventListener === "function") {
      window.addEventListener(type, fn);
    }
  } catch (_e) {
    // el-level listeners still track; window tracking is the robustness layer.
  }
}
function _winOff(type, fn) {
  try {
    if (typeof window !== "undefined" && typeof window.removeEventListener === "function") {
      window.removeEventListener(type, fn);
    }
  } catch (_e) {
    // already gone / locked down; harmless.
  }
}

// Drag core. Returns a `begin(e)` starter the caller wires to whichever element
// should grab the drag: the small handle (always - the passive quick-drag via
// data-rc-zone) AND, in ACTIVE mode, the whole widget body (operator 2026-06-27:
// "in ACTIVE I expect to drag the panel, not hunt a 3px grip"). Capture is set
// on `el`, and move/up listeners live on `el` AND (mid-drag only) on `window`,
// so the drag survives when capture fails and the cursor leaves the 3px handle
// (RM-05 round-2 symptom b). A renderer that rebuilds the mount's OWN contents
// (e.g. the rn-* mounts; others write a body child) drops the handle CHILD, but
// keeps `el`, its listeners and classes (no renderer swaps a mount node).
function _installDrag(el, w) {
  // One drag closure per mount, forever (RM-126). _placeAll re-runs _makeHandle
  // on the SAME persistent el after every renderer rebuild, so an unguarded
  // re-entry stacked another el-level move/up/cancel set per repaint. Reusing
  // the stored `begin` is what makes that safe: the listeners below close over
  // THIS call's drag state, so handing a later caller a fresh closure would
  // leave the surviving listeners reading state nobody writes.
  if (el._ovxDragBegin) return el._ovxDragBegin;
  let dragging = false;
  let startX = 0;
  let startY = 0;
  let originX = 0;
  let originY = 0;
  let scale = 1;  // panel zoom, captured at drag start (item 9 - see _scalePos)
  let hadZone = false; // el's own [data-rc-zone] state, restored on drop

  // Defensive: no renderer swaps a mount today, but if one ever did mid-drag,
  // style writes must land on the node actually painting, not the orphan.
  const _liveEl = () => {
    try {
      if (el.isConnected === false && typeof document !== "undefined" && document.querySelector) {
        return document.querySelector(w.sel) || el;
      }
    } catch (_e) {
      // stub / locked-down document: the wired node is all there is.
    }
    return el;
  };

  const onMove = (e) => {
    if (!dragging) return;
    // clientX/Y are screen px; the stored (x,y) are design px, so divide the
    // delta by the body zoom to keep 1:1 cursor tracking at any ovscale.
    const z = _bodyZoom();
    const H = (window.innerHeight / (z || 1)) || 1080;
    const W = (window.innerWidth / (z || 1)) || 1920;
    // Clamp so the top-left (drag handle) can never leave the screen mid-drag -
    // guarantees the panel stays retrievable (operator 2026-06-29).
    const c = _clampXY(
      Math.round(originX + (e.clientX - startX) / z),
      Math.round(originY + (e.clientY - startY) / z),
      W, H);
    _layout[w.id] = { ...(_layout[w.id] || {}), x: c.x, y: c.y };
    const node = _liveEl();
    node.style.left = _scalePos(c.x, scale) + "px";
    // Track by TOP while moving (clear any bottom-anchor from a prior drop) so the
    // panel follows the cursor 1:1; _applyPos on drop re-decides top vs bottom.
    // Divide by the panel scale: `zoom` scales top/left too (item 9), so an
    // uncompensated set would drift a scaled panel off the cursor.
    node.style.bottom = "auto";
    node.style.top = _scalePos(c.y, scale) + "px";
  };

  const end = (e) => {
    if (!dragging) return;
    dragging = false;
    _dragIds.delete(w.id);
    el.classList.remove("ovx-dragging");
    // Drop the temporary zone mark unless the widget is a zone in its own
    // right (w-enemyspells) - stripping that would kill its tap-to-interact.
    try {
      if (!hadZone && typeof el.removeAttribute === "function") {
        el.removeAttribute("data-rc-zone");
      }
    } catch (_e) {
      // locked-down node; the mark dies with it.
    }
    _winOff("pointermove", onMove);
    _winOff("pointerup", end);
    _winOff("pointercancel", end);
    try {
      el.releasePointerCapture(e.pointerId);
    } catch (_e) {
      // already released; harmless.
    }
    // Re-apply so a drop into the lower half snaps to the bottom-corner anchor
    // immediately (not only on the next load/resize).
    _applyPos(_liveEl(), _posFor(w));
    _persist();
  };

  const begin = (e) => {
    dragging = true;
    startX = e.clientX;
    startY = e.clientY;
    const p = _posFor(w);
    scale = Number.isFinite(p.scale) && p.scale > 0 ? p.scale : 1;
    // Anchor at the RENDERED position (clamp + tall bottom-anchor), never the
    // raw stored (x,y) - see _effectiveXY (RM-05 round-2 symptom a).
    const z = _bodyZoom() || 1;
    const W = (window.innerWidth / z) || 1920;
    const H = (window.innerHeight / z) || 1080;
    const oh = el.offsetHeight;
    const eff = _effectiveXY(w.id, p.x, p.y, W, H,
      Number.isFinite(oh) && oh > 0 ? oh * scale : NaN);
    originX = eff.x;
    originY = eff.y;
    _dragIds.add(w.id);
    el.classList.add("ovx-dragging");
    // The rc-shell zone machine (clickthrough_zones.js) hit-tests e.target per
    // pointermove; once capture retargets moves to `el`, the handle's own
    // [data-rc-zone] no longer matches and the shell flipped the window back to
    // click-through MID-DRAG, killing it (RM-05 round-2 symptom b). Marking el
    // itself a zone for the drag's duration keeps the window interactive via
    // the zone machine's generic [data-rc-zone] opt-in hook.
    try {
      hadZone = typeof el.hasAttribute === "function" && el.hasAttribute("data-rc-zone");
      if (!hadZone && typeof el.setAttribute === "function") {
        el.setAttribute("data-rc-zone", "");
      }
    } catch (_e) {
      hadZone = false;
    }
    try {
      el.setPointerCapture(e.pointerId);
    } catch (_e) {
      // setPointerCapture can throw if the pointer is gone; harmless.
    }
    _winOn("pointermove", onMove);
    _winOn("pointerup", end);
    _winOn("pointercancel", end);
    e.preventDefault();
  };

  el.addEventListener("pointermove", onMove);
  el.addEventListener("pointerup", end);
  el.addEventListener("pointercancel", end);
  el._ovxDragBegin = begin;
  return begin;
}

// Clickable controls inside a widget that must NOT start a body drag in ACTIVE
// mode - a press on these should still actuate the control (and the handle has
// its own grab). Everything else in the body becomes a drag surface in ACTIVE.
const _NO_BODY_DRAG =
  ".ovx-handle, button, input, select, textarea, a, [contenteditable], " +
  "#ovset, #rn-choices, #am-pane-ovds, [data-rc-zone]";

function _makeHandle(el, w) {
  if (el.querySelector(":scope > .ovx-handle")) return;
  const h = document.createElement("div");
  h.className = "ovx-handle";
  // data-rc-zone: the rc-shell click-through machine makes this grabbable in
  // PASSIVE mode without the global ACTIVE toggle - a deliberate small target so
  // the body stays click-through during play (no accidental drags mid-fight).
  h.setAttribute("data-rc-zone", "");
  h.title = "drag to move (saves automatically); right-click to hide (ACTIVE)";
  h.innerHTML = "<span></span><span></span><span></span>";
  el.appendChild(h);
  const begin = _installDrag(el, w);
  // Handle: always grabbable (the passive quick-drag target).
  h.addEventListener("pointerdown", begin);
  // The body bind needs its OWN latch (RM-126). The guard at the top only sees
  // the handle CHILD, which a renderer rebuild drops - so this el-level bind
  // re-ran on the surviving el every repaint. Same dataset idiom as
  // _makeHideMenu: a fresh mount carries no flag and wires normally.
  if (el.dataset.ovxBodyDrag === "1") return;
  el.dataset.ovxBodyDrag = "1";
  // Body: grabbable ONLY in ACTIVE mode, and never on an interactive control or
  // the handle (operator 2026-06-27: once you have explicitly entered ACTIVE,
  // drag the whole panel instead of hunting the small grip).
  el.addEventListener("pointerdown", (e) => {
    if (!_isActiveMode()) return;
    const t = e.target;
    if (!t) return;
    // Border/chrome presses target el ITSELF (content presses target a child).
    // A press on a panel's edge ring was starting a drag of whatever container
    // heard it - widgets overlap freely, so the operator got "the whole region"
    // instead of the intended widget (RM-05 round-2 symptom c). Edge presses
    // are handle-only; content presses keep the 2026-06-27 body-drag.
    if (t === el) return;
    if (t.closest) {
      if (t.closest(_NO_BODY_DRAG)) return;
      // A press whose nearest widget is NOT this el belongs to a nested /
      // overlapping widget - its own wiring must win, never this container.
      const hitWidget = t.closest(".ovx-widget");
      if (hitWidget && hitWidget !== el) return;
    }
    begin(e);
  });
}

// RC-HOTKEY-HINTS (doctrine section 11): the small reminder inside an interactive
// widget, showing the live binding. Same idempotent contract as _makeHandle: a
// renderer rebuild drops the child, the next place pass adds exactly one back.
// overlay.css makes it pointer-events:none, so it is never a hit target and never
// a click-through zone, and sheds it in combat.
function _makeHotkeyHint(el, w) {
  try {
    const action = hotkeyActionFor(w);
    if (!action) return;
    let h = el.querySelector(":scope > .ovx-hotkey-hint");
    if (!h) {
      h = document.createElement("span");
      h.className = "ovx-hotkey-hint";
      h.dataset.ovxHotkey = action;
      el.appendChild(h);
    }
    const text = hotkeyFor(action);
    if (h.textContent !== text) h.textContent = text;
  } catch (_e) {
    // additive reminder; a locked-down node must not break the place pass.
  }
}

// Attach the right-click hide listener once per mount. Idempotent: a dataset
// flag survives re-renders (they keep the same node), and if a mount node were
// ever swapped, _placeAll's next pass wires the fresh node (it has no flag, so
// the listener re-attaches). Mirrors _makeHandle's double-attach guard.
function _makeHideMenu(el, w) {
  if (el.dataset.ovxHideMenu === "1") return;
  el.dataset.ovxHideMenu = "1";
  _installHideMenu(el, w);
}

// Reveal the field once the first full place pass has run. The CSS keeps every
// .ovx-widget visibility:hidden until <body>.ovx-ready, so the lazily-created
// full-screen overlay window never flashes the widgets at their pre-layout "max
// size" before _placeAll positions + scales them (the first-match flash). Set
// once; subsequent re-render passes (_placeAll via the observer) are no-ops here.
function _markFieldReady() {
  try {
    document.body.classList.add("ovx-ready");
  } catch (_e) {
    // headless / locked-down document: the field still positions; nothing to reveal.
  }
}

// S144-U-977: does a childList record add or remove an element? A record whose
// nodes are all text or comment nodes cannot drop a handle or add a mount.
function _recordMovesElements(r) {
  const has = (list) => {
    if (!list) return false;
    for (const n of list) if (n && n.nodeType === 1) return true;
    return false;
  };
  return has(r && r.addedNodes) || has(r && r.removedNodes);
}

function _placeAll() {
  for (const w of _registry()) {
    const el = document.querySelector(w.sel);
    if (!el) continue;
    el.classList.add("ovx-widget");
    el.dataset.ovxId = w.id;
    el.dataset.ovxTier = w.tier;
    // Zone widgets (operator 2026-06-28: the spell/CD panel) are interactive while
    // playing - mark them [data-rc-zone] so the rc-shell makes the window
    // interactive on hover in PASSIVE, no ACTIVE toggle needed. (A/B/C #rn-choices
    // is already a static zone in clickthrough_zones.js.)
    if (w.zone) el.setAttribute("data-rc-zone", "");
    // The drag owns a held widget's position; the drop re-applies it.
    if (_midDrag(el, w.id)) _applyWidth(el, _posFor(w));
    else _applyPos(el, _posFor(w));
    _makeHandle(el, w);
    _makeHideMenu(el, w);
    _makeHotkeyHint(el, w);
    // S144-U-1025: the room widget re-fits its rows the same way, before the
    // frame that would paint a new roster past the cap.
    if (TALL_IDS.has(w.id) || ROOM_IDS.has(w.id)) _watchTall(el, w);
  }
}

// --- Launcher control widget + layout control center -------------------------
// The launcher is a small square (HUD summoner-spell sized) that is ALWAYS
// present and a click-through ZONE (data-rc-zone) - the rc-shell makes the window
// interactive on hover, so it is usable mid-game in PASSIVE without the ACTIVE
// toggle (operator 2026-06-28). Tap it to open the menu; drag it (movement past a
// small threshold) to reposition. Off the square, clicks fall through to the game.
let _menuEl = null;

// Drag-vs-tap on the launcher: a press that does not move past THRESH px is a TAP
// (open/close the menu); a press that does is a DRAG (reposition + persist). We
// cannot reuse _installDrag (it treats every pointerdown as a drag) because the
// launcher must distinguish the two from a single press.
function _installLauncher(el, w, onTap) {
  const THRESH = 4;
  let down = false;
  let moved = false;
  let startX = 0;
  let startY = 0;
  let originX = 0;
  let originY = 0;
  let lscale = 1; // launcher zoom at press time - same item-9 law as _installDrag
  el.addEventListener("pointerdown", (e) => {
    // The OP/SZ sliders + the toggle/reset/done buttons live INSIDE the menu,
    // which is a DOM child of this launcher el - so their pointerdown bubbles
    // here. The handler's e.preventDefault() (below) then blocked the slider's
    // native thumb-drag, so the sliders looked dead (operator 2026-06-29). Let
    // any interactive control handle its own pointer events. The WHOLE menu is
    // excluded, not just its controls: a press on a row gap / label / border
    // armed a launcher drag (the menu region moved instead of the intended
    // panel row) and, un-moved, its release re-fired onTap and toggled the menu
    // shut under the cursor (RM-05 round-2 symptom c).
    if (e.target && e.target.closest &&
        e.target.closest("input, button, select, textarea, .ovx-launcher-menu")) {
      return;
    }
    // The launcher is a click-through ZONE (data-rc-zone), so the rc-shell makes
    // the window interactive whenever the cursor is over it - in PASSIVE too. A
    // pointerdown therefore only lands here when the operator is actually on the
    // square (hover-to-interact), so no ACTIVE-mode gate is needed: the launcher
    // is reachable mid-game without flipping the whole overlay interactive.
    down = true;
    moved = false;
    startX = e.clientX;
    startY = e.clientY;
    const p = _posFor(w);
    // Same effective-origin law as _installDrag: a stale off-field save renders
    // clamped, so the drag must start from the clamped spot or the square
    // teleports / dead-zones on the first move tick (RM-05 round-2 symptom a).
    const z0 = _bodyZoom() || 1;
    const W0 = (window.innerWidth / z0) || 1920;
    const H0 = (window.innerHeight / z0) || 1080;
    const c0 = _clampXY(p.x, p.y, W0, H0);
    originX = c0.x;
    originY = c0.y;
    lscale = Number.isFinite(p.scale) && p.scale > 0 ? p.scale : 1;
    try {
      el.setPointerCapture(e.pointerId);
    } catch (_e) {
      // harmless if the pointer is gone.
    }
    e.preventDefault();
  });
  el.addEventListener("pointermove", (e) => {
    if (!down) return;
    if (!moved && (Math.abs(e.clientX - startX) > THRESH || Math.abs(e.clientY - startY) > THRESH)) {
      moved = true;
      el.classList.add("ovx-dragging");
    }
    if (!moved) return;
    const z = _bodyZoom();
    const H = (window.innerHeight / (z || 1)) || 1080;
    const W = (window.innerWidth / (z || 1)) || 1920;
    // Clamp the launcher too - losing the menu button off-screen would strand the
    // operator with no way to reach panel settings (operator 2026-06-29).
    const c = _clampXY(
      Math.round(originX + (e.clientX - startX) / z),
      Math.round(originY + (e.clientY - startY) / z),
      W, H);
    _layout[w.id] = { ...(_layout[w.id] || {}), x: c.x, y: c.y };
    // _scalePos keeps a zoomed launcher under the cursor (item 9); a no-op at
    // the default scale 1, but a hand-edited layout JSON can carry a scale.
    el.style.left = _scalePos(c.x, lscale) + "px";
    el.style.top = _scalePos(c.y, lscale) + "px";
    _placeMenu();
  });
  const end = (e) => {
    if (!down) return;
    down = false;
    el.classList.remove("ovx-dragging");
    try {
      el.releasePointerCapture(e.pointerId);
    } catch (_e) {
      // already released; harmless.
    }
    if (moved) _persist(); // a real drag settled - save the new position.
    else onTap(); // a tap - toggle the menu.
  };
  el.addEventListener("pointerup", end);
  el.addEventListener("pointercancel", end);
}

// S144-U-1116: where the open menu goes. The square can be dragged anywhere, but
// the menu always hung under it and to its right, so at the right or the bottom
// edge every control was off the window, and the menu is the only in-game way
// back to a hidden panel. It now slides left until it fits, opens above the
// square when it does not fit under it and there is more room above, and scrolls
// inside the room it has. In the default corner nothing changes.
// MENU_GAP is the 7 px the CSS leaves between the square and the menu.
// Both helpers are pure, in window px.
const MENU_GAP = 7;
const MENU_EDGE = 8;

// Above or under the square (box `sq`) for a menu `mh` high, and the room there.
function _menuSide(sq, mh, H, gap = MENU_GAP, edge = MENU_EDGE) {
  const below = H - edge - sq.bottom - gap;
  const above = sq.top - gap - edge;
  const up = mh > below && above > below;
  return { up, room: Math.max(0, up ? above : below) };
}

// How far a menu `mw` wide moves from `left` to stay inside the window.
function _menuShift(left, mw, W, edge = MENU_EDGE) {
  return Math.max(edge, Math.min(left, W - edge - mw)) - left;
}

// Place the open menu for where the square is now. Run on every repaint of the
// menu, every move of the square and every resize.
function _placeMenu() {
  if (!_menuOpen()) return;
  try {
    const menu = _menuEl;
    const p = _posFor(LAUNCHER);
    const z = _bodyZoom();
    const k = z * (Number.isFinite(p.scale) && p.scale > 0 ? p.scale : 1);
    const top = menu.scrollTop;
    menu.style.removeProperty("--ovx-menu-room"); // measure it at its own height
    const sq = menu.parentElement.getBoundingClientRect();
    const at = _menuSide(sq, menu.getBoundingClientRect().height, window.innerHeight,
      MENU_GAP * k, MENU_EDGE * z);
    menu.classList.toggle("ovx-menu-up", at.up);
    menu.style.setProperty("--ovx-menu-room", Math.floor(at.room / k) + "px");
    // The width last: a capped menu grows a scrollbar, which makes it wider.
    const mw = menu.getBoundingClientRect().width;
    menu.style.left = _menuShift(sq.left, mw, window.innerWidth, MENU_EDGE * z) / k + "px";
    if (menu.scrollTop !== top) menu.scrollTop = top;
  } catch (_e) {
    // headless stub: the menu hangs under the square, as the CSS places it.
  }
}

function _setMenu(open) {
  if (!_menuEl) return;
  _menuEl.classList.toggle("ovx-menu-open", !!open);
  // S144-U-764: the launcher's keyboard button says whether its menu is open.
  const btn = _menuEl.parentElement && _menuEl.parentElement.querySelector(".ovx-launcher-icon");
  if (btn) btn.setAttribute("aria-expanded", open ? "true" : "false");
  if (open) _renderMenu(_menuEl);
  else _dropMenuFocus(_menuEl);
}

// RM-2103: closing hides the menu (display:none), so focus that sat on one of its
// buttons (a pointer click on "Done" focuses it) would otherwise stay on a hidden
// element until the browser's fixup at a later frame, and a Space in that window
// would go to the hidden button. The launcher is a plain div (not focusable), so
// there is no opener to hand focus to: drop it now, in the same task. Focus that
// is outside the menu is never touched (same law as _viewMenuClose in main.js).
function _dropMenuFocus(menu) {
  try {
    const ae = document.activeElement;
    if (ae && ae !== document.body && menu.contains(ae) && typeof ae.blur === "function") ae.blur();
  } catch (_e) {
    // additive polish; never break the close over it.
  }
}

function _menuOpen() {
  return !!_menuEl && _menuEl.classList.contains("ovx-menu-open");
}

// The menu's one way out, shared by its Done row and Escape (S144-U-737):
// close it, drop focus that sat on one of its controls (a display:none
// control can take no key, so it is dropped, not moved), and go back to play.
// Back to PASSIVE / click-through: this sent "set-active" until S134, which
// the shell runs as the Ctrl+Shift+A flip TO interactive, so "back to play"
// left a full-screen overlay eating game clicks (and holding focus) for the
// 20 s auto-revert. An rc-shell without "set-passive" drops the unknown
// action (normOverlayAction allow-list), which is still the safe side.
function _closeMenuToPlay() {
  try {
    const a = document.activeElement;
    if (_menuEl && a && _menuEl.contains(a) && typeof a.blur === "function") a.blur();
  } catch (_e) {
    // headless / locked-down document: closing still goes ahead.
  }
  _setMenu(false);
  _shellAction({ action: "set-passive" });
}

// S144-U-737: one Escape closes the open menu through the page's one
// dispatcher (escape_layers.js), as it closes the build-order ring and the
// item card: the press is consumed, so the page's own Escape chain (main.js:
// modal, reply toast, zen) stands down on it, and a shut menu lets it pass.
// Registered once; el() and isOpen() read _menuEl live, so a launcher that a
// re-render re-created is still the one Escape closes.
let _menuEscapeBound = false;

function _bindMenuEscape() {
  if (_menuEscapeBound) return;
  _menuEscapeBound = true;
  try {
    registerEscapeLayer({
      name: "overlay-launcher-menu",
      el: () => _menuEl,
      isOpen: _menuOpen,
      close: _closeMenuToPlay,
    });
  } catch (_e) {
    // a host with no document listeners: the Done row still closes the menu.
  }
}

// --- Menu focus preservation across the _renderMenu rebuild -------------------
// _renderMenu is a REPAINTING HOST: it does `menu.innerHTML = ""` and rebuilds
// every row, so the very control the operator just activated is destroyed under
// them. Activating a toggle (or Reset) with the KEYBOARD therefore dropped
// document.activeElement to <body>, and a keyboard operator had to re-tab from
// the top of a 400+ element document after each of the 10 toggles - i.e. the
// menu was effectively mouse-only. The node cannot be re-found by identity
// (it is gone), so every control carries a STABLE key in data-ovx-ctl and the
// focus is re-established by that key after the rebuild. Same law the sibling
// half already follows in _applySettingsToDom in panels/overlay_ds_controls.js
// ("never clobber a control the operator is currently interacting with").
//
// Keys: "toggle:<widget id>" / "op:<widget id>" / "sz:<widget id>" for the
// per-panel row controls, and the bare "reset" / "done" for the two singletons.
// Widget ids are [a-z0-9-] only (the WIDGETS registry above), so the key is
// always safe inside an attribute selector.
const CTL_ATTR = "data-ovx-ctl";

function _ctlKey(kind, id) {
  return id ? kind + ":" + id : kind;
}

// The range input under an active pointer drag, or null. A rebuild mid-drag
// would destroy the input the browser is tracking, which both kills the drag and
// discards the in-progress value - so _renderMenu declines to repaint until the
// pointer is released. Window-level release tracking (via _winOn/_winOff) because
// the pointer routinely leaves the 42px row before it comes up.
let _menuRangeBusy = null;
// RM-2220: a repaint was declined during the drag, so the drag's end owes it.
let _menuRepaintOwed = false;

// Only the drag's own slider ends it: pressing one slider blurs the one that had
// focus, and that late blur must not end the new drag. The owed repaint waits one
// turn, so the browser has finished the release (or the focus move) that ended
// the drag and the repaint keeps the focus where it landed.
function _endRangeDrag(input) {
  if (_menuRangeBusy !== input) return;
  _menuRangeBusy = null;
  if (!_menuRepaintOwed) return;
  setTimeout(() => {
    if (_menuOpen()) _renderMenu(_menuEl);
  }, 0);
}

function _installRangeBusy(input) {
  try {
    if (typeof input.addEventListener !== "function") return;
    input.addEventListener("pointerdown", () => {
      _menuRangeBusy = input;
      const clear = () => {
        _winOff("pointerup", clear);
        _winOff("pointercancel", clear);
        _endRangeDrag(input);
      };
      _winOn("pointerup", clear);
      _winOn("pointercancel", clear);
    });
    // A keyboard-driven range (arrow keys) never repaints the menu, but a blur
    // is still the honest end of any interaction with it.
    input.addEventListener("blur", () => _endRangeDrag(input));
  } catch (_e) {
    // locked-down node: the rebuild guard degrades to "not busy", which is the
    // pre-existing behaviour and never worse than it.
  }
}

// Snapshot which menu control has focus, keyed stably. Returns null when focus
// is NOT inside this menu - the restore must never STEAL focus from wherever the
// operator actually was. Also carries the menu's scroll offset. Not the range's
// value: every input event is already in _layout, so a captured value that differs
// from the rebuilt one is stale (the panel was reset since) and must not return.
function _captureMenuFocus(menu) {
  try {
    if (!menu || typeof menu.contains !== "function") return null;
    const a = document && document.activeElement;
    if (!a || a === document.body || !menu.contains(a)) return null;
    const key = (a.getAttribute && a.getAttribute(CTL_ATTR)) || "";
    if (!key) return null;
    const st = Number(menu.scrollTop);
    return {
      key,
      scrollTop: Number.isFinite(st) ? st : 0,
    };
  } catch (_e) {
    return null; // headless / locked-down document: nothing to preserve.
  }
}

// Re-establish focus on the rebuilt control that carries the captured key.
// Best-effort in every direction: a missing key, a missing node, a host with no
// focus() and a browser without the preventScroll option all degrade to a no-op
// rather than throwing out of a click handler.
function _restoreMenuFocus(menu, snap) {
  if (!menu || !snap || !snap.key) return;
  try {
    if (typeof menu.querySelector !== "function") return;
    const el = menu.querySelector("[" + CTL_ATTR + '="' + snap.key + '"]');
    if (!el) return;
    if (typeof el.focus !== "function") return;
    try {
      el.focus({ preventScroll: true });
    } catch (_e) {
      el.focus();
    }
    // focus() can scroll the 70vh-capped menu; put it back where it was.
    if (Number.isFinite(snap.scrollTop)) menu.scrollTop = snap.scrollTop;
  } catch (_e) {
    // additive affordance; never break the menu over it.
  }
}

// S144-U-738: ten panel rows each carry an "op" and an "sz" slider, so the
// bare <label> text named twenty sliders "op" / "sz" alike and none said
// which panel it sets. Each slider is named "<panel> opacity (op)" /
// "<panel> size (sz)": the panel first (what tells them apart while
// tabbing), the setting spelled out, the painted word kept for a voice user.
// Both are percents, so the value reads "<n>%"; the input handler re-calls
// this without a name to keep the value text on the live value.
const MENU_HEAD_ID = "ovx-launcher-menu-head";

function _nameMenuSlider(input, name) {
  if (name) input.setAttribute("aria-label", name);
  input.setAttribute("aria-valuetext", String(input.value) + "%");
}

// Build one per-panel control row: a show/hide toggle + an opacity slider + a
// scale slider. Each control mutates only its own _layout field through the
// shared read-side path (_applyPos) + persistence, so they compose cleanly.
function _menuPanelRow(menu, w) {
  const p = _posFor(w);
  const row = document.createElement("div");
  row.className = "ovx-menu-prow";
  row.dataset.ovxTarget = w.id;

  const toggle = document.createElement("button");
  toggle.type = "button";
  toggle.className = "ovx-menu-row ovx-menu-toggle";
  toggle.setAttribute(CTL_ATTR, _ctlKey("toggle", w.id));
  toggle.dataset.on = p.hidden ? "0" : "1";
  // S144-U-738: the button is named by its panel alone and says whether the
  // panel is shown through aria-pressed; the painted "[x] " / "[ ] " box is
  // the same state drawn, so the name leaves it out. One text node, not a
  // box span: the row is a flex box, and a span would be its own flex item
  // whose trailing space is trimmed ("[x]Macro Lead").
  const label = w.label || w.id;
  toggle.setAttribute("aria-pressed", p.hidden ? "false" : "true");
  toggle.setAttribute("aria-label", label);
  toggle.textContent = (p.hidden ? "[ ] " : "[x] ") + label;
  toggle.addEventListener("click", () => {
    _toggleHidden(w);
    _renderMenu(menu); // refresh every row's state
  });
  row.appendChild(toggle);

  // Sliders only matter for a shown panel; render them regardless so toggling
  // back on does not change the row height, but dim them when hidden.
  const sliders = document.createElement("div");
  sliders.className = "ovx-menu-sliders" + (p.hidden ? " ovx-dim" : "");

  const opWrap = document.createElement("label");
  opWrap.className = "ovx-menu-slider";
  opWrap.appendChild(document.createTextNode("op"));
  const op = document.createElement("input");
  op.type = "range";
  op.min = "30"; op.max = "100"; op.step = "5";
  op.value = String(Math.round((p.opacity == null ? 1 : p.opacity) * 100));
  op.setAttribute(CTL_ATTR, _ctlKey("op", w.id));
  _nameMenuSlider(op, label + " opacity (op)");
  op.addEventListener("input", () => {
    _setOpacity(w, Number(op.value) / 100);
    _nameMenuSlider(op);
  });
  _installRangeBusy(op);
  opWrap.appendChild(op);
  sliders.appendChild(opWrap);

  const scWrap = document.createElement("label");
  scWrap.className = "ovx-menu-slider";
  scWrap.appendChild(document.createTextNode("sz"));
  const sc = document.createElement("input");
  sc.type = "range";
  sc.min = "50"; sc.max = "160"; sc.step = "10";
  sc.value = String(Math.round((p.scale == null ? 1 : p.scale) * 100));
  sc.setAttribute(CTL_ATTR, _ctlKey("sz", w.id));
  _nameMenuSlider(sc, label + " size (sz)");
  sc.addEventListener("input", () => {
    _setScale(w, Number(sc.value) / 100);
    _nameMenuSlider(sc);
  });
  _installRangeBusy(sc);
  scWrap.appendChild(sc);
  sliders.appendChild(scWrap);

  row.appendChild(sliders);
  menu.appendChild(row);
}

// Rebuild the menu from CURRENT state each open so every row reflects what is
// actually shown / its live opacity + scale. The coach/build/threat panel-set
// quick-swap is RETIRED (operator 2026-06-28): all panels are accessible and the
// operator manages each one here (hide / reposition / opacity / scale).
function _renderMenu(menu) {
  if (!menu) return;
  // Never repaint out from under a live range drag: it would kill the drag and
  // discard the in-progress value (same law as _applySettingsToDom, above).
  // _endRangeDrag runs the repaint once the drag is over.
  if (_menuRangeBusy) {
    _menuRepaintOwed = true;
    return;
  }
  _menuRepaintOwed = false;
  // Capture BEFORE the repaint - the focused node is about to be destroyed, so
  // only its stable data-ovx-ctl key survives (see _captureMenuFocus).
  const snap = _captureMenuFocus(menu);
  menu.innerHTML = "";
  const head = document.createElement("div");
  head.className = "ovx-menu-head";
  head.id = MENU_HEAD_ID; // names the menu group (S144-U-738)
  // S134 N9: the menu lists the panels of the game on screen - the TFT set in a
  // TFT match, the League set otherwise (QA match 3: a TFT menu offered only
  // SR / ARAM panels).
  const tft = _isTftNow();
  head.textContent = tft ? "TFT PANELS" : "PANELS";
  menu.appendChild(head);

  for (const w of _menuWidgets(tft)) _menuPanelRow(menu, w);

  const reset = document.createElement("button");
  reset.type = "button";
  reset.className = "ovx-menu-row ovx-menu-reset";
  reset.setAttribute(CTL_ATTR, _ctlKey("reset"));
  reset.textContent = "Reset all panels";
  reset.addEventListener("click", resetOverlayLayout); // repaints the open menu
  menu.appendChild(reset);

  const done = document.createElement("button");
  done.type = "button";
  done.className = "ovx-menu-row ovx-menu-done";
  done.setAttribute(CTL_ATTR, _ctlKey("done"));
  done.textContent = "Done (back to play)";
  done.addEventListener("click", _closeMenuToPlay);
  menu.appendChild(done);

  // RC-HOTKEY-HINTS: the overlay keys worth pressing, live, in the one surface
  // opened on purpose (HOTKEY_REFERENCE says which and why). The rc-shell ON/OFF
  // icon is its own window sized to the icon, so its key is here and in its
  // tooltip. Text only, no control: never a focus or hit-target stop.
  const keys = document.createElement("div");
  keys.className = "ovx-menu-hotkeys";
  for (const [action, verb] of HOTKEY_REFERENCE) {
    const row = document.createElement("div");
    row.textContent = hotkeyFor(action) + " " + verb;
    keys.appendChild(row);
  }
  menu.appendChild(keys);
  _placeMenu(); // before the focus restore, which puts the scroll back

  // Re-establish focus on the SAME control (by key, not node identity) so a
  // keyboard operator keeps their place across the rebuild. No-op when focus
  // was outside the menu, so this never steals it.
  _restoreMenuFocus(menu, snap);
}

// Create the launcher mount once (idempotent: returns the existing node on a
// re-render). Mounted as a direct document.body child (outside every view
// section and pane) so its position:fixed is viewport-relative and no view or
// phase wrapper can hide the escape hatch (S144-U-287: an earlier "#am-grid"
// lookup never matched - web/index.html carries only the class am-grid - so
// body was always the real host; the code now says so).
function _ensureLauncher() {
  // best-effort: a locked-down / minimal document (or a host with no appendChild)
  // must never throw into resetOverlayLayout / init - the launcher is additive.
  try {
    let el = document.querySelector(LAUNCHER.sel);
    if (el) {
      _menuEl = (el.querySelector && el.querySelector(".ovx-launcher-menu")) || _menuEl;
      _applyPos(el, _posFor(LAUNCHER));
      _makeHotkeyHint(el, LAUNCHER);
      _placeMenu();
      return el;
    }
    const host = document.body;
    if (!host || typeof host.appendChild !== "function") return null;

    el = document.createElement("div");
    el.id = "w-launcher";
    el.className = "ovx-widget ovx-launcher";
    el.dataset.ovxId = LAUNCHER.id;
    el.dataset.ovxTier = LAUNCHER.tier;
    el.title = "overlay menu - tap to open, drag to move";
    // Click-through ZONE: the rc-shell makes the window interactive on hover over
    // any [data-rc-zone] element, so the launcher (+ its menu, a child) is usable
    // mid-game in PASSIVE without the ACTIVE toggle (operator 2026-06-28).
    el.setAttribute("data-rc-zone", "");

    const icon = document.createElement("div");
    icon.className = "ovx-launcher-icon";
    // three CSS bars (a hamburger glyph drawn in CSS - no non-ASCII source char).
    icon.innerHTML = "<span></span><span></span><span></span>";
    // S144-U-764: the icon fills the square and is the menu's KEYBOARD button
    // (the square itself cannot be one: it holds the menu, and a button's
    // children are presentational, which would hide the menu's named group).
    // The pointer path stays on the square (tap vs drag, _installLauncher).
    icon.setAttribute("role", "button");
    icon.tabIndex = 0;
    icon.setAttribute("aria-label", "Overlay menu");
    icon.setAttribute("aria-controls", "ovx-launcher-menu");
    icon.setAttribute("aria-expanded", "false");
    el.appendChild(icon);

    const menu = document.createElement("div");
    menu.className = "ovx-launcher-menu";
    menu.id = "ovx-launcher-menu";
    // S144-U-738: one named group, its name the head _renderMenu paints
    // ("PANELS" / "TFT PANELS"); the head keeps MENU_HEAD_ID across repaints.
    menu.setAttribute("role", "group");
    menu.setAttribute("aria-labelledby", MENU_HEAD_ID);
    el.appendChild(menu);
    _menuEl = menu;

    host.appendChild(el);
    _applyPos(el, _posFor(LAUNCHER));
    _makeHotkeyHint(el, LAUNCHER);
    _installLauncher(el, LAUNCHER, () => _setMenu(!menu.classList.contains("ovx-menu-open")));
    // Enter / Space on the button toggle the menu, as a tap on the square does.
    icon.addEventListener("keydown", (e) => {
      if (e.key !== "Enter" && e.key !== " ") return;
      e.preventDefault();
      if (!e.repeat) _setMenu(!menu.classList.contains("ovx-menu-open"));
    });
    _bindMenuEscape();
    return el;
  } catch (_e) {
    return null; // additive widget; never break the field over it.
  }
}

// Re-run the place pass now (idempotent). lib/overlay_tft.js calls it right
// after it creates a mount or flips the game family, so a new widget is
// positioned before it is un-hidden and the field never shows the wrong set
// for a frame. No-op until initOverlayLayout ran (plain dashboard / tests).
export function placeOverlayField() {
  if (!_inited) return false;
  try {
    _placeAll();
    _ensureLauncher();
  } catch (_e) {
    return false; // additive; never break a state render over placement.
  }
  return true;
}

// Register one widget at runtime (the TFT-14 planner hook rides this through
// overlay_tft.js registerTftOverlayPanel). Same entry shape as the registries:
// { id: "w-...", sel, x, y, label, w?, tier?, game? }. A malformed entry or an
// id owned by a built-in registry is refused (false); re-registering an extra
// id replaces it. Placed immediately once the field exists.
export function registerOverlayWidget(entry) {
  const e = entry && typeof entry === "object" && !Array.isArray(entry) ? entry : null;
  if (!e) return false;
  if (typeof e.id !== "string" || !/^w-[a-z0-9-]+$/.test(e.id)) return false;
  if (typeof e.sel !== "string" || !e.sel.trim()) return false;
  if (!Number.isFinite(e.x) || !Number.isFinite(e.y)) return false;
  if (WIDGETS.concat(TFT_WIDGETS, [LAUNCHER]).some((w) => w.id === e.id)) return false;
  const clean = {
    id: e.id,
    sel: e.sel,
    x: Math.round(e.x),
    y: Math.round(e.y),
    tier: typeof e.tier === "string" && e.tier ? e.tier : "ambient",
    label: typeof e.label === "string" && e.label ? e.label : e.id,
  };
  if (Number.isFinite(e.w) && e.w > 0) clean.w = Math.round(e.w);
  if (e.game === "tft" || e.game === "*") clean.game = e.game;
  // RC-HOTKEY-HINTS: a registered widget with controls (the TFT-14 planner) names
  // the binding its reminder shows; an unknown action is dropped, no reminder.
  if (Object.prototype.hasOwnProperty.call(HOTKEY_DEFAULTS, e.hotkey)) clean.hotkey = e.hotkey;
  const i = _extraWidgets.findIndex((w) => w.id === clean.id);
  if (i >= 0) _extraWidgets[i] = clean;
  else _extraWidgets.push(clean);
  placeOverlayField();
  return true;
}

export function initOverlayLayout() {
  if (document.body.dataset.shell !== "overlay") return;
  _inited = true;
  _layout = _readLayout();

  // Expose the field reset so the rc-shell Alt+Shift+R global hotkey can call it
  // over executeJavaScript (the overlay is click-through during play, so a
  // page-level keydown never fires - the OS-level hotkey is the only path). The
  // doctrine section 3 reset clears both stores + re-places at the defaults.
  try {
    window.__rcOverlayReset = resetOverlayLayout;
  } catch (_e) {
    // window may be locked down in a headless context; the export still works.
  }

  // RC-HOTKEY-HINTS: the shell is the binding authority. The fallback map paints
  // first; a reply re-places so the hints and an open menu show the live keys.
  hydrateOverlayHotkeys().then((took) => {
    if (!took) return;
    placeOverlayField();
    if (_menuEl && _menuEl.classList.contains("ovx-menu-open")) _renderMenu(_menuEl);
  });

  // Seed from the rc-shell on-disk mirror when localStorage is empty + the
  // bridge is present (durable across a localStorage wipe), then place.
  if (
    Object.keys(_layout).length === 0 &&
    window.rcShell &&
    typeof window.rcShell.getWidgetLayout === "function"
  ) {
    Promise.resolve(window.rcShell.getWidgetLayout())
      .then((s) => {
        if (s && typeof s === "object") {
          _layout = s;
          try {
            localStorage.setItem(LS_KEY, JSON.stringify(_layout));
          } catch (_e) {
            // best-effort mirror.
          }
        }
      })
      .catch(() => {})
      .finally(() => {
        _placeAll();
        _ensureLauncher();
        _markFieldReady(); // first pass done -> reveal the gated field
      });
  } else {
    _placeAll();
    _ensureLauncher();
    _markFieldReady(); // first pass done -> reveal the gated field
  }

  // The body zoom can change with the window (ovscale); re-apply on resize so
  // the design-px positions keep their on-screen anchor.
  window.addEventListener("resize", () => {
    for (const w of _registry()) {
      const el = document.querySelector(w.sel);
      if (el && !_midDrag(el, w.id)) _applyPos(el, _posFor(w));
    }
    _ensureLauncher(); // S144-U-1116: not in the registry, so it was left off-screen
  });

  // S134 N9: a game-family switch (body data-ovx-game from overlay_tft.js, or
  // the data-mode fallback) re-places the field so the right set shows, and
  // repaints an open menu so it lists that game's panels.
  try {
    const gameMo = new MutationObserver(() => {
      _placeAll();
      if (_menuEl && _menuEl.classList.contains("ovx-menu-open")) _renderMenu(_menuEl);
    });
    gameMo.observe(document.body, {
      attributes: true,
      attributeFilter: ["data-ovx-game", "data-mode", "data-ovx-phase"],
    });
  } catch (_e) {
    // no MutationObserver (headless stub): overlay_tft's placeOverlayField call
    // still re-places on every flip it makes.
  }

  // Survive re-renders. Some renderers rebuild a mount's OWN contents (e.g.
  // #rn-lead / #rn-choices / #rn-callouts `innerHTML`), dropping our handle (and
  // any hotkey hint) CHILD; the node and its .ovx-widget class stay. A debounced
  // observer re-runs the idempotent _placeAll to re-attach them. The
  // observer disconnects around its own DOM writes so handle-appends do not
  // re-trigger it (no feedback loop).
  // S144-U-977: only an ELEMENT added or removed can drop a handle or bring a
  // late mount, so a text-only record (a staleness "3s" -> "4s" label, the
  // heartbeat line) schedules no pass. Measured: those ticks re-ran the whole
  // pass about twice a second, re-stamping every widget with the same values
  // and reading layout back. A size change from new words on a tall widget is
  // refit by its own _watchTall observers.
  let reTimer = 0;
  const mo = new MutationObserver((recs) => {
    if (reTimer || !recs.some(_recordMovesElements)) return;
    reTimer = setTimeout(() => {
      reTimer = 0;
      mo.disconnect();
      _placeAll();
      _ensureLauncher(); // re-create the launcher if a re-render dropped it
      mo.observe(document.body, { childList: true, subtree: true });
    }, 150);
  });
  mo.observe(document.body, { childList: true, subtree: true });
}

// Reset the field to the section-4 defaults (clears both stores). Wired to a
// future Alt+Shift+R rc-shell hotkey; exported now for tests + a settings hook.
export function resetOverlayLayout() {
  _layout = {};
  try {
    localStorage.removeItem(LS_KEY);
  } catch (_e) {
    // best-effort.
  }
  _placeAll();
  _ensureLauncher(); // restore the launcher to its default corner + keep it shown
  _persist();
  if (_menuOpen()) _renderMenu(_menuEl); // an open menu shows the reset values at once
}

// Exported for unit tests (pure helpers + the registry + the hide-affordance
// seams). _setLayout lets a test drive the module's internal layout state so the
// contextmenu + reset behavior can be exercised without a real rc-shell bridge.
export const _internals = {
  WIDGETS,
  TFT_WIDGETS,
  _registry,
  _isTftNow,
  _phaseNow,
  _inGame,
  _menuWidgets,
  _extraWidgets,
  LAUNCHER,
  PANEL_SETS,
  TALL_IDS,
  TALL_FLOOR_GAP,
  TALL_MIN_H,
  _tallFloorTop,
  ROOM_IDS,
  _roomBelow,
  _fitTight,
  _fitDropGroups,
  _dropOrder,
  _dropsFirstAt,
  _giveBackOrder,
  _overflows,
  _watchTall,
  _tallTargets,
  _tallWatch,
  _midDrag,
  _clampXY,
  _effectiveXY,
  _menuSide,
  _menuShift,
  _fitDefault,
  MIN_VISIBLE,
  LS_KEY,
  _posFor,
  _floorDefault,
  _readLayout,
  _isActiveMode,
  _hideWidget,
  _setHidden,
  _toggleHidden,
  _setOpacity,
  _setScale,
  _shellAction,
  _ensureLauncher,
  _renderMenu,
  CTL_ATTR,
  _ctlKey,
  _captureMenuFocus,
  _restoreMenuFocus,
  _installHideMenu,
  _makeHandle,
  _makeHotkeyHint,
  _persist,
  _applyPos,
  _recordMovesElements,
  _getLayout: () => _layout,
  _setLayout: (o) => {
    _layout = o && typeof o === "object" ? o : {};
  },
};
