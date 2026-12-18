"""S144-U-1013: words that only show in one state reach WCAG AA.

tests/snapshot_panels/test_state_word_contrast_s144u1013.py

A contrast sweep of the pages at rest never draws these, so each one here is
driven into its real state by the page's own code:
  - Lobby with no lobby: "awaiting LCU lobby data feed" (header.css
    .view-section-sub.is-error);
  - Lobby party row: the kick glyph under the pointer (header.css);
  - User Builds: Delete on the row whose editor is open, over the row's gold
    wash (header.css .ub-build-row.editing);
  - Home: every grade letter on a RECENT card and a THIS WEEK row, and the "-"
    of a suppressed Tonight's Pick tip (home.css);
  - Arena champ select: PRISMATIC while that round is being picked, over the
    slot's --warn tint (champ_select_view.css).

Before the fix these read under 4.5:1 in at least one theme; the numbers are in
docs/qa/UI_UX_PROGRAM_QA_2026-07-22.md under S144-U-1013.

Colours are resolved by the browser and folded over every translucent ancestor
fill, opacity included. The fixture values are the tracked ui_mock ones; only
the grades, the tips and the augment round are changed.
"""

from __future__ import annotations

import copy
import json

import pytest

from tests.snapshot_panels.conftest import _WS_STUB, WEB_DIR
from tests.snapshot_panels.test_champ_select_arena_augment_options import _GOLD, _fixture
from tests.snapshot_panels.test_ds_cards_muted_text_contrast import _HELPERS
from tests.snapshot_panels.test_ds_matchup_text_contrast import _ratio
from tests.snapshot_panels.test_user_builds_role_words_s144u826 import _CHAMPIONS

_THEMES = ("hextech", "terminal", "ember", "bloodmoon", "moonlit", "arcane")
_AA = 4.5
# Home draws three rows per list, so the six letters take two loads.
_GRADES = (("S", "A", "B"), ("C", "D", "F"))
_HOME = "**/data/ui_mock/home.json"
_SHEET = "*, *::before, *::after { transition: none !important; animation: none !important; }"

_READ = (
    """(sel) => {
"""
    + _HELPERS
    + """
  return [...document.querySelectorAll(sel)].filter((e) => e.checkVisibility()).map((e) => {
    const bg = surface(e);
    let alpha = 1;
    for (let n = e; n; n = n.parentElement) alpha *= parseFloat(getComputedStyle(n).opacity);
    const ink = rgba(getComputedStyle(e).color);
    return { text: e.textContent.trim(), bg, ink: ink.slice(0, 3),
             fg: bg && over([ink[0], ink[1], ink[2], ink[3] * alpha], bg) };
  });
}"""
)


def _home_fixture(grades) -> dict:
    """Return the Home mock with one row per given grade letter and no tip text."""
    data = json.loads((WEB_DIR / "data" / "ui_mock" / "home.json").read_text(encoding="utf-8"))
    for key, field in (("recent", "grade"), ("this_week", "best_grade")):
        rows = data[key]
        data[key] = []
        for i, grade in enumerate(grades):
            row = copy.deepcopy(rows[i % len(rows)])
            row[field] = grade
            data[key].append(row)
    data["tonight_pick"]["tips"] = {"good": "", "bad": "", "ugly": ""}
    return data


def _answer(body):
    """Return a route handler that serves one JSON body."""
    text = json.dumps(body)
    return lambda route: route.fulfill(status=200, content_type="application/json", body=text)


def _lobby_feed(page):
    page.wait_for_selector("#lv-window.is-error", state="visible")
    return {"lobby feed": page.evaluate(_READ, "#lv-window")}


def _lobby_kick(page):
    kick = page.locator('.lv-member-action[data-action="kick"]').first
    kick.wait_for(state="visible")
    kick.hover()
    return {"kick hover": page.evaluate(_READ, '.lv-member-action[data-action="kick"]:hover')}


def _user_builds(page):
    # A picked champion is the editor's precondition (_userBuildsOpenForm).
    page.wait_for_selector(".ub-build-row")
    page.fill("#ub-champion-input", "Tristana")
    page.dispatch_event("#ub-champion-input", "change")
    page.wait_for_function("document.querySelector('#ub-list-label')?.textContent === 'TRISTANA'")
    page.wait_for_selector(".ub-build-row")
    page.locator(".ub-build-row").first.get_by_role("button", name="Edit").click()
    page.wait_for_selector(".ub-build-row.editing")
    page.mouse.move(0, 0)
    return {"delete, editing": page.evaluate(_READ, ".ub-build-row.editing .ub-btn-danger")}


def _home(page):
    out = {}
    for grades in _GRADES:
        if grades is not _GRADES[0]:
            page.route(_HOME, _answer(_home_fixture(grades)))
            page.reload(wait_until="domcontentloaded")
            page.add_style_tag(content=_SHEET)
        for grade in grades:
            for host in (".home-recent-card", ".home-week-bar-row"):
                sel = f"{host} .home-recent-grade-badge.{grade}"
                page.wait_for_selector(sel)
                out[f"{host} {grade}"] = page.evaluate(_READ, sel)
    page.wait_for_selector("#home-pick-ugly.is-empty")
    out["home tip"] = page.evaluate(_READ, ".home-pick-tip-value.is-empty")
    return out


def _arena(page):
    page.wait_for_selector(".csv-augment-slot.prismatic.is-active", state="visible")
    return {"prismatic": page.evaluate(_READ, ".csv-augment-slot.is-active .csv-augment-slot-grade")}


_PAGES = (
    ("theme={t}#lobby", _lobby_feed),
    ("ui_mock=1&theme={t}#lobby", _lobby_kick),
    ("ui_mock=1&theme={t}#user-builds", _user_builds),
    ("ui_mock=1&theme={t}#home", _home),
    ("ui_mock=1&mode=arena&theme={t}#champ-select", _arena),
)


@pytest.fixture(scope="module")
def measured():
    """Cache one theme's readings, so its tests share one set of page loads."""
    return {}


def _measure(mock_server, pw_browser, theme):
    mock_server.set_fixture("lobby")
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
    ctx.set_default_timeout(15_000)
    builds = json.loads((WEB_DIR / "data" / "ui_mock" / "user_builds.json").read_text(encoding="utf-8"))
    bodies = {
        _HOME: _home_fixture(_GRADES[0]),
        "**/data/ui_mock/champ_select_arena.json": _fixture(_GOLD, current_round="prismatic"),
        "**/api/champions": _CHAMPIONS,
        "**/api/sr-draft/user-builds**": {**builds, "ok": True},
    }
    for pattern, body in bodies.items():
        ctx.route(pattern, _answer(body))
    got: dict[str, list] = {}
    errors: list[str] = []
    try:
        for query, drive in _PAGES:
            page = ctx.new_page()
            page.add_init_script(_WS_STUB)
            page.on("pageerror", lambda err: errors.append(str(err)))
            page.goto(f"{mock_server.url}/?{query.format(t=theme)}", wait_until="domcontentloaded")
            page.add_style_tag(content=_SHEET)
            got.update(drive(page))
            assert page.evaluate("document.documentElement.dataset.theme || 'hextech'") == theme
            page.close()
    finally:
        ctx.close()
    assert not errors, f"JS errors: {errors[:3]}"
    for name, rows in got.items():
        assert rows, f"{name}: nothing was measured"
        assert all(r["bg"] and r["text"] for r in rows), (name, rows)
    return got


def _get(cache, mock_server, pw_browser, theme):
    if theme not in cache:
        cache[theme] = _measure(mock_server, pw_browser, theme)
    return cache[theme]


@pytest.mark.parametrize("theme", _THEMES)
def test_every_state_word_reaches_aa(theme, measured, mock_server, pw_browser):
    got = _get(measured, mock_server, pw_browser, theme)
    low = [
        f"{name} {r['text'][:30]!r} {_ratio(r['fg'], r['bg']):.2f}"
        for name, rows in got.items()
        for r in rows
        if _ratio(r["fg"], r["bg"]) < _AA
    ]
    assert not low, f"{theme}: below {_AA}:1: {low}"


@pytest.mark.parametrize("theme", _THEMES)
def test_the_state_hues_survive(theme, measured, mock_server, pw_browser):
    """Keep the error line, kick, Delete and F red, and PRISMATIC violet."""
    got = _get(measured, mock_server, pw_browser, theme)
    for name in ("lobby feed", "kick hover", "delete, editing", ".home-recent-card F", ".home-week-bar-row F"):
        for r in got[name]:
            red, green, blue = r["ink"]
            assert red - max(green, blue) >= 40, (theme, name, "lost its red", r)
    for r in got["prismatic"]:
        red, green, blue = r["ink"]
        assert blue > red > green, (theme, "prismatic lost its violet", r)
