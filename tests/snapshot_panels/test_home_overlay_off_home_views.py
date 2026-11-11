"""
tests/snapshot_panels/test_home_overlay_off_home_views.py
S144-U-313 (s144 uiux): the Home panel is off screen on every view but
Home, whatever its `hidden` class says.

THE DEFECT. web/css/panels/header.css hid #home-overlay off Home with an
enumerated list, `body[data-view="<view>"] #home-overlay { display: none }`,
one selector per view. `build-insights` (in VIEW_IDS, web/js/lib/state.js)
was never added to it. The `hidden` class is the only other thing that hides
the panel, and web/js/main.js renderHomePanel REMOVES it on the Home view
whenever `_homeShouldShow` holds (state.mode === "client", no ChampSelect /
InProgress / GameStart phase: the ordinary out-of-game client case). applyView
does not re-add it on a view change; only the next state poll's
renderHomePanel does. So a live user on Home who opened Build Insights got
the whole Home panel (launcher tiles, mode tabs, RECENT cards) drawn as a
second flex: 1 column beside the Build Insights view until that poll, and
S144-U-312's applyView re-sync (aria-hidden follows the computed display)
exposed it to assistive tech in that window too.

THE FIX. The hide rule is the complement of the one view that shows the
panel, `body:not([data-view="home"]) #home-overlay { display: none }`, so a
view added to VIEW_IDS later cannot leak it either.

WHAT IS MEASURED (headless Chromium, computed values, never a grep):
  - with the `hidden` class removed (the live client-mode Home state), every
    view in VIEW_IDS except Home computes #home-overlay display:none, and
    Home itself still shows it;
  - end to end: from a shown Home, a hash navigation to #build-insights
    leaves #home-overlay display:none and aria-hidden="true" synchronously
    after the router's hashchange handler, before any state poll.
"""
import re
from pathlib import Path

from tests.snapshot_panels.conftest import _WS_STUB

ROOT = Path(__file__).resolve().parent.parent.parent


def _view_ids():
    src = (ROOT / "web" / "js" / "lib" / "state.js").read_text(
        encoding="utf-8")
    m = re.search(r"export const VIEW_IDS = \[(.*?)\];", src, re.S)
    assert m, "VIEW_IDS not found in web/js/lib/state.js"
    ids = re.findall(r'"([a-z-]+)"', m.group(1))
    # Anchor: an empty or truncated parse must not pass vacuously.
    assert "home" in ids and "build-insights" in ids and len(ids) >= 12, ids
    return ids


def _open(pw_browser, mock_server):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(
        ignore_https_errors=True, viewport={"width": 1920, "height": 920}
    )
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
        "document.body.dataset.view === 'home'", timeout=10_000
    )
    return ctx, page, errors


def _close(ctx, page, errors):
    page.close()
    ctx.close()
    assert not errors, f"JS errors: {errors[:3]}"


_DISPLAY_PER_VIEW_JS = """(views) => {
  const o = document.getElementById('home-overlay');
  const body = document.body;
  const was = body.dataset.view;
  const out = {};
  for (const v of views) {
    // The live client-mode Home state: renderHomePanel removed `hidden`.
    o.classList.remove('hidden');
    body.dataset.view = v;
    out[v] = getComputedStyle(o).display;
  }
  body.dataset.view = was;
  return out;
}"""


def test_home_panel_is_off_screen_on_every_other_view(
        mock_server, pw_browser):
    views = _view_ids()
    ctx, page, errors = _open(pw_browser, mock_server)
    try:
        disp = page.evaluate(_DISPLAY_PER_VIEW_JS, views)
        assert disp["home"] != "none", (
            f"Home must still show the panel: {disp}")
        leaks = {v: d for v, d in disp.items() if v != "home" and d != "none"}
        assert not leaks, (
            "with `hidden` removed (live client-mode Home), #home-overlay "
            f"is still drawn on these non-Home views: {leaks}")
    finally:
        _close(ctx, page, errors)


_NAV_JS = """() => new Promise((resolve) => {
  const o = document.getElementById('home-overlay');
  o.classList.remove('hidden');
  const before = getComputedStyle(o).display;
  // Registered after main.js's router listener, so it runs after applyView
  // and before any later state poll can re-add `hidden`.
  window.addEventListener('hashchange', () => {
    resolve({
      before,
      view: document.body.dataset.view,
      hiddenClass: o.classList.contains('hidden'),
      display: getComputedStyle(o).display,
      ariaHidden: o.getAttribute('aria-hidden'),
      biDisplay: getComputedStyle(
        document.getElementById('view-build-insights')).display,
    });
  }, { once: true });
  location.hash = '#build-insights';
})"""


def test_build_insights_nav_from_a_shown_home_hides_the_panel(
        mock_server, pw_browser):
    ctx, page, errors = _open(pw_browser, mock_server)
    try:
        st = page.evaluate(_NAV_JS)
        assert st["before"] != "none", st
        assert st["view"] == "build-insights", st
        # Precondition: no poll re-added `hidden` in between, so the CSS
        # rule alone is what is measured.
        assert not st["hiddenClass"], st
        assert st["biDisplay"] != "none", st
        assert st["display"] == "none", (
            "Build Insights opened from a shown Home still draws the Home "
            f"panel: {st}")
        assert st["ariaHidden"] == "true", st
    finally:
        _close(ctx, page, errors)
