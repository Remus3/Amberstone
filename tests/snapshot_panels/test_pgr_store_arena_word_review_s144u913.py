"""
tests/snapshot_panels/test_pgr_store_arena_word_review_s144u913.py
S144-U-913 (s144 uiux): an Arena game whose enrichment carries no queue id and
no game mode reads as Arena in the WHOLE review, not only on the PGR card's
View Profile control: the result pill, the Team Comp groups and the team
totals chart, in the live review and in the archived review.

WHY. S144-U-912 made web/js/lib/match_family.js read the store row's mode
word ARENA (core/match_db.py: SR / ARAM / ARENA / BRAWL / TFT) as Arena, but
only web/js/panels/last_match.js _pgrInferMode passes that word in. The
result pill (_setHero), the Team Comp grouping (_tcArenaSides) and the team
totals chart (_setChart) in last_match.js, and the result pill and Team Comp
grouping in web/js/panels/historical_pgr.js, read the enriched queue id and
game mode only. So with both blank the same game was Arena on the card and
Summoner's Rift everywhere else: a VICTORY / DEFEAT pill from the LCU's
team-level win flag (meaningless across six duos), the twelve players split
on team_id 100 / 200 instead of by duo and placement, and the chart summing
one half of the lobby against the other. The _pgrInferMode comment even said
it made "the read _setChart and _tcArenaSides make". The backend reads the
store word too (dashboard/builders_last_match.py _is_arena_game).

Rule pinned here: with the enriched queue id and game mode blank, a store
mode word ARENA (trimmed, any case) renders the review exactly as the shipped
Arena fixture does (queue 1750, CHERRY). A store word that is not Arena
(SR / BRAWL) keeps the Rift read, so the equality is not passing on a page
that ignores the edit.

Value shapes: web/data/ui_mock/last_match_arena.json (mode ARENA, queue 1750,
CHERRY, 12-player roster, six duos), the blank game mode being a real stored
shape (S144-U-911's docstring). Synthetic names and ids only (RM-906).
"""
import json
from pathlib import Path

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

_ARENA = (Path(__file__).resolve().parents[2] / "web" / "data" / "ui_mock"
          / "last_match_arena.json")

_READ = """(p) => {
  const txt = (el) => (el ? el.textContent.trim() : null);
  const res = document.getElementById(p + '-result-badge');
  const rows = (id) => Array.from(document.querySelectorAll('#' + id + ' > li'))
    .map((li) => (li.classList.contains('lm-tc-team-label')
      ? 'LABEL ' + txt(li)
      : txt(li.querySelector('.lm-tc-name').firstChild)));
  const chart = document.getElementById('lm-chart-list');
  return {
    result: res && !res.hidden ? [txt(res), res.dataset.result || ''] : null,
    allyHead: txt(document.getElementById(p + '-tc-ally-result')),
    enemyHead: txt(document.getElementById(p + '-tc-enemy-result')),
    ally: rows(p + '-tc-ally-list'),
    enemy: rows(p + '-tc-enemy-list'),
    chart: p === 'lm' && chart
      ? Array.from(chart.querySelectorAll('.lm-chart-row'))
          .map((li) => li.textContent.replace(/\\s+/g, ' ').trim())
      : null,
  };
}"""


def _body(store_mode=..., **enriched):
    body = json.loads(_ARENA.read_text(encoding="utf-8"))
    body["match"]["enriched"].update(enriched)
    if store_mode is not ...:
        body["match"]["mode"] = store_mode
    return body


def _render(mock_server, pw_browser, view, body):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    payload = json.dumps(body)
    try:
        if view == "live":
            page.route("**/data/ui_mock/last_match_arena.json*",
                       lambda route: route.fulfill(
                           status=200, content_type="application/json",
                           body=payload))
            page.goto(mock_server.url + "/?ui_mock=1&mode=arena#last-match",
                      wait_until="domcontentloaded", timeout=15_000)
            prefix = "lm"
        else:
            page.route("**/api/last-match*", lambda route: route.fulfill(
                status=200, content_type="application/json", body=payload))
            page.goto(mock_server.url + "/?ui_mock=1&mode=sr#history",
                      wait_until="domcontentloaded", timeout=15_000)
            page.locator(
                "#history-session-list .history-session-row").first.click()
            page.locator(
                "#history-match-list .history-match-row").first.click()
            prefix = "hpgr"
        page.wait_for_function(
            f"document.querySelectorAll('#{prefix}-tc-table .lm-tc-row')"
            ".length >= 4", timeout=10_000)
        if view == "live":
            page.wait_for_function(
                "document.querySelectorAll('#lm-chart-list .lm-chart-row')"
                ".length >= 3", timeout=10_000)
        page.wait_for_timeout(200)
        out = page.evaluate(_READ, prefix)
    finally:
        page.close()
        ctx.close()
    out["errors"] = errors
    return out


_BLANK = {"queue_id": None, "game_mode": ""}


@pytest.mark.parametrize("view", ["live", "archive"])
def test_the_shipped_arena_fixture_reads_arena(mock_server, pw_browser, view):
    # The reference the store-word renders are held equal to.
    out = _render(mock_server, pw_browser, view, _body())
    assert out["errors"] == []
    assert out["result"] == ["ARENA", "neutral"]
    assert out["allyHead"] == "#2 OF 6"
    assert out["enemyHead"] == "5 TEAMS"
    assert len(out["ally"]) == 2
    assert sum(1 for r in out["enemy"] if r.startswith("LABEL ")) == 5
    if view == "live":
        assert out["chart"] and all(" vs avg " in r for r in out["chart"]), \
            out["chart"]


@pytest.mark.parametrize("view", ["live", "archive"])
@pytest.mark.parametrize("store_mode", ["ARENA", " arena "])
@pytest.mark.parametrize("queue_id", [None, 0])
def test_the_store_arena_word_renders_the_arena_review(
        mock_server, pw_browser, view, store_mode, queue_id):
    ref = _render(mock_server, pw_browser, view, _body())
    out = _render(mock_server, pw_browser, view,
                  _body(store_mode, queue_id=queue_id, game_mode=""))
    assert out["errors"] == []
    assert out["result"] == ["ARENA", "neutral"], out["result"]
    for key in ("allyHead", "enemyHead", "ally", "enemy", "chart"):
        assert out[key] == ref[key], (key, out[key], ref[key])


@pytest.mark.parametrize("view", ["live", "archive"])
@pytest.mark.parametrize("store_mode", ["SR", "BRAWL"])
def test_a_non_arena_store_word_keeps_the_rift_read(
        mock_server, pw_browser, view, store_mode):
    # Negative control: the fallback is not "anything reads Arena", and the
    # equality above is not passing on a page that ignores the edit.
    out = _render(mock_server, pw_browser, view, _body(store_mode, **_BLANK))
    assert out["errors"] == []
    assert out["result"] == ["VICTORY", "win"], out["result"]
    assert out["enemyHead"] != "5 TEAMS"
    assert not any(r.startswith("LABEL ") for r in out["enemy"]), out["enemy"]


@pytest.mark.parametrize("view", ["live", "archive"])
def test_the_enriched_game_mode_still_wins_over_the_store_word(
        mock_server, pw_browser, view):
    # The store word is a fallback for a BLANK enriched game mode only, the
    # order _pgrInferMode reads: a CLASSIC game stored as ARENA is the Rift.
    out = _render(mock_server, pw_browser, view,
                  _body("ARENA", queue_id=None, game_mode="CLASSIC"))
    assert out["errors"] == []
    assert out["result"] == ["VICTORY", "win"], out["result"]


def test_both_reviews_read_one_family_helper():
    # Source pin: every family read in both reviews goes through the
    # panel's _reviewFamily (enriched game mode, else the store word).
    root = Path(__file__).resolve().parents[2] / "web" / "js" / "panels"
    for name in ("last_match.js", "historical_pgr.js"):
        src = (root / name).read_text(encoding="utf-8")
        assert "function _reviewFamily(m, enriched)" in src, name
        calls = src.count("matchFamily(")
        assert calls == 1, f"{name}: {calls} matchFamily( reads, expected 1"
