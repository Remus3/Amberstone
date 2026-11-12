"""
S144-U-347 (s144 uiux) - the History result toggles W / L carry an
accessible name that says what they filter, and every History filter toggle
keeps its visible label at the start of its name (WCAG 2.5.3 label in name).

THE DEFECT. web/index.html renders the result filter as three buttons in a
group named "Filter by result" whose only text is "All", "W" and "L". With
no aria-label, the W and L buttons computed the accessible names "W" and
"L": a screen-reader user tabbing the bar heard "W, toggle button, not
pressed" with nothing saying W is the wins filter. MEASURED headless under
/?ui_mock=1#history at 1920x920 before the fix (Playwright aria snapshot):
`button "W"` and `button "L"`.

THE FIX. The W and L buttons carry aria-label "W, wins" and "L, losses".
The name STARTS with the visible letter, so a speech-input user saying
"click W" still matches (the house rule from the Tonight's Pick ruling,
docs/qa/UI_UX_PROGRAM_QA_2026-07-22.md: "its accessible name starts with
the visible name"). "All" and the S - F grade chips keep their text as the
name: inside "Filter by result" / "Filter by grade" the word or grade
letter already says what it filters.

WHAT IS MEASURED (headless Chromium accessibility snapshot, never a grep):
  - the three result toggles are named "All", "W, wins", "L, losses", and
    each name resolves to exactly one button on the page;
  - every one of the nine toggles' names starts with its rendered text;
  - the names survive activating W then L from the keyboard (main.js
    _setToggle moves .active / aria-pressed and never rewrites the label),
    and the aria snapshot reports the pressed state on the named button.
"""

import re

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

RESULT = "#history-filter-result .history-filter-rbtn"
GRADE = ".history-filter-grades .history-filter-grade"

EXPECTED_RESULT_NAMES = {"": "All", "win": "W, wins", "loss": "L, losses"}


def _open(pw_browser, mock_server, size=(1920, 920)):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": size[0], "height": size[1]})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    try:
        page.goto(mock_server.url + "/?ui_mock=1#history", wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_function("document.body.dataset.view === 'history'", timeout=10_000)
        page.wait_for_selector("#history-session-list .history-session-row", timeout=10_000)
        page.mouse.move(0, 0)
    except Exception:
        page.close()
        ctx.close()
        raise
    return ctx, page, errors


def _name(loc):
    """The computed accessible name, read from the aria snapshot."""
    snap = loc.aria_snapshot()
    m = re.search(r'button "([^"]*)"', snap)
    if m:
        return m.group(1)
    # An unquoted name (no spaces / punctuation) snapshots as `button W`.
    m = re.search(r"button ([^\s\[:]+)", snap)
    return m.group(1) if m else ""


def _result_names(page):
    out = {}
    loc = page.locator(RESULT)
    for i in range(loc.count()):
        b = loc.nth(i)
        out[b.get_attribute("data-result")] = _name(b)
    return out


@pytest.fixture(scope="module")
def history(mock_server, pw_browser):
    ctx, page, errors = _open(pw_browser, mock_server)
    yield page, errors
    page.close()
    ctx.close()


def test_result_toggles_name_their_filter(history):
    page, errors = history
    assert not errors, errors
    assert page.locator(RESULT).count() == len(EXPECTED_RESULT_NAMES)
    assert _result_names(page) == EXPECTED_RESULT_NAMES


@pytest.mark.parametrize("name", sorted(EXPECTED_RESULT_NAMES.values()))
def test_each_result_name_resolves_to_one_button(history, name):
    page, _ = history
    group = page.get_by_role("group", name="Filter by result")
    assert group.get_by_role("button", name=name, exact=True).count() == 1
    assert page.get_by_role("button", name=name, exact=True).count() == 1


def test_every_toggle_name_starts_with_its_visible_label(history):
    page, _ = history
    loc = page.locator(f"{RESULT}, {GRADE}")
    assert loc.count() == 9
    bad = []
    for i in range(loc.count()):
        b = loc.nth(i)
        text = b.inner_text().strip()
        name = _name(b)
        if not text or not name.startswith(text):
            bad.append((text, name))
    assert not bad, bad


def test_names_survive_keyboard_activation(mock_server, pw_browser):
    ctx, page, errors = _open(pw_browser, mock_server)
    try:
        for key, other in (("win", "loss"), ("loss", "win")):
            btn = page.locator(f'{RESULT}[data-result="{key}"]')
            btn.focus()
            page.keyboard.press("Enter")
            assert btn.get_attribute("aria-pressed") == "true"
            assert page.locator(f'{RESULT}[data-result="{other}"]').get_attribute("aria-pressed") == "false"
            assert _result_names(page) == EXPECTED_RESULT_NAMES
            snap = btn.aria_snapshot()
            assert f'button "{EXPECTED_RESULT_NAMES[key]}"' in snap and "[pressed]" in snap, snap
        assert not errors, errors
    finally:
        page.close()
        ctx.close()
