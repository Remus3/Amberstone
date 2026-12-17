# arch: GET /api/champions | section=dashboard | frozen=no
"""GET /api/champions - DDragon championId -> {name, slug} map (cached).

Carved out of routes_bridge.py when the cross-Claude bridge was
decommissioned (2026-06-24). The map feeds the user-build champion datalist
(``web/js/main.js`` ``_ubChampionsList``); it has no bridge dependency.

Contract (true-audit s144 cycle 158, tests/test_routes_champions_true_audit_s144t158.py):

- Always HTTP 200 with a JSON object ``{"<id>": {"name", "slug"}}``; a missing
  or unreadable file degrades to the last good map, or ``{}`` before the first
  good read. The raw error goes to the log, never to the response. A file
  over ``_MAX_BYTES`` is unreadable (S144-T-2620), and so is a document that
  parses but yields no usable champion - an error body, no ``data`` object,
  or only junk entries - so it never replaces a good map (S144-T-2619).
- The cache is keyed on the file's (mtime_ns, size), so a DDragon patch refresh
  reaches the map without an RC restart, and a FAILED read is never cached: the
  next request tries again (RM-1935, RM-1936).
- Only a positive integer id is admitted: an int (never a bool) or a string of
  ASCII digits; floats, signs, padding, non-ASCII digits and absurd lengths are
  skipped, never coerced (RM-1937). A name that is not a non-blank string
  falls back to the slug (RM-1938); so does one longer than 64 characters or
  holding a control, format or line / paragraph separator character, and a
  served name is trimmed (S144-T-2621). A slug (the entry key) must be 1-64
  ASCII letters, digits or underscores, else the entry is skipped
  (S144-T-2622).
- Only the expected read / parse failures degrade; any other exception is a
  bug and propagates to the dispatcher (RM-1939).
"""
from __future__ import annotations

import json
import logging
import re
import threading
import unicodedata

from dashboard._context import APP_DIR
from dashboard._dispatch import equals

log = logging.getLogger("rc.routes_champions")

# A DDragon champion key: ASCII digits only. Seven digits covers the live
# roster (1..950) and the throwback band (base + 60000) with room to spare,
# and bounds int() far below the interpreter's digit-count limit.
_KEY_RE = re.compile(r"[0-9]{1,7}")
_MAX_ID = 10 ** 7

# A DDragon champion id (the "data" key): the live roster is plain ASCII
# letters, the throwback rows are Jade_<Champion> (S144-T-2622).
_SLUG_RE = re.compile(r"[A-Za-z0-9_]{1,64}")

# The longest served name; the live roster's longest is 14 (S144-T-2621).
_MAX_NAME = 64

# The largest file read; the live en_US champion.json mirror is about 237 KB.
# A larger file is a failed read, never parsed (S144-T-2620).
_MAX_BYTES = 8 * 1024 * 1024

# Expected failures of one read + parse: absent / locked / mid-replace file,
# bad UTF-8, bad JSON, or JSON nested past the decoder's recursion limit.
_READ_ERRORS = (OSError, ValueError, RecursionError)

# (signature, encoded body) of the last GOOD read, or None before the first
# one. Replaced whole under the lock, never mutated; nothing outside this
# module reads it.
_CACHE: tuple[tuple[int, int], bytes] | None = None
_LOCK = threading.Lock()


def _champions_path():
    return APP_DIR / "data" / "meta" / "ddragon_champions.json"


def _champion_id(raw) -> int | None:
    """The positive integer id in a DDragon ``key``, or None when it is junk."""
    if isinstance(raw, bool):
        return None
    if isinstance(raw, int):
        cid = raw
    elif isinstance(raw, str) and _KEY_RE.fullmatch(raw):
        cid = int(raw)
    else:
        return None
    return cid if 0 < cid < _MAX_ID else None


# The trimmed display name, or the slug when the raw name is not a short
# visible label: not a str, blank, over _MAX_NAME characters, or holding a
# control / format / surrogate / private-use / unassigned (C*) or line /
# paragraph separator (Zl / Zp) character (S144-T-2621).
def _champion_name(raw: object, slug: str) -> str:
    if not isinstance(raw, str):
        return slug
    name = raw.strip()
    if not name or len(name) > _MAX_NAME:
        return slug
    for ch in name:
        cat = unicodedata.category(ch)
        if cat[0] == "C" or cat in {"Zl", "Zp"}:
            return slug
    return name


def _build_map(doc) -> dict:
    """{str(id): {name, slug}} from a parsed DDragon champion document."""
    data = doc.get("data") if isinstance(doc, dict) else None
    if not isinstance(data, dict):
        log.warning("api/champions: document has no 'data' object")
        return {}
    out: dict = {}
    skipped = 0
    for slug, entry in data.items():
        cid = _champion_id(entry.get("key")) if isinstance(entry, dict) else None
        if cid is None or not (isinstance(slug, str) and _SLUG_RE.fullmatch(slug)):
            skipped += 1
            continue
        out[str(cid)] = {"name": _champion_name(entry.get("name"), slug),
                         "slug": slug}
    if skipped:
        log.warning("api/champions: skipped %d malformed entr%s",
                    skipped, "y" if skipped == 1 else "ies")
    return out


# The parsed document, or None when the file is over _MAX_BYTES (S144-T-2620).
# At most one byte past the cap is read, so the bound holds even when the
# file grows between the caller's stat and this read. Read / decode / parse
# errors propagate to the caller's _READ_ERRORS handler.
def _read_doc() -> object:
    with _champions_path().open("rb") as fh:
        raw = fh.read(_MAX_BYTES + 1)
    if len(raw) > _MAX_BYTES:
        log.warning("api/champions: file is over %d bytes", _MAX_BYTES)
        return None
    return json.loads(raw.decode("utf-8"))


def _load() -> bytes:
    """The encoded map, re-read only when the file changed since the last
    good read. A failed read serves the last good body (or ``{}``) and is
    not cached, so the next request retries."""
    global _CACHE
    path = _champions_path()
    with _LOCK:
        cached = _CACHE
        fallback = cached[1] if cached is not None else b"{}"
        try:
            st = path.stat()
            sig = (st.st_mtime_ns, st.st_size)
            if cached is not None and cached[0] == sig:
                return cached[1]
            doc = _read_doc()
        except _READ_ERRORS as exc:
            log.warning("api/champions: read failed: %s", exc)
            return fallback
        champions = _build_map(doc)
        # A document with no usable champion is a failed read too: it never
        # replaces the last good map and is not cached (S144-T-2619).
        if not champions:
            log.warning("api/champions: no usable champion; serving the last "
                        "good map")
            return fallback
        body = json.dumps(champions).encode("ascii")
        _CACHE = (sig, body)
        return body


def _serve_champions(h) -> None:
    h._send(200, _load(), "application/json")


GET_ROUTES = [
    (equals("/api/champions"), _serve_champions),
]

POST_ROUTES: list = []
