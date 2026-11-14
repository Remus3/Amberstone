"""
tests/snapshot_panels/test_item_dict_retry.py
S144-U-446 (s144 uiux): the items dictionary behind web/js/lib/items_index.js
ITEM_DETAILS (the build-module item card's stats and passive) and
ITEM_RECIPES (the partial-component pip and ring), in real headless Chromium,
on the active-match build module (overlay_tooltip.js installItemTooltip).

WHY. /api/dictionary/items answers 404 / 500 on a missing or unreadable file
(dashboard/routes_dictionary.py). items_index.js loaded it ONCE in a
module-load IIFE, so a failed load was never asked again until a page reload:
every build-module item card showed its name and nothing else (no stats, no
passive) for the page's life. MEASURED red on the prior module with
web/js/lib/items_index_dict.test.mjs (8 of 10 cases failed) and with this
file (no retry request; the card never gained its stats). A failed
dictionary is now not kept: a reader (the card's arm, componentProgress,
next-buy) asks again after the 30 s back-off, and the next card shows the
stats.

Drive path: /?ui_mock=1&mode=sr#active-match (the committed SR fixture).
/api/dictionary/items is routed to a 500, then to a synthetic item table
holding the hovered icon's item id (public game constants; no game, match or
player id is used). The page clock is moved past the back-off with Date.now
only. The same reads cover the 5-phase audit numbers of the card: it stays
role tooltip, keeps its name row first, gains the stats row and nothing else,
and the page gains no sideways overflow.
"""
import json

from tests.snapshot_panels.conftest import _WS_STUB

_FAIL_TTL_MS = 30_000
ICON = "#view-active-match .bm-live .bm-strip [data-radial-item]"

_SHAPE_OK = {
    "ok": True,
    "baseline_pct": {"damage": 40, "survivability": 30, "utility": 30},
    "shaped_pct": {"damage": 50, "survivability": 25, "utility": 25},
}

# web/js/lib/lol_descriptions.js asks for the same route, so requests are
# counted by the module that made them: the fetch caller's frame in the call
# stack (the same counter as test_lol_descriptions_dict_retry.py).
_COUNT_CALLERS = """(() => {
  const real = window.fetch.bind(window);
  window.__dictItemCallers = [];
  window.fetch = function (url, opts) {
    if (String(url).includes('/api/dictionary/items')) {
      const lines = String(new Error().stack || '').split(String.fromCharCode(10));
      window.__dictItemCallers.push(lines[2] || '');
    }
    return real(url, opts);
  };
})();"""


def _calls(page, module):
    return page.evaluate(
        "(m) => (window.__dictItemCallers || [])"
        ".filter((s) => s.includes(m)).length", module)


_CARD = """() => {
  const t = document.querySelector('#rc-item-tip');
  return {
    vis: t ? getComputedStyle(t).visibility : null,
    role: t ? t.getAttribute('role') : null,
    rows: t ? [...t.children].map((c) => c.textContent) : [],
    page: document.documentElement.scrollWidth
      - document.documentElement.clientWidth,
  };
}"""

_SKEW = """(ms) => {
  const real = Date.now.bind(Date);
  Date.now = () => real() + ms;
}"""


def _hover_card(page, name):
    page.mouse.move(0, 0)
    page.wait_for_function(
        "() => { const t = document.querySelector('#rc-item-tip');"
        " return !t || getComputedStyle(t).visibility === 'hidden'; }",
        timeout=3_000)
    icon = page.locator(ICON).nth(0)
    icon.hover()
    page.wait_for_function(
        "(nm) => { const t = document.querySelector('#rc-item-tip');"
        " return !!t && getComputedStyle(t).visibility === 'visible'"
        " && !!t.firstElementChild"
        " && t.firstElementChild.textContent === nm; }",
        arg=name, timeout=3_000)
    page.wait_for_timeout(200)
    return page.evaluate(_CARD)


def test_item_card_regains_its_stats_after_a_failed_items_dictionary(
        mock_server, pw_browser):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    page.add_init_script(_COUNT_CALLERS)
    errors: list[str] = []
    hits = {"items": 0}
    current = {"body": None}

    def items(route):
        hits["items"] += 1
        if current["body"] is None:
            route.fulfill(status=500, content_type="application/json",
                          body='{"error": "dictionary_read_failed"}')
        else:
            route.fulfill(status=200, content_type="application/json",
                          body=current["body"])

    page.on("pageerror", lambda err: errors.append(str(err)))
    page.route("**/api/dictionary/items", items)
    page.route("**/api/ds-shape*", lambda r: r.fulfill(
        status=200, content_type="application/json",
        body=json.dumps(_SHAPE_OK)))
    try:
        page.goto(mock_server.url + "/?ui_mock=1&mode=sr#active-match",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_selector(ICON, timeout=10_000)
        page.wait_for_timeout(800)
        item_id = page.locator(ICON).nth(0).get_attribute("data-radial-item")
        name = page.locator(ICON).nth(0).evaluate(
            "el => (el.querySelector('img') || {}).alt || ''")
        hits_after_fail = _calls(page, "items_index.js")

        # Inside the back-off: the card shows its name only, no new request.
        failed = _hover_card(page, name)
        hits_in_backoff = _calls(page, "items_index.js")

        # After the back-off: the next arm asks again and the card gains
        # its stats row.
        current["body"] = json.dumps({"type": "item", "data": {
            str(item_id): {
                "name": name,
                "description": "<mainText><stats><attention>55</attention>"
                               " Test Stat</stats></mainText>",
                "from": [], "gold": {"total": 1000}}}})
        page.evaluate(_SKEW, _FAIL_TTL_MS + 1000)
        _hover_card(page, name)
        hits_after_retry = _calls(page, "items_index.js")
        landed = _hover_card(page, name)

        # Kept: later arms do not ask again.
        page.evaluate(_SKEW, 10 * _FAIL_TTL_MS)
        _hover_card(page, name)
        hits_kept = _calls(page, "items_index.js")
    finally:
        page.close()
        ctx.close()

    assert not errors, errors[:3]
    assert item_id and name, (item_id, name)
    assert hits_after_fail >= 1, hits_after_fail
    assert hits_in_backoff == hits_after_fail, (hits_in_backoff,
                                                hits_after_fail)
    assert failed["rows"] == [name], failed
    assert hits_after_retry == hits_after_fail + 1, (hits_after_retry,
                                                     hits_after_fail)
    assert landed["rows"] == [name, "55 Test Stat"], landed
    assert hits_kept == hits_after_retry, (hits_kept, hits_after_retry)
    # Every counted request reached the route (none was a cache read).
    assert hits["items"] >= hits_kept, (hits, hits_kept)
    # 5-phase audit numbers on the card (1920x920 viewport).
    assert failed["role"] == "tooltip" and landed["role"] == "tooltip", (
        failed, landed)
    assert landed["vis"] == "visible", landed
    assert landed["page"] <= 0 and failed["page"] <= 0, (failed, landed)
