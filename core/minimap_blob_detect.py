"""Pure-numpy team-color blob detection on a League minimap crop - the ZOI
data layer (item 567 slice 2).

Given an RGB minimap crop (HxWx3) this finds the per-team colored blobs - the
champion icons, wards and structures that make up a team's on-map FOOTPRINT -
and returns their centroids in minimap-normalized [0,1] coordinates. It is the
input to the slice-3 Zone-of-Influence shading.

Design notes:
  - 100% LOCAL, no API, no opencv/scipy (numpy only - the RC runtime ships numpy
    but not scipy). Connected components are an 8-connected flood fill.
  - The discriminator between a vivid team ICON and the muted blue/red TERRAIN
    tint (the river, the ally/enemy base wash) is SATURATION + brightness: icons
    are highly saturated, terrain is not. Thresholds were tuned against a live
    1280x720 self-grab minimap crop (208x208), 2026-06-21.
  - This is a team-PRESENCE detector, not champion-only: a turret and a ward read
    the same team color as a champion. Distinguishing champions specifically needs
    template matching or frame-difference motion, which is a future refinement;
    for a ZOI map-control signal, total team presence is the right input anyway.

Hardening (s144 true-audit, S144-T-2294..2298): the :8889 fetch goes through a
private no-proxy, no-redirect opener with a bounded read (the default opener
handed the 127.0.0.1 request and its X-RC-Token to an HTTP_PROXY); a failed
Thread.start() no longer wedges the background refresh; compute / identity /
worker failures are WARNED once per streak (type and site only, never the
exception text) instead of swallowed; crop_minimap and detect_team_dots refuse
junk input instead of raising; callers get copies, never the cached list.

ASCII only (repo hard rule). No em-dashes.
"""
from __future__ import annotations

import logging
import math
import os
import threading
import traceback
import urllib.request
from typing import Optional

try:
    import numpy as np
except Exception:  # noqa: BLE001 - numpy missing -> module degrades to no-op
    np = None  # type: ignore[assignment]

_log = logging.getLogger(__name__)

# Tuned thresholds (live 2026-06-21). A blob must be vivid (saturated) + bright,
# with its hue clearly in the red or blue band, to count as a team icon.
_SAT_MIN = 0.45        # min HSV saturation (icon vs terrain tint)
_VAL_MIN_RED = 110     # min brightness (max channel) for red
_VAL_MIN_BLUE = 120
_MIN_PX = 5            # reject sub-pixel noise / lone speckles (conf baseline)
_MAX_PX = 220          # reject large terrain washes that slip through
# Champion-icon minimum blob size at the 208px tuning baseline. DISTINCT from
# _MIN_PX (which stays 5 as the confidence baseline + the byte-identical
# detect_team_dots default): _CHAMP_MIN_PX is the higher CHAMPION floor the live
# caller applies via detect_team_dots(champ_min_px=...) so minion / ward /
# structure specks below a champion-icon ring do not inflate the dot count
# (Z2 over-count fix 2026-07-12: the raw detector counted every team-colored
# 8-connected blob, 62-74 dots per SR frame). It scales with crop width like
# _MIN_PX/_MAX_PX (see _champ_floor_px). Kept <= 25 so the 208px fallback-crop
# tests' 25px champion blob still survives, and kept as a REJECT-ONLY filter
# (NOT the conf baseline) so the confidence value stays keyed to _MIN_PX and the
# default detect_team_dots path is byte-identical.
_CHAMP_MIN_PX = 20
# Per-team champion cap the live caller applies (detect_team_dots(max_per_team=)).
# The floor alone cannot reach the Z2 <=10 bar on the corpus frames (a dead-team
# fight or base still leaves a long noise tail), so the top-N highest-confidence
# blobs per team are kept and the rest dropped: <=2*_MAX_PER_TEAM dots total.
_MAX_PER_TEAM = 5
# Mask cap as a FRACTION of total crop pixels (2026-07-08: was a fixed 6000,
# tuned at the 208px coaching-frame crop / 43K px = 13.9%). The native full-res
# grab (~416px at 2560x1440 with MinimapScale 1.62 -> a 416x416 crop, ~173K px;
# NOT the 568px an earlier note assumed) was hitting the old fixed cap on normal
# blue terrain, bailing the whole detection. A fraction is resolution-independent.
_MASK_CAP_FRAC = 0.14  # if either mask exceeds 14% of pixels, frame is garbage
# A rect fraction past this is not a minimap (S144-T-2297); the bound also keeps
# fraction * frame size far from float overflow in crop_minimap's round().
_MAX_RECT_FRAC = 1e6


# S144-T-2297: a detect_team_dots size / cap knob. A bool is not a count (True
# used to cap at 1), a float or str is a caller bug, and a negative floor or cap
# means nothing: refuse them loudly rather than detect with a silently wrong
# threshold. None passes only for the optional knobs. Raises TypeError for a
# non-int (bool included) and ValueError for a negative.
def _count_knob(name: str, value: object, *, optional: bool) -> None:
    if value is None and optional:
        return
    is_np_int = np is not None and isinstance(value, np.integer)
    if isinstance(value, bool) or not (isinstance(value, int) or is_np_int):
        msg = f"{name} must be an int, got {type(value).__name__}"
        raise TypeError(msg)
    if value < 0:
        msg = f"{name} must be >= 0, got {int(value)}"
        raise ValueError(msg)


def _check_knobs(min_px: object, max_px: object, champ_min_px: object,
                 max_per_team: object) -> None:
    """Raise TypeError / ValueError when a detect_team_dots knob is junk."""
    _count_knob("min_px", min_px, optional=False)
    _count_knob("max_px", max_px, optional=False)
    _count_knob("champ_min_px", champ_min_px, optional=True)
    _count_knob("max_per_team", max_per_team, optional=True)


# `rgb` as an (H, W, 3) int16 array, or None when it is unusable: not an array,
# too small, not 3-channel, a non-numeric dtype (str / bytes / object used to
# raise out of astype, S144-T-2297) or a float frame holding a NaN / infinity.
# Non-uint8 numeric frames are clipped to 0..255 first so a wide integer can no
# longer wrap into a bogus colour; a uint8 frame converts exactly as before.
def _as_int16_rgb(rgb: object) -> np.ndarray | None:
    try:
        im = np.asarray(rgb)
    except Exception:  # noqa: BLE001
        return None
    if im.ndim != 3 or im.shape[2] < 3 or im.shape[0] < 3 or im.shape[1] < 3:
        return None
    if im.dtype.kind not in "biuf":
        return None
    im = im[:, :, :3]
    if im.dtype.kind == "f" and not bool(np.isfinite(im).all()):
        return None
    if im.dtype != np.uint8 and im.dtype.kind != "b":
        im = np.clip(im, 0, 255)
    return im.astype(np.int16)


def _components(mask, min_px: int, max_px: int):
    """8-connected components of a boolean mask via flood fill (pure python over
    a coordinate set - fine for the small, saturation-gated minimap masks)."""
    ys, xs = np.where(mask)
    pending = set(zip(ys.tolist(), xs.tolist()))
    out = []
    while pending:
        sy, sx = pending.pop()
        stack = [(sy, sx)]
        comp = [(sy, sx)]
        while stack:
            y, x = stack.pop()
            for dy in (-1, 0, 1):
                for dx in (-1, 0, 1):
                    n = (y + dy, x + dx)
                    if n in pending:
                        pending.discard(n)
                        stack.append(n)
                        comp.append(n)
        if min_px <= len(comp) <= max_px:
            cy = sum(p[0] for p in comp) / len(comp)
            cx = sum(p[1] for p in comp) / len(comp)
            out.append((cx, cy, len(comp)))
    return out


def detect_team_dots(
    rgb,
    *,
    min_px: int = _MIN_PX,
    max_px: int = _MAX_PX,
    champ_min_px: Optional[int] = None,
    max_per_team: Optional[int] = None,
) -> list[dict]:
    """Detect per-team colored blobs in an RGB minimap crop.

    `rgb` is an (H, W, 3) array-like (numpy array or anything np.asarray accepts).
    Returns a list of dicts sorted by descending confidence, each:
        {"team": "blue"|"red", "x_frac": float, "y_frac": float,
         "px": int, "confidence": float}
    x_frac/y_frac are the centroid normalized to [0,1] within the crop.
    Returns [] when numpy is unavailable or the input is unusable.

    champ_min_px (Z2 over-count fix, 2026-07-12): an OPTIONAL champion-icon size
    floor. When set, components smaller than max(min_px, champ_min_px) are
    rejected (minion / ward / structure specks). It does NOT feed the confidence
    formula (which stays keyed to min_px), so the DEFAULT champ_min_px=None is
    byte-identical to prior behavior. The live caller passes _champ_floor_px().

    max_per_team (Z2 over-count fix, 2026-07-12): an OPTIONAL per-team cap. When
    set, only the top-N highest-confidence dots per team survive (dots are already
    conf-sorted, and champions are the largest team-colored blobs). DEFAULT None =
    no cap = byte-identical. The live caller passes max_per_team=_MAX_PER_TEAM, so
    SR frames that raw-counted 62-74 team blobs emit at most 2*N dots (<=N/team).

    The four knobs must be non-negative ints (numpy ints accepted); a bool, a
    float, a str or a negative raises TypeError / ValueError (S144-T-2297). A
    non-numeric array (str / bytes / object dtype) or a float frame holding a
    NaN or infinity is unusable input and returns []; integer and float
    frames are clipped to 0..255 before the int16 cast so a wide integer
    value can no longer wrap into a bogus colour. A uint8 frame is unchanged.
    """
    _check_knobs(min_px, max_px, champ_min_px, max_per_team)
    if np is None:
        return []
    im = _as_int16_rgb(rgb)
    if im is None:
        return []
    H, W, _ = im.shape
    R, G, B = im[:, :, 0], im[:, :, 1], im[:, :, 2]
    mx = np.maximum(np.maximum(R, G), B)
    mn = np.minimum(np.minimum(R, G), B)
    sat = (mx - mn) / np.maximum(mx, 1)

    red_mask = (sat > _SAT_MIN) & (mx > _VAL_MIN_RED) & (mx == R) & (R - G > 45) & (R - B > 35)
    blue_mask = (sat > _SAT_MIN) & (mx > _VAL_MIN_BLUE) & (mx == B) & (B - R > 45) & (B - G > 10)
    mask_cap = max(1, int(H * W * _MASK_CAP_FRAC))
    if int(red_mask.sum()) > mask_cap or int(blue_mask.sum()) > mask_cap:
        return []  # frame is loading / garbage - do not emit noise

    # champ_min_px raises the component-acceptance floor to a champion-icon
    # minimum (reject minion / ward / structure specks) WITHOUT altering the
    # confidence baseline: conf stays keyed to min_px so champ_min_px=None is
    # byte-identical to the pre-Z2 behavior.
    floor = min_px if champ_min_px is None else max(min_px, champ_min_px)

    dots: list[dict] = []
    for team, mask in (("red", red_mask), ("blue", blue_mask)):
        for cx, cy, px in _components(mask, floor, max_px):
            # confidence: blob size scaled into [0,1], saturating around a full
            # champion-icon footprint (~60 px at the live 208px crop).
            conf = max(0.0, min(1.0, (px - min_px) / 55.0))
            dots.append({
                "team": team,
                "x_frac": round(float(cx) / W, 4),
                "y_frac": round(float(cy) / H, 4),
                "px": int(px),
                "confidence": round(conf, 3),
            })
    dots.sort(key=lambda d: d["confidence"], reverse=True)
    if max_per_team is not None:
        # Keep the top-N highest-confidence dots PER TEAM (dots is already sorted
        # by descending confidence). Champions are the largest team-colored blobs,
        # so the biggest survive and the noise tail is dropped - capping SR from
        # 62-74 raw dots to <=2*N. The output stays globally conf-sorted (we
        # iterate + append in sorted order). Byte-identical when max_per_team is
        # None (the default / every existing caller + test).
        kept: list[dict] = []
        per_team: dict = {}
        for d in dots:
            t = d["team"]
            n = per_team.get(t, 0)
            if n < max_per_team:
                kept.append(d)
                per_team[t] = n + 1
        dots = kept
    return dots


def crop_minimap(frame_rgb, minimap_rect: dict, design_w: int = 1920, design_h: int = 1080):
    """Crop the minimap region out of a full game frame.

    `minimap_rect` is the /api/state design-px rect (1920x1080 space). The frame
    is whatever resolution the vision server captured (e.g. 1280x720), so the rect
    is applied as a FRACTION of the frame dimensions, not in absolute px. Returns
    an (h, w, 3) numpy sub-array, or None on bad input.

    Bad input (S144-T-2297) includes a rect value or design size that is not a
    finite real number (a NaN / infinity used to RAISE out of this function;
    a bool or a numeric str was taken as a pixel count) and a design size
    that is not positive.
    """
    if np is None or not isinstance(minimap_rect, dict):
        return None
    fracs = _rect_fractions(minimap_rect, design_w, design_h)
    if fracs is None:
        return None
    try:
        im = np.asarray(frame_rgb)
        FH, FW = im.shape[0], im.shape[1]
    except Exception:  # noqa: BLE001
        return None
    x, y, w, h = fracs
    L = max(0, round(x * FW))
    T = max(0, round(y * FH))
    Rr = min(FW, round((x + w) * FW))
    Bb = min(FH, round((y + h) * FH))
    if Rr - L < 3 or Bb - T < 3:
        return None
    return im[T:Bb, L:Rr]


# (x, y, w, h) of `minimap_rect` as fractions of the design size, or None when
# a value or a design size is not a finite real number, a design size is not
# positive, or a fraction is absurd (|f| > 1e6, so scaling it to a frame can
# never overflow round()).
def _rect_fractions(minimap_rect: dict, design_w: object,
                    design_h: object) -> tuple | None:
    vals = [_finite_real(minimap_rect.get(k)) for k in ("x", "y", "w", "h")]
    dw, dh = _finite_real(design_w), _finite_real(design_h)
    if None in vals or dw is None or dh is None or dw <= 0 or dh <= 0:
        return None
    fracs = (vals[0] / dw, vals[1] / dh, vals[2] / dw, vals[3] / dh)
    if not all(abs(f) <= _MAX_RECT_FRAC for f in fracs):
        return None
    return fracs


# `value` as a finite float when it is a real number, else None. A bool is not
# a pixel coordinate and a str is not a number here; numpy scalars count
# (np.float64 is a float, np.int64 is accepted explicitly).
def _finite_real(value: object) -> float | None:
    if isinstance(value, bool) or (np is not None and isinstance(value, np.bool_)):
        return None
    is_num = isinstance(value, (int, float)) or (
        np is not None and isinstance(value, (np.integer, np.floating)))
    if not is_num:
        return None
    try:
        out = float(value)
    except (OverflowError, ValueError):
        return None
    return out if math.isfinite(out) else None


# --- live integration (I/O; the pure detection above stays unit-testable) -----
# The minimap is grabbed and detected on demand. PRIMARY: a NATIVE full-screen
# grab cropped to the minimap by fraction (~416px, 4x the pixels, no JPEG) so
# champion icons are large + artifact-free. FALLBACK: the :8889 coaching frame
# (1280-downscaled JPEG, ~208px). TTL + rect cached so /api/state (2 Hz) never
# re-grabs mid-window; fail-soft everywhere -> [] on any error.
_VISION_URL = "http://127.0.0.1:8889/latest-frame"
_dots_cache: dict = {"wall": 0.0, "rect": None, "dots": [], "good_wall": 0.0}

# S144-T-2294: the :8889 relay is loopback and token-gated. The process-default
# urllib opener honours HTTP_PROXY / the registry proxy even for 127.0.0.1
# (urllib.request.proxy_bypass("127.0.0.1:8889") is False with HTTP_PROXY set,
# measured), which handed the request AND its X-RC-Token to the proxy, and it
# followed a redirect off :8889 with the token still attached. Same private
# opener shape as dashboard/routes_vision_calibrator.py _OPENER.
# A 1280x720 JPEG frame is a few hundred KB of base64; anything past this cap
# is not a frame, so it is refused instead of buffered whole.
_FRAME_MAX_BYTES = 32 * 1024 * 1024


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Refuse every redirect: the token never follows one off the relay."""

    @staticmethod
    def redirect_request(*_args: object, **_kwargs: object) -> None:
        """Answer None, which makes urllib raise instead of following."""
        return


_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect)

# S144-T-2296: one WARNING per failure streak per kind ("compute", "identity",
# "worker", "spawn"); a success of that kind ends its streak. Every site used
# to swallow silently, so a deterministic bug read as "grab failed" forever.
_fail_streaks: dict = {}
_streak_lock = threading.Lock()


# function:line of the innermost frame of `exc` - a place, never the text, and
# never a filesystem path.
def _failure_site(exc: BaseException) -> str:
    frames = traceback.extract_tb(exc.__traceback__)
    if not frames:
        return "?"
    return f"{frames[-1].name}:{frames[-1].lineno}"


# Warn once for the first failure of a streak: the exception TYPE and the
# raising site only. The message text is never logged (a payload or path can
# ride in it); later failures of the same streak go to DEBUG.
def _note_failure(kind: str, exc: BaseException) -> None:
    """Record a failure of `kind`; WARN only when it starts a streak."""
    with _streak_lock:
        first = not _fail_streaks.get(kind)
        _fail_streaks[kind] = True
    name = type(exc).__name__
    if first:
        _log.warning("minimap dots: %s failed (%s at %s); repeats are logged at "
                     "DEBUG until it succeeds", kind, name, _failure_site(exc))
    else:
        _log.debug("minimap dots: %s failed again (%s)", kind, name)


def _note_ok(kind: str) -> None:
    """End the failure streak of `kind`, so its next failure warns again."""
    with _streak_lock:
        _fail_streaks.pop(kind, None)


# S144-T-2298: the cache used to hand out its own list, so a caller that
# appended to it or edited a dot changed what the next poll was served. Dots
# hold only scalars, so a shallow dict copy is a full copy.
def _copy_dots(dots: list) -> list:
    return [dict(d) if isinstance(d, dict) else d for d in dots]


# Background stale-while-revalidate (2026-07-11): the expensive native grab +
# blob detect (~2s) must not run on the /api/state hot path. current_minimap_dots
# (background=True) serves the cached value and refreshes on this single daemon
# worker; _refreshing (guarded by _refresh_lock) caps it to one in-flight pass.
_refresh_lock = threading.Lock()
_refreshing = False

# Size-threshold baseline: _MIN_PX/_MAX_PX were tuned on the 208px coaching-frame
# crop; _scaled_size_bounds rescales them to the actual crop width so the native
# 416px crop detects the SAME physical footprints (resolution-invariant).
_TUNED_CROP_W = 208.0

# Hold last-good dots across a TRANSIENT grab failure (crop is None / an
# exception) so a momentary miss does not flicker /api/state.zoi (and the
# overlay) to empty ~1 Hz. Strictly greater than the 1.5s TTL so a real
# game-end (persistent failure) still expires the hold within ~2 polls. A
# legit-empty frame (grab succeeded, no champions in view) is NOT held - it
# passes through as [] so the overlay clears when the game genuinely ends.
_HOLD_LAST_GOOD_S = 3.0


def _native_grab_enabled() -> bool:
    """RC_ZOI_NATIVE_GRAB gates the high-res native minimap grab (default ON,
    2026-07-01). The 1280 self-grab downscale + JPEG left champion icons too
    small/blurry for reliable detection; the native grab gives a ~416px crop.
    Set RC_ZOI_NATIVE_GRAB=0 to force the legacy coaching-frame crop."""
    return os.environ.get("RC_ZOI_NATIVE_GRAB", "1").strip().lower() \
        not in ("0", "false", "no", "off", "")


def _identity_enabled() -> bool:
    """RC_ZOI_IDENTITY gates the per-dot champion identity pass (spec E-1,
    DEFAULT ON since 2026-07-08 - operator asked for minimap identity display).
    Flag off is byte-identical to the pre-identity behavior. Mirrors the
    RC_ZOI_NATIVE_GRAB env pattern above, with the same default (ON).
    Set RC_ZOI_IDENTITY=0 to disable."""
    return os.environ.get("RC_ZOI_IDENTITY", "1").strip().lower() \
        not in ("0", "false", "no", "off", "")


def _live_roster() -> list:
    """The <=10 champion display names from the Live Client allPlayers list
    (the ``championName`` naming of ``VisionTracker._compute_enemies`` in core/vision_tracker.py), via the shared liveclient_cache.
    Fail-soft: no game / relay down / malformed payload -> []."""
    try:
        from core.liveclient_cache import get as _lc_get
        snap = _lc_get()
        data = snap.data
        players = data.get("allPlayers") if isinstance(data, dict) else None
        out = []
        for p in players or []:
            if not isinstance(p, dict):
                continue
            champ = p.get("championName")
            if isinstance(champ, str) and champ.strip():
                out.append(champ.strip())
        return out
    except Exception:  # noqa: BLE001 - roster is best-effort, never blocks dots
        return []


def _scaled_size_bounds(crop_w) -> tuple[int, int]:
    """Rescale (_MIN_PX, _MAX_PX) from the 208px tuning baseline to `crop_w` by
    LINEAR ratio (2026-07-08: was area / quadratic, but champion minimap icons
    are FIXED pixel size  -  they don't scale with crop width). A native 416px
    crop (2x linear) has the same ~27px icon; a 568px crop also has ~27px.
    Linear scaling keeps the thresholds anchored to the pixel density, not the
    area, so the same physical objects pass through."""
    sc = _width_scale(crop_w)
    if sc is None:
        return _MIN_PX, _MAX_PX
    minpx = max(_MIN_PX, round(_MIN_PX * sc))
    maxpx = max(minpx + 1, round(_MAX_PX * sc))
    return minpx, maxpx


def _champ_floor_px(crop_w) -> int:
    """Champion-icon minimum blob size for `crop_w`, scaled from the 208px
    baseline with the SAME linear pixel-density model as _scaled_size_bounds
    (icons are a fixed physical size, so linear not area). Below this a team-
    colored blob is minion / ward / structure noise, not a champion dot. This is
    a SEPARATE floor from _scaled_size_bounds so the latter stays pinned to
    _MIN_PX (its own regression tests assert that); the live caller passes this
    to detect_team_dots(champ_min_px=...). Never drops below _CHAMP_MIN_PX for
    small crops; garbage input degrades to the baseline."""
    sc = _width_scale(crop_w)
    if sc is None:
        return _CHAMP_MIN_PX
    return max(_CHAMP_MIN_PX, round(_CHAMP_MIN_PX * sc))


# An infinite width used to raise OverflowError out of round() (S144-T-2297);
# a NaN already read as the baseline and still does. max(1, crop_w / 208) for a
# finite width, else None (the caller's baseline).
def _width_scale(crop_w: object) -> float | None:
    try:
        w = float(crop_w)
    except (TypeError, ValueError, OverflowError):
        return None
    if not math.isfinite(w):
        return None
    return max(1.0, w / _TUNED_CROP_W)


def _grab_obs_minimap(minimap_rect):
    """OBS occlusion-proof minimap crop (ZOI plan spec O, 2026-07-05).

    Config-gated on ``obs.frame_source`` (DEFAULT OFF). When enabled, the OBS
    GetSourceScreenshot frame (source-scoped Game Capture - the RC overlay on
    top of the game never appears in it) is decoded and cropped exactly like
    the GDI path. ANY failure (flag off, OBS down, PIL absent, decode error)
    returns None so the caller falls back to the GDI grab - flag off is
    byte-identical to prior behavior."""
    if np is None or not isinstance(minimap_rect, dict):
        return None
    try:
        from core.obs_frame_source import get_obs_frame, obs_frame_source_enabled
        if not obs_frame_source_enabled():
            return None
        raw = get_obs_frame()
        if not raw:
            return None
        import io as _io

        from PIL import Image as _Image
        img = _Image.open(_io.BytesIO(raw)).convert("RGB")
        return crop_minimap(np.asarray(img), minimap_rect)
    except Exception:  # noqa: BLE001 - never let the OBS lane break /api/state
        return None


def _grab_native_minimap(minimap_rect):
    """High-res minimap crop from a NATIVE full-screen grab (no 1280 downscale,
    no JPEG). ~416px vs the 208px coaching-frame crop = 4x the pixels + clearer
    icons. Same single-GDI-BitBlt grab as the vision self-grab
    (vision_server/_frame.py) so there are no new multi-monitor assumptions -
    only the resolution differs. Returns (H, W, 3) uint8 or None (PIL absent /
    headless / grab error / bad rect).

    Spec O (2026-07-05): when config ``obs.frame_source`` is on, the OBS
    occlusion-proof frame is preferred; ANY OBS failure falls back to the GDI
    BitBlt below. Flag off (default) short-circuits inside _grab_obs_minimap
    and this function behaves exactly as before."""
    if np is None or not isinstance(minimap_rect, dict):
        return None
    obs_crop = _grab_obs_minimap(minimap_rect)
    if obs_crop is not None:
        return obs_crop
    try:
        from PIL import ImageGrab
    except Exception:  # noqa: BLE001 - headless / PIL absent
        return None
    try:
        full = ImageGrab.grab()
        if full is None:
            return None
        return crop_minimap(np.asarray(full.convert("RGB")), minimap_rect)
    except Exception:  # noqa: BLE001 - never let a grab hiccup break /api/state
        return None


def _grab_frame_minimap(minimap_rect):
    """Fallback: crop the minimap from the :8889 coaching frame (1280-downscaled
    JPEG, ~208px). Lower fidelity than _grab_native_minimap. Returns (H, W, 3)
    or None on any failure.

    S144-T-2294: fetched through the private _OPENER (no proxy, no redirect)
    with the body capped at _FRAME_MAX_BYTES; a non-str "b64" is no frame."""
    try:
        import base64 as _b64
        import io as _io
        import json as _json

        from PIL import Image as _Image

        from core.vision_token import get_vision_token as _tok
        req = urllib.request.Request(_VISION_URL, headers={"X-RC-Token": _tok()})
        cap = _FRAME_MAX_BYTES
        with _OPENER.open(req, timeout=1.5) as r:
            body = r.read(cap + 1)
        if len(body) > cap:
            _log.debug("minimap frame fetch: body over the %d-byte cap", cap)
            return None
        data = _json.loads(body)
        b64 = data.get("b64") if isinstance(data, dict) else None
        if not b64 or not isinstance(b64, str):
            return None
        img = _Image.open(_io.BytesIO(_b64.b64decode(b64))).convert("RGB")
        return crop_minimap(np.asarray(img), minimap_rect)
    except Exception:  # noqa: BLE001
        return None


def _compute_and_cache_dots(minimap_rect: dict,
                            roster: Optional[list]) -> list[dict]:
    """The EXPENSIVE grab + detect + cache-update. Shared by the synchronous
    path and the background-refresh worker so both stamp _dots_cache the same
    way. Computes its own wall timestamp so a background refresh stamps the
    cache at compute time. Returns the fresh dots, last-good on a transient
    grab failure, or []."""
    import time as _time
    now = _time.time()
    rect_sig = (minimap_rect.get("x"), minimap_rect.get("y"),
                minimap_rect.get("w"), minimap_rect.get("h"))
    try:
        crop = _grab_native_minimap(minimap_rect) if _native_grab_enabled() else None
        if crop is None:
            crop = _grab_frame_minimap(minimap_rect)
        # crop None (or zero-size) => the GRAB failed (both grabbers return None
        # on failure); a non-None crop that simply detects no champions is a
        # LEGIT-empty frame. These diverge below: a failed grab holds last-good,
        # a legit-empty frame clears.
        grab_failed = crop is None or getattr(crop, "size", 0) == 0
        if grab_failed:
            dots = []
        else:
            minpx, maxpx = _scaled_size_bounds(crop.shape[1])
            dots = detect_team_dots(
                crop, min_px=minpx, max_px=maxpx,
                champ_min_px=_champ_floor_px(crop.shape[1]),
                max_per_team=_MAX_PER_TEAM,
            )
            if dots and _identity_enabled():
                try:
                    names = roster if roster is not None else _live_roster()
                    if names:
                        from core.minimap_identity import identify_dots as _identify
                        dots = _identify(crop, dots, names)
                        _note_ok("identity")
                except Exception as exc:  # noqa: BLE001 - identity is additive, never blocks presence
                    _note_failure("identity", exc)
        _note_ok("compute")
    except Exception as exc:  # noqa: BLE001 - a grab/detect exception is a failure, not empty
        _note_failure("compute", exc)
        grab_failed = True
        dots = []

    if dots:
        # Fresh detection: stamp everything incl. the good-frame anchor. The
        # cache keeps its own copy (S144-T-2298) so the caller owns `dots`.
        _dots_cache.update(wall=now, rect=rect_sig, dots=_copy_dots(dots),
                           good_wall=now)
        return dots
    if (grab_failed and _dots_cache["dots"]
            and _dots_cache["rect"] == rect_sig
            and (now - _dots_cache["good_wall"]) < _HOLD_LAST_GOOD_S):
        # Transient grab failure within the hold window: serve last-good so a
        # momentary miss does not flicker the overlay to empty. Refresh the TTL
        # wall only - keep good_wall + dots so the window still expires at a
        # real game-end (persistent failure) instead of holding forever.
        _dots_cache["wall"] = now
        return _copy_dots(_dots_cache["dots"])
    # Legit-empty frame (grab succeeded, no champions), OR the hold window has
    # elapsed, OR the rect changed: clear.
    _dots_cache.update(wall=now, rect=rect_sig, dots=[])
    return []


def _spawn_dots_refresh(minimap_rect: dict, roster: Optional[list]) -> None:
    """Kick a single daemon thread to recompute the dots off the caller's hot
    path (stale-while-revalidate). At most one refresh is in flight; a stale
    call while one runs is a no-op (the running refresh repopulates the cache).
    daemon=True so a hung grab never blocks interpreter shutdown.

    S144-T-2295: a Thread() / start() that raises (no thread can be started,
    interpreter shutdown) used to leave _refreshing True for the life of the
    process, so no refresh ever ran again and the last dots were served
    forever, and the RuntimeError escaped to the caller. The flag is now
    released and the failure warned; the next stale poll retries."""
    global _refreshing
    with _refresh_lock:
        if _refreshing:
            return
        _refreshing = True

    def _run():
        try:
            _compute_and_cache_dots(minimap_rect, roster)
            _note_ok("worker")
        except Exception as exc:  # noqa: BLE001 - the worker must never escape
            _note_failure("worker", exc)
        finally:
            _release_refresh()

    try:
        threading.Thread(target=_run, name="minimap-dots-refresh",
                         daemon=True).start()
    except RuntimeError as exc:  # "can't start new thread" / interpreter shutdown
        _release_refresh()
        _note_failure("spawn", exc)
        return
    _note_ok("spawn")


def _release_refresh() -> None:
    """Mark no refresh in flight, so the next stale poll may start one."""
    global _refreshing
    with _refresh_lock:
        _refreshing = False


def current_minimap_dots(minimap_rect: Optional[dict], ttl_s: float = 1.5,
                         roster: Optional[list] = None,
                         background: bool = False) -> list[dict]:
    """Grab the minimap and detect team dots. Prefers the NATIVE full-res grab
    (RC_ZOI_NATIVE_GRAB, default ON) for 4x the pixels; falls back to the :8889
    coaching-frame crop. TTL + rect cached. Returns [] on any failure (no vision
    server, numpy missing, headless, bad rect) so callers can stamp it blindly.

    Spec E-1 (2026-07-05): when RC_ZOI_IDENTITY is on (DEFAULT ON since
    2026-07-08, see _identity_enabled; an older note here said off), an
    additive champion-identity pass (core/minimap_identity.identify_dots)
    annotates dots with {"champion", "identity_confidence"} scoped to
    `roster` (or, when None, the Live Client allPlayers roster). Flag off is
    byte-identical to prior behavior; an identity failure degrades to the
    plain presence dots, never [].

    background (2026-07-11): when True, a cache miss runs the EXPENSIVE
    recompute on a daemon thread (stale-while-revalidate) and the call returns
    the last-cached dots immediately, so the ~2s native grab + blob detect never
    blocks the caller. dashboard/_state_builder passes background=True: the CV
    was landing on the /api/state hot path and stalling every poller (the
    in-game overlay poll timed out -> the HUD never flipped). Default False keeps
    the synchronous behavior (tests + any inline caller).

    Every return is a caller-owned copy (S144-T-2298): mutating it never
    changes what the next poll is served."""
    if np is None or not isinstance(minimap_rect, dict):
        return []
    import time as _time
    now = _time.time()
    rect_sig = (minimap_rect.get("x"), minimap_rect.get("y"),
                minimap_rect.get("w"), minimap_rect.get("h"))
    if (now - _dots_cache["wall"]) < ttl_s and _dots_cache["rect"] == rect_sig:
        return _copy_dots(_dots_cache["dots"])
    if background:
        # Stale: refresh off the hot path, serve the last value now. Only serve
        # last-good when the rect still matches (a rect change invalidates the
        # cached geometry); otherwise [] until the background pass repopulates.
        _spawn_dots_refresh(minimap_rect, roster)
        if _dots_cache["rect"] == rect_sig:
            return _copy_dots(_dots_cache["dots"])
        return []
    return _compute_and_cache_dots(minimap_rect, roster)
