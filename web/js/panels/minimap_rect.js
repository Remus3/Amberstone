// web/js/panels/minimap_rect.js
//
// RC Overlay Doctrine w-mmrect: the Zone-of-Influence FOUNDATION. A transparent,
// click-through, gold-hairline OUTLINE box pinned exactly over the live League
// minimap. This slice draws only the aligned outline (proving the geometry); a
// later slice fills it with the ZOI shading.
//
// Data source: /api/state.minimap_rect (dashboard/_state_builder.py), a rect in
// 1920x1080 design px computed from League's game.cfg [HUD] MinimapScale +
// FlipMiniMap (core/league_settings + core/minimap_geometry). LOCAL + free, no
// API. Mode-gated server-side to surfaces that have a minimap; null otherwise.
//
// SETTINGS-pinned, not drag-pinned (doctrine rule-9 exception): the position +
// size are deterministic from game.cfg, so there is NO drag handle - a grabbable
// zone over the click-critical minimap would eat move / ping / minimap-cast
// clicks. The body is pointer-events:none (CSS) so every click passes straight
// through to League. Size is game.cfg-authoritative (the minimap's real size);
// it is re-applied every tick (idempotent, sig-deduped so the poll does not
// thrash the DOM). Self-gates on body[data-shell="overlay"] - a no-op on the
// retired 1920 dashboard. Pure ESM, ASCII only, GPU-light (one static outline,
// no animation).

// INPUTS (s144 true-audit, S144-T-895..897). The server
// (core/minimap_geometry.compute_minimap_rect) only ever emits an integer square
// lying wholly on the 1920x1080 design canvas, so anything else is junk and
// HIDES the box rather than painting a fabricated one:
//   - a coordinate is a finite number or a plain decimal string. Number() made
//     null / "" / "  " / false / [] read as 0 and true / [n] as 1 / n, so a
//     rect with a null x / y painted at the canvas corner (S144-T-895);
//   - the rounded rect must sit wholly on the design canvas: an off-canvas or
//     giant rect painted a box running off-screen or over the whole overlay
//     (S144-T-896);
//   - sides are checked AFTER rounding (0.4 passed w > 0, then rounded to 0)
//     and must exceed the top-left trim, else _applyTrim cannot hold the
//     bottom-right corner (S144-T-897).
const _DECIMAL = /^[+-]?(\d+\.?\d*|\.\d+)$/;

function _coord(v) {
  if (typeof v === "number") return Number.isFinite(v) ? v : NaN;
  if (typeof v === "string") {
    const s = v.trim();
    return _DECIMAL.test(s) ? Number(s) : NaN;
  }
  return NaN;
}

// Coerce the raw /api/state.minimap_rect into a clean {x,y,w,h,flip} or null.
function normRect(rect) {
  if (!rect || typeof rect !== "object" || Array.isArray(rect)) return null;
  const vals = [rect.x, rect.y, rect.w, rect.h].map(_coord);
  if (!vals.every(Number.isFinite)) return null;
  const [x, y, w, h] = vals.map(Math.round);
  if (w <= 0 || h <= 0 || x < 0 || y < 0) return null;
  if (x + w > DESIGN_W || y + h > DESIGN_H) return null;
  return { x, y, w, h, flip: rect.flip === true };
}

// The overlay design canvas (every widget is authored in 1920x1080; the body
// zoom = ovscale reconciles it to the live window). minimap_rect arrives in this
// space.
const DESIGN_W = 1920;
const DESIGN_H = 1080;

// Operator calibration nudge in true screen px (the docstring's "operator-nudge"
// the proportional scale model leaves for residual off-mark error). Applied
// AFTER the body-zoom is cancelled, so these are literal on-screen px at any
// ovscale. +x = right, +y = down. 2026-06-29: operator live-tuned to +6px
// right, +2px down (path: +15 overshot -> 8 -> 7,1 -> 6,2).
const NUDGE_X_PX = 6;
const NUDGE_Y_PX = 2;

// Size calibration in DESIGN px (applied before _placement, so it is resolution-
// and ovscale-independent). The game.cfg-derived rect measures a few design px
// LARGER than the rendered minimap frame at the TOP + LEFT edges (League insets
// its minimap art inside a beveled frame), so a bottom-right-anchored outline
// spills up + left. Trim the design rect from the top-left - shrink w/h and push
// x/y in by the SAME amount - so the bottom-right corner stays pinned. Operator-
// tunable (mirrors the NUDGE_X/Y path). Measured 2026-07-06 from a live 2560x1440
// ARAM frame: the served box overshot the real minimap ~18 design px left, ~14
// design px top.
const TRIM_LEFT_PX = 18;
const TRIM_TOP_PX = 14;

// Shrink the (normalized) design rect from the top-left, holding the bottom-right
// corner fixed: right = (x + tl) + (w - tl) = x + w (unchanged); same for bottom.
// A rect no larger than the trim cannot keep that corner (the old Math.max(1, ...)
// floor pushed a 1px box right / down of the served rect), so it is null - not a
// minimap - and the box hides (S144-T-897).
function _applyTrim(r) {
  if (!r) return r;
  const tl = TRIM_LEFT_PX;
  const tt = TRIM_TOP_PX;
  if (r.w <= tl || r.h <= tt) return null;
  return {
    x: r.x + tl,
    y: r.y + tt,
    w: r.w - tl,
    h: r.h - tt,
    flip: r.flip,
  };
}

// Live body zoom (ovscale). Mirrors overlay_layout._bodyZoom (module-private
// there); a non-finite / non-positive zoom degrades to 1.
function _bodyZoom() {
  if (typeof document === "undefined" || !document.body) return 1;
  const z = parseFloat(getComputedStyle(document.body).zoom);
  return Number.isFinite(z) && z > 0 ? z : 1;
}

// Pure placement math: map the 1920x1080 design rect onto the live window so the
// box lands PIXEL-EXACT over the native in-game minimap, immune to ovscale.
//
// The minimap is anchored bottom-right at a fixed FRACTION of the render, so the
// box's window-fraction (x/1920, y/1080, ...) is resolution- AND ovscale-
// independent. Positioning the box in raw design px instead scales it by the
// inherited body zoom (ovscale - a DPI/readability knob, NOT the design->native
// ratio), landing it up-and-left of + smaller than the real minimap. So: place
// by window-fraction px and set the box's own zoom to 1/ovscale to cancel the
// inherited body zoom, leaving the box on true window px at any ovscale.
function _placement(r, iw, ih, z) {
  const zz = Number.isFinite(z) && z > 0 ? z : 1;
  return {
    left: (r.x / DESIGN_W) * iw,
    top: (r.y / DESIGN_H) * ih,
    width: (r.w / DESIGN_W) * iw,
    height: (r.h / DESIGN_H) * ih,
    zoom: 1 / zz,
  };
}

// Stable signature so an unchanged scene (the common case - the rect only moves
// when the operator edits game.cfg, but the window size / ovscale can also
// change) does not touch the DOM each poll tick. Includes the viewport + zoom so
// a resize / ovscale flip repositions the box.
function _sig(r, iw, ih, z) {
  return r ? `${r.x},${r.y},${r.w},${r.h},${r.flip ? 1 : 0}|${iw}x${ih}@${z}` : "";
}

let _lastSig = "_unset_";

// Render the minimap outline from the raw /api/state.minimap_rect block. Hides
// the box everywhere except the overlay shell, and whenever the rect is null
// (no game / arena / tft / unreadable game.cfg).
export function renderMinimapRect(rect) {
  const mount = document.getElementById("am-mmrect");
  if (!mount) return;
  if (!document.body || document.body.dataset.shell !== "overlay") {
    mount.hidden = true;
    _lastSig = "_unset_";
    return;
  }

  const r = _applyTrim(normRect(rect));
  const z = _bodyZoom();
  const iw = (typeof window !== "undefined" && window.innerWidth) || DESIGN_W;
  const ih = (typeof window !== "undefined" && window.innerHeight) || DESIGN_H;
  const sig = _sig(r, iw, ih, z);
  if (sig === _lastSig) return; // idempotent: nothing changed this tick
  _lastSig = sig;

  if (!r) {
    mount.hidden = true;
    return;
  }

  // Lift to a position-fixed overlay widget. overlay.css [data-ovx-id="w-mmrect"]
  // strips the backing/shadow/bracket to a single gold hairline +
  // pointer-events:none (click-through). Unlike every other ovx-widget (which is
  // edge-anchored and WANTS the ovscale body zoom for readability), this box must
  // align pixel-exact to a NATIVE in-game element, so it is placed by window
  // fraction with its own zoom set to cancel the inherited ovscale - see
  // _placement.
  mount.classList.add("ovx-widget");
  mount.dataset.ovxId = "w-mmrect";
  mount.dataset.ovxTier = "ambient";
  const p = _placement(r, iw, ih, z);
  // Round to whole px so the fraction math never leaves sub-pixel noise in the
  // inline style (keeps the placement deterministic + snapshot-testable).
  mount.style.left = Math.round(p.left + NUDGE_X_PX) + "px";
  mount.style.top = Math.round(p.top + NUDGE_Y_PX) + "px";
  mount.style.width = Math.round(p.width) + "px";
  mount.style.height = Math.round(p.height) + "px";
  mount.style.zoom = String(p.zoom);
  mount.hidden = false;
}

// Test reset (module-scope sig-dedup state).
export function _resetMinimapRect() {
  _lastSig = "_unset_";
}

export const __test = { normRect, _applyTrim, _sig, _placement, DESIGN_W, DESIGN_H, TRIM_LEFT_PX, TRIM_TOP_PX };
