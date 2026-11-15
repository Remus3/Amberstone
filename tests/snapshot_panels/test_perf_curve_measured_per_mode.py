"""
tests/snapshot_panels/test_perf_curve_measured_per_mode.py
S144-U-566 (s144 uiux): under ?ui_mock=1 the Build Insights Game Flow tab
draws the curve its selected mode and metric really return, and a curve
under 10 keeps its decimal in paint and speech.

WHY. web/js/panels/perf_curve.js asks GET /api/perf-curve?mode=<m>&metric=<k>
(core/perf_curve.compute_perf_curve over data/rewind_history.db), but under
?ui_mock=1 its _url() answered every mode and metric with the one fixture
web/data/ui_mock/perf_curve.json, the ARAM gold payload. MEASURED on the
prior tree (/?ui_mock=1#build-insights, Game Flow, 1920x920): the SR tab's
caption read "over your own SR games (n=2004)" over ARAM's 2004 games, and
the CS metric spoke "34 minutes: wins 25,006 creep score" (ARAM gold read as
creep score). Measured read-only over the rewind store, the six requests
return: SR 634 games over minutes 0-45, ARAM 2004 over 0-34 (the existing
fixture, exact), Arena 159 over 0-27; gold and CS of one mode count the same
games every minute.

The measured Arena CS curve exposed a render defect: it peaks at 0.9 (an
Arena game has no minions), and _fmtVal / _amount round to whole numbers,
so the y axis read "1 / 0 / 0" (the half label equal to the floor label,
the top label above the line's real peak) and the hidden list spoke
"15 minutes: wins 0 creep score, losses 0 creep score" beside a chart that
draws a 4-to-1 gap.

Fix: under ?ui_mock=1, ARAM gold keeps perf_curve.json and every other
mode / metric reads perf_curve_<mode>_<metric>.json, each the measured
payload. A value under 10 keeps one decimal on the axis and in the list
("0.9", "0.5", "0"; "wins 0.4 creep score"); 10 and over are unchanged.
"""
import json
import math
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

_MOCK = Path(__file__).resolve().parents[2] / "web" / "data" / "ui_mock"
_KEYS = ["ok", "mode", "metric", "champion", "n_games", "min_games_n",
         "minutes", "cached", "elapsed_ms"]
_ROW_KEYS = ["minute", "win_avg", "win_n", "loss_avg", "loss_n"]
_COMBOS = [(m, k) for m in ("aram", "sr", "arena") for k in ("gold", "cs")]
# Measured 2026-11-15 read-only over data/rewind_history.db.
_SHAPE = {"sr": (634, 45), "aram": (2004, 34), "arena": (159, 27)}


def _path(mode, metric):
    if (mode, metric) == ("aram", "gold"):
        return _MOCK / "perf_curve.json"
    return _MOCK / f"perf_curve_{mode}_{metric}.json"


def _load(mode, metric):
    return json.loads(_path(mode, metric).read_text(encoding="utf-8"))


def _small(n):
    # JS String(Math.round(n * 10) / 10) on a value >= 0.
    v = math.floor(n * 10 + 0.5) / 10
    return str(int(v)) if v == int(v) else repr(v)


def _fmt_val(n):
    # perf_curve.js _fmtVal.
    if n >= 1000:
        q = Decimal(n / 1000).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)
        return f"{q}k"
    if n < 10:
        return _small(n)
    return str(math.floor(n + 0.5))


def _amount(n):
    # perf_curve.js _amount.
    if n < 10:
        return _small(n)
    return f"{math.floor(n + 0.5):,}"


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


def _ymax(body):
    return max(v for r in body["minutes"]
               for v in (r["win_avg"], r["loss_avg"]) if v is not None)


def test_premise_every_mode_and_metric_has_its_own_mock():
    js = (Path(__file__).resolve().parents[2]
          / "web/js/panels/perf_curve.js").read_text(encoding="utf-8")
    assert "/data/ui_mock/perf_curve_${_mode}_${_metric}.json" in js
    for mode, metric in _COMBOS:
        assert _path(mode, metric).is_file(), (mode, metric)


@pytest.mark.parametrize("mode,metric", _COMBOS,
                         ids=[f"{m}-{k}" for m, k in _COMBOS])
def test_each_fixture_is_the_measured_payload_shape(mode, metric):
    body = _load(mode, metric)
    assert list(body) == _KEYS, list(body)
    assert body["ok"] is True and body["cached"] is False
    assert body["mode"] == mode and body["metric"] == metric
    assert body["champion"] is None
    assert body["min_games_n"] == 5
    n_games, last = _SHAPE[mode]
    assert body["n_games"] == n_games
    rows = body["minutes"]
    assert [r["minute"] for r in rows] == list(range(last + 1))
    for r in rows:
        assert list(r) == _ROW_KEYS, r
        # A series thinner than min_games_n is null, never a guessed value.
        for avg, cnt in (("win_avg", "win_n"), ("loss_avg", "loss_n")):
            assert (r[avg] is None) == (r[cnt] < 5), r
            if r[avg] is not None:
                assert r[avg] >= 0 and round(r[avg], 1) == r[avg], r
    # Every game has a minute-0 frame; a game that reached a minute reached
    # every minute before it.
    assert rows[0]["win_n"] + rows[0]["loss_n"] == n_games
    for a, b in zip(rows, rows[1:]):
        assert a["win_n"] >= b["win_n"] and a["loss_n"] >= b["loss_n"]


@pytest.mark.parametrize("mode", ["aram", "sr", "arena"])
def test_gold_and_cs_of_one_mode_count_the_same_games(mode):
    g, c = _load(mode, "gold"), _load(mode, "cs")
    assert g["n_games"] == c["n_games"]
    assert ([(r["minute"], r["win_n"], r["loss_n"]) for r in g["minutes"]]
            == [(r["minute"], r["win_n"], r["loss_n"]) for r in c["minutes"]])


def test_measured_anchors():
    assert _load("aram", "gold")["minutes"][34]["win_avg"] == 25006.3
    assert _load("sr", "gold")["minutes"][45]["win_avg"] == 20122.8
    assert _load("sr", "cs")["minutes"][10]["win_avg"] == 62.9
    assert _load("arena", "gold")["minutes"][27]["loss_avg"] == 8100.3
    assert _ymax(_load("arena", "cs")) == 0.9


_READ = """() => {
  const host = document.getElementById('bi-flow-mount');
  const svg = host.querySelector('svg.pf-svg');
  const cap = host.querySelector('.pf-caption');
  const list = host.querySelector('.pf-sr-list');
  const pts = (sel) => {
    const p = host.querySelector(sel);
    const s = p ? (p.getAttribute('points') || '').trim() : '';
    return s ? s.split(/\\s+/).length : 0;
  };
  const chart = host.querySelector('.pf-chart');
  const cr = chart ? chart.getBoundingClientRect() : null;
  return {
    mode: (host.querySelector('.pf-mode-btn.is-active') || {}).dataset?.pfMode,
    metric: (host.querySelector('.pf-metric-btn.is-active') || {}).dataset?.pfMetric,
    svgName: svg ? svg.getAttribute('aria-label') : null,
    ylabs: svg ? [...svg.querySelectorAll('.pf-ylab')].map((t) => t.textContent) : [],
    winPts: pts('.pf-line-win'),
    lossPts: pts('.pf-line-loss'),
    caption: cap ? cap.textContent : null,
    items: list ? [...list.querySelectorAll('li')].map((li) => li.textContent) : [],
    over: host.scrollWidth - host.clientWidth,
    chartBottom: cr ? cr.bottom : null,
    vh: window.innerHeight,
  };
}"""


def _open(mock_server, pw_browser, width, height):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": width, "height": height})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.goto(mock_server.url + "/?ui_mock=1#build-insights",
              wait_until="domcontentloaded", timeout=15_000)
    page.wait_for_selector("#bi-tabs .bi-tab[data-bi-tab='flow']",
                           timeout=10_000)
    page.click("#bi-tabs .bi-tab[data-bi-tab='flow']")
    page.wait_for_selector("#bi-flow-mount .pf-svg", timeout=10_000)
    return ctx, page, errors


def _select(page, mode, metric, n_games):
    page.click(f"#bi-flow-mount .pf-mode-btn[data-pf-mode='{mode}']")
    page.click(f"#bi-flow-mount .pf-metric-btn[data-pf-metric='{metric}']")
    page.wait_for_function(
        """([m, k, n]) => {
          const h = document.getElementById('bi-flow-mount');
          const a = h.querySelector('.pf-mode-btn.is-active');
          const b = h.querySelector('.pf-metric-btn.is-active');
          const c = h.querySelector('.pf-caption');
          return a && b && c && a.dataset.pfMode === m &&
            b.dataset.pfMetric === k && c.textContent.includes('(n=' + n + ')');
        }""", arg=[mode, metric, n_games], timeout=10_000)


_VIEWPORTS = [(1920, 920), (1920, 1080)]


@pytest.mark.parametrize("width,height", _VIEWPORTS,
                         ids=[f"{w}x{h}" for w, h in _VIEWPORTS])
def test_each_mode_and_metric_draws_its_own_measured_curve(
        mock_server, pw_browser, width, height):
    ctx, page, errors = _open(mock_server, pw_browser, width, height)
    try:
        for mode, metric in [("sr", "gold"), ("sr", "cs"), ("arena", "cs"),
                             ("arena", "gold"), ("aram", "cs"),
                             ("aram", "gold")]:
            body = _load(mode, metric)
            unit = "gold" if metric == "gold" else "creep score"
            _select(page, mode, metric, body["n_games"])
            r = page.evaluate(_READ)
            tag = (mode, metric)
            assert (r["mode"], r["metric"]) == tag, r
            last = body["minutes"][-1]["minute"]
            assert r["svgName"] == (
                f"Average {unit} per minute, wins vs losses, "
                f"from 0 to {last} minutes"), (tag, r["svgName"])
            assert (f"over your own {mode.upper()} games "
                    f"(n={body['n_games']}),") in r["caption"], (tag, r)
            y = _ymax(body)
            want_labs = [_fmt_val(y), _fmt_val(y / 2), "0"]
            assert r["ylabs"] == want_labs, (tag, r["ylabs"])
            assert len(set(r["ylabs"])) == 3, (tag, r["ylabs"])
            assert r["winPts"] == sum(
                1 for x in body["minutes"] if x["win_avg"] is not None), tag
            assert r["lossPts"] == sum(
                1 for x in body["minutes"] if x["loss_avg"] is not None), tag
            assert r["items"] == _expected_items(body, unit), (tag, r["items"])
            assert r["over"] <= 0, (tag, r["over"])
            assert r["chartBottom"] <= r["vh"], (tag, r)
        assert not errors, errors[:3]
    finally:
        page.close()
        ctx.close()


def test_the_arena_cs_curve_keeps_its_decimal(mock_server, pw_browser):
    body = _load("arena", "cs")
    ctx, page, errors = _open(mock_server, pw_browser, 1920, 920)
    try:
        _select(page, "arena", "cs", body["n_games"])
        r = page.evaluate(_READ)
    finally:
        page.close()
        ctx.close()
    assert r["ylabs"] == ["0.9", "0.5", "0"], r["ylabs"]
    assert "15 minutes: wins 0.4 creep score, losses 0.1 creep score" \
        in r["items"], r["items"]
    assert r["items"][-1] == \
        "27 minutes: wins 0.9 creep score, losses 0 creep score", r["items"]
    assert not errors, errors[:3]
