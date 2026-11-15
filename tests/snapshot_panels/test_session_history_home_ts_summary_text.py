"""
tests/snapshot_panels/test_session_history_home_ts_summary_text.py
S144-U-463 (s144 uiux): the History row deep-link key, the History filter
sort, the Home RECENT card time / link / deep-link key and the Session
summary strip read the stored timestamp, counts, KDA ratio and labels only
when each is an honest value.

THE DEFECT. web/js/main.js (after S144-U-462 fixed the painted row time)
still read these raw:
  - `_historyMatchRowEl` stamped `data-match-ts` from any truthy
    `m.timestamp`, so 5 or an object became the row's deep-link key "5" /
    "[object Object]" while the row link (S144-U-462) stayed inert;
  - the Home RECENT card split `(m.timestamp || "")` for its tooltip time,
    so 5, true, a list or an object THREW out of `_homeRenderRecent` and the
    Home render after it (THIS WEEK, trends, TONIGHT'S PICK, snapshot) never
    ran; and any truthy timestamp armed the card as a button that stored the
    junk as the History deep-link key;
  - the Session summary strip painted `d.games`, `d.window_label`,
    `d.last_at` and `d.total_kda` as given, called `d.avg_kda.toFixed`
    on any non-null value (a string "2.5" THREW, so the match rows and
    REPLAYED CHAMPIONS never rendered), and painted `Object.entries` of the
    grade / mode counts unchecked, so a list ["S"] read "0xS", a string
    "SR" read "0 S . 1 R" and a junk count painted as given.

THE RULING. dashboard/builders.py `_agg_session` / `_build_session_summary`
send games as an integer, the labels and KDA as text, avg_kda as a number
and grades / modes as an object of name -> integer count. A timestamp is
honest text (`_textOf`, trimmed); only an honest one keys the row, arms the
Home card and is stored as the deep-link key. The Session strip paints an
honest label or "-", a non-negative integer game count or "0", a finite
avg_kda to 2 places or "-", and the grade / mode lines join only entries
whose name is honest text and whose count is a positive integer ("-" when
none is left).

WHAT IS MEASURED (headless Chromium, rendered DOM, never a grep): the
History row `data-match-ts`, the Home card role / time tooltip / stored key,
that the Home render ran past the RECENT cards, the Session strip text, that
the Session rows rendered, and zero page errors. Junk rows are synthetic;
no game data.
"""
import json
from pathlib import Path

from tests.snapshot_panels.conftest import _WS_STUB

ROOT = Path(__file__).resolve().parent.parent.parent
MOCK = ROOT / "web" / "data" / "ui_mock"
TIMES = chr(0xD7)  # the grade-count separator, U+00D7
DOT = chr(0xB7)  # the mode-count separator, U+00B7

# timestamp -> the honest key it yields ("" = none)
_TS_CASES = [
    (5, ""),
    (True, ""),
    ({"a": 1}, ""),
    (["2025-01-10 00:00:00"], ""),
    ("   ", ""),
    (None, ""),
    (" 2025-01-16 18:05:00 ", "2025-01-16 18:05:00"),
    ("2025-01-17 07:00:00", "2025-01-17 07:00:00"),
]

_RECORD_STORE = r"""
(() => {
  window.__tsSet = [];
  const orig = Storage.prototype.setItem;
  Storage.prototype.setItem = function (k, v) {
    if (k === 'rc-history-focus-ts') window.__tsSet.push(String(v));
    return orig.call(this, k, v);
  };
})();
"""


def _fulfil(text):
    def handler(route):
        route.fulfill(status=200, content_type="application/json", body=text)
    return handler


def _open(pw_browser, mock_server, hash_, routes, ready_js):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    page.add_init_script(_RECORD_STORE)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    for name, body in routes.items():
        page.route(f"**/data/ui_mock/{name}", _fulfil(json.dumps(body)))
    page.goto(mock_server.url + "/?ui_mock=1&mode=sr" + hash_,
              wait_until="domcontentloaded", timeout=15_000)
    page.wait_for_function(ready_js, timeout=12_000)
    return ctx, page, errors


def _close(ctx, page, errors):
    page.close()
    ctx.close()
    assert not errors, errors[:3]


def _rows():
    return [{
        "champion": "Jinx", "mode": "SR", "grade": "A", "kda": "1/2/3",
        "timestamp": ts, "duration_s": 1500, "win": True, "result": "win",
        "id": i + 1,
    } for i, (ts, _want) in enumerate(_TS_CASES)]


_HSESS = "#history-session-list .history-session-row"


def test_history_row_deep_link_key_reads_text(mock_server, pw_browser):
    body = json.loads((MOCK / "history.json").read_text(encoding="utf-8"))
    s0 = body["scopes"]["14d"]["sessions"][0]
    s0["matches"] = _rows()
    s0["games"] = len(_TS_CASES)
    ctx, page, errors = _open(
        pw_browser, mock_server, "#history", {"history.json": body},
        f"document.body.dataset.view === 'history' && "
        f"document.querySelectorAll('{_HSESS}').length === 5")
    try:
        page.click(f"{_HSESS}:nth-child(1)")
        page.wait_for_function(
            "document.querySelectorAll('#history-match-list "
            f".history-match-row').length === {len(_TS_CASES)}",
            timeout=8_000)
        got = page.evaluate(
            "() => Array.from(document.querySelectorAll("
            "'#history-match-list .history-match-row')).map((li) => "
            "li.hasAttribute('data-match-ts') ? li.dataset.matchTs : '')")
    finally:
        _close(ctx, page, errors)
    assert got == [want for _ts, want in _TS_CASES], got


_HOME_READY = (
    "document.body.dataset.view === 'home' && document.querySelectorAll("
    "'#home-recent-list .home-recent-card').length === 3")

_CARDS_JS = r"""() => ({
  cards: Array.from(document.querySelectorAll(
    '#home-recent-list .home-recent-card')).map((c) => ({
      role: c.getAttribute('role'),
      tab: c.getAttribute('tabindex'),
      title: c.title,
  })),
  pickHidden: document.getElementById('home-coach-pick').hidden,
  pickChamp: document.getElementById('home-coach-pick-champ').textContent,
})"""


def _home(mock_server, pw_browser, stamps):
    body = json.loads((MOCK / "home.json").read_text(encoding="utf-8"))
    body["recent"] = body["recent"][:3]
    for card, ts in zip(body["recent"], stamps):
        card["timestamp"] = ts
    pick = body.get("tonight_pick") or {}
    ctx, page, errors = _open(
        pw_browser, mock_server, "#home", {"home.json": body}, _HOME_READY)
    return ctx, page, errors, _textchamp(pick)


def _textchamp(pick):
    c = pick.get("champion")
    return c.strip() if isinstance(c, str) else ""


def test_home_recent_junk_timestamp_neither_throws_nor_arms(
        mock_server, pw_browser):
    junk = [ts for ts, want in _TS_CASES if not want]
    for i in range(0, len(junk), 3):
        stamps = (junk[i:i + 3] + ["2025-01-17 07:00:00"] * 3)[:3]
        ctx, page, errors, champ = _home(mock_server, pw_browser, stamps)
        try:
            got = page.evaluate(_CARDS_JS)
        finally:
            _close(ctx, page, errors)
        for j, ts in enumerate(stamps):
            card = got["cards"][j]
            armed = isinstance(ts, str) and bool(ts.strip())
            assert card["role"] == ("button" if armed else None), (ts, got)
            assert card["tab"] == ("0" if armed else None), (ts, got)
            for bad in ("[object Object]", "true", "undefined"):
                assert bad not in card["title"], (ts, got)
        # The Home render ran past the RECENT cards: the pick painted.
        assert champ and got["pickHidden"] is False, got
        assert got["pickChamp"] == champ, got


def test_home_recent_card_stores_the_trimmed_key_and_its_time(
        mock_server, pw_browser):
    stamps = [" 2025-01-16 18:05:00 ", "2025-01-17 07:00:00", 5]
    ctx, page, errors, _champ = _home(mock_server, pw_browser, stamps)
    try:
        before = page.evaluate(_CARDS_JS)
        page.click("#home-recent-list .home-recent-card:nth-child(1)")
        page.wait_for_function("window.__tsSet.length === 1", timeout=5_000)
        stored = page.evaluate("() => window.__tsSet.slice()")
    finally:
        _close(ctx, page, errors)
    assert stored == ["2025-01-16 18:05:00"], stored
    assert "6:05 PM" in before["cards"][0]["title"], before
    assert "7:00 AM" in before["cards"][1]["title"], before
    assert before["cards"][2]["role"] is None, before


_SESS_JS = r"""() => {
  const t = (id) => document.getElementById(id).textContent;
  return {
    window: t('session-window'), games: t('session-games'),
    last: t('session-last'), kda: t('session-kda'), avg: t('session-avg'),
    grades: t('session-grades'), modes: t('session-modes'),
    rows: document.querySelectorAll(
      '#session-matches .history-match-row').length,
  };
}"""


def _session(mock_server, pw_browser, **over):
    body = json.loads((MOCK / "session.json").read_text(encoding="utf-8"))
    body.update(over)
    n = len(body["matches"])
    ctx, page, errors = _open(
        pw_browser, mock_server, "#session", {"session.json": body},
        "document.body.dataset.view === 'session' && "
        "document.getElementById('session-games').textContent !== '-'")
    try:
        page.wait_for_function(
            "document.querySelectorAll('#session-matches "
            f".history-match-row').length === {n}", timeout=8_000)
        return page.evaluate(_SESS_JS), n
    finally:
        _close(ctx, page, errors)


def test_session_strip_shipped_fixture_paints_as_before(
        mock_server, pw_browser):
    got, n = _session(mock_server, pw_browser)
    assert got["games"] == "6" and got["avg"] == "4.79", got
    assert got["kda"] == "47/24/68", got
    assert got["grades"] == f"S{TIMES}2 A{TIMES}3 B{TIMES}1", got
    # S144-U-466: the fixture carries the store's modes (SR / ARAM / ARENA)
    # and the strip reads the most-played mode first.
    assert got["modes"] == f"ARAM 3 {DOT} SR 2 {DOT} ARENA 1", got
    assert got["rows"] == n, got


def test_session_strip_junk_never_paints_or_throws(mock_server, pw_browser):
    cases = [
        dict(avg_kda="2.5", grades=["S"], modes="SR", games=True,
             window_label=5, last_at={"a": 1}, total_kda=["1/2/3"]),
        dict(avg_kda={"a": 1}, grades="SA", modes=["ARAM"], games="6",
             window_label=["x"], last_at=True, total_kda=7),
        dict(avg_kda=True, grades={}, modes=None, games=-2,
             window_label="  ", last_at="  ", total_kda="  "),
    ]
    for over in cases:
        got, n = _session(mock_server, pw_browser, **over)
        assert got["avg"] == "-", (over, got)
        assert got["grades"] == "-", (over, got)
        assert got["modes"] == "-", (over, got)
        assert got["games"] == "0", (over, got)
        assert got["window"] == "-", (over, got)
        assert got["last"] == "-", (over, got)
        assert got["kda"] == "-", (over, got)
        assert got["rows"] == n, (over, got)


def test_session_strip_counts_keep_only_honest_entries(
        mock_server, pw_browser):
    got, _n = _session(
        mock_server, pw_browser,
        avg_kda=3, games=4, window_label=" current session ",
        last_at=" 3:58 PM ", total_kda=" 9/1/7 ",
        grades={"S": 2, "A": "3", "B": True, "C": 1.5, "D": 0, " ": 4,
                " F ": 1},
        modes={"ARAM": 3, "Arena": {"a": 1}, "SR": -1, "URF": [2],
               " Ranked Solo ": 1})
    assert got["avg"] == "3.00", got
    assert got["games"] == "4", got
    assert got["window"] == "current session", got
    assert got["last"] == "3:58 PM", got
    assert got["kda"] == "9/1/7", got
    assert got["grades"] == f"S{TIMES}2 F{TIMES}1", got
    assert got["modes"] == f"ARAM 3 {DOT} Ranked Solo 1", got
