"""S144-Q-482 (S144-Q-236 residue): a cached comp-coverage profile follows
the champion facts it was derived from, not only the ability rows.

``core/comp_coverage.py`` ``_profile_for`` cached a champion's cover / vuln
profile tagged with the ability rows (``champion_abilities.json``) it was
derived from, and served it while those rows were the ones in use. But half
of a profile comes from the DDragon champion record ``_lookup`` returns
(``core/aram_comp_verdict.py`` champion index): attack range, damage lean,
frontline tags and the defense rating. Since S144-Q-236 that index is
rebuilt on its own when ``current.txt`` names another patch, and the ability
rows are rebuilt on their own as well. When the champion index rebuilt but
the ability rows did not (the new patch's ``champion_abilities.json``
missing, unreadable, or held by the failure backoff, so the old rows are
served), every cached profile kept the OLD patch's champion facts for the
process lifetime, because its rows tag still matched.

Now an entry is tagged with BOTH inputs, the ability rows and the champion
record, by identity, and is served only while each is the one in use.

Synthetic champions only (RM-906); no live ports.
"""
from __future__ import annotations

import json

import pytest

from core import aram_comp_verdict as cv
from core import comp_coverage as cc
from core.failed_load_gate import DEFAULT_RETRY_AFTER_S

_A = "92.1.1"
_B = "92.2.1"


def _champ(name, *, cid=None, rng=125, attack=7, magic=2, defense=7,
           tags=("Fighter",)):
    return {
        "id": cid or name,
        "name": name,
        "stats": {"attackrange": rng},
        "info": {"attack": attack, "magic": magic, "defense": defense},
        "tags": list(tags),
    }


# Patch A: Vexqq is a melee AD fighter. Patch B: Vexqq is reworked into a
# squishy ranged mage. Ability rows exist for patch A only.
# Nuvqq's DDragon id (NuvqqPrime) differs from its display name, like
# MonkeyKing / Wukong.
_DATA_A = {"Vexqq": _champ("Vexqq"),
           "NuvqqPrime": _champ("Nuvqq", cid="NuvqqPrime")}
_DATA_B = {"Vexqq": _champ("Vexqq", rng=550, attack=2, magic=9, defense=2,
                           tags=("Mage",))}
_ROWS_A = {"data": {"Vexqq": {"Q": [{"damage_type": "PHYSICAL"}]}}}


def _plant_champions(root, patch, data):
    pdir = root / patch
    pdir.mkdir(parents=True, exist_ok=True)
    (pdir / "champions.json").write_text(
        json.dumps({"data": data}), encoding="utf-8")


def _point(root, token):
    (root / "current.txt").write_text(token, encoding="utf-8")


@pytest.fixture
def ds(tmp_path, monkeypatch):
    """One tmp DS dir both modules read: champions.json for A and B,
    champion_abilities.json for A only, current.txt naming A."""
    root = tmp_path / "ds"
    root.mkdir()
    _plant_champions(root, _A, _DATA_A)
    _plant_champions(root, _B, _DATA_B)
    (root / _A / "champion_abilities.json").write_text(
        json.dumps(_ROWS_A), encoding="utf-8")
    _point(root, _A)
    # cc._resolve_patch IS cv._resolve_patch, which reads cv._DS_DATA_DIR at
    # call time, so one pointer drives both loaders.
    monkeypatch.setattr(cv, "_DS_DATA_DIR", root)
    monkeypatch.setattr(cc, "_DS_DATA_DIR", root)
    cv._reset_cache()
    cc._reset_cache()
    cc._AB_GATE.retry_after_s = 0.0
    yield root
    cc._reset_cache()
    cv._reset_cache()
    cc._AB_GATE.retry_after_s = DEFAULT_RETRY_AFTER_S


def _profile(name="Vexqq"):
    return cc.champion_profile(name)


# --------------------------------------------------------------------------
# the defect: champion index flipped, ability rows kept
# --------------------------------------------------------------------------

def test_profile_follows_a_champion_flip_while_ability_rows_are_kept(ds):
    before = _profile()
    assert "ad" in before["cover"] and "frontline" in before["cover"]
    rows = cc._abilities()
    _point(ds, _B)
    after = _profile()
    # The ability rebuild for B failed (no file), so the A rows are served...
    assert cc._abilities() is rows
    assert cc._ab_built[0] == _A
    # ...while the champion index moved to B, and the profile follows it.
    assert cv._stat_range(cv._lookup("Vexqq")) == 550
    assert "ap" in after["cover"]
    assert "ad" not in after["cover"]
    assert "frontline" not in after["cover"]
    assert "weak_to_burst" in after["vuln"]


def test_team_coverage_follows_a_champion_flip_while_rows_are_kept(ds):
    before = cc.compute_team_coverage(["Vexqq"])
    _point(ds, _B)
    after = cc.compute_team_coverage(["Vexqq"])
    assert before != after


def test_profile_follows_a_new_champion_record_with_the_same_rows(ds,
                                                                  monkeypatch):
    # Unit form: same ability rows object, another champion record.
    old = _champ("Vexqq")
    new = _champ("Vexqq", rng=550, attack=2, magic=9, defense=2,
                 tags=("Mage",))
    current = {"champ": old}
    monkeypatch.setattr(cc, "_lookup", lambda _name: current["champ"])
    rows = cc._abilities()
    assert "ad" in _profile()["cover"]
    current["champ"] = new
    assert cc._abilities() is rows
    assert "ap" in _profile()["cover"]
    current["champ"] = old
    assert "ad" in _profile()["cover"]


def test_champion_flip_back_rebuilds_again(ds):
    assert "ad" in _profile()["cover"]
    _point(ds, _B)
    assert "ap" in _profile()["cover"]
    _point(ds, _A)
    assert "ad" in _profile()["cover"]


# --------------------------------------------------------------------------
# no needless work, and the cache shape
# --------------------------------------------------------------------------

def _count_derives(monkeypatch) -> list:
    derives: list = []
    real = cc._derive

    def counting(champ):
        derives.append(champ.get("id"))
        return real(champ)

    monkeypatch.setattr(cc, "_derive", counting)
    return derives


def test_profile_is_reused_while_both_inputs_are_unchanged(ds, monkeypatch):
    _profile()
    derives = _count_derives(monkeypatch)
    for _ in range(4):
        _profile()
    assert derives == []
    _point(ds, _B)
    _profile()
    _profile()
    assert derives == ["Vexqq"]


def test_entry_is_tagged_with_rows_and_champion_record(ds):
    _profile()
    rows_tag, champ_tag, _profile_value = cc._PROFILE_CACHE["Vexqq"]
    assert rows_tag is cc._abilities()
    assert champ_tag is cv._lookup("Vexqq")


def test_an_alias_lookup_reuses_the_same_entry(ds, monkeypatch):
    # The DDragon id and the display name resolve to one record object, so
    # an alias spelling does not thrash the entry.
    assert cv._lookup("Nuvqq") is cv._lookup("NuvqqPrime")
    _profile("Nuvqq")
    derives = _count_derives(monkeypatch)
    _profile("NuvqqPrime")
    _profile("Nuvqq")
    assert derives == []


def test_first_load_failure_is_still_not_cached(ds):
    (ds / _A / "champion_abilities.json").unlink()
    assert cc._abilities() is None
    assert _profile() is not None
    assert cc._PROFILE_CACHE == {}


def test_module_docstring_states_the_champion_tag():
    doc = cc.__doc__ or ""
    assert "S144-Q-482" in doc
