"""
tests/snapshot_panels/test_tft_compbook_source_sr_s144u848.py
S144-U-848 (s144 uiux): every dashboard TFT Comp Book source badge says
what its code means to a screen reader and to keyboard focus, not only to
a mouse hover.

THE DEFECT. MEASURED headless on the prior tree (?ui_mock=1&mode=tft_round
#active-match, 1920x920, the card reading web/data/ui_mock/tft_compbook.json)
through the Chromium accessibility tree (CDP Accessibility.getPartialAXTree).
S144-U-847 gave each badge a `title` ("From past lobbies"), and that title
was the ONLY place the words lived: the CLUSTER badge was a generic node,
name "", description "From past lobbies". One mouse hover and the app
tooltip (web/js/main.js initTooltips) moves the title to data-tt, so the
same node went to ignored with no description at all. The row's two
buttons, Details and Select (the only keyboard stops, roving tabindex),
had no description, so focus announced "Select comp: Bodyguard 4 +
Arcanist 2" and never the source.

THE FIX. Each row header carries a visually hidden span (.tcb-src-sr)
right after the badge holding the badge's words, and the Details and
Select buttons name it in aria-describedby. An unknown source ("-") hides
the span, empties it and drops both descriptions.

WHAT IS MEASURED (headless Chromium, 1920x920, the design baseline):
  - the recorded book: every row's Select and Details buttons carry the
    accessible description of their own code's words, for all four codes;
  - the row reads the code and then its words (the ARIA snapshot);
  - the words still reach the buttons AFTER a real hover strips the badge
    title;
  - the span is drawn nowhere (clipped 1px box) and takes no header grid
    cell: the badge and both buttons share a line, the label and the
    sample sit where they did;
  - CONTROL: a served copy whose first comp has an unknown source gives
    that row's buttons no description and keeps its span hidden, while the
    other rows keep theirs;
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


# Anchors: the recorded book carries every code, so the recorded case
# covers all four words and is not vacuous; the control comp is real.
_REC = _recorded()
_CODE = {c["comp_id"]: c["source_label"] for c in _REC["book"]["comps"]}
assert set(_CODE.values()) == set(_WORDS)
_UNKNOWN_ID = _REC["book"]["comps"][0]["comp_id"]
_HOVER_ID = next(i for i, code in _CODE.items() if code == "CLUSTER")

_CASES = (("recorded", None), ("unknown_source", _unknown_first))
assert len(_CASES) == 2

_GEOM = """() => {
  const card = document.querySelector("__CARD__");
  const rect = (el) => { const r = el.getBoundingClientRect();
    return { top: r.top, bottom: r.bottom, w: r.width, h: r.height }; };
  const rows = [...card.querySelectorAll(".tcb-row")].map((li) => {
    const sr = li.querySelector(".tcb-src-sr");
    const cs = sr ? getComputedStyle(sr) : null;
    return {
      id: li.dataset.compId,
      code: li.querySelector(".tcb-badge").textContent,
      sr: sr ? { text: sr.textContent, hidden: sr.hidden, id: sr.id,
                 prev: sr.previousElementSibling.className,
                 pos: cs.position, clip: cs.clipPath, box: rect(sr) } : null,
      badge: rect(li.querySelector(".tcb-badge")),
      label: rect(li.querySelector(".tcb-label")),
      toggle: rect(li.querySelector(".tcb-toggle")),
      pick: rect(li.querySelector(".tcb-pick")),
      sub: rect(li.querySelector(".tcb-sub")),
    };
  });
  return { rows, overflowX: document.documentElement.scrollWidth > innerWidth };
}""".replace("__CARD__", _CARD)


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


def _row(comp_id: str) -> str:
    return _CARD + ' .tcb-row[data-comp-id="' + comp_id + '"]'


def _buttons(cdp) -> dict:
    return {cid: {cls: _ax(cdp, _row(cid) + " ." + cls) for cls in ("tcb-pick", "tcb-toggle")}
            for cid in _CODE}


def _serve(body: str):
    """A one-argument route handler (Playwright passes the request as a
    second argument to a handler that takes two) serving `body`."""
    def handler(route):
        route.fulfill(status=200, content_type="application/json", body=body)
    return handler


@pytest.fixture(scope="module")
def painted(mock_server, pw_browser):
    got = {}
    errors: list[str] = []
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
    try:
        for case, make in _CASES:
            page = ctx.new_page()
            page.add_init_script(_WS_STUB)
            page.on("pageerror", lambda err: errors.append(str(err)))
            if make is not None:
                page.route(f"{_MOCK_PATH}", _serve(json.dumps(make())))
            page.goto(mock_server.url + "/?ui_mock=1&mode=tft_round#active-match",
                      wait_until="domcontentloaded", timeout=15_000)
            # Wait for every fetched row (never the expected words, so a
            # wrong description fails with its own words).
            page.wait_for_function(
                "() => document.querySelectorAll('" + _CARD + " .tcb-row').length === "
                + str(len(_CODE)), timeout=10_000)
            page.evaluate("() => document.fonts.ready")
            cdp = ctx.new_cdp_session(page)
            got[case] = {"geom": page.evaluate(_GEOM), "ax": _buttons(cdp)}
            if case == "recorded":
                got["aria_row"] = page.locator(_row(_HOVER_ID) + " .tcb-top").aria_snapshot()
                # RM-2242: the list scrolls, and a scroll hides the tooltip: scroll first.
                page.locator(_row(_HOVER_ID) + " .tcb-badge").scroll_into_view_if_needed()
                page.evaluate("() => new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)))")
                page.hover(_row(_HOVER_ID) + " .tcb-badge")
                page.wait_for_function(
                    "() => document.querySelector('.app-tooltip')"
                    ".classList.contains('show')", timeout=5_000)
                got["after_hover"] = {
                    "title": page.get_attribute(_row(_HOVER_ID) + " .tcb-badge", "title"),
                    "ax": _buttons(cdp)[_HOVER_ID],
                }
            cdp.detach()
            page.close()
    finally:
        ctx.close()
    assert not errors, f"page errors: {errors[:3]}"
    return got


def test_every_row_button_is_described_by_its_source_words(painted):
    ax = painted["recorded"]["ax"]
    assert set(ax) == set(_CODE)
    for cid, buttons in ax.items():
        for cls, node in buttons.items():
            assert node["role"] == "button", (cid, cls, node)
            assert node["desc"] == _WORDS[_CODE[cid]], (cid, cls, node)
            # the name stays the action, the description carries the source
            for code in _WORDS:
                assert code not in (node["name"] or ""), (cid, cls, node)


def test_the_row_reads_the_code_then_its_words(painted):
    snap = painted["aria_row"]
    assert "CLUSTER" in snap and "From past lobbies" in snap, snap
    assert snap.index("CLUSTER") < snap.index("From past lobbies"), snap


def test_words_survive_a_hover_that_strips_the_badge_title(painted):
    after = painted["after_hover"]
    assert after["title"] is None, after  # the app tooltip took the title
    for cls, node in after["ax"].items():
        assert node["desc"] == "From past lobbies", (cls, node)


def test_words_are_drawn_nowhere_and_take_no_grid_cell(painted):
    rows = painted["recorded"]["geom"]["rows"]
    assert len(rows) == len(_CODE)
    ids = set()
    for r in rows:
        sr = r["sr"]
        assert sr is not None, r
        assert sr["text"] == _WORDS[r["code"]], r
        assert sr["hidden"] is False and sr["prev"] == "tcb-badge", r
        assert sr["pos"] == "absolute" and sr["clip"] == "inset(50%)", r
        assert sr["box"]["w"] <= 1 and sr["box"]["h"] <= 1, r
        ids.add(sr["id"])
        # the span takes no grid cell: the badge and both buttons still share
        # the first line (a card under 600 px gives the label its own line
        # below them, s189 S3), the label never rises above the badge, and
        # the sample stays under the label
        mids = [(b["top"] + b["bottom"]) / 2
                for b in (r["badge"], r["toggle"], r["pick"])]
        assert max(mids) - min(mids) <= 4, r
        assert r["label"]["top"] >= r["badge"]["top"] - 1, r
        assert r["sub"]["top"] >= r["label"]["bottom"] - 1, r
    assert len(ids) == len(rows), ids


def test_unknown_source_row_has_no_description(painted):
    got = painted["unknown_source"]
    rows = {r["id"]: r for r in got["geom"]["rows"]}
    odd = rows[_UNKNOWN_ID]
    assert odd["code"] == "-", odd
    assert odd["sr"]["hidden"] is True and odd["sr"]["text"] == "", odd
    for cls, node in got["ax"][_UNKNOWN_ID].items():
        assert node["desc"] is None, (cls, node)
    for cid, buttons in got["ax"].items():
        if cid == _UNKNOWN_ID:
            continue
        for cls, node in buttons.items():
            assert node["desc"] == _WORDS[_CODE[cid]], (cid, cls, node)


@pytest.mark.parametrize("case", [c for (c, _m) in _CASES])
def test_no_horizontal_overflow(painted, case):
    assert not painted[case]["geom"]["overflowX"], painted[case]["geom"]
