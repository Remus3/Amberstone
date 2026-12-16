"""
tests/snapshot_panels/test_pgr_kp_standout_band_render_s144u927.py
Headless render pin for S144-U-927: the Post Game Review "What went right"
column never calls a KP "High team-fight participation" while the KP stat
right above it paints that KP's benchmark band as AVG.

The producer half is pinned by tests/test_pgr_kp_standout_band_s144u927.py.
Here real headless Chromium paints the shipped ?ui_mock=1 ARAM Post Game
Review (web/data/ui_mock/last_match_aram.json, served as-is or with its KP
moved to 74 percent, which the fixture's own ARAM|short bench, p75 77.1,
bands AVG) at 1920x1080 and 1920x920, and reads:
  - #lm-kp-bench (web/js/panels/last_match.js _setBenchSub) - the band
    painted under the KP stat;
  - #lm-qr-right (_renderQrColumn) - the column's row texts and each row's
    data-tt-html why.
The served quick_review is always the producer's own output for the served
match row, never hand text.
"""
import copy
import json
from pathlib import Path

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

ROOT = Path(__file__).resolve().parents[2]
ARAM_FX = ROOT / "web" / "data" / "ui_mock" / "last_match_aram.json"
STANDOUT = "High team-fight participation"
FILLER = "No standout positives this match"

_READ = """() => {
  const ul = document.getElementById('lm-qr-right');
  const li = ul ? [...ul.querySelectorAll('li')] : [];
  const b = document.getElementById('lm-kp-bench');
  const kp = document.getElementById('lm-kp');
  return {
    texts: li.map((x) => x.textContent.trim()),
    whys: li.map((x) => x.getAttribute('data-tt-html')),
    bench: b && !b.hidden ? b.textContent.trim() : null,
    kp: kp ? kp.textContent.trim() : null,
    overflow: document.documentElement.scrollWidth
              - document.documentElement.clientWidth,
  };
}"""


def _fixture(kp=None, quiet=False):
    from dashboard.builders_last_match import _compute_quick_review
    fx = copy.deepcopy(json.loads(ARAM_FX.read_text(encoding="utf-8")))
    m = fx["match"]
    if kp is not None:
        m["kp_pct"] = kp
        bench = m["carry_normalized"]["kp_pct"]
        bench["value"] = kp
        from core.carry_benchmarks import band
        bench["band"] = band(kp, bench)
    if quiet:
        m.update({"kills": 2, "deaths": 6, "assists": 3, "grade": "C",
                  "kda_str": "2/6/3", "kda_ratio": 0.83})
    fx["quick_review"] = _compute_quick_review(m, [])
    return fx


def _paint(mock_server, pw_browser, fx, height):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(
        ignore_https_errors=True, viewport={"width": 1920, "height": height})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    body = json.dumps(fx)
    page.route("**/data/ui_mock/last_match_aram.json*",
               lambda route: route.fulfill(
                   status=200, content_type="application/json", body=body))
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    want = fx["quick_review"]["right"][0]["text"]
    try:
        page.goto(mock_server.url + "/?ui_mock=1&mode=aram#last-match",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_function(
            "(() => { const ul = document.getElementById('lm-qr-right');"
            " return !!(ul && [...ul.querySelectorAll('li')].some("
            " (x) => x.textContent.trim() === " + json.dumps(want) + ")); })()",
            timeout=10_000,
        )
        r = page.evaluate(_READ)
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    return r


@pytest.mark.parametrize("height", [1080, 920])
def test_an_avg_band_kp_is_not_painted_as_a_standout(
        mock_server, pw_browser, height):
    fx = _fixture(kp=74.0)
    assert fx["match"]["carry_normalized"]["kp_pct"]["band"] == "avg"
    r = _paint(mock_server, pw_browser, fx, height)
    assert r["bench"] is not None and r["bench"].startswith("AVG"), r
    assert r["texts"] == [x["text"] for x in fx["quick_review"]["right"]], r
    assert not any(t.startswith(STANDOUT) for t in r["texts"]), r
    assert r["texts"] and r["texts"][0].startswith("Top-tier"), r
    assert r["overflow"] <= 0, r


@pytest.mark.parametrize("height", [1080, 920])
def test_a_vetoed_quiet_game_paints_the_benchmark_note(
        mock_server, pw_browser, height):
    fx = _fixture(kp=74.0, quiet=True)
    r = _paint(mock_server, pw_browser, fx, height)
    assert r["bench"] is not None and r["bench"].startswith("AVG"), r
    assert r["texts"] == [FILLER], r
    want = fx["quick_review"]["right"][0]["why"]
    assert r["whys"] == [want], r
    assert "KP>=70% and above its p75 of 77.1%" in want, want


@pytest.mark.parametrize("height", [1080, 920])
def test_the_shipped_aram_mock_still_paints_its_high_kp_standout(
        mock_server, pw_browser, height):
    # Control: 85 percent KP bands HIGH (p75 77.1), and the column agrees.
    fx = _fixture()
    shipped = json.loads(ARAM_FX.read_text(encoding="utf-8"))
    assert fx["quick_review"]["right"] == shipped["quick_review"]["right"]
    r = _paint(mock_server, pw_browser, fx, height)
    assert r["bench"] is not None and r["bench"].startswith("HIGH"), r
    assert f"{STANDOUT} (85% KP)" in r["texts"], r
