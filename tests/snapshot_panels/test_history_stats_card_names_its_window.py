"""
tests/snapshot_panels/test_history_stats_card_names_its_window.py
The History stats card names the window it really counts (s144 lane uiux,
S144-U-468).

Measured before the fix: dashboard/builders.py `_build_history(scope)`
reads its season_stats block from the whole rewind store on every scope
(one block, the same under 14 Days, Whole Season, Prior Season and All;
item 77 / RM-610 made that store the History win-rate authority), and the
regenerated ?ui_mock=1 fixture carries exactly that (S144-U-467: 25 games,
15W-10L, 60.0%, Jinx). The card head still read "SEASON STATS" under every
tab, so the 14 Days tab listed five sessions of 14 games over a card
saying "SEASON STATS - Total matches 25": a whole-store number painted as
if it were the picked tab's season.

Contract pinned here:
  - the card head reads "ALL GAMES" before the first fetch (web/index.html)
    and after every unfiltered paint, under each of the four scope tabs,
    while the card's values stay the builder's one whole-store block;
  - a filter still retitles the card to the filtered view (Jinx -> "JINX
    STATS", 3 games) and clearing it restores "ALL GAMES" and the block;
  - a failed fetch resets the card to "-" under the same "ALL GAMES" head.
Values are synthetic (no real game id, match id, puuid or Riot ID).
"""
import json
import re
from pathlib import Path

from tests.snapshot_panels.conftest import _WS_STUB

ROOT = Path(__file__).resolve().parent.parent.parent
FIXTURE = ROOT / "web" / "data" / "ui_mock" / "history.json"
INDEX = ROOT / "web" / "index.html"
SCOPES = ("14d", "season", "prior_season", "all")
ROWS = "#history-session-list .history-session-row"
HEAD = "ALL GAMES"

_CARD_JS = """() => ({
  head: (document.getElementById('history-season-head') || {}).textContent || '',
  total: (document.getElementById('history-season-total') || {}).textContent || '',
  wr: (document.getElementById('history-season-wr') || {}).textContent || '',
  kda: (document.getElementById('history-season-kda') || {}).textContent || '',
  fav: (document.getElementById('history-season-fav') || {}).textContent || '',
})"""


def _body():
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def _block_card(block):
    return {
        "head": HEAD,
        "total": str(block["total"]),
        "wr": f"{float(block['win_rate']):.1f}%",
        "kda": f"{float(block['avg_kda']):.2f}",
        "fav": block["favorite"],
    }


def _open(pw_browser, mock_server, body=None, fail=False):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    if fail:
        page.route("**/data/ui_mock/history.json",
                   lambda r: r.fulfill(status=500, body="boom"))
    elif body is not None:
        text = json.dumps(body)
        page.route("**/data/ui_mock/history.json",
                   lambda r: r.fulfill(status=200,
                                       content_type="application/json",
                                       body=text))
    page.goto(mock_server.url + "/?ui_mock=1#history",
              wait_until="domcontentloaded", timeout=15_000)
    return ctx, page, errors


def _scope_games(body, scope):
    return sum(s["games"] for s in body["scopes"][scope]["sessions"])


def test_static_card_head_names_the_whole_store_window():
    html = INDEX.read_text(encoding="utf-8")
    m = re.search(r'id="history-season-head"[^>]*>([^<]*)<', html)
    assert m, "history-season-head not found in web/index.html"
    assert m.group(1).strip() == HEAD, m.group(1)


def test_fixture_block_is_whole_store_not_the_14d_tab():
    # The premise: the card's block counts more games than the 14d tab
    # lists, and equals the "all" store, so naming it a season was wrong.
    body = _body()
    block = body["scopes"]["14d"]["season_stats"]
    assert _scope_games(body, "14d") < block["total"]
    assert _scope_games(body, "all") == block["total"]
    for sc in SCOPES:
        assert body["scopes"][sc]["season_stats"] == block, sc


def test_card_names_all_games_under_every_scope_tab(mock_server, pw_browser):
    body = _body()
    ctx, page, errors = _open(pw_browser, mock_server, body)
    seen = {}
    try:
        for sc in SCOPES:
            n_rows = len(body["scopes"][sc]["sessions"])
            if sc != "14d":
                page.click(
                    f"#history-scope-tabs .view-tab[data-scope='{sc}']")
            page.wait_for_function(
                "([sel, n, total]) => document.body.dataset.view === "
                "'history' && document.querySelectorAll(sel).length === n "
                "&& (document.getElementById('history-season-total') || {})"
                ".textContent === total",
                arg=[ROWS, n_rows, str(body["scopes"][sc]["season_stats"]
                                        ["total"])],
                timeout=12_000)
            seen[sc] = page.evaluate(_CARD_JS)
    finally:
        page.close()
        ctx.close()
    assert not errors, errors
    for sc in SCOPES:
        want = _block_card(body["scopes"][sc]["season_stats"])
        got = {k: v.strip() for k, v in seen[sc].items()}
        assert got == want, (sc, got, want)


def test_filter_retitles_and_clear_restores_all_games(mock_server, pw_browser):
    body = _body()
    total = str(body["scopes"]["14d"]["season_stats"]["total"])
    ctx, page, errors = _open(pw_browser, mock_server, body)
    try:
        page.wait_for_function(
            "(t) => (document.getElementById('history-season-total') || {})"
            ".textContent === t", arg=total, timeout=12_000)
        page.select_option("#history-filter-champion", label="Jinx")
        page.wait_for_function(
            "() => document.getElementById('history-season-total')"
            ".textContent.trim() === '3'", timeout=5_000)
        filtered = page.evaluate(_CARD_JS)
        page.select_option("#history-filter-champion", value="")
        page.wait_for_function(
            "(t) => document.getElementById('history-season-total')"
            ".textContent === t", arg=total, timeout=5_000)
        cleared = page.evaluate(_CARD_JS)
    finally:
        page.close()
        ctx.close()
    assert not errors, errors
    assert filtered["head"].strip() == "JINX STATS", filtered
    want = _block_card(body["scopes"]["14d"]["season_stats"])
    assert {k: v.strip() for k, v in cleared.items()} == want, cleared


def test_failed_fetch_keeps_the_all_games_head(mock_server, pw_browser):
    ctx, page, errors = _open(pw_browser, mock_server, fail=True)
    try:
        page.wait_for_function(
            "() => /did not load/.test((document.getElementById("
            "'history-session-list') || {}).textContent || '')",
            timeout=12_000)
        card = page.evaluate(_CARD_JS)
    finally:
        page.close()
        ctx.close()
    assert not errors, errors
    assert {k: v.strip() for k, v in card.items()} == {
        "head": HEAD, "total": "-", "wr": "-", "kda": "-", "fav": "-"}, card
