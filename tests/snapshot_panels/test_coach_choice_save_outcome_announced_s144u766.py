"""Tests that the A/B/C coach choice save outcome is said, not only drawn.

tests/snapshot_panels/test_coach_choice_save_outcome_announced_s144u766.py
(s144 lane uiux, S144-U-766; the S144-U-765 FUTURE.)

Why: web/js/panels/coach_choices.js answers every pick, by click or by
Alt+1/2/3, with a 900 ms bubble inside the picked chip: "PICKED" once the
server logged it, "NOT SAVED" when it did not (non-2xx, network error, no
answer in time). The bubble was drawn only. Nothing in #rn-choices was a
live region, so a screen reader heard no outcome at all; and the bubble's
text joined the chip's accessible name for its 900 ms ("A Poke mid tower
... PICKED"), so the chip's name changed under focus. An Alt+N pick has no
cursor near the chip, which is why the bubble exists; the spoken outcome
is the same reason one step further.

Contract, headless Chromium at 1920x1080, the real page fed one envelope
over the real SSE path (the coach.choices of web/data/ui_mock/
active_match_brawl.json, liveclient empty so the B4 directive gate lets
them paint), on the dashboard and on the overlay (?overlay=1):
  - the painted group holds exactly one polite, atomic status region
    (role=status), outside every chip, empty before any pick, and visually
    hidden (it paints at most 1x1 px and takes no flex slot);
  - a saved pick says "Picked <key>, <label>." there; a refused pick says
    "Not saved: <key>, <label>. Pick it again to resend.";
  - the drawn bubble is aria-hidden, so the chip's name never changes;
  - the same refused pick twice is said twice (the region is cleared
    before the second write, so it is a fresh change, not a no-op);
  - a new set of choices repaints the region empty.

Measured before the fix (s144 cycle 713): #rn-choices held no live region
(0 nodes with role=status or aria-live) and the bubble carried no
aria-hidden on either surface.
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

# Every live region in the mount, with where it sits and what it paints.
_REGIONS = """() => {
  const m = document.getElementById('rn-choices');
  return Array.from(m.querySelectorAll('[role="status"],[aria-live]'))
    .map(n => { const r = n.getBoundingClientRect();
                const cs = getComputedStyle(n);
                return {role: n.getAttribute('role'),
                        live: n.getAttribute('aria-live'),
                        atomic: n.getAttribute('aria-atomic'),
                        inChip: !!n.closest('.rc-chip'),
                        text: n.textContent,
                        w: r.width, h: r.height,
                        position: cs.position}; });
}"""

_SAID = """() => { const n = document.querySelector('#rn-choices [role="status"]');
  return n ? n.textContent : null; }"""

_BUBBLE = """() => Array.from(document.querySelectorAll('#rn-choices .rc-ack-bubble'))
  .map(b => ({hidden: b.getAttribute('aria-hidden'), text: b.textContent}))"""


def _choices():
    d = json.loads(_BRAWL.read_text(encoding="utf-8"))
    return d["coach"]["choices"]


def _label(key):
    return next(c["label"] for c in _choices() if c["key"] == key)


def _envelope(choices):
    return {"mode_key": "sr",
            "coach": {"action": "Hold the wave", "choices": choices},
            "liveclient": None, "summoner_cooldowns": None, "lcu": {}}


def _open(pw_browser, mock_server, surface, status=200):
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
    page.route("**/api/coach-choice*",
               lambda r: r.fulfill(status=status, body='{"ok": true}',
                                   content_type="application/json"))
    q = "?overlay=1" if surface == "overlay" else ""
    page.goto(f"{mock_server.url}/{q}", wait_until="domcontentloaded",
              timeout=15_000)
    page.wait_for_function(
        "() => document.querySelectorAll('#rn-choices .rc-chip').length === 3",
        timeout=15_000)
    page.add_style_tag(content=_NO_MOTION)
    return ctx, page, errors


def _click(page, key):
    page.evaluate(
        '(k) => document.querySelector(`#rn-choices .rc-chip[data-key="${k}"]`)'
        ".click()", key)


def _wait_said(page, text):
    page.wait_for_function(f"() => ({_SAID})() === {json.dumps(text)}",
                           timeout=5_000)


def _saved(key):
    return f"Picked {key}, {_label(key)}."


def _refused(key):
    return f"Not saved: {key}, {_label(key)}. Pick it again to resend."


@pytest.mark.parametrize("surface", SURFACES)
def test_the_group_holds_one_hidden_polite_status_region(
        pw_browser, mock_server, surface):
    ctx, page, errors = _open(pw_browser, mock_server, surface)
    try:
        regions = page.evaluate(_REGIONS)
        assert len(regions) == 1, regions
        r = regions[0]
        assert (r["role"], r["live"], r["atomic"]) == \
            ("status", "polite", "true"), r
        assert not r["inChip"], r
        assert r["text"] == "", r
        assert r["w"] <= 1 and r["h"] <= 1, r
        assert r["position"] == "absolute", r
    finally:
        ctx.close()
    assert not errors, errors[:3]


@pytest.mark.parametrize("surface", SURFACES)
def test_a_saved_click_pick_is_said(pw_browser, mock_server, surface):
    ctx, page, errors = _open(pw_browser, mock_server, surface)
    try:
        _click(page, "B")
        _wait_said(page, _saved("B"))
        page.wait_for_function(
            "() => !!document.querySelector('#rn-choices .rc-ack-bubble')",
            timeout=5_000)
        bubbles = page.evaluate(_BUBBLE)
        assert bubbles == [{"hidden": "true", "text": "PICKED"}], bubbles
    finally:
        ctx.close()
    assert not errors, errors[:3]


def test_a_saved_alt_hotkey_pick_is_said(pw_browser, mock_server):
    # S144-U-1040: only the overlay shows the chips, so only there the key acts.
    ctx, page, errors = _open(pw_browser, mock_server, "overlay")
    try:
        page.keyboard.press("Alt+2")
        _wait_said(page, _saved("B"))
    finally:
        ctx.close()
    assert not errors, errors[:3]


@pytest.mark.parametrize("surface", SURFACES)
def test_a_refused_pick_is_said(pw_browser, mock_server, surface):
    ctx, page, errors = _open(pw_browser, mock_server, surface, status=500)
    try:
        _click(page, "A")
        _wait_said(page, _refused("A"))
        bubbles = page.evaluate(_BUBBLE)
        assert bubbles == [{"hidden": "true", "text": "NOT SAVED"}], bubbles
    finally:
        ctx.close()
    assert not errors, errors[:3]


def test_the_same_refused_pick_twice_is_said_twice(pw_browser, mock_server):
    ctx, page, errors = _open(pw_browser, mock_server, "dashboard",
                              status=500)
    try:
        page.evaluate("""() => {
          window.__writes = [];
          const n = document.querySelector('#rn-choices [role="status"]');
          new MutationObserver(() => window.__writes.push(n.textContent))
            .observe(n, {childList: true, characterData: true, subtree: true});
        }""")
        _click(page, "A")
        _wait_said(page, _refused("A"))
        _click(page, "A")
        page.wait_for_function(
            f"() => window.__writes.filter(t => t === "
            f"{json.dumps(_refused('A'))}).length === 2", timeout=5_000)
        writes = page.evaluate("() => window.__writes")
        # The second write is a change: the region is empty in between.
        first = writes.index(_refused("A"))
        assert "" in writes[first + 1:], writes
    finally:
        ctx.close()
    assert not errors, errors[:3]


def test_a_new_choice_set_repaints_the_region_empty(pw_browser, mock_server):
    ctx, page, errors = _open(pw_browser, mock_server, "dashboard")
    try:
        _click(page, "C")
        _wait_said(page, _saved("C"))
        fresh = [dict(c, label=c["label"] + " now") for c in _choices()]
        page.evaluate(
            """async (choices) => {
              const K = await import('/js/panels/coach_choices.js');
              K.renderCoachChoices({mode_key: 'sr', liveclient: null,
                                    coach: {choices}});
            }""", fresh)
        regions = page.evaluate(_REGIONS)
        assert len(regions) == 1, regions
        assert regions[0]["text"] == "", regions
    finally:
        ctx.close()
    assert not errors, errors[:3]


def test_ascii():
    raw = pathlib.Path(__file__).read_bytes()
    assert all(b < 128 for b in raw), "non-ASCII byte in test file"
    assert b"\r" not in raw
