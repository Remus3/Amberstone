"""
tests/snapshot_panels/test_session_mock_fixture_builder_shape.py
The Session ?ui_mock=1 fixture carries the value shapes the Session builder
really sends (s144 lane uiux, S144-U-466).

Measured before the fix, web/data/ui_mock/session.json against
dashboard/builders.py `_load_match_rows` + `_agg_session` +
`_build_session_summary` and the real match store (data/match_history.db,
read-only: modes SR / ARAM / ARENA, grades one letter S A B C D F, champion
display names such as "Kai'Sa", timestamps "YYYY-MM-DD HH:MM:SS"):
  - every match timestamp was a clock time ("3:58 PM"), and started_at /
    last_at were too ("11:42 AM"), so each Session row armed the historical
    Post Game Review link with a key no stored match can ever have, and the
    narrow-width checks measured a 7-character time no live row paints;
  - modes "Ranked Solo" / "Arena" and grades "B+" / "A-" / "S-", which the
    store never holds, and "RenataGlasc" (a Data Dragon id, not a name);
  - the match rows lacked duration_s, kills / deaths / assists, label, win
    and result, and the window_label was a free-text sentence.

Contract pinned here:
  - the fixture's summary is what `_agg_session` computes from the fixture's
    own match rows (games, started_at, last_at, time_played_s, total_kda,
    avg_kda, grades, modes, champions), the rows form ONE session under
    `_group_sessions`, and window_label is the builder's line in its ASCII
    form ("current session - <start> -> <last>");
  - every match row carries the builder's row keys with the store's value
    shapes, and its result is `classify(row)`;
  - rendered (headless Chromium, /?ui_mock=1#session): every MATCHES row is
    armed (role=button) and paints its stored timestamp whole, the strip
    paints the window, the grade and the mode tallies, and no page error.
Values are synthetic (no real game id, match id, puuid or Riot ID).
"""
import json
import re
from datetime import datetime
from pathlib import Path

from tests.snapshot_panels.conftest import _WS_STUB

ROOT = Path(__file__).resolve().parent.parent.parent
FIXTURE = ROOT / "web" / "data" / "ui_mock" / "session.json"
TIMES = chr(0xD7)  # the grade-count separator, U+00D7
DOT = chr(0xB7)  # the mode-count separator, U+00B7
TS_RE = re.compile(r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$")

# dashboard/builders.py `_load_match_rows` row keys (game_mode: S144-U-896).
ROW_KEYS = {
    "timestamp", "mode", "champion", "grade", "kda", "duration_s",
    "kills", "deaths", "assists", "label", "win", "result", "game_mode",
}
SUMMARY_KEYS = (
    "games", "started_at", "last_at", "time_played_s", "total_kda",
    "avg_kda", "grades", "modes", "champions",
)


def _body():
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def test_session_fixture_summary_is_what_the_builder_computes():
    from core.resolved_wr import classify
    from dashboard.builders import _agg_session, _group_sessions

    body = _body()
    rows = body["matches"]
    assert len(rows) >= 2, rows
    for r in rows:
        assert set(r) == ROW_KEYS, sorted(set(r) ^ ROW_KEYS)
        assert TS_RE.match(r["timestamp"]), r["timestamp"]
        datetime.strptime(r["timestamp"], "%Y-%m-%d %H:%M:%S")
        assert r["mode"] in ("SR", "ARAM", "ARENA"), r["mode"]
        assert r["grade"] in ("S", "A", "B", "C", "D", "F"), r["grade"]
        for k in ("duration_s", "kills", "deaths", "assists"):
            assert isinstance(r[k], int) and not isinstance(r[k], bool), (k, r)
        assert r["kda"] == f"{r['kills']}/{r['deaths']}/{r['assists']}", r
        assert r["win"] in (True, False, None), r
        assert r["result"] == classify(r), r
    stamps = [r["timestamp"] for r in rows]
    assert stamps == sorted(stamps, reverse=True), "rows are newest-first"
    groups = _group_sessions(rows)
    assert len(groups) == 1, [len(g) for g in groups]
    agg = _agg_session(rows)
    for k in SUMMARY_KEYS:
        assert body[k] == agg[k], (k, body[k], agg[k])
    assert body["window_label"] == (
        f"current session - {agg['started_at']} -> {agg['last_at']}"
    ), body["window_label"]


def _fulfil(text):
    def handler(route):
        route.fulfill(status=200, content_type="application/json", body=text)
    return handler


def test_session_fixture_rows_render_armed_with_the_stored_time(
        mock_server, pw_browser):
    body = _body()
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(
        ignore_https_errors=True, viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.route("**/data/ui_mock/session.json", _fulfil(json.dumps(body)))
    try:
        page.goto(mock_server.url + "/?ui_mock=1#session",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_function(
            "document.querySelectorAll('#session-matches li"
            " > .history-match-row').length > 0", timeout=10_000)
        got = page.evaluate("""() => {
          const t = (id) => (document.getElementById(id) || {}).textContent;
          return {
            window: t('session-window'), games: t('session-games'),
            grades: t('session-grades'), modes: t('session-modes'),
            rows: [...document.querySelectorAll(
              '#session-matches li > .history-match-row')].map((li) => ({
                role: li.getAttribute('role'),
                time: (li.querySelector('.hmr-time') || {}).textContent,
              })),
          };
        }""")
    finally:
        page.close()
        ctx.close()
    assert not errors, errors
    assert got["window"] == body["window_label"], got
    assert got["games"] == str(body["games"]), got
    # The builder keys the tallies newest-first ({"B": 1, "A": 3, "S": 2},
    # {"ARENA": 1, "ARAM": 3, "SR": 2}); the strip reads best grade first
    # and most-played mode first.
    assert list(body["grades"]) == ["B", "A", "S"], body["grades"]
    assert got["grades"] == f"S{TIMES}2 A{TIMES}3 B{TIMES}1", got
    assert got["modes"] == f"ARAM 3 {DOT} SR 2 {DOT} ARENA 1", got
    assert len(got["rows"]) == len(body["matches"]), got
    for row, m in zip(got["rows"], body["matches"]):
        assert row["role"] == "button", row
        assert row["time"] == m["timestamp"], (row, m)


def test_session_strip_orders_grades_best_first_and_modes_by_count(
        mock_server, pw_browser):
    body = _body()
    # "-" is the builder's no-grade stamp; a tie keeps the builder's order.
    body["grades"] = {"D": 1, "-": 2, "B": 1, "S": 1, "F": 1, "A": 2}
    body["modes"] = {"ARENA": 1, "SR": 2, "ARAM": 2, "?": 1}
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(
        ignore_https_errors=True, viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.route("**/data/ui_mock/session.json", _fulfil(json.dumps(body)))
    try:
        page.goto(mock_server.url + "/?ui_mock=1#session",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_function(
            "document.getElementById('session-grades') && "
            "document.getElementById('session-grades').textContent"
            ".indexOf('S') === 0", timeout=10_000)
        got = page.evaluate("""() => ({
          grades: document.getElementById('session-grades').textContent,
          modes: document.getElementById('session-modes').textContent,
        })""")
    finally:
        page.close()
        ctx.close()
    assert not errors, errors
    assert got["grades"] == (
        f"S{TIMES}1 A{TIMES}2 B{TIMES}1 D{TIMES}1 F{TIMES}1 -{TIMES}2"), got
    assert got["modes"] == f"SR 2 {DOT} ARAM 2 {DOT} ARENA 1 {DOT} ? 1", got
