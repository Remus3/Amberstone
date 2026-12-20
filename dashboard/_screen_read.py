"""s240 - on-demand VLM coach (AUTONOMOUS_AUDIT opportunity #3).

Operator clicks "SCREEN READ" once -> RC does ONE Sonnet vision pass
over the latest frame it ALREADY holds in the :8889 relay (pushed by
the s221-safe bettercam DXGI Legion agent during a live game) -> a
single tactical coaching one-liner surfaced on a dedicated dashboard
pill.

Why this is low-risk:
  - NO new screen capture. It reuses modes.shared_vision._capture_screen
    (read the relay buffer RC already has) - so it does NOT spin up a
    capture loop (that was the *continuous* PIL all-screens agent,
    retired s221; this never captures, it only reads the buffer).
  - NO new Sonnet/cost code. ScreenReadVision subclasses the audited
    GameVisionReader - its direct-SDK path (USE_RELAY is False, RM-144) +
    the cost_tracker daily-cap gating in _extract() apply
    verbatim (s173 anti-drift: one Sonnet path, not a second copy).
  - ADR-006 compliant: vision + LiveClient self-coaching only (no Riot
    Web API). The prompt yields strategic judgement, never input
    automation / decision-simulation.

Result lands in data/screen_read.json (atomic) and the state-builder
stamps it onto /api/state.screen_read - a DEDICATED field, independent
of the coach loop's auto `immediate`, so an on-demand read the operator
wants to dwell on is not clobbered by the next ~2s coach tick.
"""
from __future__ import annotations

import logging
import threading
import time

from dashboard._state_builder import current_mode_key
from modes.shared_vision import SONNET_MODEL, GameVisionReader

log = logging.getLogger("rc.web_dashboard")

SCREEN_READ_REL = "data/screen_read.json"

# Max chars surfaced on the pill - defensive against a verbose model;
# the prompt asks for ~22 words but we hard-cap so a runaway response
# can't blow out the panel.
_TEXT_CAP = 280

# ADR-006 / Riot "no decision-simulation": the model gives strategic
# judgement like a coach over the shoulder - NOT key presses, item-buy
# macros, or step-by-step input automation. JSON output is required
# because GameVisionReader._extract() json.loads() the response.
_PROMPT = (
    "You are a League of Legends coach watching the player's own screen "
    "during their live game. Give ONE concise tactical observation and "
    "recommendation for THIS exact moment (max ~22 words). Read the "
    "minimap, HP and mana bars, gold, level, objective timers, and any "
    "visible threats; advise on positioning, recall timing, objective "
    "contests, lane state, vision, or safety - the single highest-value "
    "thing right now. Speak as strategic judgement only, like a coach "
    "talking over the player's shoulder. Do NOT describe key presses, "
    "ability/item input macros, or step-by-step automation. If the "
    "screen is not a live game (loading, shop, lobby, menu), say that "
    "briefly instead. Respond with ONLY compact JSON, no prose, no "
    'code fence: {"note": "<your one-liner>"}'
)

# The rules every prompt but the League one ends with. An open shop is not
# listed: in these modes it is a decision the player is making.
_RULES = (
    "Speak as strategic judgement only, like a coach talking "
    "over the player's shoulder. Do NOT describe key presses, input "
    "macros, or step-by-step automation. If the screen is not a live game "
    "(loading, lobby, menu), say that briefly instead. Respond with ONLY "
    "compact JSON, no prose, no code fence: "
    '{"note": "<your one-liner>"}'
)

# S144-Q-521: TFT needs its own text. _PROMPT tells the model to read the
# minimap and the lane, and calls an open shop "not a live game". Same
# compliance and JSON rules. No set facts: a set rotates, so the model may
# name only what the frame shows (the GROUND TRUTH rule in tft/tft_prompt.py).
_TFT_PROMPT = (
    "You are a Teamfight Tactics (TFT) coach watching the player's own "
    "screen during their live game. Give ONE concise tactical observation "
    "and recommendation for THIS exact moment (max ~22 words). Read the "
    "stage and round, player HP, gold, level, the board, the bench, the "
    "shop, items and active traits; advise on economy, leveling or "
    "rolling, unit upgrades, item use, positioning, or comp direction - "
    "the single highest-value thing right now. Name only units, items, "
    "traits and augments you can read on the screen, never from memory. If "
    "the screen shows another player's board, do not treat it as the "
    "player's own. " + _RULES
)

# S144-Q-522: _PROMPT asks for recall timing, the lane and objectives, which
# ARAM and Arena do not have. ARAM Mayhem shares the "aram" key, and one of
# its augments grants recall (the fountain rule in coaches/aram_coach.py).
_ARAM_PROMPT = (
    "You are a League of Legends ARAM coach watching the player's own "
    "screen during their live game on the Howling Abyss. Give ONE concise "
    "tactical observation and recommendation for THIS exact moment (max ~22 "
    "words). Read the HP and mana bars, gold, level, the minion wave, "
    "towers, health packs, who is alive, and any visible threats; advise on "
    "poke or engage, spacing, health packs, wave and tower pressure, "
    "safety, or what to buy while dead - the single highest-value thing "
    "right now. The player cannot recall to heal or shop unless an augment "
    "on the screen grants it. Name only items and augments you can read on "
    "the screen, never from memory. " + _RULES
)

# Team size and round schedule change between Arena seasons, so the text
# states neither.
_ARENA_PROMPT = (
    "You are a League of Legends Arena coach watching the player's own "
    "screen during their live game: small teams fight in rounds. Give ONE "
    "concise tactical observation and recommendation for THIS exact moment "
    "(max ~22 words). Read the round or shop phase, the HP and mana bars, "
    "team health, gold, level, items, augments, any anvil choice, the ring, "
    "and any visible threats; advise on target choice, engage or kite, "
    "staying with teammates, positioning against the ring, or the shop, "
    "augment or anvil choice on offer - the single highest-value thing "
    "right now. Name only items and augments you can read on the screen, "
    "never from memory. " + _RULES
)

# Dashboard mode key -> prompt. Every other mode plays on a map with lanes
# and recall, or is not known yet: it gets _PROMPT.
_MODE_PROMPTS = {
    "aram": _ARAM_PROMPT,
    "arena": _ARENA_PROMPT,
    "tft": _TFT_PROMPT,
}

# In-flight guard: the operator may double-click; one Sonnet pass at a
# time. The pending marker is written synchronously before the worker
# thread starts so the dashboard shows "reading..." within one poll.
_inflight_lock = threading.Lock()
_inflight = False


# The reader holds no Anthropic key; run_screen_read maps it to no_api_key.
class _NoApiKeyError(RuntimeError):
    pass


# The Sonnet call produced no result; run_screen_read maps it to
# vision_failed.
class _VisionCallError(RuntimeError):
    pass


class ScreenReadVision(GameVisionReader):
    """Reuses the entire audited capture + Sonnet + cost-gate path; the
    only delta is the on-demand tactical prompt (vs the structured OCR
    extraction prompts the mode coaches use)."""

    PROMPT = _PROMPT

    # RM-144: this reader's PROMPT is the whole feature - it asks for
    # {"note": "..."}, which is NOT in the relay's fixed TFT extraction
    # schema. The relay transport carries no prompt, so routing through it
    # returned a valid dict with no "note" and the pill reported empty_note
    # on every click. Go direct so PROMPT actually reaches the model.
    USE_RELAY = False

    # s144 true-audit cycle 548: the base read() returns None both for "no
    # frame" and for "the Sonnet call failed" (_extract swallows the API
    # error, the budget block and a parse failure), so the pill told the
    # operator "is a game running?" for a credit error or a missing key
    # (read_api_key never raises; it returns ""). The overrides below keep
    # None for "no frame" only and raise a typed error for the rest.

    def __init__(self, api_key: str) -> None:
        """Build the base reader and note whether a usable key was given."""
        super().__init__(api_key)
        self._has_key = isinstance(api_key, str) and bool(api_key.strip())

    def read(self, state_summary: str | None = None) -> dict | None:
        """Refuse before any frame fetch or Sonnet call when there is no key.

        Raises:
            _NoApiKeyError: no usable Anthropic key was given.

        """
        if not self._has_key:
            raise _NoApiKeyError
        return super().read(state_summary)

    def _extract(self, img_b64: str) -> dict:
        raw = super()._extract(img_b64)
        if raw is None:
            raise _VisionCallError
        # Valid JSON that is not an object (a list, a bare string) is an
        # answer without a usable note: {} maps it to empty_note.
        return raw if isinstance(raw, dict) else {}


def _prompt_for(mode_key: str) -> str:
    """Return the prompt for a dashboard mode key; League when it has none."""
    # A damaged health.json can hold a mode that is no string (unhashable).
    if not isinstance(mode_key, str):
        return _PROMPT
    return _MODE_PROMPTS.get(mode_key, _PROMPT)


def _live_mode_key() -> str:
    """Return the live mode key, or "" when the lookup fails."""
    try:
        return current_mode_key()
    except (AttributeError, KeyError, OSError, TypeError, ValueError) as exc:
        log.warning("screen_read: mode lookup failed: %s", exc)
        return ""


def _build_reader() -> GameVisionReader:
    """Construct the reader with the operator's Anthropic key (same key
    file the mode coaches use). Factored out as a seam so tests can
    inject a stub without an Anthropic client or a live relay."""
    from coaches._base_coach import read_api_key
    return ScreenReadVision(read_api_key())


def _result(status: str, *, text: str = "", error=None,
            requested_ts: float = 0.0) -> dict:
    return {
        "status": status,            # "ok" | "pending" | "error"
        "text": text,
        "error": error,              # None | short code
        "ts": time.time(),           # when this doc was produced
        "requested_ts": requested_ts,
        "model": SONNET_MODEL,
    }


def _clean_note(value: object) -> str:
    """Return the note as one capped line, or "" when it is not a string."""
    if not isinstance(value, str):
        # A dict / list / number / bool note used to be str()-ed onto the
        # pill as a Python repr ("{'a': 1}", "True"); it is no note at all.
        return ""
    line = " ".join(value.split())
    # After the split / join the only whitespace left is " ", which is
    # printable; isprintable() drops control (NUL, ESC), format (the U+202E
    # bidi override, which can visually reorder the line; zero-width space),
    # surrogate, private-use and unassigned code points.
    line = "".join(ch for ch in line if ch.isprintable())
    line = " ".join(line.split())
    return line[:_TEXT_CAP].rstrip()


def run_screen_read(requested_ts: float = 0.0, mode_key: str = "") -> dict:
    """Capture from the relay, ask Sonnet, return a normalized result dict.

    ``mode_key`` is the dashboard mode key; it picks the prompt.

    Never raises - every failure mode maps to a terse error code the pill
    renders. Reader outcomes:
      None                       -> no_fresh_frame (no frame / stale relay)
      {} / no str "note"         -> empty_note
      {"note": "..."}            -> ok (one line, capped)
      no key (_NoApiKeyError)    -> no_api_key (also: the build raised)
      any other exception        -> vision_failed (API error, budget
                                    block, unparseable reply)
    """
    try:
        reader = _build_reader()
    except Exception as exc:  # noqa: BLE001
        log.warning("screen_read: reader build failed: %s", exc)
        return _result("error", error="no_api_key", requested_ts=requested_ts)
    reader.PROMPT = _prompt_for(mode_key)
    try:
        raw = reader.read()
    except _NoApiKeyError:
        log.warning("screen_read: no Anthropic key configured")
        return _result("error", error="no_api_key", requested_ts=requested_ts)
    except Exception as exc:  # noqa: BLE001
        log.warning("screen_read: vision read failed: %s", exc)
        return _result("error", error="vision_failed", requested_ts=requested_ts)
    if raw is None:
        # ScreenReadVision returns None ONLY when _capture_screen found no
        # usable frame (empty relay, >30s stale, relay down); a failed
        # Sonnet call raises _VisionCallError above. NB: must be `is None`,
        # not falsy - an empty dict is a DIFFERENT failure (got a response,
        # no usable note) that maps to empty_note below.
        return _result("error", error="no_fresh_frame",
                       requested_ts=requested_ts)
    note = _clean_note(raw.get("note")) if isinstance(raw, dict) else ""
    if not note:
        return _result("error", error="empty_note", requested_ts=requested_ts)
    return _result("ok", text=note, requested_ts=requested_ts)


def _write(doc: dict) -> None:
    from dashboard._writers import atomic_write_json
    atomic_write_json(SCREEN_READ_REL, doc)


def _worker(requested_ts: float) -> None:
    global _inflight
    try:
        doc = run_screen_read(requested_ts=requested_ts,
                              mode_key=_live_mode_key())
        doc["requested_ts"] = requested_ts
        _write(doc)
    except Exception as exc:  # belt + braces - worker must never die silently  # noqa: BLE001
        log.warning("screen_read worker: %s", exc)
        try:
            _write(_result("error", error="worker_failed",
                            requested_ts=requested_ts))
        except Exception:  # noqa: BLE001
            pass
    finally:
        with _inflight_lock:
            _inflight = False


def trigger_screen_read() -> bool:
    """Operator-initiated. Writes the pending marker synchronously (so
    the pill flips to "reading..." on the next ~500ms poll) then runs
    the Sonnet pass on a daemon thread so the HTTP handler doesn't block
    the ~2-3s round trip. Returns False (no-op) if one is already
    running."""
    global _inflight
    with _inflight_lock:
        if _inflight:
            return False
        _inflight = True
    ts = time.time()
    try:
        _write(_result("pending", requested_ts=ts))
        threading.Thread(
            target=_worker, args=(ts,), daemon=True,
            name="rc-screen-read",
        ).start()
    except Exception:
        # Cycle-8 audit (slice B): if the pending write (os.replace
        # WinError 5 flake) or the thread spawn raises, the worker that
        # resets _inflight never runs - without this reset the flag
        # wedged True forever and every later trigger silently no-opped
        # until restart. Re-raise so the route 500s + logs.
        with _inflight_lock:
            _inflight = False
        raise
    return True


def _reset_inflight_for_test() -> None:
    """Test seam - clears the module-global in-flight flag so suites
    don't bleed state (mirrors the chip's _resetArchetypeNudgeSig)."""
    global _inflight
    with _inflight_lock:
        _inflight = False
