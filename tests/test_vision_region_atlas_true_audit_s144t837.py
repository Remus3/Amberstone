"""core.vision_region_atlas hardening (s144 true-audit cycle 837).

One test per fault reproduced on the old code: one bad source box emptied the
whole atlas or was published as calibrated, the source file's ``_base`` was
read as a box and then ignored, a failed build could overwrite the committed
atlas, and scaling trusted whatever it was handed.
"""
from __future__ import annotations

import json
import logging

import pytest

import core.vision_region_atlas as vra

_GOOD = [10, 20, 30, 40]
_GAPS = {"minimap_fog", "augment_card_1", "augment_card_2", "augment_card_3"}
_LOGGER = "rc.vision_region_atlas"

_BAD_BOXES = {
    "null": None,
    "number": 7,
    "string": "1234",
    "dict": {"a": 1, "b": 2, "c": 3, "d": 4},
    "empty": [],
    "short": [1, 2, 3],
    "long": [1, 2, 3, 4, 5],
    "null_coord": [1, None, 3, 4],
    "string_coord": [1, "2", 3, 4],
    "bool_coord": [True, 2, 3, 4],
    "nan": [float("nan"), 2, 3, 4],
    "inf": [1, 2, float("inf"), 4],
    "huge_int": [1, 2, 10 ** 400, 4],
    "negative_x": [-1, 2, 3, 4],
    "negative_y": [1, -2, 3, 4],
    "past_right": [1, 2, 1921, 4],
    "past_bottom": [1, 2, 3, 1081],
    "inverted_x": [9, 2, 3, 4],
    "inverted_y": [1, 9, 3, 4],
    "zero_width": [3, 2, 3, 4],
    "zero_height": [1, 4, 3, 4],
}


def _src(tmp_path, obj, bom=False):
    p = tmp_path / "regions.json"
    p.write_bytes((b"\xef\xbb\xbf" if bom else b"") + json.dumps(obj).encode("ascii"))
    return p


def _build(tmp_path, obj):
    return vra.build_atlas(_src(tmp_path, obj))


# --- build: source boxes ---------------------------------------------------- #
@pytest.mark.parametrize("box", _BAD_BOXES.values(), ids=_BAD_BOXES.keys())
def test_bad_box_costs_only_its_own_field_and_is_named(tmp_path, caplog, box):
    with caplog.at_level(logging.WARNING, logger=_LOGGER):
        atlas = _build(tmp_path, {"cs": _GOOD, "broken": box})
    assert set(atlas["regions"]) == {"cs"} | _GAPS
    assert vra.calibrated_fields(atlas) == {"cs"}
    assert "broken" in caplog.text


def test_box_touching_the_frame_edges_is_kept(tmp_path):
    full = [0, 0, 1920, 1080]
    assert _build(tmp_path, {"full": full})["regions"]["full"]["rect"] == full


def test_good_source_logs_nothing(tmp_path, caplog):
    with caplog.at_level(logging.DEBUG, logger=_LOGGER):
        _build(tmp_path, {"cs": _GOOD})
    assert caplog.text == ""


@pytest.mark.parametrize("obj", [{}, {"_base": [1920, 1080]}, {"cs": None}, [1], "x", 3, None])
def test_source_without_a_usable_box_builds_nothing(tmp_path, obj):
    assert _build(tmp_path, obj) == {}


def test_bom_source_is_read(tmp_path):
    assert vra.calibrated_fields(vra.build_atlas(_src(tmp_path, {"cs": _GOOD}, bom=True))) == {"cs"}


def test_unreadable_source_is_logged(tmp_path, caplog):
    with caplog.at_level(logging.WARNING, logger=_LOGGER):
        assert vra.build_atlas(tmp_path / "absent.json") == {}
    assert "absent.json" in caplog.text


def test_unusable_path_argument_does_not_raise():
    assert vra.build_atlas(123) == {}


def test_underscore_names_are_metadata_even_when_box_shaped(tmp_path, caplog):
    with caplog.at_level(logging.WARNING, logger=_LOGGER):
        atlas = _build(tmp_path, {"_old_cs": _GOOD, "_note": "x", "cs": _GOOD})
    assert vra.calibrated_fields(atlas) == {"cs"}
    assert caplog.text == ""


def test_box_on_a_reserved_gap_name_is_reported_not_silently_lost(tmp_path, caplog):
    with caplog.at_level(logging.WARNING, logger=_LOGGER):
        atlas = _build(tmp_path, {"cs": _GOOD, "augment_card_1": _GOOD})
    assert atlas["regions"]["augment_card_1"]["calibration"] == "owed"
    assert "augment_card_1" in caplog.text


# --- build + scale: the source's own resolution ----------------------------- #
def test_source_base_sets_the_baseline_and_is_not_a_region(tmp_path):
    atlas = _build(tmp_path, {"_base": [2560, 1440], "_note": "x", "cs": [2000, 1200, 2560, 1440]})
    assert atlas["baseline"] == {"width": 2560, "height": 1440}
    assert set(atlas["regions"]) == {"cs"} | _GAPS
    assert vra.scale_region("cs", 2560, 1440, atlas) == (2000, 1200, 2560, 1440)
    assert vra.scale_region("cs", 1280, 720, atlas) == (1000, 600, 1280, 720)


@pytest.mark.parametrize("base", [None, [0, 1080], [1920], "x", [True, 1080]])
def test_bad_source_base_falls_back_and_is_logged(tmp_path, caplog, base):
    with caplog.at_level(logging.WARNING, logger=_LOGGER):
        atlas = _build(tmp_path, {"_base": base, "cs": _GOOD})
    assert atlas["baseline"] == {"width": 1920, "height": 1080}
    assert "_base" in caplog.text


# --- write: never replace a good atlas with a bad one ------------------------ #
@pytest.mark.parametrize("bad", [
    {}, None, [], [1], {"regions": {}}, {"regions": [1]}, {"schema_version": 1},
    {"regions": {"cs": {"rect": [float("nan"), 0, 1, 1]}}},
], ids=repr)
def test_write_refuses_a_bad_atlas_and_keeps_the_old_file(tmp_path, caplog, bad):
    out = tmp_path / "atlas.json"
    out.write_bytes(b'{"keep": 1}')
    with caplog.at_level(logging.WARNING, logger=_LOGGER):
        assert vra.write_atlas(bad, out) is None
    assert out.read_bytes() == b'{"keep": 1}'
    assert [p.name for p in tmp_path.iterdir()] == ["atlas.json"]
    assert "atlas.json" in caplog.text


# --- load -------------------------------------------------------------------- #
@pytest.mark.parametrize("text", ["[1]", "3", "null", '"x"', "{", ""])
def test_load_returns_a_dict_for_any_file(tmp_path, text):
    p = tmp_path / "a.json"
    p.write_text(text, encoding="ascii")
    assert vra.load_atlas(p) == {}


def test_load_reads_a_bom_file(tmp_path):
    assert vra.load_atlas(_src(tmp_path, {"regions": {}}, bom=True)) == {"regions": {}}


# --- accessors --------------------------------------------------------------- #
def test_region_is_a_dict_or_none():
    atlas = {"regions": {"a": [1, 2], "b": "x", "ok": {"rect": None}}}
    assert vra.region("a", atlas) is None
    assert vra.region("b", atlas) is None
    assert vra.region("ok", atlas) == {"rect": None}


@pytest.mark.parametrize("feeds", [["x"], {"x": 1}, 7, "", None])
def test_one_bad_feeds_does_not_blank_the_set(feeds):
    atlas = {"regions": {
        "bad": {"feeds": feeds, "api_gap": True, "calibration": "owed"},
        "ok": {"feeds": "augment_choices", "api_gap": True, "calibration": "owed"},
    }}
    assert vra.api_gap_fields(atlas) == {"augment_choices"}
    assert vra.owed_fields(atlas) == {"augment_choices"}


# --- scale ------------------------------------------------------------------- #
def _one(rect, **top):
    return {"regions": {"r": {"rect": rect, "calibration": "calibrated"}}, **top}


@pytest.mark.parametrize("box", _BAD_BOXES.values(), ids=_BAD_BOXES.keys())
def test_scale_refuses_a_bad_box(box):
    assert vra.scale_region("r", 1920, 1080, _one(box)) is None


@pytest.mark.parametrize("dim", [True, 0, -1, None, "1920", float("nan"), float("inf"), 10 ** 400])
def test_scale_refuses_a_bad_frame_size(dim):
    atlas = _one([0, 0, 1920, 1080])
    assert vra.scale_region("r", dim, 1080, atlas) is None
    assert vra.scale_region("r", 1920, dim, atlas) is None


def test_scale_refuses_a_mapping_whose_keys_look_like_a_box():
    assert vra.scale_region("r", 1920, 1080, _one({0: "a", 1: "b", 20: "c", 30: "d"})) is None


def test_scale_refuses_a_bool_baseline():
    for bad in ({"width": True, "height": 1}, {"width": 1, "height": True}):
        assert vra.scale_region("r", 1920, 1080, _one([0, 0, 1, 1], baseline=bad)) is None


def test_scale_refuses_a_box_that_rounds_to_nothing():
    assert vra.scale_region("r", 20, 1080, _one([10, 20, 30, 40])) is None
    assert vra.scale_region("r", 1920, 10, _one([10, 20, 30, 40])) is None


def test_scale_without_a_baseline_uses_1080p_but_refuses_a_bad_one():
    rect = [10, 20, 30, 40]
    assert vra.scale_region("r", 3840, 2160, _one(rect)) == (20, 40, 60, 80)
    for bad in (None, [], {}, {"width": 0, "height": 1080}, {"width": 1920}):
        assert vra.scale_region("r", 3840, 2160, _one(rect, baseline=bad)) is None, bad
