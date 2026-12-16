"""Agent 2 - Data pipeline orchestrator.

Ties together DDragon static data and the scraper primitives into a
per-mode coach cache under ``data/coach_cache/``. That cache is the
primary input for Agent 4's learn-and-adapt loop and for the coaches
themselves when they need build/rune/matchup hints.

Data flow per run:

    DDragon version + champion roster
        |
        v
    For each (champion, mode):
        SiteDScraper.fetch_champion(champ, mode)     ----+
        SiteBScraper.fetch_champion(champ, mode)     ----+---> merge
                                                         |
        Agent 4 curated JSON (if present)         -------+
        |
        v
    Aggregated build bundle per champ+mode
        |
        v
    data/coach_cache/<mode>.json    (atomic-written)

Respects:
  * lib.http rate limit (<= 1 req/sec per host; shared with any other
    Phase 3 code using lib.http).
  * Circuit breaker (owned by Agent 6 via source_quality.json).
  * Scraper robots.txt checks (lib.scrapers._base.ScraperBase).

Usage:

    # Full refresh (all modes, all champions) - heavy
    python -m agents.agent2_backend.pipeline.orchestrator --all

    # One mode
    python -m agents.agent2_backend.pipeline.orchestrator --mode aram

    # Demo: 3 champions only, one mode
    python -m agents.agent2_backend.pipeline.orchestrator --mode sr_draft --limit 3 --champs Ahri Lux Darius

    # Just refresh the DDragon cache (cheap, 4 HTTP calls)
    python -m agents.agent2_backend.pipeline.orchestrator --ddragon-only
"""
from __future__ import annotations

import argparse
import json
import logging
import time
from pathlib import Path
from typing import Iterable

from core.polled_json import atomic_write_text
from lib.ddragon import DDragon, fetch_all as ddragon_fetch_all
from lib.http import Blocked, CircuitOpen, HttpError
from lib.scrapers import SiteBScraper, SiteDScraper
from lib.scrapers._base import InvalidTarget, champion_slug

logger = logging.getLogger("agent2.pipeline")

_PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent.parent
COACH_CACHE_DIR = _PROJECT_ROOT / "data" / "coach_cache"
CURATED_DIR = _PROJECT_ROOT / "data" / "meta_build" / "curated"

from lib.modes import PHASE3_MODES as SUPPORTED_MODES

# Mode mapping for scraper backends. SR ranked and SR draft share the
# same scrape target (build paths aren't materially different per Riot's
# queue split). Brawl has no dedicated pages; fall back to SR.
MODE_TO_SCRAPER_MODE = {
    "sr_draft": "sr",
    "sr_ranked": "sr",
    "aram":     "aram",
    "arena":    "arena",
    "brawl":    "brawl",
}


# What ONE source may raise without aborting the mode refresh (S144-T-1066):
# the HTTP client's errors, a refusal (robots / foreign host / InvalidTarget /
# UnacceptableBody / an HTTP status), any other OSError (disk full on the cache
# write, a socket timeout urllib let through) and a ValueError (a bad decode).
# Anything else - KeyError, TypeError, AttributeError - is a bug and surfaces.
_SOURCE_ERRORS = (HttpError, Blocked, CircuitOpen, OSError, RuntimeError, ValueError)


def _atomic_write_json(path: Path, data: object) -> None:
    atomic_write_text(path, json.dumps(data, indent=2, default=str))


def _positive_int(text: str) -> int:
    """argparse type for ``--limit``: a positive int (0 or a negative would
    write an empty or silently truncated bundle over the good cache)."""
    try:
        value = int(text)
    except ValueError:
        raise argparse.ArgumentTypeError("must be a positive integer") from None
    if value < 1:
        raise argparse.ArgumentTypeError("must be a positive integer")
    return value


def _check_limit(limit: object) -> None:
    """``limit`` is None or an int >= 1; a bool is not an int here."""
    if limit is None:
        return
    if isinstance(limit, bool) or not isinstance(limit, int):
        raise TypeError("limit must be an int or None")
    if limit < 1:
        raise ValueError("limit must be at least 1")


def _select_roster(champs: Iterable[str], limit: int | None) -> list[str]:
    """The champion list to scrape, checked before any network or write
    (S144-T-1065). A str is refused (it would be scraped one character at a
    time), every entry must be a str, duplicates are scraped once (first
    occurrence order kept), and an empty selection is refused because writing
    it would replace the mode's whole coach cache with an empty bundle."""
    if isinstance(champs, (str, bytes)):
        raise TypeError("champs must be an iterable of champion names, not a string")
    roster: list[str] = []
    seen: set[str] = set()
    for champ in champs:
        if not isinstance(champ, str):
            raise TypeError("every champion name must be a str")
        key = _dedupe_key(champ)
        if key not in seen:
            seen.add(key)
            roster.append(champ)
    if limit is not None:
        roster = roster[:limit]
    if not roster:
        raise ValueError("empty champion selection - coach cache left intact")
    return roster


def _dedupe_key(champ: str) -> str:
    """One key per scraped page (S144-T-2683).

    The scrapers fetch and cache by ``champion_slug``, so "Ahri", "ahri",
    " Ahri " and "Lee Sin" / "LeeSin" are one page; the first spelling wins.
    A name the slug refuses has no page and keys on its raw value (a NUL
    keeps it apart from every slug, which is only ASCII letters / digits).
    """
    try:
        return champion_slug(champ)
    except InvalidTarget:
        return "\0" + champ


def _has_usable_source(entries: dict[str, dict]) -> bool:
    """Report whether at least one site source returned a page (S144-T-2684).

    Only a site record carries ``status``; the curated record is local
    presence, never evidence that a scrape worked.
    """
    return any(
        src.get("status") == "ok"
        for entry in entries.values()
        for src in entry["sources"].values()
    )


class PipelineOrchestrator:
    def __init__(self) -> None:
        self._site_d = SiteDScraper()
        self._site_b = SiteBScraper()
        self._ddragon: DDragon | None = None

    # ---- DDragon -----------------------------------------------------
    def refresh_ddragon(self) -> dict:
        """Pull + cache the current DDragon bundles. ~4 HTTP calls."""
        t0 = time.time()
        result = ddragon_fetch_all()
        self._ddragon = DDragon(version=result["version"])
        logger.info("ddragon refresh OK: version=%s in %.1fs",
                    result["version"], time.time() - t0)
        return result

    def ddragon(self) -> DDragon:
        if self._ddragon is None:
            self._ddragon = DDragon()
        return self._ddragon

    def champion_roster(self) -> list[str]:
        """Return the current champion list (as Riot champion IDs - e.g. ``Ahri``,
        ``XinZhao``). Uses the most recent cached DDragon bundle.

        Raises:
            ValueError: the bundle has no champion map.

        """
        champions = self.ddragon().champions()
        # DDragon's champion.json has shape {"data": {"Ahri": {...}, ...}}.
        # A malformed bundle is a ValueError naming it, not an AttributeError
        # (S144-T-2686); an empty map still reaches _select_roster's refusal.
        data = champions.get("data", {}) if isinstance(champions, dict) else None
        if isinstance(data, dict):
            return sorted(data.keys())
        msg = "DDragon champion bundle has no champion map"
        raise ValueError(msg)

    # ---- per-champion scrape ----------------------------------------
    def _scrape_one(self, champ: str, mode: str) -> dict:
        """Fetch raw HTML from each scraper + surface the curated fallback.

        Returns:
            {
              "champion": "Ahri",
              "mode": "aram",
              "fetched_at": "2026-04-22T...",
              "sources": {
                  "site_d":  {"status": "ok" | "...", "bytes": int, "cache": str},
                  "site_b":  {...},
                  "curated":    {"present": bool, "path": "..." | None},
              }
            }

        """
        scraper_mode = MODE_TO_SCRAPER_MODE[mode]
        out: dict = {
            "champion": champ,
            "mode": mode,
            "scraper_mode": scraper_mode,
            "fetched_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "sources": {},
        }

        # --- site D ---
        try:
            html = self._site_d.fetch_champion(champ, mode=scraper_mode)
            out["sources"]["site_d"] = {
                "status": "ok",
                "bytes": len(html),
                "cache": _repo_rel(self._site_d.cache_path(
                    _cache_key(champ, scraper_mode), ext="html")),
            }
        except _SOURCE_ERRORS as e:
            out["sources"]["site_d"] = {"status": "error", "error": str(e)[:200]}
            logger.warning("site_d %s/%s: %s", champ, mode, e)

        # --- site B ---
        try:
            html = self._site_b.fetch_champion(champ, mode=scraper_mode)
            out["sources"]["site_b"] = {
                "status": "ok",
                "bytes": len(html),
                "cache": _repo_rel(self._site_b.cache_path(
                    _cache_key(champ, scraper_mode), ext="html")),
            }
        except _SOURCE_ERRORS as e:
            out["sources"]["site_b"] = {"status": "error", "error": str(e)[:200]}
            logger.warning("site_b %s/%s: %s", champ, mode, e)

        # --- curated fallback (Agent 4 writes here) ---
        out["sources"]["curated"] = _curated_entry(champ, mode)

        return out

    # ---- per-mode aggregation ---------------------------------------
    def refresh_mode(
        self,
        mode: str,
        champs: Iterable[str] | None = None,
        limit: int | None = None,
    ) -> dict:
        """Scrape all (or selected) champions for a mode and write the
        aggregated coach-cache JSON to ``data/coach_cache/<mode>.json``.

        Raises:
            ValueError: ``mode`` is unsupported or has no scraper mapping.

        """
        if mode not in SUPPORTED_MODES:
            raise ValueError(f"unsupported mode: {mode}")
        if mode not in MODE_TO_SCRAPER_MODE:
            # S144-T-1067: refused here, not as a KeyError inside the loop
            # after the first champion's network work.
            raise ValueError(f"mode {mode} has no scraper mapping")
        _check_limit(limit)

        # ``None`` means the whole roster; any explicit selection - an empty
        # one included - is the caller's list (S144-T-1065).
        if champs is None:
            roster = _select_roster(self.champion_roster(), limit)
        else:
            roster = _select_roster(champs, limit)

        logger.info("pipeline: mode=%s champions=%d", mode, len(roster))
        entries: dict[str, dict] = {}
        t0 = time.monotonic()
        for i, champ in enumerate(roster, start=1):
            if i == 1 or i % 10 == 0 or i == len(roster):
                logger.info("  [%d/%d] %s", i, len(roster), champ)
            entries[champ] = self._scrape_one(champ, mode)

        # S144-T-2684: a run in which no site returned a single page (network
        # down, circuit open, robots block, only refused names) carries no
        # information, so it never replaces the mode's previous cache.
        if not _has_usable_source(entries):
            msg = f"every site source failed for mode {mode} - coach cache left intact"
            raise RuntimeError(msg)

        bundle = {
            "mode": mode,
            "ddragon_version": self.ddragon().version,
            "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "champion_count": len(entries),
            "elapsed_sec": round(time.monotonic() - t0, 1),
            "champions": entries,
        }
        target = COACH_CACHE_DIR / f"{mode}.json"
        _atomic_write_json(target, bundle)
        logger.info("pipeline: wrote %s (%d champions, %.1fs)",
                    target.name, len(entries), bundle["elapsed_sec"])
        return bundle

    def refresh_all(self, limit: int | None = None) -> dict[str, dict]:
        self.refresh_ddragon()
        results: dict[str, dict] = {}
        for mode in SUPPORTED_MODES:
            try:
                results[mode] = self.refresh_mode(mode, limit=limit)
            except Exception as e:
                logger.exception("pipeline %s failed", mode)
                results[mode] = {"error": str(e)}
        return results


def _cache_key(champ: str, mode: str) -> str:
    """The cache-key shape the scrapers use internally - built by their own
    slug function, not a hand-kept copy of it (S144-T-599)."""
    return f"{champion_slug(champ)}_{mode}"


def _curated_entry(champ: object, mode: str) -> dict:
    """The curated-fallback record for one champion (S144-T-1064).

    The file name is the scrapers' own slug, so a name the slug refuses (a
    non-str, "c:zz", "../x", "a/b") never builds a path at all - it used to
    raise AttributeError for a non-str (aborting the whole mode refresh) and
    to probe a drive-relative or parent-dir path for the rest. Presence is
    read ONCE and means a regular file, and the path is repo-relative like
    every other path in the bundle."""
    try:
        name = champion_slug(champ)
    except InvalidTarget:
        return {"present": False, "path": None}
    curated_path = CURATED_DIR / mode / f"{name}.json"
    if not curated_path.is_file():
        return {"present": False, "path": None}
    return {"present": True, "path": _repo_rel(curated_path)}


def _repo_rel(path) -> str:
    """A path as written into the coach cache (gitignored runtime output,
    ``data/coach_cache/``): repo-relative, so the file never carries this
    machine's checkout path. A path outside the repo (a test's tmp dir, a
    relocated cache) is kept as given."""
    try:
        return Path(path).resolve().relative_to(_PROJECT_ROOT).as_posix()
    except ValueError:
        return str(path)


# -- module-level conveniences used by Agent 1 dispatch payloads -----

def refresh_ddragon() -> dict:
    return PipelineOrchestrator().refresh_ddragon()


def refresh_mode(mode: str, champs: list[str] | None = None, limit: int | None = None) -> dict:
    orch = PipelineOrchestrator()
    if champs is None:
        orch.refresh_ddragon()    # ensure DDragon is current before scraping
    return orch.refresh_mode(mode, champs=champs, limit=limit)


def refresh_all(limit: int | None = None) -> dict[str, dict]:
    return PipelineOrchestrator().refresh_all(limit=limit)


# -- CLI -------------------------------------------------------------

def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Agent 2 data pipeline")
    # S144-T-2685: exactly one action; a second one used to be ignored.
    action = p.add_mutually_exclusive_group(required=True)
    action.add_argument("--ddragon-only", action="store_true",
                        help="Refresh DDragon cache only (skip scrapers)")
    action.add_argument("--all", action="store_true",
                        help="Refresh DDragon + every mode")
    action.add_argument("--mode", choices=SUPPORTED_MODES, help="Refresh one mode")
    p.add_argument("--champs", nargs="+",
                   help="Limit scrape to specific champions (--mode only)")
    p.add_argument("--limit", type=_positive_int,
                   help="Cap champions per mode to N (>= 1; --mode or --all)")
    p.add_argument("-v", "--verbose", action="store_true")
    args = p.parse_args(argv)
    if args.champs is not None and not args.mode:
        p.error("--champs needs --mode")
    if args.limit is not None and args.ddragon_only:
        p.error("--limit does not apply to --ddragon-only")

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(name)s %(levelname)s %(message)s",
    )

    orch = PipelineOrchestrator()
    if args.ddragon_only:
        orch.refresh_ddragon()
        return 0
    if args.all:
        results = orch.refresh_all(limit=args.limit)
        # S144-T-2686: refresh_all records a failed mode and carries on, so
        # the exit code is the only place a scheduler can see the failure.
        failed = sorted(m for m, r in results.items() if "error" in r)
        if failed:
            logger.error("pipeline: %d mode(s) failed: %s", len(failed), ", ".join(failed))
            return 1
        return 0
    orch.refresh_ddragon()
    orch.refresh_mode(args.mode, champs=args.champs, limit=args.limit)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
