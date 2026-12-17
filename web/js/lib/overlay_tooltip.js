// WP-D1 (OVERLAY_BUILD_MASTER_PLAN Section D): hover tooltip for build-module
// item icons. A single tip element lives on <html> (dodging the dashboard body
// `zoom`, mirroring the <html>-mount trick in champ_select.js). It
// shows an item's name + stats + passive - pulled from the /api/dictionary/items
// dict already loaded by items_index.js (ITEM_DETAILS) - after the cursor
// settles, anchored toward the screen edge so it never covers the play area.
//
// Doctrine (master plan WP-D1): show 300-500ms after the cursor settles;
// immediate (<=100ms) hover highlight; ~0.5s hide grace; pointer-events:none so
// the tip never traps the cursor / never shows with nothing beneath it. Tier-1
// (overlay-only), no server dependency. The page had only native `title=` attrs
// before this.
//
// S144-U-362 (WCAG 1.4.13): keyboard focus shows the card too. A LIVE-row
// icon is a Tab stop (S144-U-361); :focus-visible on it shows its card after
// the same SHOW_DELAY settle. A pointer click that focuses the icon is not a
// keyboard focus, so a clicked icon never strands a card. While shown the
// card is role tooltip and its icon names it in aria-describedby (dropped
// when the card hides or moves to another icon). Blur hides it at once
// unless the pointer is still on the icon; the pointer leaving keeps it
// while the icon holds keyboard focus, and a pointer that brushed another
// icon hands the card back to the focused one when it leaves. One Escape
// hides it without moving focus (an escape_layers.js layer, so the press
// is consumed). Pin:
// tests/snapshot_panels/test_item_tooltip_keyboard.py.
//
// S144-U-365: an Escape that no layer took cancels a PENDING show (one
// pressed inside the SHOW_DELAY settle): the card never appears for that
// trigger, and the press is not consumed, since a card that is not on
// screen does not outrank what is. Only a new trigger (the next focus, or
// the pointer leaving and re-entering) arms the card again. An Escape a
// layer took is left alone: the ring's close hands focus back to its icon,
// which re-arms the card on purpose. Pin:
// tests/snapshot_panels/test_item_tooltip_escape_pending.py.
//
// S144-U-366: a layer that opens over the card stands it down. The
// build-order ring announces its open (escape_layers.js layerOpened); a shown
// card hides at once (its icon drops aria-describedby) and a pending show is
// cancelled. While an announcing layer is still open no card shows (a settle
// that ends under the open ring is dropped, not deferred). After the ring
// closes only a new trigger shows the card: the keyboard close's focus
// hand-back to the icon, or the next hover. Pin:
// tests/snapshot_panels/test_item_tooltip_under_ring.py.
//
// S144-U-447: a card already up when the items dictionary lands
// (items_index.js rc:recipes-ready) repaints in place with its item's stats
// and passive. The S144-U-446 retry request starts on the card's arm and
// lands after the card is up, so the card in front of the user kept its
// name-only body until the pointer left and came back. Only a VISIBLE card
// whose icon is still in the page repaints, and only when the dictionary
// now holds its item; a hidden or pending card is left alone (a pending one
// reads the dictionary when it shows). The repaint keeps the card's icon,
// its aria-describedby and its timers. Pin:
// tests/snapshot_panels/test_item_card_repaint_on_dict_land.py.
//
// S144-U-751: a BUILD pane repaint (active_match.js _renderAmBuildBody, e.g.
// the S144-U-607 repaint on that same rc:recipes-ready) rebuilds every icon,
// so the card's icon left the page while the card stayed up: no icon named
// it in aria-describedby until the pointer's next move re-armed the new icon
// 350 ms later. The pane now keys the card's icon before its wipe
// (itemTipKey: the item id and which of that id's icons in the pane) and
// hands the card to the rebuilt icon after it (syncItemTipAnchor): the card
// stays up in place, the new icon names it, and its hide grace keeps
// running. A pending show follows to the new icon. When the item left the
// pane the card hides, never stranded over an icon that is gone. A keyboard
// card is not hidden by the blur Chrome fires as the repaint removes its
// focused icon: that blur's hide waits for the running task, so the focus
// hand-back and the card hand-over land first. Pin:
// tests/snapshot_panels/test_item_card_follows_repaint_s144u751.py.

import { ITEM_DETAILS, ensureItemDict, parseItemTooltip } from "./items_index.js";
import { isLayerOpen, onLayerOpen, registerEscapeLayer } from "./escape_layers.js";

const SHOW_DELAY = 350;   // ms after the cursor settles on an icon (300-500 band)
const HIDE_GRACE = 500;   // ms grace before the tip hides on mouseleave (~0.5s)
const EDGE_GAP = 10;      // px gap between icon / viewport edge and the tip

let _tip = null;          // the singleton tip element (on <html>)
let _showT = 0;           // pending show timer
let _hideT = 0;           // pending hide timer
let _owner = null;        // the icon whose card is shown or pending
let _shownFor = null;     // the icon whose content the card holds while visible
let _shownId = null;      // S144-U-447: the item id of that content
let _shownNote = "";      // S144-U-598: the note line of that content
let _kb = null;           // { el, id, name, note }: the icon holding keyboard focus
const _over = new Set();  // S144-U-366: names of layers that announced an open
const _args = new WeakMap();  // S144-U-751: icon -> { id, name, note } it was wired with
const _TIP_SEL = "[data-item-tip]";

// Match overlay_layout._bodyZoom: the dashboard body carries a `zoom` (base.css)
// and a position:fixed tip on <html> must scale to match its visual size.
function _bodyZoom() {
  const z = parseFloat(getComputedStyle(document.body).zoom);
  return Number.isFinite(z) && z > 0 ? z : 1;
}

function _ensureTip() {
  if (_tip) return _tip;
  _tip = document.createElement("div");
  _tip.id = "rc-item-tip";
  // Inline-styled (house style): opaque card, above everything, inert. The
  // pointer-events:none is doctrine - the tip can never sit under the cursor.
  _tip.style.cssText = [
    "position:fixed",
    "z-index:2147483600",
    "max-width:280px",
    "padding:8px 10px",
    "border-radius:8px",
    "background:rgba(12,14,20,0.97)",
    "border:1px solid #2a2f3a",
    "box-shadow:0 6px 20px rgba(0,0,0,0.55)",
    "color:#e6e8ee",
    "pointer-events:none",
    "visibility:hidden",
    "left:0",
    "top:0",
  ].join(";") + ";";
  _tip.setAttribute("role", "tooltip");
  document.documentElement.appendChild(_tip);
  // S144-U-362: one Escape hides a shown card (WCAG 1.4.13 dismissible);
  // focus stays where it is, and the press goes no further.
  registerEscapeLayer({
    name: "item-tooltip",
    el: () => _tip,
    isOpen: () => !!_tip && _tip.style.visibility === "visible",
    close: _dismiss,
    dismiss: _dismiss,
    // S144-U-363: the card is on <html> and keeps its box on every view; the
    // icon it is shown for is what tells a view change it was left behind.
    anchor: () => _shownFor,
  });
  // S144-U-365: bound right after the layer, so escape_layers.js's capture
  // listener (bound by the first registerEscapeLayer anywhere) has already
  // run and marked the press it took (defaultPrevented) when this one runs.
  document.addEventListener("keydown", _onEscapePending, true);
  return _tip;
}

// S144-U-365: cancel a pending show on an Escape nothing else took. The
// press is left as it is (no preventDefault): the page's own Escape chain
// still gets it.
function _onEscapePending(e) {
  if (e.key !== "Escape" && e.code !== "Escape") return;
  if (e.defaultPrevented || !_showT) return;
  _dismiss();
}

// S144-U-366: another layer opened (the build-order ring): hide a shown
// card, cancel a pending show, and remember the layer so no card shows while
// it stays open.
function _onLayerOpen(name) {
  if (!name || name === "item-tooltip") return;
  _over.add(name);
  _dismiss();
}

// S144-U-366: stand down when another layer opens over the card.
// S144-U-372: bound once at module load, not on the first arm, so a layer
// that opens before any icon has armed the card is still remembered (a
// later settle under it is then dropped). Listening needs no card element:
// _dismiss with no card and no timers does nothing.
onLayerOpen(_onLayerOpen);

function _overlaid() {
  for (const name of _over) if (isLayerOpen(name)) return true;
  return false;
}

// Build the tip body: bold name (16px) -> [note] -> stats lines -> passive
// prose, the body at the overlay chip scale (13px). Only the prose block and
// the note are allowed wrapped text (per the doctrine).
// S144-U-599: the body falls back to the dashboard floor token, not to a
// literal 13px. --fs-ov-chip is set only under the overlay shell (RM-139,
// web/css/overlay.css), so on the dashboard the old literal fallback put the
// whole body under the 16px --fs-xs floor; it now reads --fs-xs there.
// S144-U-598: ``note`` is the icon's own one-line reason, shown under the
// name (a DEFENSE pick's "why"; it was in a native title only). Amber, the
// DEFENSE tile's own border hue; data-tip-note marks it for tests.
function _renderInto(tip, detail, note) {
  const t = parseItemTooltip(detail);
  tip.textContent = "";
  const nm = document.createElement("div");
  nm.textContent = t.name || "?";
  nm.style.cssText = "font-size:16px;font-weight:700;color:#ffffff;margin-bottom:4px;";
  tip.appendChild(nm);
  if (note) {
    const nt = document.createElement("div");
    nt.setAttribute("data-tip-note", "");
    nt.textContent = String(note);
    nt.style.cssText = "font-size:var(--fs-ov-chip,var(--fs-xs,16px));line-height:1.35;color:#f5b041;margin-bottom:4px;";
    tip.appendChild(nt);
  }
  if (t.stats.length) {
    const st = document.createElement("div");
    st.style.cssText = "font-size:var(--fs-ov-chip,var(--fs-xs,16px));line-height:1.35;color:#cfe8ff;";
    t.stats.forEach((line) => {
      const row = document.createElement("div");
      row.textContent = line;
      st.appendChild(row);
    });
    tip.appendChild(st);
  }
  if (t.passive) {
    const ps = document.createElement("div");
    ps.textContent = t.passive;
    ps.style.cssText = "font-size:var(--fs-ov-chip,var(--fs-xs,16px));line-height:1.4;color:#b9bdc7;margin-top:6px;white-space:pre-line;";
    tip.appendChild(ps);
  }
}

// Render-then-measure placement. The tip is sized while visibility:hidden, then
// anchored to the side away from the play area: an icon in the right viewport
// half opens its tip rightward (toward the screen edge), left-half leftward;
// flip if it would clip, then clamp into the viewport on both axes.
function _place(tip, anchorEl) {
  const z = _bodyZoom() || 1;
  tip.style.zoom = String(z);  // match the dashboard / overlay visual scale
  const a = anchorEl.getBoundingClientRect();
  const r = tip.getBoundingClientRect();
  const vw = window.innerWidth;
  const vh = window.innerHeight;
  const aCx = (a.left + a.right) / 2;
  let left = aCx > vw / 2 ? a.right + EDGE_GAP : a.left - r.width - EDGE_GAP;
  if (left < EDGE_GAP) left = a.right + EDGE_GAP;                       // flip right
  if (left + r.width > vw - EDGE_GAP) left = a.left - r.width - EDGE_GAP; // flip left
  left = Math.max(EDGE_GAP, Math.min(left, vw - r.width - EDGE_GAP));
  let top = Math.max(EDGE_GAP, Math.min(a.top, vh - r.height - EDGE_GAP));
  // a/r/vw/vh are SCREEN px (getBoundingClientRect is post-zoom), but the tip
  // carries zoom=z, so style.left/top are multiplied by z when rendered. Divide
  // by z so the tip lands at the computed SCREEN position instead of z-times
  // further right + down (operator 2026-06-29: tooltip appeared far right/below
  // the anchor at any overlay ovscale != 1).
  tip.style.left = Math.round(left / z) + "px";
  tip.style.top = Math.round(top / z) + "px";
}

function _clearTimers() {
  if (_showT) { clearTimeout(_showT); _showT = 0; }
  if (_hideT) { clearTimeout(_hideT); _hideT = 0; }
}

function _hideNow() {
  if (_tip) _tip.style.visibility = "hidden";
  if (_shownFor) _shownFor.removeAttribute("aria-describedby");
  _shownFor = null;
  _shownId = null;
  _shownNote = "";
  _owner = null;
}

// S144-U-447: the items dictionary landed. Repaint a shown card whose item
// it now holds, in place (same icon, same aria-describedby, same timers).
function _onItemDictReady() {
  if (!_tip || !_shownFor || _shownId == null) return;
  if (_tip.style.visibility !== "visible" || !_shownFor.isConnected) return;
  const detail = ITEM_DETAILS.byId && ITEM_DETAILS.byId[String(_shownId)];
  if (!detail) return;
  _renderInto(_tip, detail, _shownNote);
  _place(_tip, _shownFor);
}

if (typeof document !== "undefined" && document
    && typeof document.addEventListener === "function") {
  document.addEventListener("rc:recipes-ready", _onItemDictReady);
}

function _dismiss() {
  _clearTimers();
  _hideNow();
}

// S144-U-751: ``el``'s key under ``root`` ({ id, nth }: its item key and
// which of the icons carrying that key it is), or null when ``el`` is not a
// wired icon inside ``root``.
function _tipKeyIn(root, el) {
  if (!el || !el.hasAttribute || !el.hasAttribute("data-item-tip")) return null;
  if (!root.contains(el)) return null;
  const id = el.getAttribute("data-item-tip");
  const same = Array.from(root.querySelectorAll(_TIP_SEL))
    .filter((e) => e.getAttribute("data-item-tip") === id);
  return { id, nth: Math.max(0, same.indexOf(el)) };
}

function _tipFind(root, key) {
  if (!key) return null;
  return Array.from(root.querySelectorAll(_TIP_SEL))
    .filter((e) => e.getAttribute("data-item-tip") === key.id)[key.nth] || null;
}

// S144-U-751: the key of the icon the card is shown for (shown) and of the
// icon a card is shown or pending for (owner), when either is inside
// ``root``; null when the card has nothing to do with ``root``. Take it
// before ``root`` is wiped.
export function itemTipKey(root) {
  if (!root || typeof root.contains !== "function"
      || typeof root.querySelectorAll !== "function") return null;
  const shown = _tipKeyIn(root, _shownFor);
  const owner = _tipKeyIn(root, _owner);
  return (shown || owner) ? { shown, owner } : null;
}

// S144-U-751: after ``root`` is rebuilt, hand the card to the icon that took
// the keyed icon's place. A shown card stays up where it is and the new icon
// names it; a pending show follows to the new icon. No new icon for the
// shown card's item: the card hides. A no-op for a null key, or when the
// keyed icons are still in the page.
export function syncItemTipAnchor(root, key) {
  if (!root || !key || typeof root.querySelectorAll !== "function") return;
  if (key.shown && _shownFor && !_shownFor.isConnected) {
    const old = _shownFor;
    const el = _tipFind(root, key.shown);
    if (el) {
      _shownFor = el;
      if (_owner === old) _owner = el;
      if (_tip) {
        el.setAttribute("aria-describedby", _tip.id);
        if (_tip.style.visibility === "visible") _place(_tip, el);
      }
    } else {
      if (_tip) _tip.style.visibility = "hidden";
      _shownFor = null;
      _shownId = null;
      _shownNote = "";
      if (_owner === old) {
        _owner = null;
        _clearTimers();
      }
    }
  }
  if (key.owner && _owner && !_owner.isConnected) {
    const el = _tipFind(root, key.owner);
    const a = el ? _args.get(el) : null;
    if (_showT && a) _arm(el, a.id, a.name, a.note);
    else if (el) _owner = el;
    else {
      if (_showT) { clearTimeout(_showT); _showT = 0; }
      _owner = null;
    }
  }
}

// Arm the card for one icon: it becomes the owner and its card shows after
// SHOW_DELAY (a card already up for another icon stays until then).
function _arm(anchorEl, itemId, itemName, note) {
  _ensureTip();  // S144-U-365: the Escape listener is live while a show is pending
  _clearTimers();
  _owner = anchorEl;
  // S144-U-446: a failed items dictionary is asked again (after its
  // back-off) on the next arm, so the card regains its stats and passive.
  if (!ITEM_DETAILS.ready) ensureItemDict();
  _showT = setTimeout(() => {
    _showT = 0;
    // The icon left the DOM mid-wait, or another icon took the card.
    if (!anchorEl.isConnected || _owner !== anchorEl) return;
    // S144-U-366: a layer that announced its open is still up over the card.
    if (_overlaid()) { _owner = null; return; }
    const detail = (ITEM_DETAILS.byId && ITEM_DETAILS.byId[String(itemId)])
      || { name: itemName || "", description: "" };
    const tip = _ensureTip();
    tip.style.visibility = "hidden";
    _renderInto(tip, detail, note);
    _place(tip, anchorEl);
    if (_shownFor && _shownFor !== anchorEl) _shownFor.removeAttribute("aria-describedby");
    _shownFor = anchorEl;
    _shownId = itemId;
    _shownNote = note || "";
    anchorEl.setAttribute("aria-describedby", tip.id);
    tip.style.visibility = "visible";
  }, SHOW_DELAY);
}

// Wire the hover / focus tooltip onto one build-module icon cell. itemId
// resolves the detail in ITEM_DETAILS; itemName is the fallback when the id
// has no dict entry (base items / fallback tiles) so the tip still shows the
// name. S144-U-598: ``note`` (optional) is a one-line reason the card shows
// under the name; callers without one are unchanged.
export function installItemTooltip(anchorEl, itemId, itemName, note) {
  if (!anchorEl) return;
  // S144-U-751: the key a BUILD repaint hands the card across by.
  _args.set(anchorEl, { id: itemId, name: itemName, note: note });
  if (typeof anchorEl.setAttribute === "function") {
    anchorEl.setAttribute("data-item-tip", String(itemId || itemName || ""));
  }
  let hovered = false;   // the pointer is on this icon
  let kbFocus = false;   // this icon holds keyboard (:focus-visible) focus
  anchorEl.addEventListener("mouseenter", () => {
    hovered = true;
    // Immediate (<=100ms) hover affordance - synchronous, before the deferred
    // tip fires. Cyan (#6cf) matches the in-module NEXT accent.
    anchorEl.style.boxShadow = "0 0 0 2px #6cf";
    _arm(anchorEl, itemId, itemName, note);
  });
  anchorEl.addEventListener("mouseleave", () => {
    hovered = false;
    anchorEl.style.boxShadow = "";
    // Another icon owns the card, or keyboard focus still holds this one.
    if (_owner !== anchorEl || kbFocus) return;
    // The pointer only borrowed the card: give it back to the icon that
    // still holds keyboard focus (its trigger never went away).
    if (_kb && _kb.el !== anchorEl && _kb.el.isConnected) {
      _arm(_kb.el, _kb.id, _kb.name, _kb.note);
      return;
    }
    _clearTimers();
    _hideT = setTimeout(_hideNow, HIDE_GRACE);
  });
  anchorEl.addEventListener("focus", () => {
    let kb = false;
    try { kb = anchorEl.matches(":focus-visible"); } catch (_) { kb = false; }
    kbFocus = kb;
    if (!kb) return;
    _kb = { el: anchorEl, id: itemId, name: itemName, note: note };
    _arm(anchorEl, itemId, itemName, note);
  });
  anchorEl.addEventListener("blur", () => {
    const was = kbFocus;
    kbFocus = false;
    if (_kb && _kb.el === anchorEl) _kb = null;
    // The pointer on the icon keeps the card (its leave hides it later).
    if (!was || hovered || _owner !== anchorEl) return;
    // S144-U-751: Chrome blurs a focused icon as a repaint removes it, while
    // it still reads isConnected. Decide once the running task is done: an
    // icon still in the page hides its card as before; a removed one leaves
    // it to the repaint's hand-over (syncItemTipAnchor), and hides it only
    // when no hand-over took it.
    queueMicrotask(() => {
      if (_owner === anchorEl || (!anchorEl.isConnected && _shownFor === anchorEl)) {
        _dismiss();
      }
    });
  });
}
