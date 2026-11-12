"""Shared scraper primitives: robots.txt + response cache + last-fetch stamp."""
from __future__ import annotations

import json
import logging
import re
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlparse
from urllib.robotparser import RobotFileParser

from core.polled_json import atomic_write_text
from lib.http import Blocked, HttpError, get_client

_PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
SCRAPED_ROOT = _PROJECT_ROOT / "data" / "meta_build" / "scraped"

# RM-354. A bot wall is served as HTTP 200, so `status >= 400` is not an
# acceptance test for the BODY. These are the interstitials the two shipped
# targets actually sit behind (Cloudflare on site D, a JS challenge on
# site B) plus the other three walls in common use. Each entry is a phrase
# specific to a challenge page, never a bare vendor name: "cloudflare" alone
# would fire on any page that links a Cloudflare-hosted asset.
#
# Measured 2026-09-06 against the six real pages cached on Legion
# (data/meta_build/scraped/{site_b,site_d}/*.html, 2.9M characters): zero
# markers matched, scanning each document WHOLE. That measurement is what
# licenses the whole-document scan below - a head-only prefix would miss a
# marker pushed down by a long preamble, and the false-positive risk the
# prefix was meant to bound turned out not to exist.
BOT_WALL_MARKERS: tuple[str, ...] = (
    "just a moment...",
    "checking your browser before accessing",
    "attention required! | cloudflare",
    "cf-browser-verification",
    "cf_chl_opt",
    "__cf_chl",
    "enable javascript and cookies to continue",
    "ddos-guard",
    "please verify you are a human",
    "verifying you are human",
    "/_incapsula_resource",
    "px-captcha",
    "captcha-delivery.com",
)

# A floor, not a size estimate. It exists to catch the empty and truncated
# 200s that carry no marker at all; the real build pages this package fetches
# are 330KB-666KB, so nothing legitimate is anywhere near it.
MIN_BODY_BYTES = 512


class UnacceptableBody(RuntimeError):
    """A 2xx response whose body is not the document that was requested.

    Deliberately a ``RuntimeError`` subclass. The one production caller,
    ``_scrape_one`` in agents/agent2_backend/pipeline/orchestrator.py (both of its
    ``fetch`` call sites),
    already catches ``RuntimeError`` from ``fetch``, so an interstitial now
    takes the same per-source degradation path an HTTP 500 always did with
    no caller change.
    """


class InvalidTarget(ValueError, RuntimeError):
    """A champion / mode / role / lane a URL or cache name cannot be built from.

    Deliberately BOTH bases. ValueError is what a bad argument is, and what the
    unsupported-mode refusal always raised. RuntimeError is what ``_scrape_one``
    in agents/agent2_backend/pipeline/orchestrator.py already catches per
    source (the ``UnacceptableBody`` precedent above), so one bad roster name
    degrades that source instead of aborting the whole mode refresh.

    The message never echoes the caller's value: ``_scrape_one`` copies it
    into the coach-cache bundle it writes.
    """


# S144-T-599. A champion slug is what a URL path segment and a cache file
# name are built from, so it is checked here, at the one place both are
# derived. Riot's champion ids (the orchestrator's roster, DDragon
# champion.json keys) are all ASCII letters and digits, at most 12 long.
_SLUG_RE = re.compile(r"[a-z0-9]{1,32}")
# A role / lane query value is passed through unchanged (case kept), so a
# value that was valid keeps its exact URL and cache key.
_QUERY_TOKEN_RE = re.compile(r"[A-Za-z]{1,16}")


def champion_slug(champ: object) -> str:
    """The URL / cache-key slug for ``champ``, or ``InvalidTarget``.

    Normalisation is unchanged (strip, lower, drop spaces and apostrophes);
    the RESULT must be 1-32 ASCII letters / digits. The ASCII check runs
    first because ``str.lower`` maps some non-ASCII letters to ASCII ones
    (KELVIN SIGN to "k"). No slug is guessed for a display name such as
    "Dr. Mundo": it is refused, not rewritten.
    """
    if not isinstance(champ, str):
        raise InvalidTarget("champion must be a str")
    if not champ.isascii():
        raise InvalidTarget("champion must be ASCII")
    slug = champ.strip().lower().replace(" ", "").replace("'", "")
    if not _SLUG_RE.fullmatch(slug):
        raise InvalidTarget("champion must be 1-32 ASCII letters or digits")
    return slug


def mode_template(table: dict, mode: object) -> str:
    """``table[mode]`` for a str key, else ``InvalidTarget``."""
    if not isinstance(mode, str) or mode not in table:
        raise InvalidTarget("unsupported mode")
    return table[mode]


def query_token(value: object, name: str) -> str | None:
    """A role / lane query value: None or "" means none; a str of 1-16 ASCII
    letters is returned unchanged; anything else is ``InvalidTarget``."""
    if value is None or (isinstance(value, str) and value == ""):
        return None
    # No lower() runs here, so the literal [A-Za-z] class alone keeps a
    # non-ASCII letter out (no isascii() pre-check is needed, unlike the slug).
    if not isinstance(value, str) or not _QUERY_TOKEN_RE.fullmatch(value):
        raise InvalidTarget(f"{name} must be 1-16 ASCII letters")
    return value


def _reject_reason(text: str, body: bytes) -> str | None:
    """Why this 2xx body must not be cached, or None if it is acceptable.

    Returns a short stamp-safe token, never a raw remote string - the reason
    is written into ``_last_fetch.json`` and read by health probes.

    Markers are checked BEFORE the length floor, because the token is a
    diagnosis and both can be true of the same body: a short interstitial
    reported as "too_short" tells an operator nothing, where "bot_wall" tells
    them to back off or rotate the user agent. Measured while writing the
    RM-354 tests - the row's own filed example,
    ``<html><title>Just a moment...</title></html>``, is 44 bytes, so a
    floor-first order labelled the canonical bot wall a truncation.
    """
    lowered = text.lower()
    for marker in BOT_WALL_MARKERS:
        if marker in lowered:
            return "bot_wall"
    if len(body) < MIN_BODY_BYTES:
        return f"too_short_{len(body)}b"
    return None


def _atomic_write_text(path: Path, text: str) -> None:
    # RM-258: core.polled_json, not a hand-rolled `<dest>.tmp` + os.replace.
    # It writes the UTF-8 bytes verbatim (Path.write_text turned a served
    # "\r\n" into "\r\r\n" on Windows), uses a per-writer scratch name,
    # retries a transient WinError 5 and never leaves its scratch file.
    atomic_write_text(path, text)


def _atomic_write_json(path: Path, data: Any) -> None:
    _atomic_write_text(path, json.dumps(data, indent=2))


class ScraperBase:
    site: str = ""  # subclass must set
    base_url: str = ""  # subclass must set, scheme+host only

    def __init__(self, logger_name: str | None = None) -> None:
        # A real raise, not an assert: under python -O an empty site would cache into the scrape root.
        if not self.site or not self.base_url:
            raise ValueError("subclass must set site and base_url")
        self._client = get_client()
        self._robots: RobotFileParser | None = None
        self._robots_loaded = False
        self._cache_dir = SCRAPED_ROOT / self.site
        self._cache_dir.mkdir(parents=True, exist_ok=True)
        self._last_fetch_path = SCRAPED_ROOT / "_last_fetch.json"
        self._log = logging.getLogger(logger_name or f"lib.scrapers.{self.site}")

    # ----- robots.txt -----------------------------------------------
    def _load_robots(self) -> None:
        if self._robots_loaded:
            return
        self._robots_loaded = True
        rp = RobotFileParser()
        url = f"{self.base_url.rstrip('/')}/robots.txt"
        try:
            resp = self._client.get(url, timeout=10.0)
            if resp.status == 200:
                rp.parse(resp.text().splitlines())
                self._robots = rp
                self._log.info("robots.txt loaded for %s", self.site)
            else:
                self._log.warning("robots.txt %s: HTTP %d - permissive fallback", self.site, resp.status)
        except (HttpError, Blocked) as e:
            self._log.warning("robots.txt fetch failed for %s: %s - permissive fallback", self.site, e)

    def can_fetch(self, url: str, user_agent: str = "Amberstone/3.0") -> bool:
        self._load_robots()
        if self._robots is None:
            return True  # permissive fallback when robots.txt is unreachable
        return self._robots.can_fetch(user_agent, url)

    # ----- cache / stamping -----------------------------------------
    def cache_path(self, name: str, ext: str = "html") -> Path:
        # ":" too (S144-T-599): on Windows "c:x.html" joined onto the cache
        # dir is a DRIVE-RELATIVE path (the write lands outside the cache),
        # and "a:b.html" names an NTFS alternate data stream of file "a".
        safe = name.replace("/", "_").replace("\\", "_").replace(":", "_")
        return self._cache_dir / f"{safe}.{ext}"

    def stamp_last_fetch(self, key: str, status: str = "ok", **extra: Any) -> None:
        ts = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        try:
            cur = json.loads(self._last_fetch_path.read_text(encoding="utf-8"))
        except (FileNotFoundError, json.JSONDecodeError):
            cur = {}
        bucket = cur.setdefault(self.site, {})
        entry: dict[str, Any] = {"ts": ts, "status": status}
        entry.update(extra)
        bucket[key] = entry
        _atomic_write_json(self._last_fetch_path, cur)

    # ----- fetch helper ---------------------------------------------
    def _same_origin(self, url: str) -> bool:
        a, b = urlparse(url), urlparse(self.base_url)
        return (a.scheme.lower(), (a.netloc or "").lower()) == (
            b.scheme.lower(), (b.netloc or "").lower())

    def fetch(self, path: str, cache_key: str, ext: str = "html") -> str:
        url = path if path.startswith("http") else f"{self.base_url.rstrip('/')}/{path.lstrip('/')}"
        # RM-374 (contract change, stated): an absolute URL must share
        # scheme + host with base_url. robots.txt is parsed from base_url and
        # RobotFileParser matches on PATH only, so a foreign host would be
        # authorized by THIS site's rules and cached under THIS site's dir.
        # Refused before robots, network or cache are touched.
        if not self._same_origin(url):
            self.stamp_last_fetch(cache_key, status="foreign_host")
            raise PermissionError(f"{self.site}: refusing foreign-host URL {url!r}; "
                             f"fetch() only serves {self.base_url}")
        if not self.can_fetch(url):
            self.stamp_last_fetch(cache_key, status="robots_disallowed")
            raise PermissionError(f"robots.txt disallows {url} for {self.site}")
        try:
            resp = self._client.get(url)
        except (HttpError, Blocked) as e:
            self.stamp_last_fetch(cache_key, status="network_error", error=str(e))
            raise
        if resp.status >= 400:
            self.stamp_last_fetch(cache_key, status=f"http_{resp.status}")
            raise RuntimeError(f"{self.site} {url}: HTTP {resp.status}")
        text = resp.text()
        # RM-354. The body is judged BEFORE it reaches the cache. Writing
        # first and validating after would already have destroyed the
        # previous good page - `cache_path` is only ever a write target in
        # this class, so there is no read-back to recover it from.
        reason = _reject_reason(text, resp.body)
        if reason is not None:
            self.stamp_last_fetch(cache_key, status=reason, bytes=len(resp.body))
            self._log.warning(
                "%s %s: HTTP %d but body rejected (%s) - cache left intact",
                self.site, url, resp.status, reason,
            )
            raise UnacceptableBody(
                f"{self.site} {url}: HTTP {resp.status} but body rejected ({reason})")
        _atomic_write_text(self.cache_path(cache_key, ext=ext), text)
        self.stamp_last_fetch(cache_key, status="ok", bytes=len(resp.body))
        return text
