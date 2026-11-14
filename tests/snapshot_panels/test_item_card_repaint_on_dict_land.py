"""
tests/snapshot_panels/test_item_card_repaint_on_dict_land.py
S144-U-447 (s144 uiux): a build-module item card (#rc-item-tip,
web/js/lib/overlay_tooltip.js) that is already up when the items dictionary
lands (web/js/lib/items_index.js ensureItemDict, rc:recipes-ready) repaints
with the item's stats in place, in real headless Chromium.

WHY. S144-U-446 made a failed /api/dictionary/items load ask again on the
card's next arm, but the card read ITEM_DETAILS only when its show timer
fired. The retry request starts on that arm and lands after the card is up,
so the card the user is looking at kept its name-only body (no stats, no
passive) until the pointer left and came back. MEASURED red on the prior
module: the shown card still read [name] after the dictionary landed.

Drive path: /?ui_mock=1&mode=sr#active-match (the committed SR fixture).
/api/dictionary/items is routed to a 500, then HELD: the retry request is
answered only after the card is up, with a synthetic one-item table holding
the hovered icon's public item id (no game, match or player id is used). The
page clock is moved past the 30 s back-off with Date.now only.

Cases:
- shown: the card is up when the table lands; it repaints to name + stats,
  stays visible, role tooltip, and its icon still names it in
  aria-describedby (the card is not re-shown, re-armed or moved off its icon).
- hidden (control): the card was hidden before the table lands; the landing
  does not show it, and no icon gains aria-describedby.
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

_CARD = """() => {
  const t = document.querySelector('#rc-item-tip');
  const icon = document.querySelector(
    '#view-active-match .bm-live .bm-strip [data-radial-item]');
  return {
    vis: t ? getComputedStyle(t).visibility : null,
    role: t ? t.getAttribute('role') : null,
    rows: t ? [...t.children].map((c) => c.textContent) : [],
    described: icon ? icon.getAttribute('aria-describedby') : null,
    anyDescribed: document.querySelectorAll(
      '[aria-describedby="rc-item-tip"]').length,
    left: t ? t.style.left : null,
    top: t ? t.style.top : null,
    page: document.documentElement.scrollWidth
      - document.documentElement.clientWidth,
  };
}"""

_SKEW = """(ms) => {
  const real = Date.now.bind(Date);
  Date.now = () => real() + ms;
}"""

_READY = """() => {
  window.__dictReady = 0;
  document.addEventListener('rc:recipes-ready',
    () => { window.__dictReady += 1; });
}"""


def _run(mock_server, pw_browser, hide_before_landing):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    state = {"held": [], "hold": False, "n": 0}

    def items(route):
        state["n"] += 1
        if state["hold"]:
            state["held"].append(route)
            return
        route.fulfill(status=500, content_type="application/json",
                      body='{"error": "dictionary_read_failed"}')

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
        page.evaluate(_READY)
        icon = page.locator(ICON).nth(0)
        item_id = icon.get_attribute("data-radial-item")
        name = icon.evaluate("el => (el.querySelector('img') || {}).alt || ''")

        # Past the back-off: the next arm asks again; that request is held.
        state["hold"] = True
        page.evaluate(_SKEW, _FAIL_TTL_MS + 1000)
        page.mouse.move(0, 0)
        icon.hover()
        page.wait_for_function(
            "(nm) => { const t = document.querySelector('#rc-item-tip');"
            " return !!t && getComputedStyle(t).visibility === 'visible'"
            " && !!t.firstElementChild"
            " && t.firstElementChild.textContent === nm; }",
            arg=name, timeout=3_000)
        page.wait_for_timeout(150)
        for _ in range(40):
            if state["held"]:
                break
            page.wait_for_timeout(50)
        before = page.evaluate(_CARD)

        if hide_before_landing:
            page.mouse.move(0, 0)
            page.wait_for_function(
                "() => getComputedStyle(document.querySelector("
                "'#rc-item-tip')).visibility === 'hidden'", timeout=3_000)

        body = json.dumps({"type": "item", "data": {
            str(item_id): {
                "name": name,
                "description": "<mainText><stats><attention>55</attention>"
                               " Test Stat</stats></mainText>",
                "from": [], "gold": {"total": 1000}}}})
        held = list(state["held"])
        state["held"].clear()
        for r in held:
            r.fulfill(status=200, content_type="application/json", body=body)
        page.wait_for_function("() => window.__dictReady >= 1",
                               timeout=5_000)
        page.wait_for_timeout(200)
        after = page.evaluate(_CARD)
    finally:
        page.close()
        ctx.close()
    return {"errors": errors, "name": name, "item_id": item_id,
            "held": len(held), "before": before, "after": after}


def test_shown_item_card_repaints_when_the_items_dictionary_lands(
        mock_server, pw_browser):
    out = _run(mock_server, pw_browser, hide_before_landing=False)
    name, before, after = out["name"], out["before"], out["after"]
    assert not out["errors"], out["errors"][:3]
    assert out["item_id"] and name, out
    assert out["held"] >= 1, out
    assert before["rows"] == [name], before
    assert before["vis"] == "visible", before
    # The card in front of the user gains its stats without a re-hover.
    assert after["rows"] == [name, "55 Test Stat"], after
    assert after["vis"] == "visible", after
    assert after["role"] == "tooltip", after
    assert after["described"] == "rc-item-tip", after
    assert after["anyDescribed"] == 1, after
    # 5-phase audit number: no sideways overflow at the 1920x920 baseline.
    assert after["page"] <= 0, after


def test_hidden_item_card_stays_hidden_when_the_items_dictionary_lands(
        mock_server, pw_browser):
    out = _run(mock_server, pw_browser, hide_before_landing=True)
    after = out["after"]
    assert not out["errors"], out["errors"][:3]
    assert out["held"] >= 1, out
    assert after["vis"] == "hidden", after
    assert after["described"] is None, after
    assert after["anyDescribed"] == 0, after
