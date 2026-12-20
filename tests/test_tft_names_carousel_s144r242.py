"""S144-R-242: a runtime set extract keeps the fact that its set has carousels.

The coach prompt says "Carousel" only when the set's augment text names carousel
rounds. A runtime extract (tft/setdata_cache.py) stores no Riot text (RM-925),
so a set that only has one was always labelled "Pick". The builders now store
the fact as `_names_carousel: true`, never the text, and the prompt reads it.
Hand-written rows on a tmp root; no network.
"""
from __future__ import annotations

import json

import pytest

from tests._module_view import bind_urlopen
from tft import setdata_cache, tft_prompt, tft_set

KEY = "_names_carousel"
NAMES_IT = "Gain 4 gold after each Carousel round."
OTHER = "Gain 4 gold after each round."
TEXT_KEYS = {"desc", "description"}


@pytest.fixture(autouse=True)
def _isolated(monkeypatch, tmp_path):
    monkeypatch.delenv(tft_set.ENV_PIN, raising=False)
    monkeypatch.delenv(tft_set.SETDATA_DIR_ENV, raising=False)
    tft_set.clear_live_set()

    def _no_net(*_a, **_k):
        raise AssertionError("network used in a fixture-only test")

    monkeypatch.setattr(setdata_cache, "_default_fetch", _no_net)
    bind_urlopen(monkeypatch, setdata_cache, _no_net)
    yield
    tft_set.clear_live_set()


def _ddragon(text: object) -> dict:
    return setdata_cache.from_ddragon(
        {"version": "16.23.1", "data": {
            "DA_A19": {"id": "DA_A19", "name": "Alpha", "cost": 1, "tier": 1}}},
        {"data": {"DA_T19": {"id": "DA_T19", "name": "Fae"}}},
        {"data": {"DA_Blue": {"id": "DA_Blue", "name": "Blue Buff"}}},
        {"data": {"DA_Plain": {"id": "DA_Plain", "name": "Plain", "description": OTHER},
                  "DA_Aug": {"id": "DA_Aug", "name": "Aug", "description": text}}},
        19,
    )


def _cdragon(text: object, *, item_text: str = OTHER, unlisted_text: str = OTHER) -> dict:
    out = setdata_cache.from_cdragon_raw({
        "sets": {"19": {
            "name": "Set19",
            "champions": [{"apiName": "A", "name": "Alpha", "cost": 1, "traits": ["Fae"]}],
            "traits": [{"apiName": "T", "name": "Fae", "effects": [{"minUnits": 2}]}]}},
        "setData": [{"mutator": "TFTSet19", "number": 19, "items": ["I"], "augments": ["G"]}],
        "items": [
            {"apiName": "I", "name": "Item", "desc": item_text, "composition": []},
            {"apiName": "G", "name": "Aug", "desc": text, "isAugment": True},
            {"apiName": "OLD", "name": "Old", "desc": unlisted_text, "isAugment": True}],
    }, 19)
    assert out is not None
    return out


BUILDERS = pytest.mark.parametrize("build", [_ddragon, _cdragon], ids=["ddragon", "cdragon"])


def _write(root, extract: dict, meta: dict | None = None) -> None:
    path = tft_set.runtime_path(extract["_set"], root)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(json.dumps(extract).encode("ascii"))
    if meta is not None:
        mp = tft_set.meta_path(extract["_set"], pbe=False, root=root)
        mp.parent.mkdir(parents=True, exist_ok=True)
        mp.write_bytes(json.dumps(meta).encode("ascii"))


def _keys(value: object) -> set:
    if isinstance(value, dict):
        return set(value).union(*map(_keys, value.values()))
    if isinstance(value, list):
        return set().union(*map(_keys, value))
    return set()


# -- the fact is stored, the text is not ------------------------------------------

@BUILDERS
def test_the_extract_stores_the_fact_and_never_the_text(build):
    out = build(NAMES_IT)
    assert out[KEY] is True
    assert not _keys(out) & TEXT_KEYS
    assert NAMES_IT not in json.dumps(out)


@BUILDERS
@pytest.mark.parametrize("text", [OTHER, "", None, 5, []])
def test_without_such_text_the_key_is_absent(build, text):
    assert KEY not in build(text)


def test_only_the_sets_own_augments_count():
    # an item, or an augment the set does not list, says nothing about the set
    assert KEY not in _cdragon(OTHER, item_text=NAMES_IT)
    assert KEY not in _cdragon(OTHER, unlisted_text=NAMES_IT)


# -- the fact survives the gap fills ----------------------------------------------

def _notes() -> dict:
    return {"_set": 19, "_origin": setdata_cache.PATCHNOTES_ORIGIN,
            "units": [{"name": "Alpha", "traits": ["Fae"]}],
            "traits": [{"name": "Fae", "breakpoints": [2, 4]}]}


DONOR = {"_set": 18, "items": [{"apiName": "DA_Blue", "composition": ["C1", "C2"]}]}


def test_the_gap_fills_keep_the_key():
    noted = setdata_cache.overlay_patchnotes(_ddragon(NAMES_IT), _notes())
    assert noted["units"][0]["traits"] == ["Fae"]
    assert noted[KEY] is True
    borrowed = setdata_cache.borrow_recipes(noted, DONOR, 18)
    assert borrowed["items"][0]["composition"] == ["C1", "C2"]
    assert borrowed[KEY] is True


@pytest.mark.parametrize(("text", "kept"), [(NAMES_IT, True), (OTHER, None)])
def test_reapply_keeps_the_key_and_never_invents_it(tmp_path, text, kept):
    _write(tmp_path, _ddragon(text))
    notes = tft_set.setdata_dir(tmp_path) / setdata_cache.PATCHNOTES_NAME.format(n=19)
    notes.write_bytes(json.dumps(_notes()).encode("ascii"))
    res = setdata_cache.reapply(19, root=tmp_path)
    assert res["path"] and res["error"] is None
    doc = json.loads(tft_set.runtime_path(19, tmp_path).read_bytes())
    assert doc["_overlays"] == [setdata_cache.PATCHNOTES_ORIGIN]
    assert doc.get(KEY) is kept


# -- the prompt reads it ----------------------------------------------------------

@BUILDERS
def test_the_prompt_says_the_set_has_carousels(tmp_path, build):
    _write(tmp_path, build(NAMES_IT))
    assert tft_prompt.set_profile(19, root=tmp_path).pick_label == tft_prompt.PICK_CAROUSEL
    text = tft_prompt.build_system_prompt(19, root=tmp_path)
    assert "\nCarousel: this set's augment text names carousel rounds." in text
    assert f"\nCarousel: {tft_prompt._PICK_DESC[tft_prompt.PICK_CAROUSEL]}\n" in text


@BUILDERS
def test_a_set_without_the_fact_keeps_the_neutral_label(tmp_path, build):
    _write(tmp_path, build(OTHER))
    assert tft_prompt.set_profile(19, root=tmp_path).pick_label == tft_prompt.PICK_GENERIC
    assert "carousel" not in tft_prompt.build_system_prompt(19, root=tmp_path).lower()


@pytest.mark.parametrize("value", [False, None, 1, "true", [True]])
def test_only_a_json_true_counts(tmp_path, value):
    _write(tmp_path, {**_ddragon(OTHER), KEY: value})
    assert tft_prompt.set_profile(19, root=tmp_path).carousel is False


def test_a_full_roster_prompt_stays_under_the_cap(tmp_path):
    doc = _ddragon(NAMES_IT)
    doc["units"] = [{"apiName": f"U{i}", "name": f"Longunitname {i}", "cost": i % 5 + 1,
                     "traits": [], "shop": i % 9 != 0} for i in range(120)]
    doc["unit_costs"] = {u["name"]: u["cost"] for u in doc["units"]}
    doc["traits"] = [{"apiName": f"T{i}", "name": f"Longtraitname {i}",
                      "breakpoints": [2, 4, 6]} for i in range(60)]
    _write(tmp_path, doc)
    text = tft_prompt.build_system_prompt(19, root=tmp_path)
    assert "Carousel: this set's augment text" in text and " more" in text
    assert len(text) <= tft_prompt.MAX_PROMPT_CHARS


def test_a_gods_set_still_gets_the_god_pick(tmp_path):
    _write(tmp_path, _ddragon(NAMES_IT),
           {"_patch_notes_19.1": {"carousel": "REMOVED", "realm_of_gods": "gods"}})
    prof = tft_prompt.set_profile(19, root=tmp_path)
    assert prof.carousel is True and prof.pick_label == tft_prompt.PICK_GODS


def test_the_tracked_set_18_file_still_reads_its_text():
    doc = tft_set.load_json_file(tft_set.cdragon_path(18))
    assert doc["augments"] and KEY not in doc
    assert tft_prompt.set_profile(18).pick_label == tft_prompt.PICK_CAROUSEL
