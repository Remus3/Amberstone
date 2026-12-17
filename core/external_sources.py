"""Third-party fetch targets, as CONFIGURATION rather than as source.

Which stats host this install pulls tier tables, build pages and TFT comp
data from is a per-install fact, not a property of the code. Baked into
source it is two defects at once: a named third party shipped inside a
public repo, and a target nobody downstream can point somewhere else
without editing the module.

Resolution order per key, first hit wins:
  1. environment (``RC_EXTERNAL_<KEY>``, upper-cased; a list-valued key
     takes a comma-separated string)
  2. ``config/external_sources.json`` (gitignored; see the .example beside it)
  3. the inert placeholder in ``_INERT``, which resolves to nothing real so
     an unconfigured clone degrades down its caller's existing failure path
     instead of quietly fetching from somebody else's host.

Every lookup re-reads the file, deliberately. The targets are read at CALL
time - never frozen into a default argument or an import-time constant -
so a test can point a consumer somewhere else without reloading modules,
and an operator edit takes effect without a restart. The callers are all
rate-limited to at most one request per second per host, so the extra
stat() per fetch is free.

What counts as a hit (S144-T-2504..2510): a value is stripped, and one
holding a control character, DEL, a C1 control or a lone surrogate - never
sendable as a URL or an HTTP header - is absent at that source. The file is
read as UTF-8 with an optional BOM (a PowerShell 5.1 save), up to
MAX_CONFIG_BYTES; a file that is unreadable, larger, not JSON, nested past
the recursion limit or not a JSON object reads as unconfigured and logs ONE
warning per file state naming only the file name and the exception type,
never its content. A missing file is the normal unconfigured install and
logs nothing. A key must be a lower-case ASCII identifier (TypeError /
ValueError otherwise), since the env name is built from it. is_configured()
is False for any host under the reserved .invalid TLD (RFC 6761), the
placeholder included in any spelling, and for a value urlsplit refuses.

This is a leaf module (stdlib only) and is the one place ``lib/`` reaches
into ``core/``; it is a config reader, not a runtime dependency.
"""
from __future__ import annotations

import json
import logging
import os
import re
from pathlib import Path
from urllib.parse import urlsplit

_CONFIG = Path(__file__).parent.parent / "config" / "external_sources.json"

# Scheme + host that resolves nowhere. Used for the two scraper base URLs,
# which cannot be empty: ScraperBase refuses an empty base_url (ValueError) when it is
# CONSTRUCTED, so an empty string would turn "unconfigured" into a crash at
# pipeline start-up instead of the per-source fetch error the orchestrator
# already degrades through.
UNCONFIGURED_BASE_URL = "https://unconfigured.invalid"

_INERT: dict[str, object] = {
    "site_d_base_url": UNCONFIGURED_BASE_URL,
    "site_b_base_url": UNCONFIGURED_BASE_URL,
}


# S144-T-2507: the file is operator-authored and a few hundred bytes; one
# far past this is not a config, and every lookup would read it whole.
MAX_CONFIG_BYTES = 1 << 20

# S144-T-2506: distinct broken-file states already warned about, so a bad
# file logs once per state rather than once per lookup. Bounded: cleared
# when full, at worst repeating a warning.
MAX_WARNED_STATES = 64
_WARNED: set[tuple] = set()

_LOG = logging.getLogger(__name__)

# S144-T-2510: keys are code constants; the env name is built from them.
_KEY_RE = re.compile(r"[a-z][a-z0-9_]{0,63}")

# S144-T-2508: C0 controls, DEL, C1 controls and lone surrogates can never
# be sent as a URL or an HTTP header value.
_UNSENDABLE_RE = re.compile(r"[\x00-\x1f\x7f-\x9f\ud800-\udfff]")

# S144-T-2509: RFC 6761 reserves .invalid; such a host never resolves.
_RESERVED_TLD = "invalid"


def _check_key(key: object) -> str:
    if not isinstance(key, str):
        msg = f"external source key must be a str, not {type(key).__name__}"
        raise TypeError(msg)
    if not key.isascii() or _KEY_RE.fullmatch(key) is None:
        msg = "external source key must be a lower-case ASCII identifier"
        raise ValueError(msg)
    return key


def _clean(raw: object) -> str:
    if not isinstance(raw, str):
        return ""
    text = raw.strip()
    if _UNSENDABLE_RE.search(text) is not None:
        return ""
    return text


def _warn_once(reason: str, state: tuple) -> None:
    key = (reason, *state)
    if key in _WARNED:
        return
    if len(_WARNED) >= MAX_WARNED_STATES:
        _WARNED.clear()
    _WARNED.add(key)
    # The file NAME only: never its content, never the machine path.
    _LOG.warning(
        "%s %s - every key in it reads as unconfigured",
        _CONFIG.name,
        reason,
    )


def _blob() -> dict:
    try:
        with _CONFIG.open("rb") as fh:
            st = os.fstat(fh.fileno())
            raw = fh.read(MAX_CONFIG_BYTES + 1)
    except FileNotFoundError:
        return {}  # the normal unconfigured install: no warning
    except OSError as exc:
        _warn_once(f"is unreadable ({type(exc).__name__})", (str(_CONFIG),))
        return {}
    state = (str(_CONFIG), st.st_mtime_ns, st.st_size)
    if len(raw) > MAX_CONFIG_BYTES:
        _warn_once(f"is larger than {MAX_CONFIG_BYTES} bytes", state)
        return {}
    try:
        # utf-8-sig: a PowerShell 5.1 save carries a BOM (S144-T-2504).
        data = json.loads(raw.decode("utf-8-sig"))
    except (ValueError, RecursionError) as exc:
        _warn_once(f"is not valid JSON ({type(exc).__name__})", state)
        return {}
    if not isinstance(data, dict):
        _warn_once("is not a JSON object", state)
        return {}
    return data


def value(key: str) -> str:
    """The configured single value for `key`, or its inert placeholder.

    An empty string is the normal answer for an unconfigured install and
    callers must treat it as "no target", never as an error.
    """
    env = _clean(os.environ.get("RC_EXTERNAL_" + _check_key(key).upper(), ""))
    if env:
        return env
    raw = _clean(_blob().get(key))
    if raw:
        return raw
    fallback = _INERT.get(key, "")
    return fallback if isinstance(fallback, str) else ""


def values(key: str) -> list[str]:
    """The configured list for `key`, or an empty list.

    Empty is legitimate: a caller that sweeps several endpoints simply
    sweeps none. The environment override is comma-separated, since that
    is the only shape an env var can carry.
    """
    env = os.environ.get("RC_EXTERNAL_" + _check_key(key).upper(), "")
    if env.strip():
        return [p for p in map(_clean, env.split(",")) if p]
    raw = _blob().get(key)
    if not isinstance(raw, list):
        return []
    return [x for x in map(_clean, raw) if x]


def is_configured(key: str) -> bool:
    """True when `key` carries a real target rather than a placeholder."""
    resolved = value(key)
    if not resolved:
        return False
    try:
        host = urlsplit(resolved).hostname
    except ValueError:
        return False  # urlsplit refuses it, so no fetch can use it
    if host is None:
        return True
    tld = host.rstrip(".").rsplit(".", 1)[-1]
    return tld != _RESERVED_TLD
