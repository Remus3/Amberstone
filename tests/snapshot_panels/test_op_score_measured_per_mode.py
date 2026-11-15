"""
S144-U-568 (s144 uiux): under ?ui_mock=1 the Build Insights OP Score tab
draws the curve its selected mode really returns.

WHY. web/js/panels/op_score.js asks GET /api/op-score-curve?mode=<aram|sr|
arena> (core/op_score_curve.compute_op_score_curve over
data/rewind_history.db), but under ?ui_mock=1 its _url() answered every mode
with the one fixture web/data/ui_mock/op_score.json. That fixture was not a
measurement either: it claimed 1610 ARAM games, a win count that fell by
exactly one game a minute (819, 818, 817 ...), scores rising by a steady
half point a minute, and a minute-31 row of 7 wins after 677 at minute 30;
its shape tags read "Snowball" / "Ramping". MEASURED on the prior tree
(/?ui_mock=1#build-insights, OP Score): the SR tab captioned those games
"over your own SR games (n=1610)" with an x axis ending 31:00, and ARENA
the same. Measured read-only over the rewind store, the three mode requests
return: ARAM 2004 games over minutes 0-34 (Ramping / Ramping), SR 634 over
0-45 (Ramping / Ramping), Arena 159 over 0-27 (Ramping / Behind).

Fix: op_score.json carries the measured ARAM payload, and under ?ui_mock=1
SR / ARENA read op_score_<mode>.json, each the measured payload (producer
keys in order, then the route's cached / elapsed_ms).
"""
import json
from pathlib import Path

import pytest

from core import op_score_curve, op_score_shape
from tests.snapshot_panels.conftest import _WS_STUB

_ROOT = Path(__file__).resolve().parents[2]
_MOCK = _ROOT / "web" / "data" / "ui_mock"
_KEYS = ["ok", "mode", "metric", "champion", "n_games", "min_games_n",
         "weights", "minutes", "arc", "cached", "elapsed_ms"]
_ROW_KEYS = ["minute", "win_avg", "win_n", "loss_avg", "loss_n"]
_MODES = ["aram", "sr", "arena"]
# Measured read-only over data/rewind_history.db (2026-11-15).
_ANCHORS = {
    "aram": {"n": 2004, "last": 34, "m0": (55.0, 1028, 55.0, 976),
             "tags": ("Ramping", "Ramping")},
    "sr": {"n": 634, "last": 45, "m0": (18.5, 338, 19.2, 296),
           "tags": ("Ramping", "Ramping")},
    "arena": {"n": 159, "last": 27, "m0": (20.0, 95, 20.0, 64),
              "tags": ("Ramping", "Behind")},
}
_MOUNT = "#bi-opscore-mount"
# web/js/panels/op_score.js SVG geometry.
_PAD_L, _PAD_T, _PLOT_W, _PLOT_H = 46, 12, 600 - 46 - 12, 210 - 12 - 26


def _path(mode):
    name = "op_score.json" if mode == "aram" else f"op_score_{mode}.json"
    return _MOCK / name


def _load(mode):
    return json.loads(_path(mode).read_text(encoding="utf-8"))


def test_premise_every_mode_has_its_own_mock():
    for mode in _MODES:
        assert _path(mode).is_file(), mode
    texts = {_path(m).read_text(encoding="utf-8") for m in _MODES}
    assert len(texts) == 3, "each mode carries its own payload"
    js = (_ROOT / "web/js/panels/op_score.js").read_text(encoding="utf-8")
    assert "/data/ui_mock/op_score.json" in js
    assert "/data/ui_mock/op_score_${_mode}.json" in js


@pytest.mark.parametrize("mode", _MODES)
def test_each_fixture_is_the_measured_payload_shape(mode):
    body = _load(mode)
    assert list(body) == _KEYS, list(body)
    assert body["ok"] is True and body["mode"] == mode
    assert body["metric"] == op_score_curve.DEFAULT_METRIC
    assert body["champion"] is None
    assert body["min_games_n"] == op_score_curve.MIN_GAMES_N
    assert body["weights"] == {"gold": op_score_curve.W_GOLD,
                               "xp": op_score_curve.W_XP,
                               "cs": op_score_curve.W_CS,
                               "combat": op_score_curve.W_COMBAT}
    assert body["cached"] is False and isinstance(body["elapsed_ms"], int)
    mins = body["minutes"]
    assert [r["minute"] for r in mins] == list(range(len(mins)))
    floor = body["min_games_n"]
    for r in mins:
        assert list(r) == _ROW_KEYS, r
        for side in ("win", "loss"):
            avg, n = r[f"{side}_avg"], r[f"{side}_n"]
            # A series under the threshold is null, never a number.
            assert (avg is None) == (n < floor), (mode, r)
            if avg is not None:
                assert 0.0 <= avg <= 100.0 and round(avg, 1) == avg, r
        assert r["win_avg"] is not None or r["loss_avg"] is not None, r
    # Every game has a minute-0 frame; a game never re-enters later.
    assert mins[0]["win_n"] + mins[0]["loss_n"] == body["n_games"]
    for a, b in zip(mins, mins[1:]):
        assert a["win_n"] >= b["win_n"] and a["loss_n"] >= b["loss_n"], (a, b)
    # The arc is the producer's own read of these minutes.
    assert body["arc"] == op_score_shape.summarize_curve(body)


@pytest.mark.parametrize("mode", _MODES)
def test_measured_anchors(mode):
    body, a = _load(mode), _ANCHORS[mode]
    assert body["n_games"] == a["n"]
    assert body["minutes"][-1]["minute"] == a["last"]
    m0 = body["minutes"][0]
    assert (m0["win_avg"], m0["win_n"], m0["loss_avg"], m0["loss_n"]) == a["m0"]
    assert (body["arc"]["win"]["label"], body["arc"]["loss"]["label"]) == \
        a["tags"]


_READ = """() => {
  const host = document.getElementById('bi-opscore-mount');
  const cap = host.querySelector('.op-caption');
  const chart = host.querySelector('.op-chart');
  const cr = chart ? chart.getBoundingClientRect() : null;
  const pts = (cls) => {
    const p = host.querySelector('polyline.' + cls);
    return p ? p.getAttribute('points') : null;
  };
  const chips = [...host.querySelectorAll('.op-arc-chip')];
  return {
    mode: (host.querySelector('.op-mode-btn.is-active') || {}).dataset?.opMode,
    caption: cap ? cap.textContent : null,
    capFs: cap ? parseFloat(getComputedStyle(cap).fontSize) : null,
    xEnd: (host.querySelector('.op-xlab-end') || {}).textContent || null,
    win: pts('op-line-win'),
    loss: pts('op-line-loss'),
    chips: chips.map((c) => c.textContent.replace(/\\s+/g, ' ').trim()),
    titles: chips.map((c) => c.getAttribute('title')),
    chipFs: chips.map((c) => parseFloat(getComputedStyle(c).fontSize)),
    empty: (host.querySelector('.op-empty') || {}).textContent || null,
    over: host.scrollWidth - host.clientWidth,
    chartBottom: cr ? cr.bottom : null,
    vh: window.innerHeight,
  };
}"""


def _expected_points(body, side):
    mins = body["minutes"]
    xs = [r["minute"] for r in mins]
    x_min, x_max = min(xs + [0]), max(xs + [1])
    span = (x_max - x_min) or 1
    out = []
    for r in mins:
        v = r[f"{side}_avg"]
        if v is None:
            continue
        x = _PAD_L + (r["minute"] - x_min) / span * _PLOT_W
        fy = max(0.0, min(1.0, v / 100.0))
        y = _PAD_T + (1 - fy) * _PLOT_H
        out.append(f"{x:.1f},{y:.1f}")
    return out


def _open(mock_server, pw_browser, width, height):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": width, "height": height})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.goto(mock_server.url + "/?ui_mock=1#build-insights",
              wait_until="domcontentloaded", timeout=15_000)
    page.wait_for_selector("#bi-tabs .bi-tab[data-bi-tab='opscore']",
                           timeout=10_000)
    page.click("#bi-tabs .bi-tab[data-bi-tab='opscore']")
    page.wait_for_selector(f"{_MOUNT} .op-chart", timeout=10_000)
    return ctx, page, errors


def _select(page, mode):
    page.click(f"{_MOUNT} .op-mode-btn[data-op-mode='{mode}']")
    page.wait_for_function(
        """(m) => {
          const h = document.getElementById('bi-opscore-mount');
          const a = h.querySelector('.op-mode-btn.is-active');
          const done = h.querySelector('.op-caption, .op-empty');
          return a && a.dataset.opMode === m && done &&
            (done.classList.contains('op-empty') ||
             done.textContent.includes(' ' + m.toUpperCase() + ' games'));
        }""", arg=mode, timeout=10_000)
    page.wait_for_timeout(100)


_VIEWPORTS = [(1920, 920), (1920, 1080)]


@pytest.mark.parametrize("width,height", _VIEWPORTS,
                         ids=[f"{w}x{h}" for w, h in _VIEWPORTS])
def test_each_mode_draws_its_own_measured_curve(
        mock_server, pw_browser, width, height):
    ctx, page, errors = _open(mock_server, pw_browser, width, height)
    try:
        for mode in ["sr", "arena", "aram"]:
            body = _load(mode)
            _select(page, mode)
            r = page.evaluate(_READ)
            assert r["mode"] == mode, r
            assert r["empty"] is None, (mode, r["empty"])
            assert (f"over your own {mode.upper()} games "
                    f"(n={body['n_games']}),") in r["caption"], \
                (mode, r["caption"])
            assert r["xEnd"] == f"{body['minutes'][-1]['minute']}:00", \
                (mode, r["xEnd"])
            assert r["win"].split(" ") == _expected_points(body, "win"), mode
            assert r["loss"].split(" ") == _expected_points(body, "loss"), \
                mode
            arc = body["arc"]
            assert r["chips"] == [f"Wins {arc['win']['label']}",
                                  f"Losses {arc['loss']['label']}"], \
                (mode, r["chips"])
            assert r["titles"] == [arc["win"]["read"], arc["loss"]["read"]]
            assert r["capFs"] >= 16 and min(r["chipFs"]) >= 16, (mode, r)
            assert r["over"] <= 0, (mode, r["over"])
            assert r["chartBottom"] <= r["vh"], (mode, r)
        assert not errors, errors[:3]
    finally:
        page.close()
        ctx.close()
