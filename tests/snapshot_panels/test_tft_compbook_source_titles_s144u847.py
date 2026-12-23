"""
tests/snapshot_panels/test_tft_compbook_source_titles_s144u847.py
S144-U-847 (s144 uiux): every dashboard TFT Comp Book source badge says
what its code means in words when hovered.

THE DEFECT. MEASURED headless on the prior tree (?ui_mock=1&mode=tft_round
#active-match, the card reading web/data/ui_mock/tft_compbook.json). Each
comp row leads with a source badge painted as a bare code: PINNED,
OWN-HISTORY, CLUSTER or UNTESTED (web/js/panels/tft_comps.js _paintRow).
The badge carried no title, the card no legend, and nothing on the page
said that CLUSTER means "seen in past lobbies" or UNTESTED "built from set
data, never played". The foot already says the folded sources in words
(S144-U-846); the badge, the first thing on every row, did not. The
source filter chips (lobby / post phase only; the dashboard mounts the
card in phase "match", so they stay hidden here) had the same gap.

THE FIX. compBookViewModel serves each row a source_title ("Pinned by
you", "From your own games", "From past lobbies", "From set data, not
played yet") and each filter chip a title ("Show only comps from past
lobbies", or "No comps from past lobbies" when its count is 0; the All
chip "Show every comp"). The badge and chip text stays the code. The
app-wide tooltip (web/js/main.js initTooltips) shows a `title` on hover.
web/js/panels/tft_comps.test.mjs pins the model and the chip paint; this
file pins what the real page paints.

WHAT IS MEASURED (headless Chromium, 1920x920, the design baseline):
  - the recorded book: every row's badge title is the words for its own
    code, for all four codes (the recorded book carries each one);
  - no badge title repeats a code, and the badge text is still the code;
  - CONTROL: a served copy whose first comp has an unknown source paints
    the "-" badge with no title;
  - a real hover on the CLUSTER badge shows the app tooltip reading "From
    past lobbies", inside the viewport;
  - the filter chips are hidden in this phase (the chip titles are the
    node test's), and the page has no horizontal overflow.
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
assert {c["source_label"] for c in _REC["book"]["comps"]} == set(_WORDS)
_UNKNOWN_ID = _REC["book"]["comps"][0]["comp_id"]

_CASES = (("recorded", None), ("unknown_source", _unknown_first))
_HOVER_ID = next(c["comp_id"] for c in _REC["book"]["comps"]
                 if c["source_label"] == "CLUSTER")
assert len(_CASES) == 2

_TIP = """() => {
  const t = document.querySelector(".app-tooltip");
  const r = t.getBoundingClientRect();
  return {
    shown: t.classList.contains("show"),
    text: t.textContent,
    inView: r.left >= 0 && r.top >= 0 && r.right <= innerWidth && r.bottom <= innerHeight,
  };
}"""

_READ = """async () => {
  await document.fonts.ready;
  const card = document.querySelector("__CARD__");
  const rows = [...card.querySelectorAll(".tcb-row")].map((li) => {
    const b = li.querySelector(".tcb-badge");
    return {
      id: li.dataset.compId,
      code: b.textContent,
      src: b.getAttribute("data-src"),
      title: b.getAttribute("title"),
      tt: b.getAttribute("data-tt"),
    };
  });
  const chips = card.querySelector(".tcb-chips");
  return {
    rows,
    chipsHidden: chips.hidden,
    overflowX: document.documentElement.scrollWidth > innerWidth,
  };
}""".replace("__CARD__", _CARD)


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
            # Wait for every fetched row (never the expected title, so a
            # wrong title fails with its own words).
            n = len(_REC["book"]["comps"])
            page.wait_for_function(
                "() => document.querySelectorAll('" + _CARD + " .tcb-row').length === "
                + str(n), timeout=10_000)
            got[case] = page.evaluate(_READ)
            if case == "recorded":
                badge = (_CARD + ' .tcb-row[data-comp-id="' + _HOVER_ID
                         + '"] .tcb-badge')
                # RM-2242: the list scrolls, and a scroll hides the tooltip: scroll first.
                page.locator(badge).scroll_into_view_if_needed()
                page.evaluate("() => new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)))")
                page.hover(badge)
                page.wait_for_function(
                    "() => document.querySelector('.app-tooltip')"
                    ".classList.contains('show')", timeout=5_000)
                page.wait_for_timeout(100)  # one frame for place()
                got["hover"] = page.evaluate(_TIP)
            page.close()
    finally:
        ctx.close()
    assert not errors, f"page errors: {errors[:3]}"
    return got


def test_every_badge_title_names_its_code_in_words(painted):
    rows = painted["recorded"]["rows"]
    assert len(rows) == len(_REC["book"]["comps"])
    assert {r["code"] for r in rows} == set(_WORDS)
    for r in rows:
        assert r["code"] == r["src"], r
        # never hovered, so the app tooltip has not moved title to data-tt
        assert r["tt"] is None, r
        assert r["title"] == _WORDS[r["code"]], r
        for code in _WORDS:
            assert code not in r["title"], r


def test_hovered_badge_shows_its_words_in_the_app_tooltip(painted):
    tip = painted["hover"]
    assert tip["shown"] is True, tip
    assert tip["text"] == "From past lobbies", tip
    assert tip["inView"] is True, tip


def test_unknown_source_badge_has_no_title(painted):
    rows = {r["id"]: r for r in painted["unknown_source"]["rows"]}
    odd = rows[_UNKNOWN_ID]
    assert odd["code"] == "-", odd
    assert odd["title"] is None, odd
    others = [r for r in rows.values() if r["id"] != _UNKNOWN_ID]
    assert others and all(r["title"] == _WORDS[r["code"]] for r in others), others


@pytest.mark.parametrize("case", [c for (c, _m) in _CASES])
def test_chips_hidden_in_match_phase_and_no_overflow(painted, case):
    got = painted[case]
    assert got["chipsHidden"] is True, got
    assert not got["overflowX"], got
