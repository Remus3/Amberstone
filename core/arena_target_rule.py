"""Deterministic Arena target-priority line (Stage 1, Tier-1, no live wiring).

Pure projection of the Arena coach's documented kill order into one
short string: the ``Target priority:`` rule of ``_SYSTEM_PROMPT`` in
``coaches/arena_coach.py`` is carry first (lowest HP, highest threat), CC
holder next, tank last. The
frontline/backline CLASSIFICATION needs champion data and therefore
happens in the wiring layer, NOT here - this module only applies the
ordering rule to already-classified names.

Output shapes:
    * first non-frontline opponent (list order preserved) ->
        "Kill {name} first - squishy threat; tanks last"
    * every alive opponent is frontline ->
        "Kill {first} first - no squishy target"
    * nothing usable -> ""

Name hygiene (true-audit s144t471). The names are Live Client
``championName`` strings, i.e. bytes RC did not author, and the line is
read back by ``core/arena_coach_shadow.py`` ``_rule_pick``
(``^Kill (.+?) first``), so every name - opponent AND frontline - passes
through ONE cleaner, ``_clean_name``:

    * a non-printable character (a control character, a line break, a
      tab) becomes a space, and whitespace runs collapse to one space, so
      no line break can split the overlay line or blank the rule pick;
    * the name keeps at most ``_MAX_NAME_WORDS`` words and
      ``_MAX_NAME_CHARS`` characters, so the NAME is trimmed and the
      template ("first - ...") always survives - the whole line is at
      most 12 words (5 name words + 7 template words) and bounded in
      characters even for a single huge token.

Frontline matching compares ``_name_key`` (the cleaned name, casefolded)
on both sides, so a padded or differently-cased classification still
marks the tank. The output keeps the opponent's cleaned spelling.

Fail-soft (this function NEVER raises): non-str / blank entries are
skipped, and a malformed frontline collection - a bare str or bytes, a
non-iterable, or one whose iteration raises - degrades to an empty set.
"""
from __future__ import annotations

# A real champion display name is at most 3 words ("Nunu & Willump") and
# 14 characters; the caps leave headroom and still bound the line.
_MAX_NAME_WORDS = 5
_MAX_NAME_CHARS = 32
_MAX_LINE_WORDS = 12


def _clamp_words(text: str, max_words: int) -> str:
    """Trim to at most ``max_words`` whitespace-delimited words."""
    words = text.split()
    if len(words) <= max_words:
        return text
    return " ".join(words[:max_words])


def _clean_name(raw: str) -> str:
    """One printable, single-spaced, bounded display name ("" when blank)."""
    printable = "".join(ch if ch.isprintable() else " " for ch in raw)
    name = " ".join(printable.split()[:_MAX_NAME_WORDS])
    if len(name) > _MAX_NAME_CHARS:
        name = name[:_MAX_NAME_CHARS].rstrip()
    return name


def _name_key(name: str) -> str:
    """The frontline-match key of an already-cleaned name."""
    return name.casefold()


def _frontline_keys(frontline_names) -> set[str]:
    """Match keys of the frontline classification; empty when malformed."""
    # A bare str / bytes would iterate characters / ints, not names.
    if isinstance(frontline_names, (str, bytes, bytearray)):
        return set()
    try:
        cleaned = (
            _clean_name(n) for n in frontline_names if isinstance(n, str)
        )
        return {_name_key(n) for n in cleaned if n}
    except Exception:  # noqa: BLE001 - malformed classification -> none
        return set()


def target_priority(alive_opponents, frontline_names) -> str:
    """Return the kill-order line for the alive opponents, or "".

    ``alive_opponents`` is an ordered list/tuple of opponent display
    names; ``frontline_names`` is any iterable of names already
    classified as frontline. Never raises.
    """
    try:
        # Only a real sequence carries the ordering claim; a bare str
        # would iterate characters, so it is malformed here.
        if not isinstance(alive_opponents, (list, tuple)):
            return ""
        cleaned = (_clean_name(n) for n in alive_opponents if isinstance(n, str))
        names = [n for n in cleaned if n]
        if not names:
            return ""
        frontline = _frontline_keys(frontline_names)
        for name in names:
            if _name_key(name) not in frontline:
                return _clamp_words(
                    f"Kill {name} first - squishy threat; tanks last",
                    _MAX_LINE_WORDS,
                )
        # No squishy alive: still name a target (the first) so the line
        # never goes silent mid-round.
        return _clamp_words(
            f"Kill {names[0]} first - no squishy target", _MAX_LINE_WORDS
        )
    except Exception:  # noqa: BLE001 - hard fail-soft contract
        return ""


__all__ = ["target_priority"]
