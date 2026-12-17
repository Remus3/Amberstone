"""
tests/snapshot_panels/test_tooltip_focus_shown_s144u849.py
The app tooltip shows for keyboard focus, not only for a mouse hover
(session 144, lane uiux, S144-U-849).

THE DEFECT. MEASURED headless on the prior tree (?ui_mock=1&mode=sr,
1920x920): the app tooltip (web/js/main.js initTooltips) listened to
mouseover / mouseout only. Every focusable control whose explanation lives
in its title / data-tt (or in an ancestor's, like a Settings toggle row's
label) explained itself to a mouse and never to a sighted keyboard user.
A probe of six mock views counted 69 such visible focus stops (the footer
Voice toggle counted once per view): Lobby 49 ("Click to edit tag",
"Promote to leader", "Auto-accept ready check when match found"),
Settings 10, Post Game Review 4, Home 4, Active Match 1, History 1.
Focusing any of them painted no tooltip.

THE FIX. initTooltips gains a focus path: a focusin on a control that
matches :focus-visible shows the tooltip of the nearest [title] /
[data-tt] / [data-tt-html] at or above it, anchored under the control
(above it when there is no room below), never at the stale cursor. A
focusout, Escape, or a click hides it. The focus path READS the title and
never strips it: a native title can be a control's accessible name or
description, and a screen-reader user tabbing through must keep it.

WHAT IS MEASURED (headless Chromium, 1920x920, the design baseline):
  - a keyboard focus on a data-tt button (Lobby Accept), a data-tt select
    (Post Game Review rank tier), a checkbox whose words sit on its label
    (Settings auto-push runes) and a title button (footer Voice) shows the
    tooltip with that control's own words, below the control and inside
    the viewport, at or above the 16 px floor;
  - the Voice button keeps its title attribute after the focus tooltip;
  - Escape hides the tooltip and keeps focus on the control;
  - moving focus off the control hides the tooltip;
  - CONTROL: a focus that does not match :focus-visible (after a mouse
    click) shows no tooltip, so a mouse user is not given a second one;
  - a mouse hover still shows the tooltip as before;
  - no page error and no horizontal overflow.
"""
import pytest

from tests.snapshot_panels.conftest import _WS_STUB

_READ = """(sel) => {
  const t = document.querySelector('.app-tooltip');
  const c = document.querySelector(sel);
  const cr = c.getBoundingClientRect();
  const tr = t.getBoundingClientRect();
  return {
    shown: t.classList.contains('show'),
    text: t.textContent,
    font: parseFloat(getComputedStyle(t).fontSize),
    tip: { left: tr.left, top: tr.top, right: tr.right, bottom: tr.bottom },
    ctrl: { left: cr.left, top: cr.top, right: cr.right, bottom: cr.bottom },
    vw: innerWidth, vh: innerHeight,
    focused: document.activeElement === c,
    fv: c.matches(':focus-visible'),
    title: c.getAttribute('title'),
    sw: document.documentElement.scrollWidth,
  };
}"""

_WORDS_JS = """(sel) => {
  const a = document.querySelector(sel)
    .closest('[title],[data-tt],[data-tt-html]');
  return a.getAttribute('title') || a.getAttribute('data-tt') || '';
}"""

# (case id, hash, control selector, js run first to reveal it)
_CASES = (
    ("lobby_accept", "#lobby", "#lv-auto-accept", None),
    ("pgr_rank_select", "#last-match", "#lm-rank-select",
     "document.getElementById('lm-rank-select').scrollIntoView()"),
    ("settings_label_row", "#settings", "#set-push-runes", None),
    ("footer_voice_title", "#lobby", "#voice-toggle", None),
)


def _norm(s):
    return " ".join((s or "").split())


def _open(mock_server, pw_browser, hash_):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(
        ignore_https_errors=True, viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.goto(mock_server.url + "/?ui_mock=1&mode=sr" + hash_,
              wait_until="domcontentloaded", timeout=15_000)
    return ctx, page, errors


def _wait_ctrl(page, sel, reveal):
    page.wait_for_function(
        "(s) => { const e = document.querySelector(s);"
        " return e && e.getBoundingClientRect().width > 0; }",
        arg=sel, timeout=10_000)
    if reveal:
        page.evaluate(reveal)


def _keyboard_focus(page, sel):
    # A key press makes the next script focus a keyboard focus, so it
    # matches :focus-visible exactly as a Tab stop would.
    page.keyboard.press("Shift")
    page.locator(sel).focus()


@pytest.mark.parametrize("case", _CASES, ids=[c[0] for c in _CASES])
def test_keyboard_focus_shows_the_controls_tooltip(
        mock_server, pw_browser, case):
    _cid, hash_, sel, reveal = case
    ctx, page, errors = _open(mock_server, pw_browser, hash_)
    try:
        _wait_ctrl(page, sel, reveal)
        words = page.evaluate(_WORDS_JS, sel)
        title_before = page.locator(sel).get_attribute("title")
        assert _norm(words), (sel, "the control carries no tooltip words")
        if _cid.endswith("_title"):
            # Anchor: the title case really carries a native title.
            assert title_before, (sel, "no native title to keep")
        _keyboard_focus(page, sel)
        page.wait_for_function(
            "document.querySelector('.app-tooltip.show')", timeout=5_000)
        page.wait_for_timeout(100)  # one frame for placement
        r = page.evaluate(_READ, sel)
        assert r["focused"] and r["fv"], r
        assert r["shown"], r
        assert _norm(r["text"]) == _norm(words), (r["text"], words)
        # Anchored to the control, not the stale cursor at (0, 0).
        tip, ctrl = r["tip"], r["ctrl"]
        assert tip["top"] >= ctrl["bottom"] or tip["bottom"] <= ctrl["top"], r
        assert abs(tip["left"] - ctrl["left"]) <= 2 or \
            tip["right"] >= r["vw"] - 8, r
        assert tip["left"] >= 0 and tip["top"] >= 0, r
        assert tip["right"] <= r["vw"] and tip["bottom"] <= r["vh"], r
        assert r["font"] >= 16, r
        # The focus path never strips a native title.
        assert r["title"] == title_before, (r["title"], title_before)
        assert r["sw"] <= r["vw"], r

        # Escape hides the tip; focus stays.
        page.keyboard.press("Escape")
        page.wait_for_timeout(200)
        r2 = page.evaluate(_READ, sel)
        assert not r2["shown"] and r2["focused"], r2

        # Re-show (a focus() on the already-focused control fires no
        # focusin, so leave it first), then moving focus off hides it.
        page.evaluate("document.activeElement.blur()")
        _keyboard_focus(page, sel)
        page.wait_for_function(
            "document.querySelector('.app-tooltip.show')", timeout=5_000)
        page.evaluate("document.activeElement.blur()")
        page.wait_for_timeout(250)
        r3 = page.evaluate(_READ, sel)
        assert not r3["shown"] and not r3["focused"], r3
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]


def test_a_focus_that_is_not_focus_visible_shows_no_tooltip(
        mock_server, pw_browser):
    sel = "#lv-auto-accept"
    ctx, page, errors = _open(mock_server, pw_browser, "#lobby")
    try:
        _wait_ctrl(page, sel, None)
        # A mouse focus last: a real click focuses a plain probe button
        # (no tooltip words, added by the test only), so the next script
        # focus does not match :focus-visible and the focus path must
        # stay quiet.
        page.evaluate(
            "() => { const b = document.createElement('button');"
            " b.id = 'u849-probe'; b.textContent = 'probe';"
            " b.style.cssText = 'position:fixed;left:4px;top:860px;"
            "z-index:20000'; document.body.appendChild(b); }")
        page.mouse.click(20, 870)
        page.wait_for_function(
            "document.activeElement && "
            "document.activeElement.id === 'u849-probe'", timeout=5_000)
        page.locator(sel).focus()
        page.wait_for_timeout(300)
        r = page.evaluate(_READ, sel)
        assert r["focused"], r
        assert not r["fv"], r  # anchor: the control really is the mouse case
        assert not r["shown"], r
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]


def test_a_mouse_hover_still_shows_the_tooltip_at_the_cursor(
        mock_server, pw_browser):
    sel = "#lv-auto-accept"
    ctx, page, errors = _open(mock_server, pw_browser, "#lobby")
    try:
        _wait_ctrl(page, sel, None)
        words = page.evaluate(_WORDS_JS, sel)
        box = page.locator(sel).bounding_box()
        x, y = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
        page.mouse.move(x, y)
        page.wait_for_function(
            "document.querySelector('.app-tooltip.show')", timeout=5_000)
        page.wait_for_timeout(100)
        r = page.evaluate(_READ, sel)
        assert _norm(r["text"]) == _norm(words), r
        # Below-right of the cursor, as before (not re-anchored).
        assert r["tip"]["top"] >= y and r["tip"]["left"] >= x - 1, (r, x, y)
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
