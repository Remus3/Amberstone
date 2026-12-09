"""
tests/snapshot_panels/test_settings_about_disclaimer_rm2165.py
RM-2165: the Riot Games legal disclaimer renders, readable and low-emphasis,
in the Settings view ABOUT card (`#riot-disclaimer`). The text itself is
pinned to docs/AMBERSTONE_PUBLIC_APP.md section 5 by
tests/test_riot_disclaimer_surfaces_rm2165.py; this module pins the render.

Drive path: /?ui_mock=1#settings (the same router path as
test_settings_view.py). Contract, read from the DOM and computed styles:
  - the paragraph is visible, inside the ABOUT .settings-card, not clipped
    (scrollWidth / scrollHeight fit its box) and wraps (white-space normal);
  - it reads one tier under the settings rows: --fs-sm (18px) in --text-dim,
    normal weight, and it carries no control (no hit target to size);
  - it is plain text to the accessibility tree (a <p>, no role or aria-hidden);
  - at the 1920x920 baseline and at 360 wide the view does not scroll
    sideways and the card stays inside the view;
  - the card sits under every other settings card at the full grid width
    (in DOM order it pushed the runtime-appended PANEL VISIBILITY card into
    the other column, measured in the s185 audit);
  - the footer stays one --hit-min (42px) row on the Settings view.
"""
import pytest

from tests.snapshot_panels.conftest import _WS_STUB

_SIZES = ((1920, 920), (360, 740))

_PROBE = """() => {
  const p = document.getElementById('riot-disclaimer');
  const card = p && p.closest('.settings-card');
  const head = card && card.querySelector('.settings-card-head');
  const view = document.getElementById('view-settings');
  const foot = document.querySelector('body > footer');
  const cs = p ? getComputedStyle(p) : null;
  const rootCs = getComputedStyle(document.documentElement);
  const pr = p ? p.getBoundingClientRect() : null;
  const cr = card ? card.getBoundingClientRect() : null;
  const vr = view.getBoundingClientRect();
  return {
    found: !!p,
    head: head ? head.textContent.trim() : null,
    text: p ? p.textContent.replace(/\\s+/g, ' ').trim() : '',
    visible: !!p && pr.width > 0 && pr.height > 0 && cs.visibility !== 'hidden',
    fontSize: cs && cs.fontSize,
    fontWeight: cs && cs.fontWeight,
    color: cs && cs.color,
    whiteSpace: cs && cs.whiteSpace,
    textDim: rootCs.getPropertyValue('--text-dim').trim(),
    clippedX: p ? p.scrollWidth > p.clientWidth + 1 : true,
    clippedY: p ? p.scrollHeight > p.clientHeight + 1 : true,
    inCard: !!cr && pr.left >= cr.left - 1 && pr.right <= cr.right + 1
            && pr.top >= cr.top - 1 && pr.bottom <= cr.bottom + 1,
    cardInView: !!cr && cr.left >= vr.left - 1 && cr.right <= vr.right + 1,
    viewScrollsX: view.scrollWidth > view.clientWidth + 1,
    controls: p ? p.querySelectorAll('a,button,input,select,[tabindex]').length : -1,
    role: p ? p.getAttribute('role') : null,
    ariaHidden: p ? p.closest('[aria-hidden="true"]') !== null : null,
    lastAndFull: (() => {
      if (!cr) return false;
      const body = document.getElementById('settings-body').getBoundingClientRect();
      const others = [...document.querySelectorAll('#settings-body .settings-card')]
        .filter(c => c !== card && c.getBoundingClientRect().height > 0);
      const below = others.every(c => cr.top >= c.getBoundingClientRect().bottom - 1);
      return others.length > 0 && below && cr.width >= body.width - 2;
    })(),
    footerHeight: foot ? Math.round(foot.getBoundingClientRect().height) : null,
    hitMin: rootCs.getPropertyValue('--hit-min').trim(),
  };
}"""


def _rgb_of(page, css_color: str) -> str:
    return page.evaluate(
        "(c) => { const d = document.createElement('span'); d.style.color = c;"
        " document.body.appendChild(d); const v = getComputedStyle(d).color;"
        " d.remove(); return v; }",
        css_color,
    )


@pytest.mark.parametrize("size", _SIZES, ids=[str(s[0]) for s in _SIZES])
def test_settings_about_card_renders_the_disclaimer(mock_server, pw_browser, size):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(
        ignore_https_errors=True, viewport={"width": size[0], "height": size[1]}
    )
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    try:
        page.goto(mock_server.url + "/?ui_mock=1#settings", wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_function(
            "document.body.dataset.view === 'settings' && "
            "document.querySelector('#view-settings .settings-card') !== null",
            timeout=10_000,
        )
        st = page.evaluate(_PROBE)
        assert st["found"], "#riot-disclaimer missing from the Settings view"
        assert st["head"] == "ABOUT", st["head"]
        assert st["text"].startswith("Amberstone isn't endorsed by Riot Games"), st["text"]
        assert st["visible"], st
        assert st["fontSize"] == "18px", st["fontSize"]
        assert st["fontWeight"] == "400", st["fontWeight"]
        assert st["color"] == _rgb_of(page, st["textDim"]), (st["color"], st["textDim"])
        assert st["whiteSpace"] == "normal", st["whiteSpace"]
        assert not st["clippedX"] and not st["clippedY"], st
        assert st["inCard"] and st["cardInView"], st
        assert st["lastAndFull"], "ABOUT must sit under every other card at full width"
        assert not st["viewScrollsX"], st
        assert st["controls"] == 0 and st["role"] is None and not st["ariaHidden"], st
        assert st["hitMin"] == "42px" and st["footerHeight"] == 42, st
        assert not errors, errors
    finally:
        ctx.close()
