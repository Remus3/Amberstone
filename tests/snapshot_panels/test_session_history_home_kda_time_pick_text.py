"""
tests/snapshot_panels/test_session_history_home_kda_time_pick_text.py
S144-U-462 (s144 uiux): the Session / History match rows, the Session
REPLAYED CHAMPIONS rows, the Home RECENT card and the Home TONIGHT'S PICK
card read the stored KDA line, timestamp, champion name, game count, mode
list, reason and grade only when each is an honest value.

THE DEFECT. web/js/main.js painted each value raw:
  - Session rows (`_sessionFetchAndRender`) and History rows
    (`_historyMatchRowEl`) painted `escapeHtml(m.kda)` and
    `escapeHtml(m.timestamp)`, so 5, true or an object read "5", "true" or
    "[object Object]", and any truthy timestamp armed the row as a link to
    the historical review keyed on that junk;
  - REPLAYED CHAMPIONS painted `c.champion` and `c.kda` as given and the game
    count as given while the filter tested `c.games | 0`, so 2.9 painted
    "2.9g";
  - the Home RECENT card painted `m.kda || "-"`, so 5 read "5";
  - TONIGHT'S PICK showed for any truthy champion (a list ["Jinx"] painted
    "Jinx" and the Jinx portrait), joined `pick.modes` without checking it
    is a list (a string mode list threw out of the Home render, so the
    snapshot card after it never ran), painted a missing reason as
    "undefined" and a list grade as "best S".

THE RULING. The builders send these as TEXT (dashboard/builders_home.py
`_home_tonight_pick`: champion, reason, a list of mode names, best_grade)
and the game count as an integer. `_textOf` (a trimmed string, else "")
feeds every text read. A junk KDA or timestamp paints what a missing one
paints ("" in a Session / History row, "-" on a Home card or REPLAYED row),
and only an honest timestamp arms the row link. A REPLAYED row paints the
integer its filter tested, and a junk champion reads "?". TONIGHT'S PICK
shows only for an honest champion; the reason line joins the honest reason,
the honest mode names and "best <grade>" when the grade is honest text whose
first letter is a grade (S A B C D F, kept whole so "S+" stays "S+"), and
reads "-" when none is left.

WHAT IS MEASURED (headless Chromium, rendered DOM, never a grep): the row
KDA / time text and link role, the REPLAYED rows, the Home card KDA, the
pick card visibility, name, portrait and reason, plus zero page errors.
Junk rows are synthetic; no game data.
"""
import json
from pathlib import Path

from tests.snapshot_panels.conftest import _WS_STUB

ROOT = Path(__file__).resolve().parent.parent.parent
MOCK = ROOT / "web" / "data" / "ui_mock"
DOT = chr(0xB7)  # the reason / row separator, U+00B7
JUNK_TEXT = ("5", "true", "[object Object]", "1/2/3,x", "undefined")

# (kda, timestamp) -> (want kda text, want time text, want link armed)
_CASES = [
    (5, 5, "", "", False),
    (True, True, "", "", False),
    ({"a": 1}, {"a": 1}, "", "", False),
    (["1/2/3", "x"], ["2025-01-10 00:00:00"], "", "", False),
    ("   ", "  ", "", "", False),
    (None, None, "", "", False),
    (" 1/2/3 ", " 2025-01-16 06:00:00 ", "1/2/3", "2025-01-16 06:00:00",
     True),
    ("4/0/9", "2025-01-17 07:00:00", "4/0/9", "2025-01-17 07:00:00", True),
]


def _rows():
    out = []
    for i, (kda, ts, _k, _t, _a) in enumerate(_CASES):
        out.append({
            "champion": "Jinx", "mode": "SR", "grade": "A", "kda": kda,
            "timestamp": ts, "duration_s": 1500, "win": True,
            "result": "win", "id": i + 1,
        })
    return out


def _fulfil(text):
    def handler(route):
        route.fulfill(status=200, content_type="application/json", body=text)
    return handler


def _open(pw_browser, mock_server, hash_, routes, ready_js):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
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


_ROW_JS = r"""(sel) => Array.from(document.querySelectorAll(sel)).map((li) => ({
  kda: (li.querySelector('.hmr-kda') || {}).textContent,
  time: (li.querySelector('.hmr-time') || {}).textContent,
  role: li.getAttribute('role'),
  tab: li.getAttribute('tabindex'),
  clickable: li.classList.contains('history-match-row-clickable'),
}))"""


def _check_rows(rows):
    assert len(rows) == len(_CASES), rows
    for i, r in enumerate(rows):
        _kda, _ts, want_k, want_t, armed = _CASES[i]
        assert r["kda"] == want_k, (i, r)
        assert r["time"] == want_t, (i, r)
        assert r["clickable"] is armed, (i, r)
        assert r["role"] == ("button" if armed else None), (i, r)
        assert r["tab"] == ("0" if armed else None), (i, r)


def _session_body():
    body = json.loads((MOCK / "session.json").read_text(encoding="utf-8"))
    body["matches"] = _rows()
    body["champions"] = [
        {"champion": 5, "games": 3, "kda": True},
        {"champion": ["Jinx"], "games": "2", "kda": {"a": 1}},
        {"champion": " Lux ", "games": 2.9, "kda": " 1/2/3 "},
        {"champion": "Ahri", "games": True, "kda": "9/9/9"},
        {"champion": "Garen", "games": 4, "kda": None},
    ]
    return body


_SESS_SEL = "#session-matches .history-match-row"


def test_session_rows_read_kda_and_time_as_text(mock_server, pw_browser):
    ctx, page, errors = _open(
        pw_browser, mock_server, "#session",
        {"session.json": _session_body()},
        f"document.querySelectorAll('{_SESS_SEL}').length === {len(_CASES)}")
    try:
        rows = page.evaluate(_ROW_JS, _SESS_SEL)
    finally:
        _close(ctx, page, errors)
    _check_rows(rows)


def test_session_replayed_champions_read_text_and_counted_games(
        mock_server, pw_browser):
    ctx, page, errors = _open(
        pw_browser, mock_server, "#session",
        {"session.json": _session_body()},
        f"document.querySelectorAll('{_SESS_SEL}').length === {len(_CASES)}")
    try:
        got = page.evaluate(
            "() => Array.from(document.querySelectorAll("
            "'#session-champs li')).map((li) => Array.from(li.children)"
            ".map((s) => s.textContent))")
    finally:
        _close(ctx, page, errors)
    # true | 0 is 1, so the Ahri row is not a repeat and stays out.
    assert got == [
        ["?", "3g", "-"],
        ["?", "2g", "-"],
        ["Lux", "2g", "1/2/3"],
        ["Garen", "4g", "-"],
    ], got


def _history_body():
    body = json.loads((MOCK / "history.json").read_text(encoding="utf-8"))
    s0 = body["scopes"]["14d"]["sessions"][0]
    s0["matches"] = _rows()
    s0["games"] = len(_CASES)
    return body


_HSESS = "#history-session-list .history-session-row"


def test_history_rows_read_kda_and_time_as_text(mock_server, pw_browser):
    ctx, page, errors = _open(
        pw_browser, mock_server, "#history",
        {"history.json": _history_body()},
        f"document.body.dataset.view === 'history' && "
        f"document.querySelectorAll('{_HSESS}').length === 5")
    try:
        page.click(f"{_HSESS}:nth-child(1)")
        page.wait_for_function(
            "document.querySelectorAll('#history-match-list "
            f".history-match-row').length === {len(_CASES)}", timeout=8_000)
        rows = page.evaluate(
            _ROW_JS, "#history-match-list .history-match-row")
    finally:
        _close(ctx, page, errors)
    _check_rows(rows)


_HOME_READY = (
    "document.body.dataset.view === 'home' && document.querySelectorAll("
    "'#home-recent-list .home-recent-card').length === 3")

_PICK_JS = r"""() => {
  const card = document.getElementById('home-coach-pick');
  const champ = document.getElementById('home-coach-pick-champ');
  const img = document.getElementById('home-coach-pick-img');
  return {
    hidden: card.hidden,
    champ: champ.textContent,
    dsChamp: champ.dataset.champion === undefined ? null
      : champ.dataset.champion,
    aria: champ.getAttribute('aria-label'),
    img: img.getAttribute('src') || '',
    alt: img.getAttribute('alt'),
    reason: document.getElementById('home-coach-pick-reason').textContent,
    good: document.getElementById('home-pick-good').textContent,
    cardKda: Array.from(document.querySelectorAll(
      '#home-recent-list .home-recent-kda')).map((k) => k.textContent),
  };
}"""


def _home(mock_server, pw_browser, pick, kdas=("12/3/8", "4/5/6", "7/1/2")):
    body = json.loads((MOCK / "home.json").read_text(encoding="utf-8"))
    body["recent"] = body["recent"][:3]
    for card, kda in zip(body["recent"], kdas):
        card["kda"] = kda
    body["tonight_pick"] = pick
    ctx, page, errors = _open(
        pw_browser, mock_server, "#home", {"home.json": body}, _HOME_READY)
    try:
        return page.evaluate(_PICK_JS)
    finally:
        _close(ctx, page, errors)


def test_home_recent_card_kda_reads_text(mock_server, pw_browser):
    got = _home(mock_server, pw_browser, None,
                kdas=(5, {"a": 1}, " 7/1/2 "))
    assert got["cardKda"] == ["-", "-", "7/1/2"], got


def test_home_pick_hides_for_a_junk_champion(mock_server, pw_browser):
    for champ in (["Jinx"], 5, True, {"a": 1}, "   "):
        pick = {"champion": champ, "reason": "9.2 KDA over 6 games",
                "modes": ["ARAM"], "grade": "S",
                "tips": {"good": "g", "bad": "b", "ugly": "u"}}
        got = _home(mock_server, pw_browser, pick)
        assert got["hidden"] is True, (champ, got)
        assert "Jinx" not in got["img"], (champ, got)


def test_home_pick_reads_reason_modes_and_grade_as_text(
        mock_server, pw_browser):
    pick = {"champion": " Lux ", "reason": " 9.2 KDA over 6 games ",
            "modes": ["SR", 5, {"a": 1}, " ARAM ", ""], "grade": "S+",
            "tips": {"good": "9.2 avg KDA", "bad": "b", "ugly": "u"}}
    got = _home(mock_server, pw_browser, pick)
    assert got["hidden"] is False, got
    assert got["champ"] == "Lux" and got["dsChamp"] == "Lux", got
    assert got["aria"] == "Lux, open in History", got
    assert got["img"].endswith("/img/champion/Lux.png"), got
    assert got["alt"] == "Lux", got
    assert got["reason"] == (
        f"9.2 KDA over 6 games {DOT} SR/ARAM {DOT} best S+"), got
    assert got["good"] == "9.2 avg KDA", got


def test_home_pick_junk_reason_modes_grade_never_paint_or_throw(
        mock_server, pw_browser):
    for modes, grade in (("SR", ["S"]), ({"a": 1}, 5), (5, True),
                         (None, "X"), (["  "], "  ")):
        pick = {"champion": "Ahri", "modes": modes, "grade": grade,
                "tips": {"good": "g", "bad": "b", "ugly": "u"}}
        got = _home(mock_server, pw_browser, pick)
        assert got["hidden"] is False, (modes, grade, got)
        assert got["reason"] == "-", (modes, grade, got)
        for junk in JUNK_TEXT:
            assert junk not in got["reason"], (modes, grade, got)
        # The render ran past the reason line: the tips painted.
        assert got["good"] == "g", (modes, grade, got)


def test_home_pick_tips_read_text(mock_server, pw_browser):
    for tip, want in ((5, "-"), (True, "-"), (["x"], "-"), ({"a": 1}, "-"),
                      (" - ", "-"), (" 2.0 deaths per game ",
                                     "2.0 deaths per game")):
        pick = {"champion": "Ahri", "reason": "r", "modes": [],
                "grade": None, "tips": {"good": tip, "bad": "", "ugly": ""}}
        got = _home(mock_server, pw_browser, pick)
        assert got["good"] == want, (tip, got)
        assert got["reason"] == "r", (tip, got)
