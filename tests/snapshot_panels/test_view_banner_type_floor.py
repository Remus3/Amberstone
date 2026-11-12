"""
tests/snapshot_panels/test_view_banner_type_floor.py
S144-U-355 (s144 uiux): the view-switch banner's sentence and its Switch
label are set on the v2.1 type floor and still read on one line.

THE BANNER. web/index.html #view-banner is the auto-promotion banner
web/js/main.js `_viewBannerShow` raises while a manual view is pinned and an
urgent game phase wants the page. `_viewResolveAndApply` writes one of two
leads plus the target's VIEW_LABELS name (web/js/lib/state.js):
  "Game in progress - switch to <label>?"
  "Champ Select active - switch to <label>?"   (lobby / champ-select)
for the four urgent targets (`_viewIsUrgent`): lobby, champ-select,
active-match, last-match.

THE DEFECT (S144-U-349 FUTURE (1)). web/css/panels/header.css set the
banner sentence at a raw 14px (`.view-banner`) and the Switch label at a raw
13px (`.view-banner-accept`), both under the 16px --fs-xs floor of
docs/UI_SCALE_SPEC_V2.md v2.1 (web/css/tokens.css), on the one surface that
asks the operator to act during a game.

THE FIX. Both take var(--fs-xs). The banner is position: fixed at left: 50%
with width: auto, so its shrink-to-fit width is capped at HALF the viewport
(the right half from its left edge); the sentence must still fit on one line
at the 923px companion window, so the banner keeps its content on one line
and its width is its content's.

WHAT IS MEASURED (computed values, never a grep), every theme, at the
1920x920 baseline and the 923x1280 companion window, for the longest
sentence each lead can write (the four urgent targets): the sentence and
the Switch label compute >= the resolved --fs-xs; each renders as ONE line
box; the banner stays inside the viewport and <= 56px tall; both buttons
stay >= --hit-min tall (S144-U-349's floor is not traded away).
"""

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

_THEMES = ["hextech", "terminal", "ember", "bloodmoon", "moonlit", "arcane"]
_VIEWPORTS = [(1920, 920), (923, 1280)]
_IDS = [f"{w}x{h}" for w, h in _VIEWPORTS]

# Every sentence _viewResolveAndApply can write (VIEW_LABELS names).
_TEXTS = [
    "Champ Select active - switch to Pre-Game Lobby?",
    "Champ Select active - switch to Champ Select?",
    "Game in progress - switch to Active Match?",
    "Game in progress - switch to Post Game Review?",
]

_MEASURE = r"""(text) => {
  document.getElementById('view-banner-text').textContent = text;
  document.getElementById('view-banner-accept').dataset.target = 'active-match';
  document.getElementById('view-banner').classList.remove('hidden');
  const px = (v) => {
    const p = document.createElement('div');
    p.style.position = 'absolute';
    p.style.height = v;
    document.body.appendChild(p);
    const h = p.getBoundingClientRect().height;
    p.remove();
    return h;
  };
  const lines = (el) => {
    const r = document.createRange();
    r.selectNodeContents(el);
    const tops = new Set();
    for (const rc of r.getClientRects()) {
      if (rc.width > 0) tops.add(Math.round(rc.top));
    }
    return tops.size;
  };
  const banner = document.getElementById('view-banner');
  const t = document.getElementById('view-banner-text');
  const a = document.getElementById('view-banner-accept');
  const d = document.getElementById('view-banner-dismiss');
  const br = banner.getBoundingClientRect();
  return {
    fsXs: px('var(--fs-xs)'), hitMin: px('var(--hit-min)'),
    textFs: parseFloat(getComputedStyle(t).fontSize),
    acceptFs: parseFloat(getComputedStyle(a).fontSize),
    textLines: lines(t), acceptLines: lines(a),
    acceptH: a.getBoundingClientRect().height,
    dismissH: d.getBoundingClientRect().height,
    banner: {left: br.left, right: br.right, top: br.top, bottom: br.bottom,
             h: br.height},
    vw: innerWidth, vh: innerHeight,
  };
}"""


@pytest.mark.parametrize("vp", _VIEWPORTS, ids=_IDS)
@pytest.mark.parametrize("theme", _THEMES)
def test_view_banner_text_is_on_the_type_floor_and_one_line(theme, vp, mock_server, pw_browser):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(ignore_https_errors=True, viewport={"width": vp[0], "height": vp[1]})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    try:
        page.goto(
            mock_server.url + f"/?ui_mock=1&mode=sr&theme={theme}#home",
            wait_until="domcontentloaded",
            timeout=15_000,
        )
        page.wait_for_function(
            "() => !!document.getElementById('view-banner-accept') && !!document.body.dataset.uiMock",
            timeout=12_000,
        )
        assert page.evaluate("document.documentElement.dataset.theme || 'hextech'") == theme, (
            f"booted on the wrong theme, not {theme}"
        )
        page.add_style_tag(
            content="*, *::before, *::after { transition: none !important; animation: none !important; }"
        )
        page.evaluate("document.fonts.ready.then(() => true)")
        rows = [(text, page.evaluate(_MEASURE, text)) for text in _TEXTS]
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]

    for text, m in rows:
        assert m["fsXs"] >= 16, f"premise: --fs-xs resolved to {m['fsXs']}"
        assert m["textFs"] >= m["fsXs"] - 0.01, (
            f"banner sentence is {m['textFs']}px, under --fs-xs {m['fsXs']}: {text!r}"
        )
        assert m["acceptFs"] >= m["fsXs"] - 0.01, f"Switch label is {m['acceptFs']}px, under --fs-xs {m['fsXs']}"
        assert m["textLines"] == 1, f"banner sentence wraps to {m['textLines']} lines at {vp}: {text!r} {m}"
        assert m["acceptLines"] == 1, f"Switch label wraps to {m['acceptLines']} lines at {vp}"
        b = m["banner"]
        assert b["left"] >= 0 and b["right"] <= m["vw"], f"banner leaves the viewport at {vp}: {text!r} {b}"
        assert b["h"] <= 56, f"banner grew to {b['h']}px at {vp}: {text!r}"
        assert m["acceptH"] >= m["hitMin"] - 0.5, f"Switch is {m['acceptH']}px tall, under --hit-min"
        assert m["dismissH"] >= m["hitMin"] - 0.5, f"dismiss is {m['dismissH']}px tall, under --hit-min"
