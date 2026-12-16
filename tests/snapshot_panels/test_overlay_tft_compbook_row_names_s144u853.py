"""
tests/snapshot_panels/test_overlay_tft_compbook_row_names_s144u853.py
S144-U-853 (s144 uiux): every in-game TFT Comp Book row (the overlay twin
of the dashboard card S144-U-850 fixed) says its source in words to a
screen reader, "from past lobbies", never the badge code.

THE DEFECT. MEASURED headless on the prior tree (?ui_mock=1&mode=tft&overlay=1,
1920x1080, the overlay ACTIVE, web/data/ui_mock/tft_compbook.json):
web/js/lib/overlay_tft_comps.js _paintRow named each ACTIVE list row - the
card's only focus stops, a <button> per comp - with
"<label>, <SOURCE CODE>[, inferred], <sample>", so a Tab user heard
"Bodyguard 4 + Arcanist 2, CLUSTER, 9 games, avg place 3.9" and
"KDA 6, UNTESTED, UNTESTED": the code is a badge name (a screen reader
spells OWN-HISTORY as "own dash history"), and nothing on the row said what
CLUSTER or UNTESTED meant. A comp with no readable sample put a lone "-"
in the name.

THE FIX. The row name reads "<label>, <source in words>[, inferred][,
<sample>]" with the dashboard's own glosses (tft_comps.js SOURCE_GLOSS):
PINNED "pinned by you", OWN-HISTORY "from your own games", CLUSTER "from
past lobbies", UNTESTED "from set data, not played yet". An UNTESTED row
adds no sample (its sample IS the code), and a "-" sample adds no segment.
The badge text the eye reads stays the code.

WHAT IS MEASURED (headless Chromium, the painted ACTIVE rows):
  - the fixture paints a row for every source (anchor: an empty list or a
    missing source would make the loops vacuous);
  - each row's aria-label starts with its painted label, holds its source
    words, holds no source code and no "-" segment;
  - a measured row still ends with its painted sample (S144-U-835 holds).
"""
import json
import re
from pathlib import Path

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

_REPO = Path(__file__).resolve().parents[2]
_BOOK = json.loads((_REPO / "web/data/ui_mock/tft_compbook.json").read_text(encoding="utf-8"))
_PLANNER = ".ovx-widget[data-ovx-id='w-tft-planner']"

# source code -> the words its row name says (tft_comps.js SOURCE_GLOSS)
_WORDS = {
    "PINNED": "pinned by you",
    "OWN-HISTORY": "from your own games",
    "CLUSTER": "from past lobbies",
    "UNTESTED": "from set data, not played yet",
}
_CODE = re.compile(r"\b(PINNED|OWN-HISTORY|CLUSTER|UNTESTED)\b")

# Anchors: the fixture carries every source, so each words check runs.
assert {c["source_label"] for c in _BOOK["book"]["comps"]} == set(_WORDS)

_READ = """(sel) => {
  const w = document.querySelector(sel);
  const out = [];
  for (const row of w.querySelectorAll('.ovc-row')) {
    if (!row.offsetParent) continue;
    out.push({id: row.dataset.compId,
      src: row.querySelector('.ovc-badge').getAttribute('data-src'),
      label: row.querySelector('.ovc-label').textContent,
      sample: row.querySelector('.ovc-row-sample').textContent,
      tag: row.tagName, aria: row.getAttribute('aria-label') || ''});
  }
  return out;
}"""


def _rows(mock_server, pw_browser):
    errors: list[str] = []
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 1080})
    try:
        page = ctx.new_page()
        page.add_init_script(_WS_STUB)
        page.on("pageerror", lambda err: errors.append(str(err)))
        page.goto(mock_server.url + "/?ui_mock=1&mode=tft&overlay=1",
                  wait_until="domcontentloaded", timeout=15_000)
        page.evaluate("() => document.documentElement.classList.add('rc-shell-active')")
        page.wait_for_function(
            "(sel) => { const w = document.querySelector(sel);"
            " const n = w && !w.hidden && w.querySelector('.ovc-row');"
            " return !!n && !!n.offsetParent; }",
            arg=_PLANNER, timeout=10_000)
        page.wait_for_timeout(120)
        got = page.evaluate(_READ, _PLANNER)
    finally:
        ctx.close()
    assert not errors, f"page errors: {errors[:3]}"
    return got


@pytest.fixture(scope="module")
def rows(mock_server, pw_browser):
    return _rows(mock_server, pw_browser)


def test_every_source_paints_a_row(rows):
    assert {r["src"] for r in rows} == set(_WORDS), rows
    assert all(r["tag"] == "BUTTON" for r in rows), rows


def test_row_name_says_the_source_in_words_not_the_code(rows):
    for r in rows:
        aria = r["aria"]
        assert aria.startswith(r["label"] + ", "), r
        assert _WORDS[r["src"]] in aria, r
        assert not _CODE.search(aria), r


def test_row_name_has_no_dash_segment_and_keeps_a_measured_sample(rows):
    for r in rows:
        parts = [p.strip() for p in r["aria"].split(",")]
        assert "-" not in parts, r
        if r["src"] != "UNTESTED":
            assert r["aria"].endswith(", " + r["sample"]), r
