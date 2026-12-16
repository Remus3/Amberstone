"""core/auto_accept_pref.py - LCU ready-check auto-accept on/off preference.

A tiny, NON-frozen preference flag so the dashboard can turn the frozen
``lcu/lcu_client.py`` auto-accept loop on or off without editing the loop's
logic. The frozen ``_auto_accept_tick`` consults ``is_enabled()`` right before
it calls ``accept_queue()``; everything else in the tick (rune application,
connect retry) is untouched.

TWO GATES, ONE SOURCE OF TRUTH (RM-1222, s145). Ready checks can be accepted
by two independent mechanisms: the LCU agent (``tools/lcu_agent.py``
``auto_features``, gated by its ``CONFIG["auto_accept"]``) and RC's in-process
loop (gated by this module). This file is the truth for BOTH: the agent seeds
its CONFIG from ``is_enabled()`` at boot and re-reads it every auto-features
tick (``_sync_auto_accept_from_pref``), because that CONFIG alone was process
memory and every agent restart showed Off while the saved choice said on. The
dashboard "Auto Accept" control DISPLAYS the agent's CONFIG
(``state.lcu.config.auto_accept``); on a click it posts the bool to
``/api/lcu/auto-accept`` (``dashboard/routes_auto_accept.py``), which writes
here, and only after that save lands sends the agent a ``set_config``. A
failed save puts the control back and says so (``web/js/main.js``
``_setAutoAccept``).

Default is DISABLED (False) - s144 true-audit cycle 83. It used to be True
("preserve the historical always-on behavior"), but the agent's boot default
is False, so with no stored choice here the UI said Off while this gate kept
accepting every ready check: the s171 "silently always on regardless of the UI
state" class. The default is now drift-guarded against the agent's
(``tests/test_auto_accept_pref_hardening_s144t083.py``). A stored choice
always wins over the default - in both gates, since RM-1222.

Read failures, by kind:
  * absent file -> the default (no choice was ever stored; not a warning).
  * a transient OS error (a sharing violation while the writer swaps the file
    in) -> the value the last DEFINITIVE read returned or the last write
    stored, else the default, so a hiccup neither turns auto-accept on nor off
    behind the operator's back. An absent or corrupt file is definitive too:
    it moves the memo to the default it answered, so a removed or junked
    file followed by a hiccup cannot bring back an older "on" (s144 true-audit
    cycle 636, S144-T-2604).
  * corrupt content -> the default: the stored choice is unknown, and
    accepting a queue nobody asked for is the worse error. Corrupt means
    larger than ``_MAX_BYTES`` (the writer emits under 20 bytes; the read is
    capped so a huge file is never loaded at 1 Hz), non-UTF-8, not JSON, a
    duplicated key anywhere (``{"enabled": false, "enabled": true}`` is
    ambiguous; RC never writes one), or not ``{"enabled": bool}``. One leading
    UTF-8 BOM (a hand save from Notepad or PowerShell 5.1) is skipped first.
  Each problem is logged ONCE per distinct kind (the reader runs at about
  1 Hz while a ready check is pending) and a good read re-arms the warning.
  The log line never carries the file's content.

State lives in ``data/auto_accept_pref.json`` ({"enabled": bool}), written
atomically (``core.polled_json.atomic_write_text``: scratch file, fsync,
bounded-retry replace) so the reader never sees a half-written file.
"""
from __future__ import annotations

import json
import logging
import threading
from pathlib import Path
from typing import Optional

from core.distribution import is_distribution
from core.polled_json import atomic_write_text

_log = logging.getLogger("rc.lcu")

_PREF_PATH = Path(__file__).resolve().parent.parent / "data" / "auto_accept_pref.json"

# Serializes writes (no POST interleaves with another); reads take no lock.
_WRITE_LOCK = threading.Lock()

# Default-OFF: no stored choice -> agree with the agent's boot default, which
# is what the dashboard control shows.
_DEFAULT_ENABLED = False


# Ruling 2026-12-08 R1 (docs/rulings/2026-12-08-remote-lcu-control.md): with
# the DISTRIBUTION_BUILD marker (core.distribution.is_distribution),
# is_enabled() is False whatever the file says - so both gates above stay off -
# and set_enabled() raises AutoAcceptRefusedError without writing. The operator's
# own checkout carries no marker and is unchanged (R3). Not an OSError on
# purpose: the route maps OSError to a retryable 503.
class AutoAcceptRefusedError(RuntimeError):
    """set_enabled() in a distribution build (ruling 2026-12-08 R1)."""


# The writer emits ``{"enabled": false}`` (18 bytes). The reader asks the
# handle for at most _MAX_BYTES + 1 bytes, so a huge file is never loaded
# (at about 1 Hz during a ready check) and a larger file reads as corrupt.
_MAX_BYTES = 4096

_UTF8_BOM = b"\xef\xbb\xbf"

# Value the last DEFINITIVE read returned (a good read, an absent file or a
# corrupt one), or the last value written (None = none yet). Returned on a
# transient read error only. A plain attribute store is atomic under the GIL;
# no lock is needed for a single bool. Known, accepted window: a read that
# started before a concurrent set_enabled() can store the older value after
# it; the next read corrects it, and the memo is only ever consulted on a
# transient OSError.
_last_good: Optional[bool] = None

# Last read problem logged (dedupe key); None after a good read.
_last_problem: Optional[str] = None


class _DuplicateKey(ValueError):
    """A JSON object names one key twice (RC's writer never does)."""


def _no_duplicate_keys(pairs: list) -> dict:
    keys = [k for k, _ in pairs]
    if len(set(keys)) != len(keys):
        raise _DuplicateKey
    return dict(pairs)


def _note_problem(kind: str, *, fallback: bool) -> None:
    """Log a read problem once per distinct kind until a good read re-arms it.

    ``fallback`` names what the caller answers: the last known value (True)
    or the default (False).
    """
    global _last_problem
    if kind != _last_problem:
        _last_problem = kind
        _log.warning("auto-accept preference unreadable (%s) - %s", kind,
                     "using the last known value" if fallback
                     else "using the default (off)")


def _read_raw() -> bytes:
    """At most _MAX_BYTES + 1 bytes of the pref file (OSError propagates)."""
    with _PREF_PATH.open("rb") as fh:
        return fh.read(_MAX_BYTES + 1)


def _parse(raw: bytes) -> tuple[Optional[bool], str]:
    """(the stored bool, "") or (None, the corrupt kind)."""
    if len(raw) > _MAX_BYTES:
        return None, "corrupt: too large"
    if raw.startswith(_UTF8_BOM):
        raw = raw[len(_UTF8_BOM):]
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        return None, "corrupt: not UTF-8"
    try:
        data = json.loads(text, object_pairs_hook=_no_duplicate_keys)
    except _DuplicateKey:
        return None, "corrupt: duplicate key"
    except (ValueError, RecursionError):
        # RecursionError: a deeply nested document exhausts the decoder's
        # stack instead of failing as a ValueError.
        return None, 'corrupt: not {"enabled": bool}'
    val = data.get("enabled") if isinstance(data, dict) else None
    if not isinstance(val, bool):
        return None, 'corrupt: not {"enabled": bool}'
    return val, ""


def is_enabled() -> bool:
    """Return whether ready-check auto-accept is currently enabled.

    Never raises (the live tick calls it); see the module docstring for what
    each kind of read failure returns. Always False in a distribution build.
    """
    global _last_good, _last_problem
    if is_distribution():
        return False
    try:
        raw = _read_raw()
    except FileNotFoundError:
        _last_good = _DEFAULT_ENABLED
        _last_problem = None
        return _DEFAULT_ENABLED
    except OSError as exc:
        memo = _last_good
        _note_problem(f"read failed: {type(exc).__name__}", fallback=memo is not None)
        return _DEFAULT_ENABLED if memo is None else memo
    val, kind = _parse(raw)
    if val is None:
        _last_good = _DEFAULT_ENABLED
        _note_problem(kind, fallback=False)
        return _DEFAULT_ENABLED
    _last_good = val
    _last_problem = None
    return val


def set_enabled(enabled: bool) -> bool:
    """Persist the auto-accept preference atomically. Returns the stored bool.

    ``enabled`` must be a real bool: ``bool("false")`` is True, so coercing a
    caller's value used to store the opposite of what a string meant.
    Raises TypeError for a non-bool (nothing is written) and lets the write's
    OSError propagate (the memo is left unchanged). Raises AutoAcceptRefusedError
    in a distribution build, before anything else (nothing is written).
    """
    global _last_good
    if is_distribution():
        raise AutoAcceptRefusedError
    if not isinstance(enabled, bool):
        raise TypeError("enabled must be a bool")
    with _WRITE_LOCK:
        atomic_write_text(_PREF_PATH, json.dumps({"enabled": enabled}))
        _last_good = enabled
    _log.info("auto-accept preference set: enabled=%s", enabled)
    return enabled
