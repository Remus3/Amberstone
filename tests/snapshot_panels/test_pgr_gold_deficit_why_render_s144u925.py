"""
tests/snapshot_panels/test_pgr_gold_deficit_why_render_s144u925.py
Headless render pin for S144-U-925: the Post Game Review "Gold deficit"
hover note names the game's own map.

The producer half is pinned by tests/test_pgr_gold_deficit_why_family_s144u925.py.
Here real headless Chromium paints the ?ui_mock=1 Post Game Review and reads
the "What went wrong (team)" column (#lm-qr-wrong, filled by
web/js/panels/last_match.js _renderQrColumn, which puts the producer's why
in the row's data-tt-html), at 1920x1080 and 1920x920:
  - ARAM Mayhem (queue 2400): the recorded game behind
    last_match_mayhem.json never trips the 8000g line, so the test serves
    that fixture with its wrong_team column recomputed by the producer from
    the fixture's own enriched block with the enemy roster 9000g richer. The
    row paints the ARAM advice, never "mid-game objective trades".
  - URF Brawl (queue 900, Summoner's Rift): the shipped fixture, unmodified,
    keeps the Rift advice (positive control).
"""
import copy
import json
from pathlib import Path

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

ROOT = Path(__file__).resolve().parents[2]
MAYHEM = ROOT / "web" / "data" / "ui_mock" / "last_match_mayhem.json"

_READ = """() => {
  const ul = document.getElementById('lm-qr-wrong');
  const li = ul ? [...ul.querySelectorAll('li')] : [];
  const row = li.find((x) => x.textContent.trim().startsWith('Gold deficit'));
  const box = row ? row.getBoundingClientRect() : null;
  return {
    texts: li.map((x) => x.textContent.trim()),
    why: row ? row.getAttribute('data-tt-html') : null,
    visible: !!(box && box.width > 0 && box.height > 0),
  };
}"""


def _mayhem_with_gold_gap():
    from dashboard.builders_last_match import (
        _compute_wrong_team_from_enriched)
    fx = json.loads(MAYHEM.read_text(encoding="utf-8"))
    out = copy.deepcopy(fx)
    m = out["match"]
    e = m["enriched"]
    my_tid = e["team_id"]
    mine = sum(int(r.get("gold") or 0) for r in e["roster"]
               if r.get("team_id") == my_tid)
    theirs = sum(int(r.get("gold") or 0) for r in e["roster"]
                 if r.get("team_id") != my_tid)
    opp = [r for r in e["roster"] if r.get("team_id") != my_tid]
    bump = (mine + 9000 - theirs) // len(opp) + 1
    for r in opp:
        r["gold"] = int(r.get("gold") or 0) + bump
    out["quick_review"]["wrong_team"] = _compute_wrong_team_from_enriched(
        e, m["kills"], m["deaths"], m["assists"], mode=m.get("mode"))
    return out


def _paint(mock_server, pw_browser, mode, height, body=None):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(
        ignore_https_errors=True, viewport={"width": 1920, "height": height})
    if body is not None:
        ctx.route("**/data/ui_mock/last_match_mayhem.json",
                  lambda route: route.fulfill(
                      status=200, content_type="application/json",
                      body=json.dumps(body)))
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    try:
        page.goto(mock_server.url + f"/?ui_mock=1&mode={mode}#last-match",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_function(
            "(() => { const ul = document.getElementById('lm-qr-wrong');"
            " return !!(ul && [...ul.querySelectorAll('li')].some("
            " (x) => x.textContent.trim().startsWith('Gold deficit'))); })()",
            timeout=10_000,
        )
        r = page.evaluate(_READ)
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    return r


@pytest.mark.parametrize("height", [1080, 920])
def test_mayhem_gold_deficit_note_has_no_rift_objective_advice(
        mock_server, pw_browser, height):
    from dashboard.builders_last_match import _GOLD_DEFICIT_REVIEW
    body = _mayhem_with_gold_gap()
    rows = [x for x in body["quick_review"]["wrong_team"]
            if x["text"].startswith("Gold deficit")]
    assert len(rows) == 1, body["quick_review"]["wrong_team"]
    r = _paint(mock_server, pw_browser, "mayhem", height, body=body)
    assert r["visible"], r
    assert r["why"] == rows[0]["why"], r
    assert r["why"].endswith(" - " + _GOLD_DEFICIT_REVIEW["aram"]), r
    assert "objective trades" not in r["why"], r


@pytest.mark.parametrize("height", [1080, 920])
def test_urf_gold_deficit_note_keeps_the_rift_advice(
        mock_server, pw_browser, height):
    r = _paint(mock_server, pw_browser, "brawl", height)
    assert r["visible"], r
    assert r["why"].endswith(" - review mid-game objective trades."), r
