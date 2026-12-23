"""The XP text "4/56" was read as 41/56 (TFT-2, s205).

Tesseract returned "4156": it had read the "/" as a 1, and that splits on a
maximum of the set. Ten of 677 recorded frames had it, all at 4/56. The "/"
is the only glyph of the XP text that leans, so the crop itself says where it is.
Synthetic crops only: no Tesseract, no frame file.
"""
from __future__ import annotations

import pytest
from PIL import Image, ImageDraw

from tft.cv import ocr_fields as of
from tft.cv.layout import Layout
from tft.cv.profile import load_profile

SIZE = (2560, 1440)


class _Engine:
    def __init__(self, xp, level="7"):
        self.answers = {"xp": xp, "level": level}

    def read(self, img, *, field, allowlist="", psm=7):
        return self.answers.get(field, "")


def _frame(prof, shapes, size=SIZE):
    """A frame whose XP text is ``shapes``: "/" leans, "#" is an upright digit."""
    img = Image.new("RGB", size, (0, 0, 0))
    draw, k = ImageDraw.Draw(img), size[0] / 2560
    left, top, _right, bottom = prof.box("level", size)
    draw.rectangle((left + 6 * k, top + 8 * k, left + 14 * k, bottom - 8 * k), fill=(240, 240, 240))
    left, top, _right, bottom = prof.box("xp", size)
    y0, y1, x = (top + bottom) / 2 - 11 * k, (top + bottom) / 2 + 11 * k, left + 8 * k
    for shape in shapes:
        if shape == "/":
            draw.line((x, y1, x + 6 * k, y0), fill=(240, 240, 240), width=max(1, round(3 * k)))
            x += 15 * k
        else:
            draw.rectangle((x, y0, x + 8 * k, y1), fill=(240, 240, 240))
            x += 15 * k
    return img


def _read(text, shapes, level="7", size=SIZE, **more):
    prof = load_profile()
    fr = of.read_frame(_frame(prof, shapes, size), profile=prof, engine=_Engine(text, level),
                       layout=Layout(panels=dict.fromkeys(prof.panels, True)), workers=1,
                       fields=("level", "xp"), vocab=of.Vocab(), set_number=18, **more)
    xp = fr.fields["xp_cur"]
    return (fr.value("xp_cur"), fr.value("xp_max")) if xp.present else xp.reason


@pytest.mark.parametrize("size", [SIZE, (1920, 1080), (1280, 720)])
def test_a_slash_read_as_a_one_is_put_back(size):
    assert _read("4156", "#/##", size=size) == (4, 56)


def test_a_real_41_is_kept():
    assert _read("4156", "##/##") == (41, 56)  # the "/" was lost, not misread
    assert _read("41/56", "##/##") == (41, 56)


def test_a_read_refused_before_is_answered():
    # "4110" splits on no maximum of the set; seen on eight recorded frames
    assert _read("4110", "#/##", level="4") == (4, 10)


def test_without_a_leaning_glyph_the_two_readings_are_not_told_apart():
    assert _read("4156", "####") == "separator_unclear"
    assert _read("3456", "####") == (34, 56)  # no 1 before the maximum: one reading


def test_a_restored_separator_is_trusted_less_than_a_read_one():
    prof = load_profile()

    def conf(text):
        fr = of.read_frame(_frame(prof, "#/##"), profile=prof, engine=_Engine(text), workers=1,
                           layout=Layout(panels=dict.fromkeys(prof.panels, True)),
                           fields=("xp",), vocab=of.Vocab(), set_number=18)
        return fr.fields["xp_cur"].conf
    assert conf("4156") < conf("4/56") == pytest.approx(of.FIELD_CONF["xp"])


@pytest.mark.parametrize(("text", "leans", "want"), [
    ("4156", [0.0, 0.21, 0.0, 0.0], "4/56"),
    ("456", [0.0, 0.21, 0.0, 0.0], "4/56"),
    ("4/56", [0.0, 0.0, 0.0, 0.0], "4/56"),
    ("4756", [0.0, 0.14, 0.0, 0.0], "4756"),  # a 7 leans too, by less
    ("4156", [0.0, 0.21, 0.21, 0.0], "4156"),
    ("4156", [0.21, 0.0, 0.0, 0.0], "4156"),
    ("4156", [0.0, 0.0, 0.0, 0.21], "4156"),
    ("56", [0.0, 0.21, 0.0, 0.0], "56"),
    ("", [0.0, 0.21, 0.0], ""),
    ("4156", [], "4156"),
])
def test_restore_slash(text, leans, want):
    assert of.restore_slash(text, leans) == want


def test_a_maximum_of_another_level_is_refused():
    assert _read("6/8", "#/##", level="8") == "xp_not_of_level"  # seen on one recorded 2/68
    assert _read("6/66", "#/##", level="8") == (6, 66)  # the opener that takes 2 off
    assert _read("0/2", "#/#", level="2") == (0, 2)


@pytest.mark.parametrize(("xp", "level", "last", "want"), [
    ((41, 56), 7, (7, 4, 56), None),  # nine purchases and a round: possible
    ((4, 56), 7, (7, 4, 56), None),
    ((2, 56), 7, (7, 4, 56), "xp_went_back"),
    ((2, 68), 8, (7, 50, 56), None),  # a level-up starts again
    ((2, 68), 9, (8, 66, 68), None),  # and 8 and 9 have the same maximum
    ((30, 68), 9, (7, 4, 56), None),
    ((60, 68), 8, (9, 2, 68), "xp_went_back"),
    ((4, 54), 7, (7, 2, 56), "xp_went_back"),  # one game has one maximum a level
    ((4, 56), 6, None, "xp_not_of_level"),
    ((4, 56), None, (8, 2, 68), None),  # no level, nothing to check against
    ((5, 5), 10, None, None),
])
def test_xp_beside_the_level_and_the_read_before(xp, level, last, want):
    assert of.xp_problem(xp, level, last, 18) == want


def test_a_set_without_an_xp_table_checks_only_the_read_before():
    assert of.xp_problem((4, 84), 9, None, 16) is None
    assert of.xp_problem((4, 84), 9, (9, 8, 84), 16) == "xp_went_back"


def test_read_frame_checks_against_the_read_it_is_given():
    assert _read("4/56", "#/##", last_xp=(7, 6, 56)) == "xp_went_back"
    assert _read("40/56", "##/##", last_xp=(7, 4, 56)) == (40, 56)
