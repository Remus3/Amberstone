"""s144 true-audit of core/vision_tesseract.py: slow-field age, cooldown text.

Only Tesseract, the region table and the clock are replaced. pytesseract itself is
a stand-in module, because CI does not install it.
"""
from __future__ import annotations

import base64
import io
import itertools
import sys
import warnings
from types import SimpleNamespace

import pytest
from PIL import Image

from core import vision_tesseract as vt

BOX = [0, 0, 10, 10]


def _frame() -> str:
    buf = io.BytesIO()
    Image.new("RGB", (1920, 1080)).save(buf, "PNG")
    return base64.b64encode(buf.getvalue()).decode("ascii")


@pytest.fixture
def ocr(monkeypatch):
    """A fake screen: ``screen`` is what OCR reads, ``reads`` what it was asked."""
    rig = {"screen": {"timer": "31:00", "gold": 500}, "reads": [], "now": 1000.0}

    def parse(name, _crop):
        rig["reads"].append(name)
        return rig["screen"].get(name)

    monkeypatch.setattr(vt, "_ensure_tesseract", lambda: None)
    monkeypatch.setattr(vt, "_region_table",
                        lambda: ({"timer": BOX, "gold": BOX}, (1920, 1080)))
    monkeypatch.setattr(vt, "_parse_field", parse)
    monkeypatch.setattr(vt, "_slow_cache", {})
    monkeypatch.setattr(vt, "_DROP_FIELDS", set())
    monkeypatch.setattr(vt, "_slow_tick_counter", itertools.count())
    monkeypatch.setattr(vt.time, "monotonic", lambda: rig["now"])
    return rig


def test_a_new_game_does_not_get_the_last_games_timer(ocr):
    assert vt.read_fast_fields(_frame(), ["timer"]) == {"timer": "31:00"}
    ocr["now"] += 120.0
    ocr["screen"]["timer"] = "0:05"
    assert vt.read_fast_fields(_frame(), ["timer"]) == {"timer": "0:05"}


def test_an_expired_value_is_not_served_when_the_reread_fails(ocr):
    vt.read_fast_fields(_frame(), ["timer"])
    ocr["now"] += 120.0
    ocr["screen"]["timer"] = None
    assert vt.read_fast_fields(_frame(), ["timer"]) == {}


@pytest.mark.parametrize(("age", "reads"), [(0.0, 1), (vt._SLOW_MAX_AGE_S - 0.01, 1),
                                            (vt._SLOW_MAX_AGE_S, 2)])
def test_the_age_limit_decides_between_cache_and_read(ocr, age, reads):
    vt.read_fast_fields(_frame(), ["timer"])
    ocr["now"] += age
    assert vt.read_fast_fields(_frame(), ["timer"]) == {"timer": "31:00"}
    assert ocr["reads"].count("timer") == reads


def test_serving_from_the_cache_does_not_renew_its_age(ocr):
    vt.read_fast_fields(_frame(), ["timer"])
    for _ in range(3):
        ocr["now"] += vt._SLOW_MAX_AGE_S * 0.4
        vt.read_fast_fields(_frame(), ["timer"])
    assert ocr["reads"].count("timer") == 2


def test_a_first_request_on_a_skip_tick_is_read(ocr):
    vt.read_fast_fields(_frame(), ["gold"])
    assert vt.read_fast_fields(_frame(), ["timer"]) == {"timer": "31:00"}


def test_a_failed_read_is_not_retried_on_every_call(ocr):
    ocr["screen"]["timer"] = None
    for _ in range(vt._SLOW_MODULO):
        assert vt.read_fast_fields(_frame(), ["timer"]) == {}
    assert ocr["reads"].count("timer") == 1
    vt.read_fast_fields(_frame(), ["timer"])
    assert ocr["reads"].count("timer") == 2


def test_a_field_list_given_as_one_name_reads_that_field(ocr):
    assert vt.read_fast_fields(_frame(), "gold") == {"gold": 500}


@pytest.mark.parametrize("fields", [None, [], ""])
def test_no_field_named_reads_every_region(ocr, fields):
    assert vt.read_fast_fields(_frame(), fields) == {"timer": "31:00", "gold": 500}


def test_a_repeated_field_is_read_once(ocr):
    assert vt.read_fast_fields(_frame(), ["gold", "gold"]) == {"gold": 500}
    assert ocr["reads"] == ["gold"]


@pytest.mark.parametrize(("text", "expected"), [
    ("1.2.3", None), ("1..2", None), ("12.5", 12.5), ("4.7", 4.7), ("12", 12.0),
    ("12.", 12.0), ("..12", None), (".5", 0.5), (".5.", 0.5), ("1.2.", 1.2),
    ("1.2.3.", None), ("1 2", 12.0),
    ("", None), ("...", None), ("1000", None), ("999", 999.0)])
def test_a_cooldown_with_two_points_is_not_run_together(monkeypatch, text, expected):
    monkeypatch.setitem(sys.modules, "pytesseract",
                        SimpleNamespace(image_to_string=lambda *_a, **_k: text))
    assert vt._ocr_cooldown(Image.new("RGB", (5, 5))) == expected


@pytest.mark.parametrize(("lit", "value", "expected"), [
    (0, 255, False), (2, 255, False), (3, 255, True), (3, 180, False), (3, 181, True)])
def test_text_signal_counts_bright_pixels_without_deprecated_calls(lit, value, expected):
    img = Image.new("L", (10, 10))
    for x in range(lit):
        img.putpixel((x, 0), value)
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        assert vt._has_text_signal(img) is expected


def test_text_signal_of_an_empty_crop_is_false():
    assert vt._has_text_signal(Image.new("L", (0, 0))) is False
