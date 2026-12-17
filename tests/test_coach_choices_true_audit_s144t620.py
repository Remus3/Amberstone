"""Second true-audit pass on ``core.coach_choices`` (s144 cycle 620).

``choices`` is model output; the chip renderer (web/js/panels/coach_choices.js
_chipHtml) slices label / expected_outcome / trigger / rebranch_when /
source_tag at 80 / 160 / 120 / 120 / 32 with String.prototype.slice, which
counts UTF-16 code units.

- S144-T-2549 _scrub dropped Cc / Cs only, so a Unicode FORMAT character (Cf:
  a bidi override or isolate, a zero-width space, a BOM, a word joiner, a
  soft hyphen, the invisible U+E0000 TAG block) reached the chip: a bidi
  override renders the label visually reordered, and a label made only of
  them rendered as an invisible chip. The rule is now the one
  dashboard/routes_coach_choice._scrub applies: drop Cf except the two
  zero-width joiners (U+200C / U+200D) inside text, and a value made only of
  joiners and spaces is "".
- S144-T-2553 the caps counted code points, so a field holding a character
  outside the Basic Multilingual Plane (an emoji, 2 UTF-16 units) passed the
  cap but overran the renderer's slice: the slice split the surrogate pair
  (a U+FFFD on the chip) or cut the "..." marker off a truncated field. The
  caps now count UTF-16 code units and never split a character.
"""
from __future__ import annotations

import json
import unicodedata
import unittest

from core import coach_choices as cc

_EMOJI = "\U0001f525"  # outside the BMP: 2 UTF-16 code units
_FAMILY = "\U0001f468\u200d\U0001f469"  # emoji ZWJ sequence

# (field, renderer slice) - web/js/panels/coach_choices.js _chipHtml.
_RENDER_CAPS = (
    ("label", 80),
    ("expected_outcome", 160),
    ("trigger", 120),
    ("rebranch_when", 120),
    ("source_tag", 32),
)

# Format (Cf) characters a model can emit that carry no visible text.
_INVISIBLE = (
    "\u202e",  # RIGHT-TO-LEFT OVERRIDE
    "\u202a",  # LEFT-TO-RIGHT EMBEDDING
    "\u2066",  # LEFT-TO-RIGHT ISOLATE
    "\u2067",  # RIGHT-TO-LEFT ISOLATE
    "\u2068",  # FIRST STRONG ISOLATE
    "\u2069",  # POP DIRECTIONAL ISOLATE
    "\u200b",  # ZERO WIDTH SPACE
    "\u200e",  # LEFT-TO-RIGHT MARK
    "\ufeff",  # BOM / ZERO WIDTH NO-BREAK SPACE
    "\u2060",  # WORD JOINER
    "\u00ad",  # SOFT HYPHEN
    "\U000e0041",  # TAG LATIN CAPITAL LETTER A
    "\U000e0001",  # LANGUAGE TAG
)


def _units(s: str) -> int:
    return len(s.encode("utf-16-le")) // 2


def _js_slice(s: str, n: int) -> str:
    """String.prototype.slice(0, n): the first n UTF-16 code units."""
    return s.encode("utf-16-le")[: 2 * n].decode("utf-16-le", errors="surrogatepass")


def _one(entry: dict):
    out = cc.parse_choices({"choices": [entry]})
    return out[0] if out else None


def _full(**over) -> dict:
    entry = {"key": "A", "label": "Contest dragon", "expected_outcome": "win it",
             "confidence": "high", "source_tag": "model", "trigger": "drake up",
             "rebranch_when": "if jungler shows", "rebranch_to": "B"}
    entry.update(over)
    return entry


class TestCharacterization(unittest.TestCase):
    """Green before and after the change: valid input is unchanged."""

    def test_plain_entry_round_trips(self):
        c = _one(_full())
        self.assertEqual(c.to_dict(), {
            "key": "A", "label": "Contest dragon", "expected_outcome": "win it",
            "confidence": "high", "source_tag": "model", "trigger": "drake up",
            "rebranch_when": "if jungler shows", "rebranch_to": "B"})

    def test_zwnj_inside_a_word_is_kept(self):
        word = "\u0645\u06cc\u200c\u062e\u0648\u0627\u0647\u0645"
        self.assertEqual(_one({"label": word}).label, word)

    def test_emoji_zwj_sequence_is_kept(self):
        self.assertEqual(_one({"label": "go " + _FAMILY}).label, "go " + _FAMILY)

    def test_bmp_text_at_exactly_the_cap_is_kept(self):
        self.assertEqual(_one({"label": "x" * 80}).label, "x" * 80)

    def test_ascii_over_the_cap_is_cut_with_marker(self):
        self.assertEqual(_one({"label": "x" * 81}).label, "x" * 77 + "...")

    def test_astral_text_at_exactly_the_cap_is_kept(self):
        label = _EMOJI * 40  # 40 code points, 80 UTF-16 units
        self.assertEqual(_one({"label": label}).label, label)

    def test_controls_still_dropped(self):
        self.assertEqual(_one({"label": "a\x00b\x7fc"}).label, "abc")

    def test_synth_still_derives_a_pair(self):
        out = cc.synthesize_simple_choices({"action": "Push the wave"})
        self.assertEqual([c.label for c in out], ["Push", "Freeze"])

    def test_non_bmp_letters_still_read(self):
        # A non-BMP LETTER is visible text, not a format character.
        word = "\U0001d400\U0001d401"  # MATHEMATICAL BOLD CAPITAL A, B
        self.assertEqual(_one({"label": word}).label, word)


class TestFormatCharactersDropped(unittest.TestCase):
    """S144-T-2549 - red before the change."""

    # The loops below collect every miss and assert once (no subTest): under
    # pytest a failing subTest still reports its parent test PASSED.
    def test_each_invisible_is_dropped_from_the_label(self):
        self.assertEqual({unicodedata.category(ch) for ch in _INVISIBLE}, {"Cf"})
        kept = [hex(ord(ch)) for ch in _INVISIBLE
                if _one({"label": "Con" + ch + "test"}).label != "Contest"]
        self.assertEqual(kept, [])

    def test_bidi_override_does_not_reorder_the_label(self):
        c = _one({"label": "Contest \u202edragon"})
        self.assertNotIn("\u202e", c.label)
        self.assertEqual(c.label, "Contest dragon")

    def test_invisible_only_label_drops_the_chip(self):
        kept = []
        for label in ("\u200b", "\u202e\u2066", "\U000e0041\U000e0042", "\u00ad \ufeff"):
            if _one({"label": label}) is not None:
                kept.append(ascii(label))
        self.assertEqual(kept, [])

    def test_joiners_and_spaces_only_label_drops_the_chip(self):
        kept = []
        for label in ("\u200d", "\u200c \u200d", " \u200d\u200b "):
            if _one({"label": label}) is not None:
                kept.append(ascii(label))
        self.assertEqual(kept, [])

    def test_invisible_chip_does_not_take_a_key(self):
        out = cc.parse_choices({"choices": [{"key": "A", "label": "\u2066\u2069"},
                                            {"key": "A", "label": "Engage"}]})
        self.assertEqual([(c.key, c.label) for c in out], [("A", "Engage")])

    def test_every_text_field_drops_format_characters(self):
        c = _one(_full(expected_outcome="win\u202e it", source_tag="mo\u200bdel",
                       trigger="drake\u2060 up", rebranch_when="if\u00ad jungler shows"))
        self.assertEqual(
            (c.expected_outcome, c.source_tag, c.trigger, c.rebranch_when),
            ("win it", "model", "drake up", "if jungler shows"))

    def test_invisible_only_outcome_is_empty(self):
        self.assertEqual(_one(_full(expected_outcome="\u200b\u2066")).expected_outcome, "")

    def test_key_behind_a_format_character_is_read(self):
        self.assertEqual(_one({"key": "\u200bC", "label": "x"}).key, "C")

    def test_rebranch_behind_a_format_character_is_read(self):
        self.assertEqual(_one(_full(rebranch_to="\ufeffC")).rebranch_to, "C")

    def test_confidence_behind_a_format_character_is_read(self):
        self.assertEqual(_one(_full(confidence="\u200bhigh")).confidence, "high")

    def test_synth_action_with_zero_width_reads_the_visible_word(self):
        out = cc.synthesize_simple_choices({"action": "pu\u200bsh the wave"})
        self.assertEqual([c.label for c in out], ["Push", "Freeze"])

    def test_synth_outcomes_drop_format_characters(self):
        out = cc.synthesize_simple_choices(
            {"action": "Push", "immediate": "hit \u202ethe wave", "fight_rule": "\u2066stay\u2069"})
        self.assertEqual([c.expected_outcome for c in out], ["hit the wave", "stay"])

    def test_wire_carries_no_format_character_but_joiners(self):
        out = cc.to_jsonable(cc.parse_choices({"choices": [
            {"label": "".join(_INVISIBLE) + "A" + _FAMILY}]}))
        text = json.dumps(out, ensure_ascii=False)
        bad = [hex(ord(ch)) for ch in text
               if unicodedata.category(ch) == "Cf" and ch not in "\u200c\u200d"]
        self.assertEqual(bad, [])


class TestCapsCountUtf16Units(unittest.TestCase):
    """S144-T-2553 - red before the change."""

    def test_field_never_overruns_the_renderer_slice(self):
        over = []
        for field, cap in _RENDER_CAPS:
            for text in ("a" * (cap - 1) + _EMOJI, _EMOJI * cap, "a" * (cap - 2) + _EMOJI * 3):
                value = getattr(_one(_full(**{field: text})), field)
                if _units(value) > cap or _js_slice(value, cap) != value:
                    over.append((field, len(text), _units(value)))
        self.assertEqual(over, [])

    def test_truncated_astral_field_keeps_its_marker_through_the_slice(self):
        lost = [field for field, cap in _RENDER_CAPS
                if not _js_slice(getattr(_one(_full(**{field: _EMOJI * cap})), field), cap).endswith("...")]
        self.assertEqual(lost, [])

    def test_cut_never_splits_a_character(self):
        # 76 ASCII + emoji: the 77-unit budget cannot hold the emoji's 2 units.
        c = _one({"label": "a" * 76 + _EMOJI * 5})
        self.assertEqual(c.label, "a" * 76 + "...")

    def test_cut_keeps_whole_astral_characters(self):
        c = _one({"label": _EMOJI * 50})
        self.assertEqual(c.label, _EMOJI * 38 + "...")

    def test_one_astral_past_the_cap_is_cut(self):
        # 80 code points but 81 UTF-16 units: the renderer would split the pair.
        c = _one({"label": "a" * 79 + _EMOJI})
        self.assertEqual(c.label, "a" * 77 + "...")

    def test_cut_does_not_end_in_a_dangling_joiner(self):
        c = _one({"label": "a" * 76 + "\u200d" + _EMOJI * 3})
        self.assertEqual(c.label, "a" * 76 + "...")

    def test_synth_outcome_respects_the_renderer_slice(self):
        out = cc.synthesize_simple_choices({"action": "Push", "immediate": _EMOJI * 100})
        self.assertLessEqual(_units(out[0].expected_outcome), 160)
        self.assertTrue(out[0].expected_outcome.endswith("..."))


if __name__ == "__main__":
    unittest.main()
