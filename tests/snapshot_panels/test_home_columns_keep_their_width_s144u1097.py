"""S144-U-1097: from 1201 to 1680 px nothing on Home moves as it loads.

Two things grew when /api/home/summary answered. The hero's first column was a
third of the free width, so its line and the last-20 strip wrapped and pushed
the page down (24 px at 1280 and 1366, 6 px at 1600). The THIS WEEK card was as
wide as its rows, so RECENT 3 lost width to it (773 to 670 px at 1366).

THE FIX (web/css/panels/home.css): the hero's first column holds the line and
the strip on one line each, and the week list has a least width that holds an
ordinary week. "Wide" below is synthetic. It needs about 584 px; the widest of
416 real trailing weeks needs about 574 (both estimated from measured character
widths), and the card has 602 (s203: 590 was 2 px short on the Linux runner). A wider week still widens the card, uncut:
tests/snapshot_panels/test_home_week_row_whole_s144u1016.py.

Determinism: the S144-U-1093 init script holds the first answer until the test
lets it go, so the waiting state is chosen, never raced.
"""
import pytest

from tests.snapshot_panels.test_home_hero_line_waits_for_first_answer_s144u1094 import (
    _First,
    _idle,
)
from tests.snapshot_panels.test_home_tab_waits_for_its_summary_s144u1093 import (
    _summary,
)

_PARTS = ["#home-hero", "#home-hero-sub", "#home-hero-cta", ".home-hero-chips",
          "#home-mode-tabs", "#home-coach-pick", ".home-card-recent",
          ".home-card-week", ".home-actions"]
_READ = """(parts) => {
  const out = {};
  for (const sel of parts) {
    const r = document.querySelector("#home-overlay " + sel)
      .getBoundingClientRect();
    out[sel] = [r.x, r.y + scrollY, r.width, r.height];
  }
  return out;
}"""
_INSIDE = """() => {
  const right = (el) => el.getBoundingClientRect().right;
  const lines = (el) => {
    const r = document.createRange();
    r.selectNodeContents(el);
    return new Set([...r.getClientRects()].map((b) => Math.round(b.top))).size;
  };
  const list = document.getElementById("home-week-list");
  return {
    over: document.documentElement.scrollWidth - innerWidth,
    rows: [...list.children].map((row) => right(list) - right(row)),
    subLines: lines(document.getElementById("home-hero-sub")),
    pipTops: new Set([...document.querySelectorAll(".home-wl-pip")]
      .map((el) => Math.round(el.getBoundingClientRect().top))).size,
    stripHeight: document.getElementById("home-hero-rank-wl").offsetHeight,
  };
}"""
_SIZES = [(1201, 800), (1280, 720), (1366, 768), (1440, 900), (1536, 864),
          (1600, 900), (1680, 920), (1920, 920)]


def _wide():
    """The mock summary with a wide week and a long hero line."""
    out = _summary("ALL")
    week = [dict(row) for row in out["this_week"]]
    week[0].update(champion="Miss Fortune", games=9, kills=98, deaths=71,
                   assists=104, avg_kda=2.85, cs_total=1764, cs_per_min=6.8)
    return {**out, "this_week": week, "today": {"games": 12, "avg_kda": 2.9},
            "streaks": {"play_days": 14, "good_grades": 12}}


_BODIES = {"mock": lambda: _summary("ALL"), "wide": _wide, "idle": _idle,
           "no week": lambda: {**_summary("ALL"), "this_week": []}}


@pytest.mark.parametrize("state", list(_BODIES))
@pytest.mark.parametrize(("width", "height"), _SIZES)
def test_nothing_moves_when_the_first_answer_lands(
        mock_server, pw_browser, width, height, state):
    body = _BODIES[state]()
    with _First(mock_server, pw_browser, body, width, height) as view:
        before = view.page.evaluate(_READ, _PARTS)
        view.release()
        after = view.page.evaluate(_READ, _PARTS)
        assert (view.page.locator("#home-week-list .home-week-bar-row").count()
                == len(body["this_week"]))
        moved = {sel: (before[sel], after[sel]) for sel in _PARTS
                 if after[sel] != pytest.approx(before[sel], abs=0.49)}
        assert moved == {}
        seen = view.page.evaluate(_INSIDE)
        assert seen["over"] <= 0
        assert all(gap >= -0.5 for gap in seen["rows"]), seen["rows"]
        assert seen["subLines"] == 1
        assert seen["pipTops"] == 1
        assert seen["stripHeight"] < 24, "the pips and the score share a line"


def test_the_hero_line_has_room_at_every_width(mock_server, pw_browser):
    """One line that ends before what stands beside it, with 3 percent to spare."""
    bad = []
    with _First(mock_server, pw_browser, _wide(), 860, 900) as view:
        view.release()
        for width in [*range(700, 861), 900, 923, 1000, 1200, 1201, 1280, 1920]:
            view.page.set_viewport_size({"width": width, "height": 900})
            text, room, lines = view.page.evaluate("""() => {
              const sub = document.getElementById("home-hero-sub");
              const r = document.createRange();
              r.selectNodeContents(sub);
              const t = r.getBoundingClientRect(), hero = sub.closest(".home-hero");
              const beside = [...hero.querySelectorAll("#home-hero-cta, .home-hero-chips")]
                .map((el) => el.getBoundingClientRect())
                .filter((b) => b.top < t.bottom && b.bottom > t.top && b.right > t.left)
                .map((b) => b.left);
              const end = Math.min(hero.getBoundingClientRect().right, ...beside);
              return [t.width, end - t.left, new Set([...r.getClientRects()]
                .map((b) => Math.round(b.top))).size];
            }""")
            if lines != 1 or text * 1.03 > room:
                bad.append((width, lines, round(text), round(room)))
    assert bad == []


@pytest.mark.parametrize(("width", "height"), [(1366, 768), (1600, 900)])
def test_a_first_answer_that_fails_moves_nothing(
        mock_server, pw_browser, width, height):
    with _First(mock_server, pw_browser, {"ok": False}, width, height,
                status=500) as view:
        before = view.page.evaluate(_READ, _PARTS)
        view.release()
        assert "did not load" in view.page.inner_text("#home-week-list")
        after = view.page.evaluate(_READ, _PARTS)
        # The strip and the pick card have rules of their own when the answer
        # fails, so only the hero's box and the two widths are read here.
        assert after["#home-hero"] == pytest.approx(
            before["#home-hero"], abs=0.49)
        for sel in (".home-card-recent", ".home-card-week"):
            assert after[sel][0::2] == pytest.approx(
                before[sel][0::2], abs=0.49), sel


@pytest.mark.parametrize(("width", "height"), [(1920, 920), (923, 1280)])
def test_a_mode_with_no_cs_keeps_the_kda_column_in_place(
        mock_server, pw_browser, width, height):
    """An Arena week has no CS; its column keeps its room (130 px)."""
    left = []
    for cs_total in (1340, 0):
        body = _summary("ALL")
        body = {**body, "this_week": [
            {**row, "cs_total": cs_total} for row in body["this_week"]]}
        with _First(mock_server, pw_browser, body, width, height) as view:
            view.release()
            text = view.page.locator(".home-week-bar-cs").first.inner_text()
            assert bool(text) == bool(cs_total)
            left.append(view.page.locator(".home-week-bar-kda").first
                        .bounding_box()["x"])
    assert left[1] == pytest.approx(left[0], abs=2)
