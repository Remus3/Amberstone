"""True-audit regressions for core.arena_target_rule.target_priority (s144t471).

The kill-order line is the ``target_priority`` field of the deterministic
Arena block (core/arena_deterministic_coach.py ``_safe_target``), fed by
dashboard/_deterministic_coaching.py from Live Client ``championName``
strings, and read back by core/arena_coach_shadow.py ``_rule_pick``
(``^Kill (.+?) first(?:\\s|$)``). Each test names the weakness it pins:

* S144-T-1751 - the opponent names were stripped but the frontline names
  were not, so a padded or differently-cased classification turned a tank
  into the "squishy threat" kill target.
* S144-T-1752 - a control character or an embedded newline / tab in a
  name reached the overlay line verbatim (the clamp returned the text
  unchanged when it was under budget), splitting the line and blanking
  the shadow's rule pick.
* S144-T-1753 - the 12-word clamp cut the TEMPLATE, not the name: a long
  name dropped "first" (the shadow then read no pick) and a single huge
  token was never bounded in characters.
* S144-T-1754 - a bare str frontline collection was iterated per
  character instead of degrading to an empty set like a bare str
  opponent list does.
"""
from __future__ import annotations

from core.arena_coach_shadow import _rule_pick
from core.arena_target_rule import target_priority


# --- S144-T-1751: one normalisation for both sides of the comparison -----

def test_padded_frontline_name_still_classifies_the_tank() -> None:
    out = target_priority(["Malphite", "Jinx"], {"Malphite "})
    assert out.startswith("Kill Jinx first")


def test_padded_opponent_name_matches_an_unpadded_frontline_name() -> None:
    out = target_priority([" Malphite ", "Jinx"], {"Malphite"})
    assert out.startswith("Kill Jinx first")


def test_frontline_match_ignores_case() -> None:
    out = target_priority(["Malphite", "Jinx"], ["malphite"])
    assert out.startswith("Kill Jinx first")


def test_all_frontline_after_normalisation_names_the_first() -> None:
    out = target_priority(["Ornn ", "Malphite"], ["ORNN", " malphite"])
    assert out == "Kill Ornn first - no squishy target"


# --- S144-T-1752: no control character or line break reaches the line ----

def test_embedded_newline_is_collapsed_and_rule_pick_survives() -> None:
    out = target_priority(["Miss\nFortune"], set())
    assert "\n" not in out
    assert out.startswith("Kill Miss Fortune first")
    assert _rule_pick(out) == "Miss Fortune"


def test_tabs_and_runs_of_spaces_collapse_to_one_space() -> None:
    out = target_priority(["Lee\t  Sin"], set())
    assert out == "Kill Lee Sin first - squishy threat; tanks last"


def test_control_characters_are_dropped() -> None:
    out = target_priority(["Ji\x00nx\x1b"], set())
    assert out.isprintable()
    assert "\x00" not in out and "\x1b" not in out


def test_control_only_name_is_skipped_like_a_blank_one() -> None:
    out = target_priority(["\x00\x07", "Jinx"], set())
    assert out.startswith("Kill Jinx first")
    assert target_priority(["\x00", "\x1b\r\n"], set()) == ""


# --- S144-T-1753: the name is trimmed, the template never is --------------

def test_long_multi_word_name_keeps_the_whole_template() -> None:
    name = "a b c d e f g h i j k l m"
    out = target_priority([name], set())
    assert out.endswith(" first - squishy threat; tanks last")
    assert len(out.split()) <= 12
    assert _rule_pick(out) != ""


def test_long_multi_word_name_keeps_the_no_squishy_template() -> None:
    name = "a b c d e f g h i j k l m"
    out = target_priority([name], [name])
    assert out.endswith(" first - no squishy target")
    assert len(out.split()) <= 12


def test_single_huge_token_is_bounded_in_characters() -> None:
    out = target_priority(["X" * 10000], set())
    assert out.startswith("Kill X")
    assert out.endswith(" first - squishy threat; tanks last")
    assert len(out) <= 80


def test_real_three_word_name_is_untouched() -> None:
    out = target_priority(["Nunu & Willump"], set())
    assert out == "Kill Nunu & Willump first - squishy threat; tanks last"


def test_trimmed_names_still_match_frontline_entries() -> None:
    name = "Y" * 500
    out = target_priority([name, "Jinx"], {name})
    assert out.startswith("Kill Jinx first")


# --- S144-T-1754: a bare str frontline collection is malformed -------------

def test_bare_str_frontline_degrades_to_empty_set() -> None:
    # Iterating "J" per character would classify the opponent "J" as
    # frontline; a bare str is malformed, so nobody is frontline.
    out = target_priority(["J", "Kayle"], "J")
    assert out.startswith("Kill J first")
    assert "squishy threat" in out


def test_bytes_frontline_degrades_to_empty_set() -> None:
    out = target_priority(["Malphite", "Jinx"], b"Malphite")
    assert out.startswith("Kill Malphite first")
