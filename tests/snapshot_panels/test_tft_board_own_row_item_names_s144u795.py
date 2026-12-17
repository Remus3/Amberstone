"""
tests/snapshot_panels/test_tft_board_own_row_item_names_s144u795.py
The TFT Active Match BOARD paints every item name the producer serves
whole (s144 lane uiux, S144-U-795).

S144-U-795 lets a DA_ item id read its own set-data row, the game's name
(tft/tft_standalone.py clean_item_name; tests/test_tft_item_own_row_s144u795
pins the producer). The longest served name became "Armor and Magic Resist
Booster" (30 chars), but the dashboard chip cut every item name at 28
(web/js/panels/active_match.js _amTftBoard, `_amText(i, 28)`), so it painted
"Armor and Magic Resist Boost". The item line wraps and is never clamped
(S144-U-290), so the clip now equals the producer's own cap (40): no name
the producer serves is cut by the panel.

Contract pinned here:
  - the chip's item clip is at least the producer's cap;
  - a board whose items are the three longest served DA_ names, beside the
    two recorded EOG names the ruling restored ("Ravager Emblem",
    "Flickerblades"), paints each name exactly as served, whole, at 16 px,
    and the 1920x920 page geometry does not move.

Drive path: /?ui_mock=1&mode=tft_round#active-match with the round row's
board replaced through page.route (helpers shared with
test_tft_board_item_lines.py).
"""
import json
import re
from pathlib import Path

from tests.snapshot_panels.test_tft_board_item_lines import (
    _assert_baseline_geometry,
    _assert_whole,
    _board,
    _measure,
)
from tft import tft_standalone as ts

_ROOT = Path(__file__).resolve().parents[2]
_AM_JS = _ROOT / "web" / "js" / "panels" / "active_match.js"
_CDRAGON = _ROOT / "data" / "meta" / "tft_set18_cdragon.json"


def _longest_served_da_names(n: int) -> list[str]:
    items = json.loads(_CDRAGON.read_text(encoding="utf-8"))["items"]
    names = {ts.clean_item_name(it.get("apiName")) for it in items
             if str(it.get("apiName", "")).startswith("DA_")}
    return sorted(names, key=lambda s: (-len(s), s))[:n]


def test_chip_item_clip_covers_the_producer_cap():
    m = re.search(r"\.map\(\(i\) => _amText\(i, (\d+)\)\)",
                  _AM_JS.read_text(encoding="utf-8"))
    assert m, "board chip item clip not found in active_match.js"
    assert int(m.group(1)) >= ts._ITEM_NAME_MAX, m.group(1)


def test_longest_served_names_paint_whole(mock_server, pw_browser):
    longest = _longest_served_da_names(3)
    assert len(longest[0]) > 28, longest  # the case the old clip cut
    restored = [ts.clean_item_name("DA_18_EmblemSlayer"),
                ts.clean_item_name("DA_Artifact_NavoriFlickerblade")]
    assert restored == ["Ravager Emblem", "Flickerblades"], restored
    m, _ = _measure(pw_browser, mock_server, 1920, 920,
                    _board(lambda i: longest if i == 0 else restored))
    texts = [u["text"] for u in m["units"]]
    assert texts[0] == " / ".join(longest), texts[0]
    assert texts[1:] == [" / ".join(restored)] * 9, texts
    for u in m["units"]:
        _assert_whole(u, "1920x920 own-row board")
    _assert_baseline_geometry(m)
