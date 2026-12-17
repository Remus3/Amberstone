"""
tests/snapshot_panels/test_tft_compbook_merged_words_s144u846.py
S144-U-846 (s144 uiux): the dashboard TFT Comp Book's expanded comp says
where else the same comp was found in words, never as a badge code.

THE DEFECT. MEASURED headless on the prior tree (?ui_mock=1&mode=tft_round
#active-match, the card reading web/data/ui_mock/tft_compbook.json). The
picked comp "op-ahri-line" (PINNED) carries `merged: ["own"]`: the
engine (tft/engine/compbook.py _merge) folded a near-identical comp from
the player's own games into it. web/js/panels/tft_comps.js painted that as
"Also matches: OWN-HISTORY" in the comp's foot, a badge code inside a
sentence. The code is the filter-chip name, so it also read as "this comp
shows under the OWN-HISTORY filter", which it does not (a row filters on
its own source only). Every other part of the foot is words ("3-star
targets: Lillia", "Trait data: Riot patch notes").

THE FIX. compBookViewModel serves merged_text as "Also found in: " plus
one phrase per folded source in book order: "your pinned comps", "your
own games", "past lobbies", "untested set-data comps" (the overlay twin's
own gloss of CLUSTER is "past lobbies"). An unknown origin is still left
out, and a comp with nothing folded in has no such line.
web/js/panels/tft_comps.test.mjs pins the pure model; this file pins what
the real page paints.

WHAT IS MEASURED (headless Chromium, 1920x920, the design baseline):
  - the recorded book: the picked comp's foot carries "Also found in: your
    own games";
  - a served copy whose picked comp folds in own, lobby and solver comps:
    "Also found in: your own games, past lobbies, untested set-data comps";
  - CONTROL: an own-history comp with nothing folded in, opened with its
    Details button: no "Also found in" line;
  - in every case no source badge code (PINNED, OWN-HISTORY, CLUSTER,
    UNTESTED) and no "Also matches" in the foot, the foot does not overflow
    its box and the page has no horizontal overflow.
"""
import copy
import json
import re
from pathlib import Path

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

_REPO = Path(__file__).resolve().parents[2]
_FIXTURE = _REPO / "web" / "data" / "ui_mock" / "tft_compbook.json"
_CARD = "#view-active-match section.tft-compbook"
_MOCK_PATH = "**/data/ui_mock/tft_compbook.json"
_PICKED = "op-ahri-line"
_PLAIN = "c-5d21e8a0b4"


def _recorded() -> dict:
    return json.loads(_FIXTURE.read_text(encoding="utf-8"))


def _comp(d: dict, comp_id: str) -> dict:
    return next(c for c in d["book"]["comps"] if c["comp_id"] == comp_id)


def _all_origins() -> dict:
    d = copy.deepcopy(_recorded())
    _comp(d, _PICKED)["merged"] = ["own", "lobby", "solver"]
    return d


# Anchors: the recorded fixture really has the defect's shape (the picked
# comp folds in an own-history comp; the control comp folds in nothing),
# so the recorded case is not vacuous and the control is a real control.
_REC = _recorded()
assert _REC["book"]["selected_comp_id"] == _PICKED
assert _comp(_REC, _PICKED)["merged"] == ["own"]
assert _comp(_REC, _PLAIN)["origin"] == "own"
assert _comp(_REC, _PLAIN)["merged"] == []

# (case, served payload maker or None, comp to read, open it first, want)
_CASES = (
    ("recorded", None, _PICKED, False, "Also found in: your own games"),
    ("all_origins", _all_origins, _PICKED, False,
     "Also found in: your own games, past lobbies, untested set-data comps"),
    ("control_plain", None, _PLAIN, True, None),
)
assert len(_CASES) == 3

_BADGE_CODES = ("PINNED", "OWN-HISTORY", "CLUSTER", "UNTESTED")

_READ = """async (compId) => {
  await document.fonts.ready;
  const card = document.querySelector("__CARD__");
  const row = card.querySelector('.tcb-row[data-comp-id="' + compId + '"]');
  const foot = row.querySelector(".tcb-foot");
  return {
    open: row.dataset.open,
    footHidden: foot.hidden,
    foot: foot.textContent,
    footOverX: foot.scrollWidth > foot.clientWidth,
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
        for case, make, comp_id, open_it, _want in _CASES:
            page = ctx.new_page()
            page.add_init_script(_WS_STUB)
            page.on("pageerror", lambda err: errors.append(str(err)))
            if make is not None:
                page.route(f"{_MOCK_PATH}", _serve(json.dumps(make())))
            page.goto(mock_server.url + "/?ui_mock=1&mode=tft_round#active-match",
                      wait_until="domcontentloaded", timeout=15_000)
            # Wait for the fetched book's rows (never a fixed sleep, never
            # the expected text, so a wrong foot fails with its own words).
            row = _CARD + ' .tcb-row[data-comp-id="' + comp_id + '"]'
            page.wait_for_selector(row, state="attached", timeout=10_000)
            if open_it:
                page.click(row + " .tcb-toggle")
                page.wait_for_function(
                    "() => document.querySelector('" + row.replace("'", "\\'")
                    + "').dataset.open === '1'", timeout=5_000)
            got[case] = page.evaluate(_READ, comp_id)
            page.close()
    finally:
        ctx.close()
    assert not errors, f"page errors: {errors[:3]}"
    return got


@pytest.mark.parametrize(("case", "want"), [(c, w) for (c, _m, _id, _o, w) in _CASES])
def test_foot_names_the_folded_sources_in_words(painted, case, want):
    got = painted[case]
    assert got["open"] == "1", got
    assert got["footHidden"] is False, got
    parts = got["foot"].split(" - ")
    found = [p for p in parts if p.startswith("Also found in")]
    if want is None:
        assert found == [], got
    else:
        assert found == [want], got


@pytest.mark.parametrize("case", [c for (c, *_rest) in _CASES])
def test_foot_carries_no_badge_code(painted, case):
    foot = painted[case]["foot"]
    assert "Also matches" not in foot, foot
    for code in _BADGE_CODES:
        assert not re.search(r"\b" + re.escape(code) + r"\b", foot), (code, foot)


@pytest.mark.parametrize("case", [c for (c, *_rest) in _CASES])
def test_foot_fits(painted, case):
    got = painted[case]
    assert not got["footOverX"], got
    assert not got["overflowX"], got
