"""S144-U-1028: a count of one never reads as a plural.

tests/snapshot_panels/test_a_count_of_one_reads_singular_s144u1028.py

A dozen surfaces already wrote "1 game"; these wrote the plural whatever the
number was: the Lobby games cell ("1 Games") and both copy lines, the History
filter heading ("FILTERED - 1 matches" beside its own "1 match" readout) and
its hint, the Post Game Review meta line ("baseline - 1 prior games"), and the
review's carry line ("12 kills, 1 deaths"). Also here: 999,500 mastery points
rounded to "1000 K points" instead of "1 M points".

The branch review, win probability and phase counts are pinned in their own
node test files. Every name below is from the ui_mock fixtures (synthetic).
"""

from __future__ import annotations

import copy
import json
import re

import pytest

from dashboard.builders_last_match import _compute_quick_review
from tests.snapshot_panels.conftest import _WS_STUB, WEB_DIR
from tests.snapshot_panels.test_last_match_meta_ago_bounds import _render_live
from tests.snapshot_panels.test_lobby_copy_buttons_tell_the_truth_s144u955 import _CLIP_STUB
from tools.web_ascii_sweep import lang_for_path, live_text, read_source

_MOCK = WEB_DIR / "data" / "ui_mock"
_MAINS = "#lv-mainchamps-list"


def _fixture(name):
    return json.loads((_MOCK / name).read_text(encoding="utf-8"))


def _open(pw_browser, mock_server, name, body, view):
    """Open `view` under ?ui_mock=1 with the fixture file `name` answering `body`."""
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
    ctx.set_default_timeout(10_000)
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    page.add_init_script(_CLIP_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.route(
        f"**/data/ui_mock/{name}",
        lambda route: route.fulfill(
            status=200, content_type="application/json", body=json.dumps(body)
        ),
    )
    page.goto(f"{mock_server.url}/?ui_mock=1#{view}", wait_until="domcontentloaded")
    return ctx, page, errors


@pytest.mark.parametrize(("games", "word"), [(1, "1 Game"), (2, "2 Games"), (21, "21 Games")])
@pytest.mark.parametrize("by_mode", [False, True])
def test_the_lobby_games_cell_and_its_copy_line(games, word, by_mode, mock_server, pw_browser):
    body = _fixture("lobby.json")
    top = body["main_champs"][0]
    top["overall"].update(games=games, wins=1)
    top["overall"].pop("modes", None)
    if by_mode:
        top["overall"]["modes"] = {"aram": {"games": games, "wins": 1}}
    ctx, page, errors = _open(pw_browser, mock_server, "lobby.json", body, "lobby")
    try:
        page.click("#lv-mc-tab-you")
        page.wait_for_selector(f"{_MAINS}[data-tab='you'] .lv-mc-row .lv-mc-games")
        cell = page.text_content(f"{_MAINS} .lv-mc-row .lv-mc-games")
        page.click(f"{_MAINS} .lv-mc-row .lv-mc-copy")
        page.wait_for_function("window.__clip.length === 1")
        line = page.evaluate("window.__clip[0]")
    finally:
        ctx.close()
    assert cell == word
    assert f" - {word} All-Time - " in line, line
    assert not errors, errors[:3]


@pytest.mark.parametrize(
    ("points", "words"),
    [
        (0, "0 points"),
        (1, "1 point"),
        (2, "2 points"),
        (999, "999 points"),
        (1_000, "1 K points"),
        (999_499, "999 K points"),
        (999_500, "1 M points"),
        (1_000_000, "1 M points"),
        (1_250_000, "1.3 M points"),
    ],
)
def test_the_party_mastery_points(points, words, mock_server, pw_browser):
    body = _fixture("lobby.json")
    card = body["party_mains"][0]
    card["mastery_points"] = points
    ctx, page, errors = _open(pw_browser, mock_server, "lobby.json", body, "lobby")
    row = f"{_MAINS} .lv-mc-row[data-member-idx='0']"
    try:
        page.wait_for_function(
            "([s, who]) => (document.querySelector(s + ' .lv-mc-summoner-name') || {}).textContent === who",
            arg=[row, card["player"]],
        )
        shown = page.text_content(f"{row} .lv-mc-mastery-points")
        page.click(f"{row} .lv-mc-copy")
        page.wait_for_function("window.__clip.length === 1")
        line = page.evaluate("window.__clip[0]")
    finally:
        ctx.close()
    assert shown == words
    assert line.endswith(f" : {words}"), line
    assert not errors, errors[:3]


@pytest.mark.parametrize(("champ", "n", "word"), [("Caitlyn", 1, "1 match"), ("Jinx", 3, "3 matches")])
def test_the_history_filter_heading(champ, n, word, mock_server, pw_browser):
    ctx, page, errors = _open(pw_browser, mock_server, "history.json", _fixture("history.json"), "history")
    try:
        page.wait_for_selector(f"#history-filter-champion option[value='{champ}']", state="attached")
        page.select_option("#history-filter-champion", champ)
        page.wait_for_function(
            "(n) => document.querySelectorAll('#history-match-list .history-match-row').length === n", arg=n
        )
        head = page.text_content("#history-detail-head")
        count = page.text_content("#history-filter-count")
    finally:
        ctx.close()
    assert head == f"FILTERED \u00b7 {word}"
    assert count == word
    assert not errors, errors[:3]


@pytest.mark.parametrize(
    ("n", "hint"),
    [
        (1, "Filter the 1 match above, or click a session for its detail."),
        (2, "Filter across all 2 matches above, or click a session for its detail."),
    ],
)
def test_the_history_hint(n, hint, mock_server, pw_browser):
    body = _fixture("history.json")
    for scope in body["scopes"].values():
        session = copy.deepcopy(scope["sessions"][0])
        session["matches"] = session["matches"][:n]
        session["games"] = len(session["matches"])
        assert session["games"] == n, "premise: the first session holds enough matches"
        scope["sessions"] = [session]
    ctx, page, errors = _open(pw_browser, mock_server, "history.json", body, "history")
    try:
        page.wait_for_selector("#history-filter-champion option:nth-child(2)", state="attached")
        # The hint stands only while nothing is picked: filter, then clear.
        page.click("#history-filter-result .history-filter-rbtn[data-result='win']")
        page.wait_for_function("document.getElementById('history-detail-head').textContent.startsWith('FILTERED')")
        page.click("#history-filter-result .history-filter-rbtn[data-result='']")
        page.wait_for_function("document.getElementById('history-detail-head').textContent === 'SELECT A SESSION'")
        shown = page.text_content("#history-match-list")
    finally:
        ctx.close()
    assert shown == hint
    assert not errors, errors[:3]


@pytest.mark.parametrize(("n", "word"), [(1, "1 prior game"), (2, "2 prior games")])
def test_the_review_baseline(n, word, mock_server, pw_browser):
    body = _fixture("last_match_sr.json")
    body["history_count"] = n
    assert _render_live(mock_server, pw_browser, body)["meta"].endswith(f"baseline - {word}")


@pytest.mark.parametrize(("deaths", "word"), [(0, "0 deaths"), (1, "1 death"), (2, "2 deaths")])
def test_the_review_carry_line(deaths, word):
    row = {"mode": "SR", "kills": 12, "deaths": deaths, "assists": 3, "cs_per_min": 6.0}
    texts = [r["text"] for r in _compute_quick_review(row, [])["right"]]
    assert f"Carry-tier kill output (12 kills, {word})" in texts


# A value in a template or a "+" join, then a fixed plural noun.
_PLURAL = re.compile(
    r"(?:\$\{[^{}]*\} |\+ ?[\"'`] )"
    r"(?:Games|games|matches|prior games|builds|items|events|enemies|points|units|comps|deaths|sessions|rows)\b(?!=)"
)
# What the scan still finds, by file: none of these can print "1 <plural>".
_NEVER_ONE = {
    "js/lib/health_dot_text.js": 1,  # the engine's item catalog size
    "js/main.js": 1,  # the session trend read needs several graded games
    "js/panels/duration_winrate.js": 1,  # "<MODE> games", no number
    "js/panels/op_score.js": 2,  # "<MODE> games", and the route's own floor
    "js/panels/ops_panels.js": 1,  # "N of M rows"
    "js/panels/perf_curve.js": 1,  # "<MODE> games", no number
    "js/panels/player_gpi.js": 1,  # the route answers no axes under 10 games
}


def _fixed_plurals(code):
    """Lines that join a value to a fixed plural and choose no noun near it."""
    lines = code.split("\n")
    hits = []
    for i, line in enumerate(lines):
        near = " ".join(lines[max(0, i - 2) : i + 1])
        if _PLURAL.search(line) and not re.search(r"={2,3} ?[\"']?1[\"']? ?\?|>= ?3\b", near):
            hits.append(line.strip())
    return hits


def test_no_dashboard_script_joins_a_count_to_a_fixed_plural():
    found, seen = {}, 0
    for path in sorted((WEB_DIR / "js").rglob("*.js")):
        seen += 1
        hits = _fixed_plurals(live_text(read_source(path), lang_for_path(path)))
        if hits:
            found[path.relative_to(WEB_DIR).as_posix()] = hits
    assert seen > 50, seen
    assert {k: len(v) for k, v in found.items()} == _NEVER_ONE, found


@pytest.mark.parametrize(
    "line", ["x = `${n} games`;", "x = n + ' Games</span>';", 'x = n + " points";', "`${a.length} matches`"]
)
def test_the_scan_sees_a_fixed_plural(line):
    assert _fixed_plurals(line)
