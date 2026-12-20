# arch: OCR pipeline (Tesseract) | section=vision | frozen=no
"""
core/vision_tesseract.py - Local Tesseract OCR for cheap League fields.

Replaces Sonnet vision for fields that are just numbers or fixed-format text
(gold, HP, mana, level, timer, CS, KDA). Drops latency from ~2s+cost to
~50ms+free per field. Sonnet still handles full-scene understanding.

Region bboxes live in data/vision_regions.json (created on first read from
defaults); a per-HUD profile from core/vision_profiles wins over it. Edit the
file or save a profile to recalibrate: the next read sees the change.

Usage from coaches:
    from core.vision_tesseract import read_fast_fields
    fields = read_fast_fields(latest_frame_b64, fields=["gold", "level", "timer"])
    # -> {"gold": 1542, "level": 11, "timer": "14:38"}
"""
import base64
import io
import json
import logging
import os.path
import string
import threading
import time
from pathlib import Path
from typing import Iterable, Optional

from core.failed_load_gate import FailedLoadGate

_log = logging.getLogger("rc.vision_tesseract")
_APP_DIR = Path(__file__).parent.parent

_TESSERACT_DEFAULT = r"C:\Program Files\Tesseract-OCR\tesseract.exe"
# Optional env override for a non-default Tesseract install (portability;
# refactor-plan P4.2). When set, RC_TESSERACT_CMD is tried before the
# hardcoded default so a clean-machine / bundled install can point at its own
# binary with no code edit. Unset -> behavior is unchanged.
_TESSERACT_ENV = "RC_TESSERACT_CMD"
_REGIONS_FILE = _APP_DIR / "data" / "vision_regions.json"

# Hard ceiling on a single tesseract.exe invocation (deep-audit P2-W1-E,
# 2026-06-11). pytesseract's default timeout=0 waits on the child process
# UNBOUNDED; one hung tesseract.exe would pin a read_fast_fields pool
# thread forever and they accumulate across coach ticks. On expiry
# pytesseract kills the child and raises RuntimeError, which the existing
# per-field except paths absorb (field omitted for that tick). Normal OCR
# is ~50ms; 10s is a generous loaded-box margin, not a tuning knob.
_TESS_TIMEOUT_S = 10.0

# AUDIT 2026-04-28 (proposal 1.6): regions are calibrated against this base
# resolution; bboxes scale proportionally for any other detected frame size.
# Override per-deployment by adding a top-level `_base: [W, H]` entry in
# data/vision_regions.json (e.g., for an ultrawide-native calibration).
BASE_W, BASE_H = 1920, 1080

# Best-guess defaults for League at 1920x1080 borderless.
# CALIBRATE against a real in-game frame and persist to vision_regions.json.
# Format: [left, top, right, bottom]
_DEFAULT_REGIONS = {
    "timer": [905, 0,    1015, 32],     # top center MM:SS
    "level": [754, 1031, 802,  1075],   # bottom-left of portrait
    "hp":    [880, 996,  1100, 1018],   # HP bar text overlay
    "mana":  [880, 1020, 1100, 1042],   # mana bar text overlay
    "gold":  [1380, 1054, 1450, 1078],  # below items
    "cs":    [1700, 705,  1760, 730],   # near minimap top
    "kda":   [1620, 705,  1700, 730],   # near minimap top
}

# Sanity bound on a calibrated coordinate, as in the calibrator's save check: a
# crop is allocated at box size, so an absurd box would exhaust memory.
_COORD_MAX = 10000

_REGIONS_CACHE: Optional[dict] = None
_REGIONS_GATE = FailedLoadGate()  # RM-443: see _legacy_table()
_BASE_CACHE: tuple = (BASE_W, BASE_H)
# (table, signature) of the last load. The signature is compared only while
# `table` IS _REGIONS_CACHE, so a table installed by hand is never replaced.
_REGIONS_SOURCE: tuple = (None, None)
# Regions and base are one fact in two globals: both change under this lock.
_REGIONS_LOCK = threading.RLock()


def _file_stamp(path: Path) -> Optional[tuple]:
    """Return what changes when ``path`` is rewritten, or None if it is absent."""
    try:
        st = path.stat()
    except OSError:
        return None
    return (st.st_mtime_ns, st.st_size)


def _regions_signature() -> Optional[tuple]:
    """Return the live HUD key plus a stamp of every file a load would consult.

    None when it cannot be told; the table in use then stays in use.
    """
    try:
        from core import vision_profiles as vp
        key = vp.active_config_key()
        seed = key.split("|", 1)[0]  # the resolution-only seed profile
        return (key, _file_stamp(vp.profile_path(key)),
                _file_stamp(vp.profile_path(seed)), _file_stamp(_REGIONS_FILE))
    except Exception as exc:  # noqa: BLE001
        _log.debug("vision region signature failed: %s", exc)
        return None


def _is_stale(old: Optional[tuple], new: Optional[tuple]) -> bool:
    """Return True when the calibration changed between two signatures."""
    if old is None or new is None or old == new:
        return False
    # "unknown" is game.cfg caught mid-write: keep the known HUD's table.
    return new[0] != "unknown" or old[0] == "unknown"


def _usable_box(box: object) -> bool:
    """Return True for four in-range numbers spanning a non-empty box.

    A NaN is refused by the last line: every comparison with it is False.
    """
    if not isinstance(box, (list, tuple)) or len(box) != 4:
        return False
    for c in box:
        if isinstance(c, bool) or not isinstance(c, (int, float)):
            return False
        if abs(c) > _COORD_MAX:
            return False
    return box[2] > box[0] and box[3] > box[1]


def _named_regions(raw: dict, where: str) -> dict:
    """Copy the boxes of ``raw``, minus the ``_`` metadata keys.

    An unusable box stays, so tools/calibrate_vision.py can name it to the
    operator; the readers skip it, and it costs its own field only.
    """
    named = {k: list(v) for k, v in raw.items()
             if not k.startswith("_") and isinstance(v, (list, tuple))}
    bad = sorted(k for k, v in named.items() if not _usable_box(v))
    if bad:
        _log.warning("%s: unusable region box(es), not read: %s", where, bad)
    return named


def _profile_table() -> Optional[tuple]:
    """Return ``(regions, base)`` from the active per-HUD profile, else None."""
    # This wires the profile store (core/vision_profiles) into the OCR hot path so
    # a 2560x1440 native calibration is used at its own base (no 1920->native
    # scaling drift, no halved-frame tiny-text; memory
    # reference_vision_ocr_capture_pipeline). Fail-soft: any error, or a profile
    # with no usable box or base, falls through to vision_regions.json.
    #
    # RM-26: a tier-2 "resolution_seed" answer counts too. load_profile already
    # enforces precedence (a readable exact per-config profile is returned
    # first), so accepting the seed here can never shadow a calibration.
    # This does NOT change any crop: _scale_bbox below rescales by
    # frame / _BASE_CACHE, so W/1920-prescaled boxes at base (W,H) and 1080p
    # boxes at base (1920,1080) yield identical rects (measured 0 of 21
    # differing at native and half-frame). What it fixes is the region table
    # and _BASE_CACHE describing the real resolution instead of a 1080p
    # fiction, which is what the reference-still size check keys off.
    # "legacy_seed" is still REJECTED on purpose: the legacy path below reads
    # the file's own ``_base`` metadata, which load_profile's tier 3 drops.
    try:
        from core.vision_profiles import load_profile, validate_base
        prof = load_profile()
        if prof.get("source") not in ("profile", "resolution_seed"):
            return None
        ok, err, base = validate_base(prof.get("base") or [BASE_W, BASE_H])
        if not ok:
            _log.warning("vision profile ignored: %s", err)
            return None
        regions = _named_regions(prof.get("regions") or {}, "vision profile")
        usable = any(_usable_box(box) for box in regions.values())
        return (regions, tuple(base)) if usable else None
    except Exception as exc:  # noqa: BLE001
        _log.debug("vision profile load failed, using legacy regions: %s", exc)
        return None


def _legacy_table() -> Optional[tuple]:
    """Return ``(regions, base)`` from vision_regions.json, None when unreadable."""
    # RM-443: a failed read of an EXISTING calibration file is not cached
    # (it used to pin the defaults for the process lifetime) - the defaults
    # serve while the gate backs off, then the file is re-read. An ABSENT
    # file is the fresh-install state and still caches + seeds defaults.
    if not _REGIONS_FILE.exists():
        regions = dict(_DEFAULT_REGIONS)
        try:
            # Atomic tmp+replace (deep-audit P2-W1-E): the file is read by
            # other threads/processes (reload_regions, calibration tools);
            # a bare write_text could expose a partial file.
            from core.polled_json import atomic_write_json
            atomic_write_json(_REGIONS_FILE, regions)
        except Exception as exc:  # noqa: BLE001
            _log.debug("vision_regions.json defaults write failed: %s", exc)
        return (regions, (BASE_W, BASE_H))
    if not _REGIONS_GATE.should_attempt():
        return None
    try:
        from core.vision_profiles import validate_base
        # utf-8-sig: Notepad can save the hand-edited file with a BOM.
        data = json.loads(_REGIONS_FILE.read_text(encoding="utf-8-sig"))
        regions = _named_regions(data, "vision_regions.json")
        ok, err, base = validate_base(data.get("_base", [BASE_W, BASE_H]))
    except Exception as exc:  # noqa: BLE001
        if _REGIONS_GATE.record_failure():
            _log.warning("vision_regions.json load failed: %s - using defaults", exc)
        return None
    _REGIONS_GATE.record_success()
    if not ok:
        _log.warning("vision_regions.json: _base ignored: %s", err)
        base = (BASE_W, BASE_H)
    return (regions, tuple(base))


def _regions() -> dict:
    """Return the region table: the active HUD profile, else the legacy file.

    A top-level `_base: [W, H]` key, if present, declares the resolution
    the bboxes were calibrated against (used by `_scale_bbox` to scale at
    crop time for frames of other sizes). Other underscore-prefixed keys
    are reserved metadata and are stripped from the returned region dict.

    The table is cached until the live HUD settings or a calibration file
    change, so a save or a HUD switch needs no restart (S144-T-3295). While
    vision_regions.json cannot be read, the same HUD's last good table stays in
    use; a profile that cannot be read counts as absent (see load_profile).
    """
    global _REGIONS_CACHE, _BASE_CACHE, _REGIONS_SOURCE
    with _REGIONS_LOCK:
        # Taken BEFORE the load: a write landing during it forces a re-read.
        signature = _regions_signature()
        loaded, old = _REGIONS_SOURCE
        if _REGIONS_CACHE is not None and (
                loaded is not _REGIONS_CACHE or not _is_stale(old, signature)):
            return _REGIONS_CACHE
        table = _profile_table() or _legacy_table()
        if table is None:
            if _REGIONS_CACHE is not None and old[0] == signature[0]:
                return _REGIONS_CACHE
            _REGIONS_CACHE = None
            _BASE_CACHE = (BASE_W, BASE_H)
            return dict(_DEFAULT_REGIONS)
        _REGIONS_CACHE, _BASE_CACHE = table
        _REGIONS_SOURCE = (_REGIONS_CACHE, signature)
        return _REGIONS_CACHE


def _region_table() -> tuple:
    """Return ``(regions, base)`` as one consistent pair."""
    with _REGIONS_LOCK:
        return (_regions(), _BASE_CACHE)


def _scale_bbox(bbox, frame_w: int, frame_h: int,
                base: Optional[tuple] = None) -> tuple:
    """Scale a bbox calibrated at ``base`` (default _BASE_CACHE) to the actual
    frame size. No-op when the frame matches the base."""
    base_w, base_h = base or _BASE_CACHE
    if frame_w == base_w and frame_h == base_h:
        return tuple(bbox)
    sx = frame_w / base_w
    sy = frame_h / base_h
    left, top, right, bottom = bbox
    return (int(left * sx), int(top * sy), int(right * sx), int(bottom * sy))


def reload_regions() -> None:
    global _REGIONS_CACHE, _BASE_CACHE, _REGIONS_SOURCE
    with _REGIONS_LOCK:
        _REGIONS_CACHE = None
        _REGIONS_SOURCE = (None, None)
        _BASE_CACHE = (BASE_W, BASE_H)
        _REGIONS_GATE.reset()


def _tesseract_candidates() -> list:
    """Ordered tesseract.exe candidates: the ``RC_TESSERACT_CMD`` env override
    first (if set), then the hardcoded default install path."""
    out = []
    env = os.environ.get(_TESSERACT_ENV)
    if env:
        out.append(env)
    out.append(_TESSERACT_DEFAULT)
    return out


def _ensure_tesseract() -> None:
    """Pin pytesseract to a valid tesseract.exe if not already resolvable.

    Resolution order: a cmd already set on pytesseract (PATH) wins; otherwise
    the first existing candidate from ``_tesseract_candidates`` (env override,
    then default) is pinned. A non-default install points at its own binary via
    ``RC_TESSERACT_CMD`` with no code edit (refactor-plan P4.2 portability)."""
    import pytesseract
    cmd = pytesseract.pytesseract.tesseract_cmd
    if cmd and Path(cmd).is_file():
        return
    for cand in _tesseract_candidates():
        if cand and Path(cand).is_file():
            pytesseract.pytesseract.tesseract_cmd = cand
            return


def _decode_img(img_b64: str):
    from PIL import Image
    return Image.open(io.BytesIO(base64.b64decode(img_b64)))


def _crop(img, bbox):
    return img.crop(bbox)


def _color_correct(img):
    """Native-res color-correction: histogram-stretch the grayscale so dim HUD
    glyphs (a native 2560x1440 crop lit by a colored bar or a dark scene behind
    it can leave the white text well under a fixed 180 threshold) are pulled
    toward 255 before binarize. autocontrast is monotonic - it never inverts
    polarity, so bright-on-dark stays bright-on-dark. Fail-soft: on any PIL
    error the input grayscale is returned unchanged."""
    g = img.convert("L")
    try:
        from PIL import ImageOps
        return ImageOps.autocontrast(g, cutoff=1)
    except Exception:  # noqa: BLE001
        return g


def _preprocess(img, scale: int = 4, threshold: int = 180, settings: Optional[dict] = None):
    """Color-correct + upscale + hard binarize. Tuned for League's white HUD
    text on colored bars (HP green, mana blue) where contrast-only
    preprocessing leaves the foreground too thin for Tesseract. The
    color-correct step (native-res enhancement, memory
    reference_vision_ocr_capture_pipeline) stretches dim glyphs above the
    threshold before binarize so a native crop is not dropped.

    When the active HUD settings flag ``color_correction_needed`` (a non-neutral
    ColorBrightness/Contrast/Gamma), the frame is first inverse-corrected toward
    neutral (R95). ``settings`` overrides the process-wide default installed via
    ``configure_hud_color``; None uses that default. On the neutral path the body
    stays byte-identical to the pre-R95 behavior (no correction call)."""
    from PIL import Image
    s = settings if settings is not None else _HUD_COLOR
    if s.get("color_correction_needed"):
        img = _apply_color_correction(img, s.get("color") or {})
    g = _color_correct(img).resize((img.width * scale, img.height * scale), Image.LANCZOS)
    return g.point(lambda p: 255 if p > threshold else 0)


def _apply_color_correction(img, color: dict):
    """Inverse-correct League ColorBrightness/ColorContrast/ColorGamma (0.0-1.0,
    0.5 neutral) so a game-shifted frame is pulled toward neutral before OCR
    (R95). Each slider's deviation from 0.5 maps to an inverse enhancement factor
    (0.5 -> 1.0, i.e. no change); factors are clamped to a modest [0.3, 3.0].
    Brightness + contrast go through PIL ImageEnhance, gamma through a .point()
    LUT on the RGB image. Neutral / absent sliders are an effective no-op (the
    input is returned untouched). Fail-soft: returns ``img`` unchanged on any
    PIL error."""
    neutral = 0.5  # League slider midpoint (ColorPalette default 0 handled elsewhere)
    try:
        from PIL import ImageEnhance

        def _slider(key):
            try:
                return float(color.get(key))
            except (TypeError, ValueError):
                return neutral

        def _factor(val):
            # deviation-from-neutral -> inverse gain (brighter game -> darker fix)
            f = 1.0 - 2.0 * (val - neutral)
            return max(0.3, min(3.0, f))

        bright = _factor(_slider("ColorBrightness"))
        contrast = _factor(_slider("ColorContrast"))
        gdev = _slider("ColorGamma") - neutral
        if abs(bright - 1.0) <= 1e-6 and abs(contrast - 1.0) <= 1e-6 and abs(gdev) <= 1e-6:
            return img  # all-neutral / absent -> true no-op
        out = img.convert("RGB")
        if abs(bright - 1.0) > 1e-6:
            out = ImageEnhance.Brightness(out).enhance(bright)
        if abs(contrast - 1.0) > 1e-6:
            out = ImageEnhance.Contrast(out).enhance(contrast)
        if abs(gdev) > 1e-6:
            exp = max(0.3, min(3.0, 1.0 + 2.0 * gdev))
            lut = [max(0, min(255, round(((i / 255.0) ** exp) * 255))) for i in range(256)]
            out = out.point(lut * 3)
        return out
    except Exception:  # noqa: BLE001
        return img


def _ocr_int(img, allowlist: str = string.digits) -> Optional[int]:
    import pytesseract
    s = pytesseract.image_to_string(
        _preprocess(img),
        config=f"--oem 3 --psm 7 -c tessedit_char_whitelist={allowlist}",
        timeout=_TESS_TIMEOUT_S,
    ).strip()
    digits = "".join(ch for ch in s if ch.isdigit())
    return int(digits) if digits else None


def _ocr_timer(img) -> Optional[str]:
    """League MM:SS clock; tolerates leading/trailing junk."""
    import pytesseract
    s = pytesseract.image_to_string(
        _preprocess(img),
        config="--oem 3 --psm 7 -c tessedit_char_whitelist=0123456789:",
        timeout=_TESS_TIMEOUT_S,
    ).strip()
    if ":" in s:
        parts = s.split(":")
        if len(parts) == 2 and all(p.isdigit() for p in parts):
            mm, ss = int(parts[0]), int(parts[1])
            if 0 <= mm < 100 and 0 <= ss < 60:
                return f"{mm}:{ss:02d}"
    return None


def _ocr_kda(img) -> Optional[str]:
    """KDA in 'K/D/A' format. Returns the literal string or None."""
    import pytesseract
    s = pytesseract.image_to_string(
        _preprocess(img),
        config="--oem 3 --psm 7 -c tessedit_char_whitelist=0123456789/",
        timeout=_TESS_TIMEOUT_S,
    ).strip()
    parts = [p for p in s.split("/") if p.isdigit()]
    if len(parts) == 3:
        k, d, a = (int(p) for p in parts)
        if all(0 <= x <= 99 for x in (k, d, a)):
            return f"{k}/{d}/{a}"
    return None


def _ocr_hp_mana(img) -> Optional[int]:
    """HP/mana bar text format 'CURR / MAX'. Returns CURR (current value)."""
    import pytesseract
    s = pytesseract.image_to_string(
        _preprocess(img),
        config="--oem 3 --psm 7 -c tessedit_char_whitelist=0123456789/",
        timeout=_TESS_TIMEOUT_S,
    ).strip()
    parts = [p for p in s.split("/") if p.isdigit()]
    if parts:
        v = int(parts[0])
        if 0 <= v <= 99999:
            return v
    return None


def _bar_fill_pct(img, color: str = "green", settings: Optional[dict] = None) -> Optional[int]:
    """Estimate bar fill percentage by counting matching color pixels per
    column. Walks left->right; the rightmost column with >=30% matching
    pixels marks the fill edge. Returns 0-100: 0 when no column matches (an
    empty bar), None when the crop is too small to hold one.

    When the active HUD settings flag ``colorblind`` (a non-zero ColorPalette
    re-hues the HP/mana bars), RELAXED thresholds are used so a hue-shifted bar
    still registers (R95); the strict thresholds are unchanged otherwise.
    ``settings`` overrides the process-wide default installed via
    ``configure_hud_color``; None uses that default."""
    s = settings if settings is not None else _HUD_COLOR
    colorblind = bool(s.get("colorblind"))
    rgb = img.convert("RGB")
    w, h = rgb.size
    if w < 4 or h < 2:
        return None
    px = rgb.load()

    def is_match(r, g, b):
        if colorblind:
            # relaxed: lower absolute floor + smaller channel-dominance deltas so
            # a palette-shifted bar still registers.
            if color == "green":
                return g > 90 and g >= r - 5 and g > b + 5
            if color == "blue":
                return b > 90 and b >= g - 5 and r < 140
            if color == "red":
                return r > 100 and r >= g - 5 and r >= b - 5
            return False
        if color == "green":
            return g > 110 and g > r + 20 and g > b + 20
        if color == "blue":
            return b > 110 and b > r + 10 and b > g - 20 and r < 120
        if color == "red":
            return r > 120 and r > g + 30 and r > b + 30
        return False

    last_filled_col = -1
    any_match = False
    for x in range(w):
        col_match = 0
        for y in range(h):
            r, g, b = px[x, y]
            if is_match(r, g, b):
                col_match += 1
        if col_match >= max(1, h // 3):
            last_filled_col = x
            any_match = True
    if not any_match:
        return 0
    return round((last_filled_col + 1) * 100 / w)


def _ally_ults_strip(img, slots: int = 4) -> Optional[list]:
    """Scan a vertical strip containing N stacked ult icons. For each slot,
    check the center sub-square for saturated/bright pixels. Returns a
    list of bools of length N, True = ult ready (icon lit), False = on CD
    or icon dim. Robust against the rectangular HP/mana bars that may
    bleed into the strip - those are excluded by sampling only the
    center 60% width of each slot's vertical band (icons are circular,
    bars span the full width)."""
    rgb = img.convert("RGB")
    w, h = rgb.size
    if w < 6 or h < slots * 6:
        return None
    px = rgb.load()
    band_h = h // slots
    out = []
    for i in range(slots):
        y0 = i * band_h
        y1 = (i + 1) * band_h
        cx0, cx1 = int(w * 0.1), int(w * 0.9)
        cy0, cy1 = y0 + band_h // 3, y1 - band_h // 3
        if cx1 <= cx0 or cy1 <= cy0:
            out.append(False)
            continue
        total = 0
        green = 0
        for y in range(cy0, cy1):
            for x in range(cx0, cx1):
                r, g, b = px[x, y]
                total += 1
                if g > 110 and g > r + 25 and g > b + 15:
                    green += 1
        ratio = green / total if total else 0
        out.append(ratio >= 0.18)
    return out


def _ult_pct(img) -> Optional[int]:
    """League ult cooldown is a clockwise-filling pie inside a circular
    icon. Counts saturated/bright pixels inside the inscribed circle and
    returns 0-100 (0 = on CD just used, 100 = ready). Same parser whether
    the user wants a binary check (>=95 = up) or a partial fill display."""
    rgb = img.convert("RGB")
    w, h = rgb.size
    if w < 6 or h < 6:
        return None
    px = rgb.load()
    cx, cy = w / 2.0, h / 2.0
    r2 = (min(w, h) / 2.0) ** 2
    total = 0
    lit = 0
    for y in range(h):
        for x in range(w):
            if (x - cx) ** 2 + (y - cy) ** 2 > r2:
                continue
            total += 1
            r, g, b = px[x, y]
            mx, mn = max(r, g, b), min(r, g, b)
            if mx > 110 and (mx - mn) > 25:
                lit += 1
    if total == 0:
        return None
    return round(lit * 100 / total)


def _ocr_int_stack(img, channel: Optional[str] = None,
                   threshold: int = 130) -> Optional[list]:
    """Multi-line numeric OCR for vertically-stacked timers.
    Returns list of ints in top-to-bottom order. Empty if no digits.

    channel=None  -> grayscale + standard preprocess (default).
    channel='R'/'G'/'B' -> isolate that channel before binarize, useful
    when the digits are colored (red enemy death timer, gold own timer)
    and grayscale conversion dims them below the standard threshold."""
    import pytesseract
    if channel is None:
        pp = _preprocess(img)
    else:
        from PIL import Image
        rgb = img.convert("RGB")
        ch = {"R": 0, "G": 1, "B": 2}[channel]
        chimg = rgb.split()[ch]
        big = chimg.resize((chimg.width * 4, chimg.height * 4), Image.LANCZOS)
        pp = big.point(lambda p: 255 if p > threshold else 0)
    s = pytesseract.image_to_string(
        pp, config="--oem 3 --psm 6 -c tessedit_char_whitelist=0123456789",
        timeout=_TESS_TIMEOUT_S,
    ).strip()
    out = []
    for line in s.splitlines():
        digits = "".join(ch for ch in line if ch.isdigit())
        if digits:
            v = int(digits)
            if 0 <= v <= 99:
                out.append(v)
    return out


def _ocr_colored_int(img, channel: str = "B", threshold: int = 130) -> Optional[int]:
    """OCR colored digits (e.g., team-score blue/red) by isolating one RGB
    channel before binarize. Grayscale convert dims color text below the
    standard threshold; per-channel keeps it bright."""
    import pytesseract
    from PIL import Image
    r, g, b = img.convert("RGB").split()
    ch = {"R": r, "G": g, "B": b}[channel]
    big = ch.resize((ch.width * 4, ch.height * 4), Image.LANCZOS)
    bw = big.point(lambda p: 255 if p > threshold else 0)
    s = pytesseract.image_to_string(
        bw, config="--oem 3 --psm 7 -c tessedit_char_whitelist=0123456789",
        timeout=_TESS_TIMEOUT_S,
    ).strip()
    digits = "".join(ch for ch in s if ch.isdigit())
    return int(digits) if digits else None


def _ocr_cooldown(img) -> Optional[float]:
    """Cooldown overlay on a spell/summoner icon: '12', '12.5', '4.7', etc.
    Returns float seconds, or None if icon shows no cooldown (ready)."""
    import pytesseract
    s = pytesseract.image_to_string(
        _preprocess(img),
        config="--oem 3 --psm 7 -c tessedit_char_whitelist=0123456789.",
        timeout=_TESS_TIMEOUT_S,
    ).strip()
    s = s.replace(" ", "").rstrip(".")
    try:
        v = float(s)
    except ValueError:
        return None  # a second point: "1.2.3" is noise, not 123 seconds
    if 0 <= v <= 999:
        return v
    return None


# Slow-changing fields: read every Nth call, and whenever the last read is too
# old. Calls are seconds apart and every caller shares the counter, so the call
# count alone does not bound the age: a new game got the last game's timer.
_SLOW_FIELDS = {"timer", "score_blue", "score_red", "cs", "ping", "fps"}
_SLOW_MODULO = 5
_SLOW_MAX_AGE_S = 10.0
# Atomic counter for slow-field cadence. itertools.count is GIL-safe per
# CPython implementation, avoiding the read-modify-write race that the
# previous `_slow_tick += 1` had when /api/ocr and a coach call
# `read_fast_fields()` concurrently.
import itertools as _itertools
_slow_tick_counter = _itertools.count()
# name -> (value, time.monotonic() of the read). A None value is a read that
# failed: it is never served, and it stops a retry on every call.
_slow_cache: dict = {}

# Drop set: fields the caller has authoritative truth for elsewhere
# (e.g., Live Client relay). Set via configure_drop_fields().
_DROP_FIELDS: set = set()

# Active HUD color layer (core.hud_settings.read_hud_settings output). Installed
# live by core.vision_profiles.active_config_key() so bar detection + OCR
# preprocessing adapt to the colorblind palette + gamma/brightness/contrast
# sliders. Empty -> neutral (identical to pre-R95 hardcoded behavior).
_HUD_COLOR: dict = {}


def configure_drop_fields(names: Iterable[str]) -> None:
    """Skip OCR on these fields (caller has authoritative truth elsewhere,
    typically from Live Client API relay). Pass empty set to clear."""
    global _DROP_FIELDS
    _DROP_FIELDS = set(names)


def configure_hud_color(settings: Optional[dict]) -> None:
    """Install active HUD color settings (core.hud_settings.read_hud_settings
    output) so bar detection + OCR preprocessing adapt to colorblind palette +
    gamma/brightness/contrast. None/empty clears to neutral (identical to
    pre-R95 hardcoded behavior)."""
    global _HUD_COLOR
    _HUD_COLOR = dict(settings) if settings else {}


def _has_text_signal(crop, threshold: int = 180, min_lit_pct: float = 0.02) -> bool:
    """Cheap pre-check: does the crop contain ANY text-bright pixels?
    Returns False when too few are, saving ~60ms of Tesseract for a dark or
    empty region."""
    g = crop.convert("L")
    n = g.width * g.height
    lit = sum(g.histogram()[threshold + 1:])
    return lit >= max(3, int(n * min_lit_pct))


def _parse_field(name: str, crop):
    """Single-field parse logic - extracted so it can run in a thread pool."""
    if name == "timer":
        return _ocr_timer(crop)
    if name == "kda":
        return _ocr_kda(crop)
    if name in ("hp", "mana"):
        return _ocr_hp_mana(crop)
    if name.startswith("ally_") and name.endswith("_hp"):
        return _bar_fill_pct(crop, color="green")
    if name.startswith("ally_") and name.endswith("_mana"):
        return _bar_fill_pct(crop, color="blue")
    if name == "ally_ults":
        return _ally_ults_strip(crop, slots=4)
    if name == "ally_levels":
        lst = _ocr_int_stack(crop)
        return [x for x in lst if 1 <= x <= 18] if lst else None
    if name == "level":
        v = _ocr_int(crop)
        return v if v is not None and 1 <= v <= 18 else None
    if name == "gold":
        v = _ocr_int(crop)
        return v if v is not None and 0 <= v <= 99999 else None
    if name.endswith("_cd"):
        # Skip if no text signal - icon is off-cooldown.
        if not _has_text_signal(crop):
            return None
        return _ocr_cooldown(crop)
    if name == "score_blue":
        v = _ocr_colored_int(crop, channel="B")
        return v if v is not None and 0 <= v <= 99 else None
    if name == "score_red":
        v = _ocr_colored_int(crop, channel="R")
        return v if v is not None and 0 <= v <= 99 else None
    if name in ("ping", "fps"):
        import pytesseract
        s = pytesseract.image_to_string(
            _preprocess(crop), config="--oem 3 --psm 7",
            timeout=_TESS_TIMEOUT_S,
        ).strip()
        lead = ""
        for ch in s:
            if ch.isdigit():
                lead += ch
            elif lead:
                break
        return int(lead) if lead else None
    return _ocr_int(crop)


def _fresh_slow(name: str, now: float) -> tuple:
    """Return the cached ``(value, read_at)`` of a slow field, () when too old."""
    entry = _slow_cache.get(name)
    if entry is None or now - entry[1] >= _SLOW_MAX_AGE_S:
        return ()
    return entry


def read_fast_fields(img_b64: str, fields: Optional[Iterable[str]] = None,
                     parallel: bool = True, max_workers: int = 8) -> dict:
    """Run OCR on selected fields in parallel via thread pool.

    Optimizations:
      - parallel Tesseract (up to max_workers concurrent calls)
      - tiered cadence: slow fields (timer, score, cs, ping, fps) read
        every Nth call, cached otherwise. The cache answers only for a
        field asked for now, for _SLOW_MAX_AGE_S after the read; a
        failed read replaces the value with nothing
      - conditional skip: skill_*_cd skipped when icon shows no text
      - drop set: caller can pre-mark fields satisfied by Live Client API

    Failed fields are omitted (None values not returned). An empty ``fields``
    reads every region, like None; a bare str is one field name.
    """
    _ensure_tesseract()
    regions, base = _region_table()
    if isinstance(fields, str):
        fields = [fields] if fields else None
    targets = list(dict.fromkeys(fields or regions))
    img = _decode_img(img_b64)
    fw, fh = img.size

    # Tier split + drop-set filter (atomic increment via itertools.count)
    skip_slow_this_tick = (next(_slow_tick_counter) % _SLOW_MODULO) != 0
    work = []  # list of (name, crop)
    out: dict = {}
    now = time.monotonic()
    for name in targets:
        if name in _DROP_FIELDS:
            continue
        bbox = regions.get(name)
        if not _usable_box(bbox):
            _slow_cache.pop(name, None)  # it can no longer be refreshed
            continue
        if skip_slow_this_tick and name in _SLOW_FIELDS:
            entry = _fresh_slow(name, now)
            if entry:
                if entry[0] is not None:
                    out[name] = entry[0]
                continue
        work.append((name, _crop(img, _scale_bbox(bbox, fw, fh, base))))

    if parallel and len(work) > 1:
        from concurrent.futures import ThreadPoolExecutor, as_completed
        with ThreadPoolExecutor(max_workers=max_workers) as ex:
            future_to_name = {
                ex.submit(_parse_field, name, crop): name
                for name, crop in work
            }
            for fut in as_completed(future_to_name):
                name = future_to_name[fut]
                try:
                    v = fut.result()
                    if v is not None:
                        out[name] = v
                except Exception as exc:  # noqa: BLE001
                    _log.debug("ocr %s: %s", name, exc)
    else:
        for name, crop in work:
            try:
                v = _parse_field(name, crop)
                if v is not None:
                    out[name] = v
            except Exception as exc:  # noqa: BLE001
                _log.debug("ocr %s: %s", name, exc)

    for name, _crop_img in work:
        if name in _SLOW_FIELDS:
            _slow_cache[name] = (out.get(name), now)

    return out


def crop_png_b64(img_b64: str, field: str) -> Optional[str]:
    """Return the cropped region as base64 PNG. For visual region verification."""
    regions, base = _region_table()
    bbox = regions.get(field)
    if not _usable_box(bbox):
        return None
    img = _decode_img(img_b64)
    crop = _crop(img, _scale_bbox(bbox, img.width, img.height, base))
    buf = io.BytesIO()
    crop.save(buf, format="PNG")
    return base64.b64encode(buf.getvalue()).decode("ascii")
