"""A/B tutoring-style coach choices.

Goal: the coach output today is free prose (action / immediate / objective /
next). For tutoring value the operator wants the option to surface 2-3
discrete micro-decisions per tick with explicit A / B (sometimes C)
options, each carrying a confidence band + source tag. The user sees the
choices; the dashboard logs which choice was visible at decision time so
the post-game review can replay the timeline with the coaching context.

This module is the SHAPE + (eventually) a synthesizer:

- ``CoachChoice`` dataclass = the on-the-wire shape.
- ``parse_choices(coach: dict) -> list[CoachChoice]`` = extracts a valid
  list from a coach JSON dict; tolerates missing field, bad shape, and
  out-of-range confidence values.
- ``synthesize_simple_choices(coach: dict) -> list[CoachChoice]`` = a
  conservative fallback that derives a single A/B from the existing
  action + fight_rule + immediate fields when the coach has not yet been
  prompt-tuned to emit native choices. Returns an empty list when no
  meaningful A/B can be derived (no synthetic noise).

Cost gate: no extra LLM calls. The native-emission path piggybacks on the
existing per-tick coach call (the prompt asks the model to return the
choices array alongside the prose). The synthesizer is a pure-Python
fallback.

Logging the user's selection lives in ``core.decision_detector.record_coach_choice``.

Trust boundary (s144 true-audit): ``choices`` is model output. A text field is
a reading only when it is a str or a finite non-bool number (a container, a
bool, NaN / inf and an int too long to print are no reading); whitespace runs
collapse to one space, other control characters, lone surrogates and format
characters (bar the two zero-width joiners) drop, and a truncated field ends
in "..." WITHIN its cap, counted in the UTF-16 code units the chip renderer's
slice counts (a marker past the cap was cut off). Keys are the A / B / C
the Alt+1..3 hotkeys address, unique per list; rebranch_to is A / B / C and
never the chip's own key. Malformed entries do not consume the 3-choice cap.
"""

from __future__ import annotations

import math
import re
import unicodedata
from dataclasses import asdict
from typing import Iterable

import pydantic.dataclasses


VALID_CONFIDENCE_BANDS = ("low", "mid", "high")
_MAX_CHOICES = 3
_MAX_LABEL_LEN = 80
_MAX_OUTCOME_LEN = 160
_MAX_TRIGGER_LEN = 120
_MAX_REBRANCH_LEN = 120
# The chip keys the panel's Alt+1..3 hotkeys address
# (web/js/panels/coach_choices.js _KEY_TO_DIGIT); one per possible choice.
_KEYS = "ABC"
# Entries scanned for valid choices. Bounds the work on a long junk array while
# letting a few malformed entries ahead of the real ones not cost a chip.
_MAX_SCAN = 16
# A number longer than this many characters is no reading (int -> str raises
# past ~4300 digits, and no chip text is a 20-digit number).
_MAX_NUMBER_CHARS = 20
_ELLIPSIS = "..."
# ZWNJ, ZWJ: the only format (Cf) characters _scrub keeps.
_JOINERS = "\u200c\u200d"
# The last code point that is ONE UTF-16 code unit.
_BMP_MAX = 0xFFFF


@pydantic.dataclasses.dataclass(frozen=True)
class CoachChoice:
    """One A/B/C choice surfaced by the coach for this tick.

    P2.2 (2026-06-05): swapped from a stdlib ``@dataclass`` to Pydantic v2's
    drop-in ``@pydantic.dataclasses.dataclass`` for construction-time
    validation. It remains a real stdlib dataclass (``dataclasses.fields`` /
    ``asdict`` still work, frozen mutation still raises
    ``FrozenInstanceError``), so the on-the-wire dict via ``to_dict`` /
    ``to_jsonable`` is byte-identical - guarded by the P2.2 golden master.
    """

    key: str
    label: str
    expected_outcome: str = ""
    confidence: str = "mid"
    source_tag: str = ""
    # RC2 5.3 (2026-06-20): the live CONDITION this option assumes (the lookup
    # key the choice was resolved by, e.g. "Caitlyn, full mana, ult up, lvl 6").
    # SERVER-DERIVED + appended at END with a default (CLAUDE.md Python
    # Conventions); the LLM is not asked to emit it. Empty when no condition is
    # known, so old consumers + the chip renderer ignore it until the UI opts in.
    trigger: str = ""
    # RC2 5.4 (2026-06-20): condition-change branching (WS2 second half). The
    # pre-stated "if X changes, switch to chip <rebranch_to>" for this option:
    # rebranch_when names the observable change ("if Caitlyn goes missing",
    # "when your ult comes up"), rebranch_to is the A/B/C key whose verdict then
    # holds. Both SERVER-DERIVED + appended at END with defaults (CLAUDE.md
    # Python Conventions); empty for chips with no pre-stated branch + for old /
    # native consumers, so the wire stays back-compatible.
    rebranch_when: str = ""
    rebranch_to: str = ""

    def to_dict(self) -> dict:
        return asdict(self)


def _as_text(v: object) -> str:
    """The raw text of a field, or "" when it is no reading.

    A str is text; a finite int / float (never a bool) is printed; anything
    else - a container, a bool, NaN / inf, an over-long number - is no reading
    rather than its Python repr on a chip."""
    if isinstance(v, str):
        return v
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return ""
    if isinstance(v, float) and not math.isfinite(v):
        return ""
    if isinstance(v, int) and v.bit_length() > 64:
        return ""
    s = str(v)
    return s if len(s) <= _MAX_NUMBER_CHARS else ""


# FORMAT characters (Cf: bidi overrides and isolates, zero-width space, BOM,
# word joiner, soft hyphen, the invisible U+E0000 TAG block) carry no visible
# text but reorder or hide it on the chip, so they drop like the controls. The
# two zero-width JOINERS stay inside text (emoji ZWJ sequences, Persian /
# Indic ZWNJ), but a value made only of joiners and spaces is "" - no reading,
# so such a label is no chip. The same rule as
# dashboard/routes_coach_choice._scrub, which logs the label a chip click
# posts back (s144 true-audit cycle 620, S144-T-2549).
def _scrub(s: str) -> str:
    """Collapse whitespace runs to one space; drop controls, surrogates, Cf."""
    kept = []
    for ch in s:
        if ch.isspace():
            kept.append(" ")
        elif ch in _JOINERS:
            kept.append(ch)
        elif unicodedata.category(ch) in ("Cc", "Cf", "Cs"):
            continue
        else:
            kept.append(ch)
    out = " ".join("".join(kept).split())
    return out if out.strip(_JOINERS + " ") else ""


# Length in UTF-16 code units - what the chip renderer's slice counts.
def _units(s: str) -> int:
    return len(s) + sum(1 for ch in s if ord(ch) > _BMP_MAX)


# web/js/panels/coach_choices.js slices each field at the same cap with
# String.prototype.slice, which counts UTF-16 code units: a character past
# U+FFFF is two of them. Counting code points let such a field overrun the
# slice, which split the surrogate pair (a U+FFFD on the chip) or cut the
# "..." marker off (S144-T-2553). The cut never splits a character and drops
# a joiner left dangling at the cut. Returns ``s`` cut to at most ``limit``
# UTF-16 code units, the marker included.
def _cap(s: str, limit: int) -> str:
    if _units(s) <= limit:
        return s
    budget = max(0, limit - len(_ELLIPSIS))
    used = 0
    end = 0
    for ch in s:
        used += 2 if ord(ch) > _BMP_MAX else 1
        if used > budget:
            break
        end += 1
    return s[:end].rstrip(_JOINERS + " ") + _ELLIPSIS


def _coerce_str(v: object, limit: int) -> str:
    return _cap(_scrub(_as_text(v)), limit)


def _coerce_band(v: object) -> str:
    s = _coerce_str(v, 8).lower()
    if s in VALID_CONFIDENCE_BANDS:
        return s
    return "mid"


def _key_letter(v: object) -> str:
    """The first character of `v` upper-cased when it is A / B / C, else ""."""
    s = _coerce_str(v, 4)[:1].upper()
    return s if s and s in _KEYS else ""


def _coerce_key(v: object, used: set[str]) -> str:
    """The requested key when it is A / B / C and unused, else the first free one."""
    s = _key_letter(v)
    if s and s not in used:
        return s
    for k in _KEYS:
        if k not in used:
            return k
    return ""


def _coerce_rebranch_to(v: object, own_key: str = "") -> str:
    """One upper-case key letter (A/B/C) or "" when absent.

    Unlike ``_coerce_key`` this allows EMPTY (a chip with no pre-stated branch);
    a non-empty value is normalized to its first upper-case character, and is
    "" unless that is A / B / C other than the chip's own key."""
    s = _key_letter(v)
    return "" if s == own_key else s


def parse_choices(coach: dict | None) -> list[CoachChoice]:
    """Pull a clean list of choices out of a coach JSON dict.

    Returns an empty list on any of: coach is None, ``choices`` absent,
    ``choices`` not a list, or all entries malformed. Keeps the first
    ``_MAX_CHOICES`` VALID entries among the first ``_MAX_SCAN``. Each entry is
    sanitized: label/outcome are text-coerced + length-limited, key is a unique
    A / B / C (a missing, foreign or repeated key takes the first free letter),
    confidence falls back to ``mid`` when out-of-range.
    """
    if not isinstance(coach, dict):
        return []
    raw = coach.get("choices")
    if not isinstance(raw, list):
        return []
    out: list[CoachChoice] = []
    used: set[str] = set()
    for entry in raw[:_MAX_SCAN]:
        if len(out) >= _MAX_CHOICES:
            break
        if not isinstance(entry, dict):
            continue
        label = _coerce_str(entry.get("label"), _MAX_LABEL_LEN)
        if not label:
            continue
        key = _coerce_key(entry.get("key"), used)
        used.add(key)
        out.append(
            CoachChoice(
                key=key,
                label=label,
                expected_outcome=_coerce_str(entry.get("expected_outcome"), _MAX_OUTCOME_LEN),
                confidence=_coerce_band(entry.get("confidence")),
                source_tag=_coerce_str(entry.get("source_tag"), 32),
                trigger=_coerce_str(entry.get("trigger"), _MAX_TRIGGER_LEN),
                rebranch_when=_coerce_str(entry.get("rebranch_when"), _MAX_REBRANCH_LEN),
                rebranch_to=_coerce_rebranch_to(entry.get("rebranch_to"), key),
            )
        )
    return out


_PAIRS: tuple[tuple[tuple[str, ...], str, str], ...] = (
    (("contest", "fight for", "take the"), "Contest", "Concede"),
    (("engage", "all-in", "pick"), "Engage", "Disengage"),
    (("push",), "Push", "Freeze"),
    (("freeze",), "Freeze", "Push"),
    (("recall", "back", "reset"), "Recall", "Stay"),
    (("ward", "vision"), "Ward", "Skip vision"),
    (("rotate", "swap"), "Rotate", "Hold"),
    (("siege",), "Siege", "Disengage"),
)
# A trigger counts only at a WORD START ("pushing" is push; "disengage" is not
# engage, "toward" is not ward) and only when no negator word sits right before
# it ("don't push" is not a call to push). U+2019 is the typographic apostrophe
# a model emits in "don't".
_PAIR_RES = tuple(
    (tuple(re.compile(r"(?<![a-z0-9])" + re.escape(t)) for t in triggers), a_lbl, b_lbl)
    for triggers, a_lbl, b_lbl in _PAIRS
)
_APOSTROPHES = "'" + chr(0x2019)
_NEGATED_RE = re.compile(
    r"(?<![a-z0-9])(?:don[" + _APOSTROPHES + r"]?t|do not|never|avoid|no|not)\s+\Z"
)


def _action_choice(action: str) -> tuple[str, str] | None:
    """Return (a_label, b_label) if the action prose contains a recognizable
    binary verb pair. Returns None when no A/B can be derived."""
    a = action.lower()
    for triggers, a_lbl, b_lbl in _PAIR_RES:
        for rx in triggers:
            for m in rx.finditer(a):
                if not _NEGATED_RE.search(a, 0, m.start()):
                    return a_lbl, b_lbl
    return None


def synthesize_simple_choices(coach: dict | None) -> list[CoachChoice]:
    """Derive a conservative single A/B from existing coach prose fields.

    Returns ``[]`` when no obvious binary verb is present. Used until the
    coach LLM is prompt-tuned to emit native ``choices`` arrays; the
    synthesized output carries source_tag=``synth`` so the frontend can
    visually distinguish.
    """
    if not isinstance(coach, dict):
        return []
    action = _coerce_str(coach.get("action"), 200)
    if not action:
        return []
    pair = _action_choice(action)
    if pair is None:
        return []
    a_lbl, b_lbl = pair
    immediate = _coerce_str(coach.get("immediate"), _MAX_OUTCOME_LEN)
    fight_rule = _coerce_str(coach.get("fight_rule"), _MAX_OUTCOME_LEN)
    expected_a = immediate or "follow the coach call"
    expected_b = fight_rule or "play safe; reassess next tick"
    return [
        CoachChoice(key="A", label=a_lbl, expected_outcome=expected_a,
                    confidence="mid", source_tag="synth"),
        CoachChoice(key="B", label=b_lbl, expected_outcome=expected_b,
                    confidence="mid", source_tag="synth"),
    ]


def to_jsonable(choices: Iterable[CoachChoice]) -> list[dict]:
    """Serialize a sequence of CoachChoice to plain dicts for JSON."""
    return [c.to_dict() for c in choices]
