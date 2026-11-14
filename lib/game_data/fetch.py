"""Fetch step of the game-data pipeline (P1-4): raw bodies, cached on disk.

``fetch(patch, client=..., cache_dir=...)`` resolves the patch against the
official version feed, then pulls every source's bodies for that patch through
ONE in-process client. Bodies are cached under
``cache_dir/<patch>/<source>/<sha256(url)[:16]>.body`` so a re-run skips work
already done; only the version feed is re-read, because it decides which patch
is current.

Era rule: a source that cannot serve an old patch's tables (not
era-addressable) is EXCLUDED when the requested patch is not the newest one,
and the exclusion is recorded - an old-ruleset query never mixes in today's
numbers.

A required source that cannot be fetched or parsed fails the whole fetch with
``MissingSourceError``; nothing is built from a partial set.

Wiki rule (RM-1227, ruling 51 ``RM962-S146-R51``): a source whose urls name the
League wiki host is requested over the network only when ``lib.wiki_consent``
finds a consent record. Without one, a wiki body not already in the cache is
never requested: the source is EXCLUDED and the refusal recorded, exactly like
the era rule, and the build runs from the other sources. A client that declares
``offline = True`` (``lib.game_data.replay.ReplayClient``: recorded bodies,
no socket) is operator-supplied text and is not refused.

Names on the path (s144 true-audit, S144-T-1539): the patch name comes from
the version feed or the caller and becomes a cache directory, part of every
source url and - through ``Build.version`` - the build directory. Only a plain
dotted name (``16.19.1``, ``lolpatch_3.7``; at most 64 characters of
``[0-9A-Za-z_]`` runs joined by single dots, never a Windows device name) is
accepted; anything else fails the fetch before a source is read. A source id
must be a plain name too (a ValueError otherwise), and every cache path is
asserted to stay under ``cache_dir``.

Cache (S144-T-1540..1542): a cached body that no longer parses is re-fetched
once, bypassing the cache, and replaced only if the fresh body parses; an
unreadable cache entry is a miss; a cache write that fails is logged and
counted in ``Fetched.cache_write_failures`` and never fails a fetch whose
sources all parsed.
"""
from __future__ import annotations

import hashlib
import logging
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Optional

# RM-258: core.polled_json, not a hand-rolled fixed `<dest>.tmp` + rename - a
# per-writer scratch name, a bounded retry on a transient WinError 5, and no
# scratch file left behind.
from core.polled_json import atomic_write_bytes as _atomic_write_bytes
from lib.game_data.sources import DDRAGON_VERSIONS_URL, SOURCES, Source, SourceParseError, parse_versions
from lib.http.client import HttpClient
from lib.wiki_consent import consent_problem, is_wiki_url

USER_AGENT_NOTE = "Amberstone game-data pipeline (one request per source per patch)"

log = logging.getLogger("rc.game_data.fetch")

# One path segment: runs of [0-9A-Za-z_] joined by SINGLE dots. No separator,
# no "." / "..", no leading or trailing dot (Windows drops a trailing dot, so
# "16.19." would alias "16.19"), no drive colon, no query or fragment char.
_NAME_RE = re.compile(r"[0-9A-Za-z_]+(?:\.[0-9A-Za-z_]+)*")
_NAME_MAX = 64
_WIN_DEVICES = frozenset(
    {"CON", "PRN", "AUX", "NUL"}
    | {f"COM{i}" for i in range(1, 10)}
    | {f"LPT{i}" for i in range(1, 10)}
)


def _plain_name(name: object) -> bool:
    """True when ``name`` is safe as one path segment and one url segment."""
    if type(name) is not str or not 0 < len(name) <= _NAME_MAX:
        return False
    if _NAME_RE.fullmatch(name) is None:
        return False
    return name.split(".", 1)[0].upper() not in _WIN_DEVICES


class MissingSourceError(RuntimeError):
    """A required source could not be fetched or parsed."""


@dataclass
class Fetched:
    version: str
    latest: str
    parsed: dict[str, dict] = field(default_factory=dict)
    excluded: dict[str, str] = field(default_factory=dict)
    cache_hits: int = 0
    fetched: int = 0
    cache_write_failures: int = 0


def live_client() -> HttpClient:
    """The pipeline's network client: the shared HttpClient (blocklist, per-host
    rate gate of 1 request/second, circuit breaker) with environment proxies
    ignored, so no local proxy can rewrite an upstream response."""
    return HttpClient(trust_env_proxy=False)


def _cache_path(cache_dir: Path, version: str, source_id: str, url: str) -> Path:
    key = hashlib.sha256(url.encode("utf-8")).hexdigest()[:16]
    path = cache_dir / version / source_id / f"{key}.body"
    # Defence in depth behind _plain_name: a cache path never leaves cache_dir.
    if not path.resolve().is_relative_to(cache_dir.resolve()):
        raise ValueError(f"cache path escapes cache_dir: {version!r}/{source_id!r}")
    return path


def _read_cached(path: Path) -> bytes | None:
    """The cached body, or None when there is none or it cannot be read."""
    if not path.is_file():
        return None
    try:
        return path.read_bytes()
    except OSError:
        return None


def _get(client: Any, url: str) -> bytes:
    resp = client.get(url)
    status = getattr(resp, "status", 200)
    if status != 200:
        raise MissingSourceError(f"HTTP {status} for {url}")
    return resp.body


def _collect(
    client: Any,
    cache_dir: Path,
    version: str,
    src: Source,
    out: Fetched,
    *,
    use_cache: bool,
) -> tuple[dict[str, bytes], dict[Path, bytes], int, str | None]:
    """One pass over ``src``'s urls: (bodies, fresh, cache hits, refusal)."""
    bodies: dict[str, bytes] = {}
    fresh: dict[Path, bytes] = {}
    hits = 0
    for name, url in src.urls(version).items():
        path = _cache_path(cache_dir, version, src.id, url)
        cached = _read_cached(path) if use_cache else None
        if cached is not None:
            bodies[name] = cached
            hits += 1
            continue
        # RM-1227: decided before the request, so no socket opens.
        if is_wiki_url(url) and getattr(client, "offline", False) is not True:
            problem = consent_problem()
            if problem is not None:
                refused = (
                    f"refused: automated wiki request without consent ({problem}; "
                    f"ruling RM962-S146-R51)"
                )
                return bodies, fresh, hits, refused
        try:
            body = _get(client, url)
        except MissingSourceError as exc:
            raise MissingSourceError(f"{src.id}: {exc}") from exc
        except Exception as exc:  # any transport failure fails the source
            raise MissingSourceError(f"{src.id}: fetch failed for {url}: {exc}") from exc
        out.fetched += 1
        bodies[name] = body
        fresh[path] = body
    return bodies, fresh, hits, None


def fetch(
    patch: Optional[str],
    *,
    client: Any = None,
    cache_dir: Path,
    sources: Iterable[Source] = SOURCES,
) -> Fetched:
    client = client if client is not None else live_client()
    cache_dir = Path(cache_dir)
    sources = list(sources)
    for src in sources:
        if not _plain_name(src.id):
            raise ValueError(f"source id is not a plain name: {src.id!r}")
    try:
        versions = parse_versions(_get(client, DDRAGON_VERSIONS_URL))
    except Exception as exc:  # every failure here is "no version feed"
        raise MissingSourceError(f"version feed: {exc}") from exc
    latest = versions[0]
    version = patch or latest
    if version not in versions:
        raise MissingSourceError(f"version feed: unknown patch {version!r}")
    if not _plain_name(version):
        raise MissingSourceError(
            f"version feed: patch name {version[:_NAME_MAX + 1]!r} is not a plain dotted name"
        )
    out = Fetched(version=version, latest=latest)
    for src in sources:
        if version != latest and not src.era_addressable:
            out.excluded[src.id] = f"not era-addressable; requested {version}, source serves only {latest}"
            continue
        bodies, fresh, hits, refused = _collect(client, cache_dir, version, src, out, use_cache=True)
        if refused is None:
            try:
                out.parsed[src.id] = src.parse(bodies)
            except SourceParseError as exc:
                if not hits:
                    raise MissingSourceError(f"{src.id}: {exc}") from exc
                # S144-T-1540: a cached body no longer parses (a stricter
                # parser, a hand-edited cache). Re-fetch the whole source once,
                # bypassing the cache; the fresh bodies replace the stale ones
                # only if they parse.
                bodies, fresh, hits, refused = _collect(
                    client, cache_dir, version, src, out, use_cache=False
                )
                if refused is None:
                    try:
                        out.parsed[src.id] = src.parse(bodies)
                    except SourceParseError as exc2:
                        raise MissingSourceError(f"{src.id}: {exc2}") from exc2
        if refused is not None:
            # Nothing of a refused source is parsed or cached; the others run.
            out.excluded[src.id] = refused
            continue
        out.cache_hits += hits
        # Cache only what parsed: a bad body must be re-fetched, not replayed.
        for path, body in fresh.items():
            try:
                _atomic_write_bytes(path, body)
            except OSError as exc:
                # S144-T-1542: the cache is an optimisation; the parsed data is
                # already in hand, so a failed write is counted, not fatal.
                out.cache_write_failures += 1
                log.warning(
                    "game-data cache write failed for source %s (%s); "
                    "the body will be fetched again next run",
                    src.id, type(exc).__name__,
                )
    return out
