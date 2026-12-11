"""
tests/snapshot_panels/test_tft_compbook_keyboard.py
s189 S3: the dashboard TFT Comp Book card (web/js/panels/tft_comps.js) in a
real browser, driven from the ?ui_mock=1&mode=tft_round audit path. The card
reads web/data/ui_mock/tft_compbook.json there (the operator's own Set 19
boards; see that file's note).

Pins three things the node shim cannot measure:
  - ArrowUp / ArrowDown / Home / End move focus between the row pick buttons,
    and the list is ONE tab stop pair (roving tabindex), not 2 per comp;
  - keyboard focus survives the card's own 60 s refresh (Playwright's clock
    fast-forwards the interval; the refetch is observed on the wire);
  - no reflow on absence: a failed refresh over a good list draws its notice
    in a reserved slot, so the card keeps its height; and loading / error /
    empty all draw one card height.
"""
import json
from pathlib import Path

from tests.snapshot_panels.conftest import _WS_STUB

_CARD = "#view-active-match section.tft-compbook"
_MOCK_GLOB = "**/data/ui_mock/tft_compbook.json"
_MOCK = json.loads(
    (Path(__file__).resolve().parents[2] / "web" / "data" / "ui_mock" / "tft_compbook.json")
    .read_text(encoding="utf-8")
)

_ACTIVE_JS = (
    "() => { const a = document.activeElement;"
    " return a ? [a.className, a.dataset.compId || a.dataset.toggleId || ''] : null; }"
)

_HEIGHT_JS = (
    "async (sel) => { await document.fonts.ready;"
    " await new Promise(r => requestAnimationFrame(() => r()));"
    " return Math.round(document.querySelector(sel).getBoundingClientRect().height); }"
)


def _open(pw_browser, mock_server, route=None, clock=False):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    if clock:
        page.clock.install()
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    hits: list[str] = []
    page.on("request", lambda req: hits.append(req.url) if "tft_compbook.json" in req.url else None)
    if route is not None:
        page.route("**/data/ui_mock/tft_compbook.json", route)
    page.goto(
        mock_server.url + "/?ui_mock=1&mode=tft_round#active-match",
        wait_until="domcontentloaded",
        timeout=15_000,
    )
    page.wait_for_function(f"!!document.querySelector('{_CARD}')", timeout=10_000)
    return ctx, page, errors, hits


def _row_ids(page) -> list[str]:
    return page.evaluate(
        f"() => [...document.querySelectorAll('{_CARD} .tcb-row')].map(r => r.dataset.compId)"
    )


def _wait_rows(page):
    page.wait_for_function(
        f"document.querySelectorAll('{_CARD} .tcb-row').length > 0", timeout=10_000
    )


def test_arrow_keys_move_focus_between_row_pick_buttons(mock_server, pw_browser):
    ctx, page, errors, _hits = _open(pw_browser, mock_server)
    try:
        _wait_rows(page)
        ids = _row_ids(page)
        assert len(ids) == len(_MOCK["book"]["comps"]) >= 4
        # ONE row's two controls are tabbable; the rest are reached by arrows
        tabbable = page.evaluate(
            f"() => [...document.querySelectorAll('{_CARD} .tcb-list button')]"
            ".filter(b => b.tabIndex >= 0).length"
        )
        assert tabbable == 2, tabbable
        page.locator(f"{_CARD} .tcb-pick").first.focus()
        assert page.evaluate(_ACTIVE_JS) == ["tcb-pick", ids[0]]
        page.keyboard.press("ArrowDown")
        assert page.evaluate(_ACTIVE_JS) == ["tcb-pick", ids[1]]
        page.keyboard.press("End")
        assert page.evaluate(_ACTIVE_JS) == ["tcb-pick", ids[-1]]
        page.keyboard.press("ArrowUp")
        assert page.evaluate(_ACTIVE_JS) == ["tcb-pick", ids[-2]]
        page.keyboard.press("Home")
        assert page.evaluate(_ACTIVE_JS) == ["tcb-pick", ids[0]]
    finally:
        page.close()
        ctx.close()
    assert not errors, f"JS errors: {errors[:3]}"


def test_keyboard_focus_survives_the_60s_refresh(mock_server, pw_browser):
    ctx, page, errors, hits = _open(pw_browser, mock_server, clock=True)
    try:
        _wait_rows(page)
        ids = _row_ids(page)
        page.locator(f"{_CARD} .tcb-pick").first.focus()
        page.keyboard.press("ArrowDown")
        page.keyboard.press("ArrowDown")
        assert page.evaluate(_ACTIVE_JS) == ["tcb-pick", ids[2]]
        before = len(hits)
        page.clock.fast_forward(61_000)
        for _ in range(50):
            if len(hits) > before:
                break
            page.wait_for_timeout(100)
        assert len(hits) > before, "the 60 s schedule never refetched"
        page.wait_for_timeout(500)  # the reply lands and the card repaints
        assert page.evaluate(_ACTIVE_JS) == ["tcb-pick", ids[2]]
        assert page.evaluate(
            f"() => document.querySelectorAll('{_CARD} .tcb-row')[2]"
            ".querySelector('.tcb-pick').tabIndex"
        ) == 0
    finally:
        page.close()
        ctx.close()
    assert not errors, f"JS errors: {errors[:3]}"


def test_a_failed_refresh_keeps_the_card_height(mock_server, pw_browser):
    state = {"fail": False}

    def route(r):
        if state["fail"]:
            r.abort()
        else:
            r.fulfill(status=200, content_type="application/json", body=json.dumps(_MOCK))

    ctx, page, errors, hits = _open(pw_browser, mock_server, route=route, clock=True)
    try:
        _wait_rows(page)
        ready = page.evaluate(_HEIGHT_JS, _CARD)
        list_top = page.evaluate(
            f"() => Math.round(document.querySelector('{_CARD} .tcb-list').getBoundingClientRect().top)"
        )
        state["fail"] = True
        before = len(hits)
        page.clock.fast_forward(61_000)
        page.wait_for_function(
            f"(document.querySelector('{_CARD} .tcb-status').textContent || '').length > 0",
            timeout=10_000,
        )
        assert len(hits) > before
        assert page.locator(f"{_CARD} .tcb-status").is_visible()
        assert page.evaluate(_HEIGHT_JS, _CARD) == ready
        assert page.evaluate(
            f"() => Math.round(document.querySelector('{_CARD} .tcb-list').getBoundingClientRect().top)"
        ) == list_top, "the notice pushed the list down"
    finally:
        page.close()
        ctx.close()
    assert not [e for e in errors if "tft comp book" not in e], f"JS errors: {errors[:3]}"


def test_loading_error_and_empty_draw_one_card_height(mock_server, pw_browser):
    empty = {"status": "empty", "set_id": 19, "live_set": 19,
             "book": {"version": "v", "selected_comp_id": None, "comps": []}}
    routes = {
        "loading": lambda r: None,  # never answered while measured
        "error": lambda r: r.abort(),
        "empty": lambda r: r.fulfill(status=200, content_type="application/json",
                                     body=json.dumps(empty)),
    }
    want_text = {
        "loading": "Comp Book loading",
        "error": "Comp Book unavailable - will retry",
        "empty": "No comps yet",
    }
    heights = {}
    for name, route in routes.items():
        ctx, page, errors, _hits = _open(pw_browser, mock_server, route=route)
        try:
            page.wait_for_function(
                f"(document.querySelector('{_CARD} .tcb-empty').textContent || '') === {json.dumps(want_text[name])}",
                timeout=10_000,
            )
            heights[name] = page.evaluate(_HEIGHT_JS, _CARD)
        finally:
            page.close()
            ctx.close()
    assert len(set(heights.values())) == 1, heights
    assert heights["loading"] >= 168, heights
