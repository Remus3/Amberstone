"""S144-U-1098: at 800 px and under nothing on Home moves as it loads.

The waiting page kept the room of one-line text. In a narrow window the hero
line, the last-20 strip, the reason of Tonight's Pick and the rows of both
lists wrap, so every load pushed the launcher tiles down when
/api/home/summary answered: 24 px at 768, 141 at 480, 368 at 400, 479 at 320.

THE FIX (web/css/panels/home.css): each part takes a known number of lines at
a given width, and the waiting page keeps the room of that many. "long" below
is synthetic: the longest strings dashboard/builders_home.py writes.

Determinism: the S144-U-1093 init script holds the first answer until the test
lets it go, so the waiting state is chosen, never raced.
"""
import pytest

from tests.snapshot_panels.test_home_columns_keep_their_width_s144u1097 import _wide
from tests.snapshot_panels.test_home_hero_line_waits_for_first_answer_s144u1094 import (
    _First,
)
from tests.snapshot_panels.test_home_recent_card_names_whole import (
    _LONG as _LONG_RECENT,
)
from tests.snapshot_panels.test_home_tab_waits_for_its_summary_s144u1093 import (
    _summary,
)
from tests.snapshot_panels.test_home_week_row_whole_s144u1016 import (
    _LONG as _LONG_WEEK,
)

_PARTS = ["#home-hero", "#home-hero-sub", "#home-hero-rank-wl",
          "#home-hero-cta", ".home-hero-chips", "#home-mode-tabs",
          "#home-coach-pick", ".home-card-recent", ".home-card-week",
          ".home-actions"]
_READ = """(parts) => {
  const out = {};
  for (const sel of parts) {
    const r = document.querySelector("#home-overlay " + sel)
      .getBoundingClientRect();
    out[sel] = [r.x, r.y + scrollY, r.width, r.height];
  }
  return out;
}"""
# The text of every part is inside its card, and the page does not scroll
# sideways; a kept room must not be bought by cutting a value.
_CUT = """() => {
  const cut = [];
  for (const [card, text] of [
      ["#home-hero", "#home-hero-sub, .home-wl-pip, .home-wl-form"],
      ["#home-coach-pick", "#home-coach-pick-champ, #home-coach-pick-reason"],
      [".home-recent-card", ".home-recent-champ, .home-recent-meta,"
        + " .home-recent-kda, .home-recent-grade-badge"],
      [".home-week-bar-row", "span"]]) {
    for (const box of document.querySelectorAll("#home-overlay " + card)) {
      const b = box.getBoundingClientRect();
      for (const el of box.querySelectorAll(text)) {
        const r = document.createRange();
        r.selectNodeContents(el);
        const i = el.matches(".home-wl-pip") ? el.getBoundingClientRect()
          : r.getBoundingClientRect();
        if (i.width && (i.left < b.left - 0.5 || i.right > b.right + 0.5
            || i.top < b.top - 0.5 || i.bottom > b.bottom + 0.5)) {
          cut.push([card, el.className || el.id, el.textContent]);
        }
      }
    }
  }
  if (document.documentElement.scrollWidth > innerWidth) cut.push("sideways");
  return cut;
}"""
_WIDTHS = [800, 768, 721, 720, 681, 680, 640, 639, 600, 560, 520, 501, 500, 480,
           441, 440, 400, 375, 360, 359, 320]
# From 640 to about 660 px a week row is one line, which holds an ordinary
# week. The synthetic one is wider and takes a second line, uncut.
_WIDE_WEEK = (640, "long")


def _long():
    """Every part at the longest the builder writes."""
    out = _wide()
    pick = {**out["tonight_pick"], "champion": "Nunu & Willump",
            "reason": "10.5 KDA over 12 games this week",
            "modes": ["ARAM", "ARENA", "SR"]}
    return {**out, "recent": _LONG_RECENT["recent"],
            "this_week": _LONG_WEEK["this_week"], "tonight_pick": pick}


def _short():
    """One game, one champion, no streak."""
    out = _summary("ALL")
    return {**out, "recent": out["recent"][:1], "this_week": out["this_week"][:1],
            "today": {"games": 1, "avg_kda": 2.0}, "streaks": {}}


_BODIES = {"mock": lambda: _summary("ALL"), "long": _long, "short": _short}


def _moved(after, before):
    return {sel: (before[sel], after[sel]) for sel in before
            if after[sel] != pytest.approx(before[sel], abs=0.49)}


@pytest.mark.parametrize("state", list(_BODIES))
@pytest.mark.parametrize("width", _WIDTHS)
def test_nothing_moves_when_the_first_answer_lands(
        mock_server, pw_browser, width, state):
    body = _BODIES[state]()
    with _First(mock_server, pw_browser, body, width, 900) as view:
        before = view.page.evaluate(_READ, _PARTS)
        view.release()
        after = view.page.evaluate(_READ, _PARTS)
        rows = view.page.locator("#home-week-list .home-week-bar-row")
        assert rows.count() == len(body["this_week"])
        assert view.page.evaluate(_CUT) == []
        moved = _moved(after, before)
        if (width, state) == _WIDE_WEEK:
            assert set(moved) == {".home-card-week", ".home-actions"}
            assert after[".home-actions"][1] - before[".home-actions"][1] <= 27
        else:
            assert moved == {}
