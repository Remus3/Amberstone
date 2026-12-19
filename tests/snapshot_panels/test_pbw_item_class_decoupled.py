"""
tests/snapshot_panels/test_pbw_item_class_decoupled.py
S144-U-314 (s144 uiux): the champ-select personal best-build card
(web/js/panels/personal_build.js, web/css/panels/personal_build.css) and the
Post Game Review "Your build - graded by your career" strip
(web/js/panels/pgr_build_wpa.js, web/css/panels/pgr_build_wpa.css) no longer
share the class name .pbw-item, so neither stylesheet styles the other's
element (UI/UX program QA FUTURE (q), filed under S144-U-305).

MEASURED headless before the fix (both sheets are @imported by
web/css/dashboard.css, personal_build.css first):
- #last-match at 1920x920: every PGR item cell took the card's name rule -
  flex 1 1 auto, overflow hidden, ellipsis, nowrap, 18 px / 700 - so the
  cells could grow into the strip row's free space instead of sitting at
  their icon plus chip width.
- #champ-select at 1920x920: every card item name took the strip's cell
  rule - display flex, min-height --hit-min (42 px), gap 5 px - so each
  read-only name was a 42 px tall flex box with no control in it.

RULING: the card's name span is .pbw-row-name (personal_build.css owns it,
whole-text wrap from S144-U-305 kept); .pbw-item stays the strip's icon
cell (pgr_build_wpa.css owns it). The test reads computed styles on both
pages and pins the source split so a later sheet cannot re-couple them.

The strip's career rows are SYNTHETIC (RM-906), the same two items and
three basics test_last_match_build_wpa_contrast.py serves.
"""
import json
import re
from pathlib import Path

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

_ROOT = Path(__file__).resolve().parents[2]
_SHEET = ("*, *::before, *::after { transition: none !important;"
          " animation: none !important; }")

_ITEMS = {"ok": True, "items": [
    {"item_id": 3157, "name": "Zhonya's Hourglass", "wpa": 0.031, "n": 42},
    {"item_id": 3089, "name": "Rabadon's Deathcap", "wpa": -0.024, "n": 31},
]}
_SKILLS = {"ok": True, "items": [
    {"champion_id": 103, "skill": "Q", "wpa": 0.018, "n": 64},
    {"champion_id": 103, "skill": "W", "wpa": -0.011, "n": 22},
    {"champion_id": 103, "skill": "E", "wpa": 0.004, "n": 25},
]}

_STYLE = """(el) => {
  const cs = getComputedStyle(el);
  const r = el.getBoundingClientRect();
  return {grow: cs.flexGrow, overflow: cs.overflowX, ellipsis: cs.textOverflow,
          ws: cs.whiteSpace, display: cs.display, minH: cs.minHeight,
          gap: cs.columnGap, weight: cs.fontWeight, px: cs.fontSize,
          w: r.width, h: r.height};
}"""

_CARD = """() => {
  const b = document.getElementById('csv-personal-build');
  const st = """ + _STYLE + """;
  return {
    hidden: b.hidden,
    rows: b.querySelectorAll('.pbw-row').length,
    pbwItem: b.querySelectorAll('.pbw-item').length,
    names: [...b.querySelectorAll('.pbw-row-name')].map((e) => ({
      text: e.textContent.trim(), ...st(e)})),
  };
}"""

_STRIP = """() => {
  const host = document.getElementById('pgr-build-wpa-mount');
  const st = """ + _STYLE + """;
  const row = host.querySelector('.pbw-item-row');
  const label = row.querySelector('.pbw-strip-label');
  const cells = [...row.querySelectorAll('.pbw-item')];
  const kids = (e) => [...e.children].reduce(
    (s, k) => s + k.getBoundingClientRect().width, 0);
  return {
    hidden: host.hidden,
    rowW: row.getBoundingClientRect().width,
    labelW: label.getBoundingClientRect().width,
    rowName: host.querySelectorAll('.pbw-row-name').length,
    cells: cells.map((e) => ({content: kids(e), n: e.children.length,
                              ...st(e)})),
  };
}"""


def _page(pw_browser, mock_server):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    return ctx, page, errors


@pytest.fixture(scope="module")
def card(mock_server, pw_browser):
    ctx, page, errors = _page(pw_browser, mock_server)
    page.route("**/api/minimap-crop*",
               lambda r: r.fulfill(status=404, body=""))
    try:
        page.goto(mock_server.url + "/?ui_mock=1&mode=sr#champ-select",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_function(
            "() => document.querySelectorAll("
            "'#csv-personal-build .pbw-row').length === 5", timeout=10_000)
        page.add_style_tag(content=_SHEET)
        page.evaluate("() => document.fonts.ready")
        got = page.evaluate(_CARD)
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    return got


@pytest.fixture(scope="module")
def strip(mock_server, pw_browser):
    ctx, page, errors = _page(pw_browser, mock_server)

    def _answer(body):
        return lambda route: route.fulfill(
            status=200, content_type="application/json",
            body=json.dumps(body))

    page.route("**/api/item-wpa*", _answer(_ITEMS))
    page.route("**/api/skill-wpa*", _answer(_SKILLS))
    try:
        page.goto(mock_server.url + "/?ui_mock=1&mode=sr#last-match",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_selector(
            "#pgr-build-wpa-mount .pbw-skill-row", timeout=10_000)
        page.add_style_tag(content=_SHEET)
        page.evaluate("() => document.fonts.ready")
        got = page.evaluate(_STRIP)
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    return got


def test_card_item_names_are_not_strip_cells(card):
    assert not card["hidden"]
    # Anchor: one name per row (an empty read would pass the rest).
    assert card["rows"] == 5, card
    assert len(card["names"]) == 5, card
    assert all(n["text"] for n in card["names"]), card["names"]
    assert card["pbwItem"] == 0, card
    for n in card["names"]:
        # Not the strip's 42 px flex cell ...
        assert n["minH"] in ("auto", "0px"), n
        assert n["display"] != "flex", n
        assert n["gap"] == "normal", n
        # ... and still the card's own whole-text name (S144-U-305).
        # It holds the row's spare width, a grid column since S144-U-1054.
        assert n["w"] > 300, n
        assert n["ws"] == "normal", n
        assert n["overflow"] == "visible", n
        assert n["weight"] == "700", n
        assert n["px"] == "18px", n
        # One line of 18 px text plus no forced floor.
        assert n["h"] < 42, n


def test_strip_item_cells_are_not_card_names(strip):
    assert not strip["hidden"]
    # Anchor: the SR fixture's six final items paint six cells.
    assert len(strip["cells"]) == 6, strip
    assert strip["rowName"] == 0, strip
    for c in strip["cells"]:
        # Still the strip's own cell (pgr_build_wpa.css) ...
        assert c["display"] == "flex", c
        assert c["minH"] == "42px", c
        assert c["h"] >= 42, c
        # ... and none of the card's name rule.
        assert c["grow"] == "0", c
        assert c["overflow"] == "visible", c
        assert c["ellipsis"] == "clip", c
        assert c["ws"] == "normal", c
        assert c["weight"] == "400", c
        # The cell is its content width (icon + gap + chip), not a share
        # of the row.
        assert c["w"] <= c["content"] + 5 * max(0, c["n"] - 1) + 1, c
    total = sum(c["w"] for c in strip["cells"]) + strip["labelW"]
    assert total < strip["rowW"] - 100, strip


_CSS = _ROOT / "web" / "css"
_TOKEN = re.compile(r"\.pbw-item(?![\w-])")


def test_only_the_strip_sheet_styles_pbw_item():
    owners = sorted(
        str(p.relative_to(_ROOT)).replace("\\", "/")
        for p in _CSS.rglob("*.css")
        if _TOKEN.search(p.read_text(encoding="utf-8")))
    assert owners == ["web/css/panels/pgr_build_wpa.css"], owners
    card_css = (_CSS / "panels" / "personal_build.css").read_text(
        encoding="utf-8")
    assert ".pbw-row-name {" in card_css
    card_js = (_ROOT / "web" / "js" / "panels" / "personal_build.js"
               ).read_text(encoding="utf-8")
    assert 'class="pbw-row-name"' in card_js
    assert not re.search(r"pbw-item(?![\w-])", card_js)


_JS = _ROOT / "web" / "js"
_BARE = re.compile(r"pbw-item(?![\w-])")


def test_only_the_strip_script_names_pbw_item():
    """RM-2135: the CSS pin above reads web/css and the card's own script;
    any OTHER script that emits or selects the bare `pbw-item` class would
    reach a stale consumer of the renamed card span unseen. Census every
    script under web/js. The strip script must be found (vacuity anchor)."""
    owners = sorted(
        str(p.relative_to(_ROOT)).replace("\\", "/")
        for p in _JS.rglob("*.js")
        if _BARE.search(p.read_text(encoding="utf-8")))
    assert owners == ["web/js/panels/pgr_build_wpa.js"], owners
