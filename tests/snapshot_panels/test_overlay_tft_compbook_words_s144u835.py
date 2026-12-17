"""
tests/snapshot_panels/test_overlay_tft_compbook_words_s144u835.py
S144-U-835 (s144 uiux): the in-game TFT Comp Book (the overlay twin of the
dashboard card S144-U-834 fixed) says its sample in words, and the pick
card shows its whole sample line.

THE DEFECTS. MEASURED headless on the prior tree (?ui_mock=1&mode=tft&overlay=1,
1920x1080 and 2560x1440 with ovscale=1.333, the planner widget reading
web/data/ui_mock/tft_compbook.json with the pick set per case):
  1. web/js/lib/overlay_tft_comps.js _sampleText painted "6g avg 3.2" and
     "2g avg 4.5 (low)" on the pick card and the ACTIVE list rows (and in
     each row's aria-label): "6g" was six GAMES, "avg 3.2" an average PLACE
     the line never named, "(low)" a low what. The carry a line below the
     card's sample already says "4-cost".
  2. The pick card's metadata row (.ovc-id) is a no-wrap flex row: badge,
     INFERRED badge, sample (white-space: nowrap, flex: none). With an
     OWN-HISTORY + INFERRED pick the sample ran 52 px past its row and the
     widget (overflow-x: hidden) cut it: widget scrollWidth - clientWidth =
     38 px at 1080 and 37 px at 1440, so "(low)" - the one plain sign of a
     thin sample (Risk 9) - was the part that was not shown.

THE FIX. The ACTIVE rows (where a comp is picked) say "6 games, avg place
3.2"; a thin sample reads "only 2 games, avg place 4.5". The PASSIVE pick card
says games only ("6 games", "only 2 games"): beside PINNED + INFERRED its row
has 68 px left, and the worst-case card already uses 225 of the 228 px slot,
so a worded place would need a line the slot does not have. .ovc-id wraps,
so a sample that still does not fit (OWN-HISTORY + INFERRED, 38 px left)
drops WHOLE to its own line instead of being cut.
S144-U-838 SUPERSEDES the games-only card: once S144-U-837 freed the slot,
the pick card paints the same whole line as its ACTIVE row ("6 games, avg
place 3.2"); a line that does not fit beside the badges still drops whole.

WHAT IS MEASURED (headless Chromium, the painted widget):
  - the fixture picks' cards read exactly "6 games, avg place 3.2" (PINNED),
    "only 2 games, avg place 4.5" (OWN-HISTORY, INFERRED) and "9 games, avg
    place 3.9" (CLUSTER) - S144-U-838;
  - each card sample is one line of text at 11 px or more, inside its row
    and its card, and the widget has no horizontal or vertical clip;
  - every ACTIVE row sample (and its aria-label) has the worded shape, with
    no "<n>g" token and no "(low)", and each fixture comp's full line is
    painted. The worst-case slot fit stays pinned by
    test_tft_overlay_active_match.py test_overlay_comp_card_fits_the_slot_and_reads_at_13px.
"""
import json
import re
from pathlib import Path

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

_REPO = Path(__file__).resolve().parents[2]
_BOOK = json.loads((_REPO / "web/data/ui_mock/tft_compbook.json").read_text(encoding="utf-8"))
_PLANNER = ".ovx-widget[data-ovx-id='w-tft-planner']"

# (viewport, extra query) - the 1080p design field and the 1440p pseudo-screen.
_SCALES = {
    "1080p": ({"width": 1920, "height": 1080}, ""),
    "1440p": ({"width": 2560, "height": 1440}, "&ovscale=1.333"),
}

# pick -> the exact sample its card paints (S144-U-838: the whole line)
_PICKS = {
    "op-ahri-line": "6 games, avg place 3.2",
    "c-5d21e8a0b4": "only 2 games, avg place 4.5",
    "l-a41c09d7e2": "9 games, avg place 3.9",
}
# comp -> the full line its ACTIVE row paints
_ROWS = {
    "op-ahri-line": "6 games, avg place 3.2",
    "c-5d21e8a0b4": "only 2 games, avg place 4.5",
    "l-a41c09d7e2": "9 games, avg place 3.9",
}

# Anchors: an empty table would make every check below vacuous.
assert len(_SCALES) == 2 and len(_PICKS) == 3 and set(_ROWS) == set(_PICKS)
assert {c["comp_id"] for c in _BOOK["book"]["comps"]} >= set(_PICKS)

_G_TOKEN = re.compile(r"\b\d+g\b")
_SAMPLE = re.compile(r"^(only )?\d+ games?(, avg place \d+\.\d)?$")

_READ = """(sel) => {
  const w = document.querySelector(sel);
  const r = (e) => e.getBoundingClientRect();
  const card = w.querySelector('.ovc-card');
  const lines = (e) => { const g = document.createRange(); g.selectNodeContents(e);
    return new Set([...g.getClientRects()].map(q => Math.round(q.top))).size; };
  const out = {
    clipX: w.scrollWidth - w.clientWidth, clipY: w.scrollHeight - w.clientHeight,
    card: null, rows: [],
  };
  if (!card.hidden) {
    const id = card.querySelector('.ovc-id'), s = id.querySelector('.ovc-sample');
    const cs = getComputedStyle(s);
    out.card = {text: s.textContent, fs: parseFloat(cs.fontSize), lines: lines(s),
      inRow: r(s).left >= r(id).left - 0.5 && r(s).right <= r(id).right + 0.5,
      inCard: r(s).right <= r(card).right + 0.5};
  }
  for (const row of w.querySelectorAll('.ovc-row')) {
    if (!row.offsetParent) continue;
    const s = row.querySelector('.ovc-row-sample');
    out.rows.push({id: row.dataset.compId, text: s.textContent,
      inRow: r(s).left >= r(row).left - 0.5 && r(s).right <= r(row).right + 0.5,
      aria: row.getAttribute('aria-label') || ''});
  }
  return out;
}"""


def _paint(mock_server, pw_browser, scale, pick, active=False):
    viewport, extra = _SCALES[scale]
    book = json.loads(json.dumps(_BOOK))
    book["book"]["selected_comp_id"] = pick
    errors: list[str] = []
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport=viewport)
    try:
        page = ctx.new_page()
        page.add_init_script(_WS_STUB)
        page.on("pageerror", lambda err: errors.append(str(err)))
        page.route(
            "**/data/ui_mock/tft_compbook.json",
            lambda route: route.fulfill(status=200, content_type="application/json",
                                        body=json.dumps(book)),
        )
        page.goto(mock_server.url + "/?ui_mock=1&mode=tft&overlay=1" + extra,
                  wait_until="domcontentloaded", timeout=15_000)
        if active:
            page.evaluate("() => document.documentElement.classList.add('rc-shell-active')")
        want = ".ovc-row" if active else ".ovc-card"
        page.wait_for_function(
            "([sel, want]) => { const w = document.querySelector(sel);"
            " const n = w && !w.hidden && w.querySelector(want);"
            " return !!n && !!n.offsetParent; }",
            arg=[_PLANNER, want], timeout=10_000)
        page.evaluate("() => document.fonts.ready.then(() => true)")
        page.wait_for_timeout(120)
        got = page.evaluate(_READ, _PLANNER)
    finally:
        ctx.close()
    assert not errors, f"page errors: {errors[:3]}"
    return got


@pytest.mark.parametrize("scale", list(_SCALES))
@pytest.mark.parametrize("pick", list(_PICKS))
def test_pick_card_sample_is_worded_whole_and_unclipped(scale, pick, mock_server, pw_browser):
    got = _paint(mock_server, pw_browser, scale, pick)
    card = got["card"]
    assert card is not None, got
    assert card["text"] == _PICKS[pick], card
    assert card["fs"] >= 11, card
    # one line: a wrap drops the whole sample to its own line, never splits it
    assert card["lines"] == 1, card
    assert card["inRow"] and card["inCard"], card
    assert got["clipX"] <= 0, f"the planner cuts {got['clipX']} px sideways: {got}"
    assert got["clipY"] <= 0, f"the planner clips {got['clipY']} px: {got}"


@pytest.mark.parametrize("scale", list(_SCALES))
def test_active_rows_say_the_sample_in_words(scale, mock_server, pw_browser):
    got = _paint(mock_server, pw_browser, scale, "op-ahri-line", active=True)
    measured = [r for r in got["rows"] if r["text"] != "UNTESTED"]
    assert len(measured) >= 4, got["rows"]
    for row in measured:
        assert _SAMPLE.match(row["text"]), row
        assert not _G_TOKEN.search(row["aria"]) and "(low)" not in row["aria"], row
        assert row["text"] in row["aria"], row
        assert row["inRow"], row
    by_id = {r["id"]: r["text"] for r in measured}
    for comp, text in _ROWS.items():
        assert by_id.get(comp) == text, (comp, by_id)
    assert got["clipX"] <= 0, got
