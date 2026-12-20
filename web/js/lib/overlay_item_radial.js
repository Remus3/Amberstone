// WP-D2 (OVERLAY_BUILD_MASTER_PLAN Section D): right-click radial 5-action menu
// for build-module item icons. A singleton ring lives on <html> (dodging the
// dashboard body `zoom`, the <html>-mount trick in champ_select.js) with five data-action
// wedges on the Kurtenbach layout: N=Build-Earlier, E=Build-Later, S=Defer-Once,
// W=Keep on the high-accuracy cardinal axes, center=Silence (so a sloppy flick
// cannot mute by accident). Each wedge writes the per-item override store
// (item_overrides.js); the onAction callback re-renders the LIVE row so the
// reorder shows immediately. D3 makes the server replan honor the overrides.
//
// Coexistence: the icon contextmenu preventDefault + stopPropagation so the
// radial neither dismisses the overlay (the ACTIVE hide-menu in overlay_layout.js)
// nor cycles the META archetype (active_match.js _cycleMeta on the META strip).

//
// S144-U-361 keyboard path: an icon wired here is a focusable menu button
// (tabindex 0, role button, aria-haspopup menu, data-radial-item = its item
// id). Enter, Space, the ContextMenu key or Shift+F10 open the ring centred
// on the icon with focus on EARLY; the arrow keys move to the wedge on that
// side (Up EARLY, Right LATE, Down DEFER, Left KEEP), Tab / Shift+Tab walk
// all five and wrap, Enter / Space act, Escape closes (one Escape layer,
// escape_layers.js). A ring opened from the keyboard hands focus back to the
// icon when it closes - to the SAME item's icon in the rebuilt row after a
// wedge action repaints the pane, else the icon now at the same position.
// A ring opened by a right-click never moves focus. radialFocusKey /
// restoreRadialFocus carry a focused icon across the BUILD pane's own
// repaint (active_match.js _renderAmBuildBody).
//
// S144-U-366: opening the ring announces it (escape_layers.js layerOpened
// "item-radial"), so the item card (overlay_tooltip.js) hides at once and
// shows nothing while the ring is open. Pin:
// tests/snapshot_panels/test_item_tooltip_under_ring.py.
//
// S144-U-367: a BUILD-pane repaint under an open ring builds every icon anew
// with aria-expanded "false"; the pane then calls syncRadialAnchor, which
// hands the ring the new icon of its own item (never the icon now at its old
// position: another item) and marks it "true". Pin:
// tests/snapshot_panels/test_item_radial_expanded_across_repaint.py.
//
// S144-T-3000..3002: the ring is placed in screen px at every overlay scale,
// a held opening key never presses a wedge, and a repaint hook that throws
// still closes the ring. Pin:
// tests/snapshot_panels/test_item_radial_true_audit_s144t3000.py.

import {
  buildEarlier, buildLater, deferItem, keepItem, silenceItem,
} from "./item_overrides.js";
import { layerOpened, registerEscapeLayer, trapIndex } from "./escape_layers.js";

// Kurtenbach cardinal layout (master plan WP-D2): N=Build-Earlier, E=Build-Later,
// S=Defer-Once, W=Keep on the 4 high-accuracy cardinal axes; Silence on the
// center so a sloppy flick cannot mute by accident. ``name`` is the wedge's
// accessible name: it starts with the visible word (label in name) and says
// what the wedge does; ``key`` is the arrow key that reaches it.
const _WEDGES = [
  { action: "earlier", label: "EARLY", key: "ArrowUp",    name: "Early - build this item sooner",
    pos: "top:6px;left:50%;transform:translateX(-50%);" },
  { action: "later",   label: "LATE",  key: "ArrowRight", name: "Late - build this item later",
    pos: "right:6px;top:50%;transform:translateY(-50%);" },
  { action: "defer",   label: "DEFER", key: "ArrowDown",  name: "Defer - move this item to the back once",
    pos: "bottom:6px;left:50%;transform:translateX(-50%);" },
  { action: "keep",    label: "KEEP",  key: "ArrowLeft",  name: "Keep - lock this item in the plan, or unlock it",
    pos: "left:6px;top:50%;transform:translateY(-50%);" },
  // center=Silence is a COMPACT dead-center hub (see _wedgeCss `center`): the four
  // cardinal wedges are ~68px wide, so in the old 140px ring the centered MUTE
  // (also ~68px) overlapped KEEP (left) and LATE (right) horizontally. The ring is
  // now 210px wide + MUTE is a 44px circular chip, so the hub clears the side
  // wedges on both flanks while staying dead-center off the high-accuracy axes.
  { action: "silence", label: "MUTE",  name: "Mute - stop suggesting this item, or unmute it",
    pos: "top:50%;left:50%;transform:translate(-50%,-50%);", center: true },
];

const _KEY_ACTION = {};
_WEDGES.forEach((w) => { if (w.key) _KEY_ACTION[w.key] = w.action; });

const _ACTION_FN = {
  earlier: buildEarlier, later: buildLater, defer: deferItem,
  keep: keepItem, silence: silenceItem,
};

let _radial = null;
let _onAction = null;     // re-render hook bound at open time
let _curId = null;        // the item the open radial acts on
let _kb = false;          // S144-U-361: opened from the keyboard
let _anchor = null;       // the icon that opened it
let _anchorKey = null;    // that icon's radialFocusKey, read at open time

function _bodyZoom() {
  const z = parseFloat(getComputedStyle(document.body).zoom);
  return Number.isFinite(z) && z > 0 ? z : 1;
}

// S144-U-600: the ring's label size. --fs-ov-chip (13px) is set only under
// the overlay shell (RM-139), so on the dashboard the labels fall back to the
// --fs-xs floor token, not to a literal 13px under it. The ring box and the
// hub are max(<px floor>, <em>) of that size: at the overlay's 13px every
// max() resolves to its px floor (210x160 ring, 44px hub, unchanged), at the
// dashboard's 16px the ring is 224x176 with a 54px hub so "MUTE" fits it.
const _FS = "var(--fs-ov-chip,var(--fs-xs,16px))";
const _HUB = "max(44px,3.375em)";

function _wedgeCss(pos, center) {
  const base = [
    "position:absolute", pos,
    "border-radius:6px",
    "background:rgba(20,24,32,0.97)", "border:1px solid #2a2f3a",
    "box-shadow:0 4px 12px rgba(0,0,0,0.55)",
    "color:#e6e8ee", "font-weight:700",
    "letter-spacing:0.04em", "text-align:center", "cursor:pointer",
  ];
  if (center) {
    // Compact dead-center MUTE target: a tight 44px circular chip, smaller than
    // the ~68px cardinal wedges so it never overlaps KEEP (left) / LATE (right).
    // Reads as the ring hub; the >=44px diameter still clears the touch/flick
    // target floor. Round-border + centered glyph, no min-width/padding growth.
    // S144-U-600: 44px is the floor; at the dashboard's 16px labels the hub is
    // 3.375em (54px) so "MUTE" fits inside the circle.
    base.push(
      `width:${_HUB}`, `height:${_HUB}`, "padding:0", "box-sizing:border-box",
      "display:flex", "align-items:center", "justify-content:center",
      "border-radius:50%", `font-size:${_FS}`,
    );
  } else {
    // Cardinal wedges: flex-center the label in a >=44px-tall pill so each clears
    // the --hit-min 42px tap/flick-target floor (tokens.css) - the old 5px/7px
    // padding left them ~27px tall, below the floor. Matches the 44px MUTE hub.
    base.push(
      "min-width:52px", "min-height:44px", "padding:4px 9px", "box-sizing:border-box",
      "display:flex", "align-items:center", "justify-content:center",
      `font-size:${_FS}`,
    );
  }
  return base.join(";") + ";";
}

function _ensureRadial() {
  if (_radial) return _radial;
  _radial = document.createElement("div");
  _radial.id = "rc-item-radial";
  // data-rc-zone keeps the in-game overlay (rc-shell click-through) interactive
  // while the cursor is over the open ring, so the wedge clicks land instead of
  // passing through to the game (clickthrough_zones.js ZONE_SELECTOR).
  _radial.setAttribute("data-rc-zone", "");
  // 210x160 ring (was 140x140): widened so the four cardinal wedges + the compact
  // central MUTE hub separate on the horizontal axis (the old 140px box overlapped
  // KEEP/MUTE/LATE), and taller so the now-44px-tall EARLY/MUTE/DEFER wedges keep
  // an 8px vertical gap on the N/S axis. _open() render-then-measures
  // box.width/height, so the viewport clamp + _bodyZoom() adapt to the new size
  // with no other change. S144-U-600: the box grows with the label size
  // from that 210x160 floor (see _FS).
  _radial.style.cssText = [
    "position:fixed", "z-index:2147483601", `font-size:${_FS}`,
    "width:max(210px,14em)", "height:max(160px,11em)",
    "visibility:hidden", "left:0", "top:0",
  ].join(";") + ";";
  // S144-U-361: a menu of five menuitems, named per item at open time.
  _radial.setAttribute("role", "menu");
  _WEDGES.forEach((w) => {
    const b = document.createElement("button");
    b.type = "button";
    b.className = "rc-radial-wedge";
    b.setAttribute("data-action", w.action);
    b.setAttribute("role", "menuitem");
    b.setAttribute("aria-label", w.name);
    b.textContent = w.label;
    b.style.cssText = _wedgeCss(w.pos, w.center);
    _radial.appendChild(b);
  });
  // Delegated wedge click: route to the store setter, re-render, close.
  _radial.addEventListener("click", (e) => {
    const btn = e.target.closest(".rc-radial-wedge");
    if (!btn) return;
    e.stopPropagation();
    const action = btn.getAttribute("data-action");
    const fn = _ACTION_FN[action];
    // S144-T-3002: a repaint hook that throws still closes the ring; the
    // error goes on to the page's error handler.
    try {
      if (fn && _curId != null) fn(_curId);
      if (typeof _onAction === "function") _onAction(action, _curId);
    } finally {
      _close(true);
    }
  });
  // S144-U-361: arrows go to the wedge on that side, Tab walks the five and
  // wraps (focus never leaves an open ring for the page behind it).
  _radial.addEventListener("keydown", (e) => {
    // S144-T-3001: the auto-repeat of a held Enter / Space is never a press
    // (the key that opened the ring is still down when EARLY takes focus).
    if (e.repeat && (e.key === "Enter" || e.key === " ")) {
      e.preventDefault();
      e.stopPropagation();
      return;
    }
    if (e.ctrlKey || e.altKey || e.metaKey) return;
    const wedges = Array.from(_radial.querySelectorAll(".rc-radial-wedge"));
    let target = null;
    if (e.key === "Tab") {
      const i = trapIndex(wedges.length, wedges.indexOf(document.activeElement), e.shiftKey);
      target = i >= 0 ? wedges[i] : null;
    } else if (_KEY_ACTION[e.key]) {
      target = _radial.querySelector(`.rc-radial-wedge[data-action="${_KEY_ACTION[e.key]}"]`);
    } else {
      return;
    }
    e.preventDefault();
    e.stopPropagation();
    if (target) target.focus({ preventScroll: true });
  });
  // S144-U-361: the ContextMenu key that opened the ring raises its
  // contextmenu event on the wedge that now holds focus, and a right-click on
  // the ring lands here too: never the browser's own menu over the ring, and
  // never the overlay's hide menu behind it.
  _radial.addEventListener("contextmenu", (e) => {
    e.preventDefault();
    e.stopPropagation();
  });
  document.documentElement.appendChild(_radial);
  // Outside-click dismiss (the radial itself stops its own clicks above).
  document.addEventListener("click", () => { if (_isOpen()) _close(false); });
  // One Escape closes the ring (the topmost open layer); dismiss() is the
  // view-change close, which never moves focus. S144-U-363: the ring is on
  // <html> and keeps its box on every view, so its anchor (the icon) is what
  // tells a view change it was left behind.
  registerEscapeLayer({
    name: "item-radial",
    el: () => _radial,
    isOpen: _isOpen,
    close: () => _close(true),
    dismiss: () => _close(false),
    anchor: _liveAnchor,
  });
  return _radial;
}

function _isOpen() { return !!_radial && _radial.style.visibility === "visible"; }

// S144-U-363: the icon the open ring hangs off - the one that opened it
// while it is in the page, else (a BUILD-pane repaint replaced it) the same
// item's icon or the one now at its position, as restoreRadialFocus picks;
// null when no radial icon is left. escape_layers.js reads it as the ring's
// anchor(), so leaving Active Match (the icon loses its box) closes the ring
// and a repaint on the same view does not.
function _liveAnchor() {
  if (_anchor && _anchor.isConnected) return _anchor;
  if (!_anchorKey || typeof document === "undefined") return null;
  const els = Array.from(document.querySelectorAll(_RADIAL_SEL));
  const i = radialRestoreIndex(els.map((el) => el.getAttribute("data-radial-item")), _anchorKey);
  return i >= 0 ? els[i] : null;
}

// Hide the ring. ``restore``: a ring opened from the keyboard hands focus
// back to its icon - the same node when it is still in the page, else (a
// wedge action rebuilt the row) the same item's icon or the one now at its
// position. A right-click ring (``_kb`` false) never moves focus.
// S144-U-363: focus left on a wedge of the hidden ring is dropped (blur, to
// <body>; it is moved nowhere). A hidden wedge still has a box, so the view
// change's stranded-focus blur (main.js _viewDropStrandedFocus) passed it by
// and Enter still worked the ring over the next view.
function _close(restore) {
  if (!_radial) return;
  const wasOpen = _isOpen();
  _radial.style.visibility = "hidden";
  if (_anchor && _anchor.isConnected) _anchor.setAttribute("aria-expanded", "false");
  if (wasOpen && restore && _kb) {
    if (_anchor && _anchor.isConnected) _anchor.focus({ preventScroll: true });
    else if (_anchorKey) restoreRadialFocus(document, _anchorKey);
  }
  const ae = document.activeElement;
  if (wasOpen && ae && _radial.contains(ae) && typeof ae.blur === "function") ae.blur();
  _kb = false;
  _anchor = null;
  _anchorKey = null;
}

function _open(clientX, clientY, itemId, onAction, anchorEl, kb) {
  const r = _ensureRadial();
  if (_anchor && _anchor !== anchorEl && _anchor.isConnected) {
    _anchor.setAttribute("aria-expanded", "false");
  }
  _curId = itemId;
  _onAction = onAction;
  _kb = !!kb;
  _anchor = anchorEl || null;
  _anchorKey = anchorEl ? _keyOf(anchorEl, document) : null;
  const nm = anchorEl ? anchorEl.getAttribute("data-radial-name") : "";
  r.setAttribute("aria-label", nm ? `${nm} build order` : "Item build order");
  if (anchorEl) anchorEl.setAttribute("aria-expanded", "true");
  const z = _bodyZoom();
  r.style.zoom = String(z);
  r.style.visibility = "hidden";
  // Render-then-measure: center the ring on the cursor, clamp to the viewport.
  const box = r.getBoundingClientRect();
  const vw = window.innerWidth;
  const vh = window.innerHeight;
  let left = clientX - box.width / 2;
  let top = clientY - box.height / 2;
  left = Math.max(6, Math.min(left, vw - box.width - 6));
  top = Math.max(6, Math.min(top, vh - box.height - 6));
  // S144-T-3000: box / clientX / vw are screen px, but the ring's own zoom
  // multiplies its left / top, so divide by it (as overlay_tooltip.js _place).
  r.style.left = Math.round(left / z) + "px";
  r.style.top = Math.round(top / z) + "px";
  r.style.visibility = "visible";
  // S144-U-366: the item card stands down while the ring is open.
  layerOpened("item-radial");
  if (_kb) {
    const first = r.querySelector('.rc-radial-wedge[data-action="earlier"]');
    if (first) first.focus({ preventScroll: true });
  }
}

const _RADIAL_SEL = "[data-radial-item]";

function _keyOf(el, scope) {
  const all = Array.from((scope || document).querySelectorAll(_RADIAL_SEL));
  return { id: el.getAttribute("data-radial-item"), index: Math.max(0, all.indexOf(el)) };
}

// S144-U-361: the focused radial icon's key ({ id, index } - its item id and
// its position among the radial icons under ``root``), or null when focus is
// on anything else, so a repaint never moves focus that was not on an icon.
export function radialFocusKey(root, doc) {
  const d = doc || (typeof document !== "undefined" ? document : null);
  const ae = d ? d.activeElement : null;
  if (!root || !ae || !ae.hasAttribute || !ae.hasAttribute("data-radial-item")) return null;
  if (!root.contains(ae)) return null;
  return _keyOf(ae, root);
}

// Pure: which of ``ids`` (the radial icons' item ids, in order) a key lands
// on - the same id first, else the same position clamped to the last; -1 for
// no key or no icons.
export function radialRestoreIndex(ids, key) {
  if (!key || !Array.isArray(ids) || !ids.length) return -1;
  const same = ids.indexOf(String(key.id));
  if (same >= 0) return same;
  const i = Number.isInteger(key.index) ? key.index : 0;
  return Math.min(Math.max(0, i), ids.length - 1);
}

// Focus the icon a key lands on under ``root`` (no scroll); a no-op for a
// null key or a row with no radial icons.
export function restoreRadialFocus(root, key) {
  if (!root || !key) return;
  const els = Array.from(root.querySelectorAll(_RADIAL_SEL));
  const i = radialRestoreIndex(els.map((el) => el.getAttribute("data-radial-item")), key);
  if (i >= 0) els[i].focus({ preventScroll: true });
}

// S144-U-367: after the BUILD pane repaints under an open ring, the icon of
// the ring's item under ``root`` becomes its anchor and says aria-expanded
// "true" (installItemRadial built it "false"), so the close resets it and a
// keyboard close focuses it. Only the SAME item's icon: when the item left
// the row no icon claims the ring, and the close falls back by position as
// before. A no-op while the ring is shut or its anchor is still in the page.
export function syncRadialAnchor(root) {
  if (!root || !_isOpen() || !_anchorKey) return;
  if (_anchor && _anchor.isConnected) return;
  const id = String(_anchorKey.id);
  const el = Array.from(root.querySelectorAll(_RADIAL_SEL))
    .find((e) => e.getAttribute("data-radial-item") === id);
  if (!el) return;
  _anchor = el;
  _anchorKey = _keyOf(el, document);
  el.setAttribute("aria-expanded", "true");
}

// Wire the radial onto one build-module icon cell. onAction(action, itemId) is
// the re-render hook the caller passes (clears the build sig + repaints).
// ``label`` (S144-U-361) is the icon's accessible name ("Infinity Edge, +120
// dps, next buy"); ``itemName`` names the ring when it opens.
export function installItemRadial(anchorEl, itemId, onAction, label, itemName) {
  if (!anchorEl) return;
  anchorEl.setAttribute("data-radial-item", String(itemId));
  anchorEl.setAttribute("data-radial-name", String(itemName || label || ""));
  anchorEl.tabIndex = 0;
  anchorEl.setAttribute("role", "button");
  anchorEl.setAttribute("aria-haspopup", "menu");
  anchorEl.setAttribute("aria-expanded", "false");
  if (label) anchorEl.setAttribute("aria-label", `${label}, build order options`);
  anchorEl.addEventListener("contextmenu", (e) => {
    // preventDefault + stopPropagation: do not hide the overlay (ACTIVE
    // _installHideMenu) and do not bubble to the META strip's _cycleMeta.
    e.preventDefault();
    e.stopPropagation();
    // A keyboard open already showed the ring for this icon: keep it as is.
    // (Chromium aims the ContextMenu key's event at the focused wedge, which
    // the ring's own listener cancels; an engine aiming it at the icon
    // lands here.)
    if (_isOpen() && _kb && _anchor === anchorEl) return;
    _open(e.clientX, e.clientY, itemId, onAction, anchorEl, false);
  });
  anchorEl.addEventListener("keydown", (e) => {
    if (e.target !== anchorEl || e.ctrlKey || e.altKey || e.metaKey) return;
    const k = e.key;
    const opens = k === "Enter" || k === " " || k === "ContextMenu"
      || (k === "F10" && e.shiftKey);
    if (!opens || (e.shiftKey && k !== "F10")) return;
    e.preventDefault();
    e.stopPropagation();
    // S144-T-3001: an Enter still held from a wedge press lands here when the
    // ring hands focus back; only a fresh press opens it again.
    if (e.repeat) return;
    const b = anchorEl.getBoundingClientRect();
    _open(b.left + b.width / 2, b.top + b.height / 2, itemId, onAction, anchorEl, true);
  });
}
