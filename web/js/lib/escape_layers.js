// web/js/lib/escape_layers.js
//
// RM-1070: one Escape closes the layer PAINTED ON TOP. Every transient layer
// (task modal, view menu, Find Match picker, digest popover, since retired by
// RM-1427, draft-elo contributions overlay) used to bind its own document
// capture listener, so the first REGISTERED open layer took the press: with
// the view menu or the Find Match picker open over the task modal, Escape
// closed the modal underneath and left the upper layer showing. Layers now
// register here and one capture listener picks the topmost open one, closes it
// and consumes the press (preventDefault), so the bubble-phase Escape chain in
// main.js (modal -> reply toast -> zen) and the Replay player stand down on
// it. A press already consumed upstream is left alone (RM-1069); with nothing
// open the press passes through untouched.
//
// A layer: { name, el: () => Element|null, isOpen: () => bool, close(),
// dismiss()?, anchor()?, modal? }. The optional dismiss() closes without
// moving focus; a view change uses it (RM-1368, dismissStrandedLayers
// below), and the optional anchor() names the control a layer mounted
// outside the views hangs off (S144-U-363, strandedLayers below). `modal: true`
// marks a full-page scrim the page's shortcuts stand down behind (RM-1364,
// modalLayerRendered below). The optional scrollAway() closes a layer that a
// scroll carried out of sight (RM-1422, armScrollAway below).
// "Topmost" is paint order. Each open layer's element gets its stacking
// path: every ancestor-or-self that creates a stacking context, outermost
// first, with the z it paints at inside its parent context, then the
// element itself at z 0 when it creates none. Two paths are compared at
// the first entry where they differ: the higher z wins, equal z goes to
// the later element in tree order (later paints on top), and a layer
// inside another one's context wins over it.
//
// RM-1074: the first cut ranked a layer by the z-index of its outermost
// POSITIONED ancestor, which was exact for the page's five layers of the time
// (all position:fixed in the root context: modal 200, view menu 9100, picker
// 9200, digest 9500, since retired) but not for a layer inside a context
// created any other way. A position:fixed z-index 9999 layer under a
// transformed wrapper paints at the wrapper's z 0, below a z-index 50 layer,
// yet ranked 9999; a static flex item with z-index 60 lifts its z-index 1
// child over that z-index 50 layer, yet ranked 1. stackingZ() below carries
// the CSS creation rules; a top-layer element (an open popover or modal
// dialog) paints over every z-index and ranks above all of them.
// Known approximations: a non-positioned leaf ranks with the z 0 positioned
// ones, and a negative-z child is still ranked over its own context root.
//
// RM-1075: four more creators measured in Chromium 147 (view-transition-
// name, content-visibility auto / hidden, -webkit-box-reflect, offset-path);
// a display:contents element has no box and makes no context; a flex or
// grid item's parent is its nearest ancestor that has a box. Two top-layer
// layers paint in the order they were OPENED, not in tree order: a capture
// beforetoggle listener (fired synchronously by showPopover and showModal)
// stamps each open with a sequence number, a later stamp wins, a stamped
// layer beats an unstamped one (opened before the listener was bound), and
// two unstamped ones fall back to tree order.
//
// RM-1076: the open-order rule rests on three assumptions.
// 1. beforetoggle fires for showModal as well as showPopover. Measured in
//    Chromium 147 (the dialog-opened-second-RED case in
//    tests/snapshot_panels/test_escape_one_action.py). An engine that fired
//    it for popovers only would leave every modal unstamped, so a stamped
//    popover opened BEFORE a modal would outrank it and Escape would close
//    the inert popover underneath instead of the modal.
// 2. beforetoggle is not composed: a popover or dialog opened inside a
//    shadow root never reaches the document capture listener, so it stays
//    unstamped and ranks by tree order (and _stackPath's parentElement walk
//    stops at its shadow root anyway). No layer here lives in a shadow root.
// 3. Fullscreen is not detected as top layer. The page only ever
//    fullscreens the root (main.js requestFullscreen on documentElement),
//    which _stackPath never walks, so a :fullscreen check would rank
//    nothing. A layer inside a fullscreened non-root element would also
//    need a fullscreenchange stamp to order it against open popovers.
//
// RM-1322: a HELD Escape is still one press. Its autorepeat keydowns
// (event.repeat) close nothing and are consumed here, ahead of every
// bubble-phase handler, so the main.js chain and the Replay player stand down
// on them too and a hold cannot walk the layer stack and then exit zen.
//
// S144-T-3129: one bad layer never costs the others. A layer whose isOpen()
// or el() throws, or whose element cannot be measured, reads as closed
// everywhere here. Before, its throw ended the Escape pick before the press
// was consumed: nothing closed and the page's own chain exited zen.
// S144-T-3131: a key that belongs to an IME composition (the Escape that
// cancels it, key "Process" but code "Escape") is the input method's: it
// closes nothing here and is not consumed.
// The browser half of both, and of S144-T-3130 / 3132 / 3133 / 3134 below:
// tests/snapshot_panels/test_escape_layers_true_audit_s144t3129.py.

const _layers = [];
let _bound = false;
const _openSeq = new WeakMap();
let _seq = 0;

export function registerEscapeLayer(layer) {
  _layers.push(layer);
  if (!_bound && typeof document !== "undefined") {
    _bound = true;
    document.addEventListener("keydown", _onEscape, true);
    document.addEventListener("keydown", _onModalTab, true);
    document.addEventListener("beforetoggle", _onBeforeToggle, true);
    document.addEventListener("scroll", _onScroll, { capture: true, passive: true });
  }
}

// S144-U-366: a layer that opens OVER others may announce it, and a
// transient layer beneath listens and stands down. The item card
// (overlay_tooltip.js) hides, and shows nothing, while the build-order ring
// (overlay_item_radial.js) it would sit beside is open; neither module
// imports the other. layerOpened(name) calls every onLayerOpen listener
// with the name (a listener that throws is skipped, never stops the rest);
// isLayerOpen(name) asks the registered layers of that name.
const _openListeners = [];

export function onLayerOpen(fn) {
  if (typeof fn === "function") _openListeners.push(fn);
}

export function layerOpened(name) {
  for (const fn of _openListeners.slice()) {
    try { fn(name); } catch (_) { /* one bad listener never stops the rest */ }
  }
}

export function isLayerOpen(name) {
  return _layers.some((l) => {
    if (!l || l.name !== name) return false;
    try { return !!l.isOpen(); } catch (_) { return false; }
  });
}

function _onBeforeToggle(e) {
  if (e.newState === "open" && e.target) _openSeq.set(e.target, ++_seq);
}

// Pure: the z an element paints at inside its parent stacking context when
// it creates a stacking context of its own, else null. `cs` is its computed
// style, `parentCs` its parent's (null at the top). z-index applies to a
// positioned element and to a flex or grid item; anywhere else, and as
// "auto", the context paints at z 0. Every rule here was measured against
// elementsFromPoint in headless Chromium 147; container-type was measured
// to create NO context there and is left out. S144-T-3133: transform-style
// and -webkit-mask-box-image create one too, and will-change was swept over
// every property Chromium 147 knows; it keeps a -webkit- alias as written, so
// the prefix is dropped before the lookup. s201 re-sweep on headless
// Chromium 160 (the suite's browser): will-change:z-index no longer forms a
// context and the offset shorthand now does.
const _GRID_FLEX = /^(inline-)?(flex|grid)$/;
const _WILL_CHANGE = new Set([
  "transform", "translate", "rotate", "scale", "opacity", "filter",
  "backdrop-filter", "perspective", "clip-path", "mask", "mask-image",
  "isolation", "mix-blend-mode", "position", "contain", "offset",
  "offset-path", "offset-position", "transform-style", "view-transition-name",
  "box-reflect", "mask-box-image", "mask-box-image-source",
]);
const _isSet = (v) => !!v && v !== "none";

export function stackingZ(cs, parentCs) {
  if (cs.display === "contents") return null;
  const pos = cs.position || "static";
  const item = !!parentCs && _GRID_FLEX.test(parentCs.display || "");
  const n = parseInt(cs.zIndex, 10);
  const z = (pos !== "static" || item) && !Number.isNaN(n) ? n : null;
  const contain = String(cs.contain || "");
  const forms = (
    z !== null
    || pos === "fixed" || pos === "sticky"
    || (cs.opacity !== undefined && cs.opacity !== "" && Number(cs.opacity) < 1)
    || _isSet(cs.transform) || _isSet(cs.translate)
    || _isSet(cs.rotate) || _isSet(cs.scale)
    || _isSet(cs.filter) || _isSet(cs.backdropFilter)
    || _isSet(cs.perspective) || _isSet(cs.clipPath)
    || _isSet(cs.maskImage) || _isSet(cs.webkitMaskImage)
    || (!!cs.mixBlendMode && cs.mixBlendMode !== "normal")
    || cs.isolation === "isolate"
    || /\b(layout|paint|strict|content)\b/.test(contain)
    || cs.contentVisibility === "auto" || cs.contentVisibility === "hidden"
    || _isSet(cs.viewTransitionName) || _isSet(cs.webkitBoxReflect)
    || _isSet(cs.offsetPath) || cs.transformStyle === "preserve-3d"
    || _isSet(cs.webkitMaskBoxImageSource)
    || String(cs.willChange || "").split(",")
      .some((p) => _WILL_CHANGE.has(p.trim().replace(/^-webkit-/, "")))
  );
  return forms ? (z === null ? 0 : z) : null;
}

// Pure: paint-order comparison of two { path, node } entries, where path is
// [{ el, z, seq }] outermost first (see the header; `seq` is the open stamp
// of a top-layer entry, absent elsewhere). Positive when `a` paints over
// `b`. `follows(x, y)` is true when x comes after y in tree order.
export function compareStacking(a, b, follows) {
  const n = Math.min(a.path.length, b.path.length);
  for (let i = 0; i < n; i++) {
    const x = a.path[i];
    const y = b.path[i];
    if (x.el === y.el) continue;
    if (x.z !== y.z) return x.z > y.z ? 1 : -1;
    const xs = x.seq === undefined ? -1 : x.seq;
    const ys = y.seq === undefined ? -1 : y.seq;
    if (xs !== ys) return xs > ys ? 1 : -1;
    return follows(x.el, y.el) ? 1 : -1;
  }
  if (follows(a.node, b.node)) return 1;
  return follows(b.node, a.node) ? -1 : 0;
}

// Pure choice over [{ layer, path, node }]: the entry painted on top, or
// null when there is none; a full tie keeps the first entry.
export function pickTopmost(entries, follows) {
  let best = null;
  for (const c of entries) {
    if (!best || compareStacking(c, best, follows) > 0) best = c;
  }
  return best;
}

function _inTopLayer(el) {
  for (const sel of [":modal", ":popover-open"]) {
    try { if (el.matches(sel)) return true; } catch (_) { /* unsupported */ }
  }
  return false;
}

// The computed style of the nearest ancestor that generates a box (a
// display:contents ancestor is walked through), or null at the top.
function _boxParentStyle(el) {
  for (let p = el.parentElement; p; p = p.parentElement) {
    const cs = getComputedStyle(p);
    if (cs.display !== "contents") return cs;
  }
  return null;
}

function _stackPath(node) {
  if (!node) return [{ el: null, z: 0 }];
  const path = [];
  for (let a = node; a && a !== document.documentElement; a = a.parentElement) {
    if (_inTopLayer(a)) {
      path.push({ el: a, z: Infinity, seq: _openSeq.get(a) });
      break;
    }
    const z = stackingZ(getComputedStyle(a), _boxParentStyle(a));
    if (z !== null) path.push({ el: a, z });
    else if (a === node) path.push({ el: a, z: 0 });
  }
  return path.reverse();
}

function _follows(a, b) {
  return !!(a && b && (b.compareDocumentPosition(a) & Node.DOCUMENT_POSITION_FOLLOWING));
}

// S144-T-3129: one layer's state, { node, boxed }, or null when it is closed,
// when isOpen() or el() throws, or when its element cannot be measured.
// `boxed` is null for a layer whose el() gives no element.
function _openState(layer, hasBox) {
  try {
    if (!layer.isOpen()) return null;
    const node = layer.el();
    return { node, boxed: node ? !!hasBox(node) : null };
  } catch (_) {
    return null;
  }
}

// Pure: the [{ layer, node }] that may take an Escape, in registration
// order. A layer takes part when isOpen() says so (a throw reads as closed)
// and, RM-1365, when its element is rendered: `hasBox(node)` false drops
// it. The Lobby layers' isOpen() answers from a class, and a view change
// did not close a layer, so a Lobby menu or lane popup left open by a hash
// change or Back kept its class inside the display:none Lobby view; it
// used to win the press, close unseen and consume the Escape, so zen stayed
// on and nothing visible changed. (A view change now dismisses such layers,
// RM-1368; this filter stays for any other way a layer loses its box.)
// A layer whose el() gives no element keeps taking part, ranked at z 0, as
// before.
export function openEntries(layers, hasBox) {
  const out = [];
  for (const layer of layers) {
    const st = _openState(layer, hasBox);
    if (st && st.boxed !== false) out.push({ layer, node: st.node });
  }
  return out;
}

// Pure: the layers a view change stranded, in registration order: open
// (isOpen() true; a throw reads as closed) with an element that has no box.
// A layer whose el() gives no element is never stranded: nothing says it
// is unrendered, so it is left alone.
// S144-U-363: a layer mounted outside every view (the Daemon Slayer
// build-order ring and item card live on <html>) keeps its box whatever
// view shows, so it may name the control it hangs off with an optional
// `anchor()`; an open layer whose anchor has no box is stranded too. An
// anchor() that gives null, or throws, adds nothing.
export function strandedLayers(layers, hasBox) {
  const out = [];
  for (const layer of layers) {
    const st = _openState(layer, hasBox);
    if (!st) continue;
    if (st.boxed === false) { out.push(layer); continue; }
    try {
      const anchor = typeof layer.anchor === "function" ? layer.anchor() : null;
      if (anchor && !hasBox(anchor)) out.push(layer);
    } catch (_) { /* no usable anchor: it adds nothing */ }
  }
  return out;
}

// RM-1368: applyView (main.js) calls this right after a view change.
// The Home Find Match picker's scrim lives on <body>, so a hash change or
// Back with the picker open left it dimming the new view and taking its
// first click, and Escape could not clear it (an unrendered layer takes no
// press, RM-1365); the Lobby menus stayed open behind the view and were
// still open on return. Every stranded layer is dismissed with its
// `dismiss()` (a closer that never moves focus), else its `close()`. A
// layer that throws does not stop the others. Returns the dismissed names.
export function dismissStrandedLayers() {
  if (typeof document === "undefined") return [];
  const done = [];
  for (const layer of strandedLayers(_layers, _hasBox)) {
    try {
      if (typeof layer.dismiss === "function") layer.dismiss();
      else layer.close();
      done.push(layer.name);
    } catch (_) { /* the next layer is still dismissed */ }
  }
  return done;
}

// RM-1364: a layer registered with `modal: true` (the task modal, a
// position:fixed scrim over the whole page) owns the
// page's shortcuts while it is open and rendered, as a role="menu" does.
// main.js _letterShortcutsYield and the Replay player (hotkeyAction's
// modalOpen) both ask modalLayerRendered(), so the two cannot drift apart.
// Pure: true when a modal layer takes part by the openEntries rule above.
export function modalShowing(layers, hasBox) {
  return openEntries(layers.filter((l) => l && l.modal === true), hasBox).length > 0;
}

export function modalLayerRendered() {
  if (typeof document === "undefined") return false;
  return modalShowing(_layers, _hasBox);
}

// Rendered is what counts, the test main.js _letterShortcutsYield and
// review_player.js _menuOpen use: no box under display:none, itself or on an
// ancestor. A visibility:hidden or opacity 0 layer still has a box and still
// takes part (a grep of web/css finds no layer here hidden that way; not
// measured in a browser).
function _hasBox(node) {
  return node.getClientRects().length > 0;
}

function _topmostOpen() {
  const open = openEntries(_layers, _hasBox)
    .map(({ layer, node }) => ({ layer, node, path: _stackPath(node) }));
  return pickTopmost(open, _follows);
}

// RM-1424: an open modal holds the keyboard focus, and closing it hands
// focus back (the RM-1312 / RM-1321 menu rules applied to a modal). Before,
// opening either modal left focus on the control behind the scrim or on the
// body, so Tab walked the page nobody can see, and Escape dropped focus to
// the body, losing the keyboard position.
// - modalOpened(root, initial): call right after the modal is shown. It
//   remembers the control that had focus (the opener; not when focus is
//   already inside the modal, so a re-open keeps the first opener) and
//   focuses `initial` (the close button).
// - modalClosing(root, refocus): call BEFORE the modal is hidden. With
//   refocus (Escape, a keyboard press on the close button) focus that was
//   inside the modal, or on the body, goes back to the opener when it is
//   still connected and rendered; otherwise focus inside the modal is
//   dropped, so it never sits on a display:none control (S144-T-3132: also
//   when the opener is rendered but takes no focus, e.g. disabled while the
//   modal was up). A pointer close
//   passes no refocus: focus parked on the opener would take the next
//   Space from the Replay player (the RM-1321 reasoning).
// - Tab / Shift+Tab, while the TOPMOST open layer (the Escape paint order
//   above) is a `modal: true` one, cycle that modal's own rendered
//   controls; from outside it (the body) the next Tab enters it. A layer
//   painted over the modal is not held by it. S144-T-3130: a control that
//   takes no focus (visibility: hidden, inert, a disabled fieldset) is
//   stepped over; focus() on it did nothing, so Tab used to stick there.
// Guard: tests/snapshot_panels/test_modal_focus_open_close.py.
const _openers = new WeakMap();

export function modalOpened(root, initial) {
  if (!root || typeof document === "undefined") return;
  const ae = document.activeElement;
  if (!root.contains(ae)) {
    _openers.set(root, (ae && ae !== document.body) ? ae : null);
  }
  if (initial && typeof initial.focus === "function") initial.focus();
}

export function modalClosing(root, refocus) {
  if (!root || typeof document === "undefined") return;
  const ae = document.activeElement;
  const inside = !!ae && root.contains(ae);
  const onBody = !ae || ae === document.body;
  const opener = _openers.get(root) || null;
  _openers.delete(root);
  if (refocus === true && (inside || onBody) && opener && opener.isConnected
      && _hasBox(opener) && typeof opener.focus === "function") {
    opener.focus();
    if (document.activeElement === opener) return;
  }
  if (inside && typeof ae.blur === "function") ae.blur();
}

// RM-1422: a layer scrolled out of sight closes. The Lobby lane popup and
// mode menu are position:absolute inside #view-lobby, which scrolls
// (overflow-y auto) whenever the view is shorter than its content: 200 px at
// 1280x720, 30 px at 923x1280. A wheel scroll carried an open popup to y -90
// to 8 (measured, 1280x720): still open, still rendered, so every letter
// shortcut stayed dead (main.js _menuRendered) and focus sat on a cell nobody
// could see, until an Escape or a click outside it.
// A layer registered with `scrollAway()` takes part: one capture listener
// sees every scroll, and when a scroll of an element (or the page) that holds
// the layer leaves it showing less than the most it has shown since it was
// opened, scrollAway() is called (a closer that keeps the page where the
// scroll put it). A scroll that reveals more of it keeps it open, so a menu
// that opened partly cut off can still be scrolled into view. The opener
// calls armScrollAway(name) right after showing the layer, once focus has
// moved (a focus that scrolls the layer into view is part of the open, not a
// scroll away from it); a layer never armed is measured at its first scroll.
// The clip rects are the viewport plus the padding box of every ancestor
// whose overflow is not visible. That over-clips an absolute layer whose
// containing block sits outside such an ancestor; no registered layer is in
// that case. Guard: tests/snapshot_panels/test_lobby_popup_closes_on_scroll.py.
// S144-T-3134: a bounding rect includes the CSS zoom, the client sizes do
// not, so they are scaled by the element's own zoom.
const _shown = new WeakMap();

// Pure: the area of `rect` left inside every rect in `clips` (0 when none).
export function visibleArea(rect, clips) {
  let l = rect.left, t = rect.top, r = rect.right, b = rect.bottom;
  for (const c of clips) {
    l = Math.max(l, c.left);
    t = Math.max(t, c.top);
    r = Math.min(r, c.right);
    b = Math.min(b, c.bottom);
  }
  return Math.max(0, r - l) * Math.max(0, b - t);
}

// Pure: true when a layer that has shown `best` px^2 now shows less (1 px^2
// of slack for sub-pixel layout). No `best` yet means nothing to compare.
export function scrolledAway(best, now) {
  return typeof best === "number" && now < best - 1;
}

function _clipRects(node) {
  const de = document.documentElement;
  const out = [{ left: 0, top: 0, right: de.clientWidth, bottom: de.clientHeight }];
  for (let a = node.parentElement; a && a !== de && a !== document.body; a = a.parentElement) {
    const cs = getComputedStyle(a);
    if (cs.overflowX === "visible" && cs.overflowY === "visible") continue;
    const r = a.getBoundingClientRect();
    const z = a.currentCSSZoom > 0 ? a.currentCSSZoom : 1;
    const left = r.left + a.clientLeft * z;
    const top = r.top + a.clientTop * z;
    out.push({ left, top, right: left + a.clientWidth * z, bottom: top + a.clientHeight * z });
  }
  return out;
}

function _shownArea(node) {
  return visibleArea(node.getBoundingClientRect(), _clipRects(node));
}

export function armScrollAway(name) {
  if (typeof document === "undefined") return;
  const layer = _layers.find((l) => l && l.name === name);
  if (!layer) return;
  _shown.delete(layer);
  try {
    const node = layer.el();
    if (node && _hasBox(node)) _shown.set(layer, _shownArea(node));
  } catch (_) { /* not measurable: its first scroll measures it */ }
}

function _onScroll(e) {
  const t = e.target;
  const scroller = (t && t.nodeType === 1) ? t : document.documentElement;
  for (const layer of _layers) {
    if (!layer || typeof layer.scrollAway !== "function") continue;
    let isOpen = false;
    try { isOpen = !!layer.isOpen(); } catch (_) { isOpen = false; }
    if (!isOpen) { _shown.delete(layer); continue; }
    let now = 0;
    try {
      const node = layer.el();
      if (!node || !_hasBox(node) || !scroller.contains(node)) continue;
      now = _shownArea(node);
    } catch (_) { continue; /* the next layer still runs */ }
    const best = _shown.get(layer);
    if (scrolledAway(best, now)) {
      _shown.delete(layer);
      try { layer.scrollAway(); } catch (_) { /* the next layer still runs */ }
      continue;
    }
    _shown.set(layer, typeof best === "number" ? Math.max(best, now) : now);
  }
}

// Pure: the index Tab (or Shift+Tab, `back`) moves to among `n` controls
// from index `i` (-1 = focus is not on one of them), wrapping at both ends;
// -1 when there is nothing to move to.
export function trapIndex(n, i, back) {
  if (!(n > 0)) return -1;
  if (i < 0 || i >= n) return back ? n - 1 : 0;
  return back ? (i - 1 + n) % n : (i + 1) % n;
}

const _TABBABLE = [
  "a[href]", "button:not([disabled])", "input:not([disabled]):not([type=hidden])",
  "select:not([disabled])", "textarea:not([disabled])", "[tabindex]",
].join(",");

function _tabbables(root) {
  return Array.from(root.querySelectorAll(_TABBABLE))
    .filter((el) => el.tabIndex >= 0 && _hasBox(el));
}

// S144-T-3131: keyCode 229 marks a key the input method took.
function _imeKey(e) {
  return e.isComposing === true || e.keyCode === 229;
}

function _onModalTab(e) {
  if (e.key !== "Tab" || e.defaultPrevented || _imeKey(e)) return;
  if (e.ctrlKey || e.altKey || e.metaKey) return;
  const top = _topmostOpen();
  if (!top || top.layer.modal !== true || !top.node) return;
  e.preventDefault();
  const list = _tabbables(top.node);
  const ae = document.activeElement;
  let i = list.indexOf(ae);
  for (let tries = list.length; tries > 0; tries--) {
    i = trapIndex(list.length, i, e.shiftKey);
    list[i].focus();
    if (document.activeElement === list[i]) return;
  }
  if (ae && ae !== document.body && !top.node.contains(ae) && ae.blur) ae.blur();
}

function _onEscape(e) {
  if (e.key !== "Escape" && e.code !== "Escape") return;
  if (e.defaultPrevented || _imeKey(e)) return;
  if (e.repeat) { e.preventDefault(); return; }
  const top = _topmostOpen();
  if (!top) return;
  // Consume first: a close() that throws must not leak the press to the
  // bubble-phase chain (which would then exit zen on it as well).
  e.preventDefault();
  top.layer.close();
}
