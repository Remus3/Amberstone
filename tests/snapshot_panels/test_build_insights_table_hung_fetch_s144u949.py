"""
tests/snapshot_panels/test_build_insights_table_hung_fetch_s144u949.py
S144-U-949 (s144 uiux): a Build Insights table tab whose request never
answers says its stats are unavailable after 15 s, never "loading..." for
good, and the next visit to the tab asks again.

THE DEFECT. web/js/panels/build_insights.js `_fetch` read the four WPA
table routes (GET /api/item-wpa, /api/skill-wpa, /api/rune-wpa,
/api/summspell-wpa) with a bare fetch and no timeout. The failure paint
(S144-U-209, "<Thing> stats unavailable.") ran only when the request
settled, so a request that never answered held "loading..." in the tab
for good. Worse, the tab's in-flight mark stayed set, so leaving the tab
and coming back (the U-209 retry path) only repainted "loading..." and
never asked again, and a Min filter change could not help either: its
re-render also returns at the mark. The five chart tabs on the same view (U-636,
U-637 and siblings) and the rune catalog in this same module
(_RUNE_DESC_TIMEOUT_MS) already gave up after 15 s; the four tables did
not.

THE FIX. The live GET goes through _biGetJson, which aborts after
BI_FETCH_TIMEOUT_MS (15 s, the guarded_fetch.js GUARDED_TIMEOUT_MS
figure) and clears its timer on settle. An aborted request rejects into
the existing failure finish: the tab paints its failMsg, its in-flight
mark clears, and the next visit fetches again. The ui_mock path is
unchanged.

WHAT IS MEASURED (headless Chromium, the live /api path, 1920x920, the
page clock installed; replies routed from the ui_mock table fixtures):
  - each of the four tabs, request hung: "loading..." at 5 s on the page
    clock, its own unavailable line after 15 s; leaving the tab and coming
    back with a good reply paints the table (the request was asked again);
  - control: a reply held to 10 s (inside the timeout) paints the table,
    and the table is still there 10 s later (the timer is cleared, never a
    late failure).
"""
import json
from pathlib import Path

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

_UI_MOCK = Path(__file__).resolve().parents[2] / "web" / "data" / "ui_mock"

# tab key -> (live route, ui_mock fixture stem, mount, unavailable line)
_TABS = {
    "items": ("/api/item-wpa", "build_insights", "#bi-table-mount",
              "Item stats unavailable."),
    "skills": ("/api/skill-wpa", "build_insights_skill",
               "#bi-skill-table-mount", "Skill stats unavailable."),
    "runes": ("/api/rune-wpa", "rune_wpa", "#bi-rune-table-mount",
              "Rune stats unavailable."),
    "spells": ("/api/summspell-wpa", "summspell_wpa",
               "#bi-spell-table-mount", "Spell stats unavailable."),
}

_SETTLE = (
    "() => new Promise((ok) => setTimeout(() =>"
    " requestAnimationFrame(() => requestAnimationFrame(ok)), 150))"
)
_TEXT_IS = (
    "([sel, t]) => { const m = document.querySelector(sel);"
    " return !!m && m.textContent.trim() === t; }"
)
_HAS_TABLE = (
    "(sel) => !!document.querySelector(sel + ' table.bi-table tbody tr')"
)


def _fixture(stem):
    return json.loads((_UI_MOCK / f"{stem}.json").read_text(encoding="utf-8"))


def _read(page, mount):
    return page.evaluate(
        """(sel) => {
          const m = document.querySelector(sel);
          const e = m ? m.querySelector('.bi-empty') : null;
          const de = document.documentElement;
          return {
            text: m ? m.textContent.trim() : null,
            rows: m ? m.querySelectorAll('table.bi-table tbody tr').length : -1,
            fontPx: e ? parseFloat(getComputedStyle(e).fontSize) : null,
            visible: !!e && e.checkVisibility(),
            pageOverflowX: de.scrollWidth > de.clientWidth,
          };
        }""", mount)


def _open(pw_browser, mock_server, tab, plan):
    """Build Insights on the live /api path with the page clock installed.

    plan: one-shot actions for the tab's table route, consumed in order:
    "hang" (never answers) or "hold" (parked in held[] for the test to
    answer later); a request with no action left gets the fixture body."""
    route_path, stem, _mount, _unavailable = _TABS[tab]
    body = _fixture(stem)
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(ignore_https_errors=True,
                                 viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    page.clock.install()
    seen = {"hits": 0}
    held: list = []

    def on_table(route):
        seen["hits"] += 1
        act = plan.pop(0) if plan else None
        if act == "hang":
            return
        if act == "hold":
            held.append(route)
            return
        route.fulfill(status=200, content_type="application/json",
                      body=json.dumps(body))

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
    return ctx, page, errors, seen, held, body


def _click_tab(page, key):
    page.click(f"#bi-tabs .bi-tab[data-bi-tab='{key}']")


@pytest.mark.parametrize("tab", list(_TABS))
def test_a_hung_table_request_times_out_to_unavailable_and_retries(
        tab, mock_server, pw_browser):
    _route, _stem, mount, unavailable = _TABS[tab]
    ctx, page, errors, seen, _held, body = _open(
        pw_browser, mock_server, tab, ["hang"])
    try:
        if tab != "items":
            _click_tab(page, tab)
        page.wait_for_function(_TEXT_IS, arg=[mount, "loading..."],
                               timeout=10_000)
        page.clock.run_for(5_000)
        page.evaluate(_SETTLE)
        early = _read(page, mount)
        page.clock.run_for(10_500)
        page.wait_for_function(_TEXT_IS, arg=[mount, unavailable],
                               timeout=10_000)
        page.evaluate(_SETTLE)
        failed = _read(page, mount)
        hits_after_fail = seen["hits"]
        # Leave the tab for a chart tab, then come back: it asks again.
        _click_tab(page, "snowball")
        page.evaluate(_SETTLE)
        _click_tab(page, tab)
        page.wait_for_function(_HAS_TABLE, arg=mount, timeout=10_000)
        page.evaluate(_SETTLE)
        retried = _read(page, mount)
    finally:
        ctx.close()
    assert not errors, f"page errors: {errors[:3]}"
    assert isinstance(body.get("items"), list) and body["items"], (
        f"premise: the {tab} fixture carries rows")
    # Before the 15 s timeout the request is still pending.
    assert early["text"] == "loading...", early
    assert failed["text"] == unavailable, failed
    assert failed["rows"] == 0, failed
    # The timed-out line is the S144-U-209 failure render: visible, on the
    # --fs-xs floor or above, no sideways page scroll at the baseline.
    assert failed["visible"], failed
    assert failed["fontPx"] is not None and failed["fontPx"] >= 16, failed
    assert not failed["pageOverflowX"], failed
    assert hits_after_fail == 1, seen
    assert seen["hits"] == 2, (
        f"{tab}: coming back to the tab did not ask again: {seen}")
    assert retried["rows"] >= 1, retried
    assert unavailable not in retried["text"], retried


@pytest.mark.parametrize("tab", ["items", "runes"])
def test_control_a_reply_inside_the_timeout_stays_painted(
        tab, mock_server, pw_browser):
    _route, _stem, mount, unavailable = _TABS[tab]
    ctx, page, errors, seen, held, body = _open(
        pw_browser, mock_server, tab, ["hold"])
    try:
        if tab != "items":
            _click_tab(page, tab)
        page.wait_for_function(_TEXT_IS, arg=[mount, "loading..."],
                               timeout=10_000)
        page.clock.run_for(10_000)
        assert len(held) == 1, held
        held.pop().fulfill(status=200, content_type="application/json",
                           body=json.dumps(body))
        page.wait_for_function(_HAS_TABLE, arg=mount, timeout=10_000)
        page.clock.run_for(10_000)
        page.evaluate(_SETTLE)
        state = _read(page, mount)
    finally:
        ctx.close()
    assert not errors, f"page errors: {errors[:3]}"
    assert seen["hits"] == 1, seen
    assert state["rows"] >= 1, state
    assert unavailable not in state["text"], state
