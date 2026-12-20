"""S144-U-1103: a "loading..." word scrolls with the card it stands in.

The career strip and the loadout strip of the Post Game Review draw their
"loading..." with `position: absolute`, and nothing between the word and the
page was positioned. So a review scrolled before its first answer left both
words where they were, over the text of whatever scrolled under them.

THE FIX (web/css/panels/pgr_build_wpa.css, pgr_loadout.css): while it waits,
the card is the word's containing block.

Determinism: the S144-U-1093 init script holds every answer, so each view
stays in its waiting state for the whole test.
"""
import pytest

from tests.snapshot_panels.conftest import _WS_STUB
from tests.snapshot_panels.test_home_tab_waits_for_its_summary_s144u1093 import (
    _HOLD_ONE,
)

# Every drawn "loading..." word, as [its card's name, how far the word moved,
# how far the card moved] for a scroll of 120 px. A word drawn by ::before or
# ::after has no box to read, so it must have a containing block that scrolls.
_SCROLL = """() => {
  const view = document.querySelector(
    `#view-${CSS.escape(document.body.dataset.view)}`) || document.body;
  const root = document.body.dataset.view === "home"
    ? document.getElementById("home-overlay") : view;
  const words = [];
  const pseudo = [];
  for (const el of root.querySelectorAll("*")) {
    if (!el.getClientRects().length) continue;
    if (getComputedStyle(el).visibility === "visible"
        && [...el.childNodes].some((n) =>
          n.nodeType === 3 && n.data.trim() === "loading...")) words.push(el);
    for (const part of ["::before", "::after"]) {
      const cs = getComputedStyle(el, part);
      if (cs.content === '"loading..."' && cs.position === "absolute") {
        const holds = getComputedStyle(el).position !== "static"
          ? el : el.offsetParent;
        pseudo.push([el.id || el.className, !!holds && root.contains(holds)]);
      }
    }
  }
  const y = (el) => el.getBoundingClientRect().y;
  // The box that scrolls a word in the running page, made long enough to.
  const scroller = (el) => {
    for (let p = el.parentElement; p; p = p.parentElement) {
      if (/auto|scroll/.test(getComputedStyle(p).overflowY)) return p;
    }
    return document.scrollingElement;
  };
  return { pseudo, words: words.map((el) => {
    const box = scroller(el);
    const room = document.createElement("div");
    room.style.cssText = "height: 3000px; flex: none";
    box.append(room);
    const was = [y(el), y(el.parentElement)];
    box.scrollTop += 120;
    const moved = [was[0] - y(el), was[1] - y(el.parentElement)];
    box.scrollTop -= 120;
    room.remove();
    return [el.className || el.id, ...moved];
  }) };
}"""


@pytest.mark.parametrize(("view", "least"), [
    ("last-match", 6), ("home", 0), ("session", 1), ("history", 0)])
def test_a_waiting_word_scrolls_with_its_card(
        mock_server, pw_browser, view, least):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": 1366, "height": 700})
    try:
        page = ctx.new_page()
        page.add_init_script(_WS_STUB)
        page.add_init_script(_HOLD_ONE)
        page.add_init_script("window.__hold = ['/api/'];")
        page.goto(f"{mock_server.url}/#{view}", wait_until="domcontentloaded",
                  timeout=15_000)
        page.wait_for_function(
            "(v) => document.body.dataset.view === v && window.__held() >= 1",
            arg=view, timeout=10_000)
        page.evaluate("document.fonts.ready.then(() => null)")
        got = page.evaluate(_SCROLL)
        assert len(got["words"]) >= least
        assert got["words"] or got["pseudo"], "nothing waits in this view"
        for name, word, card in got["words"]:
            assert card == pytest.approx(120, abs=0.49), (name, got)
            assert word == pytest.approx(card, abs=0.49), (name, got)
        assert [p for p in got["pseudo"] if not p[1]] == []
    finally:
        ctx.close()
