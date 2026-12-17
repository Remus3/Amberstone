"""
tests/snapshot_panels/test_match_row_mode_words_s144u896.py
S144-U-896 (s144 uiux): a History or Session match row names a folded game by
its own name - "ARAM MAYHEM", "URF" - never by the mode RC folded it into
(plain "ARAM", "BRAWL").

WHY. performance_tracker.py stores an ARAM Mayhem game (gameMode KIWI, queue
2400) under "ARAM" and a URF / ARURF / One for All / Nexus Blitz / Ultimate
Spellbook game under "BRAWL", and both match lists painted that stored mode
after the champion ("Senna - ARAM"). Measured 2026-12-16 on the local match
store (read-only): of the 242 non-TFT "ARAM" rows, 171 carry an
lcu_match_detail whose gameMode is KIWI, so the History list named 171 ARAM
Mayhem games "ARAM", while the Home Recent card beside it already names them
"ARAM Mayhem" (mode_subtype from the same blob). The History builder never
sent the gameMode, so the page had nothing to refine the word with.

Fix. dashboard/builders.py _load_match_rows sends "game_mode" (the stored
lcu_match_detail gameMode token, or None), and both match-row renderers in
web/js/main.js paint foldedModeWord(stored mode, game_mode) || stored mode
(web/js/lib/mode_words.js, the S144-U-895 map).

Bound. Display only: the row's data-mode and the mode filter keep the stored
mode, so filtering on "ARAM" still lists the Mayhem games. The stored mode
stays the authority: a gameMode never renames a mode RC did not fold ("SR" +
KIWI stays "SR"), and GAMEMODEX or a missing / junk gameMode keeps the stored
word. Values are synthetic (no real game id, match id, puuid or Riot ID).
"""
import copy
import json
import sqlite3
from pathlib import Path
from unittest import mock

from tests.snapshot_panels.conftest import _WS_STUB

ROOT = Path(__file__).resolve().parents[2]
_MOCK = ROOT / "web" / "data" / "ui_mock"
DOT = chr(0xB7)

# (stored mode, game_mode or the "absent" marker, the word the row paints)
_ABSENT = object()
CASES = [
    ("ARAM", "KIWI", "ARAM MAYHEM"),
    ("ARAM", "ARAM", "ARAM"),
    ("BRAWL", "URF", "URF"),
    ("BRAWL", "ONEFORALL", "ONE FOR ALL"),
    ("BRAWL", "NEXUSBLITZ", "NEXUS BLITZ"),
    ("BRAWL", "GAMEMODEX", "BRAWL"),
    ("SR", "KIWI", "SR"),
    ("SR", "CLASSIC", "SR"),
    ("ARENA", "CHERRY", "ARENA"),
    ("ARAM", None, "ARAM"),
    ("ARAM", _ABSENT, "ARAM"),
    ("ARAM", 7, "ARAM"),
]


# ---------------------------------------------------------------- builder

def _make_db(path, rows):
    conn = sqlite3.connect(str(path))
    conn.execute(
        "CREATE TABLE matches (id INTEGER PRIMARY KEY AUTOINCREMENT,"
        " timestamp TEXT, mode TEXT, champion TEXT, grade TEXT,"
        " game_time_s INTEGER, kills INTEGER, deaths INTEGER, assists INTEGER,"
        " kda_str TEXT, label TEXT, raw_data TEXT)")
    for ts, mode, raw in rows:
        conn.execute(
            "INSERT INTO matches (timestamp, mode, champion, grade, game_time_s,"
            " kills, deaths, assists, kda_str, label, raw_data)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (ts, mode, "Lux", "A", 1500, 5, 3, 7, "5/3/7", "", raw))
    conn.commit()
    conn.close()


def _blob(game_mode):
    return json.dumps({"lcu_match_detail": {"gameMode": game_mode, "queueId": 0}})


BLOBS = [
    ("2026-06-19 23:00:00", "ARAM", _blob("KIWI"), "KIWI"),
    ("2026-06-19 22:00:00", "BRAWL", _blob("URF"), "URF"),
    ("2026-06-19 21:00:00", "SR", _blob("CLASSIC"), "CLASSIC"),
    ("2026-06-19 20:00:00", "ARAM", _blob(" KIWI "), "KIWI"),
    ("2026-06-19 19:00:00", "ARAM", "", None),
    ("2026-06-19 18:00:00", "ARAM", "{", None),
    ("2026-06-19 16:00:00", "ARAM", json.dumps({"lcu_match_detail": [1]}), None),
    ("2026-06-19 15:00:00", "ARAM", json.dumps({"other": 1}), None),
    ("2026-06-19 14:00:00", "ARAM", _blob(7), None),
    ("2026-06-19 13:00:00", "ARAM", _blob(""), None),
    ("2026-06-19 12:00:00", "ARAM", _blob("<b>KIWI</b>"), None),
    ("2026-06-19 11:00:00", "ARAM", _blob("K" * 40), None),
    ("2026-06-19 10:00:00", "ARAM", _blob(None), None),
]


def _built_rows(tmp_path, fn):
    import dashboard.builders as builders
    from dashboard import _context

    (tmp_path / "data").mkdir()
    db = tmp_path / "data" / "match_history.db"
    _make_db(db, [(ts, mode, raw) for ts, mode, raw, _ in BLOBS])
    try:
        with mock.patch.object(builders, "_APP_DIR", tmp_path):
            return fn(builders)
    finally:
        cached = getattr(_context.DB_CONN_LOCAL, "conns", {}).pop(str(db), None)
        if cached is not None:
            cached.close()


def test_match_rows_carry_the_stored_game_mode_token(tmp_path):
    rows = _built_rows(tmp_path, lambda mod: mod._load_match_rows())
    got = {r["timestamp"]: r["game_mode"] for r in rows}
    assert got == {ts: want for ts, _m, _r, want in BLOBS}, got
    # The stored mode is untouched: the token rides beside it.
    assert {r["timestamp"]: r["mode"] for r in rows} == {
        ts: m for ts, m, _r, _w in BLOBS}


def test_game_mode_reader_refuses_a_blob_that_is_not_an_object():
    # A JSON array or scalar blob (no row in the store holds one today) reads
    # as no token instead of raising out of the History load.
    from dashboard.builders_home import _lcu_game_mode

    for raw in ("[1, 2]", "7", "null", '"KIWI"', None, b"x"):
        assert _lcu_game_mode(raw) is None, raw
    assert _lcu_game_mode(_blob("URF")) == "URF"


def test_history_sessions_carry_the_game_mode(tmp_path):
    out = _built_rows(tmp_path, lambda mod: mod._build_history("all"))
    rows = [m for s in out["sessions"] for m in s["matches"]]
    assert len(rows) == len(BLOBS)
    assert {r["timestamp"]: r["game_mode"] for r in rows} == {
        ts: want for ts, _m, _r, want in BLOBS}


def test_fixture_rows_carry_store_shaped_game_modes():
    hist = json.loads((_MOCK / "history.json").read_text(encoding="utf-8"))
    sess = json.loads((_MOCK / "session.json").read_text(encoding="utf-8"))
    rows = [m for sc in hist["scopes"].values() for s in sc["sessions"]
            for m in s["matches"]] + sess["matches"]
    allowed = {"SR": {"CLASSIC"}, "ARAM": {"ARAM", "KIWI"}, "ARENA": {"CHERRY"}}
    for r in rows:
        assert "game_mode" in r, r
        assert r["game_mode"] in allowed[r["mode"]], r
    # Both fixtures exercise the fold: an ARAM Mayhem row and a plain ARAM row.
    first = hist["scopes"]["14d"]["sessions"][_first_aram_session(hist)]
    for body_rows in (first["matches"], sess["matches"]):
        kinds = {r["game_mode"] for r in body_rows if r["mode"] == "ARAM"}
        assert kinds == {"ARAM", "KIWI"}, kinds


def _first_aram_session(body):
    sessions = body["scopes"]["14d"]["sessions"]
    return next(i for i, s in enumerate(sessions)
                if any(m["mode"] == "ARAM" for m in s["matches"]))


# ---------------------------------------------------------------- render

def _rows_for(cases, ts0=23):
    out = []
    for i, (mode, gm, _word) in enumerate(cases):
        r = {"timestamp": f"2026-05-22 {ts0 - i:02d}:00:00", "mode": mode,
             "champion": f"Champ {chr(65 + i)}",
             "grade": "A", "kda": "5/3/7", "duration_s": 1500, "kills": 5,
             "deaths": 3, "assists": 7, "label": "", "win": True,
             "result": "win"}
        if gm is not _ABSENT:
            r["game_mode"] = gm
        out.append(r)
    return out


_READ_ROWS = r"""(sel) => [...document.querySelectorAll(sel)].map((li) => ({
  name: (li.querySelector('.hmr-name') || {}).textContent || '',
  mode: li.dataset.mode || '',
  ts: li.dataset.matchTs || '',
  ow: li.scrollWidth - li.clientWidth,
}))"""


def _page(pw_browser, mock_server, route, body, url):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    text = json.dumps(body)
    page.route(route, lambda r: r.fulfill(status=200, content_type="application/json",
                                          body=text))
    page.goto(mock_server.url + url, wait_until="domcontentloaded", timeout=15_000)
    return ctx, page, errors


def _history_body(matches):
    body = json.loads((_MOCK / "history.json").read_text(encoding="utf-8"))
    if matches is not None:
        sess = body["scopes"]["14d"]["sessions"][0]
        sess["matches"] = copy.deepcopy(matches)
    return body


def _open_history(pw_browser, mock_server, body, idx=0):
    ctx, page, errors = _page(pw_browser, mock_server, "**/data/ui_mock/history.json",
                              body, "/?ui_mock=1#history")
    page.wait_for_function(
        "() => document.body.dataset.view === 'history' && "
        "document.querySelectorAll('#history-session-list .history-session-row').length > 0",
        timeout=12_000)
    page.click(f"#history-session-list .history-session-row[data-session-idx='{idx}']")
    page.wait_for_function(
        "() => document.querySelectorAll('#history-match-list .history-match-row').length > 0",
        timeout=10_000)
    return ctx, page, errors


def test_history_rows_name_the_folded_game(mock_server, pw_browser):
    rows = _rows_for(CASES)
    ctx, page, errors = _open_history(pw_browser, mock_server, _history_body(rows))
    try:
        got = page.evaluate(_READ_ROWS, "#history-match-list .history-match-row")
        # The mode filter keys on the stored mode: "ARAM" lists the Mayhem
        # rows too, still named by their own game.
        page.select_option("#history-filter-mode", "ARAM")
        page.wait_for_function(
            "() => (document.getElementById('history-detail-head') || {})"
            ".textContent.startsWith('FILTERED')", timeout=5_000)
        filt = page.evaluate(_READ_ROWS, "#history-match-list .history-match-row")
        opts = page.eval_on_selector_all("#history-filter-mode option",
                                         "os => os.map((o) => o.value)")
    finally:
        page.close()
        ctx.close()
    assert not errors, errors
    want = [(r["champion"], m, w) for r, (m, _g, w) in zip(rows, CASES)]
    assert [(g["name"], g["mode"]) for g in got] == [
        (f"{c} {DOT} {w}", m) for c, m, w in want], got
    assert all(g["ow"] <= 0 for g in got), got
    aram = [(c, w) for c, m, w in want if m == "ARAM"]
    assert [g["name"] for g in filt if g["name"].startswith("Champ ")] == [
        f"{c} {DOT} {w}" for c, w in aram], filt
    assert all(g["mode"] == "ARAM" for g in filt), filt
    assert "ARAM MAYHEM" not in opts and "URF" not in opts, opts


def test_history_fixture_names_its_mayhem_games(mock_server, pw_browser):
    body = _history_body(None)
    idx = _first_aram_session(body)
    first = body["scopes"]["14d"]["sessions"][idx]["matches"]
    want = [f"{r['champion']} {DOT} "
            + ("ARAM MAYHEM" if (r["mode"], r["game_mode"]) == ("ARAM", "KIWI")
               else r["mode"]) for r in first]
    ctx, page, errors = _open_history(pw_browser, mock_server, body, idx)
    try:
        got = page.evaluate(_READ_ROWS, "#history-match-list .history-match-row")
    finally:
        page.close()
        ctx.close()
    assert not errors, errors
    assert [g["name"] for g in got] == want, got
    assert any(n.endswith(f"{DOT} ARAM MAYHEM") for n in want), want
    assert any(n.endswith(f"{DOT} ARAM") for n in want), want


def _open_session(pw_browser, mock_server, body):
    ctx, page, errors = _page(pw_browser, mock_server, "**/data/ui_mock/session.json",
                              body, "/?ui_mock=1#session")
    page.wait_for_function(
        "() => document.body.dataset.view === 'session' && "
        "document.querySelectorAll('#session-matches .history-match-row').length > 0",
        timeout=12_000)
    return ctx, page, errors


def test_session_rows_name_the_folded_game(mock_server, pw_browser):
    body = json.loads((_MOCK / "session.json").read_text(encoding="utf-8"))
    rows = _rows_for(CASES)
    body["matches"] = rows
    ctx, page, errors = _open_session(pw_browser, mock_server, body)
    try:
        got = page.evaluate(_READ_ROWS, "#session-matches .history-match-row")
    finally:
        page.close()
        ctx.close()
    assert not errors, errors
    assert [g["name"] for g in got] == [
        f"{r['champion']} {DOT} {w}" for r, (_m, _g, w) in zip(rows, CASES)], got
    assert all(g["ow"] <= 0 for g in got), got


def test_session_fixture_names_its_mayhem_games(mock_server, pw_browser):
    body = json.loads((_MOCK / "session.json").read_text(encoding="utf-8"))
    want = [f"{r['champion']} {DOT} "
            + ("ARAM MAYHEM" if (r["mode"], r["game_mode"]) == ("ARAM", "KIWI")
               else r["mode"]) for r in body["matches"]]
    ctx, page, errors = _open_session(pw_browser, mock_server, body)
    try:
        got = page.evaluate(_READ_ROWS, "#session-matches .history-match-row")
    finally:
        page.close()
        ctx.close()
    assert not errors, errors
    assert [g["name"] for g in got] == want, got
    assert any(n.endswith(f"{DOT} ARAM MAYHEM") for n in want), want
