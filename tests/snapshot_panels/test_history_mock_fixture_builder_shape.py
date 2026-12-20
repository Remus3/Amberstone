"""
tests/snapshot_panels/test_history_mock_fixture_builder_shape.py
The History ?ui_mock=1 fixture carries the value shapes the History builder
really sends, and a History session row names its played time the way the
Session strip does (s144 lane uiux, S144-U-467).

Measured before the fix, web/data/ui_mock/history.json against
dashboard/builders.py `_build_history` (`_load_match_rows` +
`_group_sessions` + `_agg_session`, then date / duration_label):
  - every session's duration_label was hand-written ("2h 18m", "0h 28m")
    and none was the played time of its own rows (the 2026-05-22 rows sum
    to 7382 s, 2h 3m); the builder sends whole minutes ("123m"), so the
    live History list painted "123m" / "137m" while the Session strip names
    the same session "2h 3m" - the fixture hid that;
  - the sessions lacked started_at / last_at / time_played_s / total_kda /
    avg_kda / grades / modes / champions, the rows lacked kills / deaths /
    assists / label / result, and the season / prior_season rows had no
    win, so every one of them painted a "?" result badge;
  - the scopes did not nest (season left out four of the 14d sessions,
    the 2026-03-15 "prior_season" session sat inside the 90-day season and
    "all" held no session at all), and season_stats differed per scope
    while the builder sends one whole-store block in every scope;
  - "RenataGlasc" / "MissFortune" are Data Dragon ids, not the display
    names the store holds.

Contract pinned here:
  - each scope slice is what the real `_build_history(scope)` returns for
    the fixture's own rows read at the fixture's "now" (rows from the
    "all" scope, store and clock stubbed), session for session;
  - every row carries the builder's row keys with the store's shapes and
    its result is `classify(row)`; season_stats and last20 are one block,
    the same in every scope, recomputed from the rows the way the builder
    computes them over the rewind store;
  - rendered (headless Chromium, /?ui_mock=1#history): each session row
    paints and names its played time from time_played_s ("1h 31m", "28m"),
    the "all" tab lists every session, and a missing or junk
    time_played_s falls back to the duration_label text.
S144-U-1033 replaced the 2026-05-22 rows with the four games home.json shows,
so the figures measured above are the older rows'.
Values are synthetic (no real game id, match id, puuid or Riot ID).
"""
import copy
import datetime as _dt
import json
import re
from pathlib import Path

from tests.snapshot_panels.conftest import _WS_STUB

ROOT = Path(__file__).resolve().parent.parent.parent
FIXTURE = ROOT / "web" / "data" / "ui_mock" / "history.json"
TS_RE = re.compile(r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$")
SCOPES = ("14d", "season", "prior_season", "all")
ROWS = "#history-session-list .history-session-row"

# dashboard/builders.py `_load_match_rows` row keys (game_mode: S144-U-896).
ROW_KEYS = {
    "timestamp", "mode", "champion", "grade", "kda", "duration_s",
    "kills", "deaths", "assists", "label", "win", "result", "game_mode",
}
SESSION_KEYS = {
    "games", "started_at", "last_at", "time_played_s", "total_kda",
    "avg_kda", "grades", "modes", "champions", "matches", "date",
    "duration_label",
}
SEASON_KEYS = {
    "total", "avg_kda", "favorite", "wins", "losses", "win_rate",
    "win_rate_display",
}
# The 14d sessions, newest first: (date, played time the row paints).
PLAYED_14D = [
    ("2026-05-22", "1h 31m"),
    ("2026-05-20", "1h 8m"),
    ("2026-05-18", "2h 17m"),
    ("2026-05-15", "28m"),
    ("2026-05-12", "12m"),
]


def _body():
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def _all_rows(body):
    return [m for s in body["scopes"]["all"]["sessions"] for m in s["matches"]]


def test_history_fixture_rows_carry_the_store_shapes():
    from core.resolved_wr import classify

    body = _body()
    for scope in SCOPES:
        sl = body["scopes"][scope]
        assert sl["scope"] == scope, scope
        assert sl["sessions"], scope
        for s in sl["sessions"]:
            assert set(s) == SESSION_KEYS, (scope, sorted(set(s) ^ SESSION_KEYS))
            for r in s["matches"]:
                assert set(r) == ROW_KEYS, sorted(set(r) ^ ROW_KEYS)
                assert TS_RE.match(r["timestamp"]), r["timestamp"]
                _dt.datetime.strptime(r["timestamp"], "%Y-%m-%d %H:%M:%S")
                assert r["mode"] in ("SR", "ARAM", "ARENA"), r["mode"]
                assert r["grade"] in ("S", "A", "B", "C", "D", "F"), r["grade"]
                for k in ("duration_s", "kills", "deaths", "assists"):
                    assert isinstance(r[k], int) and not isinstance(r[k], bool), (k, r)
                assert r["kda"] == f"{r['kills']}/{r['deaths']}/{r['assists']}", r
                assert r["win"] in (True, False), r
                assert r["result"] == classify(r), r
                # Display names, never a Data Dragon id such as "MissFortune".
                assert not re.search(r"[a-z][A-Z]", r["champion"]), r["champion"]
    rows = _all_rows(body)
    stamps = [r["timestamp"] for r in rows]
    assert stamps == sorted(stamps, reverse=True), "rows are newest-first"
    assert len(set(stamps)) == len(stamps), "one row per stored time stamp"


def test_history_fixture_scopes_are_what_the_builder_returns(monkeypatch):
    from dashboard import builders

    body = _body()
    now = _dt.datetime.strptime(body["now"], "%Y-%m-%d %H:%M:%S")
    real_dt = _dt.datetime

    class _Frozen(real_dt):
        @classmethod
        def now(cls, tz=None):
            del tz
            return now

    rows = _all_rows(body)
    monkeypatch.setattr(builders, "_load_match_rows",
                        lambda limit=None: copy.deepcopy(rows))
    # The rewind store is a second database; season_stats / last20 are
    # checked from the rows below, not read from the machine's store.
    monkeypatch.setattr(builders, "_ro_conn", lambda path: None)
    monkeypatch.setattr(_dt, "datetime", _Frozen)
    built = {sc: builders._build_history(sc) for sc in SCOPES}
    monkeypatch.setattr(_dt, "datetime", real_dt)
    for sc in SCOPES:
        want = built[sc]["sessions"]
        got = body["scopes"][sc]["sessions"]
        assert len(got) == len(want), (sc, len(got), len(want))
        for g, w in zip(got, want):
            assert g == w, (sc, g["date"], w["date"])
    # The scopes nest the way the builder's cutoffs do.
    n = {sc: sum(s["games"] for s in body["scopes"][sc]["sessions"]) for sc in SCOPES}
    assert n["14d"] < n["season"] < n["all"], n
    assert n["season"] + n["prior_season"] == n["all"], n


def test_history_fixture_season_block_is_one_whole_store_block():
    from core.resolved_wr import resolved_wr, wr_pct

    body = _body()
    rows = _all_rows(body)
    blocks = [body["scopes"][sc]["season_stats"] for sc in SCOPES]
    l20s = [body["scopes"][sc]["last20"] for sc in SCOPES]
    assert all(b == blocks[0] for b in blocks), blocks
    assert all(b == l20s[0] for b in l20s), l20s
    ss = blocks[0]
    assert set(ss) == SEASON_KEYS, sorted(set(ss) ^ SEASON_KEYS)
    wins, decided, disp = resolved_wr(rows)
    # The builder's season SQL: AVG of (K+A)/D, or K+A on a deathless game.
    kdas = [((r["kills"] + r["assists"]) / r["deaths"]) if r["deaths"]
            else (r["kills"] + r["assists"]) for r in rows]
    counts = {}
    for r in rows:
        counts[r["champion"]] = counts.get(r["champion"], 0) + 1
    top = max(counts.values())
    assert ss["total"] == len(rows), ss
    assert ss["wins"] == wins and ss["losses"] == decided - wins, ss
    assert ss["win_rate"] == wr_pct(wins, decided), ss
    assert ss["win_rate_display"] == disp, ss
    assert ss["avg_kda"] == round(sum(kdas) / len(kdas), 2), ss
    assert counts[ss["favorite"]] == top, (ss, counts)
    assert list(counts.values()).count(top) == 1, "one most-played champion"
    kinds = [r["result"] for r in rows if r["result"] in ("win", "loss")][:20]
    l20 = l20s[0]
    assert l20["results"] == ["W" if k == "win" else "L" for k in kinds], l20
    assert l20["wins"] == kinds.count("win"), l20
    assert l20["losses"] == len(kinds) - kinds.count("win"), l20
    assert l20["win_rate"] == wr_pct(kinds.count("win"), len(kinds)), l20


_ROWS_JS = r"""(sel) => [...document.querySelectorAll(sel)].map((li) => ({
  date: li.dataset.sessionDate || '',
  played: (li.querySelector('span.dim:last-child') || {}).textContent || '',
  label: li.getAttribute('aria-label') || '',
}))"""


def _open(pw_browser, mock_server, body, n_rows, scope=None):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    text = json.dumps(body)
    page.route("**/data/ui_mock/history.json",
               lambda r: r.fulfill(status=200, content_type="application/json",
                                   body=text))
    page.goto(mock_server.url + "/?ui_mock=1#history",
              wait_until="domcontentloaded", timeout=15_000)
    page.wait_for_function(
        "(sel) => document.body.dataset.view === 'history' && "
        "document.querySelectorAll(sel).length === 5",
        arg=ROWS, timeout=12_000)
    if scope:
        page.click(f"#history-scope-tabs .view-tab[data-scope='{scope}']")
        page.wait_for_function(
            "([sel, n]) => document.querySelectorAll(sel).length === n",
            arg=[ROWS, n_rows], timeout=10_000)
    return ctx, page, errors


def test_history_session_rows_name_the_played_time(mock_server, pw_browser):
    body = _body()
    ctx, page, errors = _open(pw_browser, mock_server, body, 5)
    try:
        got = page.evaluate(_ROWS_JS, ROWS)
    finally:
        page.close()
        ctx.close()
    assert not errors, errors
    assert [(r["date"], r["played"]) for r in got] == PLAYED_14D, got
    for r, (_date, played) in zip(got, PLAYED_14D):
        assert r["label"].endswith(f", {played} - show its matches"), r


def test_history_all_tab_lists_every_session(mock_server, pw_browser):
    body = _body()
    want = body["scopes"]["all"]["sessions"]
    ctx, page, errors = _open(pw_browser, mock_server, body, len(want), "all")
    try:
        got = page.evaluate(_ROWS_JS, ROWS)
    finally:
        page.close()
        ctx.close()
    assert not errors, errors
    assert [r["date"] for r in got] == [s["date"] for s in want], got
    assert got[-1]["played"] == "1h 38m", got


def test_history_played_time_falls_back_to_the_label(mock_server, pw_browser):
    body = _body()
    sess = body["scopes"]["14d"]["sessions"]
    sess[0]["time_played_s"] = "5504"
    sess[1]["time_played_s"] = -60
    sess[2]["time_played_s"] = 8228.5
    sess[3]["time_played_s"] = True
    del sess[4]["time_played_s"]
    sess[4]["duration_label"] = 12
    ctx, page, errors = _open(pw_browser, mock_server, body, 5)
    try:
        got = page.evaluate(_ROWS_JS, ROWS)
    finally:
        page.close()
        ctx.close()
    assert not errors, errors
    assert [r["played"] for r in got] == ["91m", "68m", "137m", "28m", ""], got
    assert got[4]["label"].endswith("1 game - show its matches"), got[4]
