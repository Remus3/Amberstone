"""
tests/snapshot_panels/test_tft_compbook_focus_tip_s144u850.py
S144-U-850 (s144 uiux): a sighted keyboard user on the dashboard TFT Comp
Book sees each row's source in words, "From past lobbies", at every row
focus stop, not only the badge code.

THE DEFECT. MEASURED headless on the prior tree (?ui_mock=1&mode=tft_round
#active-match, 1920x920, the card reading web/data/ui_mock/tft_compbook.json).
S144-U-847 put the source words in the badge `title` (mouse hover only);
S144-U-848 named them to a screen reader through aria-describedby on the
row's two buttons; S144-U-849 made the app tooltip (web/js/main.js
initTooltips) show for a :focus-visible focus, reading the nearest
[title] / [data-tt] at or above the focused control. The row's only focus
stops, Details and Select (roving tabindex), carry no tooltip words and
the badge is not their ancestor, so a keyboard focus on either painted no
tooltip at all: a sighted keyboard user read "CLUSTER" and nothing said
what it meant.

THE FIX. web/js/panels/tft_comps.js _paintRow gives both row buttons the
row's source words as data-tt (the app tooltip's own attribute: no native
title, so no second browser popup and no change to the accessible name or
description). An unknown source ("-") drops it.

WHAT IS MEASURED (headless Chromium, 1920x920, the design baseline):
  - a keyboard focus on the first row's Details shows the tooltip with that
    row's words; ArrowDown walks every row and each stop shows ITS row's
    words; Tab to the same row's Select shows the same words; all four
    codes are covered;
  - the tooltip sits under (or over) the focused button, inside the
    viewport, at or above the 16 px floor;
  - the buttons' accessible name and description are unchanged (name "Select
    comp: <label>" / "Show details for <label>", description the words) and
    neither button gains a native title;
  - a mouse hover on Select shows the same words;
  - CONTROL: a served copy whose first comp has an unknown source gives that
    row's buttons no tooltip words and its focus shows no tooltip, while the
    next row's focus shows its own;
  - no page error and no horizontal overflow.
"""
import copy
import json
from pathlib import Path

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

_REPO = Path(__file__).resolve().parents[2]
_FIXTURE = _REPO / "web" / "data" / "ui_mock" / "tft_compbook.json"
_CARD = "#view-active-match section.tft-compbook"
_MOCK_PATH = "**/data/ui_mock/tft_compbook.json"

_WORDS = {
    "PINNED": "Pinned by you",
    "OWN-HISTORY": "From your own games",
    "CLUSTER": "From past lobbies",
    "UNTESTED": "From set data, not played yet",
}


def _recorded() -> dict:
    return json.loads(_FIXTURE.read_text(encoding="utf-8"))


def _unknown_first() -> dict:
    d = copy.deepcopy(_recorded())
    first = d["book"]["comps"][0]
    first["origin"] = "bogus"
    first["source_label"] = ""
    return d


# Anchors: the recorded book carries every code, so walking it covers all
# four words and is not vacuous.
_REC = _recorded()
_CODE = {c["comp_id"]: c["source_label"] for c in _REC["book"]["comps"]}
assert set(_CODE.values()) == set(_WORDS)
assert len(_CODE) >= 4

_READ = """() => {
  const t = document.querySelector('.app-tooltip');
  const a = document.activeElement;
  const li = a && a.closest ? a.closest('.tcb-row') : null;
  const ar = a.getBoundingClientRect();
  const tr = t.getBoundingClientRect();
  return {
    shown: t.classList.contains('show'),
    text: t.textContent,
    font: parseFloat(getComputedStyle(t).fontSize),
    tip: { left: tr.left, top: tr.top, right: tr.right, bottom: tr.bottom },
    ctrl: { left: ar.left, top: ar.top, right: ar.right, bottom: ar.bottom },
    vw: innerWidth, vh: innerHeight,
    fv: a.matches(':focus-visible'),
    cls: a.className,
    row: li ? li.dataset.compId : null,
    code: li ? li.querySelector('.tcb-badge').textContent : null,
    title: a.getAttribute('title'),
    sw: document.documentElement.scrollWidth,
  };
}"""

_ROW_ORDER = """() => [...document.querySelectorAll('__CARD__ .tcb-row')]
  .filter((li) => !li.hidden).map((li) => li.dataset.compId)""".replace("__CARD__", _CARD)


def _norm(s):
    return " ".join((s or "").split())


def _row(comp_id: str) -> str:
    return _CARD + ' .tcb-row[data-comp-id="' + comp_id + '"]'


def _serve(body: str):
    """A one-argument route handler (Playwright passes the request as a
    second argument to a handler that takes two) serving `body`."""
    def handler(route):
        route.fulfill(status=200, content_type="application/json", body=body)
    return handler


def _ax(cdp, selector: str) -> dict:
    doc = cdp.send("DOM.getDocument", {"depth": 0})
    nid = cdp.send("DOM.querySelector",
                   {"nodeId": doc["root"]["nodeId"], "selector": selector})["nodeId"]
    assert nid, selector
    node = cdp.send("Accessibility.getPartialAXTree",
                    {"nodeId": nid, "fetchRelatives": False})["nodes"][0]
    return {
        "role": node.get("role", {}).get("value"),
        "name": node.get("name", {}).get("value"),
        "desc": node.get("description", {}).get("value"),
    }


def _settle(page):
    # one frame for placement, and past the focusout hide timer
    page.wait_for_timeout(120)
    return page.evaluate(_READ)


def _open(ctx, url, make):
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    if make is not None:
        page.route(f"{_MOCK_PATH}", _serve(json.dumps(make())))
    page.goto(url + "/?ui_mock=1&mode=tft_round#active-match",
              wait_until="domcontentloaded", timeout=15_000)
    page.wait_for_function(
        "() => document.querySelectorAll('" + _CARD + " .tcb-row').length === "
        + str(len(_CODE)), timeout=10_000)
    page.evaluate("() => document.fonts.ready")
    return page, errors


def _keyboard_focus(page, sel):
    # A key press makes the next script focus a keyboard focus, so it
    # matches :focus-visible exactly as a Tab stop would.
    page.keyboard.press("Shift")
    page.locator(sel).focus()


@pytest.fixture(scope="module")
def walked(mock_server, pw_browser):
    got = {}
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
    errors: list[str] = []
    try:
        # recorded book: Details of row 1, ArrowDown through every row,
        # then Tab to the last row's Select
        page, errs = _open(ctx, mock_server.url, None)
        order = page.evaluate(_ROW_ORDER)
        assert set(order) == set(_CODE), order
        _keyboard_focus(page, _row(order[0]) + " .tcb-toggle")
        stops = [_settle(page)]
        for _ in order[1:]:
            page.keyboard.press("ArrowDown")
            stops.append(_settle(page))
        page.keyboard.press("Tab")
        stops.append(_settle(page))
        got["order"] = order
        got["stops"] = stops
        cdp = ctx.new_cdp_session(page)
        got["ax"] = {cid: {cls: _ax(cdp, _row(cid) + " ." + cls)
                           for cls in ("tcb-pick", "tcb-toggle")} for cid in order}
        cdp.detach()
        # mouse hover on a Select: the same words
        page.keyboard.press("Escape")
        hover_id = next(i for i in order if _CODE[i] == "CLUSTER")
        # RM-2242: the list scrolls in its card, and a scroll hides a hover
        # tip; let the scroll that brings the row in end before the hover.
        page.locator(_row(hover_id) + " .tcb-pick").scroll_into_view_if_needed()
        page.wait_for_timeout(100)
        page.locator(_row(hover_id) + " .tcb-pick").hover()
        # read after a settle, never wait on the words, so a missing tip
        # fails its own test and not the whole fixture
        page.wait_for_timeout(300)
        got["hover"] = page.evaluate(
            "() => { const t = document.querySelector('.app-tooltip');"
            " return t.classList.contains('show') ? t.textContent : ''; }")
        got["hover_title"] = page.get_attribute(_row(hover_id) + " .tcb-pick", "title")
        errors.extend(errs)
        page.close()

        # control: the first comp's source is unknown
        page, errs = _open(ctx, mock_server.url, _unknown_first)
        order = page.evaluate(_ROW_ORDER)
        first = order[0]
        got["unknown_attrs"] = {
            cls: page.get_attribute(_row(first) + " ." + cls, "data-tt")
            for cls in ("tcb-pick", "tcb-toggle")}
        _keyboard_focus(page, _row(first) + " .tcb-toggle")
        got["unknown_stop"] = _settle(page)
        page.keyboard.press("ArrowDown")
        got["unknown_next"] = _settle(page)
        errors.extend(errs)
        page.close()
    finally:
        ctx.close()
    got["errors"] = errors
    return got


def test_every_row_focus_stop_shows_its_rows_source_words(walked):
    stops = walked["stops"]
    order = walked["order"]
    assert len(stops) == len(order) + 1
    seen = set()
    for i, s in enumerate(stops):
        cid = order[min(i, len(order) - 1)]
        cls = "tcb-pick" if i == len(order) else "tcb-toggle"
        assert s["row"] == cid and cls in s["cls"], (i, s)
        assert s["fv"], (i, s)  # anchor: a keyboard focus
        assert s["shown"], (i, s)
        assert _norm(s["text"]) == _WORDS[_CODE[cid]], (i, s)
        seen.add(_CODE[cid])
    assert seen == set(_WORDS), seen


def test_the_tip_sits_by_the_focused_button_inside_the_viewport(walked):
    for s in walked["stops"]:
        tip, ctrl = s["tip"], s["ctrl"]
        assert tip["top"] >= ctrl["bottom"] or tip["bottom"] <= ctrl["top"], s
        assert abs(tip["left"] - ctrl["left"]) <= 2 or tip["right"] >= s["vw"] - 8, s
        assert tip["left"] >= 0 and tip["top"] >= 0, s
        assert tip["right"] <= s["vw"] and tip["bottom"] <= s["vh"], s
        assert s["font"] >= 16, s
        assert s["sw"] <= s["vw"], s


def test_buttons_keep_their_name_and_description_and_gain_no_title(walked):
    for s in walked["stops"]:
        assert s["title"] is None, s
    for cid, buttons in walked["ax"].items():
        words = _WORDS[_CODE[cid]]
        assert buttons["tcb-pick"]["role"] == "button", buttons
        assert buttons["tcb-pick"]["name"].startswith(("Select comp: ", "Selected comp: ")), buttons
        assert buttons["tcb-toggle"]["name"].startswith(("Show details for ", "Hide details for ")), buttons
        for node in buttons.values():
            assert node["desc"] == words, (cid, node)
            for code in _WORDS:
                assert code not in (node["name"] or ""), (cid, node)


def test_a_mouse_hover_on_select_shows_the_same_words(walked):
    assert _norm(walked["hover"]) == "From past lobbies", walked["hover"]
    assert walked["hover_title"] is None


def test_unknown_source_row_focus_shows_no_tip(walked):
    assert walked["unknown_attrs"] == {"tcb-pick": None, "tcb-toggle": None}, walked
    s = walked["unknown_stop"]
    assert s["code"] == "-" and s["fv"], s
    assert not s["shown"], s
    n = walked["unknown_next"]
    assert n["code"] != "-" and n["shown"], n
    assert _norm(n["text"]) == _WORDS[n["code"]], n


def test_no_page_error(walked):
    assert not walked["errors"], walked["errors"][:3]
