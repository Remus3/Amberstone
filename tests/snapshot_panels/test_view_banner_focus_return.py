"""
tests/snapshot_panels/test_view_banner_focus_return.py
S144-U-350 (s144 uiux): closing the view-switch banner while it holds
keyboard focus hands focus to the view menu trigger instead of dropping it
to <body>.

THE BANNER. web/index.html #view-banner is the auto-promotion banner
web/js/main.js `_viewBannerShow` raises while a manual view is pinned and
an urgent game phase wants the page. Its two buttons (#view-banner-accept
"Switch" and #view-banner-dismiss) both end in `_viewBannerHide`, which
adds `.hidden` (display: none). `_viewResolveAndApply` also calls
`_viewBannerHide` on every state tick and every hashchange.

THE DEFECT. MEASURED in headless Chromium under /?ui_mock=1 before the
fix: a keyboard user who pressed Enter on either banner button, or whose
focus sat on one when a state tick hid the banner, was left with
document.activeElement === <body>; the next Tab restarted at the top of
the document (the FUTURE row filed by S144-U-349).

THE FIX. `_viewBannerHide` checks, BEFORE hiding, whether the banner
holds focus; if it does it focuses #view-trigger, the header control the
banner sits beside and the one that reaches every view. It never moves
focus that is outside the banner (it runs on every tick). The browser's
focus-visible heuristic carries the modality over: a keyboard close rings
the trigger, a mouse click on dismiss focuses it without a ring.

WHAT IS MEASURED (document.activeElement and :focus-visible, never a
grep), at the 1920x920 baseline and the 923x1280 companion window:
  - Enter on dismiss: banner hidden, focus on #view-trigger, which
    matches :focus-visible;
  - Enter on Switch: banner hidden, the hash names the banner's target,
    focus on #view-trigger;
  - a hashchange (the state-tick resolve path) that hides the banner
    while dismiss holds focus: focus on #view-trigger;
  - the same resolve while focus is OUTSIDE the banner: focus unmoved;
  - a mouse click on dismiss: focus on #view-trigger, NOT :focus-visible.
"""

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

_VIEWPORTS = [(1920, 920), (923, 1280)]
_IDS = [f"{w}x{h}" for w, h in _VIEWPORTS]

# Raise the banner the way main.js _viewBannerShow does.
_RAISE = """(target) => {
  document.getElementById('view-banner-text').textContent =
    'Game in progress - switch to Active Match?';
  document.getElementById('view-banner-accept').dataset.target = target;
  document.getElementById('view-banner').classList.remove('hidden');
  return true;
}"""

_STATE = """() => {
  const a = document.activeElement;
  return {
    hidden: document.getElementById('view-banner').classList.contains('hidden'),
    active: a ? (a.id || a.tagName) : null,
    fv: !!a && a.matches(':focus-visible'),
    hash: location.hash,
  };
}"""

# The state-tick resolve path: _viewResolveAndApply listens on hashchange
# and, with #home pinned and no urgent auto target, calls _viewBannerHide.
_MARK_OUTSIDE = """() => {
  const banner = document.getElementById('view-banner');
  const b = [...document.querySelectorAll('button[id]')].find((e) =>
    !banner.contains(e) && e.id !== 'view-trigger' && !e.disabled
    && e.getClientRects().length > 0);
  b.setAttribute('data-s144u350-outside', '');
  return b.id;
}"""

_RESOLVE = "() => { window.dispatchEvent(new HashChangeEvent('hashchange')); return true; }"


def _open(pw_browser, mock_server, vp):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(ignore_https_errors=True, viewport={"width": vp[0], "height": vp[1]})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.goto(
        mock_server.url + "/?ui_mock=1&mode=sr#home",
        wait_until="domcontentloaded",
        timeout=15_000,
    )
    page.wait_for_function(
        "() => !!document.getElementById('view-banner-dismiss') && !!document.body.dataset.uiMock",
        timeout=12_000,
    )
    page.add_style_tag(content="*, *::before, *::after { transition: none !important; animation: none !important; }")
    page.evaluate("document.body.classList.remove('cursor-hidden')")
    return ctx, page, errors


def _raise(page, target="home"):
    page.evaluate(_RAISE, target)
    page.wait_for_selector("#view-banner-dismiss", state="visible", timeout=5_000)


def _key_focus(page, sel):
    # Keyboard modality, pointer parked off the banner.
    page.mouse.move(2, 600)
    page.keyboard.press("Shift")
    page.focus(sel)


@pytest.mark.parametrize("vp", _VIEWPORTS, ids=_IDS)
def test_enter_on_dismiss_returns_focus_to_view_trigger(vp, mock_server, pw_browser):
    ctx, page, errors = _open(pw_browser, mock_server, vp)
    try:
        assert page.evaluate("getComputedStyle(document.getElementById('view-trigger')).display") != "none"
        _raise(page)
        _key_focus(page, "#view-banner-dismiss")
        pre = page.evaluate(_STATE)
        page.keyboard.press("Enter")
        page.wait_for_timeout(50)
        st = page.evaluate(_STATE)
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    assert pre["active"] == "view-banner-dismiss" and pre["fv"], f"premise: dismiss keyboard-focused: {pre}"
    assert st["hidden"], f"Enter on dismiss did not hide the banner: {st}"
    assert st["active"] == "view-trigger", f"focus fell to {st['active']} after a keyboard dismiss"
    assert st["fv"], f"the view trigger took focus without a keyboard ring: {st}"


@pytest.mark.parametrize("vp", _VIEWPORTS, ids=_IDS)
def test_enter_on_switch_returns_focus_to_view_trigger(vp, mock_server, pw_browser):
    ctx, page, errors = _open(pw_browser, mock_server, vp)
    try:
        _raise(page, "settings")
        _key_focus(page, "#view-banner-accept")
        page.keyboard.press("Enter")
        page.wait_for_timeout(50)
        st = page.evaluate(_STATE)
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    assert st["hidden"], f"Enter on Switch did not hide the banner: {st}"
    assert st["hash"] == "#settings", f"Switch did not route to its target: {st}"
    assert st["active"] == "view-trigger", f"focus fell to {st['active']} after a keyboard Switch"


@pytest.mark.parametrize("vp", _VIEWPORTS, ids=_IDS)
def test_tick_hide_with_focus_inside_returns_focus(vp, mock_server, pw_browser):
    ctx, page, errors = _open(pw_browser, mock_server, vp)
    try:
        _raise(page)
        _key_focus(page, "#view-banner-dismiss")
        page.evaluate(_RESOLVE)
        page.wait_for_timeout(50)
        st = page.evaluate(_STATE)
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    assert st["hidden"], f"premise: the resolve path hides the banner on #home: {st}"
    assert st["active"] == "view-trigger", f"focus fell to {st['active']} when a tick hid the banner"


@pytest.mark.parametrize("vp", _VIEWPORTS, ids=_IDS)
def test_tick_hide_never_moves_focus_outside_the_banner(vp, mock_server, pw_browser):
    ctx, page, errors = _open(pw_browser, mock_server, vp)
    try:
        # A rendered, enabled button outside the banner and not the trigger.
        _raise(page)
        page.evaluate(_MARK_OUTSIDE)
        _key_focus(page, "[data-s144u350-outside]")
        pre = page.evaluate(_STATE)
        page.evaluate(_RESOLVE)
        page.wait_for_timeout(50)
        st = page.evaluate(_STATE)
        # And with the banner already hidden (the every-tick case).
        page.evaluate(_RESOLVE)
        page.wait_for_timeout(50)
        st2 = page.evaluate(_STATE)
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    outside = pre["active"]
    assert outside not in ("BODY", "view-trigger", None) and pre["fv"], f"premise: focus outside the banner: {pre}"
    assert st["hidden"], f"premise: the resolve path hides the banner: {st}"
    assert st["active"] == outside, f"a banner hide stole focus from outside it: {st}"
    assert st2["active"] == outside, f"a no-op hide stole focus: {st2}"


@pytest.mark.parametrize("vp", _VIEWPORTS, ids=_IDS)
def test_mouse_dismiss_focuses_trigger_without_a_ring(vp, mock_server, pw_browser):
    ctx, page, errors = _open(pw_browser, mock_server, vp)
    try:
        _raise(page)
        page.click("#view-banner-dismiss")
        page.wait_for_timeout(50)
        st = page.evaluate(_STATE)
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    assert st["hidden"], f"a dismiss click did not hide the banner: {st}"
    assert st["active"] == "view-trigger", f"focus fell to {st['active']} after a mouse dismiss"
    assert not st["fv"], f"a mouse dismiss rang the view trigger: {st}"
