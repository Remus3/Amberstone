"""S144-U-1014: the hint text inside an empty input reaches WCAG AA.

tests/snapshot_panels/test_input_hint_contrast_s144u1014.py

Text sweeps read text nodes, and a placeholder is not one, so no earlier guard
saw these. Most fields had no ink of their own and drew the browser's default
grey; two took --text-faint. The "auto" of a Daemon Slayer knob is a value, not
decoration: it says what the model uses while the field is empty.

Every drawn empty input on five pages is read: the Lobby search, User Builds
with its editor open, Settings, Active Match and the Build Insights Duration
tab. The numbers before the fix are in
docs/qa/UI_UX_PROGRAM_QA_2026-07-22.md under S144-U-1014.

Colours are resolved by the browser and folded over every translucent ancestor
fill, opacity included.
"""

from __future__ import annotations

import json

import pytest

from tests.snapshot_panels.conftest import _WS_STUB, WEB_DIR
from tests.snapshot_panels.test_ds_cards_muted_text_contrast import _HELPERS
from tests.snapshot_panels.test_ds_matchup_text_contrast import _ratio
from tests.snapshot_panels.test_state_word_contrast_s144u1013 import _SHEET, _answer
from tests.snapshot_panels.test_user_builds_role_words_s144u826 import _CHAMPIONS

_THEMES = ("hextech", "terminal", "ember", "bloodmoon", "moonlit", "arcane")
_AA = 4.5

_READ = (
    """() => {
"""
    + _HELPERS
    + """
  return [...document.querySelectorAll('input, textarea')]
    .filter((e) => e.placeholder && !e.value && e.checkVisibility())
    .map((e) => {
      const hint = getComputedStyle(e, '::placeholder');
      const bg = surface(e);
      let alpha = parseFloat(hint.opacity);
      for (let n = e; n; n = n.parentElement) alpha *= parseFloat(getComputedStyle(n).opacity);
      const ink = rgba(hint.color);
      return { name: e.id || e.name || e.className || e.parentElement.className,
               hint: e.placeholder, bg, ink: ink.slice(0, 3),
               typed: rgba(getComputedStyle(e).color).slice(0, 3),
               fg: bg && over([ink[0], ink[1], ink[2], ink[3] * alpha], bg) };
    });
}"""
)


def _open_editor(page):
    # A picked champion is the editor's precondition (_userBuildsOpenForm).
    page.wait_for_selector(".ub-build-row")
    page.fill("#ub-champion-input", "Tristana")
    page.dispatch_event("#ub-champion-input", "change")
    page.wait_for_function("document.querySelector('#ub-list-label')?.textContent === 'TRISTANA'")
    page.click("#ub-add-btn")


def _open_duration(page):
    page.click('#bi-tabs [data-bi-tab="duration"]')


# (url, the step that draws the fields, fields that must be among those read)
_PAGES = (
    ("lobby", None, ("#lv-top8-search-input",)),
    ("user-builds", None, ("#ub-champion-input",)),
    ("user-builds", _open_editor, ("#ub-f-label", "#ub-f-keystone", "#ub-f-notes")),
    ("settings", None, ("#settings-filter-input",)),
    ("active-match", None, (".dss-knob input", ".dsk-knob > input")),
    ("build-insights", _open_duration, (".dw-champ-input",)),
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
    ctx.route("**/api/champions", _answer(_CHAMPIONS))
    ctx.route("**/api/sr-draft/user-builds**", _answer({**builds, "ok": True}))
    got: dict[str, list] = {}
    errors: list[str] = []
    try:
        for view, drive, fields in _PAGES:
            page = ctx.new_page()
            page.add_init_script(_WS_STUB)
            page.on("pageerror", lambda err: errors.append(str(err)))
            page.goto(
                f"{mock_server.url}/?ui_mock=1&mode=sr&theme={theme}#{view}",
                wait_until="domcontentloaded",
            )
            page.add_style_tag(content=_SHEET)
            if drive:
                drive(page)
            for sel in fields:
                page.locator(sel).first.wait_for(state="visible")
            assert page.evaluate("document.documentElement.dataset.theme || 'hextech'") == theme
            rows = page.evaluate(_READ)
            assert len(rows) >= len(fields), f"{view}: too few hints were read: {rows}"
            assert all(r["bg"] for r in rows), (view, rows)
            got.setdefault(view, []).extend(rows)
            page.close()
    finally:
        ctx.close()
    assert not errors, f"JS errors: {errors[:3]}"
    return got


def _get(cache, mock_server, pw_browser, theme):
    if theme not in cache:
        cache[theme] = _measure(mock_server, pw_browser, theme)
    return cache[theme]


@pytest.mark.parametrize("theme", _THEMES)
def test_every_hint_reaches_aa(theme, measured, mock_server, pw_browser):
    got = _get(measured, mock_server, pw_browser, theme)
    low = [
        f"{view} {r['name']} {r['hint'][:24]!r} {_ratio(r['fg'], r['bg']):.2f}"
        for view, rows in got.items()
        for r in rows
        if _ratio(r["fg"], r["bg"]) < _AA
    ]
    assert not low, f"{theme}: below {_AA}:1: {low}"


@pytest.mark.parametrize("theme", _THEMES)
def test_a_hint_stays_quieter_than_typed_text(theme, measured, mock_server, pw_browser):
    """A hint as bright as typed text would read as a value already filled in."""
    got = _get(measured, mock_server, pw_browser, theme)
    for view, rows in got.items():
        for r in rows:
            hint, typed = _ratio(r["fg"], r["bg"]), _ratio(r["typed"], r["bg"])
            assert hint <= typed * 0.8, (theme, view, r["name"], hint, typed)
