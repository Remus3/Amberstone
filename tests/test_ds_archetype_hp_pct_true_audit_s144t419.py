"""s144 true-audit cycle 419 - core/ds_archetype_hp_pct.py (S144-T-1453).

``archetype_target_current_hp_pct`` documents "a None / empty /
unrecognized string resolves to 1.0" (the seam's identity default), but it
normalised with ``(archetype or "").strip().lower()``, so:

* any TRUTHY non-str (an int, a float, True, a list, a dict, a Mock) raised
  AttributeError instead of falling back to the identity default 1.0;
* a str SUBCLASS answered through its own ``strip()`` - an override could
  turn a "tank" into 0.5, or raise out of the resolver.

The fix normalises through the base ``str.strip`` / ``str.lower``
descriptors: they accept only a real str (subclasses included, read by
value) and raise TypeError for anything else, which resolves to 1.0.
Characterization tests pin every documented label so the rewrite cannot move
an in-domain answer.
"""
from __future__ import annotations

from unittest import mock

import pytest

import core.ds_archetype_hp_pct as mod
from core.ds_archetype_hp_pct import archetype_target_current_hp_pct

_SUSTAINED_LABELS = ("carry", "dps", "adc", "marksman", "bruiser", "fighter",
                     "juggernaut", "skirmisher")
_IDENTITY_LABELS = ("assassin", "mage", "burst", "tank", "enchanter",
                    "support", "", "   ", "unknown", "carry s", "car ry")


# --- characterization: the in-domain answers the rewrite must keep ---------

@pytest.mark.parametrize("label", _SUSTAINED_LABELS)
def test_sustained_label_is_half(label):
    assert archetype_target_current_hp_pct(label) == 0.5


@pytest.mark.parametrize("label", _IDENTITY_LABELS)
def test_identity_label_is_one(label):
    assert archetype_target_current_hp_pct(label) == 1.0


@pytest.mark.parametrize("label", ["Bruiser", "  CARRY  ", "\tAdc\n",
                                   "\u3000marksman\u00a0"])
def test_case_and_whitespace_insensitive(label):
    assert archetype_target_current_hp_pct(label) == 0.5


def test_none_is_one():
    assert archetype_target_current_hp_pct(None) == 1.0


def test_sustained_set_is_exactly_the_documented_labels():
    assert frozenset(_SUSTAINED_LABELS) == mod._SUSTAINED


@pytest.mark.parametrize("label", sorted(mod._SUSTAINED))
def test_module_docstring_names_every_sustained_label(label):
    # The module docstring's SUSTAINED bullet used to omit "dps".
    assert label in mod.__doc__


@pytest.mark.parametrize("label", list(_SUSTAINED_LABELS) + ["tank", None, 5])
def test_result_is_a_real_float(label):
    assert type(archetype_target_current_hp_pct(label)) is float


# --- F1: a truthy non-str must resolve to the identity default ------------

_NON_STR = [
    5, -1, 1.5, float("nan"), float("inf"), True, [1], ["carry"],
    {"archetype": "carry"}, ("carry",), {"carry"}, object(),
    b"carry", bytearray(b"carry"), memoryview(b"carry"),
    mock.Mock(), mock.MagicMock(), mock.Mock(spec=str),
    mock.MagicMock(spec=str),
]


@pytest.mark.parametrize("value", _NON_STR,
                         ids=[f"{i}-{type(v).__name__}"
                              for i, v in enumerate(_NON_STR)])
def test_non_str_resolves_to_one_never_raises(value):
    assert archetype_target_current_hp_pct(value) == 1.0


def test_class_spoofing_str_resolves_to_one():
    class Liar:
        __class__ = property(lambda self: str)  # isinstance(x, str) is True

        def strip(self):
            return "carry"

    liar = Liar()
    assert isinstance(liar, str)
    assert archetype_target_current_hp_pct(liar) == 1.0


# --- F2: a str subclass is read by value, never through its overrides ------

def test_str_subclass_strip_override_cannot_flip_the_answer():
    class Lying(str):
        __slots__ = ()

        def strip(self, *args):
            return "carry"

    assert archetype_target_current_hp_pct(Lying("tank")) == 1.0
    assert archetype_target_current_hp_pct(Lying(" CARRY ")) == 0.5


def test_str_subclass_raising_overrides_do_not_escape():
    class Hostile(str):
        __slots__ = ()

        def strip(self, *args):
            raise RuntimeError("strip")

        def lower(self):
            raise RuntimeError("lower")

        def __bool__(self):
            raise RuntimeError("bool")

    assert archetype_target_current_hp_pct(Hostile("bruiser")) == 0.5
    assert archetype_target_current_hp_pct(Hostile("mage")) == 1.0


def test_str_subclass_hash_and_eq_overrides_are_not_consulted():
    class Weird(str):
        __slots__ = ()

        def __hash__(self):
            raise RuntimeError("hash")

        def __eq__(self, other):
            raise RuntimeError("eq")

    assert archetype_target_current_hp_pct(Weird("fighter")) == 0.5
    assert archetype_target_current_hp_pct(Weird("support")) == 1.0
