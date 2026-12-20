"""
tests/snapshot_panels/test_player_snapshot_tag_rows_s144u732.py
S144-U-732 (s144 uiux) - the player-snapshot tag row is as tall at a given
width whatever words the tags hold, so the empty card's reserve
(S144-U-689) holds the graded card's height at narrow windows too, and a
grade that lands later does not move the column.

THE DEFECT. MEASURED in headless Chromium under /?ui_mock=1&mode=sr
#last-match before the fix. .ps-tags was a wrapping flex row, so its
height followed the words: the graded PGR card's three tags ("High
Damage", "MIDDLE", "Objective Absent") wrapped to two lines (66.4 px) on a
card 246 to 326 px wide (320 to 400 px of window), while the reserve's
three "-" tags stayed on one (29.2 px). The graded card was 565.8 px, the
empty card 528.6 px: a grade landing after the empty paint pushed the
column down 37 px. The S144-U-689 pin measured only at 920 px and up,
where both fit one line. The same row sits on the Home card below
1200 px of window, where the longest Home words are longer still
("Objective Focused").

THE FIX (web/css/panels/player_snapshot.css). Below the wide layout
.ps-tags is a grid of fixed 11em columns (in the chips' own 16 px em) that
fills as many columns as the row width holds; each chip fills one cell on
one line. The number of rows is set by the width alone, never by the
words, and 11em is wider than the widest chip any tag word can draw. The
wide layout (S144-U-690 / -691) keeps its wrapping side column, which
does not size a row.

Contract:
  - PGR graded and empty at 320 to 923 px of window: one height;
  - the bare card, longest words vs shortest words vs empty, at card
    widths 240 to 813 px: one height per width;
  - every tag word either card can draw (Home: routes_player_snapshot
    _TAG_WORDS and _MODE_TAG_WORDS; PGR: last_match.js _PGR_AXIS_TAG /
    _PGR_AXIS_TAG_WEAK, the five roles and "This Match") is drawn whole,
    never cut, at the narrowest card.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from dashboard.routes_player_snapshot import _MODE_TAG_WORDS, _TAG_WORDS
from tests.snapshot_panels.test_player_snapshot_reserved_height_s144u689 import (
    _TOL_PX,
    _pgr_height,
)
from tests.snapshot_panels.test_player_snapshot_view import (
    _EMPTY_MODEL,
    _FULL_MODEL,
)

ROOT = Path(__file__).resolve().parent.parent.parent
LAST_MATCH_JS = ROOT / "web" / "js" / "panels" / "last_match.js"

_PGR_ROLES = ("TOP", "JUNGLE", "MIDDLE", "BOTTOM", "UTILITY", "This Match")


def _pgr_words() -> list[str]:
    src = LAST_MATCH_JS.read_text(encoding="utf-8")
    words: list[str] = []
    for name in ("_PGR_AXIS_TAG", "_PGR_AXIS_TAG_WEAK"):
        m = re.search(r"const " + name + r" = \{(.*?)\};", src, re.S)
        assert m, f"{name} not found in last_match.js"
        found = re.findall(r':\s*"([^"]+)"', m.group(1))
        assert len(found) == 5, (name, found)
        words += found
    return words


def _all_words() -> list[str]:
    home = [w for pair in _TAG_WORDS.values() for w in pair]
    assert len(home) == 16, home
    modes = [w for words in _MODE_TAG_WORDS.values()
             for pair in words.values() for w in pair]
    assert "Dies Often" in modes, modes
    return sorted(set(home + modes + _pgr_words() + list(_PGR_ROLES)))


def _model(labels):
    m = json.loads(json.dumps(_FULL_MODEL))
    m["tags"] = [{"label": lab, "tone": tone}
                 for lab, tone in zip(labels, ("strong", "neutral", "weak"))]
    return m


def _bare(mock_server, pw_browser, width, models):
    from tests.snapshot_panels.conftest import _WS_STUB

    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(
        ignore_https_errors=True, viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    try:
        page.goto(mock_server.url + "/?ui_mock=1",
                  wait_until="domcontentloaded", timeout=15_000)
        return page.evaluate(
            """async ([models, width]) => {
              const m = await import('/js/panels/player_snapshot.js');
              const out = [];
              for (const model of models) {
                const el = document.createElement('div');
                el.style.cssText =
                  'position:absolute;top:0;left:0;width:' + width + 'px';
                document.body.appendChild(el);
                m.renderPlayerSnapshot(el, model);
                const chips = [...el.querySelectorAll(
                  ':scope > .ps-tags > .ps-tag')].map((c) => ({
                    t: c.textContent, sw: c.scrollWidth, cw: c.clientWidth,
                    h: c.getBoundingClientRect().height}));
                out.push({h: el.getBoundingClientRect().height, chips});
                el.remove();
              }
              return out;
            }""",
            [models, width],
        )
    finally:
        ctx.close()


def test_pgr_empty_card_holds_the_graded_height_at_narrow_windows(
        mock_server, pw_browser):
    bad = []
    for width in (320, 360, 400, 500, 700, 923):
        graded = _pgr_height(mock_server, pw_browser, width, graded=True)
        empty = _pgr_height(mock_server, pw_browser, width, graded=False)
        assert graded > 300, (width, graded)
        if abs(empty - graded) > _TOL_PX:
            bad.append(f"{width}: graded {graded:.1f} empty {empty:.1f}")
    assert not bad, (
        "a grade landing after the empty paint reflows the column: "
        + "; ".join(bad))


def test_card_height_follows_the_width_never_the_tag_words(
        mock_server, pw_browser):
    words = _all_words()
    longest = sorted(words, key=len, reverse=True)[:3]
    shortest = sorted(words, key=len)[:3]
    bad = []
    for width in (240, 300, 360, 420, 560, 813):
        long_h, short_h, empty_h = (r["h"] for r in _bare(
            mock_server, pw_browser, width,
            [_model(longest), _model(shortest), _EMPTY_MODEL]))
        if (abs(long_h - short_h) > _TOL_PX
                or abs(empty_h - long_h) > _TOL_PX):
            bad.append(f"{width}: long {long_h:.1f} short {short_h:.1f}"
                       f" empty {empty_h:.1f}")
    assert not bad, bad


def test_every_tag_word_is_drawn_whole_on_one_line(mock_server, pw_browser):
    words = _all_words()
    models = [_model(words[i:i + 3]) for i in range(0, len(words), 3)]
    results = _bare(mock_server, pw_browser, 240, models)
    chips = [c for r in results for c in r["chips"]]
    assert sorted(c["t"] for c in chips) == words
    heights = {round(c["h"], 1) for c in chips}
    assert len(heights) == 1, f"chip heights differ: {heights}"
    cut = [c["t"] for c in chips if c["sw"] > c["cw"]]
    assert not cut, f"tag words cut at a 240 px card: {cut}"
