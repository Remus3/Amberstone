"""core/live_game_gate.py - the single "is a game actually running" predicate.

B4 (RM-189). Riot's third-party rules ban "notifications that dictate player
action based on the current game state", so several unrelated layers now need
to ask the same question: the served-envelope suppression in
``dashboard/_state_builder.py``, the voice output in ``coaches/voice_coach.py``,
and anything added later. The predicate lives here rather than in any one of
them because a second private copy is exactly how a fix stops reaching its
consumers - ``dashboard._state_builder`` re-exports this function rather than
defining its own.

Design + measurements: ``docs/OVERLAY_B4_DESIGN.md``.
"""

from __future__ import annotations

import json
import logging
import threading
import time
from pathlib import Path

log = logging.getLogger("rc.live_game_gate")

_APP_DIR = Path(__file__).parent.parent  # the project root, one level above core/
HEALTH_PATH: Path = _APP_DIR / "ops" / "runtime" / "health.json"

# Any of these on health means a game is actually running. brawl_mode is included even
# though resolve_mode_key does not test it: the brawl coach is live-reachable (URF / ARURF /
# ONEFORALL / GAMEMODEX / NEXUSBLITZ route to MODE_BRAWL in core/game_snapshot.py) and calls Haiku.
LIVE_GAME_FLAGS = ("has_game", "aram_mode", "arena_mode", "tft_mode",
                   "brawl_mode")

# A seam so tests can make the retry instant without faking ``time`` itself.
_sleep = time.sleep

# S144-T-1259: back-off before each re-read of health.json after a
# PermissionError. On Windows a reader that opens the file while the health
# writer os.replace()s it gets WinError 5 (measured; ops/rc_supervisor.py and
# dashboard/_context.read_json_checked record the same window). Two retries,
# 40 ms worst case, then the read counts as failed. Only PermissionError is
# retried: a missing file is the normal "RC not running" state and must not
# cost every caller a sleep.
_RETRY_SLEEPS_S = (0.01, 0.03)

# S144-T-1260: the failure kind (exception class name) last logged at
# WARNING, or None after a good read. One WARNING per change of kind, DEBUG
# for the repeats, so a voice path that asks per utterance cannot flood the
# log while a broken gate is still visible in it.
_last_failure: str | None = None
_failure_lock = threading.Lock()


def is_live_game(health: dict | None, preflip_active: bool = False) -> bool:
    """True when a game is actually running (not champ select, not idle).

    ``preflip_active`` is load-bearing for the SERVED envelope:
    ``dashboard._state_builder.apply_preflip_mirror`` stamps a per-mode flag
    onto its copy of ``health`` during LCU champ select, so the flags alone
    cannot distinguish "in an ARAM" from "sitting in an ARAM lobby". Champ
    select is PRE-game, where coaching stays allowed.

    Callers reading ``ops/runtime/health.json`` off disk do NOT need to pass
    it: the mirror is applied to the served copy only, so the file always
    carries the raw flags. See ``live_game_now``.
    """
    if preflip_active or not isinstance(health, dict):
        return False
    return any(bool(health.get(f)) for f in LIVE_GAME_FLAGS)


def _read_bytes(path: Path) -> bytes:
    """``path.read_bytes()``, re-tried on PermissionError (S144-T-1259)."""
    for delay in _RETRY_SLEEPS_S:
        try:
            return path.read_bytes()
        except PermissionError:
            _sleep(delay)
    return path.read_bytes()


def _read_health() -> object:
    """Parse ops/runtime/health.json and return whatever JSON it holds.

    RAISES when the file cannot be read or parsed (OSError, ValueError -
    which covers UnicodeDecodeError and JSONDecodeError - or RecursionError
    for JSON nested past the stack); ``live_game_now`` owns the fail-safe.
    A non-dict document is returned as is and ``is_live_game`` answers False
    for it.

    S144-T-1258: decoded as utf-8-sig, the same policy as the served
    envelope's reader (dashboard._context.read_json, RM-1962). With plain
    utf-8 a BOM-prefixed file raised here, so live_game_now answered "no
    game" (voice spoke, the TFT engine advised) while the envelope read the
    same file as live and suppressed - the two readers this module exists to
    keep in step.
    """
    return json.loads(_read_bytes(HEALTH_PATH).decode("utf-8-sig"))


def live_game_now() -> bool:
    """True when health.json says a game is running right now.

    For callers that have no ``/api/state`` envelope in hand (the voice path,
    background workers). FAIL-SAFE by design: an unreadable or missing
    health.json answers False, because "I cannot tell" is not evidence of a
    game, and failing closed would permanently silence the legitimate pre-game
    and post-game surfaces the first time the file went away. The compliance
    guarantee rests on the producer-side suppression, which reads the health
    dict it already holds.

    Failing open is a real loss of the gate for these callers, so a failed
    read is logged at WARNING once per failure kind (S144-T-1260; it was
    DEBUG only, which RC's file log drops) and at DEBUG while it repeats.
    The catch stays broad on purpose: ``speak()`` and the TFT route call
    this unguarded and the contract is that it never raises.
    """
    global _last_failure
    try:
        live = is_live_game(_read_health())
    except Exception as exc:
        kind = type(exc).__name__
        with _failure_lock:
            first = kind != _last_failure
            _last_failure = kind
        if first:
            log.warning("live_game_now: health.json unreadable (%s); answering"
                        " no game, so callers without an envelope are not"
                        " gated until it reads again", kind, exc_info=True)
        else:
            log.debug("live_game_now: health read failed (%s)", kind,
                      exc_info=True)
        return False
    with _failure_lock:
        _last_failure = None
    return live
