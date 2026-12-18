"""S144-U-1015: every name in a full five-player party reaches WCAG AA.

tests/snapshot_panels/test_lobby_full_party_name_contrast_s144u1015.py

Each party member has a name colour (header.css [data-color-idx]), shared by
the PARTY row and the PARTY MAINS card. The tracked Lobby mock holds three
players, so the colours of the third and fourth friend were never drawn by a
test. This one fills the party to five. The numbers before the fix are in
docs/qa/UI_UX_PROGRAM_QA_2026-07-22.md under S144-U-1015.

The added players are synthetic copies of the mock's own rows.

The reader is the S144-U-1013 one: getComputedStyle, folded over every
translucent ancestor fill, opacity included.
"""

from __future__ import annotations

import copy
import itertools
import json
import math

import pytest

from tests.snapshot_panels.conftest import _WS_STUB, WEB_DIR
from tests.snapshot_panels.test_ds_matchup_text_contrast import _ratio
from tests.snapshot_panels.test_state_word_contrast_s144u1013 import _READ, _SHEET, _answer

_THEMES = ("hextech", "terminal", "ember", "bloodmoon", "moonlit", "arcane")
_AA = 4.5
# The closest pair across the six themes is 40 apart (moonlit, blue and teal).
_APART = 30
_LOBBY = "**/data/ui_mock/lobby.json"
_ADDED = ("ThirdFriend", "FourthFriend")


def _full_party() -> dict:
    """Return the Lobby mock with two more synthetic friends in the party."""
    data = json.loads((WEB_DIR / "data" / "ui_mock" / "lobby.json").read_text(encoding="utf-8"))
    members, mains = data["lobby"]["members"], data["party_mains"]
    assert len(members) == 3 and len(mains) == 2, "the mock party changed size: re-check this helper"
    for i, name in enumerate(_ADDED):
        row = copy.deepcopy(members[1 + i])
        row.update(
            summoner_id=1004 + i, summoner_name=name, game_name=name, tag_line="TEST", riot_id=f"{name}#TEST"
        )
        members.append(row)
        card = copy.deepcopy(mains[i])
        card["player"] = name
        mains.append(card)
    data["lobby"]["party_size"] = 5
    return data


@pytest.fixture(scope="module")
def measured():
    """Cache one theme's readings, so its tests share one page load."""
    return {}


def _measure(mock_server, pw_browser, theme):
    mock_server.set_fixture("lobby")
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
    ctx.set_default_timeout(15_000)
    ctx.route(_LOBBY, _answer(_full_party()))
    errors: list[str] = []
    got = {}
    try:
        page = ctx.new_page()
        page.add_init_script(_WS_STUB)
        page.on("pageerror", lambda err: errors.append(str(err)))
        page.goto(f"{mock_server.url}/?ui_mock=1&theme={theme}#lobby", wait_until="domcontentloaded")
        page.add_style_tag(content=_SHEET)
        page.wait_for_selector('#lv-members-list [data-color-idx="4"] .lobby-member-name')
        got["row"] = page.evaluate(_READ, "#lv-members-list [data-color-idx] .lobby-member-name")
        page.click("#lv-mc-tab-party")
        page.wait_for_selector('[data-color-idx="4"] .lv-mc-summoner-name', state="visible")
        got["card"] = page.evaluate(_READ, "[data-color-idx] .lv-mc-summoner-name")
        assert page.evaluate("document.documentElement.dataset.theme || 'hextech'") == theme
    finally:
        ctx.close()
    assert not errors, f"JS errors: {errors[:3]}"
    assert len(got["row"]) == 5, got["row"]
    assert len(got["card"]) == 4, got["card"]
    return got


def _get(cache, mock_server, pw_browser, theme):
    if theme not in cache:
        cache[theme] = _measure(mock_server, pw_browser, theme)
    return cache[theme]


@pytest.mark.parametrize("theme", _THEMES)
def test_every_party_name_reaches_aa(theme, measured, mock_server, pw_browser):
    got = _get(measured, mock_server, pw_browser, theme)
    low = [
        f"{where} {r['text']!r} {_ratio(r['fg'], r['bg']):.2f}"
        for where, rows in got.items()
        for r in rows
        if _ratio(r["fg"], r["bg"]) < _AA
    ]
    assert not low, f"{theme}: below {_AA}:1: {low}"


@pytest.mark.parametrize("theme", _THEMES)
def test_a_card_name_keeps_its_row_colour(theme, measured, mock_server, pw_browser):
    """The colour ties a PARTY MAINS card to its PARTY row, so both must match."""
    got = _get(measured, mock_server, pw_browser, theme)
    friends = {r["text"]: r["ink"] for r in got["row"][1:]}
    cards = {r["text"]: r["ink"] for r in got["card"]}
    assert cards == friends, theme


@pytest.mark.parametrize("theme", _THEMES)
def test_no_two_members_look_alike(theme, measured, mock_server, pw_browser):
    """Lifting two reds to AA would make them one colour, so hues are compared too."""
    got = _get(measured, mock_server, pw_browser, theme)
    near = [
        (a["text"], b["text"], round(math.dist(a["ink"], b["ink"])))
        for a, b in itertools.combinations(got["row"], 2)
        if math.dist(a["ink"], b["ink"]) < _APART
    ]
    assert not near, f"{theme}: under {_APART} apart in RGB: {near}"
