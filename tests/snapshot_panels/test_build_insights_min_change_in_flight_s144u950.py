"""
tests/snapshot_panels/test_build_insights_min_change_in_flight_s144u950.py
S144-U-950 (s144 uiux): a Build Insights Min filter change made while a
table request is still in flight asks again with the new Min, and the
table shows the new Min's rows, never the older request's.

THE DEFECT. web/js/panels/build_insights.js: the Min input's debounce
clears each table's `loaded` flag and re-renders the active tab, but
`_ensureFetched` / `_fetch` return at the tab's in-flight mark. So with a
request for the old Min still pending, no request for the new Min was
made, and when the older reply landed `finish` stamped its rows as the
loaded answer. The table then showed rows filtered at the old Min under a
Min box reading the new value, with no further request until the next
Min change (filed as a FUTURE row by cycle 886, read from the code).

THE FIX. Each table state carries a request sequence (`seq`). The
debounce supersedes any in-flight table request (bumps `seq`, clears the
in-flight mark) before it re-renders, so the active tab asks again at
once with the new Min; `_fetch` captures its `seq`, and `finish` drops a
reply whose `seq` is no longer current (no paint, no state change).

WHAT IS MEASURED (headless Chromium, the live /api path, 1920x920, the
page clock installed; old-Min reply = the full ui_mock fixture, new-Min
reply = its first two rows):
  - Items, old reply lands FIRST: a second request carries min_n=7; the
    stale reply paints nothing (still "loading..."); the new reply paints
    exactly 2 rows.
  - Items and Skills, old reply lands LAST: the new reply paints 2 rows,
    and the late stale reply does not overwrite them.
  - control: with no Min change a held reply paints every fixture row and
    exactly one request is made.
"""
import json
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

_UI_MOCK = Path(__file__).resolve().parents[2] / "web" / "data" / "ui_mock"

# tab key -> (live route, ui_mock fixture stem, mount)
_TABS = {
    "items": ("/api/item-wpa", "build_insights", "#bi-table-mount"),
    "skills": ("/api/skill-wpa", "build_insights_skill",
               "#bi-skill-table-mount"),
}

_SETTLE = (
    "() => new Promise((ok) => setTimeout(() =>"
    " requestAnimationFrame(() => requestAnimationFrame(ok)), 150))"
)
_TEXT_IS = (
    "([sel, t]) => { const m = document.querySelector(sel);"
    " return !!m && m.textContent.trim() === t; }"
)
_ROWS_ARE = (
    "([sel, n]) => document.querySelectorAll("
    "sel + ' table.bi-table tbody tr').length === n"
)


def _fixture(stem):
    return json.loads((_UI_MOCK / f"{stem}.json").read_text(encoding="utf-8"))


def _read(page, mount, inp="#bi-min-n"):
    return page.evaluate(
        """([sel, inp]) => {
          const m = document.querySelector(sel);
          const t = m ? m.querySelector('table.bi-table') : null;
          const de = document.documentElement;
          const i = document.querySelector(inp);
          return {
            text: m ? m.textContent.trim() : null,
            rows: m ? m.querySelectorAll('table.bi-table tbody tr').length
                    : -1,
            tableVisible: !!t && t.checkVisibility(),
            minBox: i ? i.value : null,
            pageOverflowX: de.scrollWidth > de.clientWidth,
          };
        }""", [mount, inp])


def _open(pw_browser, mock_server, tab):
    """Build Insights on the live /api path, page clock installed; every
    request to the tab's table route is parked in held[] with its min_n."""
    route_path, _stem, _mount = _TABS[tab]
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(ignore_https_errors=True,
                                 viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    page.clock.install()
    held: list = []

    def on_table(route):
        q = parse_qs(urlparse(route.request.url).query)
        held.append(((q.get("min_n") or [None])[0], route))

    page.route(f"**{route_path}*", on_table)
    page.route("**/api/dictionary/runes*",
               lambda r: r.fulfill(status=200,
                                   content_type="application/json",
                                   body="{}"))
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.goto(mock_server.url + "/#build-insights",
              wait_until="domcontentloaded", timeout=15_000)
    page.wait_for_function(
        "document.body.dataset.view === 'build-insights'", timeout=10_000)
    return ctx, page, errors, held


def _answer(route, body):
    route.fulfill(status=200, content_type="application/json",
                  body=json.dumps(body))


def _wait_held(page, held, n):
    for _ in range(40):
        if len(held) >= n:
            return
        page.evaluate(_SETTLE)


def _change_min(page, value):
    page.fill("#bi-min-n", str(value))
    page.clock.run_for(400)  # past the 300 ms debounce
    page.evaluate(_SETTLE)


@pytest.mark.parametrize(("tab", "stale_first"), [
    ("items", True), ("items", False), ("skills", False)])
def test_a_min_change_in_flight_asks_again_and_new_rows_win(
        tab, stale_first, mock_server, pw_browser):
    _route, stem, mount = _TABS[tab]
    full = _fixture(stem)
    assert isinstance(full.get("items"), list) and len(full["items"]) > 2, (
        f"premise: the {tab} fixture carries more than 2 rows")
    small = dict(full, items=full["items"][:2])
    ctx, page, errors, held = _open(pw_browser, mock_server, tab)
    try:
        if tab != "items":
            page.click(f"#bi-tabs .bi-tab[data-bi-tab='{tab}']")
        page.wait_for_function(_TEXT_IS, arg=[mount, "loading..."],
                               timeout=10_000)
        _wait_held(page, held, 1)
        first_min = held[0][0] if held else None
        _change_min(page, 7)
        _wait_held(page, held, 2)
        mins = [m for m, _r in held]
        asked_again = len(held) >= 2
        mid = None
        if asked_again:
            old_route, new_route = held[0][1], held[1][1]
            if stale_first:
                _answer(old_route, full)
                page.evaluate(_SETTLE)
                mid = _read(page, mount)
                _answer(new_route, small)
                page.wait_for_function(_ROWS_ARE, arg=[mount, 2],
                                       timeout=10_000)
            else:
                _answer(new_route, small)
                page.wait_for_function(_ROWS_ARE, arg=[mount, 2],
                                       timeout=10_000)
                _answer(old_route, full)
            page.evaluate(_SETTLE)
        else:
            # Prior tree: no second request; answer the only one.
            _answer(held[0][1], full)
            page.evaluate(_SETTLE)
        page.clock.run_for(1_000)
        page.evaluate(_SETTLE)
        final = _read(page, mount)
        total = len(held)
    finally:
        ctx.close()
    assert not errors, f"page errors: {errors[:3]}"
    assert first_min == "20", mins
    assert asked_again, (
        f"{tab}: a Min change while a request was in flight did not ask "
        f"again with the new Min (requests min_n={mins}); final rows "
        f"{final['rows']}")
    assert mins[1] == "7", mins
    assert total == 2, mins
    if stale_first:
        # The stale reply painted nothing: the tab still waits for min 7.
        assert mid["rows"] == 0, mid
        assert mid["text"] == "loading...", mid
    assert final["rows"] == 2, (
        f"{tab}: the table shows {final['rows']} rows, not the new "
        f"Min's 2: rows {final['rows']}")
    assert final["tableVisible"], final
    assert final["minBox"] == "7", final
    assert not final["pageOverflowX"], final


def test_control_no_min_change_one_request_full_rows(mock_server,
                                                     pw_browser):
    _route, stem, mount = _TABS["items"]
    full = _fixture(stem)
    ctx, page, errors, held = _open(pw_browser, mock_server, "items")
    try:
        page.wait_for_function(_TEXT_IS, arg=[mount, "loading..."],
                               timeout=10_000)
        _wait_held(page, held, 1)
        page.clock.run_for(2_000)
        page.evaluate(_SETTLE)
        assert len(held) == 1, [m for m, _r in held]
        _answer(held[0][1], full)
        page.wait_for_function(_ROWS_ARE, arg=[mount, len(full["items"])],
                               timeout=10_000)
        page.clock.run_for(1_000)
        page.evaluate(_SETTLE)
        final = _read(page, mount)
        total = len(held)
    finally:
        ctx.close()
    assert not errors, f"page errors: {errors[:3]}"
    assert total == 1
    assert final["rows"] == len(full["items"]), final
