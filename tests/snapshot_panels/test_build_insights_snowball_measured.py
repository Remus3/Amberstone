"""
tests/snapshot_panels/test_build_insights_snowball_measured.py
S144-U-565 (s144 uiux cycle 525): the Build Insights Snowball tab mock is
what GET /api/snowball-elasticity really returns.

WHY. web/js/panels/snowball_elasticity.js asks /api/snowball-elasticity
with no parameter (SR-only surface), and the route
(dashboard/routes_snowball_elasticity.py) serves
core/snowball_elasticity.compute_snowball_elasticity() over
data/rewind_history.db. web/data/ui_mock/snowball_elasticity.json
(?ui_mock=1#build-insights, Snowball) carried the win rates of the
2026-07-05 backend measurement (LEDGER 786: 10 min n 630, 20 min n 539)
but games counts no measurement produced: its 20 min checkpoint split
82 / 118 / 118 / 143 / 78 games, the 10 min spread again, so the two
open-ended buckets (a 2500+ gold lead or deficit) held FEWER games at
20 min (160) than at 10 min (171). The gold gap widens with the clock:
MEASURED (s144 uiux cycle 525, read-only, data/rewind_history.db) the
20 min checkpoint splits 164 / 63 / 55 / 70 / 189 (353 of 541 games in
the open-ended buckets, against 185 of 632 at 10 min).

Ruling: the fixture carries the measured payload (every producer key in
its order, the route's cached / elapsed_ms after them, plus the mock /
note keys every ui_mock fixture carries). Both chips still read
snowball-prone. The measured values exposed one render defect: at 320
the 20 min "Behind 2.5k+" label (109 px at --fs-sm) beside
"11.0% n=164" (94 px) overran its 204 px row and wrapped onto two
lines (test_build_insights_chart_tabs_narrow red at 320). At 480 and
under the label now takes --fs-xs and the two gaps --space-1
(web/css/panels/snowball_elasticity.css); the value keeps --fs-sm. No
JS or token changes.

Drive path: /?ui_mock=1#build-insights, the Snowball tab opened through
its real tab button (the recipe of test_snowball_elasticity_spoken).
"""
import json
import sys
from pathlib import Path

import pytest

from core import smoothed_rates, snowball_elasticity
from tests.snapshot_panels.conftest import _WS_STUB

_REPO = Path(__file__).resolve().parents[2]
_FIXTURE = _REPO / "web" / "data" / "ui_mock" / "snowball_elasticity.json"
_PANEL_JS = _REPO / "web" / "js" / "panels" / "snowball_elasticity.js"
_ROUTE = _REPO / "dashboard" / "routes_snowball_elasticity.py"

# MEASURED (label, wins, games) per checkpoint, behind -> ahead.
_MEASURED = {
    "10min": [("behind_big", 10, 87), ("behind", 52, 126),
              ("even", 90, 180), ("ahead", 99, 141),
              ("ahead_big", 86, 98)],
    "20min": [("behind_big", 18, 164), ("behind", 26, 63),
              ("even", 35, 55), ("ahead", 47, 70),
              ("ahead_big", 164, 189)],
}
# MEASURED rates (winrate, winrate_smoothed) - what the producer rounds.
_RATES = {
    "10min": [(11.5, 12.4), (41.3, 41.4), (50.0, 50.0), (70.2, 69.9),
              (87.8, 87.0)],
    "20min": [(11.0, 11.4), (41.3, 41.5), (63.6, 63.2), (67.1, 66.7),
              (86.8, 86.4)],
}
_TOP_KEYS = ["mock", "note", "ok", "mode", "min_bucket_n", "checkpoints",
             "cached", "elapsed_ms"]
_BUCKET_KEYS = ["label", "lo", "hi", "wins", "games", "winrate",
                "winrate_smoothed"]

_VIEWPORTS = [(1920, 1080), (1920, 920)]
_IDS = [f"{w}x{h}" for w, h in _VIEWPORTS]

_READ = """() => {
  const host = document.getElementById('bi-snowball-mount');
  const vis = (el) => {
    const c = el.cloneNode(true);
    c.querySelectorAll('.se-sr').forEach((n) => n.remove());
    return c.textContent.replace(/\\s+/g, ' ').trim();
  };
  const srs = (el) => [...el.querySelectorAll('.se-sr')]
    .map((n) => n.textContent);
  const px = (el) => parseFloat(getComputedStyle(el).fontSize);
  const hr = host.getBoundingClientRect();
  const cps = [...host.querySelectorAll('.se-cp')].map((cp) => {
    const head = cp.querySelector('.se-cp-head');
    const chip = head.querySelector('.se-chip');
    return {
      head: vis(head), headSr: srs(head),
      chip: chip ? vis(chip) : null,
      rows: [...cp.querySelectorAll('.se-row')].map((row) => {
        const lab = row.querySelector('.se-label');
        const val = row.querySelector('.se-val');
        const fill = row.querySelector('.se-fill');
        const r = row.getBoundingClientRect();
        return {
          label: vis(lab), labelSr: srs(lab),
          val: vis(val), valSr: srs(val),
          fill: fill.style.width,
          minPx: Math.min(px(lab), px(val),
            px(val.querySelector('.se-n'))),
          right: Math.round(r.right), bottom: Math.round(r.bottom),
          controls: row.querySelectorAll(
            'a, button, input, select, [tabindex]').length,
        };
      }),
    };
  });
  const se = document.scrollingElement;
  return {
    cps,
    hostRight: Math.round(hr.right),
    hostOverflow: host.scrollWidth - host.clientWidth,
    pageOverflow: se.scrollWidth - se.clientWidth,
    innerW: window.innerWidth,
    innerH: window.innerHeight,
    text: host.textContent,
  };
}"""


def _fixture():
    return json.loads(_FIXTURE.read_text(encoding="utf-8"))


def test_premise_the_page_asks_the_parameterless_sr_route():
    js = _PANEL_JS.read_text(encoding="utf-8")
    assert "? '/data/ui_mock/snowball_elasticity.json'" in js
    assert ": '/api/snowball-elasticity';" in js
    route = _ROUTE.read_text(encoding="utf-8")
    assert "snowball_elasticity.compute_snowball_elasticity()" in route
    assert snowball_elasticity.DEFAULT_MODE == "sr"
    assert [k for k, _ in snowball_elasticity.CHECKPOINTS] == list(_MEASURED)
    assert [b[0] for b in snowball_elasticity.DEFAULT_BUCKETS] == [
        lab for lab, _w, _g in _MEASURED["10min"]]


def test_the_fixture_is_the_measured_payload():
    fx = _fixture()
    assert list(fx) == _TOP_KEYS, list(fx)
    assert fx["mock"] is True
    assert "S144-U-565" in fx["note"]
    assert fx["ok"] is True
    assert fx["mode"] == "sr"
    assert fx["min_bucket_n"] == snowball_elasticity.MIN_BUCKET_N
    assert fx["cached"] is False
    assert isinstance(fx["elapsed_ms"], int) and fx["elapsed_ms"] >= 0
    cps = fx["checkpoints"]
    assert [cp["key"] for cp in cps] == list(_MEASURED)
    for cp in cps:
        assert list(cp) == ["key", "target_ms", "n", "buckets"], list(cp)
        got = [(b["label"], b["wins"], b["games"]) for b in cp["buckets"]]
        assert got == _MEASURED[cp["key"]], (cp["key"], got)
        rates = [(b["winrate"], b["winrate_smoothed"]) for b in cp["buckets"]]
        assert rates == _RATES[cp["key"]], (cp["key"], rates)
    assert [cp["n"] for cp in cps] == [632, 541]


def test_the_producer_arithmetic_holds_on_every_bucket():
    fx = _fixture()
    targets = dict(snowball_elasticity.CHECKPOINTS)
    for cp in fx["checkpoints"]:
        assert cp["target_ms"] == targets[cp["key"]]
        assert cp["n"] == sum(b["games"] for b in cp["buckets"])
        for b, (label, lo, hi) in zip(cp["buckets"],
                                      snowball_elasticity.DEFAULT_BUCKETS):
            assert list(b) == _BUCKET_KEYS, list(b)
            assert (b["label"], b["lo"], b["hi"]) == (label, lo, hi)
            w, g = b["wins"], b["games"]
            assert 0 <= w <= g
            raw = (round(100.0 * w / g, 1)
                   if g >= snowball_elasticity.MIN_BUCKET_N else None)
            sm = (round(100.0 * smoothed_rates.laplace_rate(w, g), 1)
                  if g > 0 else None)
            assert b["winrate"] == raw, b
            assert b["winrate_smoothed"] == sm, b


def test_the_gold_gap_widens_with_the_clock():
    # A game that reached 20 min reached 10 min, and a lead or deficit of
    # 2500+ gold is more common at 20 min: the open-ended buckets hold more
    # games there. The replaced fixture inverted this (171 -> 160).
    by = {cp["key"]: cp for cp in _fixture()["checkpoints"]}
    assert by["20min"]["n"] <= by["10min"]["n"]

    def wide(cp):
        return sum(b["games"] for b in cp["buckets"]
                   if b["label"] in ("behind_big", "ahead_big"))

    assert wide(by["10min"]) == 185
    assert wide(by["20min"]) == 353
    assert wide(by["20min"]) > wide(by["10min"])


def _render(mock_server, pw_browser, w, h):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": w, "height": h})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    try:
        page.goto(mock_server.url + "/?ui_mock=1#build-insights",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_selector("#bi-tabs .bi-tab[data-bi-tab='snowball']",
                               timeout=10_000)
        page.click("#bi-tabs .bi-tab[data-bi-tab='snowball']")
        page.wait_for_selector("#bi-snowball-mount .se-row", timeout=10_000)
        r = page.evaluate(_READ)
    finally:
        page.close()
        ctx.close()
    return r, errors


@pytest.mark.parametrize("vp", _VIEWPORTS, ids=_IDS)
def test_the_snowball_tab_draws_the_measured_buckets(mock_server, pw_browser,
                                                     vp):
    r, errors = _render(mock_server, pw_browser, *vp)
    assert not errors, errors[:3]
    for bad in ("NaN", "Infinity", "undefined", "[object Object]"):
        assert bad not in r["text"], (bad, r["text"])
    assert [cp["head"] for cp in r["cps"]] == [
        "10 minsnowball-pronen=632", "20 minsnowball-pronen=541"], r["cps"]
    assert [cp["chip"] for cp in r["cps"]] == [
        "snowball-prone", "snowball-prone"]
    assert [cp["headSr"][-1] for cp in r["cps"]] == [
        "632 games", "541 games"], r["cps"]
    labels = ["Behind 2.5k+", "Behind", "Even", "Ahead", "Ahead 2.5k+"]
    for cp, key in zip(r["cps"], _MEASURED):
        rows = cp["rows"]
        assert [x["label"] for x in rows] == labels, rows
        want = [f"{wr:.1f}%n={g}" for (_l, _w, g), (wr, _s)
                in zip(_MEASURED[key], _RATES[key])]
        assert [x["val"] for x in rows] == want, (key, rows)
        spoken = [f"{wr:.1f}%, {g} games" for (_l, _w, g), (wr, _s)
                  in zip(_MEASURED[key], _RATES[key])]
        assert [x["valSr"][-1] for x in rows] == spoken, (key, rows)
        assert [float(x["fill"].rstrip("%")) for x in rows] == [
            sm for _wr, sm in _RATES[key]], (key, rows)
        for x in rows:
            assert x["minPx"] >= 16, x
            assert x["controls"] == 0, x
            assert x["right"] <= r["innerW"], x
    assert r["hostOverflow"] <= 0, r["hostOverflow"]
    assert r["pageOverflow"] <= 0, r["pageOverflow"]
    # Both checkpoint charts sit above the fold at the baseline.
    last = r["cps"][-1]["rows"][-1]
    assert last["bottom"] <= r["innerH"], (last, r["innerH"])


_NARROW_READ = """() => {
  const mount = document.getElementById('bi-snowball-mount');
  const pane = mount.closest('.bi-tab-pane');
  const pcs = getComputedStyle(pane);
  const pr = pane.getBoundingClientRect();
  const right = pr.right - parseFloat(pcs.borderRightWidth)
    - parseFloat(pcs.paddingRight);
  const px = (el) => parseFloat(getComputedStyle(el).fontSize);
  return {
    right,
    rows: [...mount.querySelectorAll('.se-row')].map((row) => {
      const lab = row.querySelector('.se-label').getBoundingClientRect();
      const val = row.querySelector('.se-val');
      const vr = val.getBoundingClientRect();
      return {labTop: lab.top, labH: lab.height, valTop: vr.top,
              valH: vr.height, valRight: vr.right,
              labPx: px(row.querySelector('.se-label')), valPx: px(val),
              nPx: px(val.querySelector('.se-n'))};
    }),
  };
}"""


def _stress_body():
    # The measured payload with the widest values a bucket can plausibly
    # carry swapped onto the two long labels: a four-digit count
    # ("89.1% n=1234") and "100.0%" beside a two-digit count
    # ("100.0% n=12"), each once on "Behind 2.5k+" (the longest label) and
    # once on "Ahead 2.5k+". Rates are what the producer computes.
    wide = {"wins": 1100, "games": 1234, "winrate": 89.1,
            "winrate_smoothed": 89.1}
    full = {"wins": 12, "games": 12, "winrate": 100.0,
            "winrate_smoothed": 92.9}
    fx = _fixture()
    c10, c20 = fx["checkpoints"]
    c10["buckets"][0].update(wide)
    c10["buckets"][4].update(full)
    c20["buckets"][0].update(full)
    c20["buckets"][4].update(wide)
    for cp in fx["checkpoints"]:
        cp["n"] = sum(b["games"] for b in cp["buckets"])
        for b in cp["buckets"]:
            assert b["winrate"] == round(100.0 * b["wins"] / b["games"], 1)
            assert b["winrate_smoothed"] == round(
                100.0 * smoothed_rates.laplace_rate(b["wins"], b["games"]), 1)
    return json.dumps(fx)


@pytest.mark.parametrize("vp", [(320, 640), (360, 740), (400, 800)],
                         ids=["320x640", "360x740", "400x800"])
def test_a_narrow_row_keeps_its_label_and_value_on_one_line(
        mock_server, pw_browser, vp):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": vp[0], "height": vp[1]})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    body = _stress_body()
    page.route("**/data/ui_mock/snowball_elasticity.json",
               lambda route: route.fulfill(
                   status=200, content_type="application/json", body=body))
    try:
        page.goto(mock_server.url + "/?ui_mock=1#build-insights",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_selector("#bi-tabs .bi-tab[data-bi-tab='snowball']",
                               timeout=10_000)
        page.click("#bi-tabs .bi-tab[data-bi-tab='snowball']")
        page.wait_for_selector("#bi-snowball-mount .se-row", timeout=10_000)
        page.evaluate("document.fonts.ready.then(() => 0)")
        r = page.evaluate(_NARROW_READ)
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    assert len(r["rows"]) == 10, r
    for i, x in enumerate(r["rows"]):
        # The value keeps --fs-sm (the row's figure); the label and the
        # count are never under the --fs-xs floor.
        assert x["valPx"] == 18, (i, x)
        assert x["labPx"] >= 16 and x["nPx"] >= 16, (i, x)
        assert x["valRight"] <= r["right"] + 1, (i, x)
        if sys.platform == "win32":
            # One line each, label and value tops together (font metrics
            # differ off Windows: test_build_insights_chart_tabs_narrow).
            assert x["labH"] < 30 and x["valH"] < 30, (i, x)
            assert abs(x["labTop"] - x["valTop"]) <= 4, (i, x)
