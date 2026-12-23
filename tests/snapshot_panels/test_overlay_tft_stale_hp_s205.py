"""TFT-2 (s205): the overlay's HP cell shows the screen's HP, marked when it is old.

The HP is the widest type of the vitals grid, so the word STALE has to be seen to
fit beside a three-digit HP, and to move nothing.
"""
import copy

import pytest

from tests.snapshot_panels.test_overlay_tft_stale_vitals_rm2244 import _look
from tests.snapshot_panels.test_overlay_tft_view import _fixture


def _state(value, stale):
    data = copy.deepcopy(_fixture("tft_overlay_feed"))
    data["tft_hud"] = {"fresh": not stale, "captured_at": 1.0, "stale_after_s": 15.0, "fields": {
        "hp": {"value": value, "src": "ocr", "captured_at": 1.0, "stale": stale}}}
    return data


@pytest.mark.parametrize(("viewport", "query"), [
    ((1920, 1080), "?overlay=1"), ((2560, 1440), "?overlay=1&ovscale=1.333")])
def test_an_old_screen_hp_says_stale_and_fits_its_cell(mock_server, pw_browser, viewport, query):
    fresh = _look(mock_server, pw_browser, _state(100, stale=False), viewport, query)
    held = _look(mock_server, pw_browser, _state(100, stale=True), viewport, query)
    assert (fresh["hp"]["text"], fresh["hp"]["mark"]) == ("100", "none")
    assert (held["hp"]["text"], held["hp"]["mark"]) == ("100", '" stale"')
    assert held["hp"]["clipped"] is False
    assert "100 stale" in held["aria"]
    assert held["boxes"] == fresh["boxes"]
