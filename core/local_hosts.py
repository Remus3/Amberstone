# arch: per-host network identity config | section=core
"""
core/local_hosts.py - this machine's network identity, from per-host CONFIG.

The tailnet node name, tailnet name and addresses, the LAN address and subnet,
and the extra TLS SANs are per-host values kept in the GITIGNORED
ops/local_hosts.json (template: ops/local_hosts.example.json), never as
literals in a tracked file - the public tree and its history were scrubbed of
them (MAIN 2246 ORDER sections 3-4, 2026-10-09).

An absent or malformed file is an empty config, and every caller then falls
back to loopback: nothing binds or names a non-loopback address by default.
Nothing here ever raises on bad config: load() returns {} for an unreadable,
undecodable, malformed, pathologically nested or non-object file, and
tailnet_ipv4() / cert_sans() treat a non-dict cfg as empty (S144-T-959,
S144-T-961).

The file is decoded the way JSON allows - UTF-8 with or without a BOM, or
UTF-16 / UTF-32 - because PowerShell 5.1 writes a BOM (``Set-Content
-Encoding UTF8``) or UTF-16 (``Out-File``, ``>``) and tools/regen_rc_cert.ps1
reads such a file fine; a strict UTF-8 read here silently dropped the whole
config while the cert still carried its SANs (S144-T-958).

A file that is present but unusable, a configured value that is unusable, and
cert_sans entries that are skipped are each a WARNING on logger
``rc.local_hosts`` naming the file, the error class or a count - never a
configured value, because these values never go into a log (S144-T-960,
S144-T-962). An ABSENT file is the documented default and logs nothing.
"""
from __future__ import annotations

import ipaddress
import json
import logging
import string
from pathlib import Path

log = logging.getLogger("rc.local_hosts")

PATH = Path(__file__).resolve().parent.parent / "ops" / "local_hosts.json"
_TAILNET = ipaddress.ip_network("100.64.0.0/10")

# A TLS SAN is a DNS name (IA5String, so ASCII; a wildcard label allowed) or
# an IP address. Anything with whitespace, a comma, a control character,
# brackets or a non-ASCII character can never be one (S144-T-962).
_SAN_CHARS = frozenset(string.ascii_letters + string.digits + ".-:_*")
_SAN_MAX_LEN = 253


def _load_failed(p: Path, why: str) -> dict:
    log.warning("per-host config %s ignored (%s); loopback only", p.name, why)
    return {}


def load(path=None) -> dict:
    """The per-host config as a dict; {} when absent or malformed.

    Never raises on file content: an unreadable path, undecodable bytes,
    invalid or pathologically nested JSON, or a top level that is not an
    object all give {} plus one WARNING. An absent file gives {} silently.
    """
    p = Path(path) if path is not None else PATH
    try:
        raw = p.read_bytes()
    except FileNotFoundError:
        return {}
    except OSError as exc:
        return _load_failed(p, f"unreadable: {type(exc).__name__}")
    try:
        # bytes, not str: json picks UTF-8 / UTF-8-BOM / UTF-16 / UTF-32.
        doc = json.loads(raw)
    except json.JSONDecodeError as exc:
        return _load_failed(
            p, f"invalid JSON at line {exc.lineno} column {exc.colno}")
    except (ValueError, RecursionError) as exc:
        return _load_failed(p, f"undecodable: {type(exc).__name__}")
    if not isinstance(doc, dict):
        return _load_failed(p, f"top level is {type(doc).__name__}, not an object")
    return doc


def _cfg(cfg) -> dict:
    """``cfg`` when it is a dict, the on-disk config when None, else {}."""
    if cfg is None:
        return load()
    return cfg if isinstance(cfg, dict) else {}


def tailnet_ipv4(cfg=None):
    """Return this box's tailnet IPv4 when configured AND inside 100.64.0.0/10, else None.

    A blank or absent value is the unconfigured default (silent); a non-blank
    value that is not such an address is a WARNING (the value is not logged).
    """
    raw = _cfg(cfg).get("tailnet_ipv4")
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        return None
    if isinstance(raw, str):
        try:
            addr = ipaddress.IPv4Address(raw.strip())
        except ValueError:
            addr = None
        if addr is not None and addr in _TAILNET:
            return str(addr)
    log.warning("per-host config tailnet_ipv4 is not an address in "
                "100.64.0.0/10 (%s); tailnet bind skipped", type(raw).__name__)
    return None


def _usable_san(s: str) -> bool:
    return 0 < len(s) <= _SAN_MAX_LEN and all(ch in _SAN_CHARS for ch in s)


def cert_sans(cfg=None) -> list:
    """Extra TLS SAN entries (names or addresses), strings only, de-duplicated.

    Entries are stripped; blank entries and repeats are dropped silently.
    A non-string entry or a string that can never be a SAN (see
    ``_SAN_CHARS`` / ``_SAN_MAX_LEN``) is dropped with one WARNING giving the
    count, never the values. A ``cert_sans`` that is present but not a list
    is a WARNING and gives [].
    """
    raw = _cfg(cfg).get("cert_sans")
    if not isinstance(raw, list):
        if raw is not None:
            log.warning("per-host config cert_sans is %s, not a list; "
                        "no extra SANs", type(raw).__name__)
        return []
    out = []
    skipped = 0
    for entry in raw:
        if not isinstance(entry, str):
            skipped += 1
            continue
        item = entry.strip()
        if not item or item in out:
            continue
        if not _usable_san(item):
            skipped += 1
            continue
        out.append(item)
    if skipped:
        log.warning("per-host config cert_sans: skipped %d entries that are "
                    "not a usable TLS SAN name or address (values not logged)",
                    skipped)
    return out
