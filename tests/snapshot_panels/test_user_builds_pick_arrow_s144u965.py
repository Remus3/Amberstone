"""
tests/snapshot_panels/test_user_builds_pick_arrow_s144u965.py
S144-U-965 (s144 uiux; the cycle 901 NEXT CANDIDATE, "sweep the other
views' at-rest hints for an arrow in the text"): the User Builds empty
list keeps its up arrow as a picture only. A screen reader reads "pick
a champion above", never the arrow.

THE DEFECT. MEASURED headless on the prior tree (/#user-builds, live
path, no champion picked): #ub-build-list holds one row,
"pick a champion above" followed by U+2191 UPWARDS ARROW in the same
text node. It is written twice - the static row in web/index.html and
the no-champion branch of `function _userBuildsFetchAndRender` in
web/js/main.js (innerHTML). Chromium's accessibility tree exposes the
whole string as the list item's text, so a screen reader reading the
list hears "pick a champion above up arrow" (or "upwards arrow", by
voice). The arrow points at the champion box; it is a picture, not
words. The champion box (.ub-toolbar) sits above the list at every
width (it is first in the view body, and the 3643 one-column rule in
header.css stacks only the list and form panes), so the arrow's
direction is right and it stays drawn.

THE FIX. In both writers the sentence is one span, and the arrow is an
aria-hidden span inside it (.ub-pick-arrow). The wrapping span keeps
sentence and arrow ONE flex item: .home-empty is a column flex box
(web/css/panels/home.css), so a bare arrow span beside the text node
would drop onto a line of its own. The static row writes the arrow as
the &#x2191; entity (index.html keeps U+2191 on its hot-streak label,
so the ASCII baseline is unchanged).

WHAT IS MEASURED (headless Chromium, 1920x920 and 640x900):
  - live path, no champion: the rendered text (innerText) of the row
    still ends in the up arrow, the accessibility snapshot of the list
    reads "pick a champion above" with no arrow, the arrow sits on the
    sentence's own line (same top, right of the sentence), and the
    champion box ends above the list;
  - the static row in the served index.html (parsed with DOMParser, so
    the markup a slow boot shows first is covered too) has the same
    aria-hidden arrow inside one sentence span;
  - control: a name that is no champion still reads "pick a champion
    from the list above." with no arrow span.
"""
import json

from tests.snapshot_panels.conftest import _WS_STUB

_SENTENCE = "pick a champion above"
_ARROW = "\u2191"

_ROW = """() => {
  const list = document.getElementById('ub-build-list');
  const li = list.querySelector('li.home-empty');
  if (!li) return null;
  const arrow = li.querySelector('.ub-pick-arrow');
  const tb = document.querySelector('#view-user-builds .ub-toolbar');
  const out = {text: li.innerText.trim(), rows: list.children.length,
               flexItems: li.children.length,
               arrowHidden: arrow ? arrow.getAttribute('aria-hidden') : null,
               toolbarBottom: tb.getBoundingClientRect().bottom,
               listTop: list.getBoundingClientRect().top};
  if (arrow) {
    const sent = arrow.parentElement;
    const range = document.createRange();
    range.selectNodeContents(sent);
    range.setEndBefore(arrow);
    const tr = range.getClientRects();
    const last = tr[tr.length - 1];
    const ar = arrow.getBoundingClientRect();
    out.arrowParentIsSentence = sent.parentElement === li;
    out.textTop = last.top; out.textRight = last.right;
    out.arrowTop = ar.top; out.arrowLeft = ar.left;
  }
  return out;
}"""

_STATIC = """async () => {
  const html = await (await fetch('/index.html', {cache: 'no-store'})).text();
  const doc = new DOMParser().parseFromString(html, 'text/html');
  const li = doc.querySelector('#ub-build-list li.home-empty');
  if (!li) return null;
  const arrow = li.querySelector('.ub-pick-arrow');
  return {text: li.textContent.trim(),
          kids: li.children.length,
          arrowHidden: arrow ? arrow.getAttribute('aria-hidden') : null,
          arrowText: arrow ? arrow.textContent.trim() : null,
          arrowInSentence: !!arrow && arrow.parentElement.parentElement === li};
}"""


def _open(pw_browser, mock_server, width, height, champions=False):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(ignore_https_errors=True,
                                 viewport={"width": width,
                                           "height": height})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    if champions:
        # One synthetic champion in the dashboard/routes_champions.py
        # {id: {name, slug}} shape, so a typed name resolves (or not).
        page.route("**/api/champions", lambda route, _req: route.fulfill(
            status=200, content_type="application/json",
            body=json.dumps({"18": {"name": "Tristana",
                                    "slug": "Tristana"}})))
    page.goto(mock_server.url + "/#user-builds",
              wait_until="domcontentloaded", timeout=15_000)
    page.wait_for_function(
        "document.body.dataset.view === 'user-builds' && "
        "window.__userBuildsWired === true", timeout=10_000)
    return ctx, page, errors


def _check_live_row(page):
    row = page.evaluate(_ROW)
    assert row is not None, "the no-champion row is not drawn"
    assert row["rows"] == 1, row
    assert row["text"] == _SENTENCE + " " + _ARROW, (
        f"the row's rendered text changed: {row['text']!r}")
    ax = page.locator("#ub-build-list").aria_snapshot()
    assert _SENTENCE in ax, ax
    assert _ARROW not in ax, (
        f"the up arrow is exposed to assistive tech: {ax!r}")
    assert row["arrowHidden"] == "true", row
    assert row["flexItems"] == 1 and row["arrowParentIsSentence"], (
        f"the arrow is not inside one sentence span: {row}")
    assert abs(row["arrowTop"] - row["textTop"]) <= 2, (
        f"the arrow left the sentence's line: {row}")
    assert row["arrowLeft"] >= row["textRight"] - 1, row
    assert row["toolbarBottom"] <= row["listTop"] + 1, (
        f"the champion box is not above the list: {row}")


def test_wide_arrow_drawn_not_read(mock_server, pw_browser):
    ctx, page, errors = _open(pw_browser, mock_server, 1920, 920)
    try:
        _check_live_row(page)
        assert errors == [], errors
    finally:
        ctx.close()


def test_narrow_arrow_drawn_not_read(mock_server, pw_browser):
    ctx, page, errors = _open(pw_browser, mock_server, 640, 900)
    try:
        _check_live_row(page)
        assert errors == [], errors
    finally:
        ctx.close()


def test_static_row_arrow_hidden(mock_server, pw_browser):
    ctx, page, errors = _open(pw_browser, mock_server, 1920, 920)
    try:
        s = page.evaluate(_STATIC)
        assert s is not None, "index.html lost its static no-champion row"
        assert s["text"] == _SENTENCE + " " + _ARROW, s
        assert s["kids"] == 1 and s["arrowInSentence"], s
        assert s["arrowHidden"] == "true" and s["arrowText"] == _ARROW, s
    finally:
        ctx.close()


def test_control_unknown_name_sentence(mock_server, pw_browser):
    ctx, page, errors = _open(pw_browser, mock_server, 1920, 920,
                              champions=True)
    try:
        page.focus("#ub-champion-input")
        page.keyboard.type("Zzqx")
        page.keyboard.press("Enter")
        page.wait_for_function(
            "document.getElementById('ub-hint').textContent"
            ".indexOf('No champion is named') === 0", timeout=10_000)
        li = page.locator("#ub-build-list li.home-empty")
        assert li.inner_text().strip() == "pick a champion from the list above."
        assert page.locator("#ub-build-list .ub-pick-arrow").count() == 0
        assert errors == [], errors
    finally:
        ctx.close()
