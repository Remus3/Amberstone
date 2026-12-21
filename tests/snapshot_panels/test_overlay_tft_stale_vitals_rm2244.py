"""RM-2244: an old STAGE / LEVEL / GOLD on the overlay is held and says STALE.

A carousel hides gold and level for up to 40 s. /api/state tft_hud then serves the
last value with ``stale`` true, and the vitals cell keeps the number in the dim ink
tier with the word STALE beside it, in the type and gold of the overlay's own stale
tag. The word, not the colour, is the mark. Nothing in the widget moves.
"""
import copy

import pytest

from tests.snapshot_panels.test_overlay_tft_view import _fixture, _open, _wait_tft
from tests.snapshot_panels.test_overlay_tft_vitals_semantics import _BOXES

_KEYS = ("stage", "level", "gold")
_READ = """() => {
  const out = {};
  const title = document.querySelector('#ovt-hud .ovt-title');
  out.titleInk = getComputedStyle(title).color;
  out.headSize = getComputedStyle(title).fontSize;
  for (const c of document.querySelectorAll('#ovt-hud .ovt-cell')) {
    const v = c.querySelector('.ovt-val');
    const p = getComputedStyle(v, '::after');
    out[c.dataset.k] = {text: v.textContent, ink: getComputedStyle(v).color,
      mark: p.content, markInk: p.color, markSize: p.fontSize, caps: p.textTransform,
      clipped: v.scrollWidth > v.clientWidth};
  }
  return out;
}"""


def _state(values, stale):
    data = copy.deepcopy(_fixture("tft_overlay_feed"))
    fields = {k: {"value": v, "src": "ocr", "captured_at": 1.0, "stale": stale}
              for k, v in zip(_KEYS, values, strict=True)}
    data["tft_hud"] = {"fresh": not stale, "captured_at": 1.0, "stale_after_s": 15.0, "fields": fields}
    return data


def _look(mock_server, pw_browser, data, viewport, query):
    ctx, page, errors = _open(pw_browser, mock_server, data, viewport=viewport, query=query)
    try:
        _wait_tft(page)
        seen = page.evaluate(_READ)
        seen["boxes"] = page.evaluate(_BOXES)
        seen["aria"] = page.locator("#ovt-hud").aria_snapshot()
        assert not errors
        return seen
    finally:
        page.close()
        ctx.close()
        mock_server._store["data"] = {}


@pytest.mark.parametrize(("viewport", "query"), [
    ((1920, 1080), "?overlay=1"), ((2560, 1440), "?overlay=1&ovscale=1.333")])
def test_a_held_value_says_stale_and_moves_nothing(mock_server, pw_browser, viewport, query):
    widest = ("7-7", 10, 999)
    fresh = _look(mock_server, pw_browser, _state(widest, stale=False), viewport, query)
    held = _look(mock_server, pw_browser, _state(widest, stale=True), viewport, query)
    for key, value in zip(_KEYS, widest, strict=True):
        assert (fresh[key]["text"], fresh[key]["mark"]) == (str(value), "none")
        cell = held[key]
        assert (cell["text"], cell["mark"], cell["caps"]) == (str(value), '" stale"', "uppercase")
        assert cell["clipped"] is False, f"{key}: {value} STALE does not fit its cell"
        assert cell["ink"] != fresh[key]["ink"]
        assert (cell["markInk"], cell["markSize"]) == (held["titleInk"], held["headSize"])
        assert f"{value} stale" in held["aria"], "the mark is read with its value"
    for key in ("hp", "place", "alive"):
        assert held[key]["mark"] == "none"
    assert held["boxes"] == fresh["boxes"]


def test_past_the_hold_the_cell_is_the_plain_placeholder(mock_server, pw_browser):
    gone = _look(mock_server, pw_browser, _state((None, None, None), stale=True), (1920, 1080), "?overlay=1")
    assert [(gone[k]["text"], gone[k]["mark"]) for k in _KEYS] == [("-", "none")] * 3
