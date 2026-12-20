"""Versioned OCR region-map ATLAS - persistence + loader for HUD/API-gap rects.

The region-map companion to R121's icon dhash atlas
(core/vision_atlas_precompute.py -> data/daemon_slayer/vision_atlas_manifest.json,
which catalogs ICON hashes - DISTINCT, not touched here). This module catalogs
the pixel RECTS the OCR tier reads for each HUD field, keyed by field, at a
1920x1080 baseline, plus the static API-gap slots that Live Client :2999
structurally cannot provide (enemy positions behind fog, augment choices). It
scales a calibrated rect from the baseline to any target resolution.

Source of truth for the calibrated rects is data/vision_regions.json (the same
20+ rects the vision tier already reads). The minimap fog rect is NOT a static
literal - it is user-scale-dependent, so its slot carries a dynamic_source
pointer to core.minimap_geometry.compute_minimap_rect rather than a baked rect.

A source box that cannot be read (wrong shape, off the frame, empty) costs its
own field only and is logged by name. Underscore keys in the source are metadata:
_base gives the resolution the boxes were drawn at, as in core/vision_tesseract.

Design contract (mirrors R121): PURE (no cv2 / numpy), FAIL-SOFT (never raises;
returns {} / None / an empty frozenset on any error), DETERMINISTIC (no
timestamp - the committed JSON is a pure function of the source). Atomic write:
json.dumps(indent=2, sort_keys=True, ensure_ascii=True) + newline -> sibling
.tmp -> replace, so overlays polling mid-write never see a torn file.

ASCII only (repo hard rule). No em-dashes.
"""
from __future__ import annotations

import json
import logging
from pathlib import Path

from core.polled_json import atomic_write_text
from core.vision_profiles import validate_base

_log = logging.getLogger("rc.vision_region_atlas")

SCHEMA_VERSION = 1

# Repo-relative paths (this module lives in core/, so the repo root is one up).
_CORE_DIR = Path(__file__).resolve().parent
_REPO_ROOT = _CORE_DIR.parent
# The committed JSON lives at the top level of data/daemon_slayer/ (exactly
# like R121's vision_atlas_manifest.json).
DEFAULT_ATLAS_PATH = _REPO_ROOT / "data" / "daemon_slayer" / "vision_region_atlas.json"
_REGIONS_SRC = _REPO_ROOT / "data" / "vision_regions.json"

# Baseline the calibrated rects are authored against when the source file does
# not declare its own _base.
_BASELINE_WIDTH = 1920
_BASELINE_HEIGHT = 1080
# Patch the source rects were calibrated on (matches R121's manifest patch).
_PATCH = "16.13.1"

# Static API-gap slots: fields Live Client :2999 structurally cannot supply.
# minimap_fog is DYNAMIC (user-scale-dependent) so it carries a dynamic_source
# pointer instead of a baked rect; the augment cards are OWED (a calibration
# still owed, no rect yet). rect is null for every gap slot.
_API_GAP_SLOTS = {
    "minimap_fog": {
        "rect": None,
        "kind": "region",
        "api_gap": True,
        "feeds": "enemy_positions",
        "calibration": "dynamic",
        "dynamic_source": "core.minimap_geometry.compute_minimap_rect",
    },
    "augment_card_1": {
        "rect": None,
        "kind": "text",
        "api_gap": True,
        "feeds": "augment_choices",
        "calibration": "owed",
    },
    "augment_card_2": {
        "rect": None,
        "kind": "text",
        "api_gap": True,
        "feeds": "augment_choices",
        "calibration": "owed",
    },
    "augment_card_3": {
        "rect": None,
        "kind": "text",
        "api_gap": True,
        "feeds": "augment_choices",
        "calibration": "owed",
    },
}


def _is_real(value: object) -> bool:
    """Return True for an int or float; a bool is not a number here."""
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _usable_rect(rect: object, width: float, height: float) -> bool:
    """Return True for four numbers spanning a non-empty box inside the frame."""
    if not isinstance(rect, (list, tuple)) or len(rect) != 4:
        return False
    if not all(_is_real(c) for c in rect):
        return False
    x0, y0, x1, y1 = rect
    # A NaN fails every comparison here and an Infinity is past the frame.
    return 0 <= x0 < x1 <= width and 0 <= y0 < y1 <= height


def _source_base(raw: dict) -> tuple:
    """Return the (width, height) the source boxes were drawn at."""
    if "_base" in raw:
        ok, err, base = validate_base(raw["_base"])
        if ok:
            return tuple(base)
        _log.warning("region atlas: source _base ignored: %s", err)
    return (_BASELINE_WIDTH, _BASELINE_HEIGHT)


def build_atlas(regions_src_path=None):
    """Build the region-map atlas dict from data/vision_regions.json.

    Wraps every usable source rect as a numeric, non-api-gap region and then
    merges the static API-gap slots. Deterministic (no timestamp) so the
    committed JSON is a pure function of the source. An unusable rect is logged
    and left out. Returns {} when the source cannot be read or holds no usable
    rect (fail-soft). Never raises.
    """
    try:
        src = _REGIONS_SRC if regions_src_path is None else Path(regions_src_path)
        # utf-8-sig: Notepad can save the hand-edited file with a BOM.
        raw = json.loads(src.read_text(encoding="utf-8-sig"))
    except Exception as exc:  # noqa: BLE001 - fail-soft contract
        _log.warning("region atlas: cannot read %s: %s",
                     regions_src_path or _REGIONS_SRC.name, exc)
        return {}
    if not isinstance(raw, dict):
        _log.warning("region atlas: %s is not a JSON object", src.name)
        return {}

    width, height = _source_base(raw)
    regions = {}
    skipped = []
    for name, rect in raw.items():
        if name.startswith("_"):
            continue
        # A reserved gap name keeps its static slot, so a box on it is unused.
        if name in _API_GAP_SLOTS or not _usable_rect(rect, width, height):
            skipped.append(name)
            continue
        regions[name] = {
            "rect": list(rect),
            "kind": "numeric",
            "api_gap": False,
            "feeds": name,
            "calibration": "calibrated",
        }
    if skipped:
        _log.warning("region atlas: source box(es) not used: %s", sorted(skipped))
    if not regions:
        return {}

    # Merge the static gap slots (copied so callers cannot mutate the template).
    for name, slot in _API_GAP_SLOTS.items():
        regions[name] = dict(slot)

    return {
        "schema_version": SCHEMA_VERSION,
        "patch": _PATCH,
        "baseline": {"width": width, "height": height},
        "regions": regions,
    }


def write_atlas(atlas, path=None):
    """Atomically write the atlas JSON; return the path, or None on failure.

    Writes via core.polled_json.atomic_write_text (per-writer scratch file,
    replaced into place; overlays poll mid-write). JSON is indent=2,
    sort_keys=True, ensure_ascii=True, trailing newline - deterministic bytes.
    The helper removes its scratch file on failure. An atlas with no regions (a
    failed build) or with a NaN is refused, so the file on disk is kept. Never
    raises.
    """
    p = DEFAULT_ATLAS_PATH if path is None else Path(path)
    regions = atlas.get("regions") if isinstance(atlas, dict) else None
    if not isinstance(regions, dict) or not regions:
        _log.warning("region atlas: %s not written: the atlas has no regions", p.name)
        return None
    try:
        text = json.dumps(atlas, indent=2, sort_keys=True, ensure_ascii=True,
                          allow_nan=False) + "\n"
        atomic_write_text(p, text)
        return p
    except Exception as exc:  # noqa: BLE001 - fail-soft contract
        _log.warning("region atlas: %s not written: %s", p.name, exc)
        return None


def load_atlas(path=None):
    """Load + parse the committed atlas JSON, or {} on any failure. Never raises."""
    try:
        p = DEFAULT_ATLAS_PATH if path is None else Path(path)
        atlas = json.loads(p.read_text(encoding="utf-8-sig"))
    except Exception as exc:  # noqa: BLE001 - fail-soft contract
        # debug, not warning: the atlas=None accessors load on every call.
        _log.debug("region atlas: load failed: %s", exc)
        return {}
    return atlas if isinstance(atlas, dict) else {}


def _resolve(atlas):
    """Return the atlas to operate on (the argument, or the committed one)."""
    return load_atlas() if atlas is None else atlas


def region(name, atlas=None):
    """Return the region dict for `name`, or None if absent. Never raises."""
    try:
        found = _resolve(atlas).get("regions", {}).get(name)
    except Exception:  # noqa: BLE001 - fail-soft contract
        return None
    return found if isinstance(found, dict) else None


def scale_region(name, width, height, atlas=None):
    """Linear-scale a CALIBRATED rect from the atlas baseline to WxH.

    The baseline is the atlas's own (1920x1080 when it names none). Returns an
    (x0, y0, x1, y1) int tuple, or None when the region is missing, is not
    "calibrated" (dynamic / owed gap slots have a null rect), holds an unusable
    rect, the target dimensions or baseline are unusable, or the scaled box
    would be empty. Never raises.
    """
    try:
        whole = _resolve(atlas)
        r = region(name, whole)
        if not r or r.get("calibration") != "calibrated":
            return None
        base = whole.get("baseline", {"width": _BASELINE_WIDTH, "height": _BASELINE_HEIGHT})
        base_w, base_h = base["width"], base["height"]
        if not all(_is_real(v) for v in (width, height, base_w, base_h)):
            return None
        rect = r.get("rect")
        if not _usable_rect(rect, base_w, base_h):
            return None
        sx = width / base_w
        sy = height / base_h
        x0, y0, x1, y1 = rect
        # A NaN or infinite size raises in round(); zero and below come out empty.
        out = (round(x0 * sx), round(y0 * sy), round(x1 * sx), round(y1 * sy))
        return out if out[0] < out[2] and out[1] < out[3] else None
    except Exception:  # noqa: BLE001 - fail-soft contract
        return None


def _feeds_where(atlas, predicate):
    """Collect the `feeds` of every region whose dict satisfies `predicate`."""
    try:
        regions = _resolve(atlas).get("regions", {})
        return frozenset(
            r["feeds"]
            for r in regions.values()
            if isinstance(r, dict) and predicate(r)
            and isinstance(r.get("feeds"), str) and r["feeds"]
        )
    except Exception:  # noqa: BLE001 - fail-soft contract
        return frozenset()


def api_gap_fields(atlas=None):
    """The `feeds` of every api_gap region (expect enemy_positions/augment_choices)."""
    return _feeds_where(atlas, lambda r: bool(r.get("api_gap")))


def calibrated_fields(atlas=None):
    """The `feeds` of every calibrated region (== the source field names)."""
    return _feeds_where(atlas, lambda r: r.get("calibration") == "calibrated")


def owed_fields(atlas=None):
    """The `feeds` of every region whose calibration is still owed."""
    return _feeds_where(atlas, lambda r: r.get("calibration") == "owed")
