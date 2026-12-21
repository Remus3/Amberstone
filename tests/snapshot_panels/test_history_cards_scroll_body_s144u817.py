"""
tests/snapshot_panels/test_history_cards_scroll_body_s144u817.py
S144-U-817 (s144 lane uiux, cycle 763): a History card is never a scroll box
of its own; its content scrolls in an inner .history-card-body, so the gold
corner brackets sit on a box that neither clips nor scrolls them.

MEASURED before the fix (headless Chromium, snapshot harness mock server,
?ui_mock=1#history, at 1920x920, 1920x1080 and 1440x900): each of the three
.history-card boxes (SESSIONS / SELECTED SESSION / ALL GAMES) was its own
overflow:auto scroll box, and each held 1 px of overflow in BOTH axes
(season card scrollHeight 305 / clientHeight 304, scrollWidth 534 /
clientWidth 533). The content fitted; the overflow was the ::after corner
bracket, an absolute box at bottom:-1px / right:-1px, which reaches 1 px
past the padding box of the box that scrolls. Three effects of one cause:
  - the ALL GAMES card holds no control, so Chromium made it a Tab stop
    with no name (the cycle 762 keyboard walk found it);
  - a classic-scrollbar host (Windows) paints a 1 px scroll on every card;
  - the brackets were children of the scroll box, so the box clipped their
    outer pixel at its padding edge (a 1 px L inside the border, not the
    designed 2 px L over it) and, under a session list taller than the
    540 px cap, the bottom-right bracket scrolled up with the rows.

Fix: web/index.html wraps each card's content in a .history-card-body;
web/css/panels/header.css moves the card's padding, overflow and the
540 px cap's scroll into that body (the card is a flex column that keeps
max-height: 540px and overflow: visible). The brackets stay on the card.
Content positions are unchanged: the body's padding is the card's old one.

Pinned at 1920x920, 1920x1080, 1440x900 and the 923x1280 companion width:
  - every .history-card computes overflow visible and holds exactly one
    .history-card-body, which computes overflow-y auto;
  - no card body holds any overflow under the fixture (the 1 px is gone);
  - the corner brackets still compute 2 px --accent strokes at -1 px;
  - 40 Tab presses from the top never focus a card or a card body;
  - a session list padded to 40 rows scrolls inside its body, the card
    stays inside 540 px, and the card itself never scrolls.
Values come from the ui_mock History fixture (synthetic; no real game id,
match id, puuid or Riot ID).
"""
import pytest

from tests.snapshot_panels.conftest import _WS_STUB

_SHEET = "*, *::before, *::after { transition: none !important; }"

_VIEWPORTS = (
    {"width": 1920, "height": 920},
    {"width": 1920, "height": 1080},
    {"width": 1440, "height": 900},
    {"width": 923, "height": 1280},
)

_MEASURE = """async () => {
  await document.fonts.ready;
  return [...document.querySelectorAll('#view-history .history-grid .history-card')].map((c) => {
    const cs = getComputedStyle(c);
    const bodies = [...c.children].filter((k) => k.classList.contains('history-card-body'));
    const b = bodies[0] || null;
    const bs = b ? getComputedStyle(b) : null;
    const af = getComputedStyle(c, '::after');
    const bf = getComputedStyle(c, '::before');
    return {
      cls: c.className,
      ovx: cs.overflowX, ovy: cs.overflowY,
      bodies: bodies.length,
      bovy: bs ? bs.overflowY : null,
      dy: b ? b.scrollHeight - b.clientHeight : null,
      dx: b ? b.scrollWidth - b.clientWidth : null,
      cardH: c.getBoundingClientRect().height,
      after: [af.position, af.bottom, af.right, af.borderRightWidth,
              af.borderBottomWidth, af.borderRightColor],
      before: [bf.position, bf.top, bf.left, bf.borderTopWidth,
               bf.borderLeftWidth, bf.borderTopColor],
      accent: getComputedStyle(document.documentElement)
        .getPropertyValue('--accent').trim(),
    };
  });
}"""


def _open(mock_server, pw_browser, vp):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport=vp)
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.goto(mock_server.url + "/?ui_mock=1#history",
              wait_until="domcontentloaded", timeout=15_000)
    page.wait_for_function(
        "(() => { const n = document.getElementById('history-session-count');"
        " const w = document.getElementById('history-season-wr');"
        " return !!(n && n.textContent.trim() !== '-'"
        " && document.querySelector('#history-session-list .history-session-row')"
        " && w && w.textContent.indexOf('%') >= 0); })()",
        timeout=10_000,
    )
    page.add_style_tag(content=_SHEET)
    return ctx, page, errors


def _resolved(page, css_color):
    return page.evaluate(
        "(c) => { const d = document.createElement('div'); d.style.color = c;"
        " document.body.appendChild(d); const v = getComputedStyle(d).color;"
        " d.remove(); return v; }",
        css_color,
    )


@pytest.mark.parametrize("vp", _VIEWPORTS, ids=lambda v: f"{v['width']}x{v['height']}")
def test_history_cards_scroll_in_a_body_with_no_overflow(mock_server, pw_browser, vp):
    ctx, page, errors = _open(mock_server, pw_browser, vp)
    try:
        cards = page.evaluate(_MEASURE)
        accent = _resolved(page, "var(--accent)")
    finally:
        ctx.close()
    assert len(cards) == 3, cards
    names = sorted(c["cls"] for c in cards)
    assert names == sorted([
        "history-card history-card-sessions",
        "history-card history-card-detail",
        "history-card history-card-season",
    ]), names
    for c in cards:
        tag = f"{vp['width']}x{vp['height']} {c['cls']}"
        assert (c["ovx"], c["ovy"]) == ("visible", "visible"), (
            f"{tag}: the card is a scroll box again ({c['ovx']}/{c['ovy']}), "
            "so it clips its own corner brackets")
        assert c["bodies"] == 1, f"{tag}: {c['bodies']} .history-card-body children"
        assert c["bovy"] == "auto", f"{tag}: body overflow-y {c['bovy']}"
        assert c["dy"] <= 0 and c["dx"] <= 0, (
            f"{tag}: the card body overflows by {c['dx']} x {c['dy']} px")
        assert c["cardH"] <= 540.5, f"{tag}: card {c['cardH']} px tall, cap 540"
        assert c["after"][:5] == ["absolute", "-1px", "-1px", "2px", "2px"], (
            f"{tag}: bottom-right bracket {c['after']}")
        assert c["before"][:5] == ["absolute", "-1px", "-1px", "2px", "2px"], (
            f"{tag}: top-left bracket {c['before']}")
        assert c["after"][5] == accent and c["before"][5] == accent, (
            f"{tag}: bracket colour {c['after'][5]} / {c['before'][5]}, "
            f"--accent resolves to {accent}")
    assert not errors, errors[:3]


def test_no_history_card_or_body_is_a_tab_stop(mock_server, pw_browser):
    ctx, page, errors = _open(mock_server, pw_browser, {"width": 1920, "height": 920})
    try:
        page.evaluate("() => { document.activeElement && document.activeElement.blur();"
                      " window.scrollTo(0, 0); }")
        stops = []
        for _ in range(40):
            page.keyboard.press("Tab")
            stops.append(page.evaluate(
                "() => { const a = document.activeElement;"
                " return a ? [a.tagName, a.className || '', a.id || ''] : null; }"))
    finally:
        ctx.close()
    # The walk must reach the History controls, or it proves nothing.
    reached = [s for s in stops if s and s[0] == "BUTTON"]
    assert len(reached) >= 5, stops
    bad = [s for s in stops if s and ("history-card" in s[1])]
    assert not bad, f"a History card or card body took a Tab stop: {bad}"
    assert not errors, errors[:3]


def test_long_session_list_scrolls_inside_the_body(mock_server, pw_browser):
    ctx, page, errors = _open(mock_server, pw_browser, {"width": 1920, "height": 920})
    try:
        out = page.evaluate("""() => {
          const ul = document.getElementById('history-session-list');
          const row = ul.querySelector('.history-session-row');
          while (ul.children.length < 40) ul.appendChild(row.cloneNode(true));
          const card = ul.closest('.history-card');
          const body = ul.closest('.history-card-body');
          body.scrollTop = body.scrollHeight;
          return {
            inBody: !!body && body.parentElement === card,
            bodyScroll: body.scrollHeight - body.clientHeight,
            bodyTop: body.scrollTop,
            cardScroll: card.scrollTop,
            cardH: card.getBoundingClientRect().height,
            cardOvy: getComputedStyle(card).overflowY,
          };
        }""")
    finally:
        ctx.close()
    assert out["inBody"], out
    assert out["bodyScroll"] > 0 and out["bodyTop"] > 0, (
        f"40 session rows do not scroll inside the card body: {out}")
    assert out["cardScroll"] == 0 and out["cardOvy"] == "visible", out
    assert out["cardH"] <= 540.5, out
    assert not errors, errors[:3]
