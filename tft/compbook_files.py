"""TFT Comp Book file I/O (s182, rulings R3 / R9): the ONLY place the Comp Book touches disk.

Two gitignored files under data/tft/ (.gitignore covers the directory):
  data/tft/comps_set<N>.json       the operator-authored comp file, read-only here
  data/tft/compbook_selected.json  the comp the player selected, {"set_id", "comp_id", "at"}

Everything is fail-soft: a read that cannot be satisfied answers None, a write that cannot
land answers False, and the raw error goes to the log only. Nothing here raises.

NEVER paste a comp from a guide site, a tier list or a stats site into the comp file: that
is the RM-846 class of content and may not enter the tree. Write only comps from your own
games or your own reading of set data ids, and say so in `_source` (it must contain
`operator-measured` or `rc-authored`, no host name, no scrubbed-descriptor shape).
The file carries NO ladder statistic of any kind (top-4 rate, average placement, win rate,
games played ...): the book attaches own-history numbers itself when a catalogue comp
matches. The loader re-implements the RM-846 provenance checks (tests/test_tft_meta_provenance_rm846.py
holds the rules; a test asserts these constants equal that guard's) because the guard only
sees tracked files and this file is deliberately untracked.

Both files are read with a BOUNDED read (at most the cap plus one byte, whatever stat() said a
moment earlier), decoded as utf-8-sig so a hand-saved BOM copy still loads, and a comp file
nested deeper than CURATED_MAX_DEPTH is refused before any recursive walk can raise
RecursionError (true-audit S144-T-2720..2724, pinned by
tests/test_tft_compbook_files_true_audit_s144t2720.py).
"""
from __future__ import annotations

import json
import logging
import math
import re
import time
from pathlib import Path

from core.polled_json import atomic_write_json

log = logging.getLogger("rc.tft.compbook_files")

ROOT = Path(__file__).resolve().parent.parent
CURATED_MAX_BYTES = 256 * 1024
SELECTED_MAX_BYTES = 4 * 1024
# A real comp file nests about 5 deep (doc, comps, comp, boards, stage list). The cap is far
# above that and far below the interpreter recursion limit the stat-key walk and the
# engine's validator would otherwise hit (S144-T-2720).
CURATED_MAX_DEPTH = 32
SELECT_ID_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}")

# Mirrors of tests/test_tft_meta_provenance_rm846.py (RC_OWN, DESCRIPTOR_RE, HOST_RE,
# STAT_KEYS). tests/test_tft_compbook_files_s182.py fails if either side drifts.
RC_OWN = ("rc-authored", "rc-measured", "operator-measured")
STAT_KEYS = frozenset({
    "top4_pct", "top4_rate", "top_4_rate", "top4", "win_rate", "winrate",
    "win_pct", "avg_placement", "average_placement", "avg_place",
    "play_rate", "playrate", "pick_rate", "pickrate", "games_played",
    "sample_size",
})
DESCRIPTOR_RE = re.compile(
    r"\b(?i:aggregator|guide site|guide author|guide|overlay app|overlay|"
    r"draft tool|stats site|tool|site|app|platform|tracker)\s+[A-Z]\b")
HOST_RE = re.compile(
    r"\b((?:[a-z0-9-]+\.)+(?:gg|com|net|org|io|lol|app|co|kr|cn|tv|me|xyz))\b",
    re.IGNORECASE)
_URL_RE = re.compile(r"https?://|www\.", re.IGNORECASE)


def _root(root: str | Path | None) -> Path:
    """Return the tree root: the caller's seam, else this checkout."""
    return Path(root) if root is not None else ROOT


def _set_ok(n: object) -> bool:
    """Return True for a plausible set number (a real int, not a bool, 1..999)."""
    return isinstance(n, int) and not isinstance(n, bool) and 0 < n < 1000


def curated_path(n: int, root: str | Path | None = None) -> Path:
    """Return the operator comp file path for set n (gitignored)."""
    return _root(root) / "data" / "tft" / f"comps_set{n}.json"


def selected_path(root: str | Path | None = None) -> Path:
    """Return the player's selection file path (gitignored)."""
    return _root(root) / "data" / "tft" / "compbook_selected.json"


def _too_deep(node: object, limit: int) -> bool:
    """Return True when node nests containers deeper than limit (top = 1); iterative, never recursion."""
    stack = [(node, 1)]
    while stack:
        cur, depth = stack.pop()
        if isinstance(cur, dict):
            children = cur.values()
        elif isinstance(cur, list):
            children = cur
        else:
            continue
        if depth > limit:
            return True
        stack.extend((child, depth + 1) for child in children)
    return False


def _read_capped(path: Path, cap: int) -> object:
    """Parse JSON from path reading at most cap + 1 bytes; OSError / ValueError / RecursionError raise."""
    with path.open("rb") as fh:
        data = fh.read(cap + 1)
    if len(data) > cap:
        msg = f"larger than {cap} bytes"
        raise ValueError(msg)
    return json.loads(data.decode("utf-8-sig"))


def _stat_hits(node: object, path: str = "") -> list:
    """Return every dict path under node whose key is a ladder-statistic field."""
    hits: list = []
    if isinstance(node, dict):
        for key, val in node.items():
            here = f"{path}.{key}" if path else str(key)
            if key in STAT_KEYS:
                hits.append(here)
            hits.extend(_stat_hits(val, here))
    elif isinstance(node, list):
        for i, val in enumerate(node):
            hits.extend(_stat_hits(val, f"{path}[{i}]"))
    return hits


def curated_problems(doc: object) -> list:
    """Return the file-level provenance problems of a parsed comp file (empty = acceptable)."""
    if not isinstance(doc, dict):
        return ["comp file is not a JSON object"]
    src = doc.get("_source")
    if not isinstance(src, str) or not src.strip():
        return ["_source is required (a string naming operator-measured or rc-authored)"]
    if _too_deep(doc, CURATED_MAX_DEPTH):
        return [f"comp file nests deeper than {CURATED_MAX_DEPTH} levels"]
    problems: list = []
    low = src.lower()
    if not any(marker in low for marker in RC_OWN):
        problems.append("_source names neither operator-measured nor rc-authored")
    if _URL_RE.search(src) or HOST_RE.search(src):
        problems.append("_source names a URL or host")
    if DESCRIPTOR_RE.search(src):
        problems.append("_source names an uncredited third party (scrubbed-descriptor shape)")
    problems.extend(f"forbidden statistic field {hit}" for hit in _stat_hits(doc))
    return problems


def load_curated(n: int, root: str | Path | None = None) -> dict | None:
    """Load the operator comp file for set n, or None (absent, unreadable, oversize, rejected)."""
    if not _set_ok(n):
        return None
    path = curated_path(n, root)
    try:
        if path.stat().st_size > CURATED_MAX_BYTES:
            log.warning("compbook: %s is larger than %d bytes - ignored", path.name, CURATED_MAX_BYTES)
            return None
        doc = _read_capped(path, CURATED_MAX_BYTES)
    except FileNotFoundError:
        return None
    except (OSError, ValueError, RecursionError) as exc:
        log.warning("compbook: %s unreadable: %s", path.name, exc)
        return None
    problems = curated_problems(doc)
    if problems:
        log.warning("compbook: %s rejected: %s", path.name, "; ".join(problems[:5]))
        return None
    return doc


def load_selected(n: int, root: str | Path | None = None) -> str | None:
    """Load the comp id the player selected for set n, or None (absent, other set, malformed)."""
    if not _set_ok(n):
        return None
    try:
        path = selected_path(root)
        if path.stat().st_size > SELECTED_MAX_BYTES:
            return None
        doc = _read_capped(path, SELECTED_MAX_BYTES)
    except FileNotFoundError:
        return None
    except (OSError, ValueError, RecursionError) as exc:
        log.warning("compbook: selection file unreadable: %s", exc)
        return None
    # type() is int: a stored 19.0 or true is not the int set 19 / 1 (S144-T-2722)
    if not isinstance(doc, dict) or type(doc.get("set_id")) is not int or doc["set_id"] != n:
        return None
    comp_id = doc.get("comp_id")
    if isinstance(comp_id, str) and SELECT_ID_RE.fullmatch(comp_id):
        return comp_id
    return None


def _finite_clock(now: object) -> float | None:
    """Return now as a finite float, or None for a bool, a non-number, NaN, an infinity or an overflow."""
    if isinstance(now, bool) or not isinstance(now, (int, float)):
        return None
    try:
        at = float(now)
    except OverflowError:
        return None
    return at if math.isfinite(at) else None


def save_selected(n: int, comp_id: str | None, root: str | Path | None = None,
                  now: float | None = None) -> bool:
    """Persist the selection atomically (tmp file, then replace); True when it landed."""
    if not _set_ok(n):
        return False
    if comp_id is not None and not (isinstance(comp_id, str) and SELECT_ID_RE.fullmatch(comp_id)):
        return False
    at = time.time() if now is None else _finite_clock(now)
    if at is None:
        # strict JSON only: a NaN / Infinity "at" is not JSON a browser can parse (S144-T-2723)
        log.warning("compbook: selection not saved: bad clock value %r", type(now).__name__)
        return False
    path = selected_path(root)
    doc = {"set_id": n, "comp_id": comp_id, "at": at}
    try:
        atomic_write_json(path, doc)
    except (OSError, ValueError) as exc:
        log.warning("compbook: selection not saved: %s", exc)
        return False
    return True
