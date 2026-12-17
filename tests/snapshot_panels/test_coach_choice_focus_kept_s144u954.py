"""Tests that a new set of A/B/C coach choices keeps keyboard focus in the group.

tests/snapshot_panels/test_coach_choice_focus_kept_s144u954.py
(s144 lane uiux, S144-U-954; the cycle 889 / 890 NEXT CANDIDATE: a panel
that repaints by innerHTML, has buttons, and carries no activeElement code.)

Why: web/js/panels/coach_choices.js renderCoachChoices swaps #rn-choices
with innerHTML whenever the choice set changes (a new coach tick with new
labels, a new trigger line, or a different number of chips). The chips
are real buttons and a keyboard user reaches them with Tab. A repaint
while one had focus destroyed the focused node, so focus fell to <body>:
the next Tab restarted from the top of the page and Enter / Space did
nothing, mid-game, with no visible sign (reference memory
reference-innerhtml-repaint-destroys-focus).

Ruling (S144-U-954): focus that was on a chip before the repaint stays on
the new chip with the same key; when that key is gone it goes to the
first chip of the new set. Focus that was not on a chip is never moved
(a repaint must not steal focus from the rest of the page).

Contract, headless Chromium at 1920x1080, the real page fed the
coach.choices of web/data/ui_mock/active_match_brawl.json over the real
SSE path (liveclient empty so the B4 directive gate lets them paint), on
the overlay (?overlay=1). The overlay is the only surface where the chips
can hold focus: on the dashboard the .coaching-grid that holds #rn-choices
is display: none on every view (web/css/panels/header.css, the RM-1552
list), so a chip there has no box and focus() is a no-op (measured).
  - focus on chip B, then a new set with every label changed: focus is on
    the NEW chip B (a connected node, its new label), not on <body>;
  - focus on chip C, then a two-chip set (A, B): focus is on the new chip A;
  - focus outside the group, then a new set: focus has not moved;
  - focus kept by the repaint still drives the chip: Enter picks it.

Measured before the fix (s144 cycle 891): after each repaint
document.activeElement was BODY.
"""
import json
import pathlib

from tests.snapshot_panels.conftest import _WS_STUB

_ROOT = pathlib.Path(__file__).resolve().parents[2]
_BRAWL = _ROOT / "web" / "data" / "ui_mock" / "active_match_brawl.json"

# Where focus is, as the test reads it.
_FOCUS = """() => {
  const a = document.activeElement;
  const chip = a && a.closest ? a.closest('#rn-choices .rc-chip') : null;
  return {tag: a ? a.tagName : null,
          id: a ? a.id : null,
          key: chip ? chip.dataset.key : null,
          label: chip ? chip.dataset.label : null,
          connected: a ? a.isConnected : null};
}"""

_RENDER = """async (choices) => {
  const K = await import('/js/panels/coach_choices.js');
  K.renderCoachChoices({mode_key: 'sr', liveclient: null,
                        coach: {action: 'Hold the wave', choices}});
}"""


def _choices():
    d = json.loads(_BRAWL.read_text(encoding="utf-8"))
    return d["coach"]["choices"]


def _envelope(choices):
    return {"mode_key": "sr",
            "coach": {"action": "Hold the wave", "choices": choices},
            "liveclient": None, "summoner_cooldowns": None, "lcu": {}}


def _open(pw_browser, mock_server):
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
               lambda r: r.fulfill(status=200, body='{"ok": true}',
                                   content_type="application/json"))
    page.goto(f"{mock_server.url}/?overlay=1", wait_until="domcontentloaded",
              timeout=15_000)
    page.wait_for_function(
        "() => document.querySelectorAll('#rn-choices .rc-chip').length === 3",
        timeout=15_000)
    return ctx, page, errors


def _focus_chip(page, key):
    page.evaluate(
        '(k) => document.querySelector(`#rn-choices .rc-chip[data-key="${k}"]`)'
        ".focus()", key)
    got = page.evaluate(_FOCUS)
    assert got["key"] == key, got


def _relabelled():
    return [dict(c, label=c["label"] + " now") for c in _choices()]


def test_focus_stays_on_the_same_key_across_a_new_set(
        pw_browser, mock_server):
    ctx, page, errors = _open(pw_browser, mock_server)
    try:
        _focus_chip(page, "B")
        fresh = _relabelled()
        page.evaluate(_RENDER, fresh)
        page.wait_for_function(
            "(l) => !!document.querySelector("
            "`#rn-choices .rc-chip[data-label=\"${l}\"]`)",
            arg=fresh[1]["label"], timeout=5_000)
        got = page.evaluate(_FOCUS)
        assert got["tag"] == "BUTTON", got
        assert got["key"] == "B", got
        assert got["label"] == fresh[1]["label"], got
        assert got["connected"] is True, got
    finally:
        ctx.close()
    assert not errors, errors[:3]


def test_focus_on_a_dropped_key_goes_to_the_first_chip(
        pw_browser, mock_server):
    ctx, page, errors = _open(pw_browser, mock_server)
    try:
        _focus_chip(page, "C")
        page.evaluate(_RENDER, _choices()[:2])
        page.wait_for_function(
            "() => document.querySelectorAll('#rn-choices .rc-chip')"
            ".length === 2", timeout=5_000)
        got = page.evaluate(_FOCUS)
        assert got["tag"] == "BUTTON", got
        assert got["key"] == "A", got
    finally:
        ctx.close()
    assert not errors, errors[:3]


def test_focus_outside_the_group_is_not_moved(pw_browser, mock_server):
    ctx, page, errors = _open(pw_browser, mock_server)
    try:
        # A focusable node outside #rn-choices, added by the test so the
        # case does not depend on which page control happens to be first.
        page.evaluate("""() => {
          const b = document.createElement('button');
          b.id = 'u954-outside'; b.type = 'button'; b.textContent = 'x';
          document.body.appendChild(b); b.focus();
        }""")
        page.evaluate(_RENDER, _relabelled())
        page.wait_for_function(
            "() => !!document.querySelector('#rn-choices .rc-chip"
            "[data-label$=\" now\"]')", timeout=5_000)
        got = page.evaluate(_FOCUS)
        assert got["id"] == "u954-outside", got
    finally:
        ctx.close()
    assert not errors, errors[:3]


def test_kept_focus_still_picks_with_enter(pw_browser, mock_server):
    ctx, page, errors = _open(pw_browser, mock_server)
    try:
        _focus_chip(page, "B")
        page.evaluate(_RENDER, _relabelled())
        page.wait_for_function(
            "() => !!document.querySelector('#rn-choices .rc-chip"
            "[data-label$=\" now\"]')", timeout=5_000)
        page.keyboard.press("Enter")
        page.wait_for_function(
            "() => { const c = document.querySelector("
            "'#rn-choices .rc-chip[data-key=\"B\"]');"
            " return !!c && c.getAttribute('aria-pressed') === 'true'; }",
            timeout=5_000)
    finally:
        ctx.close()
    assert not errors, errors[:3]


def test_ascii():
    raw = pathlib.Path(__file__).read_bytes()
    assert all(b < 128 for b in raw), "non-ASCII byte in test file"
    assert b"\r" not in raw
