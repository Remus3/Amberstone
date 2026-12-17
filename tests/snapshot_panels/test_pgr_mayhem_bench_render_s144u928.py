"""
tests/snapshot_panels/test_pgr_mayhem_bench_render_s144u928.py
Headless render pin for S144-U-928: the ARAM Mayhem Post Game Review paints
a benchmark band under its KP, Gold% and Damage stats, and each cell's
tooltip names the ARAM cohort it was rated against.

The producer half is pinned by tests/test_pgr_mayhem_bench_s144u928.py.
Here real headless Chromium paints the shipped ?ui_mock=1&mode=mayhem
Post Game Review (web/data/ui_mock/last_match_mayhem.json, the producer's
own payload: 17:13 game, KP 55, Gold% 20.6, Damage 23.4, rated against
ARAM|short) at 1920x1080 and 1920x920 and reads:
  - #lm-kp-bench / #lm-gold-share-bench / #lm-dmg-bench
    (web/js/panels/last_match.js _setBenchSub) - visible, band word first;
  - each stat cell's data-tt (web/js/lib/bench_cohort.js setCellCohortTooltip) -
    its last row names "ARAM players in games under 20 min" with that
    metric's own sample count.
Before the fix all three sub-lines were hidden and no cohort row was added.
"""
import json
from pathlib import Path

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

ROOT = Path(__file__).resolve().parents[2]
MAYHEM = ROOT / "web" / "data" / "ui_mock" / "last_match_mayhem.json"
BENCH = ROOT / "data" / "coach_reference" / "carry_benchmarks.json"
CELLS = (("lm-kp-bench", "kp_pct"), ("lm-gold-share-bench", "gold_share_pct"),
         ("lm-dmg-bench", "dmg_share_pct"))

_READ = """(ids) => ids.map((id) => {
  const el = document.getElementById(id);
  const cell = el && el.closest('.lm-hero-stat');
  return {
    id,
    shown: !!(el && !el.hidden),
    text: el ? el.textContent.replace(/\\s+/g, ' ').trim() : null,
    cls: el ? [...el.classList].filter((c) => c === 'lm-bench-high'
      || c === 'lm-bench-low')
      : [],
    tt: cell ? cell.getAttribute('data-tt') : null,
  };
})"""


def _bench():
    groups = json.loads(BENCH.read_text(encoding="utf-8"))["groups"]
    return groups["ARAM|short"]["metrics"]


@pytest.mark.parametrize("height", [1080, 920])
def test_the_mayhem_review_paints_aram_bands_and_names_the_cohort(
        mock_server, pw_browser, height):
    m = json.loads(MAYHEM.read_text(encoding="utf-8"))["match"]
    cn = m["carry_normalized"]
    assert cn["bench_key"] == "ARAM|short"
    bench = _bench()
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(
        ignore_https_errors=True, viewport={"width": 1920, "height": height})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    try:
        page.goto(mock_server.url + "/?ui_mock=1&mode=mayhem#last-match",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_function(
            "(() => { const b = document.getElementById('lm-kp-bench');"
            " return !!(b && !b.hidden && b.textContent.trim()); })()",
            timeout=10_000,
        )
        rows = page.evaluate(_READ, [c for c, _ in CELLS])
        overflow = page.evaluate(
            "document.documentElement.scrollWidth"
            " - document.documentElement.clientWidth")
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    by = {r["id"]: r for r in rows}

    kp = by["lm-kp-bench"]
    p50 = round(bench["kp_pct"]["p50"])
    assert kp["shown"] and kp["text"] == f"LOW - p50 {p50}", kp
    assert kp["cls"] == ["lm-bench-low"], kp

    gold = by["lm-gold-share-bench"]
    p50 = round(bench["gold_share_pct"]["p50"])
    assert gold["shown"] and gold["text"] == f"AVG - p50 {p50}", gold
    assert gold["cls"] == [], gold

    dmg = by["lm-dmg-bench"]
    p50 = round(bench["dmg_share_pct"]["p50"])
    v = round(cn["dmg_share_pct"]["value"])
    assert dmg["shown"] and dmg["text"] == (
        f"AVG - {v}% share, p50 {p50}%"), dmg

    for cid, metric in CELLS:
        n = f"{bench[metric]['n']:,}"
        want = (f"Compared with ARAM players in games under 20 min "
                f"({n} player games).")
        tt = by[cid]["tt"] or ""
        assert tt.split("\n")[-1] == want, (cid, tt)
        assert "Mayhem" not in tt.split("\n")[-1], tt
    assert overflow <= 0, overflow
