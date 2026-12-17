r"""
tests/snapshot_panels/test_tooltip_wrap_keeps_groups_s144u833.py
The app tooltip never splits a parenthetical group across rows
(session 144, lane uiux, S144-U-833).

Defect (measured headless on the prior tree, ?ui_mock=1&mode=<m>#last-match,
1920x920): the app tooltip (web/js/main.js initTooltips) wraps plain text at
six words per row, counting words blindly. The Post Game Review benchmark
cells (S144-U-825) end their tooltip with "Compared with mid laners in games
of 30 min or longer (455 player games).", so the hovered tooltip read
  "Compared with mid laners in games"
  "of 30 min or longer (455"
  "player games)."
- the sample count torn from the words that say what it counts. (The
ARAM / Arena / Brawl cohort lines are shorter and happened to wrap whole;
the SR line, and any "of 20 to 30 min" line, split.)

Ruling: the wrap moves to web/js/lib/tooltip_wrap.js wrapTooltipText. It
still makes rows of at most six words and still honours explicit "\n"
rows, but a parenthetical group that fits in a row is never split: the row
breaks before the group instead. A group longer than a row starts a fresh
row and wraps at six words. Text with no parenthetical wraps exactly as
before (pinned in web/js/lib/tooltip_wrap.test.mjs).

5-phase audit reads pinned here: every painted row is at most six words
and paren-balanced (STRUCTURE / HIERARCHY), the tooltip box stays inside
the 1920x920 viewport (STRUCTURE), its font stays at or above the 16 px
floor (TYPOGRAPHY), and the page gains no horizontal overflow.
"""
import json
import re
from pathlib import Path

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

ROOT = Path(__file__).resolve().parent.parent.parent
MOCK = ROOT / "web" / "data" / "ui_mock"

_CELLS = ("lm-kp-bench", "lm-gold-share-bench", "lm-dmg-bench")

_READ_TIP = """() => {
  const t = document.querySelector('.app-tooltip');
  if (!t || !t.classList.contains('show')) return null;
  const r = t.getBoundingClientRect();
  return {
    text: t.textContent,
    font: parseFloat(getComputedStyle(t).fontSize),
    left: r.left, top: r.top, right: r.right, bottom: r.bottom,
    vw: window.innerWidth, vh: window.innerHeight,
    sw: document.documentElement.scrollWidth,
  };
}"""


def _balanced(row):
    depth = 0
    for ch in row:
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
        if depth < 0:
            return False
    return depth == 0


def _hover_tips(mock_server, pw_browser, mode):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(
        ignore_https_errors=True, viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    tips = []
    try:
        page.goto(mock_server.url + f"/?ui_mock=1&mode={mode}#last-match",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_function(
            "!document.getElementById('lm-kp-bench').hidden", timeout=10_000)
        # The benchmarked cells sit in the collapsed "more stats" details.
        page.evaluate(
            "document.getElementById('lm-hero-stats-details').open = true")
        for cell_id in _CELLS:
            page.mouse.move(5, 5)
            page.wait_for_function(
                "!document.querySelector('.app-tooltip.show')",
                timeout=5_000)
            cell = page.locator(f"#{cell_id}").locator(
                "xpath=ancestor::*[contains(@class,'lm-hero-stat')][1]")
            cell.scroll_into_view_if_needed(timeout=5_000)
            cell.hover(timeout=5_000)
            page.wait_for_function(
                "document.querySelector('.app-tooltip.show')",
                timeout=5_000)
            tips.append((cell_id, cell.get_attribute("data-tt"),
                         page.evaluate(_READ_TIP)))
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    return tips


@pytest.mark.parametrize("mode", ["sr", "aram", "arena", "brawl"])
def test_the_benchmark_tooltip_rows_keep_the_sample_count_whole(
        mock_server, pw_browser, mode):
    cn = json.loads((MOCK / f"last_match_{mode}.json").read_text(
        encoding="utf-8"))["match"]["carry_normalized"]
    assert cn.get("bench_key"), cn  # the fixture carries a cohort line
    for cell_id, tt, tip in _hover_tips(mock_server, pw_browser, mode):
        assert tip is not None, cell_id
        rows = tip["text"].split("\n")
        # The painted text is the stored tooltip, re-flowed only.
        assert " ".join(" ".join(rows).split()) == " ".join(tt.split()), \
            (cell_id, rows, tt)
        for row in rows:
            assert _balanced(row), (cell_id, rows)
            assert len(row.split()) <= 6, (cell_id, rows)
        # The whole "(<n> player games)." group sits in one row.
        assert any(re.search(r"\([0-9,]+ player games\)\.$", r)
                   for r in rows), (cell_id, rows)
        # 5-phase audit reads.
        assert tip["font"] >= 16, (cell_id, tip["font"])
        assert tip["left"] >= 0 and tip["top"] >= 0, (cell_id, tip)
        assert tip["right"] <= tip["vw"] and tip["bottom"] <= tip["vh"], \
            (cell_id, tip)
        assert tip["sw"] <= tip["vw"], (cell_id, tip)
