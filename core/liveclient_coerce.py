"""Lenient Live Client list / bool coercion (RM-602, directive X-02).

Provenance: behaviour inspired by external reference E (re-implemented from
the behaviour description only; no code taken).

The Live Client ``:2999`` payload is foreign JSON. Two shape drifts are known:

* a LIST field can arrive OBJECT-SHAPED, ``{"0": a, "1": b}`` (seen on a
  Practice Tool game). The old per-module ``_as_list`` helpers returned ``[]``
  for it, which silently dropped real data.
* a BOOL field can arrive as the STRING ``"True"`` / ``"False"`` (the
  ``Stolen`` key on objective kill events).

Rules here, shared by ``dashboard/_liveclient.py`` and
``game_reader/snapshot_normalizer.py``:

``as_list(v, field)``
    list -> returned unchanged (same object); dict whose keys are ALL
    integer-like (int, or a string of ASCII digits with an optional leading
    minus) and all DISTINCT as numbers -> its values in NUMERIC key order,
    logging one WARNING the first time each ``field`` is coerced in this
    process; anything else -> ``[]``. It never raises. Two keys naming the
    same index (``"1"`` and ``"01"``, ``"0"`` and ``"-0"``) are refused, not
    merged: a real list never repeats an index and either order would be a
    guess. A key past the interpreter's int-string limit is not integer-like.
    A dict that changes size while it is read (another thread writing it)
    is refused, not raised. None, an empty dict and an empty string are
    "absent" and stay silent; any other refused value (a scalar, a dict with
    a non-integer or repeated key) logs one WARNING per ``field`` and SHAPE
    (its type plus the refusal reason), naming only its type, never the
    value, so a renamed or re-nested upstream field does not go dark
    silently - not even after an earlier refusal of that field in another
    shape (a str while the client loads). At most ``_WARNED_CAP`` distinct
    warnings are remembered; past that the rest stay silent.

``as_bool(v, default=False)``
    a real bool -> itself; "True" / "False" in any case, surrounding ASCII
    whitespace ignored -> the matching bool; anything else (incl.
    NBSP / ideographic-space / NEL / U+001C..U+001F padding, which
    ``str.strip()`` would eat) -> ``default``,
    returned as given (``core/live_event_deriver.py`` passes ``None`` so a
    missing flag stays unknown). Ints are NOT accepted (1/0 are not a
    documented wire shape and a count must never read as a flag).
"""
from __future__ import annotations

import logging
import re
import string
import threading
from typing import TypeVar

_log = logging.getLogger("core.liveclient_coerce")

_INT_KEY = re.compile(r"-?[0-9]+")

# Bound on remembered (field, kind) warning keys; a kind carries the refused
# value's type name, so a caller passing many types cannot grow the set.
_WARNED_CAP = 256

_D = TypeVar("_D")

# (field, kind) pairs already warned; kind is "coerced" or
# "refused:<type>:<reason>". Field labels are caller literals and JSON yields
# a handful of types, so the set stays small; _WARNED_CAP is the hard bound.
_warned: set[tuple[str, str]] = set()
_warned_lock = threading.Lock()


def _int_key(k: object):
    """``k`` as an int when it is integer-like, else None (bool is not)."""
    if isinstance(k, bool):
        return None
    if isinstance(k, int):
        return k
    if isinstance(k, str) and _INT_KEY.fullmatch(k):
        try:
            return int(k)
        except ValueError:
            # More digits than sys.get_int_max_str_digits() allows.
            return None
    return None


def _label(field: object) -> str:
    return field if isinstance(field, str) and field else "<unnamed>"


def _first(field: str, kind: str) -> bool:
    with _warned_lock:
        if (field, kind) in _warned or len(_warned) >= _WARNED_CAP:
            return False
        _warned.add((field, kind))
        return True


def _warn_coerced(field: str, n: int) -> None:
    if _first(field, "coerced"):
        _log.warning(
            "live-client list field %r arrived object-shaped (%d entries); "
            "read as a list in numeric key order (logged once per field)",
            field, n,
        )


def _refuse(field: str, v: object, why: str) -> list:
    if _first(field, f"refused:{type(v).__name__}:{why}"):
        _log.warning(
            "live-client list field %r arrived in an unusable shape (%s, %s); "
            "read as an empty list (logged once per field and shape)",
            field, type(v).__name__, why,
        )
    return []


def _pairs(v: object) -> tuple[list, str]:
    # (items, "") for a dict, else ([], why). The items are snapshotted
    # first: a dict another thread grows mid-read raises RuntimeError, which
    # must not escape a "never raises" reader.
    if not isinstance(v, dict):
        return [], "not a list or dict"
    try:
        pairs = list(v.items())
    except RuntimeError:
        return [], "changed while read"
    return pairs, ""


def as_list(v: object, field: str | None = None) -> list:
    """Coerce a Live Client list field per the module rules."""
    if isinstance(v, list):
        return v
    if v is None or (isinstance(v, (dict, str)) and not v):
        return []
    label = _label(field)
    pairs, why = _pairs(v)
    if why:
        return _refuse(label, v, why)
    keyed = []
    seen: set[int] = set()
    for k, val in pairs:
        ik = _int_key(k)
        if ik is None:
            return _refuse(label, v, "non-integer key")
        if ik in seen:
            return _refuse(label, v, "repeated index")
        seen.add(ik)
        keyed.append((ik, val))
    keyed.sort(key=lambda kv: kv[0])
    _warn_coerced(label, len(keyed))
    return [val for _, val in keyed]


def as_bool(v: object, default: _D = False) -> bool | _D:
    """Coerce a Live Client bool field per the module rules."""
    if isinstance(v, bool):
        return v
    if isinstance(v, str):
        # string.whitespace is the six ASCII spaces only; a bare strip() also
        # eats NBSP, U+3000, NEL and the U+001C..U+001F separators.
        s = v.strip(string.whitespace).lower()
        if s == "true":
            return True
        if s == "false":
            return False
    return default


def _reset_warned_for_tests() -> None:
    with _warned_lock:
        _warned.clear()
