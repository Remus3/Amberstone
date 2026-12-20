# arch: TFT mode coach (set resolved by tft/tft_set.py) | section=coaching | frozen=no
"""
coaches/tft_coach.py
Phase 1 Step 5 - TFT coach facade (post-T2 #6 dashboard-only).

This module is a thin facade. Runtime polling, coaching orchestration, and
TftLiveAnalysis are owned by core/tft_worker.TftWorker - not this class.

Responsibilities retained here:
  - reset_state() - blanks the two TFT data files (the worker's state is
    never touched: app/_game_lifecycle.py builds a fresh TftWorker per game)
  - shutdown() - drops the worker reference and blanks the data files
    (app/_game_lifecycle.py owns TftWorker lifecycle)

Responsibilities that moved to TftWorker:
  - TftStateReader ownership
  - TftCoachEngine ownership and coaching submission
  - TftLiveAnalysis ownership and vision loop
  - _poll_loop() background thread
  - force scans (core/tft_worker.py _maybe_force_scan reads data/force_scan.json)

Single authoritative TFT coaching path: TftWorker._run().

Removed in the lane 8 session 134 audit (tests/test_tft_coach_lane8_s134.py):
the Tk right-click `_force_refresh_all`, which had no caller once RC went
tkinter-free, and the worker branch of `reset_state`, which no production
caller could reach and which half-reset another module's private state.
"""

import logging
import sys
from pathlib import Path
from typing import TYPE_CHECKING

from coaches._base_coach import safe_write

logger = logging.getLogger("rc.coaches.tft")

_APP_DIR = Path(__file__).parent.parent
if str(_APP_DIR) not in sys.path:
    sys.path.insert(0, str(_APP_DIR))

if TYPE_CHECKING:
    from core.tft_worker import TftWorker

# `_read_api_key` was removed in the lane 8 cycle 34 audit. It read
# API-Key-Claude.txt into a local and had ZERO callers - no direct call, no
# getattr, no string dispatch, no __all__ and no star import (checked in both
# directions). The private duplicate that lived in the twin PBE coach was
# deleted with it by RM-292 (b) (2026-10-25). The live TFT key path is a different
# symbol entirely: `_try_read_api_key` in app/_game_lifecycle.py, which
# reaches the worker without passing through this facade. A dead function
# that loads a secret is a latent secret path with no offsetting benefit,
# so it is gone rather than hardened.


# One TFT board: rows A (front) to D (back), 7 columns. A hex holds exactly
# one unit, so allocation below is greedy against a shared occupancy set - the
# per-class lists are PREFERENCES, not reservations. The head of each list
# reproduces the original hand-picked spread (tanks spaced across the front,
# mages centre-back, ranged on the back flank); the tail exists only so that a
# class with more members than preferred columns still lands somewhere legal
# instead of stacking two units on one hex.
_ALL_HEXES = tuple(f"{row}{col}" for row in "ABCD" for col in range(1, 8))
_TANK_HEXES = ("A1", "A3", "A5", "A7", "A2", "A4", "A6",
               "B1", "B3", "B5", "B7", "B2", "B4", "B6")
_MAGE_HEXES = ("D3", "D4", "D2", "D5", "D1", "C3", "C4", "C2", "C5", "C1")
_RANGED_HEXES = ("D6", "D7", "D5", "C6", "C7", "D2", "D1", "C5", "C2", "C1")


def _claim_hex(preferred, taken):
    """First free hex from ``preferred``, then anywhere legal. None if full."""
    for hexid in preferred:
        if hexid not in taken:
            taken.add(hexid)
            return hexid
    for hexid in _ALL_HEXES:
        if hexid not in taken:
            taken.add(hexid)
            return hexid
    return None


def _coach_board_to_placement(board_text):
    """Convert coach board to grid positions. Handles both grid format and FRONT/BACK format.

    ``board_text`` arrives from a model response, so a non-string is a
    realistic upstream shape change rather than a hypothetical; it yields ""
    rather than the TypeError that ``re.search`` used to raise.
    """
    if not isinstance(board_text, str):
        return ""
    if not board_text or board_text == "\u2014":
        return ""
    import re as _re
    if _re.search(r"[A-Z][a-z]+\s+[A-Da-d]\d", board_text):
        return board_text
    _skip = {"tank","carry","support","role","unit","unknown","left","right","center",
             "spread","wide","row","col","engage","mid","roles","or","the","and"}
    _ranged = {"ashe","jinx","caitlyn","vayne","aphelios","xayah","ezreal","sivir",
               "kogmaw","missfortune","twitch","draven","samira","smolder","jhin",
               "xerath","lux","syndra","orianna","vel'koz","seraphine","ziggs"}
    _mage = {"lissandra","anivia","swain","brand","cassiopeia","malzahar","ryze",
             "azir","viktor","heimerdinger","vex","karma","ahri","neeko","zilean"}
    parts = _re.split(r"\|", board_text)
    all_names = []
    for raw_part in parts:
        part = _re.sub(r"^(FRONT|BACK|MID)[:\s]*", "", raw_part.strip(), flags=_re.IGNORECASE)
        for w in _re.split(r"\s+", part):
            name = w.strip(" [](),")
            if name and len(name) >= 3 and name[0].isupper() and name.lower() not in _skip:
                all_names.append(name)
    tanks, ranged_u, mages = [], [], []
    for name in all_names:
        nl = name.lower().split()[0]
        if nl in _ranged:  ranged_u.append(name)
        elif nl in _mage:  mages.append(name)
        else:              tanks.append(name)
    # Greedy against one shared occupancy set. The previous form indexed a
    # fixed column list and fell back to an arithmetic column, which handed
    # the same hex to two units as soon as a class outgrew its list - three
    # mages returned "Anivia D4, Swain D4" and six tanks returned both
    # "Delta A7" and "Foxtrot A7". A unit that finds no legal hex is dropped
    # rather than stacked; that needs 29 units, which no TFT board reaches.
    units = []
    taken: set = set()
    for names, preferred in (
        (tanks, _TANK_HEXES),
        (mages, _MAGE_HEXES),
        (ranged_u, _RANGED_HEXES),
    ):
        for name in names:
            hexid = _claim_hex(preferred, taken)
            if hexid is not None:
                units.append(f"{name} {hexid}")
    return ", ".join(units)


class Coach:
    """
    TFT coach facade - seeds and blanks the two TFT data files.

    The runtime poll loop, TftCoachEngine, TftLiveAnalysis, and
    TftStateReader are owned by TftWorker (core/tft_worker.py).
    app/_game_lifecycle.py creates TftWorker and passes it to this facade
    via set_worker() after construction.
    """

    GAME_MODES = ("TFT",)

    def __init__(self, data_file, debug: bool = False):
        self._data_file      = Path(data_file) if not isinstance(data_file, Path) else data_file
        self._debug          = debug
        self._overlay: dict  = {}
        # Written by app/_game_lifecycle.py (frozen) on every drained TFT
        # result. Its only reader was the retired right-click refresh; it is
        # declared here so that writer lands on a known attribute.
        self._last_data: dict = {}
        self._tft_data_file  = self._data_file.parent / "tft_coaching_data.json"
        self._live_data_file = self._data_file.parent / "tft_live_data.json"
        # TftWorker reference - set by app/_game_lifecycle.py via set_worker() after
        # construction. Held, never driven: shutdown() drops it.
        self._worker = None
        self._ensure_data_files()
        self.reset_state()
        logger.info("TFT Coach facade created (runtime loop in TftWorker)")

    # -- Worker wiring ---------------------------------------------------------

    def set_worker(self, worker: "TftWorker") -> None:
        """Wire the TftWorker after app/_game_lifecycle.py creates it."""
        self._worker = worker

    # -- Legacy API (kept for compatibility) -----------------------------------

    def submit_state(self, state: dict) -> None:
        """No-op: TftWorker owns coaching submission."""

    def reset_state(self) -> bool:
        """Reset TFT components and clear data files. True if both files landed.

        Returns a verdict because `safe_write` never raises: it logs its own
        fault and returns False, so an `except` around it can never fire and
        the caller has no other channel. This method used to log "data files
        cleared" unconditionally, which was false whenever the write failed -
        reachable for real, since unlike `_ensure_data_files` this path never
        created the parent directory, and a Defender lock can also exhaust
        safe_write's three retries.

        The worker is deliberately NOT reset here. A branch that did so poked
        `_engine.reset_state()` and three private `_live` fields inside
        silenced excepts, but no production caller could reach it - the only
        callers are `__init__` (before set_worker) and `shutdown` (after it
        drops the worker) - and when reached it reset only part of the live
        analysis (not `_round_before`, the scan flag or the stage gate). The
        worker is built fresh per game, so there is no previous-game state of
        it for the facade to clear.
        """
        # Clear data files (atomic - the dashboard polls these mid-write).
        # mkdir first: this path used to assume the directory existed, which
        # is the failure mode that made the old unconditional success log wrong.
        failed = []
        for path, default in self._default_payloads():
            try:
                path.parent.mkdir(parents=True, exist_ok=True)
            except OSError as exc:
                logger.warning("TFT reset: cannot create %s: %s", path.parent, exc)
                failed.append(path.name)
                continue
            # `is False` rather than `not ok`: only a positive failure report
            # from safe_write counts, so a wrapper that returns None cannot
            # manufacture a false alarm.
            if safe_write(path, default) is False:
                failed.append(path.name)
        if failed:
            logger.warning("TFT state reset INCOMPLETE - not cleared: %s",
                           ", ".join(failed))
            return False
        logger.info("TFT state reset - data files cleared")
        return True

    def shutdown(self) -> bool:
        """
        Reset facade state at game end. True if the data files were blanked.

        Phase 1 Step 5.1: the app package is the sole owner of TftWorker
        lifecycle. This method does NOT call self._worker.shutdown() - that is
        done by app/_game_lifecycle.py on_game_end to avoid dual shutdown paths.

        It used to log "shutdown complete" whatever the reset reported, so a
        failed blank (the lobby then keeps the last game's board) read clean.
        """
        # Clear worker reference without shutting it down - the app package owns that
        self._worker = None
        # Clear data files so lobby shows blank, not last game's data
        ok = self.reset_state()
        if ok:
            logger.info("TFT Coach facade shutdown complete")
        else:
            logger.warning("TFT Coach facade shutdown - data files NOT cleared")
        return ok

    def _default_payloads(self):
        """The blank payload for each data file - ONE definition, two callers.

        `_ensure_data_files` and `reset_state` each carried their own literal
        and the two had drifted: the live-data default was 9 keys here against
        19 in reset_state. The 19-key spelling is the canonical one, corroborated
        by core.feature_policy._TFT_LIVE_DISABLED_PAYLOAD and the live producer
        tft.tft_live_analysis.TftLiveAnalysis._write (its `out` literal holds those 19
        plus last_round_result), so the short copy was the outlier, not the target.
        """
        return [
            (self._tft_data_file, {
                "mode": "tft", "action": "", "board": "", "econ": "",
                "rolldown": "", "items": "", "god_pick": "", "placement": "",
                "upgrade": "", "risk": "",
            }),
            (self._live_data_file, {
                "mode": "tft_live", "stage_round": "", "level": 0, "hp": 0,
                "board_units": [], "bench_units": [], "shop_units": [],
                "traits_active": [], "augments": [], "augment_select": False,
                "comp": "", "build": "", "buy": "", "sell": "", "keep": "",
                "augment_play": "", "loss": "", "unit_placement": "",
                "unit_swap": "",
            }),
        ]

    def _ensure_data_files(self) -> bool:
        """Seed any missing data file. True if every file is present after."""
        ok = True
        for path, default in self._default_payloads():
            try:
                path.parent.mkdir(parents=True, exist_ok=True)
            except OSError as exc:
                logger.warning("Could not create data dir %s: %s", path.parent, exc)
                ok = False
                continue
            if not path.exists() and safe_write(path, default) is False:
                logger.warning("Could not create data file %s", path)
                ok = False
        return ok
