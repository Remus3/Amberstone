"""
tests/snapshot_panels/test_ds_matchup_grid_shown_count_s144u686.py
S144-U-686 (s144 uiux): the Active Match DS matchup card's enemy grid says
how many of the game's enemies it shows when the roster runs past its
five rows.

WHY. web/js/panels/ds_matchup.js _enemyRows caps the grid at five rows (a
full champ-select roster), and the Active Match feeds the card every enemy
in the Live Client roster (active_match.js _amDsSyntheticCs). An Arena game
carries more: the arena ui_mock fixture lists 10 opponents and the
served-shape arena_live fixture 12, so the grid showed the first five in
roster order under "Enemy team" and said nothing of the other five / seven
(it can also cut a duo in half). Observed s144 uiux cycle 637 on the
headless arena_live render; MEASURED red on the prior tree with this file
(the title read "Enemy team" in both Arena fixtures).

Ruling (docs/qa/UI_UX_PROGRAM_QA_2026-07-22.md, S144-U-686): the five-row
cap stays (it holds the card's height in the overflow-hidden BUILD pane and
the DS fan-out at five pairings); the grid's title, and the list's name,
reads "Enemy team - 5 of 12 shown" when committed enemies were left out. A
roster that fits (SR, ARAM, Brawl, every champ select) reads as before.

Drive path: /?ui_mock=1&mode=<arena|arena_live|sr>#active-match, the shipped
ui_mock fixtures (synthetic values, no game, match or player id), every
/api/ds-matchup pairing answered by a small synthetic payload so nothing
leaves the box. Text-first: DOM text, attributes and boxes; no pixels.
"""
import json
from urllib.parse import parse_qs, urlparse

import pytest

from tests.snapshot_panels.conftest import _WS_STUB


def _route(route):
    q = parse_qs(urlparse(route.request.url).query)
    body = {"ok": True, "champ_a": q.get("champ_a", [""])[0],
            "champ_b": q.get("champ_b", [""])[0], "verdict": "even",
            "swing_pct": 50, "favored": "even", "pct_a_removed": 0.4,
            "pct_b_removed": 0.4, "a_can_full_combo": False,
            "b_can_full_combo": False, "notes": []}
    route.fulfill(status=200, content_type="application/json",
                  body=json.dumps(body))


_READ = """() => {
  const host = document.getElementById('csv-sugg-ds-matchup');
  const t = host.querySelector('.dsm-grid-title');
  const list = host.querySelector('.dsm-grid-list');
  const hr = host.getBoundingClientRect();
  const tr = t.getBoundingClientRect();
  return {
    title: t.textContent,
    titleHidden: t.getAttribute('aria-hidden'),
    label: list.getAttribute('aria-label'),
    rows: host.querySelectorAll('.dsm-grid-cell').length,
    titleInside: tr.left >= hr.left - 0.5 && tr.right <= hr.right + 0.5,
    titleScroll: t.scrollWidth <= t.clientWidth + 1,
  };
}"""


def _grid(mock_server, pw_browser, mock_mode, width=1920):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": width, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.route("**/api/ds-matchup*", _route)
    page.route("**/api/minimap-crop*",
               lambda r: r.fulfill(status=404, body=""))
    try:
        page.goto(mock_server.url
                  + f"/?ui_mock=1&mode={mock_mode}#active-match",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_function(
            "() => document.querySelectorAll("
            "'#csv-sugg-ds-matchup .dsm-grid-cell:not(.is-empty)').length"
            " === 5", timeout=15_000)
        page.evaluate("() => new Promise((r) => requestAnimationFrame("
                      "() => requestAnimationFrame(() => r())))")
        got = page.evaluate(_READ)
    finally:
        ctx.close()
    assert not errors, errors[:3]
    return got


@pytest.mark.parametrize(("mock_mode", "want"), [
    ("arena_live", "Enemy team - 5 of 12 shown"),
    ("arena", "Enemy team - 5 of 10 shown"),
    # Control: a five-enemy SR roster fits, so the title is unchanged.
    ("sr", "Enemy team - lane opponent marked"),
])
def test_the_grid_names_how_many_enemies_it_shows(mock_server, pw_browser,
                                                  mock_mode, want):
    got = _grid(mock_server, pw_browser, mock_mode)
    assert got["rows"] == 5, got
    assert got["title"] == want, got
    # Read once: the list is named by the painted title, which is hidden.
    assert got["label"] == want, got
    assert got["titleHidden"] == "true", got


@pytest.mark.parametrize("width", [1920, 1280, 800])
def test_the_longer_title_stays_inside_the_card(mock_server, pw_browser,
                                                width):
    got = _grid(mock_server, pw_browser, "arena_live", width)
    assert got["title"] == "Enemy team - 5 of 12 shown", got
    assert got["titleInside"], got
    assert got["titleScroll"], got
