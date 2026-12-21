"""View-router state machine - Python mirror of `web/js/main.js:_viewAutoDerive`.

**TEST MIRROR - NOT IMPORTED AT RUNTIME.** The JS function in `main.js`
remains the canonical runtime implementation. This module exists so the
pure state-transition logic can be exercised under pytest without
spinning up a headless browser. If you change one, change both - both
should agree on the same transition table.

The state machine has two layers:

1. **Sticky guard** (`gameStarted`): tracks the highest game-state observed
   this session. ChampSelect -> champ-select -> in-progress -> None. Rides
   through transient LCU phase=null/Lobby blips during the CS->game flip.
   Cleared on stable post-game phases.
2. **View derivation**: maps (phase, mode, gameStarted, feature flags) to
   exactly one of five view ids, per the precedence rules in
   `_viewAutoDerive`: `active-match`, `champ-select`, `home`, `last-match`,
   `lobby`. That is the auto-derive RANGE, and it is NOT the dashboard's
   navigable registry. The canonical list of every reachable view is
   `VIEW_IDS` in `web/js/lib/state.js`, which is deliberately larger
   because it also carries manual-only views this machine never selects
   (`historical-pgr` is reached solely by a History/Session row click).

RM-341 (2026-09-04): this module deliberately carries NO view-id registry
of its own. It used to define a 10-entry `VIEW_IDS` tuple that nothing in
the repo read - not this module, not either of its two test files, not the
runtime - and which had quietly rotted into a stale copy of an older JS
list. Its only observed effect was to invite a drift report against a
registry it was never the peer of. What replaced it is
`tests/test_view_router_registry_rm341.py`, which extracts the five ids
from `derive_view` itself and asserts each one exists in the JS registry.
Do not re-add a Python-side list; extend that assertion instead.

s209 changes:
- Dropped the `loading` view tier entirely. GameStart now routes directly
  to `active-match` (games load too fast for a dedicated loading screen
  to be useful; active-match renders its own waiting state).
- Dropped the `game-start` sticky tier. GameStart sets sticky directly
  to `in-progress`; CS->null inference advances to `in-progress` as well,
  so the CS-end -> InProgress gap renders active-match.

JS value semantics (S144-T-685): ``phase`` and ``mode`` are read in the JS
straight off a polled ``/api/state`` body, so they can be any JSON value, not
just a string or null. The JS compares them with ``===`` / ``Array.includes``
(never raises, never matches a non-string) and tests them with ``!`` (JS
truthiness: ``[]`` and ``{}`` are TRUTHY, ``0`` / ``false`` / ``""`` / null
are falsy). The mirror used Python ``in frozenset`` (raises ``TypeError`` on
a list or dict) and Python truthiness (``[]`` falsy), so on 976 of 5184
malformed ticks it raised or derived a different view than the runtime.
``_is_one_of`` and ``_js_falsy`` below carry the JS semantics; parity is now
EXECUTED, not asserted - ``tests/test_view_router_js_parity.py`` runs the
real main.js functions under node over an exhaustive per-tick grid.

RM-2238: ``tft_view_phase`` mirrors ``web/js/lib/tft_view_phase.js``, which
corrects the phase this machine is GIVEN during a TFT match the League client
does not name. The transition table itself is unchanged.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Optional

IN_GAME_MODES = frozenset({"sr", "aram", "arena", "brawl", "tft"})


def _is_one_of(value: Any, names: frozenset[str] | tuple[str, ...]) -> bool:
    """JS ``value === "a" || value === "b"`` / ``[...].includes(value)``.

    Only a string can equal one of the string literals, and the check never
    raises: a list or dict ``phase`` is simply no match, as in the JS (a bare
    ``in frozenset`` raises ``TypeError: unhashable type`` on it).
    """
    return isinstance(value, str) and value in names


def _js_falsy(value: Any) -> bool:
    """JS ``!value`` for a JSON-decoded value.

    Falsy in JS: null, false, ``""``, ``0`` and NaN. Everything else is
    truthy - including ``[]`` and ``{}``, which Python's ``not`` calls falsy.
    ``True`` is an ``int`` in Python but is checked first, so it stays truthy.
    """
    if value is None or value is False:
        return True
    if value is True:
        return False
    if isinstance(value, str):
        return value == ""
    if isinstance(value, (int, float)):
        return value == 0 or (isinstance(value, float) and math.isnan(value))
    return False

# Stable post-game phases - once observed after in-progress, clear sticky.
_POSTGAME_PHASES = frozenset({
    "EndOfGame", "PreEndOfGame", "WaitingForStats", "TerminatedInError", "Lobby",
})

# Phases that signal a dodge when prior sticky was champ-select.
_DODGE_PHASES = frozenset({"Lobby", "Matchmaking", "ReadyCheck", "None"})

# Phases that trigger sticky-clear evaluation (the "else if" arm in JS).
_STICKY_CLEAR_PHASES = frozenset({
    "EndOfGame", "PreEndOfGame", "WaitingForStats", "TerminatedInError",
    "Lobby", "Matchmaking", "ReadyCheck", "None",
})

_LOBBY_PHASES = frozenset({"Lobby", "Matchmaking", "ReadyCheck"})


@dataclass
class DeriveResult:
    """Output of `derive_view`: the resolved view ID + the updated sticky guard."""

    view: str
    game_started: Optional[str]


def update_game_started(
    phase: Optional[str],
    prior: Optional[str],
    *,
    live: bool = True,
    mode: Optional[str] = None,
) -> Optional[str]:
    """Advance the sticky `gameStarted` flag per the JS transition table.

    s209: GameStart now maps to "in-progress" (was "game-start" pre-s209
    when the loading view existed). CS->null inference also advances to
    "in-progress" rather than the dropped "game-start" tier.

    ``live`` gates ONLY the CS->null inference (see below). ``lcu.phase`` is a
    polled, relay-forwarded value that reads null/empty on any agent request
    fail, stale relay push, or empty frontend poll. During champ select those
    blips are frequent; pre-gate, a single one promoted the sticky to
    in-progress and flipped the view to the in-game page (active-match) and
    could stick there until a stable post-game phase. Defaults True so direct
    callers / the s209 inference are unchanged; the runtime passes the real
    value. The genuine CS->game flip is still caught by the ungated
    GameStart/InProgress phase arms, so gating the null-only inference on
    ``live`` loses no real promotion.

    ``mode`` arms the sticky off the item-281 null-phase in-game promotion
    (the ``not phase and mode in IN_GAME_MODES and live`` path in
    ``derive_view``). Pre-fix that path rendered the in-game view without
    recording that a game was running, so a page session that never saw an
    explicit ChampSelect/GameStart/InProgress phase reached game-end with the
    sticky still ``None`` and the auto-show-PGR arm was skipped. That is not a
    rare blip: ``tools/lcu_agent.py`` ``capture_state`` finishes 8-11s behind
    in-game (LCU calls run slow under League CPU pressure) while
    ``dashboard/_liveclient.lcu_summary`` drops any snapshot older than 5s and
    returns ``{}``, so ``/api/state.lcu`` carries no ``phase`` for much of a
    live game. Keyword-only with a ``None`` default, so callers that do not
    pass it keep the pre-fix transition table exactly.
    """
    if phase == "ChampSelect":
        return "champ-select"
    if phase == "GameStart":
        return "in-progress"
    if phase == "InProgress":
        return "in-progress"

    if _is_one_of(phase, _STICKY_CLEAR_PHASES):
        # In-progress -> stable post-game: clear sticky.
        if prior == "in-progress" and _is_one_of(phase, _POSTGAME_PHASES):
            return None
        # ChampSelect dodge: user backed out, clear sticky.
        if prior == "champ-select" and _is_one_of(phase, _DODGE_PHASES):
            return None
        return prior

    # s209 sticky-guard inference: ChampSelect ended but phase not stable -
    # must be the gap between CS ending and InProgress firing. Advance to
    # "in-progress" so the gap renders active-match. Gated on ``live`` so a
    # transient null-phase blip DURING champ select (no game running) does
    # not misfire into the in-game view.
    if prior == "champ-select" and _js_falsy(phase) and live:
        return "in-progress"

    # Null-phase in-game promotion (item 281) arms the sticky. Same gate the
    # view derivation already trusts to render active-match: a real live game
    # (liveclient non-empty) in a real in-game mode.
    if _js_falsy(phase) and live and _is_one_of(mode, IN_GAME_MODES):
        return "in-progress"

    return prior


def derive_view(
    phase: Optional[str],
    mode: Optional[str],
    prior_game_started: Optional[str],
    *,
    active_match_enabled: bool = True,
    live: bool = True,
) -> DeriveResult:
    """Pure mirror of `_viewAutoDerive(lcu, mode)` from main.js.

    Returns the resolved view ID and the updated sticky-guard value.
    Caller is responsible for persisting the new `game_started` for the
    next tick (the JS version mutates `_VIEW.gameStarted` in place).

    ``live`` (item 281): is a real game running? Cross-mode signal =
    liveclient non-empty. Defaults True so existing callers and the s209
    null-after-CS loading inference are unchanged; the runtime passes the
    real value. Guards the two paths that would otherwise promote an
    in-game view off a STALE mode flag with no game: the null-phase +
    in-game-mode promotion, and the in-game-mode catch-all fallthrough.
    An explicit GameStart/InProgress phase is itself a live signal, so
    those are NOT gated on ``live`` (the game may be loading before
    LiveClient :2999 answers).
    """
    game_started = update_game_started(
        phase, prior_game_started, live=live, mode=mode,
    )

    # s209: GameStart routes to active-match (was "loading" pre-s209).
    if phase == "GameStart" and active_match_enabled:
        return DeriveResult("active-match", game_started)
    if active_match_enabled and phase == "InProgress":
        return DeriveResult("active-match", game_started)
    # item 281: only infer active-match from a null phase + in-game mode
    # when a game is actually live. Without this, a stale aram/sr mode flag
    # during an idle lobby (LCU phase blipped to null) promoted a phantom
    # active-match rendering an old coach payload as a live match.
    if (active_match_enabled and _js_falsy(phase)
            and _is_one_of(mode, IN_GAME_MODES) and live):
        return DeriveResult("active-match", game_started)
    if phase == "ChampSelect":
        return DeriveResult("champ-select", game_started)
    if phase == "GameStart":
        # active_match_enabled=False fallback.
        return DeriveResult("last-match", game_started)
    if phase == "InProgress":
        # active_match_enabled=False fallback.
        return DeriveResult("last-match", game_started)

    # Sticky-guard fallbacks during transient null/Lobby blips. The sticky
    # is only set via an observed ChampSelect/GameStart/InProgress this
    # session, so it legitimately carries a real game through a null blip
    # (liveclient may briefly lag) - not gated on ``live``.
    if game_started == "in-progress":
        return DeriveResult(
            "active-match" if active_match_enabled else "last-match",
            game_started,
        )
    if game_started == "champ-select":
        return DeriveResult("champ-select", game_started)

    if _is_one_of(phase, _LOBBY_PHASES):
        return DeriveResult("lobby", game_started)
    # item 281: when no game is live, an in-game mode flag (left stale from
    # a prior game) must fall back to home, not the in-game last-match grid.
    # JS ``!mode`` is every falsy value (0 and false too), not just null/"".
    if (_js_falsy(mode) or _is_one_of(mode, ("client", "lobby"))
            or not live):
        return DeriveResult("home", game_started)
    return DeriveResult("last-match", game_started)


def is_postgame_pgr_edge(
    phase: Optional[str],
    prior_game_started: Optional[str],
) -> bool:
    """Report whether this tick is the game-end edge that auto-shows the Post Game Review.

    Mirror of the inner guard inside `_viewAutoDerive` (web/js/main.js) that
    clears the sticky and pins the last-match view via
    ``_viewSaveManual("last-match")`` + ``fetchAndRenderLastMatch()``. The
    original auto-PGR change left this side-effect out of the mirror on the
    grounds that "navigation is a side-effect, not a derived view" - which is
    why it shipped without a regression test. Modelled here so the arm is
    testable headless.

    True exactly once per game: the edge clears ``game_started``, so the very
    next tick with the same phase is no longer an edge.

    ``Matchmaking`` / ``ReadyCheck`` / the literal ``"None"`` are deliberately
    NOT edges even though they sit in the sticky-clear arm - a mid-game blip
    to one of those must not flush the in-game view (s209).
    """
    return (prior_game_started == "in-progress"
            and _is_one_of(phase, _POSTGAME_PHASES))


# Mirrors of the same two names in web/js/lib/tft_view_phase.js.
TFT_POST_SETTLE_MS = 15000
TFT_REAL_MATCH_MS = 120000


@dataclass
class TftViewMemo:
    """What the page remembers of the TFT match it is showing."""

    match: bool = False
    real: bool = False
    since_ms: float | None = None
    post_at_ms: float | None = None
    aborted: bool = False

    def seen(self, latest: dict, now_ms: float) -> None:
        """Note one tick of a running match; ``real`` once it was played."""
        lc = latest.get("liveclient")
        round_seen = isinstance(lc, dict) and isinstance(lc.get("as_of"), dict)
        if not self.match or self.since_ms is None:
            self.since_ms = now_ms
        self.match = True
        self.post_at_ms = None
        if round_seen or now_ms - self.since_ms >= TFT_REAL_MATCH_MS:
            self.real = True

    def forget(self) -> None:
        """Drop the match: it is over, or another game is on."""
        self.match = self.real = False
        self.since_ms = self.post_at_ms = None


def _tft_context_phase(latest: dict) -> object:
    ctx = latest.get("tft_context")
    return ctx.get("phase") if isinstance(ctx, dict) else None


def tft_match_unnamed(memo: TftViewMemo, phase: object, latest: dict, mode: object) -> bool:
    """Mirror of ``tftMatchUnnamed``: a TFT match runs and the phase hides it."""
    if mode != "tft" or _tft_context_phase(latest) != "match":
        return False
    live = bool(latest.get("liveclient"))
    if phase == "Reconnect":
        return live
    return (_js_falsy(phase) or phase == "None") and (memo.match or live)


def tft_view_phase(
    memo: TftViewMemo,
    phase: object,
    latest: dict,
    mode: object,
    now_ms: float,
) -> object:
    """Mirror of ``tftViewLcu`` (RM-2238): the phase to hand ``derive_view``.

    Only a row whose page mode is ``tft`` (or ``client``, for the end of a match
    the page saw) is ever corrected: to ``InProgress`` while the served
    ``tft_context`` says a TFT match runs, and to ``EndOfGame`` on the one call
    that ends a match that was played. When ``memo.aborted`` is set the caller
    drops its in-game sticky. ``latest`` carries ``tft_context`` and
    ``liveclient`` of one state row. Mutates ``memo``, as the JS does.
    """
    memo.aborted = False
    if not _is_one_of(mode, ("tft", "client")):
        memo.forget()
        return phase
    ctx_phase = _tft_context_phase(latest)
    if tft_match_unnamed(memo, phase, latest, mode):
        memo.seen(latest, now_ms)
        return "InProgress"
    if not (_js_falsy(phase) or phase == "None"):
        if mode == "tft" and ctx_phase == "match":
            memo.seen(latest, now_ms)
        else:
            memo.forget()
        return phase
    if ctx_phase != "post" or not memo.match:
        memo.post_at_ms = None
        return phase
    if latest["tft_context"].get("source") == "last_match":
        if memo.post_at_ms is None:
            memo.post_at_ms = now_ms
        if now_ms - memo.post_at_ms < TFT_POST_SETTLE_MS:
            return phase
    played = memo.real
    memo.forget()
    memo.aborted = not played
    return "EndOfGame" if played else phase


def is_urgent(target_view: str) -> bool:
    """Mirror of `_viewIsUrgent` - auto-promotes past manual selection.

    s209: dropped "loading"; replaced with "active-match".
    """
    return target_view in ("lobby", "champ-select", "active-match", "last-match")
