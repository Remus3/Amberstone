"""Offline, build-time, versioned dhash-index generator for the Lane E CV atlas.

This is the missing PRECOMPUTED ATLAS layer from docs/NO_LLM_PRECOMPUTE_PLAN.md:
the R96 CV template-match tier (core/vision_template_match.py) rescans
data/icons/{champions,items,spells}/*.png on every cold start with NO persisted
manifest. This module freezes that atlas into a single deterministic, patch-
versioned JSON manifest of perceptual (dhash) fingerprints so a later runtime
tier can load one file instead of re-walking the icon tree.

Design goals:
  - REUSE core.vision_template_match as the single source of the atlas surface
    (available_categories / _CATEGORY_DIRS / list_ids) so the manifest indexes
    EXACTLY the matcher's atlas and cannot drift out from under it.
  - Deterministic output: same icons -> byte-identical manifest (no timestamp
    field, sorted keys) for stable git diffs.
  - Default-OFF: nothing in the RC runtime loop imports this module. It is an
    offline generator run by hand (its main()) or a future build step. A live
    flip is a later, deliberate, versioned decision.

Fail-soft, NEVER raises: cv2/numpy absent, unreadable icon, missing patch file,
malformed input, or numeric trouble all degrade to a safe default (None / {} /
[] / an empty-but-valid manifest). Lazy cv2/numpy imports inside the functions
that need them, so the module imports cleanly with neither installed.

Contract (s144 true-audit, S144-T-2220..2229): icon_hash reads BYTES and
decodes them (a non-ASCII path works on Windows) and skips an oversized file
or a PNG declaring an oversized edge; build_manifest skips a non-str or
repeated category instead of blanking or double-counting, and logs a failed
build; main never writes an empty manifest and returns 1 on a refused or
failed write; the patch label is a real patch name or 'unknown'; a hash is a
non-negative int or a plain ASCII hex string; nearest never offers a corrupt
category's bookkeeping key as a stem; load_manifest returns only an object;
write_manifest writes only strict JSON objects and logs a failure.

Perceptual hash: a standard difference-hash (dhash). The icon is reduced to
grayscale, block-mean downsampled to (hash_size, hash_size + 1), and each pixel
is compared to its right neighbor; a brighter-left pixel is a 1 bit. The bits
are packed row-major, most-significant-bit first, into a hash_size*hash_size-bit
integer. Similarity is Hamming distance over those bits.

ASCII only (repo hard rule). No em-dashes.
"""
from __future__ import annotations

import argparse
import json
import logging
import operator
import re
import sys
from pathlib import Path

from core.polled_json import atomic_write_text
from core.ds_patch_resolver import is_patch_name

import core.vision_template_match as vtm

_REPO = Path(__file__).resolve().parent.parent
_HASH_SIZE = 8  # produces a 64-bit dhash (hash_size * hash_size bits)
# A hash_size above this is refused: the downsample is a Python double loop
# and the hash is hash_size**2 bits, so an unbounded value is a stall.
_MAX_HASH_SIZE = 32
_SCHEMA_VERSION = 1
_PATCH_FILE = _REPO / "data" / "daemon_slayer" / "current.txt"
_MANIFEST_PATH = _REPO / "data" / "daemon_slayer" / "vision_atlas_manifest.json"

# Icon read caps, the same values core.vision_template_match applies to the
# atlas it loads (RM-1630): a file over the byte cap is skipped unread and a
# PNG declaring an edge over the edge cap (or zero) is skipped undecoded.
_MAX_ICON_BYTES = 8 * 1024 * 1024
_MAX_ICON_EDGE = 2048
_PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
_IHDR_END = 24  # signature (8) + chunk length (4) + "IHDR" (4) + width + height

# A stored hash string: ASCII hex digits only (int(x, 16) alone would also
# take '_', a sign and non-ASCII digits), an optional 0x prefix, and at most
# the nibbles of the largest hash_size.
_MAX_HEX_DIGITS = _MAX_HASH_SIZE * _MAX_HASH_SIZE // 4
_HEX_RE = re.compile(rf"(?:0[xX])?[0-9a-fA-F]{{1,{_MAX_HEX_DIGITS}}}")

_REFUSED = "REFUSED - no icon hashed; the existing manifest is left as it is"

_log = logging.getLogger("rc.vision_atlas_precompute")


def _patch() -> str:
    """Current patch name from data/daemon_slayer/current.txt, or 'unknown'.

    Read (a UTF-8 BOM is dropped) and strip; the text is used only when it is
    one patch name (core.ds_patch_resolver.is_patch_name: ASCII digits, no
    leading zero). A missing, unreadable, undecodable, empty or junk file
    yields 'unknown'. Never raises.
    """
    try:
        text = _PATCH_FILE.read_text(encoding="utf-8-sig").strip()
    except (OSError, ValueError):
        return "unknown"
    return text if is_patch_name(text) else "unknown"


def _hash_size(hash_size: object) -> int | None:
    """Return hash_size when it is an int in [1, _MAX_HASH_SIZE], else None.

    A bool is refused.
    """
    if isinstance(hash_size, bool) or not isinstance(hash_size, int):
        return None
    if not 1 <= hash_size <= _MAX_HASH_SIZE:
        return None
    return hash_size


def _downsample(arr, out_h, out_w):
    """Block-mean downsample a 2D array to shape (out_h, out_w) deterministically.

    Coerce input to float64; return None when it is not 2D or out dims are < 1.
    Integer bin edges via np.linspace(0, n, out + 1).astype(int) partition the
    rows / cols; each output cell is the mean of its (possibly ragged) block.
    Empty blocks are avoided by clamping the block end to at least start + 1.
    Returns an (out_h, out_w) float64 ndarray, or None on any failure.
    """
    try:
        import numpy as np
    except Exception:  # noqa: BLE001 - numpy optional
        return None
    try:
        a = np.asarray(arr, dtype=np.float64)
        if a.ndim != 2:
            return None
        h, w = int(a.shape[0]), int(a.shape[1])
        oh, ow = int(out_h), int(out_w)
        if h < 1 or w < 1 or oh < 1 or ow < 1:
            return None
        row_edges = np.linspace(0, h, oh + 1).astype(int)
        col_edges = np.linspace(0, w, ow + 1).astype(int)
        out = np.zeros((oh, ow), dtype=np.float64)
        for i in range(oh):
            r0 = int(row_edges[i])
            r1 = int(row_edges[i + 1])
            r1 = max(r1, r0 + 1)
            r1 = min(r1, h)
            for j in range(ow):
                c0 = int(col_edges[j])
                c1 = int(col_edges[j + 1])
                c1 = max(c1, c0 + 1)
                c1 = min(c1, w)
                out[i, j] = float(a[r0:r1, c0:c1].mean())
        return out
    except Exception:  # noqa: BLE001 - fail-soft contract
        return None


def dhash(gray, hash_size=_HASH_SIZE):
    """Difference-hash of a grayscale (or coercible) image as a Python int.

    Coerce to a 2D float64 array (a 3D array is averaged over its last axis to
    grayscale). Downsample to (hash_size, hash_size + 1), compute the boolean
    matrix d[:, :-1] > d[:, 1:] (left pixel brighter than its right neighbor ->
    bit 1), shape (hash_size, hash_size), and pack it row-major, most-significant
    -bit first, into an int. Deterministic (same array -> same int). Returns None
    on any failure, non-2D input, or a hash_size that is not an int in
    [1, _MAX_HASH_SIZE] (a bool or float is refused). Never raises.
    """
    hs = _hash_size(hash_size)
    if hs is None:
        return None
    try:
        import numpy as np
    except Exception:  # noqa: BLE001 - numpy optional
        return None
    try:
        a = np.asarray(gray, dtype=np.float64)
        if a.ndim == 3:
            a = a.mean(axis=-1)
        if a.ndim != 2:
            return None
        d = _downsample(a, hs, hs + 1)
        if d is None:
            return None
        diff = d[:, :-1] > d[:, 1:]
        value = 0
        for bit in diff.ravel():
            value = (value << 1) | int(bit)
        return value
    except Exception:  # noqa: BLE001 - fail-soft contract
        return None


def _coerce_int(x):
    """Coerce x to a non-negative int, else None. Never raises.

    An int (not bool) is taken as-is. A str is stripped and read as hex only
    when it is plain ASCII hex digits with an optional 0x prefix (no '_', no
    sign, no non-ASCII digits, at most the nibbles of the largest hash).
    Anything else, and any negative int, yields None.
    """
    if isinstance(x, bool):
        return None
    if isinstance(x, int):
        return x if x >= 0 else None
    if isinstance(x, str):
        s = x.strip()
        if _HEX_RE.fullmatch(s) is None:
            return None
        return int(s, 16)
    return None


def hamming(a, b):
    """Hamming distance between two hashes (int or hex string), or None.

    Each operand is coerced via _coerce_int (int accepted directly, str parsed as
    hex). Returns (a ^ b).bit_count(); returns None if either operand cannot be
    coerced to a non-negative int. Never raises.
    """
    ia = _coerce_int(a)
    ib = _coerce_int(b)
    if ia is None or ib is None:
        return None
    return (ia ^ ib).bit_count()


def hex64(h, hash_size=_HASH_SIZE):
    """Lower-case, zero-padded hex string of a dhash int (16 chars for 64-bit).

    Width is (hash_size * hash_size) // 4 nibbles (an invalid hash_size reads as
    the default); the value is masked to that bit width first. Only a
    non-negative integer (an int or an integer-like such as a numpy uint, never
    a bool, float or str) is a hash; anything else, and a negative int, returns
    an all-zero string of the right width. Never raises.
    """
    hs = _hash_size(hash_size) or _HASH_SIZE
    nbits = hs * hs
    width = max(nbits // 4, 1)
    zero = "0" * width
    if isinstance(h, bool):
        return zero
    try:
        value = operator.index(h)
    except TypeError:
        return zero
    if value < 0:
        return zero
    return format(value & ((1 << nbits) - 1), "0" + str(width) + "x")


def _png_edges(data: bytes) -> tuple[int, int] | None:
    """Return (width, height) from a PNG's IHDR chunk, or None.

    None when `data` is not a PNG with a complete IHDR. Reads the 24 header
    bytes only; never decodes.
    """
    if len(data) < _IHDR_END or data[:8] != _PNG_SIGNATURE or data[12:16] != b"IHDR":
        return None
    return int.from_bytes(data[16:20], "big"), int.from_bytes(data[20:24], "big")


def _icon_bytes(path: object) -> bytes | None:
    """Return the bytes of one icon file, or None when it is skipped.

    None for a missing / unreadable path, a file over _MAX_ICON_BYTES (skipped
    unread) and a PNG declaring an edge over _MAX_ICON_EDGE or zero.
    """
    try:
        p = Path(path)
        if p.stat().st_size > _MAX_ICON_BYTES:
            return None
        data = p.read_bytes()
    except (OSError, TypeError, ValueError):
        return None
    if len(data) > _MAX_ICON_BYTES:
        return None
    edges = _png_edges(data)
    if edges is not None and not all(0 < e <= _MAX_ICON_EDGE for e in edges):
        return None
    return data


def icon_hash(path):
    """Return the dhash int of a single icon image read grayscale, or None.

    Lazy cv2 / numpy. Reads the file's BYTES and decodes them with
    cv2.imdecode(IMREAD_GRAYSCALE): cv2.imread cannot open a non-ASCII path on
    Windows (S144-T-271, the RM-1624 sibling), so the generator would have
    hashed no icon from such a checkout. A file over _MAX_ICON_BYTES is skipped
    unread and a PNG declaring an edge over _MAX_ICON_EDGE (or zero) is skipped
    undecoded. Returns None if cv2 is absent, the file is missing, unreadable,
    oversized or undecodable, or hashing fails. Never raises.
    """
    try:
        import cv2
        import numpy as np
    except Exception:  # noqa: BLE001 - opencv optional
        return None
    data = _icon_bytes(path)
    if data is None:
        return None
    try:
        buf = np.frombuffer(data, dtype=np.uint8)
        img = cv2.imdecode(buf, cv2.IMREAD_GRAYSCALE)
    except Exception:  # noqa: BLE001 - fail-soft contract (cv2.error on junk)
        return None
    return None if img is None else dhash(img)


def _manifest(patch: str, cat_map: dict) -> dict:
    """Return the manifest dict for `cat_map` (total_icons = sum of counts)."""
    return {
        "schema_version": _SCHEMA_VERSION,
        "generator": "core.vision_atlas_precompute",
        "hash_algo": "dhash",
        "hash_bits": _HASH_SIZE * _HASH_SIZE,
        "patch": patch,
        "categories": cat_map,
        "total_icons": sum(c["count"] for c in cat_map.values()),
    }


def build_manifest(categories=None):
    """Build the deterministic dhash manifest over the template-match atlas.

    categories: an optional non-empty list/tuple of category names; otherwise all
    of vtm.available_categories(). A non-str entry and a repeat of an earlier
    entry are skipped (one junk entry no longer blanks the manifest, and a
    repeat no longer counts its icons twice). Each category is resolved to its
    icon dir via vtm._CATEGORY_DIRS (skipped when absent); every str stem from
    vtm.list_ids(cat) (sorted) is hashed and stored as icons[stem] =
    hex64(hash). Icons that fail to hash are skipped (debug-logged).

    Returns a dict with schema_version / generator / hash_algo / hash_bits /
    patch / categories / total_icons and NO timestamp (determinism);
    total_icons is the sum of the category counts. On a catastrophic failure
    logs a WARNING naming the exception type and returns a minimally-valid
    manifest with empty categories and total_icons 0. Never raises.
    """
    try:
        if isinstance(categories, (list, tuple)) and categories:
            cats = list(categories)
        else:
            cats = vtm.available_categories()
        cat_map = {}
        for cat in cats:
            if not isinstance(cat, str) or cat in cat_map:
                continue
            dir_path = vtm._CATEGORY_DIRS.get(cat)
            if dir_path is None:
                continue
            icons = {}
            stems = [s for s in (vtm.list_ids(cat) or []) if isinstance(s, str)]
            for stem in sorted(stems):
                h = icon_hash(dir_path / (stem + ".png"))
                if h is None:
                    _log.debug("vision_atlas_precompute: icon hash miss %s/%s", cat, stem)
                    continue
                icons[stem] = hex64(h)
            cat_map[cat] = {"count": len(icons), "icons": icons}
        return _manifest(_patch(), cat_map)
    except Exception as exc:  # noqa: BLE001 - fail-soft contract
        _log.warning("vision_atlas_precompute: manifest build failed (%s);"
                     " empty manifest", type(exc).__name__)
        return _manifest("unknown", {})


def nearest(query_hash, icons, top_k=5):
    """Top-k (stem, hamming_distance) matches for a query hash within an index.

    icons may be a flat {stem: hexstr_or_int} map OR a category sub-dict of the
    manifest containing an "icons" key (auto-unwrapped). A dict whose "icons"
    value is neither a dict nor a hash is a corrupt category and matches
    nothing (its "count" is never offered as a stem). query_hash is coerced via
    int-or-hex. A non-str stem and an entry whose stored hash will not coerce
    are skipped. top_k: an int (a bool or non-number reads as 5, a negative as
    0). Returns the top_k tuples sorted ascending by (distance, stem). Fail-soft
    [] on bad or empty input. Never raises.
    """
    try:
        q = _coerce_int(query_hash)
        if q is None or not isinstance(icons, dict):
            return []
        inner = icons.get("icons")
        if isinstance(inner, dict):
            table = inner
        elif "icons" in icons and _coerce_int(inner) is None:
            return []
        else:
            table = icons
        k = 5
        if not isinstance(top_k, bool):
            try:
                k = int(top_k)
            except (TypeError, ValueError, OverflowError):
                k = 5
        k = max(k, 0)
        results = []
        for stem, stored in table.items():
            if not isinstance(stem, str):
                continue
            dist = hamming(q, stored)
            if dist is None:
                continue
            results.append((stem, dist))
        results.sort(key=lambda item: (item[1], item[0]))
        return results[:k]
    except Exception:  # noqa: BLE001 - fail-soft contract
        return []


def _refuse_constant(name: str) -> None:
    """Refuse a NaN / Infinity constant (the json parse_constant hook).

    Raises:
        ValueError: always; NaN and Infinity are not strict JSON.

    """
    raise ValueError("non-strict JSON constant " + name)


def load_manifest(path=None):
    """Load + parse the JSON manifest object, or {} on any failure. Never raises.

    A UTF-8 BOM is dropped. A body that is not a JSON object, or that holds a
    NaN / Infinity constant, reads as {}.
    """
    try:
        p = _MANIFEST_PATH if path is None else Path(path)
        text = p.read_text(encoding="utf-8-sig")
        data = json.loads(text, parse_constant=_refuse_constant)
    except Exception:  # noqa: BLE001 - fail-soft contract
        return {}
    return data if isinstance(data, dict) else {}


def write_manifest(manifest, path=None):
    """Atomically write the manifest JSON; return the path, or None on failure.

    Only a dict is written. Writes via core.polled_json.atomic_write_text
    (per-writer scratch file, replaced into place; overlays poll mid-write).
    JSON is indented, sort_keys=True, ensure_ascii=True, allow_nan=False (a NaN
    or Infinity is refused, never written as non-strict JSON), trailing
    newline - deterministic bytes. A refusal or failure is logged as a WARNING
    naming the reason, never the path. The helper removes its scratch file on
    failure. Never raises.
    """
    if not isinstance(manifest, dict):
        _log.warning("vision_atlas_precompute: manifest write refused:"
                     " a %s is not an object", type(manifest).__name__)
        return None
    try:
        p = _MANIFEST_PATH if path is None else Path(path)
        text = json.dumps(manifest, indent=2, sort_keys=True, ensure_ascii=True,
                          allow_nan=False) + "\n"
        atomic_write_text(p, text)
    except Exception as exc:  # noqa: BLE001 - fail-soft contract
        _log.warning("vision_atlas_precompute: manifest write failed (%s)",
                     type(exc).__name__)
        return None
    return p


def main(argv=None):
    """CLI: build the manifest and write it, printing a per-category summary.

    --categories: comma-separated category names (default: all available).
    --out: manifest output path (default: the canonical manifest path).
    A manifest with no hashed icon (cv2 absent, an unknown category, every icon
    unreadable) is REFUSED and never written, so the existing manifest stays.
    Returns 0 on a written manifest, 1 on a refusal or any failure.
    """
    parser = argparse.ArgumentParser(
        description="Offline Lane E CV atlas dhash-index generator (default-OFF).",
    )
    parser.add_argument(
        "--categories",
        default="",
        help="Comma-separated categories to index (default: all available).",
    )
    parser.add_argument(
        "--out",
        default=str(_MANIFEST_PATH),
        help="Manifest output path (default: the canonical manifest path).",
    )
    args = parser.parse_args(argv)
    try:
        raw = (args.categories or "").strip()
        if raw:
            cats = [c.strip() for c in raw.split(",") if c.strip()]
        else:
            cats = vtm.available_categories()

        manifest = build_manifest(cats)
        cat_map = manifest["categories"]
        for cat in sorted(cat_map):
            print(f"{cat}: {cat_map[cat]['count']} icons")
        print(f"total_icons: {manifest['total_icons']}")
        print(f"patch: {manifest['patch']}")
        rc, out = 1, _REFUSED
        if manifest["total_icons"]:
            written = write_manifest(manifest, Path(args.out))
            rc, out = (1, "WRITE FAILED") if written is None else (0, written)
        print(f"output: {out}")
    except Exception as exc:  # noqa: BLE001 - fail-soft contract
        name = type(exc).__name__
        sys.stderr.write(f"vision_atlas_precompute: failed ({name})\n")
        return 1
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
