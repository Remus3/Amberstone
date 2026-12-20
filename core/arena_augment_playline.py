# arch: deterministic Arena augment play-line | section=core | frozen=no
"""Deterministic "play your current augment this way" line for Arena.

PURPOSE
    The ``Augment advice:`` output-format line of ``_SYSTEM_PROMPT``
    in ``coaches/arena_coach.py`` asks the live Haiku call for two things
    under one field:

        Augment advice: <if augment select: take X - why.
                         Else: play your current augment this way>

    The SELECT half already has a deterministic owner
    (``core.augment_recommender``). The PLAY half had none, which is why
    ``core/arena_deterministic_coach.py`` hardcoded ``augment_advice`` to ""
    as a documented v1 degrade. That degrade is now closed: the augments the
    player actually owns arrive on every tick as apiNames in
    ``state["augments"]`` (set from ``_picked_augments`` in ``coaches/arena_coach.py``,
    persisted apiName-mapped as ``augments_picked``), and Riot's own effect
    text for all 225 of
    them ships on disk in ``data/daemon_slayer/<patch>/arena_augments.json``.

    Naming an owned augment and restating its real effect is a lookup, not a
    guess - which is the bar this module has to clear, because a precompute
    that is WRONG is worse than a Haiku call.

CORRECT-BY-CONSTRUCTION, NEVER INVENTED
    Riot's ``desc`` is a template: the shipped string carries tokens a live
    client resolves. Most numerous is ``@Placeholder@``, whose real value
    lives in a per-rarity ``dataValues`` array; guessing which rarity tier is
    live would manufacture wrong numbers, so this module resolves nothing. It
    drops any SENTENCE still holding a token and keeps the rest. 109 augments
    retain real effect text; the remaining 116 degrade to a name-only line.

    The guard is stated as a SHAPE, not as a list of known tokens. An earlier
    revision rejected only ``@`` and shipped 17 augments carrying
    ``{{ Item_Keyword_OnHit }}`` and ``%i:StatAnvil%`` straight to the player,
    because a literal list only ever covers the families someone remembered.
    So the rule is inverted: a sentence must consist ONLY of characters that
    occur in real prose. A delimited token cannot exist without its delimiter,
    so banning non-prose characters bans the whole family - ``{{ }}``, ``@ @``,
    ``< >``, ``[[ ]]``, ``${ }`` and any shape a future patch invents.

    ``%`` is the one delimiter that reuses a prose character, so position
    decides: a percent SIGN follows its digits ("40%"), a template delimiter
    does not. That discriminator needs no icon-name vocabulary.

    Rows can also ship a sentinel instead of content - ``NullAugment`` has the
    literal ``desc`` "Null". Restating a sentinel is noise, so an effect must
    carry at least two real words to be served; below that the row degrades to
    the name-only line. The live set has a clean margin here (one row at one
    word, none at two, the rest at three or more).

NO LLM, NO NETWORK, NO SERVED-OUTPUT CHANGE
    Pure disk read plus string work. The live Arena Haiku call is untouched;
    wiring this into the deterministic block only fills a column that was
    previously always empty, for the operator to shadow-compare before any
    flip is considered.

HARDENING (s144 true-audit cycle 350, S144-T-1059..1063)
    ``play_line`` runs on every live Arena coaching tick, so its "NEVER
    raises" is a contract: an unrepresentable ``max_augments`` (Infinity)
    falls back to the default cap, and any other failure returns "" with one
    throttled WARNING naming the exception CLASS only. At most
    ``_MAX_INSPECT`` entries are read, so an endless iterable cannot hang the
    tick. One augment named twice (apiName and display name) is served once.
    The display name is cleaned like the effect (a ``|`` cannot split the
    line, no markup, a non-str name is no name). The loader reads a BOM-
    prefixed patch pointer, refuses a path-segment patch token (the same
    ``_PATCH_FORBIDDEN`` rule as the other DS readers in core/), survives a
    RecursionError, and treats a table without an ``augments`` list as a
    failed load (warned, not cached) rather than a silent empty success.

PATCH FLIPS (S144-Q-236)
    The augment table records the DS patch it was built from and is rebuilt
    when current.txt names another patch (core/ds_snapshot_cache.py), so a DS
    extract is seen without an RC restart; the name index records the rows it
    was derived from and is re-derived when they change. An unreadable, blank
    or refused pointer, a failed load of the new patch's table, or the gate's
    backoff keeps serving the table already loaded (warned once per failure
    streak). A table or index assigned from outside (the test seam) is served
    as set.
"""
from __future__ import annotations

import itertools
import json
import logging
import re
import threading
import time
from pathlib import Path

from core.ds_snapshot_cache import Built, still_current
from core.failed_load_gate import FailedLoadGate

_DS_DIR = Path(__file__).resolve().parent.parent / "data" / "daemon_slayer"
_AUGMENT_FILE = "arena_augments.json"

SEPARATOR = " | "

_MAX_AUGMENTS = 3
_MAX_EFFECT_LEN = 180
# Upper bound on input entries read per call. An Arena player owns a handful
# of augments; the bound only exists so an endless or huge iterable cannot
# hang the coaching tick (S144-T-1060).
_MAX_INSPECT = 32

# A patch token is ONE directory name under data/daemon_slayer/. Same rule as
# the sibling DS readers (core/aram_balance_context.py et al.): a separator,
# a drive colon or a parent step would leave the data dir (S144-T-1063).
_PATCH_FORBIDDEN = ("/", "\\", ":", "..")

# Throttle for the never-raises fallback WARNING: at most one per window, so a
# per-tick failure cannot flood logs/ (S144-T-1059).
_WARN_EVERY_S = 300.0
_last_warn_at: float | None = None

_TAG_RE = re.compile(r"<[^>]*>")
_SPACE_BEFORE_PUNCT_RE = re.compile(r"\s+([.,;:!?])")
_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?])\s+")

# Any character that does not occur in real prose. See the module docstring:
# this is the whole placeholder guard, expressed as a shape so that a token
# family nobody has seen yet is still caught.
_NON_PROSE_RE = re.compile(r"[^0-9A-Za-z\s.,;:!?'\"()/%+-]")
# A '%' that is not closing a number is a template delimiter, not a percent
# sign - the one token family that reuses a prose character.
_TEMPLATE_PERCENT_RE = re.compile(r"(?<![0-9])%")
# "Real word" for the content-free sentinel check - two or more letters, so a
# stray initial or unit does not read as content.
_REAL_WORD_RE = re.compile(r"[A-Za-z]{2,}")
_MIN_REAL_WORDS = 2

_ROWS_CACHE: list[dict] | None = None
_INDEX_CACHE: dict[str, dict] | None = None
# S144-Q-236: (patch, rows) _ROWS_CACHE was built from and (rows, index)
# _INDEX_CACHE was derived from. Each is set with its global under _CACHE_LOCK,
# so a patch flip rebuilds the table and a new table re-derives the index.
_ROWS_BUILT: Built = None
_INDEX_BUILT: tuple[list, dict] | None = None
_CACHE_LOCK = threading.Lock()
# RM-443: a failed load (unreadable patch pointer or augment table) is NOT
# cached - retried after the gate's backoff, warned once per failure streak
# (core/failed_load_gate.py).
_ROWS_GATE = FailedLoadGate()
_log = logging.getLogger(__name__)


def reset_cache() -> None:
    """Drop the table, index and build records (a patch flip needs none)."""
    global _ROWS_CACHE, _INDEX_CACHE, _ROWS_BUILT, _INDEX_BUILT, _last_warn_at
    with _CACHE_LOCK:
        _ROWS_CACHE = None
        _INDEX_CACHE = None
        _ROWS_BUILT = None
        _INDEX_BUILT = None
        _last_warn_at = None
        _ROWS_GATE.reset()


def _warn_fallback(exc: BaseException) -> None:
    """Throttled WARNING for the never-raises fallback of ``play_line``.

    Names the exception CLASS only - never its message, which can quote
    caller payload - and never raises (a broken log sink is swallowed).
    """
    global _last_warn_at
    try:
        now = time.monotonic()
        if _last_warn_at is not None and now - _last_warn_at < _WARN_EVERY_S:
            return
        _last_warn_at = now
        _log.warning(
            "arena_augment_playline: play_line fell back to empty (%s)",
            type(exc).__name__,
        )
    except Exception:  # noqa: BLE001, S110 - a log failure must not raise
        pass


def _resolve_patch() -> str | None:
    """The active DS patch token, or None when unreadable, blank or refused."""
    try:
        # utf-8-sig: a PowerShell 5.1 ``-Encoding UTF8`` write leaves a BOM,
        # which a plain utf-8 read keeps as part of the token (S144-T-1063).
        patch = (_DS_DIR / "current.txt").read_text(encoding="utf-8-sig").strip()
    # RM-291A: UnicodeDecodeError is a ValueError, not an OSError.
    except (OSError, UnicodeDecodeError):
        return None
    if not patch or any(bad in patch for bad in _PATCH_FORBIDDEN):
        return None
    return patch


def _load_rows(patch: str | None) -> list[dict] | None:
    """``patch``'s augment rows, or None after recording a failed load."""
    if not patch:
        if _ROWS_GATE.record_failure():
            _log.warning(
                "arena_augment_playline: DS patch pointer unreadable, blank "
                "or not a single directory name")
        return None
    try:
        raw = (_DS_DIR / patch / _AUGMENT_FILE).read_text(encoding="utf-8-sig")
        doc = json.loads(raw)
    # RecursionError: a deeply nested document exhausts the C scanner's
    # recursion limit instead of raising a ValueError (S144-T-1063).
    except (OSError, ValueError, RecursionError) as exc:
        if _ROWS_GATE.record_failure():
            _log.warning("arena_augment_playline: augment table load failed: %s", exc)
        return None
    loaded = doc.get("augments") if isinstance(doc, dict) else None
    if not isinstance(loaded, list):
        # A table with no augments list is a failed load, not a valid empty
        # one: warned and retried after the gate's backoff, never memoised.
        if _ROWS_GATE.record_failure():
            _log.warning(
                "arena_augment_playline: augment table has no augments list")
        return None
    return [r for r in loaded if isinstance(r, dict)]


def _rows() -> list[dict]:
    """The active patch's augment rows; ``[]`` fail-soft.

    S144-Q-236: rows built from another patch than current.txt names are
    rebuilt; while that rebuild fails (or the pointer is unreadable) the
    loaded rows are served. Rows assigned from outside are served as set.
    """
    global _ROWS_CACHE, _ROWS_BUILT
    with _CACHE_LOCK:
        loaded = _ROWS_CACHE
        if still_current(loaded, _ROWS_BUILT, _resolve_patch):
            return loaded
        fallback = loaded if loaded is not None else []
        if not _ROWS_GATE.should_attempt():
            return fallback
        patch = _resolve_patch()
        rows = _load_rows(patch)
        if rows is None:
            return fallback
        _ROWS_GATE.record_success()
        _ROWS_CACHE = rows
        _ROWS_BUILT = (patch, rows)
        return rows


def _norm(value: object) -> str:
    return "".join(ch for ch in str(value).lower() if ch.isalnum())


def _load_index() -> dict[str, dict]:
    """norm(apiName) and norm(name) -> augment row. Memoised; ``{}`` fail-soft.

    apiName is written first and never overwritten, so a display name that
    happens to normalise onto another row's apiName cannot shadow it.

    S144-Q-236: the index is served only while the rows it was derived from
    are the ones ``_rows()`` returns, so a patch flip re-derives it. An index
    assigned from outside is served as set.
    """
    global _INDEX_CACHE, _INDEX_BUILT
    with _CACHE_LOCK:
        cached, built = _INDEX_CACHE, _INDEX_BUILT
    if cached is not None and (built is None or built[1] is not cached):
        return cached
    rows = _rows()
    if cached is not None and built is not None and built[0] is rows:
        return cached
    index: dict[str, dict] = {}
    for row in rows:
        key = _norm(row.get("apiName"))
        if key and key not in index:
            index[key] = row
    for row in rows:
        key = _norm(row.get("name"))
        if key and key not in index:
            index[key] = row
    # RM-443: memoise only a projection of a LOADED table; a failed row load
    # is not cached, so neither is the empty index built from it.
    with _CACHE_LOCK:
        if rows is _ROWS_CACHE:
            _INDEX_CACHE = index
            _INDEX_BUILT = (rows, index)
    return index


def _holds_unresolved_token(sentence: str) -> bool:
    """True when a sentence still carries template markup of any shape."""
    return bool(
        _NON_PROSE_RE.search(sentence) or _TEMPLATE_PERCENT_RE.search(sentence)
    )


def _clean_name(raw: object) -> str:
    """A display name fit to serve: str only, no markup, one line, no ``|``.

    A non-str name (a number, a list, a bool) is no name - its repr is not
    something to read back at the player (S144-T-1062).
    """
    if not isinstance(raw, str):
        return ""
    text = " ".join(_TAG_RE.sub(" ", raw).split())
    # SEPARATOR is the caller's field delimiter (see _clean_text).
    return text.replace("|", "/")


def _clean_text(raw: object) -> str:
    """Strip Riot markup, normalise spacing, and drop placeholder sentences."""
    if not isinstance(raw, str):
        # A non-str desc carries no effect text; its repr is not prose.
        return ""
    text = _TAG_RE.sub(" ", raw)
    text = " ".join(text.split())
    text = _SPACE_BEFORE_PUNCT_RE.sub(r"\1", text)
    # SEPARATOR is the caller's field delimiter, so it must not appear inside a
    # segment or a consumer splitting on it would mis-count augments. Done
    # before the token guard so a prose pipe is rewritten, not treated as
    # markup and taken down with its whole sentence.
    text = text.replace("|", "/")
    # A sentence still holding a token has no honest value here - see the module
    # docstring on why nothing is resolved and why the guard is a shape.
    kept = [
        s for s in _SENTENCE_SPLIT_RE.split(text)
        if s and not _holds_unresolved_token(s)
    ]
    out = " ".join(kept).strip()
    # A sentinel desc ("Null") survives the token guard but says nothing, and
    # naming it back at the player is worse than saying nothing.
    if len(_REAL_WORD_RE.findall(out)) < _MIN_REAL_WORDS:
        return ""
    if len(out) > _MAX_EFFECT_LEN:
        out = out[:_MAX_EFFECT_LEN].rstrip() + "..."
    return out


def _segment(row: dict) -> str:
    name = _clean_name(row.get("name"))
    if not name:
        return ""
    effect = _clean_text(row.get("desc"))
    if not effect:
        return f"Playing {name}."
    return f"Playing {name}: {effect}"


def play_line(owned_augments: object = None, *, max_augments: int = _MAX_AUGMENTS) -> str:
    """Deterministic play-guidance line for the augments the player owns.

    Args:
        owned_augments: apiNames (as ``state["augments"]`` carries) and/or
            display names (as vision HUD resolution may carry). A bare string
            is treated as ONE augment, never iterated per character. Entries
            that do not resolve are skipped rather than guessed at. At most
            ``_MAX_INSPECT`` entries are read; an augment named more than once
            (apiName and display name, or a repeat) is described once.
        max_augments: how many owned augments to describe, in input order.
            ``+Infinity``, NaN or a non-number means the default cap;
            ``-Infinity``, like any cap <= 0, describes nothing.

    Returns:
        ``"Playing <Name>: <effect>"`` segments joined by ``SEPARATOR``, or
        ``""`` when nothing resolves. NEVER raises: an unexpected failure
        returns ``""`` and logs one throttled WARNING naming its class.

    """
    try:
        if owned_augments is None:
            return ""
        if isinstance(owned_augments, str):
            entries: object = (owned_augments,)
        else:
            entries = owned_augments
        try:
            feed = iter(entries)
        except TypeError:
            # Not iterable at all: merely wrong input, nothing to describe.
            return ""
        try:
            cap = int(max_augments)
        except OverflowError:
            # +/-Infinity: an unbounded cap is the default, a negative one
            # describes nothing, like every other cap <= 0.
            cap = _MAX_AUGMENTS if max_augments > 0 else 0
        except (TypeError, ValueError):
            cap = _MAX_AUGMENTS
        if cap <= 0:
            return ""
        index = _load_index()
        segments: list[str] = []
        served: set[int] = set()
        for entry in itertools.islice(feed, _MAX_INSPECT):
            if not isinstance(entry, str):
                continue
            row = index.get(_norm(entry))
            if row is None or id(row) in served:
                continue
            served.add(id(row))
            segment = _segment(row)
            if segment:
                segments.append(segment)
                if len(segments) >= cap:
                    break
        return SEPARATOR.join(segments)
    except Exception as exc:  # noqa: BLE001 - documented never-raises contract
        _warn_fallback(exc)
        return ""


__all__ = ["SEPARATOR", "play_line", "reset_cache"]
