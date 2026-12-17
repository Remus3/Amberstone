"""kit_synergy.item_vector says what it does with lifesteal (S144-P-1200).

Since the module was added (f6c2b4f786, WP-C1) the ``item_vector`` docstring
said lifesteal "is stashed on the entry as ``_lifesteal``". Nothing ever did
that: ``item_vector`` returns a dict keyed by ``AXES`` alone and never writes
to the resolved items.json entry, and ``anti_synergy_penalty`` reads the stat
itself through ``_item_lifesteal``. ``_lifesteal`` is no name in the tree
outside that sentence. A reader looking for the stash found nothing, and a
writer trusting it could have added one to the shared ``_load_items()`` cache.

These tests pin the behaviour the docstring now states, and the docstring
itself, with synthetic entry dicts (``_resolve_item`` uses a dict as-is), so
no items.json snapshot is read.
"""
from __future__ import annotations

import copy

import core.build_planner.kit_synergy as ks

_LIFESTEAL = 0.1
_LS_ENTRY = {"stats": {"FlatPhysicalDamageMod": 40.0, "PercentLifeStealMod": _LIFESTEAL}}
_NO_LS_ENTRY = {"stats": {"FlatPhysicalDamageMod": 40.0}}


def test_item_vector_keys_are_the_axes_alone_for_a_lifesteal_item():
    vec = ks.item_vector(copy.deepcopy(_LS_ENTRY))
    assert set(vec) == set(ks.AXES)
    assert "_lifesteal" not in vec
    assert vec["AD"] > 0  # the entry was really projected, not skipped


def test_item_vector_never_writes_to_the_entry():
    entry = copy.deepcopy(_LS_ENTRY)
    ks.item_vector(entry)
    assert entry == _LS_ENTRY


def test_lifesteal_reaches_the_anti_synergy_through_item_lifesteal():
    assert ks._item_lifesteal(_LS_ENTRY) == _LIFESTEAL
    assert ks._item_lifesteal(_NO_LS_ENTRY) == 0.0
    with_ls = ks.anti_synergy_penalty(copy.deepcopy(_LS_ENTRY), "Ornn", has_autos=False)
    without = ks.anti_synergy_penalty(copy.deepcopy(_NO_LS_ENTRY), "Ornn", has_autos=False)
    assert with_ls - without == ks._LIFESTEAL_NOAUTO_PENALTY * _LIFESTEAL
    # A champ that autos (and whose kit traits do not say otherwise) takes no
    # lifesteal dock.
    assert not ks.champ_kit_traits("Ornn").get("no_autos")
    with_ls = ks.anti_synergy_penalty(copy.deepcopy(_LS_ENTRY), "Ornn", has_autos=True)
    without = ks.anti_synergy_penalty(copy.deepcopy(_NO_LS_ENTRY), "Ornn", has_autos=True)
    assert with_ls == without


def test_item_vector_docstring_names_the_real_lifesteal_reader():
    doc = ks.item_vector.__doc__ or ""
    assert "_item_lifesteal" in doc
    assert "anti_synergy_penalty" in doc
    assert "stashed" not in doc
    assert "``_lifesteal``" not in doc
