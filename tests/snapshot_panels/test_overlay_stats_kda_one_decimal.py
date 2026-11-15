"""
tests/snapshot_panels/test_overlay_stats_kda_one_decimal.py
S144-U-530 (s144 uiux): the overlay stats mini-panel (w-stats,
web/js/panels/stats_panel.js) prints the KDA row as a ratio with one decimal
in BOTH columns, so "You 2.0 / Avg 2.5" compares like for like.

THE DEFECT. One formatter, _fmt, served every row: an integral value printed
bare ("2"), any other with one decimal ("2.5"). KDA is a ratio, so an
integral ratio is common on the You side ((5 + 1) / 3 on the SR mock, (1 + 3)
/ 4 on the Brawl mock) and printed "2" beside a "2.5" average. The Avg side
had the same slip: the committed seed
(data/rank_tiers/rank_tier_averages.seed.json) authors bronze SR kda 2.0,
emerald ARAM kda 3.0 and others; JSON.parse makes 2.0 the integer 2, so a
Bronze benchmark read "2" while Silver read "2.2". Filed as FUTURE (r) under
S144-U-485 in docs/qa/UI_UX_PROGRAM_QA_2026-07-22.md.

THE FIX. The KDA cells (You and Avg) go through _fmtRatio (always one
decimal); LVL / CS / KP keep _fmt (their values are whole numbers on both
sides: Live Client level / creep score / a whole-percent KP string, and the
seed's cs / kp averages).

The route is fulfilled with the REAL bronze SR cell read from the committed
seed, in the route's documented body shape (dashboard/routes_bench_rank_tier.py).
"""
import json
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest

from tests.snapshot_panels.test_overlay_view import _open_overlay

_SEED = (Path(__file__).resolve().parents[2]
         / "data" / "rank_tiers" / "rank_tier_averages.seed.json")


def _seed():
    return json.loads(_SEED.read_text(encoding="utf-8-sig"))


def _bronze_sr_cell():
    cell = _seed()["tiers"]["bronze"]["SR"]["all"]["mid"]
    return {k: {"avg": cell[k]["avg"]} for k in ("cs", "kda", "kp")}


# Sets a benchmark rank tier, renders the REAL panel for each lc in turn
# (same mode, so the scaffold is reused like a live repaint), waits for the
# bench fetch to settle, then reads the rendered rows.
_RENDER = """
async ([lcs, mode, tier]) => {
  localStorage.setItem('rc-pgr-rank-tier', tier);
  const m = await import('/js/panels/stats_panel.js');
  m._resetStatsPanel();
  const mount = document.getElementById('am-statspanel');
  const q = s => Array.from(mount.querySelectorAll(s)).map(e => e.textContent);
  const out = [];
  for (const lc of lcs) {
    m.renderStatsPanel(lc, { mode });
    await new Promise(r => setTimeout(r, 400));
    out.push({
      hidden: mount.hidden,
      src: (mount.querySelector('.sp-src') || {}).textContent,
      metrics: q('.sp-row .sp-metric'),
      you: q('.sp-row .sp-you'),
      bench: q('.sp-row .sp-bench-cell'),
    });
  }
  return out;
}
"""


def _fulfil(cell):
    def handler(route):
        qs = parse_qs(urlparse(route.request.url).query)
        body = {"ok": True, "tier": qs.get("tier", [""])[0],
                "mode": qs.get("mode", [""])[0],
                "bracket": qs.get("bracket", ["mid"])[0], "role": "all",
                "source": "static", "n": 3, "stats": cell,
                "cached": False, "elapsed_ms": 0}
        route.fulfill(status=200, content_type="application/json",
                      body=json.dumps(body))
    return handler


def _render(pw_browser, mock_server, lcs, mode="sr", tier="bronze"):
    ctx, page, errors = _open_overlay(pw_browser, mock_server)
    try:
        page.route("**/api/rank-tier-bench*", _fulfil(_bronze_sr_cell()))
        res = page.evaluate(_RENDER, [lcs, mode, tier])
        return res, errors
    finally:
        ctx.close()


def _lc(kda, kp="32%"):
    return {"hp_max": 1000, "level": 11, "cs": 136, "kda": kda,
            "game_time_s": 1200, "kill_participation_pct": kp}


def test_premise_the_seed_authors_integral_kda_averages():
    """Why the Avg side needs the ratio format: the seed carries whole-number
    KDA averages (JSON 2.0 parses to the integer 2 in the browser)."""
    whole = []
    for tier, modes in _seed()["tiers"].items():
        for mode, roles in modes.items():
            for bracket, cell in roles["all"].items():
                avg = cell["kda"]["avg"]
                if float(avg) == int(avg):
                    whole.append((tier, mode, bracket, avg))
    assert ("bronze", "SR", "mid", 2.0) in whole, whole
    assert len(whole) >= 2, whole


def test_bronze_sr_avg_kda_reads_one_decimal(mock_server, pw_browser):
    res, errors = _render(pw_browser, mock_server, [_lc("5/3/1")])
    got = res[0]
    assert got["hidden"] is False, got
    assert got["src"] == "Bronze estimate", got
    assert got["metrics"] == ["LVL", "CS", "KDA", "KP"], got
    assert got["bench"] == ["-", "165", "2.0", "53"], got
    assert got["you"] == ["11", "136", "2.0", "32"], got
    assert not errors, errors


@pytest.mark.parametrize("kda, want", [
    ("5/3/1", "2.0"),   # the SR ui_mock line, (5 + 1) / 3
    ("1/4/3", "1.0"),   # the Brawl ui_mock line, (1 + 3) / 4
    ("4/2/6", "5.0"),
    ("0/0/0", "0.0"),   # zero deaths count as one
    ("7/3/0", "2.3"),   # a fractional ratio keeps its one decimal
    ("1/4/0", "0.3"),   # the Arena ui_mock line
    ("", "-"),          # no k/d/a string reads the honest "-"
])
def test_you_kda_is_a_one_decimal_ratio(mock_server, pw_browser, kda, want):
    res, errors = _render(pw_browser, mock_server, [_lc(kda)])
    got = res[0]
    assert got["you"][2] == want, got
    assert not errors, errors


def test_whole_number_rows_stay_bare_and_repaint_keeps_format(mock_server, pw_browser):
    """LVL / CS / KP stay whole numbers; a same-mode repaint (the live tick)
    moves a fractional ratio to an integral one without dropping the
    decimal, so the KDA cell never changes width between ticks."""
    res, errors = _render(pw_browser, mock_server,
                          [_lc("7/3/0", "44%"), _lc("5/3/1", "44%")])
    assert [r["you"] for r in res] == [["11", "136", "2.3", "44"],
                                       ["11", "136", "2.0", "44"]], res
    assert all(r["bench"] == ["-", "165", "2.0", "53"] for r in res), res
    assert not errors, errors


def test_arena_kda_row_keeps_the_ratio_format(mock_server, pw_browser):
    res, errors = _render(pw_browser, mock_server, [_lc("2/1/0")], mode="arena")
    got = res[0]
    assert got["metrics"] == ["LVL", "KDA"], got
    assert got["you"] == ["11", "2.0"], got
    assert got["bench"] == ["-", "-"], got
    assert not errors, errors
