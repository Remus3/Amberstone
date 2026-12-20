"""
tests/snapshot_panels/test_perf_curve_values_spoken.py
S144-U-400 (s144 uiux): the Build Insights Game Flow chart speaks its
values. A screen reader hears the average gold (or creep score) of wins
and losses at every 5th game minute and at the last minute, a thin minute
is "not available", and the caption's "(n=2004)" is "(2004 games)".

WHY. web/js/panels/perf_curve.js _svg drew the curve as one role=img
named "average gold per minute, wins vs losses". MEASURED on the prior
tree (Playwright aria snapshot, /?ui_mock=1#build-insights, Game Flow tab,
1920x920): the chart was `img "average gold per minute, wins vs losses"`
and nothing else - no minute, no value, no range. Its painted axis labels
sit inside the img, so they are presentational and never read. The legend
read "Wins Losses" as two loose words, and the caption read "(n=2004)",
spoken "n equals 2004".

Fix: the img is named "Average gold per minute, wins vs losses, from 0 to
34 minutes" (the unit "creep score" on the CS metric). Beside it, a
visually hidden list named "Average gold by game minute" carries one row
per checkpoint (every minute divisible by 5, plus the last minute drawn):
"30 minutes: wins 21,255 gold, losses 20,130 gold". A series too thin at
that minute (null in the route's payload) is "not available". The legend
maps colours only, so it is aria-hidden now that the rows name wins and
losses. The caption's "(n=2004)," stays painted and aria-hidden beside a
hidden "(2004 games),". Paint is unchanged.

Drive path: /?ui_mock=1#build-insights, Game Flow opened through its real
tab button (the recipe of test_duration_winrate_row_spoken).
"""
import json
import math
from pathlib import Path

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

_FIXTURE = (Path(__file__).resolve().parents[2]
            / "web/data/ui_mock/perf_curve.json")
_VIEWPORTS = [(1920, 920), (923, 1280)]
_IDS = [f"{w}x{h}" for w, h in _VIEWPORTS]

_READ = """() => {
  const host = document.getElementById('bi-flow-mount');
  const svg = host.querySelector('svg.pf-svg');
  const list = host.querySelector('.pf-sr-list');
  const box = (el) => {
    if (!el) return null;
    const b = el.getBoundingClientRect();
    return [b.x, b.y, b.width, b.height].map((v) => Math.round(v * 100) / 100);
  };
  const vis = (el) => {
    const c = el.cloneNode(true);
    c.querySelectorAll('.pf-sr').forEach((n) => n.remove());
    return c.textContent.replace(/\\s+/g, ' ').trim();
  };
  const cap = host.querySelector('.pf-caption');
  const leg = host.querySelector('.pf-legend');
  return {
    svgRole: svg ? svg.getAttribute('role') : null,
    svgName: svg ? svg.getAttribute('aria-label') : null,
    // S144-U-1058: the axis labels stand in the svg's margins, so the
    // drawn chart is its .pf-chart box.
    chartBox: box(host.querySelector('.pf-chart')),
    listRole: list ? list.getAttribute('role') : null,
    listName: list ? list.getAttribute('aria-label') : null,
    items: list ? [...list.querySelectorAll('li')].map((n) => n.textContent) : [],
    srBoxes: [...host.querySelectorAll('.pf-sr')].map((n) => {
      const b = n.getBoundingClientRect();
      return [b.width, b.height, getComputedStyle(n).position];
    }),
    legendHidden: leg ? leg.getAttribute('aria-hidden') : null,
    legendBox: box(leg),
    legendText: leg ? [...leg.querySelectorAll('.pf-legend-item')]
      .map((n) => n.textContent).join(' ') : null,
    axisHidden: svg ? [...svg.querySelectorAll('text')]
      .map((n) => n.getAttribute('aria-hidden')) : [],
    caption: cap ? vis(cap) : null,
    overflow: document.documentElement.scrollWidth
              - document.documentElement.clientWidth,
  };
}"""


def _open(mock_server, pw_browser, body=None, width=1920, height=920):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": width, "height": height})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    if body is not None:
        page.route(
            "**/data/ui_mock/perf_curve.json",
            lambda route: route.fulfill(status=200, content_type="application/json",
                                        body=json.dumps(body)),
        )
    page.goto(mock_server.url + "/?ui_mock=1#build-insights",
              wait_until="domcontentloaded", timeout=15_000)
    page.wait_for_selector("#bi-tabs .bi-tab[data-bi-tab='flow']",
                           timeout=10_000)
    page.click("#bi-tabs .bi-tab[data-bi-tab='flow']")
    page.wait_for_selector("#bi-flow-mount .pf-modes", timeout=10_000)
    return ctx, page, errors


def _read(mock_server, pw_browser, body=None, width=1920, height=920,
          ready=".pf-svg", metric=None):
    ctx, page, errors = _open(mock_server, pw_browser, body=body,
                              width=width, height=height)
    try:
        if metric:
            page.click(f"#bi-flow-mount .pf-metric-btn[data-pf-metric='{metric}']")
            page.wait_for_selector(
                f"#bi-flow-mount .pf-metric-btn.is-active[data-pf-metric='{metric}']",
                timeout=10_000)
        page.wait_for_selector(f"#bi-flow-mount {ready}", timeout=10_000)
        r = page.evaluate(_READ)
        snap = page.locator("#bi-flow-mount").aria_snapshot()
    finally:
        page.close()
        ctx.close()
    return r, snap, errors


def _lines(snap):
    return [ln.strip() for ln in snap.splitlines()]


def _items(snap):
    # aria_snapshot quotes a listitem's text when it holds a colon.
    return [ln[len("- listitem: "):].strip('"') for ln in _lines(snap)
            if ln.startswith("- listitem: ")]


def _amount(v):
    # JS Math.round on a positive value, then en-US grouping.
    return f"{math.floor(float(v) + 0.5):,}"


def _expected_items(body, unit):
    rows = body["minutes"]
    drawn = [r for r in rows
             if r["win_avg"] is not None or r["loss_avg"] is not None]
    last = drawn[-1]["minute"]
    want = []
    for r in drawn:
        m = r["minute"]
        if not ((m > 0 and m % 5 == 0) or m == last):
            continue

        def side(v):
            return "not available" if v is None else f"{_amount(v)} {unit}"
        mins = f"{m} minute{'' if m == 1 else 's'}"
        want.append(f"{mins}: wins {side(r['win_avg'])}, "
                    f"losses {side(r['loss_avg'])}")
    return want


def test_the_chart_image_names_its_unit_and_minute_range(mock_server, pw_browser):
    r, snap, errors = _read(mock_server, pw_browser)
    assert r["svgRole"] == "img", r
    assert r["svgName"] == (
        "Average gold per minute, wins vs losses, from 0 to 34 minutes"), r
    assert ('- img "Average gold per minute, wins vs losses, '
            'from 0 to 34 minutes"') in _lines(snap), snap
    # The img is its name only: the painted axis labels are not read.
    assert r["axisHidden"] == ["true"] * 5, r
    assert not [ln for ln in _lines(snap) if "25.0k" in ln or "0:00" in ln], snap
    assert not errors, errors[:3]


def test_a_hidden_named_list_speaks_each_checkpoint(mock_server, pw_browser):
    r, snap, errors = _read(mock_server, pw_browser)
    body = json.loads(_FIXTURE.read_text(encoding="utf-8"))
    want = _expected_items(body, "gold")
    assert r["listRole"] == "list", r
    assert r["listName"] == "Average gold by game minute", r
    assert r["items"] == want, r["items"]
    lines = _lines(snap)
    assert '- list "Average gold by game minute":' in lines, snap
    items = _items(snap)
    assert items == want, snap
    # The stock fixture's last minutes have too few losses to trust.
    assert items[-1] == "34 minutes: wins 25,006 gold, losses not available", items
    assert items[0] == "5 minutes: wins " + _amount(body["minutes"][5]["win_avg"]) \
        + " gold, losses " + _amount(body["minutes"][5]["loss_avg"]) + " gold", items
    assert not errors, errors[:3]


def test_the_cs_metric_speaks_creep_score(mock_server, pw_browser):
    # S144-U-566: under ?ui_mock=1 the CS metric reads its own measured
    # fixture (it used to speak the ARAM gold fixture as creep score).
    r, snap, errors = _read(mock_server, pw_browser, metric="cs")
    body = json.loads((_FIXTURE.parent / "perf_curve_aram_cs.json")
                      .read_text(encoding="utf-8"))
    assert r["svgName"] == (
        "Average creep score per minute, wins vs losses, from 0 to 34 minutes"), r
    assert r["listName"] == "Average creep score by game minute", r
    assert r["items"] == _expected_items(body, "creep score"), r["items"]
    assert '- list "Average creep score by game minute":' in _lines(snap), snap
    assert not errors, errors[:3]


def test_a_short_curve_speaks_its_last_minute_only(mock_server, pw_browser):
    body = {
        "ok": True, "mode": "aram", "metric": "gold", "champion": None,
        "n_games": 12, "min_games_n": 5,
        "minutes": [
            {"minute": 0, "win_avg": 1400.0, "win_n": 7,
             "loss_avg": 1400.0, "loss_n": 5},
            {"minute": 1, "win_avg": 1473.2, "win_n": 7,
             "loss_avg": 1459.4, "loss_n": 5},
            {"minute": 2, "win_avg": 2161.5, "win_n": 7,
             "loss_avg": None, "loss_n": 3},
        ],
    }
    r, _, errors = _read(mock_server, pw_browser, body=body)
    assert r["svgName"] == (
        "Average gold per minute, wins vs losses, from 0 to 2 minutes"), r
    assert r["items"] == ["2 minutes: wins 2,162 gold, losses not available"], r
    assert not errors, errors[:3]


def test_the_legend_is_hidden_and_the_caption_speaks_games(mock_server, pw_browser):
    r, snap, errors = _read(mock_server, pw_browser)
    assert r["legendHidden"] == "true", r
    assert r["legendText"] == "Wins Losses", r
    assert "(n=2004)," in r["caption"], r["caption"]
    flat = " ".join(_lines(snap))
    assert "games (2004 games), split by result" in flat, snap
    assert "n=2004" not in flat, snap
    assert not errors, errors[:3]


@pytest.mark.parametrize(("width", "height"), _VIEWPORTS, ids=_IDS)
def test_the_chart_paints_as_before(mock_server, pw_browser, width, height):
    r, _, errors = _read(mock_server, pw_browser, width=width, height=height)
    # Every hidden word is a 1px clipped absolute box: drawn nowhere.
    assert r["srBoxes"], r
    for w, h, pos in r["srBoxes"]:
        assert w <= 1 and h <= 1 and pos == "absolute", r["srBoxes"]
    # The chart still draws, and the legend sits right under it.
    sx, sy, sw, sh = r["chartBox"]
    lx, ly, lw, lh = r["legendBox"]
    assert sw > 300 and sh > 80, r["chartBox"]
    assert 0 <= ly - (sy + sh) <= 48, (r["chartBox"], r["legendBox"])
    assert r["overflow"] <= 0, r["overflow"]
    assert not errors, errors[:3]


def test_the_empty_state_carries_no_hidden_text(mock_server, pw_browser):
    body = {"ok": True, "mode": "aram", "metric": "gold", "champion": None,
            "n_games": 0, "min_games_n": 5, "minutes": []}
    r, _, errors = _read(mock_server, pw_browser, body=body, ready=".pf-empty")
    assert r["srBoxes"] == [] and r["items"] == [], r
    assert r["svgRole"] is None and r["listRole"] is None, r
    assert not errors, errors[:3]
