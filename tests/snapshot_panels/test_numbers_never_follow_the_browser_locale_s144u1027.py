"""S144-U-1027: a big number reads the same whatever language the browser is in.

tests/snapshot_panels/test_numbers_never_follow_the_browser_locale_s144u1027.py

The page is English (index.html lang="en") and writes decimals with a point.
Four numbers took their thousands mark from the browser instead, through a
bare toLocaleString(): the Active Match item value, the Replay scoreboard gold,
the Settings tokens per match and the Champ Select mastery title. In a German
browser a 4,200 gold lead read "+4.200", beside decimals such as "3.2"; in a
Swedish one the mark was a no-break space and the minus was U+2212.

Every other number on the dashboard already asked for en-US by name.
"""

from __future__ import annotations

import json
import re

import pytest

from tests.snapshot_panels.conftest import _WS_STUB, WEB_DIR
from tests.snapshot_panels.test_item_value_bar_relocated import _DRIVE
from tests.snapshot_panels.test_settings_spend_gate_focus import _gates
from tests.snapshot_panels.test_team_context_rate_limited import _entry, _fixture
from tools.web_ascii_sweep import lang_for_path, live_text, read_source

# en-US is the control: it was right before the fix and must not change.
_LOCALES = ("en-US", "de-DE", "sv-SE")
_MASTERY = 287_000

# A formatter whose first argument is absent or undefined takes the browser's
# locale. ops.html and legacy_index.html are separate pages, not this one.
_BARE = re.compile(
    r"\.toLocale(?:String|DateString|TimeString)\(\s*(?:\)|undefined\b|\[\s*\])"
    r"|\bIntl\.(?:NumberFormat|DateTimeFormat)\(\s*(?:\)|undefined\b|\[\s*\])"
)
_NAMED = re.compile(r"\.toLocale(?:String|DateString|TimeString)\(\s*[\"']en-US[\"']")


def _open(pw_browser, mock_server, locale, query, body=None):
    mock_server._store["data"] = body or {}
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920}, locale=locale)
    ctx.set_default_timeout(15_000)
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    page.add_init_script("try { localStorage.setItem('rc-dev-mode', '1'); } catch (e) {}")
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.route(
        "**/api/spend/gates*",
        lambda route: route.fulfill(
            status=200, content_type="application/json", body=json.dumps(_gates(False))
        ),
    )
    page.goto(f"{mock_server.url}/{query}", wait_until="domcontentloaded")
    assert page.evaluate("navigator.language") == locale
    return ctx, page, errors


@pytest.mark.parametrize("locale", _LOCALES)
def test_the_item_value_lead(locale, mock_server, pw_browser):
    ctx, page, errors = _open(pw_browser, mock_server, locale, "?ui_mock=1&mode=sr#active-match")
    try:
        assert page.evaluate(_DRIVE, "You") == {"ok": True}
        # Render and read in one turn: the page's own poll clears the roster.
        got = page.evaluate(
            """() => ['You', 'Foe1'].map((who) => {
              window.__ivbRender(who, 'sr');
              return document.getElementById('gold-diff-val').textContent;
            })"""
        )
    finally:
        ctx.close()
    assert got == ["+4,200", "-4,200"]
    assert not errors, errors[:3]


@pytest.mark.parametrize("locale", _LOCALES)
def test_the_replay_scoreboard_gold(locale, mock_server, pw_browser):
    ctx, page, errors = _open(pw_browser, mock_server, locale, "?ui_mock=1#replay")
    try:
        page.locator("#replay-match-list .replay-match-row").first.click()
        page.wait_for_selector("#replay-grid-body td.replay-col-champ")
        # The first frame is the 500 gold start; the last one is in the thousands.
        page.eval_on_selector(
            "#replay-slider",
            "(s) => { s.value = s.max; s.dispatchEvent(new Event('input', { bubbles: true })); }",
        )
        # Columns: team, champion, name, level, gold, CS.
        gold = "[...document.querySelectorAll('#replay-grid-body tr')].map((r) => r.cells[4].textContent)"
        page.wait_for_function(f"{gold}.some((g) => /^\\d\\d?\\D\\d{{3}}$/.test(g))")
        got = page.evaluate(gold)
    finally:
        ctx.close()
    assert got, "the scoreboard drew no row"
    assert all(re.fullmatch(r"\d{1,3}(,\d{3})+", g) for g in got), got
    assert not errors, errors[:3]


@pytest.mark.parametrize("locale", _LOCALES)
def test_the_settings_tokens_per_match(locale, mock_server, pw_browser):
    ctx, page, errors = _open(pw_browser, mock_server, locale, "?ui_mock=1#settings")
    try:
        page.wait_for_selector("#spend-gates-list .spend-gate-cost b", state="attached")
        got = page.eval_on_selector_all(
            "#spend-gates-list .spend-gate-cost", "els => els.map((e) => e.textContent)"
        )
    finally:
        ctx.close()
    assert "$0.01234,567 tok/match" in got, got
    assert not errors, errors[:3]


@pytest.mark.parametrize("locale", _LOCALES)
def test_the_champ_select_mastery_title(locale, mock_server, pw_browser):
    body = _fixture(partial=False)
    ally = _entry("Fine", 100, rank="GOLD II 40 LP")
    ally["mastery_on_locked"] = _MASTERY
    body["coach"]["team_context"]["allies"] = [ally]
    ctx, page, errors = _open(pw_browser, mock_server, locale, "", body)
    try:
        page.wait_for_selector("#tc-allies .tc-slot-mastery", state="attached")
        # The app tooltip moves a hovered title to data-tt; nothing hovers here.
        got = page.get_attribute("#tc-allies .tc-slot-mastery", "title")
    finally:
        ctx.close()
    assert got == "287,000 mastery points on Ahri"
    assert not errors, errors[:3]


def test_no_dashboard_script_takes_the_browser_locale():
    files = [p for p in sorted((WEB_DIR / "js").rglob("*.js")) if p.is_file()]
    bare, named = [], 0
    for path in files:
        code = live_text(read_source(path), lang_for_path(path))
        named += len(_NAMED.findall(code))
        bare += [f"{path.relative_to(WEB_DIR).as_posix()}: {m.group(0)}" for m in _BARE.finditer(code)]
    # Anchor: an empty walk, or a live_text that drops code, would pass.
    assert named >= 5, (len(files), named)
    assert not bare, bare


@pytest.mark.parametrize(
    "code", ["n.toLocaleString()", "n.toLocaleString( undefined, {})", "d.toLocaleTimeString([])", "Intl.NumberFormat()"]
)
def test_the_scan_sees_a_bare_formatter(code):
    assert _BARE.search(code)


def test_the_scan_passes_a_named_locale():
    assert not _BARE.search('n.toLocaleString("en-US")')
