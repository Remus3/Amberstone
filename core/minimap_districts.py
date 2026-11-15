"""Per-mode minimap district substrate (ZOI plan Wave 1, spec A).

Pure module: no numpy, no I/O at call time beyond one lazy, cached config
load per (mode, config_dir). Turns the single outer minimap square into a
labelled district partition so presence counters, API fusion and the macro
decision tree (Wave 2 consumers) can reason about WHERE dots are.

Coordinate frame: box-fraction ``[0, 1]`` within the minimap crop, y-down
image convention, UNFLIPPED (blue base bottom-left) - the same frame as
``core.minimap_blob_detect.detect_team_dots`` dots and the legacy
``core.zoi_influence._action_quadrant`` prototype. A flipped HUD anchors
the minimap left (the ``want_flip`` branch of ``compute_minimap_rect`` in core/minimap_geometry.py); ``district_of``
de-flips by mirroring x -> 1 - x BEFORE any lookup.

Configs live in ``config/minimap_grids/<mode>.json`` (mode stripped and
lowercased). The mode is a FILE NAME, so it must then be a 1-32 character
``[a-z0-9_]`` slug: a path separator, a ``..``, a drive or an absolute path
names no grid and touches no disk (s144 true-audit S144-T-1778).
Missing / corrupt files degrade to an EMBEDDED minimal config (a corrupt or
unreadable file is not cached - it is retried after a backoff); only modes
that genuinely have no grid (tft) load as ``None``. At most
``_MAX_CACHED_MODES`` (mode, config_dir) keys are held; a new key past that
drops the whole cache first, so the next call per mode re-reads its file
once (S144-T-1779). Every public function follows the fail-soft contract of
``core.zoi_influence``: never raises on any input - degrade to a fallback
id / ``[]`` / ``set()`` / ``None``.

Config shape (S144-T-1775..1777): a polygon vertex is a 2-item list of
real, finite, non-bool numbers (a bool, a numeric string or a third
coordinate drops the district); a ``grid_hint`` dimension is an integral
non-bool number in 1..``_MAX_GRID_CELLS``; a repeated district id keeps its
FIRST definition (the one ``district_of``'s config-order priority already
answers with); and ``adjacent`` / ``shortcuts`` keep only other ids of the
same grid, deduped - so ``neighbors`` and ``reachable`` walk one graph.

SR grid note: the operator-approved 13-district SR grid keeps the LEGACY
convention of ``_action_quadrant`` (core/zoi_influence.py) where
the base-to-base anti-diagonal corridor is labelled "river" (top_river
y < 0.5, bot_river y >= 0.5). The 9 legacy readable labels are each
covered by at least one district's ``legacy_label`` (parity oracle in
tests/test_minimap_districts.py).
"""
from __future__ import annotations

import json
import logging
import math
import numbers
import re
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Optional

from core.failed_load_gate import FailedLoadGate

_log = logging.getLogger("rc.minimap_districts")

_CONFIG_DIR = Path(__file__).resolve().parent.parent / "config" / "minimap_grids"

#: Universal stub fallback id - returned for modes with no grid (tft),
#: unknown modes, and as the last-resort escape hatch of ``district_of``.
FALLBACK_DISTRICT_ID = "map"

_MAX_GRID_CELLS = 24  # sanity cap for grid_hint cols/rows

# S144-T-1778: the normalised mode is joined onto the grid directory as a file
# name, so it is held to a slug - an absolute or ``..`` mode read any .json.
_MODE_RE = re.compile(r"[a-z0-9_]{1,32}")

# S144-T-1779: one cache entry and one failure gate per distinct (mode,
# config_dir) key; the live set is five modes. Past this bound the caches are
# dropped rather than grown, so distinct junk modes cannot grow them forever.
_MAX_CACHED_MODES = 32


@dataclass(frozen=True)
class District:
    """One labelled minimap region.

    ``poly`` verts are ``(x, y)`` box-fractions in the UNFLIPPED frame.
    ``adjacent`` are walkable neighbours; ``shortcuts`` are river-gank
    routes (both count as adjacency for ``reachable``). ``legacy_label``
    is the ``_QUADRANT_READABLE`` label this district corresponds to
    (SR only; None elsewhere). Multiple districts may share one.
    """

    id: str
    label: str
    role: str  # lane/river/jungle/base/mid/bridge/brush/cell/map
    poly: tuple = field(default_factory=tuple)
    adjacent: tuple = field(default_factory=tuple)
    shortcuts: tuple = field(default_factory=tuple)
    legacy_label: Optional[str] = None


@dataclass(frozen=True)
class GridConfig:
    """A mode's full district grid. ``grid_hint`` (e.g. ``{"cols": 3,
    "rows": 3}``) marks cell-derived grids (Arena); its cells are also
    materialized into ``districts`` at load time."""

    mode: str
    districts: tuple = field(default_factory=tuple)
    grid_hint: Optional[dict] = None


# --- embedded minimal fallbacks (used when a config file is missing/corrupt) --

def _whole_map_config(district_id, label):
    return {
        "districts": [
            {
                "id": district_id,
                "label": label,
                "role": "map",
                "poly": [[0.0, 0.0], [1.0, 0.0], [1.0, 1.0], [0.0, 1.0]],
                "adjacent": [],
                "shortcuts": [],
                "legacy_label": None,
            }
        ]
    }


_EMBEDDED = {
    "sr": _whole_map_config("sr_map", "Summoner's Rift"),
    "aram": _whole_map_config("aram_map", "Howling Abyss"),
    "brawl": _whole_map_config("brawl_map", "Brawl map"),
    "arena": {"grid_hint": {"cols": 3, "rows": 3}, "districts": []},
    "tft": None,  # no spatial grid by design
}

_CACHE: dict = {}
# RM-443: per (mode, config_dir) failure gates - see load_grid.
_GATES: dict = {}


def _reset_cache():
    """Test seam: drop every cached grid (and any failure backoff)."""
    _CACHE.clear()
    _GATES.clear()


# --- parsing -------------------------------------------------------------------

def _clamp01(v):
    return 0.0 if v < 0.0 else min(v, 1.0)


def _real(v):
    """``v`` as a finite float, or None. Only a real, non-bool number counts:
    a bool, a numeric string, bytes, a complex, NaN / inf and an int too
    large for a float are all None (S144-T-1772 / 1777)."""
    if isinstance(v, bool) or not isinstance(v, numbers.Real):
        return None
    try:
        f = float(v)
    except (OverflowError, TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def _dim(v):
    """A grid_hint dimension: an integral non-bool number in
    1.._MAX_GRID_CELLS, else None. ``int()`` used to take True as 1, "3" as
    3 and truncate 3.9 to 3."""
    f = _real(v)
    if f is None or f != math.floor(f):
        return None
    n = int(f)
    return n if 0 < n <= _MAX_GRID_CELLS else None


def _hint_dims(hint):
    """``(cols, rows)`` of a grid_hint, or None when either is unusable."""
    if not isinstance(hint, dict):
        return None
    cols = _dim(hint.get("cols"))
    rows = _dim(hint.get("rows"))
    if cols is None or rows is None:
        return None
    return cols, rows


def _flag(flip):
    """``flip`` as a flag (S144-T-1773): a bool, or a non-bool integral
    number read as ``!= 0``. Anything else - the string "false", a float, a
    list - does not mirror the map; plain truthiness mirrored on "false"."""
    if isinstance(flip, bool):
        return flip
    if isinstance(flip, numbers.Integral):
        return flip != 0
    return False


def _hop_limit(hops, most):
    """The hop count ``reachable`` walks (S144-T-1774), capped at ``most``.

    A non-bool integral number (an integral float included) is the count, a
    negative one 0; ``+inf`` is unbounded and ``-inf`` 0. Anything else - a
    bool, a string, NaN, a fractional number - is the default of 1 hop.
    ``int(inf)`` used to raise OverflowError into the catch-all, so an
    unbounded walk answered ``set()``."""
    if isinstance(hops, bool) or not isinstance(hops, numbers.Real):
        return 1
    if isinstance(hops, numbers.Integral):
        return max(0, min(int(hops), most))
    try:
        f = float(hops)
    except (OverflowError, TypeError, ValueError):
        return 1
    if math.isnan(f):
        return 1
    if math.isinf(f):
        return most if f > 0 else 0
    if f != math.floor(f):
        return 1
    return max(0, min(int(f), most))


def _mode_key(mode):
    """The normalised mode slug, or None when it cannot name a grid file."""
    key = str(mode).strip().lower()
    return key if _MODE_RE.fullmatch(key) else None


def _district_from_dict(entry):
    """Parse one district entry; None (skip) on any malformed shape."""
    try:
        if not isinstance(entry, dict):
            return None
        did = entry.get("id")
        if not isinstance(did, str) or not did:
            return None
        poly = entry.get("poly")
        if not isinstance(poly, (list, tuple)):
            return None
        verts = []
        for pair in poly:
            # S144-T-1777: exactly (x, y), each a real number; float() used
            # to take True and "0.5" and ignore a third coordinate.
            if not isinstance(pair, (list, tuple)) or len(pair) != 2:
                return None
            x = _real(pair[0])
            y = _real(pair[1])
            if x is None or y is None:
                return None
            verts.append((_clamp01(x), _clamp01(y)))
        if len(verts) < 3:
            return None
        adjacent = tuple(
            s for s in (entry.get("adjacent") or ()) if isinstance(s, str)
        )
        shortcuts = tuple(
            s for s in (entry.get("shortcuts") or ()) if isinstance(s, str)
        )
        label = entry.get("label")
        role = entry.get("role")
        legacy = entry.get("legacy_label")
        return District(
            id=did,
            label=label if isinstance(label, str) else did,
            role=role if isinstance(role, str) else "map",
            poly=tuple(verts),
            adjacent=adjacent,
            shortcuts=shortcuts,
            legacy_label=legacy if isinstance(legacy, str) else None,
        )
    except Exception:  # noqa: BLE001 - fail-soft contract: never raises
        return None


def _cells_from_hint(hint):
    """Materialize grid_hint cells as District rows (ring+center labels)."""
    dims = _hint_dims(hint)
    if dims is None:
        return []
    cols, rows = dims
    cells = []
    for row in range(rows):
        for col in range(cols):
            cid = f"cell_{col}_{row}"
            x0, x1 = col / cols, (col + 1) / cols
            y0, y1 = row / rows, (row + 1) / rows
            adj = []
            if col > 0:
                adj.append(f"cell_{col - 1}_{row}")
            if col < cols - 1:
                adj.append(f"cell_{col + 1}_{row}")
            if row > 0:
                adj.append(f"cell_{col}_{row - 1}")
            if row < rows - 1:
                adj.append(f"cell_{col}_{row + 1}")
            is_center = (
                cols % 2 == 1 and rows % 2 == 1
                and col == cols // 2 and row == rows // 2
            )
            cells.append(
                District(
                    id=cid,
                    label="center" if is_center else f"ring c{col} r{row}",
                    role="cell",
                    poly=((x0, y0), (x1, y0), (x1, y1), (x0, y1)),
                    adjacent=tuple(adj),
                    shortcuts=(),
                    legacy_label=None,
                )
            )
    return cells


def _grid_from_dict(mode, raw):
    """Build a GridConfig from a raw config dict; None if it yields no grid."""
    if not isinstance(raw, dict):
        return None
    hint = raw.get("grid_hint")
    if not isinstance(hint, dict):
        hint = None
    districts = []
    districts_raw = raw.get("districts")
    if isinstance(districts_raw, list):
        for entry in districts_raw:
            d = _district_from_dict(entry)
            if d is not None:
                districts.append(d)
    if hint is not None:
        districts.extend(_cells_from_hint(hint))
    districts = _one_graph(districts)
    if not districts:
        return None
    return GridConfig(mode=mode, districts=tuple(districts), grid_hint=hint)


def _one_graph(districts):
    """S144-T-1775 / 1776: the first definition of an id wins, and each
    district's adjacent / shortcuts keep only OTHER ids of this grid, deduped
    in order. A repeated id used to answer ``neighbors`` from its first
    definition and ``reachable`` from its last, and ``neighbors`` returned
    dangling ids, duplicates and the district itself where ``reachable``
    skipped them."""
    first = {}
    for d in districts:
        first.setdefault(d.id, d)

    def _links(d, ids):
        out = []
        for nb in ids:
            if nb in first and nb != d.id and nb not in out:
                out.append(nb)
        return tuple(out)

    return [replace(d, adjacent=_links(d, d.adjacent), shortcuts=_links(d, d.shortcuts))
            for d in first.values()]


def _declares_no_grid(raw):
    """True when a parsed config EXPLICITLY declares no grid (tft-style)."""
    if not isinstance(raw, dict):
        return False
    return raw.get("districts") in (None, []) and not raw.get("grid_hint")


def load_grid(mode, config_dir=None):
    """Load (cached) the district grid for ``mode``.

    Falls back to the embedded minimal config when the file is missing or
    corrupt. Returns None only for modes with no grid at all (tft,
    unknown modes). Never raises.
    """
    try:
        key_mode = _mode_key(mode)
        if key_mode is None:
            return None
        base = Path(config_dir) if config_dir is not None else _CONFIG_DIR
        cache_key = (key_mode, str(base))
        if cache_key in _CACHE:
            return _CACHE[cache_key]
        if cache_key not in _GATES and len(_GATES) >= _MAX_CACHED_MODES:
            _reset_cache()
        gate = _GATES.setdefault(cache_key, FailedLoadGate())
        if not gate.should_attempt():
            return _grid_from_dict(key_mode, _EMBEDDED.get(key_mode))
        grid, error = _load_uncached(key_mode, base)
        if error is not None:
            # RM-443: an EXISTING grid file that cannot be read or parsed
            # serves the embedded fallback WITHOUT caching it - retried after
            # the gate's backoff, warned once per failure streak. A missing
            # file is the documented degrade and stays cached.
            if gate.record_failure():
                _log.warning("minimap_districts: %s grid load failed: %s",
                             key_mode, error)
            return grid
        gate.record_success()
        _CACHE[cache_key] = grid
        return grid
    except Exception:  # noqa: BLE001 - fail-soft contract: never raises
        return None


def _load_uncached(mode, base):
    """(grid, error): ``error`` is None unless an existing file failed to load."""
    raw = None
    error = None
    try:
        path = base / (mode + ".json")
        if path.is_file():
            raw = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(raw, dict):
                error = "not a JSON object"
    except Exception as exc:  # noqa: BLE001 - fail-soft contract: never raises
        raw = None
        error = str(exc) or type(exc).__name__
    if isinstance(raw, dict):
        grid = _grid_from_dict(mode, raw)
        if grid is not None:
            return grid, None
        if _declares_no_grid(raw):
            return None, None  # legit no-grid declaration, not corruption
        error = "no usable districts"
    return _grid_from_dict(mode, _EMBEDDED.get(mode)), error


# --- geometry -------------------------------------------------------------------

def _point_in_poly(x, y, poly):
    """Ray-casting point-in-polygon (boundary handling is best-effort; the
    nearest-centroid fallback in ``district_of`` absorbs edge cases)."""
    inside = False
    n = len(poly)
    j = n - 1
    for i in range(n):
        xi, yi = poly[i]
        xj, yj = poly[j]
        if (yi > y) != (yj > y):
            x_cross = (xj - xi) * (y - yi) / (yj - yi) + xi
            if x < x_cross:
                inside = not inside
        j = i
    return inside


def _poly_centroid(poly):
    if not poly:
        return None
    sx = sy = 0.0
    for (px, py) in poly:
        sx += px
        sy += py
    return (sx / len(poly), sy / len(poly))


def _cell_id_at(x, y, hint):
    dims = _hint_dims(hint)
    if dims is None:
        return None
    cols, rows = dims
    col = min(cols - 1, int(x * cols))
    row = min(rows - 1, int(y * rows))
    return f"cell_{col}_{row}"


def _fallback_id(grid):
    if grid is not None and grid.districts:
        return grid.districts[0].id
    return FALLBACK_DISTRICT_ID


# --- public lookups ---------------------------------------------------------------

def district_of(x_frac, y_frac, mode, flip=False):
    """TOTAL district lookup - always returns a district id string.

    De-flips on X first (a flip of True or a non-zero int mirrors
    x -> 1 - x; any other value does not), clamps to [0, 1], then first-match
    point-in-polygon in config order (priority), then a nearest-centroid
    fallback. A coordinate that is not a real, finite, non-bool number (a
    bool, a numeric string, NaN / inf, an int beyond float range) -> the
    mode's fallback district id, an id of that mode's own grid. Never raises.
    """
    try:
        grid = load_grid(mode)
        x = _real(x_frac)
        y = _real(y_frac)
        if x is None or y is None:
            return _fallback_id(grid)
        if _flag(flip):
            x = 1.0 - x
        x = _clamp01(x)
        y = _clamp01(y)
        if grid is None or not grid.districts:
            return FALLBACK_DISTRICT_ID
        if grid.grid_hint:
            cid = _cell_id_at(x, y, grid.grid_hint)
            if cid is not None:
                return cid
        for d in grid.districts:
            if len(d.poly) >= 3 and _point_in_poly(x, y, d.poly):
                return d.id
        best = None
        best_d2 = None
        for d in grid.districts:
            c = _poly_centroid(d.poly)
            if c is None:
                continue
            d2 = (x - c[0]) ** 2 + (y - c[1]) ** 2
            if best_d2 is None or d2 < best_d2:
                best, best_d2 = d.id, d2
        return best if best is not None else _fallback_id(grid)
    except Exception:  # noqa: BLE001 - fail-soft contract: never raises
        return FALLBACK_DISTRICT_ID


def _find(district_id, mode):
    grid = load_grid(mode)
    if grid is None:
        return None
    for d in grid.districts:
        if d.id == district_id:
            return d
    return None


def neighbors(district_id, mode):
    """Adjacent district ids plus river-gank shortcuts (deduped; only ids
    of this grid, never ``district_id`` itself - the graph ``reachable``
    walks). [] on unknown district/mode. Never raises."""
    try:
        d = _find(district_id, mode)
        if d is None:
            return []
        out = list(d.adjacent)
        for s in d.shortcuts:
            if s not in out:
                out.append(s)
        return out
    except Exception:  # noqa: BLE001 - fail-soft contract: never raises
        return []


def reachable(district_id, mode, hops=1):
    """Set of district ids within ``hops`` adjacency hops of
    ``district_id`` (inclusive of the start; shortcuts count as
    adjacency). ``hops`` reads as in ``_hop_limit``: an integral count,
    ``inf`` for the whole connected component, anything else 1. Empty set
    on unknown district/mode. Never raises."""
    try:
        grid = load_grid(mode)
        if grid is None or not grid.districts:
            return set()
        by_id = {d.id: d for d in grid.districts}
        if district_id not in by_id:
            return set()
        n = _hop_limit(hops, len(by_id))
        seen = {district_id}
        frontier = {district_id}
        for _ in range(n):
            nxt = set()
            for did in frontier:
                d = by_id[did]
                for nb in list(d.adjacent) + list(d.shortcuts):
                    if nb in by_id and nb not in seen:
                        seen.add(nb)
                        nxt.add(nb)
            if not nxt:
                break
            frontier = nxt
        return seen
    except Exception:  # noqa: BLE001 - fail-soft contract: never raises
        return set()


def district_bbox_frac(district_id, mode):
    """Axis-aligned (x0, y0, x1, y1) bounding box of the district polygon
    in box-fractions, or None on unknown district/mode. Never raises."""
    try:
        d = _find(district_id, mode)
        if d is None or not d.poly:
            return None
        xs = [p[0] for p in d.poly]
        ys = [p[1] for p in d.poly]
        return (min(xs), min(ys), max(xs), max(ys))
    except Exception:  # noqa: BLE001 - fail-soft contract: never raises
        return None
