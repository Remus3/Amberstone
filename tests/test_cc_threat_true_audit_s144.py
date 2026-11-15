"""s144 true-audit of core/cc_threat.py (S144-T-1642..1645).

The module docstring promises a score that "can never be WRONG - only
conservative" and an input path that "never raises". Four ways that broke:

* S144-T-1642: a name outside the champion-name charset folded onto a
  curated key - the Kelvin sign U+212A lowercases to an ASCII 'k', so
  "\\u212aennen" scored as Kennen, and a zero-width space or markup inside a
  name was stripped away ("Le\\u200bona" read as Leona). A spoofed roster
  entry fired the C6 tenacity chip.
* S144-T-1643: one champion under its two Riot names (display "Wukong" and
  DDragon id "MonkeyKing"; "Nunu & Willump" and "Nunu") counted as two
  distinct hard-CC champions, 5.0, so ONE champion cleared CC_CUT.
* S144-T-1644: a str subclass whose lower() raises, or a list subclass
  whose __iter__ raises, escaped compute_cc_score; names are now read by
  their stored content and capped at _CHAMP_NAME_MAX like core/heal_threat.
* S144-T-1645: no guard tied the curated keys to real champions, so a typo
  key would be silently dead; every key now resolves to a champion name or
  id in the current DDragon champions.json.

ASCII only - use " - " for a clause break (repo hard rule).
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

import core.cc_threat as cc

_ROOT = Path(__file__).resolve().parent.parent


# --- S144-T-1642: only champion-name characters can match ------------------

@pytest.mark.parametrize("name", [
    "\u212aennen",          # Kelvin sign lowercases to ASCII 'k'
    "Le\u200bona",          # zero-width space inside the name
    "Leo<>na",              # markup characters stripped by the old norm
    "Leo\x00na",            # NUL inside the name
    "Leo\nna",              # newline inside the name
    "\u0130relia",          # dotted capital I lowercases to i + U+0307
    "Leona\u00ad",          # soft hyphen
    "Le-ona",               # hyphen splits the word
    "Le_ona",               # underscore
])
def test_non_name_characters_never_match(name: str) -> None:
    assert cc.compute_cc_score([name]) == 0.0
    assert cc.compute_cc_score([name, "Malphite"]) == 2.5


@pytest.mark.parametrize("name", [
    "Leona", "leona", "LEONA", "  Leona  ", "Cho'Gath", "Jarvan IV",
    "Nunu & Willump", "Xin Zhao", "Kennen",
    # DDragon ids, the shape an id-keyed payload carries
    "MonkeyKing", "Nunu", "JarvanIV", "Chogath", "XinZhao",
])
def test_real_display_names_still_match(name: str) -> None:
    assert cc.compute_cc_score([name]) == 2.5


# --- S144-T-1643: one champion under two Riot names counts once ------------

@pytest.mark.parametrize("pair", [
    ("Wukong", "MonkeyKing"),
    ("MonkeyKing", "Wukong"),
    ("Nunu & Willump", "Nunu"),
    ("Nunu", "Nunu & Willump"),
])
def test_alias_pair_is_one_champion(pair: tuple[str, str]) -> None:
    assert cc.compute_cc_score(list(pair)) == 2.5
    assert cc.compute_cc_score([*pair, "Leona"]) == 5.0


def test_matched_keys_are_canonical() -> None:
    assert cc._matched_hard_cc_champs(["MonkeyKing", "Nunu"]) == [
        "wukong", "nunuwillump"]


# --- S144-T-1644: never raises, bounded name length ------------------------

class _RaisingStr(str):
    __slots__ = ()

    def lower(self):  # noqa: D401 - test double
        raise RuntimeError("lower")

    def strip(self, *_a):
        raise RuntimeError("strip")


class _RaisingList(list):
    def __iter__(self):
        raise RuntimeError("iter")


def test_str_subclass_read_by_value() -> None:
    assert cc.compute_cc_score([_RaisingStr("Leona"), "Malphite"]) == 5.0


def test_list_subclass_read_by_stored_content() -> None:
    assert cc.compute_cc_score(_RaisingList(["Leona", "Malphite"])) == 5.0


def test_overlong_name_is_junk() -> None:
    assert cc._CHAMP_NAME_MAX == 64
    padded = "Leona" + " " * (cc._CHAMP_NAME_MAX + 1)
    assert cc.compute_cc_score([padded]) == 0.0
    assert cc.compute_cc_score(["x" * 10_000_000, "Leona"]) == 2.5


@pytest.mark.parametrize("junk", [
    None, 5, 2.5, float("nan"), b"Leona", bytearray(b"Leona"), ["Leona"],
    {"name": "Leona"}, object(),
])
def test_junk_entry_is_skipped(junk: object) -> None:
    assert cc.compute_cc_score([junk, "Leona"]) == 2.5


@pytest.mark.parametrize("comp", [
    None, "Leona", ("Leona", "Malphite"), {"Leona"}, 7, b"Leona",
])
def test_non_list_comp_scores_zero(comp: object) -> None:
    assert cc.compute_cc_score(comp) == 0.0


def test_self_containing_list_does_not_raise() -> None:
    comp: list = ["Leona"]
    comp.append(comp)
    assert cc.compute_cc_score(comp) == 2.5


# --- S144-T-1645: curated keys resolve to real champions -------------------

def _current_champions() -> dict:
    patch = (_ROOT / "data" / "daemon_slayer" / "current.txt").read_text(
        encoding="ascii").strip()
    path = _ROOT / "data" / "daemon_slayer" / patch / "champions.json"
    data = json.loads(path.read_text(encoding="utf-8"))["data"]
    assert isinstance(data, dict) and len(data) > 100, path
    return data


def test_every_curated_key_is_a_current_champion() -> None:
    known: set[str] = set()
    for row in _current_champions().values():
        for field in ("id", "name"):
            key = cc._norm_champ(row[field])
            assert key, (field, row[field])
            known.add(cc._ALIASES.get(key, key))
    dead = sorted(cc._HARD_CC_CHAMPIONS - known)
    assert dead == [], f"curated hard-CC keys match no champion: {dead}"


def test_every_current_name_and_id_is_accepted_by_the_charset() -> None:
    for row in _current_champions().values():
        for field in ("id", "name"):
            assert cc._norm_champ(row[field]), (field, row[field])


def test_aliases_target_curated_keys_and_are_not_curated_themselves() -> None:
    for alias, target in cc._ALIASES.items():
        assert target in cc._HARD_CC_CHAMPIONS, (alias, target)
        assert alias not in cc._HARD_CC_CHAMPIONS, alias
