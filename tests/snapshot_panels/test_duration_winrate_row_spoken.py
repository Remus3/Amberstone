"""
tests/snapshot_panels/test_duration_winrate_row_spoken.py
S144-U-398 (s144 uiux): the Build Insights Game Length chart is a named
list of buckets, and each bucket speaks its length, its win % and its
game count in words. A bucket too thin to trust is "not available", not
a bare "-".

WHY. web/js/panels/duration_winrate.js _barRow painted each bucket as
three plain divs (label | bar | value with an inline "n=<games>" span)
inside a plain div. MEASURED on the prior tree (Playwright aria snapshot,
/?ui_mock=1#build-insights, Game Length tab, 1920x920, a payload with one
bucket under min_bucket_n): the whole chart was ONE text run,
`<15m 56.2%n=379 15-20m 51.1%n=849 20-25m 48.2%n=199 35m+ -n=3 ...`.
No list, no rows; the win % and the game count run together ("56.2%n=379");
the thin bucket reads "-n=3" ("minus n equals 3"); "15-20m" is spoken
"15 minus 20 m" and "<15m" "less than 15 m"; and the caption says buckets
under 5 games show a quoted dash.

Fix: the chart is role=list named "Win % by game length", each bucket a
listitem. The label stays painted and aria-hidden beside a visually hidden
length read from the bucket's own bounds (lo_s inclusive, hi_s exclusive
or null, core/duration_winrate.py DEFAULT_BUCKETS): "under 15 minutes",
"15 to 20 minutes", "35 minutes and longer". A bucket whose bounds do not
make a length keeps its label spoken as is. The value ("56.2%", or the
thin bucket's "-") and its "n=379" stay painted and aria-hidden beside ONE
hidden run, "56.2%, 379 games" / "not available, 3 games": Chromium reads
an absolute box as a block and pads it with spaces, so a value split over
a painted and a hidden run read "56.2% , 379 games" (measured this tree).
The caption's quoted "-" is spoken "not available" too. Paint is
unchanged.

Drive path: /?ui_mock=1#build-insights, Game Length opened through its
real tab button (the recipe of test_champ_benchmarks_cell_spoken).
"""
import json
from pathlib import Path

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

_FIXTURE = (Path(__file__).resolve().parents[2]
            / "web/data/ui_mock/duration_winrate.json")
_VIEWPORTS = [(1920, 920), (923, 1280)]
_IDS = [f"{w}x{h}" for w, h in _VIEWPORTS]

# The stock fixture's buckets, plus a thin one (3 games, winrate null) the
# way the route serves it, and a one-game thin one.
_THIN = {
    "ok": True, "mode": "aram", "champion": None, "n": 1431,
    "min_bucket_n": 5,
    "buckets": [
        {"label": "<15m", "lo_s": 0, "hi_s": 900, "wins": 213,
         "games": 379, "winrate": 56.2},
        {"label": "15-20m", "lo_s": 900, "hi_s": 1200, "wins": 434,
         "games": 849, "winrate": 51.1},
        {"label": "20-25m", "lo_s": 1200, "hi_s": 1500, "wins": 96,
         "games": 199, "winrate": 48.2},
        {"label": "30-35m", "lo_s": 1800, "hi_s": 2100, "wins": 0,
         "games": 1, "winrate": None},
        {"label": "35m+", "lo_s": 2100, "hi_s": None, "wins": 1,
         "games": 3, "winrate": None},
    ],
}

_READ = """() => {
  const host = document.getElementById('bi-duration-mount');
  const chart = host.querySelector('.dw-chart');
  const vis = (el) => {
    const c = el.cloneNode(true);
    c.querySelectorAll('.dw-sr').forEach((n) => n.remove());
    return c.textContent.replace(/\\s+/g, ' ').trim();
  };
  const srOf = (el) => {
    const sr = el.querySelector('.dw-sr');
    if (!sr) return null;
    const b = sr.getBoundingClientRect();
    return {text: sr.textContent, w: b.width, h: b.height,
            pos: getComputedStyle(sr).position};
  };
  const rows = [...host.querySelectorAll('.dw-row')].map((row) => {
    const r = row.getBoundingClientRect();
    const lab = row.querySelector('.dw-label');
    const val = row.querySelector('.dw-val');
    return {
      role: row.getAttribute('role'), h: r.height,
      label: vis(lab), labelSr: srOf(lab),
      labelHidden: [...lab.querySelectorAll('[aria-hidden="true"]')]
        .map((n) => n.textContent),
      val: vis(val),
      valSr: [...val.querySelectorAll('.dw-sr')].map((n) => n.textContent),
      valHidden: [...val.querySelectorAll('[aria-hidden="true"]')]
        .map((n) => n.textContent),
      trackHidden: row.querySelector('.dw-track').getAttribute('aria-hidden'),
      boxes: [lab, row.querySelector('.dw-track'), val].map((el) => {
        const b = el.getBoundingClientRect();
        return [b.x, b.y, b.width, b.height].map((v) => Math.round(v * 100) / 100);
      }),
    };
  });
  const srBoxes = [...host.querySelectorAll('.dw-sr')].map((n) => {
    const b = n.getBoundingClientRect();
    return [b.width, b.height, getComputedStyle(n).position];
  });
  const cap = host.querySelector('.dw-caption');
  return {
    chartRole: chart ? chart.getAttribute('role') : null,
    chartName: chart ? chart.getAttribute('aria-label') : null,
    rows, srBoxes,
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
            "**/data/ui_mock/duration_winrate.json",
            lambda route: route.fulfill(status=200, content_type="application/json",
                                        body=json.dumps(body)),
        )
    page.goto(mock_server.url + "/?ui_mock=1#build-insights",
              wait_until="domcontentloaded", timeout=15_000)
    page.wait_for_selector("#bi-tabs .bi-tab[data-bi-tab='duration']",
                           timeout=10_000)
    page.click("#bi-tabs .bi-tab[data-bi-tab='duration']")
    page.wait_for_selector("#bi-duration-mount .dw-modes", timeout=10_000)
    return ctx, page, errors


def _read(mock_server, pw_browser, body=None, width=1920, height=920,
          ready=".dw-row"):
    ctx, page, errors = _open(mock_server, pw_browser, body=body,
                              width=width, height=height)
    try:
        page.wait_for_selector(f"#bi-duration-mount {ready}", timeout=10_000)
        r = page.evaluate(_READ)
        snap = page.locator("#bi-duration-mount").aria_snapshot()
    finally:
        page.close()
        ctx.close()
    return r, snap, errors


def _lines(snap):
    return [ln.strip() for ln in snap.splitlines()]


def test_the_chart_is_a_named_list_of_buckets(mock_server, pw_browser):
    r, snap, errors = _read(mock_server, pw_browser, body=_THIN)
    assert r["chartRole"] == "list", r
    assert r["chartName"] == "Win % by game length", r
    assert [x["role"] for x in r["rows"]] == ["listitem"] * 5, r["rows"]
    assert '- list "Win % by game length":' in _lines(snap), snap
    assert {x["trackHidden"] for x in r["rows"]} == {"true"}, r["rows"]
    assert not errors, errors[:3]


def test_each_bucket_speaks_its_length_win_rate_and_games(mock_server, pw_browser):
    _, snap, errors = _read(mock_server, pw_browser, body=_THIN)
    items = [ln[len("- listitem: "):] for ln in _lines(snap)
             if ln.startswith("- listitem: ")]
    assert items == [
        "under 15 minutes 56.2%, 379 games",
        "15 to 20 minutes 51.1%, 849 games",
        "20 to 25 minutes 48.2%, 199 games",
        "30 to 35 minutes not available, 1 game",
        "35 minutes and longer not available, 3 games",
    ], snap
    # No dash and no "n=" reaches the tree from a bucket row.
    assert not [i for i in items if "-" in i or "n=" in i], items
    assert not errors, errors[:3]


def test_the_thin_bucket_still_paints_its_dash(mock_server, pw_browser):
    r, _, errors = _read(mock_server, pw_browser, body=_THIN)
    thin = r["rows"][4]
    assert thin["label"] == "35m+", thin
    assert thin["labelHidden"] == ["35m+"], thin
    assert thin["labelSr"]["text"] == "35 minutes and longer", thin
    assert thin["val"] == "-n=3", thin
    assert thin["valHidden"] == ["-", "n=3"], thin
    assert thin["valSr"] == ["not available, 3 games"], thin
    full = r["rows"][0]
    assert full["val"] == "56.2%n=379", full
    assert full["valHidden"] == ["56.2%", "n=379"], full
    assert full["valSr"] == ["56.2%, 379 games"], full
    # Every hidden word is a 1px clipped absolute box: drawn nowhere. Two per
    # row, the caption's dash, and (S144-U-401) the caption's game count.
    assert len(r["srBoxes"]) == 2 * 5 + 2, r["srBoxes"]
    for w, h, pos in r["srBoxes"]:
        assert w <= 1 and h <= 1 and pos == "absolute", r["srBoxes"]
    assert not errors, errors[:3]


def test_the_caption_speaks_not_available_for_its_dash(mock_server, pw_browser):
    r, snap, errors = _read(mock_server, pw_browser, body=_THIN)
    assert r["caption"].endswith(
        'Buckets under 5 games show "-" (too thin to trust).'), r["caption"]
    flat = " ".join(_lines(snap))
    assert "Buckets under 5 games show not available (too thin to trust)." \
        in flat, snap
    assert 'show \\"-\\"' not in flat and 'show "-"' not in flat, snap
    assert not errors, errors[:3]


def test_every_stock_bucket_is_spoken_from_its_bounds(mock_server, pw_browser):
    r, _, errors = _read(mock_server, pw_browser)
    body = json.loads(_FIXTURE.read_text(encoding="utf-8"))
    want = []
    for b in body["buckets"]:
        lo, hi = b["lo_s"], b["hi_s"]
        if hi is None:
            want.append(f"{lo // 60} minutes and longer")
        elif lo == 0:
            want.append(f"under {hi // 60} minutes")
        else:
            want.append(f"{lo // 60} to {hi // 60} minutes")
    assert [x["labelSr"]["text"] for x in r["rows"]] == want, r["rows"]
    assert [x["label"] for x in r["rows"]] == [b["label"] for b in body["buckets"]]
    assert [x["valSr"] for x in r["rows"]] == [
        [f"{b['winrate']:.1f}%, {b['games']} games"]
        for b in body["buckets"]]
    assert not errors, errors[:3]


def test_a_bucket_without_bounds_keeps_its_label_spoken(mock_server, pw_browser):
    body = json.loads(json.dumps(_THIN))
    body["buckets"][1]["lo_s"] = None
    body["buckets"][2]["hi_s"] = 1200
    body["buckets"][2]["lo_s"] = 1500
    r, snap, errors = _read(mock_server, pw_browser, body=body)
    for row, label in zip(r["rows"][1:3], ("15-20m", "20-25m"), strict=True):
        assert row["label"] == label, row
        assert row["labelSr"] is None and row["labelHidden"] == [], row
    assert "- listitem: 15-20m 51.1%, 849 games" in _lines(snap), snap
    assert not errors, errors[:3]


@pytest.mark.parametrize(("width", "height"), _VIEWPORTS, ids=_IDS)
def test_the_chart_paints_as_before(mock_server, pw_browser, width, height):
    r, _, errors = _read(mock_server, pw_browser, body=_THIN,
                         width=width, height=height)
    # One row height, the value box right of the bar on one line, nothing
    # sideways.
    assert len({round(x["h"], 2) for x in r["rows"]}) == 1, r["rows"]
    for x in r["rows"]:
        lab, track, val = x["boxes"]
        assert lab[0] < track[0] < val[0], x
        assert abs(lab[1] - val[1]) <= 4, x
    assert r["overflow"] <= 0, r["overflow"]
    assert not errors, errors[:3]


def test_the_empty_state_carries_no_hidden_text(mock_server, pw_browser):
    body = dict(_THIN, n=0, buckets=[])
    r, _, errors = _read(mock_server, pw_browser, body=body, ready=".dw-empty")
    assert r["rows"] == [] and r["srBoxes"] == [], r
    assert r["chartRole"] is None, r
    assert not errors, errors[:3]
