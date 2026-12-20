"""S144-U-1075: the Home 14-day sparkline draws every day that has games.

tests/snapshot_panels/test_home_spark_draws_every_day_s144u1075.py

`_homeRenderTrends` (web/js/main.js) breaks the line at a day with no games
(dashboard/builders_home.py `_home_trends_14d` sends None for it). A day with
a day off on each side was only a "move to" in the path, which paints nothing,
so the day was missing from the chart. The dot on the newest day sat on the
right edge of the drawing area, so half of it was cut off.

Pinned here, read from the drawn shapes and not from the path text:

- every day with a value has ink in its column, and every idle day has none;
- the newest day's dot, and every dash, lies whole inside the drawing area;
- control: a series with no idle day stays one unbroken line.

Synthetic values only (RM-906).
"""

from __future__ import annotations

import copy
import json
import re
from pathlib import Path

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

ROOT = Path(__file__).resolve().parent.parent.parent
_HOME = json.loads((ROOT / "web" / "data" / "ui_mock" / "home.json").read_text(encoding="utf-8"))
_N = None

_FULL = [6.4, 6.8, 7.1, 6.9, 7.3, 7.0, 7.5, 7.2, 6.8, 7.0, 7.4, 7.6, 7.8, 8.1]
# One lone day mid-window, one lone day at the left edge, two runs, today idle.
_MIXED = [6.4, _N, _N, 7.1, _N, _N, 7.5, 7.2, 6.8, _N, _N, 7.6, 7.8, _N]
# No two days in a row: the old line had no segment at all.
_ALTERNATE = [_N, 6.8, _N, 6.9, _N, 7.0, _N, 7.2, _N, 7.0, _N, 7.6, _N, 8.1]
_TWO_LONE = [_N, _N, 6.2, _N, _N, _N, _N, _N, _N, _N, 7.4, _N, _N, _N]

# For each of the 14 days: is there line ink within REACH of the day's place?
# The days sit 4.3 units apart between x 2 and x 58, and a dash reaches 1.5
# from its day, so a day's own ink never counts for the day beside it.
_READ = """() => {
  const svg = document.querySelector('.home-hero-chip[data-metric="cs_per_min"] .home-hero-spark');
  const line = svg.querySelector('.spark-line');
  const dot = svg.querySelector('.spark-dot');
  const W = 60, H = 18, N = 14, REACH = 1;
  const ink = [];
  for (let i = 0; i < N; i++) {
    const mid = 2 + i / (N - 1) * (W - 4);
    let hit = false;
    for (let x = mid - REACH; x <= mid + REACH && !hit; x += 0.25) {
      for (let y = 0; y <= H && !hit; y += 0.25) {
        hit = line.isPointInStroke(new DOMPoint(x, y));
      }
    }
    ink.push(hit);
  }
  const box = (el) => { const b = el.getBBox(); return [b.x, b.y, b.x + b.width, b.y + b.height]; };
  const r = svg.getBoundingClientRect();
  return { ink, line: box(line), dot: box(dot), size: [r.width, r.height],
           moves: (line.getAttribute('d').match(/M/g) || []).length };
}"""


def _read(mock_server, pw_browser, values: list) -> dict:
    body = copy.deepcopy(_HOME)
    for metric in ("cs_per_min", "kda"):
        rows = body["trends"][metric]
        body["trends"][metric] = [
            {"date": p["date"], "value": v} for p, v in zip(rows, values, strict=True)
        ]
    errors: list[str] = []
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    try:
        page.add_init_script(_WS_STUB)
        page.add_init_script("try { localStorage.setItem('rc-home-mode-tab', 'ALL'); } catch (_) {}")
        page.on("pageerror", lambda err: errors.append(str(err)))
        page.route(
            re.compile(r"/api/home/summary"),
            lambda route: route.fulfill(
                status=200, content_type="application/json", body=json.dumps(body)
            ),
        )
        page.goto(mock_server.url + "/#home", wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_selector(
            '.home-hero-chip[data-metric="cs_per_min"] .spark-dot', state="attached", timeout=10_000
        )
        seen = page.evaluate(_READ)
    finally:
        page.close()
        ctx.close()
    assert not errors, f"JS errors: {errors[:3]}"
    assert seen["size"] == [60, 18], seen
    return seen


@pytest.mark.parametrize(
    "values", [_FULL, _MIXED, _ALTERNATE, _TWO_LONE], ids=["full", "mixed", "alternate", "two_lone"]
)
def test_every_played_day_has_ink_and_every_idle_day_has_none(values, mock_server, pw_browser):
    seen = _read(mock_server, pw_browser, values)
    assert seen["ink"] == [v is not None for v in values], seen


@pytest.mark.parametrize(
    "values", [_FULL, _MIXED, _ALTERNATE, _TWO_LONE], ids=["full", "mixed", "alternate", "two_lone"]
)
def test_the_dot_and_the_dashes_are_whole(values, mock_server, pw_browser):
    seen = _read(mock_server, pw_browser, values)
    for part in ("dot", "line"):
        x0, y0, x1, y1 = seen[part]
        assert x0 >= 0 and y0 >= 0 and x1 <= 60 and y1 <= 18, (part, seen)


def test_a_series_with_no_idle_day_is_one_line(mock_server, pw_browser):
    assert _read(mock_server, pw_browser, _FULL)["moves"] == 1
