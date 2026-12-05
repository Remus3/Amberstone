"""Lane 8 (true-audit) s144 cycle 618 - POST /api/coach-choice, second pass.

dashboard/routes_coach_choice.py was hardened in cycle 82 (its tests:
tests/test_routes_coach_choice_lane8_cycle82.py). This pass read the scrub
rule and the key branch again; each class below is one finding, measured on
HEAD by calling the real function:

  S144-T-2547  _scrub dropped only Cc / Cs, so Unicode FORMAT characters (Cf)
               reached the log verbatim: a bidi override (U+202E) that
               reorders the label in any viewer, zero-width characters and a
               BOM, and TAG characters (U+E0000 block), the invisible
               "ASCII smuggling" alphabet. A label made only of them passed
               the "empty after the scrub" 400 and was logged as an
               invisible choice; a game_context string the same.
  S144-T-2548  a present but non-string choice_key (1, true, a dict) was
               refused with "choice_key required", naming the wrong fault.

The zero-width JOINERS (U+200C / U+200D) are kept inside text because emoji
sequences and several scripts need them, but a value made only of joiners
and spaces is empty.
"""
from __future__ import annotations

import json

import pytest

from core import decision_detector as dd
from dashboard import routes_coach_choice as rcc


class _H:
    def __init__(self) -> None:
        self.status = 0
        self.body = b""

    def _send(self, status, body, ctype, cache_control=None):
        self.status = status
        self.body = body

    def json(self) -> dict:
        return json.loads(self.body.decode())


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setattr(dd, "_LOCK_PATH", tmp_path / "decisions.lock")
    s = dd.DecisionStore(pending_path=tmp_path / "pending.json",
                         log_path=tmp_path / "decisions_log.jsonl")
    monkeypatch.setattr(rcc, "_store", lambda: s)
    return s


def _lines(s) -> list[dict]:
    if not s._log_path.exists():
        return []
    raw = s._log_path.read_text(encoding="utf-8").splitlines()
    return [json.loads(x) for x in raw if x]


def _post(body) -> _H:
    h = _H()
    rcc._serve_coach_choice(h, body)
    return h


RLO = "\u202e"
ZWSP = "\u200b"
BOM = "\ufeff"
LRI = "\u2066"
PDI = "\u2069"
TAG_A = "\U000e0041"
TAG_B = "\U000e0042"
ZWNJ = "\u200c"
ZWJ = "\u200d"


# -- characterization: green at HEAD and after -----------------------------------

class TestCharacterization:
    def test_plain_label_is_logged_unchanged(self, store):
        h = _post({"choice_key": "B", "choice_label": "Contest dragon",
                   "confidence": "high", "source_tag": "aram"})
        assert h.status == 200
        row = _lines(store)[0]
        assert row["choice_key"] == "B"
        assert row["choice_label"] == "Contest dragon"
        assert row["confidence"] == "high"
        assert row["source_tag"] == "aram"

    def test_non_ascii_letters_are_kept(self, store):
        h = _post({"choice_key": "A", "choice_label": "K\u00e4mpfen \u6226"})
        assert h.status == 200
        assert _lines(store)[0]["choice_label"] == "K\u00e4mpfen \u6226"

    def test_emoji_zwj_sequence_is_kept(self, store):
        family = "\U0001f468" + ZWJ + "\U0001f469"
        h = _post({"choice_key": "A", "choice_label": "Group " + family})
        assert h.status == 200
        assert _lines(store)[0]["choice_label"] == "Group " + family

    def test_zwnj_inside_a_word_is_kept(self, store):
        word = "\u0645\u06cc" + ZWNJ + "\u062e\u0648\u0627\u0645"
        h = _post({"choice_key": "A", "choice_label": word})
        assert h.status == 200
        assert _lines(store)[0]["choice_label"] == word

    def test_missing_key_still_says_required(self, store):
        h = _post({"choice_label": "x"})
        assert h.status == 400
        assert h.json()["error"] == "choice_key required"

    def test_blank_string_key_still_says_required(self, store):
        h = _post({"choice_key": "   ", "choice_label": "x"})
        assert h.status == 400
        assert h.json()["error"] == "choice_key required"

    def test_letter_outside_abc_message_is_unchanged(self, store):
        h = _post({"choice_key": "Z", "choice_label": "x"})
        assert h.status == 400
        assert h.json()["error"] == "choice_key must be A, B or C"


# -- S144-T-2547: format characters ----------------------------------------------

class TestFormatCharactersDropped:
    @pytest.mark.parametrize("junk", [RLO, ZWSP, BOM, LRI, PDI, TAG_A, "\u2060",
                                      "\u200e", "\u061c", "\u00ad"])
    def test_format_char_is_dropped_from_the_label(self, store, junk):
        h = _post({"choice_key": "A", "choice_label": "Con" + junk + "test"})
        assert h.status == 200
        assert _lines(store)[0]["choice_label"] == "Contest"

    def test_bidi_override_does_not_reach_the_log(self, store):
        h = _post({"choice_key": "A",
                   "choice_label": RLO + "egarab tsetnoc" + "\u202c"})
        assert h.status == 200
        assert _lines(store)[0]["choice_label"] == "egarab tsetnoc"

    def test_tag_smuggled_text_is_dropped(self, store):
        h = _post({"choice_key": "A",
                   "choice_label": "Push" + TAG_A + TAG_B + TAG_A})
        assert h.status == 200
        assert _lines(store)[0]["choice_label"] == "Push"

    @pytest.mark.parametrize("label", [ZWSP, BOM + ZWSP, RLO, TAG_A + TAG_B,
                                       ZWSP + " " + BOM, ZWJ, ZWNJ + " " + ZWJ,
                                       ZWJ + ZWSP])
    def test_invisible_only_label_is_400_and_not_logged(self, store, label):
        h = _post({"choice_key": "A", "choice_label": label})
        assert h.status == 400
        assert h.json()["error"] == "choice_label required"
        assert _lines(store) == []

    def test_format_char_is_dropped_from_source_tag(self, store):
        h = _post({"choice_key": "A", "choice_label": "x",
                   "source_tag": "ar" + RLO + "am" + TAG_A})
        assert h.status == 200
        assert _lines(store)[0]["source_tag"] == "aram"

    def test_invisible_only_source_tag_logs_empty(self, store):
        h = _post({"choice_key": "A", "choice_label": "x",
                   "source_tag": ZWSP + ZWJ})
        assert h.status == 200
        assert _lines(store)[0]["source_tag"] == ""

    def test_format_char_is_dropped_from_context_strings(self, store):
        ctx = {"champion": "Ja" + ZWSP + "x", "kda": RLO + "3/0/1",
               "mode_key": BOM + TAG_A}
        h = _post({"choice_key": "A", "choice_label": "x", "game_context": ctx})
        assert h.status == 200
        assert _lines(store)[0]["game_context"] == {"champion": "Jax",
                                                    "kda": "3/0/1"}

    def test_format_char_in_key_is_dropped_before_the_letter_test(self, store):
        h = _post({"choice_key": ZWSP + "b", "choice_label": "x"})
        assert h.status == 200
        assert _lines(store)[0]["choice_key"] == "B"

    def test_format_char_in_confidence_is_dropped(self, store):
        h = _post({"choice_key": "A", "choice_label": "x",
                   "confidence": "hi" + ZWSP + "gh"})
        assert h.status == 200
        assert _lines(store)[0]["confidence"] == "high"

    def test_cap_counts_visible_characters_only(self, store):
        label = ZWSP.join("x" * 80)
        h = _post({"choice_key": "A", "choice_label": label})
        assert h.status == 200
        assert _lines(store)[0]["choice_label"] == "x" * 80

    def test_scrub_unit(self):
        assert rcc._scrub(RLO + " a " + ZWSP + " b " + TAG_A) == "a b"
        assert rcc._scrub(ZWJ + " " + ZWNJ) == ""
        assert rcc._scrub("a" + ZWJ + "b") == "a" + ZWJ + "b"


# -- S144-T-2548: the key-type message ------------------------------------------

class TestKeyTypeMessage:
    @pytest.mark.parametrize("bad", [1, True, 0.5, {"a": 1}, ["A"]])
    def test_non_string_key_names_the_type_fault(self, store, bad):
        h = _post({"choice_key": bad, "choice_label": "x"})
        assert h.status == 400
        assert h.json()["error"] == "choice_key must be a string"
        assert _lines(store) == []

    def test_null_key_still_says_required(self, store):
        h = _post({"choice_key": None, "choice_label": "x"})
        assert h.status == 400
        assert h.json()["error"] == "choice_key required"
