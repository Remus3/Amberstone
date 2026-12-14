"""s144 true-audit second pass on core/game_window.py (S144-T-2667..2668).

The module promises "Every function is fail-soft: an error is 'no window'
and the caller keeps the full-screen grab", and plan_crop's docstring
promises None for a junk client. Two holes, measured at HEAD e879d89b3e:

- S144-T-2667: plan_crop accepted any Python int as a coordinate, but a
  Win32 rect is four 32-bit LONGs. A coordinate past that range raised
  OverflowError ("int too large to convert to float") out of the visible-
  fraction division, and a 2**40-wide client was planned as "fullscreen".
  Coordinates outside the LONG range are now junk: None.
- S144-T-2668: crop_to_plan read any truthy plan with ``.get`` and cut with
  whatever ``bbox`` it carried, so a non-dict plan raised AttributeError and
  a missing / junk / inverted bbox raised out of ``img.crop``. Anything but a
  windowed dict whose bbox is a valid rect now returns ``img`` unchanged.

No test reads the operator's real windows; the image is a stub that records
its crop calls.
"""
from __future__ import annotations

import pytest

from core import game_window as gw

SCREEN = (0, 0, 2560, 1440)
LONG_MIN, LONG_MAX = -(2 ** 31), 2 ** 31 - 1


class _Img:
    def __init__(self):
        self.crops = []

    def crop(self, box):
        self.crops.append(box)
        return ("cropped", box)


@pytest.mark.parametrize("client", [
    (0, 0, 10 ** 200, 10 ** 200),
    (0, 0, 2 ** 40, 2 ** 40),
    (-(2 ** 31) - 1, 0, 1280, 720),
    (0, 0, 2 ** 31, 720),
])
def test_plan_refuses_coordinates_outside_win32_long(client):
    assert gw.plan_crop(client, SCREEN) is None


def test_plan_refuses_screen_outside_win32_long():
    assert gw.plan_crop((0, 0, 1280, 720), (0, 0, 10 ** 200, 1440)) is None


def test_plan_keeps_the_full_long_range():
    # the extreme in-range rect still covers the screen: fullscreen
    client = (LONG_MIN, LONG_MIN, LONG_MAX, LONG_MAX)
    assert gw.plan_crop(client, SCREEN) == {"mode": "fullscreen"}
    plan = gw.plan_crop((1283, 673, 2563, 1393), SCREEN)
    assert plan["mode"] == "windowed" and plan["bbox"] == (1283, 673, 2563, 1393)


@pytest.mark.parametrize("plan", [
    True, 1, "windowed", ["windowed"], ("windowed", (0, 0, 10, 10)),
])
def test_crop_to_plan_non_dict_plan_keeps_img(plan):
    img = _Img()
    assert gw.crop_to_plan(img, plan) is img
    assert img.crops == []


@pytest.mark.parametrize("bbox", [
    None, "junk", (0, 0, 10), (0, 0, 10, 10, 10), (0, 0, "a", 10),
    (10, 10, 0, 0), (0, 0, 0, 10), (True, 0, 10, 10), (0.0, 0, 10, 10),
    (0, 0, 10 ** 200, 10),
])
def test_crop_to_plan_junk_bbox_keeps_img(bbox):
    img = _Img()
    assert gw.crop_to_plan(img, {"mode": "windowed", "bbox": bbox}) is img
    assert img.crops == []


def test_crop_to_plan_missing_bbox_keeps_img():
    img = _Img()
    assert gw.crop_to_plan(img, {"mode": "windowed"}) is img
    assert img.crops == []


def test_crop_to_plan_valid_windowed_plan_still_crops():
    img = _Img()
    out = gw.crop_to_plan(img, {"mode": "windowed", "bbox": [-8, -4, 1272, 716]})
    assert out == ("cropped", (-8, -4, 1272, 716))
    assert img.crops == [(-8, -4, 1272, 716)]
