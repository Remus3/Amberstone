"""
tests/snapshot_panels/test_list_later_game_render_s144u930.py
S144-U-930 (s144 uiux): a History or Home row whose stored LCU detail records
a LATER game paints like a pre-ingest row - no win / loss tint, no other
game's mode word, items or Classic / Mayhem pill, and no W or L in the
session tally.

WHY. The pre-item-211 ingest race stamped the next game's LCU detail on the
previous match row (measured read-only 2026-12-16: 10 of 354 non-TFT rows).
The Post Game Review refuses such a detail since S144-U-929; the lists read
the same blob without the check, so History tinted those rows with the other
game's result, counted it in the session W-L chip, and named an ARAM row
holding a later ARAM Mayhem game "ARAM MAYHEM"; Home's Recent strip would
paint the other game's six items. dashboard/builders_home.py _own_game_raw
withholds such a blob in _load_match_rows and _build_home_summary.

The page is fed the builders' OWN payload for the synthetic store in
tests/test_list_detail_later_game_s144u930.py (four rows: an ARAM Mayhem
game with its own detail, an ARAM row and an SR row each holding a later
game's detail, a pre-ingest SR row), routed in as the ?ui_mock=1 fixture,
rendered in headless Chromium at 1920x920. Synthetic ids only (RM-906).
"""
import json
from pathlib import Path
from unittest import mock

from tests.snapshot_panels.conftest import _WS_STUB
from tests.test_list_detail_later_game_s144u930 import ROWS, _with_db

ROOT = Path(__file__).resolve().parents[2]
_MOCK = ROOT / "web" / "data" / "ui_mock"
DOT = chr(0xB7)


def _built(tmp_path):
    import dashboard.builders as B
    import dashboard.builders_home as H

    (tmp_path / "h").mkdir()
    (tmp_path / "r").mkdir()
    hist = _with_db(tmp_path / "h", B, lambda: B._build_history("all"))
    with mock.patch.object(H, "_get_lcu_for_rank", return_value=None):
        home = _with_db(tmp_path / "r", H, H._build_home_summary)
    return hist, home


def _fulfil(text):
    def handler(route):
        route.fulfill(status=200, content_type="application/json", body=text)
    return handler


def _load(pw_browser, mock_server, route, body, url, ready):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.route(f"{route}", _fulfil(json.dumps(body)))
    page.goto(mock_server.url + url, wait_until="domcontentloaded",
              timeout=15_000)
    page.wait_for_function(ready, timeout=12_000)
    return ctx, page, errors


_READ_HISTORY = r"""() => ({
  wl: (document.querySelector(
    "#history-session-list .history-session-row[data-session-idx='0'] .hs-wl")
    || {}).textContent || '',
  rows: [...document.querySelectorAll('#history-match-list .history-match-row')]
    .map((li) => ({
      name: (li.querySelector('.hmr-name') || {}).textContent || '',
      result: li.dataset.result || '',
      tinted: li.classList.contains('result-win')
        || li.classList.contains('result-loss'),
      ow: li.scrollWidth - li.clientWidth,
    })),
})"""


def test_history_paints_a_later_games_row_like_a_pre_ingest_row(
        tmp_path, mock_server, pw_browser):
    hist, _home = _built(tmp_path)
    sessions = hist["sessions"]
    assert len(sessions) == 1, sessions
    body = json.loads((_MOCK / "history.json").read_text(encoding="utf-8"))
    body["scopes"]["14d"]["sessions"] = sessions
    ctx, page, errors = _load(
        pw_browser, mock_server, "**/data/ui_mock/history.json", body,
        "/?ui_mock=1#history",
        "() => document.body.dataset.view === 'history' && document"
        ".querySelectorAll('#history-session-list .history-session-row')"
        ".length > 0")
    try:
        page.click("#history-session-list .history-session-row"
                   "[data-session-idx='0']")
        page.wait_for_function(
            "() => document.querySelectorAll('#history-match-list "
            ".history-match-row').length === 4", timeout=10_000)
        got = page.evaluate(_READ_HISTORY)
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    rows = got["rows"]
    # Only the Mayhem game's own detail counts: 1W-0L, not 2W-1L.
    assert " ".join(got["wl"].split()) == "1W-0L", got
    assert [r["name"] for r in rows] == [
        f"Jinx {DOT} ARAM MAYHEM", f"Xayah {DOT} ARAM", f"Kai'Sa {DOT} SR",
        f"Ezreal {DOT} SR"], rows
    assert [r["result"] for r in rows] == [
        "win", "unknown", "unknown", "unknown"], rows
    assert [r["tinted"] for r in rows] == [True, False, False, False], rows
    # Each withheld row reads exactly like the pre-ingest row.
    assert rows[1]["result"] == rows[2]["result"] == rows[3]["result"]
    assert all(r["ow"] <= 0 for r in rows), rows


_READ_HOME = r"""() => [...document.querySelectorAll(
    '#home-recent-list .home-recent-card')].map((c) => ({
  stripe: (c.querySelector('.home-recent-stripe') || {}).className || '',
  meta: (c.querySelector('.home-recent-meta') || {}).textContent || '',
  slots: c.querySelectorAll('.home-recent-items .home-recent-item-slot').length,
  painted: c.querySelectorAll(
    '.home-recent-items .home-recent-item-slot:not(.empty)').length,
  ow: c.scrollWidth - c.clientWidth,
}))"""


def test_home_recent_paints_a_later_games_row_like_a_pre_ingest_row(
        tmp_path, mock_server, pw_browser):
    _hist, home = _built(tmp_path)
    assert [r["champion"] for r in home["recent"]] == [
        r[2] for r in ROWS[:3]]
    body = json.loads((_MOCK / "home.json").read_text(encoding="utf-8"))
    body["recent"] = home["recent"]
    ctx, page, errors = _load(
        pw_browser, mock_server, "**/data/ui_mock/home.json", body,
        "/?ui_mock=1&mode=sr#home",
        "() => document.body.dataset.view === 'home' && document"
        ".querySelectorAll('#home-recent-list .home-recent-card')"
        ".length === 3")
    try:
        cards = page.evaluate(_READ_HOME)
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    assert [c["stripe"].split()[-1] for c in cards] == [
        "win", "neutral", "neutral"], cards
    assert [c["meta"].split(f" {DOT} ")[0] for c in cards] == [
        "ARAM Mayhem", "ARAM", "SR"], cards
    # Six empty slots on a withheld row, as on a pre-ingest row.
    assert [(c["slots"], c["painted"]) for c in cards] == [
        (6, 3), (6, 0), (6, 0)], cards
    assert all(c["ow"] <= 0 for c in cards), cards
