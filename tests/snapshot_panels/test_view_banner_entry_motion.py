"""
tests/snapshot_panels/test_view_banner_entry_motion.py
S144-U-357 (s144 uiux): the view-switch banner's entry motion never carries
it over the header, and a reduced-motion user gets no entry motion at all.

THE BANNER. web/index.html #view-banner is the auto-promotion banner
web/js/main.js `_viewBannerShow` raises while a manual view is pinned and an
urgent game phase wants the page. Since S144-U-356 it rests 8px under
.header-row-1 (3px under the header's bottom edge), over page content.

THE DEFECT (S144-U-356 NICE-TO-HAVE). web/css/panels/header.css ran the
250ms `bannerSlide` entry from transform translate(-50%, -20px), opacity 0,
so for its first frames the banner box sat up to 17px OVER the header's
bottom edge - over whatever header pills lie under its x span - and an
opacity-0 box still takes clicks. And the slide had no
prefers-reduced-motion branch: the house rule (web/css/tokens.css, RC2 D2)
replaces motion with a static hold for users who minimise motion.

THE FIX. `bannerSlide` no longer moves the box: it reveals it top-down with
clip-path (inset 100% from the bottom to none, the shadow's reach kept on
the last frame so the hand-off to the rest state draws nothing new) while
the opacity fades in, so every frame's box is the rest box. Under
prefers-reduced-motion: reduce the banner takes animation: none and simply
appears in place.

WHAT IS MEASURED (geometry, hit tests and the Web Animations API, never a
grep), at 1920x920 and 923x1280 on Home and Active Match: the banner has its
entry animation (the premise); paused at 0, 50, 100, 150, 200 and 249 ms its
border box top is at or below the header's bottom and its left / right stay
put; and at each sampled time every rendered .header-row-1 child is the
topmost element at its own centre (nothing of the banner takes its clicks).
Under reduced motion the banner runs no animation and rests at the same
place.
"""

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

_VIEWPORTS = [(1920, 920), (923, 1280)]
_IDS = [f"{w}x{h}" for w, h in _VIEWPORTS]
_VIEWS = ["home", "active-match"]
_TIMES = [0, 50, 100, 150, 200, 249]

# The longest sentence _viewResolveAndApply writes (VIEW_LABELS names).
_TEXT = "Game in progress - switch to Post Game Review?"

_SHOW = r"""(text) => {
  document.getElementById('view-banner-text').textContent = text;
  document.getElementById('view-banner-accept').dataset.target = 'last-match';
  document.getElementById('view-banner').classList.remove('hidden');
  return true;
}"""

_FRAMES = r"""(times) => {
  const banner = document.getElementById('view-banner');
  const header = document.querySelector('body > header');
  const anims = banner.getAnimations();
  const out = {count: anims.length, name: getComputedStyle(banner).animationName, frames: []};
  if (!anims.length) return out;
  const a = anims[0];
  a.pause();
  const controls = [];
  for (const el of document.querySelectorAll('body > header .header-row-1 > *')) {
    if (el === banner) continue;
    const cs = getComputedStyle(el);
    if (cs.display === 'none' || cs.visibility === 'hidden') continue;
    const r = el.getBoundingClientRect();
    if (!r.width || !r.height) continue;
    controls.push(el);
  }
  for (const t of times) {
    a.currentTime = t;
    const br = banner.getBoundingClientRect();
    const hb = header.getBoundingClientRect().bottom;
    const stolen = [];
    for (const el of controls) {
      const r = el.getBoundingClientRect();
      const hit = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
      if (hit && banner.contains(hit)) stolen.push(el.id || el.className);
    }
    out.frames.push({t, top: br.top, left: br.left, right: br.right, headerBottom: hb, stolen});
  }
  a.finish();
  const rest = banner.getBoundingClientRect();
  out.rest = {top: rest.top, left: rest.left, right: rest.right};
  out.controls = controls.map((el) => el.id || el.className);
  return out;
}"""


def _open(pw_browser, mock_server, view, vp, reduced=False):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(
        ignore_https_errors=True,
        viewport={"width": vp[0], "height": vp[1]},
        reduced_motion="reduce" if reduced else "no-preference",
    )
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.goto(
        mock_server.url + f"/?ui_mock=1&mode=sr#{view}",
        wait_until="domcontentloaded",
        timeout=15_000,
    )
    page.wait_for_function(
        "() => !!document.getElementById('view-banner-accept') && !!document.body.dataset.uiMock",
        timeout=12_000,
    )
    page.wait_for_function(f"() => document.body.dataset.view === '{view}'", timeout=12_000)
    page.evaluate("document.fonts.ready.then(() => true)")
    return ctx, page, errors


@pytest.mark.parametrize("vp", _VIEWPORTS, ids=_IDS)
@pytest.mark.parametrize("view", _VIEWS)
def test_view_banner_entry_never_crosses_the_header(view, vp, mock_server, pw_browser):
    ctx, page, errors = _open(pw_browser, mock_server, view, vp)
    try:
        page.evaluate(_SHOW, _TEXT)
        m = page.evaluate(_FRAMES, _TIMES)
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]

    assert m["count"] >= 1 and m["name"] == "bannerSlide", f"premise: no bannerSlide entry at {vp} on {view}: {m}"
    assert "view-trigger" in m["controls"], f"premise: #view-trigger not rendered at {vp} on {view}: {m}"
    rest = m["rest"]
    for f in m["frames"]:
        assert f["top"] >= f["headerBottom"] - 0.5, (
            f"banner top {f['top']} is above the header bottom {f['headerBottom']} at {f['t']}ms, {vp} on {view}"
        )
        assert abs(f["left"] - rest["left"]) < 0.5 and abs(f["right"] - rest["right"]) < 0.5, (
            f"banner box moves sideways at {f['t']}ms, {vp} on {view}: {f} rest={rest}"
        )
        assert not f["stolen"], f"banner takes the clicks of {f['stolen']} at {f['t']}ms, {vp} on {view}"


@pytest.mark.parametrize("view", _VIEWS)
def test_view_banner_reduced_motion_appears_in_place(view, mock_server, pw_browser):
    ctx, page, errors = _open(pw_browser, mock_server, view, (1920, 920), reduced=True)
    try:
        page.evaluate(_SHOW, _TEXT)
        m = page.evaluate(
            r"""() => {
              const b = document.getElementById('view-banner');
              const h = document.querySelector('body > header').getBoundingClientRect();
              const r = b.getBoundingClientRect();
              const cs = getComputedStyle(b);
              return {count: b.getAnimations().length, name: cs.animationName,
                      display: cs.display, opacity: cs.opacity,
                      top: r.top, headerBottom: h.bottom};
            }"""
        )
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    assert m["display"] == "flex", f"premise: the banner is not shown on {view}: {m}"
    assert m["count"] == 0 and m["name"] == "none", f"reduced motion still animates the banner on {view}: {m}"
    assert m["opacity"] == "1", f"reduced-motion banner is not fully opaque on {view}: {m}"
    assert m["top"] >= m["headerBottom"] - 0.5, f"reduced-motion banner sits over the header on {view}: {m}"
