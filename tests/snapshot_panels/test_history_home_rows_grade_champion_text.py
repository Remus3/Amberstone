"""
tests/snapshot_panels/test_history_home_rows_grade_champion_text.py
S144-U-461 (s144 uiux): the Session / History match rows, the History
filters, the Home RECENT cards, the Home THIS WEEK bars and the Home hero
motif read the stored grade, champion name and game mode only when each is
honest text.

THE DEFECT. web/js/main.js read each value raw:
  - Session rows (`_sessionFetchAndRender`), History rows
    (`_historyMatchRowEl`) and the History grade filter took
    `String(m.grade || "-")[0]`, so a grade of 5 painted "5", true painted
    "t", an object painted "[" and a list ["S"] painted and filtered as an
    S grade; a lower-case "a" missed the "A" filter;
  - the Home RECENT card and THIS WEEK bar took
    `String(g || "-").toUpperCase()[0]` (same junk, upper-cased);
  - every row painted `m.champion` / `m.mode` as given, so 5, true or an
    object read "5", "true" or "[object Object]", the History champion and
    mode filters listed them as options, and a list ["Jinx"] resolved to
    the Jinx portrait on a Home card and on the Home hero.

THE RULING. match_history.db stores champion, mode and grade as TEXT and
the grader buckets a grade to S / A / B / C / D / F (core/post_game_rubric.py
`_grade_bucket`, "S+" reads S). One reader `_textOf` (a trimmed string, else
"") and one grade key `_gradeKey` (the upper-cased first letter of honest
text when it is one of S A B C D F, else "-") feed every one of those reads.
A junk champion or mode reads "?" in a Session / History row (what the
builder sends for a missing one), "?" as a Home card or week-bar champion,
and is left out of a Home card's meta line and the History filter options.

WHAT IS MEASURED (headless Chromium, rendered DOM, never a grep): the grade
text and class key, the row name, the filter dataset, the filter options,
the S-filter subset, the Home card / week-bar text and portrait source and
the hero motif, plus zero page errors. Junk rows are synthetic; no game
data.
"""
import json
from pathlib import Path

from tests.snapshot_panels.conftest import _WS_STUB

ROOT = Path(__file__).resolve().parent.parent.parent
MOCK = ROOT / "web" / "data" / "ui_mock"
DOT = chr(0xB7)  # the row name separator, U+00B7
JUNK_TEXT = ("5", "true", "[object Object]", "t", "[")

# (champion, mode, grade) -> (want name, want grade key)
_CASES = [
    (5, 5, 5, "?", "-"),
    (True, True, True, "?", "-"),
    ({"a": 1}, {"a": 1}, {"a": 1}, "?", "-"),
    (["Jinx"], ["SR"], ["S"], "?", "-"),
    ("   ", "  ", "  ", "?", "-"),
    (None, None, None, "?", "-"),
    (" Jinx ", "SR", " a ", "Jinx", "A"),
    ("Ahri", "ARAM", "B+", "Ahri", "B"),
    ("Lux", "SR", "X", "Lux", "-"),
    ("Garen", "SR", "-", "Garen", "-"),
]


def _rows():
    out = []
    for i, (c, m, g, _n, _k) in enumerate(_CASES):
        out.append({
            "champion": c, "mode": m, "grade": g, "kda": "1/2/3",
            "timestamp": f"2025-01-1{i} 0{i}:00:00",
            "duration_s": 1500, "win": True,
        })
    return out


def _want_name(i):
    c, m, _g, n, _k = _CASES[i]
    mode = m.strip() if isinstance(m, str) and m.strip() else "?"
    return f"{n} {DOT} {mode}"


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


_ROW_JS = r"""(sel) => Array.from(document.querySelectorAll(sel)).map((li) => {
  const g = li.querySelector('.home-recent-grade');
  return {
    grade: g ? g.textContent : null,
    cls: g ? Array.from(g.classList) : [],
    name: (li.querySelector('.hmr-name') || {}).textContent || '',
    time: (li.querySelector('.hmr-time') || {}).textContent || '',
    dsGrade: li.dataset.grade === undefined ? null : li.dataset.grade,
    dsChamp: li.dataset.champion === undefined ? null : li.dataset.champion,
    dsMode: li.dataset.mode === undefined ? null : li.dataset.mode,
  };
})"""


def _check_rows(rows, with_dataset):
    assert len(rows) == len(_CASES), rows
    for i, r in enumerate(rows):
        _c, _m, _g, _n, key = _CASES[i]
        assert r["grade"] == key, (i, r)
        assert r["cls"] == ["home-recent-grade", key], (i, r)
        assert r["name"] == _want_name(i), (i, r)
        if with_dataset:
            assert r["dsGrade"] == key, (i, r)
            want_c = _n if _n != "?" else ""
            assert r["dsChamp"] == want_c, (i, r)
            assert r["dsMode"] not in JUNK_TEXT, (i, r)


def test_session_rows_read_grade_champion_mode_as_text(
        mock_server, pw_browser):
    body = json.loads((MOCK / "session.json").read_text(encoding="utf-8"))
    body["matches"] = _rows()
    sel = "#session-matches .history-match-row"
    ctx, page, errors = _open(
        pw_browser, mock_server, "#session", {"session.json": body},
        f"document.querySelectorAll('{sel}').length === {len(_CASES)}")
    try:
        rows = page.evaluate(_ROW_JS, sel)
    finally:
        _close(ctx, page, errors)
    _check_rows(rows, with_dataset=False)


def _history_body():
    body = json.loads((MOCK / "history.json").read_text(encoding="utf-8"))
    s0 = body["scopes"]["14d"]["sessions"][0]
    s0["matches"] = _rows()
    s0["games"] = len(_CASES)
    return body


_SESS = "#history-session-list .history-session-row"


def _open_history(pw_browser, mock_server):
    ctx, page, errors = _open(
        pw_browser, mock_server, "#history",
        {"history.json": _history_body()},
        f"document.body.dataset.view === 'history' && "
        f"document.querySelectorAll('{_SESS}').length === 5")
    page.click(f"{_SESS}:nth-child(1)")
    page.wait_for_function(
        "document.querySelectorAll('#history-match-list "
        f".history-match-row').length === {len(_CASES)}", timeout=8_000)
    return ctx, page, errors


def test_history_rows_read_grade_champion_mode_as_text(
        mock_server, pw_browser):
    ctx, page, errors = _open_history(pw_browser, mock_server)
    try:
        rows = page.evaluate(
            _ROW_JS, "#history-match-list .history-match-row")
        opts = page.evaluate(
            "() => ['history-filter-champion', 'history-filter-mode']"
            ".map((id) => Array.from(document.getElementById(id).options)"
            ".map((o) => [o.value, o.textContent]))")
    finally:
        _close(ctx, page, errors)
    _check_rows(rows, with_dataset=True)
    for sel_opts in opts:
        for value, text in sel_opts:
            assert value not in JUNK_TEXT and text not in JUNK_TEXT, opts
            assert value == value.strip(), opts
    champs = [v for v, _t in opts[0]]
    assert "Jinx" in champs and "Ahri" in champs, champs


def test_history_grade_filter_matches_only_honest_grades(
        mock_server, pw_browser):
    ctx, page, errors = _open_history(pw_browser, mock_server)
    try:
        page.click("#history-filter-grade-A")
        page.wait_for_function(
            "(document.getElementById('history-detail-head') || {})"
            ".textContent.startsWith('FILTERED')", timeout=8_000)
        a_rows = page.evaluate(
            _ROW_JS, "#history-match-list .history-match-row")
        page.click("#history-filter-grade-A")
        page.click("#history-filter-grade-S")
        page.wait_for_timeout(150)
        s_rows = page.evaluate(
            _ROW_JS, "#history-match-list .history-match-row")
    finally:
        _close(ctx, page, errors)
    a_names = [r["name"] for r in a_rows]
    assert f"Jinx {DOT} SR" in a_names, a_rows
    # The " a " row (case 6) is an honest A grade and passes the A filter.
    assert "2025-01-16 06:00:00" in [r["time"] for r in a_rows], a_rows
    assert all(r["grade"] == "A" for r in a_rows), a_rows
    # The list grade ["S"] is not an S grade: no "? . ?" row passes S.
    assert all(r["grade"] == "S" for r in s_rows), s_rows
    assert not any(r["name"].startswith("?") for r in s_rows), s_rows
    assert "2025-01-13 03:00:00" not in [r["time"] for r in s_rows], s_rows


_HOME_JS = r"""() => ({
  cards: Array.from(document.querySelectorAll(
      '#home-recent-list .home-recent-card')).map((c) => ({
    champ: c.querySelector('.home-recent-champ').textContent,
    meta: c.querySelector('.home-recent-meta').textContent,
    title: c.title,
    img: c.querySelector('.home-recent-img').getAttribute('src'),
    grade: c.querySelector('.home-recent-grade-badge').textContent,
    cls: Array.from(c.querySelector('.home-recent-grade-badge').classList),
  })),
  week: Array.from(document.querySelectorAll('.home-week-bar-row'))
    .map((r) => ({
      name: r.querySelector('.home-week-bar-name').textContent,
      grade: r.querySelector('.home-recent-grade-badge').textContent,
      tint: Array.from(r.classList).filter((k) => k.startsWith('grade-tint-')),
    })),
  motif: (document.getElementById('home-hero-bg') || {style: {}})
    .style.backgroundImage || '',
})"""


def test_home_recent_week_and_motif_read_text(mock_server, pw_browser):
    body = json.loads((MOCK / "home.json").read_text(encoding="utf-8"))
    rec = []
    for c, m, g in ((["Jinx"], {"a": 1}, 5), (5, True, True),
                    (" Ahri ", "ARAM", " b ")):
        rec.append({"champion": c, "mode": m, "grade": g, "kda": "1/2/3",
                    "timestamp": "2026-05-22 22:14:00", "duration_s": 1500,
                    "cs": 0, "cs_per_min": 0.0, "win": True, "items": []})
    body["recent"] = rec
    wk0 = dict(body["this_week"][0])
    week = []
    for c, g in ((["Jinx"], ["S"]), ({"a": 1}, 5), (" Lux ", " c ")):
        row = dict(wk0)
        row["champion"] = c
        row["best_grade"] = g
        week.append(row)
    body["this_week"] = week
    ctx, page, errors = _open(
        pw_browser, mock_server, "#home", {"home.json": body},
        "document.body.dataset.view === 'home' && document.querySelectorAll("
        "'#home-recent-list .home-recent-card').length === 3 && "
        "document.querySelectorAll('.home-week-bar-row').length === 3")
    try:
        got = page.evaluate(_HOME_JS)
    finally:
        _close(ctx, page, errors)
    cards = got["cards"]
    assert [c["champ"] for c in cards] == ["?", "?", "Ahri"], cards
    assert [c["grade"] for c in cards] == ["-", "-", "B"], cards
    assert [c["cls"][-1] for c in cards] == ["-", "-", "B"], cards
    for c in cards:
        for junk in ("[object Object]", "true", "Jinx"):
            assert junk not in c["meta"] and junk not in c["title"], c
            assert junk not in c["img"], c
    assert cards[2]["meta"].startswith("ARAM"), cards
    assert "Ahri" in cards[2]["img"], cards
    week = got["week"]
    assert [w["name"] for w in week] == ["?", "?", "Lux"], week
    assert [w["grade"] for w in week] == ["-", "-", "C"], week
    assert [w["tint"] for w in week] == [
        ["grade-tint--"], ["grade-tint--"], ["grade-tint-C"]], week
    # The week's first champion and the first card's are both junk: the
    # hero motif names no portrait rather than Jinx or "[object Object]".
    assert "Jinx" not in got["motif"], got["motif"]
    assert "object" not in got["motif"], got["motif"]
