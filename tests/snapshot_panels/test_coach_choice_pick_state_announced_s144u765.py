"""
tests/snapshot_panels/test_coach_choice_pick_state_announced_s144u765.py
The A/B/C coach choice chips say which one is picked, the way they show it
(s144 lane uiux, S144-U-765).

Why: web/js/panels/coach_choices.js paints 2-3 pick buttons in #rn-choices
(the dashboard Right Now panel and the in-game overlay w-choices widget).
A pick, by click or by Alt+1/2/3, draws the chip with a green ring and a
green wash (.rc-selected, web/css/panels/coach_choices.css); a pick the
server did not take drops that ring again. The state was drawn only: no
chip carried aria-pressed, so a screen reader heard three identical
buttons before and after a pick, and never heard an unsaved pick undo
itself. The three buttons were also loose in the panel, with nothing
saying they are one choice.

Contract, headless Chromium at 1920x1080, the real page fed one envelope
over the real SSE path (the coach.choices of web/data/ui_mock/
active_match_brawl.json, liveclient empty so the B4 directive gate lets
them paint), on the dashboard and on the overlay (?overlay=1):
  - the mount is one group named "Coach choices", and every chip says
    aria-pressed "false" before any pick;
  - after a click pick, and after an Alt+N pick, exactly the picked chip
    says aria-pressed "true", and on every chip aria-pressed "true" holds
    exactly when the chip draws .rc-selected (the drawn state);
  - a pick the server refuses (HTTP 500) puts every chip back to "false"
    with no ring, together;
  - a new set of choices repaints all chips "false".

Measured before the fix (s144 cycle 712): no chip carried aria-pressed at
all (null on 3 of 3, dashboard and overlay) and #rn-choices had no role
and no name.
"""
import json
import pathlib

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

_ROOT = pathlib.Path(__file__).resolve().parents[2]
_BRAWL = _ROOT / "web" / "data" / "ui_mock" / "active_match_brawl.json"

_NO_MOTION = ("*,*::before,*::after{transition:none!important;"
              "animation:none!important}")

SURFACES = ["dashboard", "overlay"]

# Per chip: key, aria-pressed, whether it draws the picked ring.
_READ = """() => Array.from(document.querySelectorAll('#rn-choices .rc-chip'))
  .map(c => ({key: c.dataset.key, pressed: c.getAttribute('aria-pressed'),
              ring: c.classList.contains('rc-selected')}))"""

_GROUP = """() => { const m = document.getElementById('rn-choices');
  return {role: m.getAttribute('role'), name: m.getAttribute('aria-label')}; }"""


def _choices():
    d = json.loads(_BRAWL.read_text(encoding="utf-8"))
    return d["coach"]["choices"]


def _envelope(choices):
    return {"mode_key": "sr",
            "coach": {"action": "Hold the wave", "choices": choices},
            "liveclient": None, "summoner_cooldowns": None, "lcu": {}}


def _open(pw_browser, mock_server, surface, refuse=False):
    env = _envelope(_choices())
    mock_server._store["data"] = env

    def stream(route):
        route.fulfill(status=200,
                      headers={"Content-Type": "text/event-stream",
                               "Cache-Control": "no-cache"},
                      body=f"retry: 60000\ndata: {json.dumps(env)}\n\n")

    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 1080})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.route("**/api/state-stream*", stream)
    if refuse:
        page.route("**/api/coach-choice*",
                   lambda r: r.fulfill(status=500, body="{}",
                                       content_type="application/json"))
    q = "?overlay=1" if surface == "overlay" else ""
    page.goto(f"{mock_server.url}/{q}", wait_until="domcontentloaded",
              timeout=15_000)
    page.wait_for_function(
        "() => document.querySelectorAll('#rn-choices .rc-chip').length === 3",
        timeout=15_000)
    page.add_style_tag(content=_NO_MOTION)
    return ctx, page, errors


def _parity(chips):
    for c in chips:
        assert (c["pressed"] == "true") == c["ring"], chips


@pytest.mark.parametrize("surface", SURFACES)
def test_chips_are_one_named_group_and_start_unpressed(
        pw_browser, mock_server, surface):
    ctx, page, errors = _open(pw_browser, mock_server, surface)
    try:
        assert page.evaluate(_GROUP) == {"role": "group",
                                         "name": "Coach choices"}
        chips = page.evaluate(_READ)
        assert [c["key"] for c in chips] == ["A", "B", "C"], chips
        assert [c["pressed"] for c in chips] == ["false"] * 3, chips
        _parity(chips)
    finally:
        ctx.close()
    assert not errors, errors[:3]


@pytest.mark.parametrize("surface", SURFACES)
def test_a_click_pick_is_announced(pw_browser, mock_server, surface):
    ctx, page, errors = _open(pw_browser, mock_server, surface)
    try:
        page.evaluate(
            "() => document.querySelector('#rn-choices .rc-chip[data-key=\"B\"]')"
            ".click()")
        page.wait_for_function(
            "() => !!document.querySelector('#rn-choices .rc-chip.rc-selected')",
            timeout=5_000)
        chips = page.evaluate(_READ)
        assert [c["pressed"] for c in chips] == ["false", "true", "false"], \
            chips
        _parity(chips)
    finally:
        ctx.close()
    assert not errors, errors[:3]


def test_an_alt_hotkey_pick_is_announced(pw_browser, mock_server):
    # S144-U-1040: only the overlay shows the chips, so only there the key acts.
    ctx, page, errors = _open(pw_browser, mock_server, "overlay")
    try:
        page.keyboard.press("Alt+3")
        page.wait_for_function(
            "() => !!document.querySelector('#rn-choices .rc-chip.rc-selected')",
            timeout=5_000)
        chips = page.evaluate(_READ)
        assert [c["pressed"] for c in chips] == ["false", "false", "true"], \
            chips
        _parity(chips)
    finally:
        ctx.close()
    assert not errors, errors[:3]


def test_an_unsaved_pick_is_unannounced_with_its_ring(pw_browser, mock_server):
    ctx, page, errors = _open(pw_browser, mock_server, "dashboard",
                              refuse=True)
    try:
        page.evaluate(
            "() => document.querySelector('#rn-choices .rc-chip[data-key=\"A\"]')"
            ".click()")
        page.wait_for_function(
            "() => !!document.querySelector('#rn-choices .rc-ack-fail')",
            timeout=5_000)
        chips = page.evaluate(_READ)
        assert [c["pressed"] for c in chips] == ["false"] * 3, chips
        assert not any(c["ring"] for c in chips), chips
    finally:
        ctx.close()
    assert not errors, errors[:3]


def test_a_new_choice_set_repaints_unpressed(pw_browser, mock_server):
    ctx, page, errors = _open(pw_browser, mock_server, "dashboard")
    try:
        page.evaluate(
            "() => document.querySelector('#rn-choices .rc-chip[data-key=\"C\"]')"
            ".click()")
        page.wait_for_function(
            "() => !!document.querySelector('#rn-choices .rc-chip.rc-selected')",
            timeout=5_000)
        fresh = [dict(c, label=c["label"] + " now") for c in _choices()]
        page.evaluate(
            """async (choices) => {
              const K = await import('/js/panels/coach_choices.js');
              K.renderCoachChoices({mode_key: 'sr', liveclient: null,
                                    coach: {choices}});
            }""", fresh)
        chips = page.evaluate(_READ)
        assert [c["pressed"] for c in chips] == ["false"] * 3, chips
        _parity(chips)
        assert page.evaluate(_GROUP)["role"] == "group"
    finally:
        ctx.close()
    assert not errors, errors[:3]


def test_ascii():
    raw = pathlib.Path(__file__).read_bytes()
    assert all(b < 128 for b in raw), "non-ASCII byte in test file"
    assert b"\r" not in raw
