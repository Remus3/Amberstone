"""S144-U-742: the overlay stats panel is one table a screen reader can walk.

tests/snapshot_panels/test_overlay_stats_table_names_s144u742.py

The overlay stats mini-panel (#am-statspanel, w-stats,
web/js/panels/stats_panel.js) paints a You vs rank-average compare: a
bracket sigil ("mid") and a provenance badge ("Gold estimate"), a column
head ("You" / "Avg"), then one row per metric ("LVL" / "CS" / "KDA" / "KP")
with a You cell and an Avg cell. Before this pin Chromium's accessibility
tree for it (CDP Accessibility, real ?overlay=1 page) was about twenty loose
texts in bare generics: "mid", "GOLD ESTIMATE", "You", "Avg", "LVL", "11",
"-", "CS", ... Nothing named the panel, nothing tied a value to its metric or
its column, "LVL" / "CS" / "KP" were read as letters and "-" as a dash.

The contract pinned here, read from Chromium's own accessibility tree on the
real overlay page:
- the panel exposes exactly one table, named by its caption
  "You vs rank average: <provenance>, <bracket> game";
- its header row is "Stat" / "You" / "Rank average"; each body row is a row
  header naming the metric in words ("Level", "Creep score", "KDA ratio",
  "Kill participation") and the two values; a KP value says "%"; an empty You
  cell says "no data" and an empty Avg cell "no benchmark";
- the painted bracket, badge, head and rows are hidden from the tree, so
  nothing is read twice, and their painted text is unchanged;
- a repaint of the same mode updates the spoken cells in place.
"""
from __future__ import annotations

import json
from urllib.parse import parse_qs, urlparse

import pytest

from tests.snapshot_panels.test_overlay_launcher_menu_names_s144u738 import _ax
from tests.snapshot_panels.test_overlay_stats_brawl_no_benchmark import _GOLD_SR
from tests.snapshot_panels.test_overlay_view import _open_overlay

_MOUNT = "#am-statspanel"

# Sets the shared rank tier, renders the REAL panel for each lc in turn (same
# mode, so the scaffold is reused like a live repaint), waits for the bench
# fetch to settle, then reads the painted panel.
_RENDER = """
async ([lcs, mode, tier]) => {
  localStorage.setItem('rc-pgr-rank-tier', tier);
  const m = await import('/js/panels/stats_panel.js');
  m._resetStatsPanel();
  const mount = document.getElementById('am-statspanel');
  const q = s => Array.from(mount.querySelectorAll(s)).map(e => e.textContent);
  for (const lc of lcs) {
    m.renderStatsPanel(lc, { mode });
    await new Promise(r => setTimeout(r, 500));
  }
  return {
    hidden: mount.hidden,
    bracket: (mount.querySelector('.sp-bracket') || {}).textContent,
    src: (mount.querySelector('.sp-src') || {}).textContent,
    head: q('.sp-colhead span'),
    metrics: q('.sp-row .sp-metric'),
    you: q('.sp-row .sp-you'),
    bench: q('.sp-row .sp-bench-cell'),
  };
}
"""


def _fulfil(source="static", n=3, stats=None):
    cell = _GOLD_SR if stats is None else stats

    def handler(route):
        qs = parse_qs(urlparse(route.request.url).query)
        body = {"ok": True, "tier": qs.get("tier", [""])[0],
                "mode": qs.get("mode", [""])[0],
                "bracket": qs.get("bracket", ["mid"])[0], "role": "all",
                "source": source, "n": n, "stats": cell,
                "cached": False, "elapsed_ms": 0}
        route.fulfill(status=200, content_type="application/json",
                      body=json.dumps(body))
    return handler


def _lc(level=11, cs=136, kda="5/3/1", secs=1200, kp="32%"):
    lc = {"hp_max": 1000, "level": level, "cs": cs, "kda": kda,
          "game_time_s": secs}
    if kp is not None:
        lc["kill_participation_pct"] = kp
    return lc


_HEAD = ["Stat", "You", "Rank average"]
_SR_METRICS = ["LVL", "CS", "KDA", "KP"]

# name: (lcs, mode, tier, route kwargs,
#        painted {bracket, src, metrics, you, bench},
#        table name, spoken texts after the caption)
_CASES = {
    "sr_gold_estimate": (
        [_lc()], "sr", "gold", {},
        {"bracket": "mid", "src": "Gold estimate", "metrics": _SR_METRICS,
         "you": ["11", "136", "2.0", "32"], "bench": ["-", "205", "2.5", "58"]},
        "You vs rank average: Gold estimate, mid game",
        _HEAD + ["Level", "11", "no benchmark",
                 "Creep score", "136", "205",
                 "KDA ratio", "2.0", "2.5",
                 "Kill participation", "32%", "58%"],
    ),
    "sr_live_average_repaint": (
        [_lc(), _lc(level=12, cs=150, kda="6/3/3", secs=1300, kp="40%")],
        "sr", "platinum", {"source": "live"},
        {"bracket": "mid", "src": "Platinum live avg", "metrics": _SR_METRICS,
         "you": ["12", "150", "3.0", "40"], "bench": ["-", "205", "2.5", "58"]},
        "You vs rank average: Platinum live average, mid game",
        _HEAD + ["Level", "12", "no benchmark",
                 "Creep score", "150", "205",
                 "KDA ratio", "3.0", "2.5",
                 "Kill participation", "40%", "58%"],
    ),
    "no_tier_early_no_kp": (
        [_lc(level=4, cs=22, kda="0/0/0", secs=300, kp=None)], "sr", "off", {},
        {"bracket": "early", "src": "set rank", "metrics": _SR_METRICS,
         "you": ["4", "22", "0.0", "-"], "bench": ["-", "-", "-", "-"]},
        "You vs rank average: no rank tier set, early game",
        _HEAD + ["Level", "4", "no benchmark",
                 "Creep score", "22", "no benchmark",
                 "KDA ratio", "0.0", "no benchmark",
                 "Kill participation", "no data", "no benchmark"],
    ),
    "tier_cell_without_averages": (
        [_lc()], "aram", "gold", {"n": 0, "stats": {}},
        {"bracket": "mid", "src": "Gold -", "metrics": _SR_METRICS,
         "you": ["11", "136", "2.0", "32"], "bench": ["-", "-", "-", "-"]},
        "You vs rank average: Gold, no averages, mid game",
        _HEAD + ["Level", "11", "no benchmark",
                 "Creep score", "136", "no benchmark",
                 "KDA ratio", "2.0", "no benchmark",
                 "Kill participation", "32%", "no benchmark"],
    ),
    "arena_no_benchmark": (
        [_lc()], "arena", "gold", {},
        {"bracket": "mid", "src": "no benchmark", "metrics": ["LVL", "KDA"],
         "you": ["11", "2.0"], "bench": ["-", "-"]},
        "You vs rank average: no benchmark for this mode, mid game",
        _HEAD + ["Level", "11", "no benchmark",
                 "KDA ratio", "2.0", "no benchmark"],
    ),
}


def _render(pw_browser, mock_server, case):
    lcs, mode, tier, route_kw, painted, name, spoken = _CASES[case]
    ctx, page, errors = _open_overlay(pw_browser, mock_server)
    try:
        page.route("**/api/rank-tier-bench*", _fulfil(**route_kw))
        got = page.evaluate(_RENDER, [lcs, mode, tier])
        cdp = ctx.new_cdp_session(page)
        tables = _ax(page, cdp, _MOUNT, role="table")
        texts = [t["name"] for t in _ax(page, cdp, _MOUNT, role="StaticText")]
        heads = [t["name"] for t in _ax(page, cdp, _MOUNT, role="columnheader")]
        rowheads = [t["name"] for t in _ax(page, cdp, _MOUNT, role="rowheader")]
        cells = [t["name"] for t in _ax(page, cdp, _MOUNT, role="cell")]
    finally:
        ctx.close()
    return got, tables, texts, heads, rowheads, cells, errors


@pytest.mark.parametrize("case", list(_CASES))
def test_stats_panel_is_one_named_table(mock_server, pw_browser, case):
    _lcs, _mode, _tier, _kw, painted, name, spoken = _CASES[case]
    got, tables, texts, heads, rowheads, cells, errors = _render(
        pw_browser, mock_server, case)

    assert got["hidden"] is False, got
    assert got["head"] == ["", "You", "Avg"], f"painted head moved: {got}"
    for key, want in painted.items():
        assert got[key] == want, f"painted {key} moved: {got}"

    assert len(tables) == 1, f"the panel must expose one table, got {tables}"
    assert tables[0]["name"] == name, (
        f"the table must be named by its caption, got {tables[0]}"
    )
    assert texts == [name, *spoken], (
        "the painted bracket / badge / head / rows must not be read loose, "
        f"and each cell must speak its value in words, got {texts}"
    )
    assert heads == _HEAD, heads
    rows = [spoken[i] for i in range(3, len(spoken), 3)]
    assert rowheads == rows, f"each body row must be headed by its metric, got {rowheads}"
    values = [v for i, v in enumerate(spoken[3:]) if i % 3]
    assert cells == values, f"each value must be a table cell, got {cells}"
    assert errors == [], errors
