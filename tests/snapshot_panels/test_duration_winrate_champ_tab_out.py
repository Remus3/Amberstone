"""
tests/snapshot_panels/test_duration_winrate_champ_tab_out.py
S144-U-409 (s144 uiux): the Build Insights Game Length champion filter
(web/js/panels/duration_winrate.js) applies a typed champion on the input's
`change` event, which fires on Enter, on a datalist pick and on blur. When
the filter it lands on is already cached, the repaint (an innerHTML swap of
the whole mount) ran INSIDE that event, while the browser was still moving
focus away from the input. MEASURED before this slice, headless Chromium:
  - clear the text and press Tab: focus on <body> (expected: ALL);
  - retype a cached champion and press Tab: focus on <body>;
  - clear the text and press Shift+Tab: focus on <body> (expected: the
    selected mode tab).
The uncached path (a fetch) already landed on ALL, because its repaint ran
after the focus move. The S144-U-404 verifier had reasoned this path might
swallow one Tab; the measurement is worse: the keyboard user is thrown to
the page top.

Contract pinned here: the filter STATE still changes in event order (so a
later ALL click or mode click wins), but a repaint with controls already on
screen never replaces them - the mode tabs, the champion input and ALL are
updated in place (same nodes), and only the chip and the tabpanel are
rebuilt - so a focus move or a click in progress is never cut off, and focus
that left the mount is never stolen back.
"""
import pytest

from tests.snapshot_panels.conftest import _WS_STUB

VIEWPORT = {"width": 1920, "height": 920}
_MOUNT = "#bi-duration-mount"
_INPUT = f"{_MOUNT} .dw-champ-input"
_CLEAR = f"{_MOUNT} [data-dw-champ-clear]"

_STATE = """() => {
  const root = document.getElementById('bi-duration-mount');
  const ae = document.activeElement;
  const inp = root.querySelector('.dw-champ-input');
  const box = root.querySelector('.dw-champ');
  return {
    focus: ae ? (ae.getAttribute('data-dw-mode')
                 || (ae.hasAttribute('data-dw-champ-clear') ? 'ALL' : '')
                 || (ae.classList.contains('dw-champ-input') ? 'INPUT' : '')
                 || ae.id || ae.tagName) : null,
    value: inp ? inp.value : null,
    filtered: !!(box && box.classList.contains('is-filtered')),
  };
}"""


@pytest.fixture
def page(mock_server, pw_browser):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(ignore_https_errors=True, viewport=VIEWPORT)
    pg = ctx.new_page()
    pg.add_init_script(_WS_STUB)
    errors: list[str] = []
    pg.on("pageerror", lambda err: errors.append(str(err)))
    pg.goto(mock_server.url + "/?ui_mock=1#build-insights",
            wait_until="domcontentloaded", timeout=15_000)
    pg.wait_for_function(
        "document.querySelector('#bi-table-mount table.bi-table') !== null",
        timeout=10_000)
    pg.click('#bi-tabs [data-bi-tab="duration"]')
    pg.wait_for_selector(f"{_MOUNT} .dw-chart", timeout=10_000)
    # The datalist is filled from CHAMPS; the filter resolves nothing
    # until it hydrates.
    pg.wait_for_function(
        "document.querySelectorAll('#dw-champ-list option').length > 0",
        timeout=10_000)
    try:
        yield pg
    finally:
        pg.close()
        ctx.close()
    assert not errors, f"JS errors: {errors[:3]}"


def _state(pg):
    return pg.evaluate(_STATE)


def _settle(pg, want):
    """Wait until the filter shows `want` (a typed champion or '')."""
    pg.wait_for_function(
        "(w) => { const b = document.querySelector('#bi-duration-mount .dw-champ');"
        " const i = document.querySelector('#bi-duration-mount .dw-champ-input');"
        " return !!b && !!i && i.value === w &&"
        " b.classList.contains('is-filtered') === (w !== ''); }",
        arg=want, timeout=10_000)
    pg.wait_for_timeout(150)  # let any deferred repaint land


def _filter_ahri_then_clear(pg):
    """Leave both the ALL and the Ahri filter cached, filter = ALL."""
    pg.focus(_INPUT)
    pg.keyboard.type("Ahri")
    pg.keyboard.press("Enter")
    _settle(pg, "Ahri")
    pg.click(_CLEAR)
    _settle(pg, "")


def test_enter_keeps_focus_on_the_input(page):
    page.focus(_INPUT)
    page.keyboard.type("Ahri")
    page.keyboard.press("Enter")
    _settle(page, "Ahri")
    assert _state(page) == {"focus": "INPUT", "value": "Ahri",
                            "filtered": True}


def test_uncached_champion_then_tab_lands_on_all(page):
    page.focus(_INPUT)
    page.keyboard.type("Jinx")
    page.keyboard.press("Tab")
    _settle(page, "Jinx")
    assert _state(page)["focus"] == "ALL"


def test_clearing_the_text_then_tab_lands_on_all(page):
    page.focus(_INPUT)
    page.keyboard.type("Ahri")
    page.keyboard.press("Enter")
    _settle(page, "Ahri")
    page.keyboard.press("Control+a")
    page.keyboard.press("Backspace")
    page.keyboard.press("Tab")  # ALL is cached: the repaint used to be sync
    _settle(page, "")
    assert _state(page) == {"focus": "ALL", "value": "", "filtered": False}


def test_cached_champion_then_tab_lands_on_all(page):
    _filter_ahri_then_clear(page)
    page.focus(_INPUT)
    page.keyboard.type("Ahri")
    page.keyboard.press("Tab")
    _settle(page, "Ahri")
    assert _state(page) == {"focus": "ALL", "value": "Ahri",
                            "filtered": True}


def test_clearing_the_text_then_shift_tab_lands_on_the_mode_tab(page):
    page.focus(_INPUT)
    page.keyboard.type("Ahri")
    page.keyboard.press("Enter")
    _settle(page, "Ahri")
    page.keyboard.press("Control+a")
    page.keyboard.press("Backspace")
    page.keyboard.press("Shift+Tab")
    _settle(page, "")
    assert _state(page)["focus"] == "aram"  # the selected (Tab-stop) mode


def test_tab_out_then_tab_again_keeps_moving_forward(page):
    """The first Tab is not swallowed: a second Tab leaves the filter."""
    _filter_ahri_then_clear(page)
    page.focus(_INPUT)
    page.keyboard.type("Ahri")
    page.keyboard.press("Tab")
    _settle(page, "Ahri")
    page.keyboard.press("Tab")
    got = _state(page)
    # where a plain Tab from ALL goes, measured on the same page
    page.focus(_CLEAR)
    page.keyboard.press("Tab")
    want = _state(page)
    assert want["focus"] not in ("INPUT", "ALL", "BODY"), want
    assert got == want, (got, want)


def test_lowercase_name_and_enter_is_spelled_canonically(page):
    page.focus(_INPUT)
    page.keyboard.type("ahri")
    page.keyboard.press("Enter")
    _settle(page, "Ahri")
    assert _state(page) == {"focus": "INPUT", "value": "Ahri",
                            "filtered": True}


def test_a_repaint_keeps_the_same_control_nodes(page):
    page.evaluate("""() => { const m = document.getElementById('bi-duration-mount');
      window.__dw = [m.querySelector('.dw-champ-input'),
        m.querySelector('[data-dw-champ-clear]'),
        m.querySelector('[data-dw-mode="sr"]'),
        m.querySelector('#bi-duration-panel')]; }""")
    page.click(f'{_MOUNT} [data-dw-mode="sr"]')
    page.wait_for_function(
        "document.querySelector('#bi-duration-mount [data-dw-mode=\"sr\"]')"
        ".getAttribute('aria-selected') === 'true'", timeout=10_000)
    got = page.evaluate("""() => { const m = document.getElementById('bi-duration-mount');
      const [inp, clr, sr, panel] = window.__dw;
      return {inp: inp === m.querySelector('.dw-champ-input'),
        clr: clr === m.querySelector('[data-dw-champ-clear]'),
        sr: sr === m.querySelector('[data-dw-mode="sr"]'),
        panel: panel === m.querySelector('#bi-duration-panel'),
        heads: m.querySelectorAll('.dw-head').length,
        panels: m.querySelectorAll('[role="tabpanel"]').length,
        lab: m.querySelector('#bi-duration-panel').getAttribute('aria-labelledby'),
        srTab: sr.tabIndex, srCls: sr.classList.contains('is-active'),
        aram: m.querySelector('[data-dw-mode="aram"]').getAttribute('aria-selected'),
        aramTab: m.querySelector('[data-dw-mode="aram"]').tabIndex}; }""")
    assert got == {"inp": True, "clr": True, "sr": True, "panel": False,
                   "heads": 1, "panels": 1, "lab": "bi-duration-tab-sr",
                   "srTab": 0, "srCls": True, "aram": "false",
                   "aramTab": -1}, got


def test_typed_champion_then_all_click_clears_the_filter(page):
    """State still changes in event order: the ALL click wins."""
    _filter_ahri_then_clear(page)
    page.focus(_INPUT)
    page.keyboard.type("Ahri")
    page.click(_CLEAR)
    _settle(page, "")
    assert _state(page) == {"focus": "ALL", "value": "", "filtered": False}


def test_typed_champion_then_mode_click_keeps_both(page):
    page.focus(_INPUT)
    page.keyboard.type("Ahri")
    page.click(f'{_MOUNT} [data-dw-mode="sr"]')
    _settle(page, "Ahri")
    page.wait_for_function(
        "document.querySelector('#bi-duration-mount [data-dw-mode=\"sr\"]')"
        ".getAttribute('aria-selected') === 'true'", timeout=10_000)
    page.wait_for_timeout(150)
    assert _state(page) == {"focus": "sr", "value": "Ahri", "filtered": True}


def test_clicking_out_of_the_panel_is_not_stolen_back(page):
    _filter_ahri_then_clear(page)
    page.focus(_INPUT)
    page.keyboard.type("Ahri")
    page.click("#bi-tab-duration")  # outside the mount
    _settle(page, "Ahri")
    assert _state(page)["focus"] == "bi-tab-duration"
