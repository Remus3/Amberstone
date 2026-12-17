"""
tests/snapshot_panels/test_tft_compbook_head_meta_s144u844.py
S144-U-844 (s144 uiux): the dashboard TFT Comp Book head names the comp
count in a word that agrees with it and the set as the game names it, and
its missing-set notice names the set once.

THE DEFECT. MEASURED headless on the prior tree (?ui_mock=1&mode=tft_round
#active-match, the card reading web/data/ui_mock/tft_compbook.json, set_id
19). web/js/panels/tft_comps.js painted the head meta as
`count + " comps" + " - set " + set_id`:
  - the recorded book read "7 comps - set 19", a lower-case "set" where
    every other surface says "Set 19" (the Post Game Review hero "TFT -
    Set 18", the comp's own note "Line from my own Set 19 games");
  - a one-comp book read "1 comps - set 19" (the overlay twin,
    web/js/lib/overlay_tft_comps.js, already says "Comp Book - 1 comp");
  - an empty book of a known set read "- - set 19", the no-data dash
    followed by the separator dash;
  - a set_not_ingested payload read "Set data missing for this set (set
    19)", "set" three times.

THE FIX. compBookViewModel serves meta_text: "<n> comp(s)" when there are
rows, then "Set <n>" when the set is known, joined by " - "; a lone "Set
<n>" for an empty book; "-" only when neither is known. The missing-set
notice reads "Set <n> data missing", and keeps the overlay twin's "Set data
missing for this set" when no live set is served. web/js/panels/
tft_comps.test.mjs pins the pure model; this file pins what the real page
paints from the recorded fixture and three served variants.

WHAT IS MEASURED (headless Chromium, 1920x920, the design baseline):
  - the recorded book: head "7 comps - Set 19";
  - a one-comp copy: head "1 comp - Set 19";
  - an empty book of set 19: head "Set 19", the list region "No comps yet";
  - a set_not_ingested payload: head "-", the list region "Set 19 data
    missing";
  - in every case no "set <digit>", no "1 comps", no "- -" in the head, the
    head stays one line at its own font size, and the page has no
    horizontal overflow.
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


def _recorded() -> dict:
    return json.loads(_FIXTURE.read_text(encoding="utf-8"))


def _one_comp() -> dict:
    d = copy.deepcopy(_recorded())
    d["book"]["comps"] = d["book"]["comps"][:1]
    return d


def _empty_book() -> dict:
    d = copy.deepcopy(_recorded())
    d["status"] = "empty"
    d["book"]["comps"] = []
    d["book"]["selected_comp_id"] = None
    return d


def _not_ingested() -> dict:
    d = copy.deepcopy(_recorded())
    d["status"] = "set_not_ingested"
    d["set_id"] = None
    d["book"] = None
    return d


# (case, served payload or None for the fixture as recorded, head, list text)
_CASES = (
    ("recorded", None, "7 comps - Set 19", None),
    ("one_comp", _one_comp, "1 comp - Set 19", None),
    ("empty_book", _empty_book, "Set 19", "No comps yet"),
    ("not_ingested", _not_ingested, "-", "Set 19 data missing"),
)

# Anchors: the fixture really is a seven-comp set 19 book, so the recorded
# case measures the shape the defect was found on, not a vacuous one.
_REC = _recorded()
assert _REC["set_id"] == 19 and len(_REC["book"]["comps"]) == 7
assert len(_CASES) == 4

_READ = """async () => {
  await document.fonts.ready;
  const card = document.querySelector("__CARD__");
  const meta = card.querySelector(".tcb-meta");
  const empty = card.querySelector(".tcb-empty");
  const cs = getComputedStyle(meta);
  const r = meta.getBoundingClientRect();
  return {
    meta: meta.textContent,
    metaLines: Math.round(r.height / parseFloat(cs.lineHeight)),
    metaFs: parseFloat(cs.fontSize),
    empty: empty && !empty.hidden ? empty.textContent : null,
    rows: card.querySelectorAll(".tcb-row").length,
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
        for case, make, _want_head, _want_list in _CASES:
            page = ctx.new_page()
            page.add_init_script(_WS_STUB)
            page.on("pageerror", lambda err: errors.append(str(err)))
            if make is not None:
                page.route(f"{_MOCK_PATH}", _serve(json.dumps(make())))
            page.goto(mock_server.url + "/?ui_mock=1&mode=tft_round#active-match",
                      wait_until="domcontentloaded", timeout=15_000)
            # Wait until the card has painted its fetched book (rows, or a
            # list-region line other than the in-flight "Comp Book
            # loading"); the head is set in that same paint. Never a fixed
            # sleep, and never on the expected text, so a wrong head fails
            # with its own words.
            page.wait_for_function(
                "() => { const c = document.querySelector('" + _CARD + "');"
                " if (!c) return false;"
                " if (c.querySelectorAll('.tcb-row').length) return true;"
                " const l = c.querySelector('.tcb-empty');"
                " return !!(l && !l.hidden && l.textContent"
                " && !/loading/i.test(l.textContent)); }",
                timeout=10_000)
            got[case] = page.evaluate(_READ)
            page.close()
    finally:
        ctx.close()
    assert not errors, f"page errors: {errors[:3]}"
    return got


@pytest.mark.parametrize(("case", "head", "listed"),
                         [(c, h, li) for (c, _m, h, li) in _CASES])
def test_head_and_list_words(painted, case, head, listed):
    got = painted[case]
    assert got["meta"] == head, got
    if listed is None:
        assert got["rows"] >= 1, got
        assert got["empty"] is None, got
    else:
        assert got["rows"] == 0, got
        assert got["empty"] == listed, got


@pytest.mark.parametrize("case", [c for (c, *_rest) in _CASES])
def test_head_never_reads_the_old_forms(painted, case):
    meta = painted[case]["meta"]
    assert not re.search(r"\bset \d", meta), meta
    assert not re.search(r"\b1 comps\b", meta), meta
    assert not meta.startswith("- -"), meta
    listed = painted[case]["empty"] or ""
    assert "for this set (set" not in listed, listed


@pytest.mark.parametrize("case", [c for (c, *_rest) in _CASES])
def test_head_fits(painted, case):
    got = painted[case]
    assert not got["overflowX"], got
    assert got["metaFs"] >= 16, got
    assert got["metaLines"] == 1, got
