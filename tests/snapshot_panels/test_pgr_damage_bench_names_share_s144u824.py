"""
tests/snapshot_panels/test_pgr_damage_bench_names_share_s144u824.py
The Post Game Review Damage cell's benchmark line says it rates a SHARE
(session 144, lane uiux, S144-U-824).

Defect (measured headless on the prior tree, ?ui_mock=1&mode=<m>#last-match,
1920x1080): the hero stats grid paints the Damage cell's value as the raw
damage dealt to champions (`_fmtThousands(dmg.dealt_to_champs)`, "28.4k" on
the SR fixture), but its benchmark sub-line is built from
carry_normalized.dmg_share_pct - the player's percent of the team's
champion damage - and read "HIGH - p50 23". The reader saw "28.4k" over
"p50 23" with no unit and no word saying the band and median are a share,
and the share the band was computed on (27.6) was painted nowhere. The
Gold% and KP% cells do not have the problem: their value line already is
the benchmarked percent.

Ruling: the Damage benchmark line names the share it rates and its unit,
"<BAND> - <share>% share, p50 <p50>%" ("HIGH - 28% share, p50 23%"). A
share value that is not a finite number keeps the band and median and
still names the unit, "<BAND> - share p50 <p50>%". KP% and Gold% keep
"<BAND> - p50 <n>". The historical PGR (historical_pgr.js, its own copy of
the helper) paints the same line.

The share line is two unbreakable groups (.lm-bench-part, white-space
nowrap), "HIGH - 28% share," and "p50 23%". Measured on the SR fixture:
one line at 1600 wide and up and at 920 / 480; at 1440 / 1366 / 1280 the
stats column is narrow and it breaks once, between the groups (43 px, the
height the old "HIGH - p50 23" already took at 1366 and 1280), with the
grid cells' left / right bounds unchanged at 1366 and 1280 and no two
cells overlapping. Unbroken text wrapped to four lines at 1366.

Every expected string is computed from the fixture's own
carry_normalized block, never restated.
"""
import json
from pathlib import Path

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

ROOT = Path(__file__).resolve().parent.parent.parent
MOCK = ROOT / "web" / "data" / "ui_mock"

_READ = """() => {
  const b = (id) => {
    const el = document.getElementById(id);
    if (!el) return null;
    const r = el.getBoundingClientRect();
    const lh = parseFloat(getComputedStyle(el).lineHeight)
      || parseFloat(getComputedStyle(el).fontSize) * 1.3;
    return {hidden: el.hidden, text: el.textContent.trim(),
            display: getComputedStyle(el).display,
            right: r.right, height: r.height, lineHeight: lh};
  };
  const body = document.getElementById('lm-body').getBoundingClientRect();
  const parts = Array.from(document.querySelectorAll(
    '#lm-dmg-bench > .lm-bench-part')).map((p) => ({
      text: p.textContent, height: p.getBoundingClientRect().height,
      wrap: getComputedStyle(p).whiteSpace}));
  const cells = Array.from(document.querySelectorAll(
    '#lm-body .lm-hero-stats-grid > *')).map((c) => c.getBoundingClientRect())
    .filter((c) => c.width > 0);
  let overlaps = 0;
  for (let i = 0; i < cells.length; i++) {
    for (let j = i + 1; j < cells.length; j++) {
      const a = cells[i], c = cells[j];
      if (a.left < c.right - 0.5 && c.left < a.right - 0.5
          && a.top < c.bottom - 0.5 && c.top < a.bottom - 0.5) overlaps++;
    }
  }
  return {
    kp: b('lm-kp-bench'), gold: b('lm-gold-share-bench'),
    dmg: b('lm-dmg-bench'), damage: b('lm-damage'),
    bodyRight: body.right, parts, overlaps,
    pageOverflow: document.documentElement.scrollWidth - window.innerWidth,
  };
}"""


def _r(x):
    # Math.round for the non-negative values a share or median can hold.
    return int(x + 0.5)


def _band(metric):
    return metric["band"] if metric["band"] in ("high", "low") else "avg"


def _plain(metric):
    return f"{_band(metric).upper()} - p50 {_r(metric['p50'])}"


def _share(metric):
    return (f"{_band(metric).upper()} - {_r(metric['value'])}% share, "
            f"p50 {_r(metric['p50'])}%")


def _open(mock_server, pw_browser, mode, width, height):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(
        ignore_https_errors=True, viewport={"width": width, "height": height})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.goto(mock_server.url + f"/?ui_mock=1&mode={mode}#last-match",
              wait_until="domcontentloaded", timeout=15_000)
    page.wait_for_function(
        "(() => { const t = document.getElementById('lm-mode-tag');"
        " const v = t ? t.textContent.trim() : '';"
        " return v !== '' && v !== '-'; })()",
        timeout=10_000,
    )
    return ctx, page, errors


@pytest.mark.parametrize(("mode", "width", "height"), [
    ("sr", 1920, 1080), ("sr", 1920, 920), ("sr", 1600, 900),
    ("sr", 1440, 900), ("sr", 1366, 768), ("sr", 1280, 720),
    ("sr", 920, 1280), ("sr", 480, 900),
    ("aram", 1920, 1080), ("arena", 1920, 1080), ("brawl", 1920, 1080),
])
def test_the_damage_bench_line_names_its_share(
        mock_server, pw_browser, mode, width, height):
    cn = json.loads((MOCK / f"last_match_{mode}.json").read_text(
        encoding="utf-8"))["match"]["carry_normalized"]
    ctx, page, errors = _open(mock_server, pw_browser, mode, width, height)
    try:
        r = page.evaluate(_READ)
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    dmg = r["dmg"]
    assert dmg["hidden"] is False and dmg["display"] != "none", dmg
    assert dmg["text"] == _share(cn["dmg_share_pct"]), dmg
    # Control: the cells whose value line IS the benchmarked percent keep
    # the short form.
    assert r["kp"]["text"] == _plain(cn["kp_pct"]), r["kp"]
    assert r["gold"]["text"] == _plain(cn["gold_share_pct"]), r["gold"]
    # Two unbreakable groups, each one line; the whole line breaks at
    # most once (between them), and is one line wherever the column has
    # room (1600 wide and up, and the stacked 920 / 480 layouts).
    head, tail = dmg["text"].rsplit(" p50 ", 1)
    assert [p["text"] for p in r["parts"]] == [head, "p50 " + tail], r["parts"]
    for p in r["parts"]:
        assert p["wrap"] == "nowrap", p
        assert p["height"] <= dmg["lineHeight"] * 1.5, p
    lines = 1 if width >= 1600 or width <= 920 else 2
    assert dmg["height"] <= dmg["lineHeight"] * (lines + 0.5), (lines, dmg)
    assert r["overlaps"] == 0, r["overlaps"]
    assert dmg["right"] <= r["bodyRight"] + 0.5, (dmg, r["bodyRight"])
    assert r["pageOverflow"] <= 0, r["pageOverflow"]


_HIST_TS = "2026-05-30 21:15:00"


def _hist_payload(dmg_metric):
    return {
        "found": True, "history_count": 5,
        "match": {
            "id": 412, "timestamp": _HIST_TS, "mode": "SR",
            "champion": "Orianna", "grade": "S", "kda_str": "12/2/14",
            "kda_ratio": 13.0, "duration_s": 1600, "kills": 12, "deaths": 2,
            "assists": 14, "cs": 230, "cs_per_min": 8.6, "gold": 15800,
            "gold_per_min": 593, "kp_pct": 72, "label": "", "ds_picks": [],
            "enriched": None, "dmg_share_pct": 27.4,
            "carry_normalized": {
                "bench_key": "BOTTOM|mid",
                "kp_pct": {"value": 62.0, "p25": 41.2, "p50": 52.0,
                           "p75": 63.5, "n": 238, "band": "avg"},
                "gold_share_pct": {"value": 24.1, "p25": 19.8, "p50": 21.6,
                                   "p75": 23.9, "n": 240, "band": "high"},
                "dmg_share_pct": dmg_metric,
            },
        },
        "quick_review": {"right": [], "wrong_team": [], "my_chronic": []},
    }


_HIST_SHARE = {"value": 27.4, "p25": 21.0, "p50": 26.3, "p75": 31.8,
               "n": 240, "band": "avg"}
_HIST_JUNK = {"value": "n/a", "p25": 21.0, "p50": 26.3, "p75": 31.8,
              "n": 240, "band": "low"}


@pytest.mark.parametrize(("metric", "expected"), [
    (_HIST_SHARE, "AVG - 27% share, p50 26%"),
    # A share value that is not a number keeps band and median, still
    # naming the unit.
    (_HIST_JUNK, "LOW - share p50 26%"),
])
def test_the_historical_pgr_damage_bench_names_its_share(
        mock_server, pw_browser, metric, expected):
    payload = _hist_payload(metric)
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(
        ignore_https_errors=True, viewport={"width": 1920, "height": 1080})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))

    def _handler(route):
        if "match_ts=" in route.request.url:
            return route.fulfill(status=200, content_type="application/json",
                                 body=json.dumps(payload))
        return route.continue_()

    page.route("**/api/last-match*", _handler)
    try:
        page.goto(mock_server.url + "/#history",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_selector("#hpgr-dmg-bench", state="attached",
                               timeout=10_000)
        page.evaluate(
            "(ts) => import('/js/panels/historical_pgr.js')"
            ".then((m) => m.renderHistoricalPgr(ts))", _HIST_TS)
        page.wait_for_function(
            "document.getElementById('hpgr-champion-name')"
            ".textContent.trim() === 'Orianna'", timeout=10_000)
        page.wait_for_function(
            "!document.getElementById('hpgr-dmg-bench').hidden",
            timeout=10_000)
        dmg = page.evaluate(
            "document.getElementById('hpgr-dmg-bench').textContent.trim()")
        kp = page.evaluate(
            "document.getElementById('hpgr-kp-bench').textContent.trim()")
        parts = page.evaluate(
            "Array.from(document.querySelectorAll("
            "'#hpgr-dmg-bench > .lm-bench-part'))"
            ".map((p) => [p.textContent, getComputedStyle(p).whiteSpace])")
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    assert dmg == expected, dmg
    head, tail = expected.rsplit(" p50 ", 1)
    assert parts == [[head, "nowrap"], ["p50 " + tail, "nowrap"]], parts
    assert kp == "AVG - p50 52", kp
