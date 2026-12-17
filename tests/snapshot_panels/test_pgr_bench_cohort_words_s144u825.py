"""
tests/snapshot_panels/test_pgr_bench_cohort_words_s144u825.py
The Post Game Review benchmark tooltips name the cohort in words
(session 144, lane uiux, S144-U-825).

Defect (measured headless on the prior tree, ?ui_mock=1&mode=<m>#last-match,
1920x1080): the live PGR Gold% / KP% / Damage cells appended the payload's
internal benchmark key to their app tooltip, "Kill participation - share of
team kills you took part in. vs MIDDLE|long (n=455)". The reader cannot
decode "MIDDLE|long", and the n was the KP sample count on all three cells,
so the Arena Gold% and Damage tooltips said n=108 for a bench of 216
samples (CHERRY|short in data/coach_reference/carry_benchmarks.json). The
historical PGR KP% / Damage cells carried no cohort at all.

Ruling: each benchmarked cell's tooltip keeps its own text and adds one
row, "Compared with <who> in <length> (<n> player games).", where n is the
sample count of THAT cell's metric; with no bench_key the tooltip is its
own text only. Shared helper: web/js/lib/bench_cohort.js.

The bucket words are pinned against the shipped benchmark file's own
"buckets" so a regenerated file with new edges fails here first.
"""
import json
from pathlib import Path

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

ROOT = Path(__file__).resolve().parent.parent.parent
MOCK = ROOT / "web" / "data" / "ui_mock"
BENCH = ROOT / "data" / "coach_reference" / "carry_benchmarks.json"

_WHO = {"MIDDLE": "mid laners", "BOTTOM": "bot laners", "ARAM": "ARAM players",
        "CHERRY": "Arena players", "URF": "URF players"}
_LEN = {"short": "games under 20 min", "mid": "games of 20 to 30 min",
        "long": "games of 30 min or longer", "all": "games of any length"}

_CELLS = (("lm-kp-bench", "kp_pct"), ("lm-gold-share-bench", "gold_share_pct"),
          ("lm-dmg-bench", "dmg_share_pct"))

_READ_TT = """(ids) => ids.map((id) => {
  const el = document.getElementById(id);
  const cell = el && el.closest('.lm-hero-stat');
  return cell ? [cell.dataset.tt, cell.dataset.ttBase] : null;
})"""


def _line(key, n):
    who, bucket = key.split("|")
    return f"Compared with {_WHO[who]} in {_LEN[bucket]} ({n:,} player games)."


def test_the_bucket_words_match_the_shipped_bucket_edges():
    buckets = json.loads(BENCH.read_text(encoding="utf-8"))["buckets"]
    assert buckets == {"short": [0, 1199], "mid": [1200, 1799],
                       "long": [1800, None]}, buckets


def _open(mock_server, pw_browser, url):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(
        ignore_https_errors=True, viewport={"width": 1920, "height": 1080})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.goto(mock_server.url + url, wait_until="domcontentloaded",
              timeout=15_000)
    return ctx, page, errors


@pytest.mark.parametrize("mode", ["sr", "aram", "arena", "brawl"])
def test_the_live_pgr_tooltips_name_the_cohort(mock_server, pw_browser, mode):
    cn = json.loads((MOCK / f"last_match_{mode}.json").read_text(
        encoding="utf-8"))["match"]["carry_normalized"]
    ctx, page, errors = _open(mock_server, pw_browser,
                              f"/?ui_mock=1&mode={mode}#last-match")
    try:
        page.wait_for_function(
            "!document.getElementById('lm-kp-bench').hidden", timeout=10_000)
        rows = page.evaluate(_READ_TT, [c for c, _ in _CELLS])
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    for (cell_id, metric), row in zip(_CELLS, rows):
        assert row is not None, cell_id
        tt, base = row
        assert "|" not in tt, (cell_id, tt)
        assert "n=" not in tt, (cell_id, tt)
        assert tt == f"{base}\n{_line(cn['bench_key'], cn[metric]['n'])}", \
            (cell_id, tt)


def test_the_arena_gold_and_damage_cohort_counts_their_own_samples(
        mock_server, pw_browser):
    # CHERRY|short: kp_pct n 108, gold / damage n 216 in the fixture and in
    # the shipped benchmark file. The old tooltip said n=108 on all three.
    cn = json.loads((MOCK / "last_match_arena.json").read_text(
        encoding="utf-8"))["match"]["carry_normalized"]
    assert cn["kp_pct"]["n"] != cn["gold_share_pct"]["n"], cn
    ctx, page, errors = _open(mock_server, pw_browser,
                              "/?ui_mock=1&mode=arena#last-match")
    try:
        page.wait_for_function(
            "!document.getElementById('lm-kp-bench').hidden", timeout=10_000)
        rows = page.evaluate(_READ_TT, [c for c, _ in _CELLS])
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    assert rows[0][0].endswith(f"({cn['kp_pct']['n']} player games).")
    assert rows[1][0].endswith(f"({cn['gold_share_pct']['n']} player games).")
    assert rows[2][0].endswith(f"({cn['dmg_share_pct']['n']} player games).")


_HIST_TS = "2026-05-30 21:15:00"


def _hist_payload(bench_key, champion):
    return {
        "found": True, "history_count": 5,
        "match": {
            "id": 412, "timestamp": _HIST_TS, "mode": "SR",
            "champion": champion, "grade": "S", "kda_str": "12/2/14",
            "kda_ratio": 13.0, "duration_s": 1600, "kills": 12, "deaths": 2,
            "assists": 14, "cs": 230, "cs_per_min": 8.6, "gold": 15800,
            "gold_per_min": 593, "kp_pct": 72, "label": "", "ds_picks": [],
            "enriched": None, "dmg_share_pct": 27.4,
            "carry_normalized": {
                "bench_key": bench_key,
                "kp_pct": {"value": 62.0, "p25": 41.2, "p50": 52.0,
                           "p75": 63.5, "n": 660, "band": "avg"},
                "gold_share_pct": {"value": 24.1, "p25": 19.8, "p50": 21.6,
                                   "p75": 23.9, "n": 660, "band": "high"},
                "dmg_share_pct": {"value": 27.4, "p25": 21.0, "p50": 26.3,
                                  "p75": 31.8, "n": 1660, "band": "avg"},
            },
        },
        "quick_review": {"right": [], "wrong_team": [], "my_chronic": []},
    }


def _render_hist(mock_server, pw_browser, payloads):
    ctx, page, errors = _open(mock_server, pw_browser, "/#history")
    current = {"p": payloads[0]}

    def _handler(route):
        if "match_ts=" in route.request.url:
            return route.fulfill(status=200, content_type="application/json",
                                 body=json.dumps(current["p"]))
        return route.continue_()

    page.route("**/api/last-match*", _handler)
    out = []
    try:
        page.wait_for_selector("#hpgr-dmg-bench", state="attached",
                               timeout=10_000)
        for p in payloads:
            current["p"] = p
            page.evaluate(
                "(ts) => import('/js/panels/historical_pgr.js')"
                ".then((m) => m.renderHistoricalPgr(ts))", _HIST_TS)
            page.wait_for_function(
                "(c) => document.getElementById('hpgr-champion-name')"
                ".textContent.trim() === c", arg=p["match"]["champion"],
                timeout=10_000)
            out.append(page.evaluate(
                _READ_TT, ["hpgr-kp-bench", "hpgr-dmg-bench"]))
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    return out


def test_the_historical_pgr_tooltips_name_the_cohort_and_re_compose(
        mock_server, pw_browser):
    with_key, without_key, again = _render_hist(
        mock_server, pw_browser,
        [_hist_payload("BOTTOM|mid", "Orianna"),
         _hist_payload(None, "Syndra"),
         _hist_payload("BOTTOM|mid", "Ahri")])
    (kp_tt, kp_base), (dmg_tt, dmg_base) = with_key
    assert kp_tt == f"{kp_base}\n" + _line("BOTTOM|mid", 660), kp_tt
    assert dmg_tt == f"{dmg_base}\n" + _line("BOTTOM|mid", 1660), dmg_tt
    # No bench_key: each cell's own text, nothing appended.
    assert [r[0] for r in without_key] == [kp_base, dmg_base], without_key
    # A re-render composes from the pristine text, never accretes.
    assert again == with_key, again
