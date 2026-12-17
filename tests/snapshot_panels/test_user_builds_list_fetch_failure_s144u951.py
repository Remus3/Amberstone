"""
tests/snapshot_panels/test_user_builds_list_fetch_failure_s144u951.py

S144-U-951 (s144 uiux): the User Builds list says its builds are
unavailable when its GET fails or never answers, and never shows another
champion's builds under the champion just picked.

The list (web/js/main.js `_userBuildsFetchAndRender`) read
GET /api/sr-draft/user-builds with a bare fetch and no timeout, and turned
a non-2xx answer into an empty list:
  - an HTTP 500 / 503, or a 200 whose `builds` is not an array, painted
    "no builds yet - click + Add build above." and "0 builds", so a store
    that failed to answer read as a champion with no saved builds;
  - a body that is not JSON or a network error painted "failed to load
    builds." but left the count at its old value;
  - a request that never answered left the list as it was, and on a
    champion switch that is the PREVIOUS champion's rows, with their Edit
    and Delete buttons, under the new champion's label, for good.

Rule pinned here (live path, no ?ui_mock, champion restored from
localStorage `rc-ub-last-champ`):
  - an answered list paints its rows; an answered empty list still says
    "no builds yet" (controls);
  - a failed GET (HTTP 500 / 503, a non-JSON body, `builds` not an array,
    a network error) paints "builds unavailable right now." with the
    count "?" and no rows;
  - a champion switch clears the previous champion's rows at once and
    reads "loading builds..." with the count "..." until its answer lands;
  - a GET that never answers is aborted after 15 s (the guarded_fetch.js
    figure) and reads "builds unavailable right now."; picking the
    champion again asks again and paints its rows.

Text-first: list text, row count, count text, computed font size. The
page clock is installed only for the hang case. Synthetic builds and ids
only (RM-906).
"""
import json
from pathlib import Path

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

_ROOT = Path(__file__).resolve().parents[2]
_INDEX = json.loads((_ROOT / "web" / "data" / "champions_index.json")
                    .read_text(encoding="utf-8"))
_CHAMPIONS = {
    str(cid): {"name": _INDEX["nameById"].get(slug, slug), "slug": slug}
    for cid, slug in _INDEX["byId"].items()
}
_BUILD = {
    "id": "a1b2c3d4", "label": "synthetic test build", "mode": "sr",
    "role": "TOP",
    "runes": {"keystone": "Conqueror", "primary": "Precision",
              "secondary": "Resolve"},
    "summoner_spells": [4, 12], "items": ["Trinity Force"],
    "notes": "", "created_at": 1700000000, "updated_at": 1700000000,
}
_UNAVAILABLE = "builds unavailable right now."
_LOADING = "loading builds..."
_EMPTY = "no builds yet - click + Add build above."
_READ = """() => {
  const list = document.querySelector('#ub-build-list');
  const li = list.querySelector('.home-empty');
  return {
    label: document.querySelector('#ub-list-label').textContent,
    count: document.querySelector('#ub-count').textContent,
    rows: list.querySelectorAll('.ub-build-row').length,
    text: list.textContent.trim(),
    fs: li ? parseFloat(getComputedStyle(li).fontSize) : 0,
    visible: li ? li.getBoundingClientRect().height > 0 : false,
  };
}"""
_LIST_IS = ("(t) => document.querySelector('#ub-build-list')"
            ".textContent.trim() === t")
_ROWS_ARE = ("(n) => document.querySelectorAll("
             "'#ub-build-list .ub-build-row').length === n"
             " && document.querySelector('#ub-count').textContent"
             " === n + ' build' + (n === 1 ? '' : 's')")
_SETTLE = "() => new Promise((r) => setTimeout(r, 0))"


def _open(pw_browser, mock_server, plan, clock=False):
    """The User Builds view on the live path, Tristana restored.

    plan: one-shot actions for the user-builds GET, consumed in order:
    ("ok", builds), ("status", code), ("body", text), ("abort",) or
    ("hang",). A GET with no action left gets one synthetic build."""
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(ignore_https_errors=True,
                                 viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    page.add_init_script(
        "try { localStorage.setItem('rc-ub-last-champ', 'Tristana'); }"
        " catch (_) {}")
    if clock:
        page.clock.install()
    seen = {"gets": 0}

    def on_builds(route, request):
        if request.method != "GET":
            route.fulfill(status=200, content_type="application/json",
                          body=json.dumps({"ok": True, "id": "e5f6a7b8"}))
            return
        seen["gets"] += 1
        act = plan.pop(0) if plan else ("ok", [_BUILD])
        if act[0] == "hang":
            return
        if act[0] == "abort":
            route.abort()
            return
        if act[0] == "status":
            route.fulfill(status=act[1], content_type="application/json",
                          body=json.dumps({"error": "synthetic failure"}))
            return
        if act[0] == "body":
            route.fulfill(status=200, content_type="application/json",
                          body=act[1])
            return
        route.fulfill(status=200, content_type="application/json",
                      body=json.dumps({"champion": "Tristana",
                                       "builds": act[1]}))

    page.route("**/api/state", lambda route, _req: route.abort())
    page.route("**/api/champions", lambda route, _req: route.fulfill(
        status=200, content_type="application/json",
        body=json.dumps(_CHAMPIONS)))
    page.route("**/api/sr-draft/user-builds**", on_builds)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.goto(mock_server.url + "/#user-builds",
              wait_until="domcontentloaded", timeout=15_000)
    page.wait_for_function(
        "document.body.dataset.view === 'user-builds'", timeout=10_000)
    page.wait_for_function(
        "document.querySelector('#ub-list-label').textContent"
        " === 'TRISTANA'", timeout=10_000)
    return ctx, page, errors, seen


def _close(ctx, page, errors):
    page.close()
    ctx.close()
    assert not errors, f"JS errors: {errors[:3]}"


def test_control_an_answered_list_paints_its_rows(mock_server, pw_browser):
    ctx, page, errors, seen = _open(pw_browser, mock_server,
                                    [("ok", [_BUILD])])
    try:
        page.wait_for_function(_ROWS_ARE, arg=1, timeout=10_000)
        r = page.evaluate(_READ)
        assert r["rows"] == 1 and r["count"] == "1 build"
        assert _UNAVAILABLE not in r["text"]
        assert seen["gets"] == 1
    finally:
        _close(ctx, page, errors)


def test_control_an_answered_empty_list_still_says_no_builds(
        mock_server, pw_browser):
    ctx, page, errors, _seen = _open(pw_browser, mock_server, [("ok", [])])
    try:
        page.wait_for_function(_LIST_IS, arg=_EMPTY, timeout=10_000)
        r = page.evaluate(_READ)
        assert r["rows"] == 0 and r["count"] == "0 builds"
    finally:
        _close(ctx, page, errors)


@pytest.mark.parametrize("act", [
    ("status", 500),
    ("status", 503),
    ("body", "<html>not json</html>"),
    ("body", json.dumps({"champion": "Tristana", "builds": None})),
    ("abort",),
], ids=["http500", "http503", "not-json", "builds-null", "network-error"])
def test_a_failed_list_get_says_unavailable_never_no_builds(
        act, mock_server, pw_browser):
    ctx, page, errors, _seen = _open(pw_browser, mock_server, [act])
    try:
        page.wait_for_function(_LIST_IS, arg=_UNAVAILABLE, timeout=10_000)
        r = page.evaluate(_READ)
        assert r["rows"] == 0
        assert r["count"] == "?", f"count {r['count']!r}, want '?'"
        assert "no builds yet" not in r["text"]
        # Audit: the line is visible and on the type scale floor.
        assert r["visible"] and r["fs"] >= 16, r
        assert page.evaluate(
            "() => document.documentElement.scrollWidth"
            " <= document.documentElement.clientWidth")
    finally:
        _close(ctx, page, errors)


def test_a_hung_switch_clears_old_rows_then_times_out_and_retries(
        mock_server, pw_browser):
    ctx, page, errors, seen = _open(
        pw_browser, mock_server, [("ok", [_BUILD]), ("hang",)], clock=True)
    try:
        page.wait_for_function(_ROWS_ARE, arg=1, timeout=10_000)
        # Switch to Ashe; her GET never answers.
        page.focus("#ub-champion-input")
        page.keyboard.press("Control+a")
        page.keyboard.type("Ashe")
        page.keyboard.press("Enter")
        page.wait_for_function(
            "document.querySelector('#ub-list-label').textContent"
            " === 'ASHE'", timeout=10_000)
        page.evaluate(_SETTLE)
        early = page.evaluate(_READ)
        assert early["rows"] == 0, (
            "Tristana's build row is still shown under ASHE while Ashe's"
            " request is in flight")
        assert early["text"] == _LOADING and early["count"] == "...", early
        page.clock.run_for(5_000)
        page.evaluate(_SETTLE)
        mid = page.evaluate(_READ)
        assert mid["text"] == _LOADING and mid["rows"] == 0, mid
        page.clock.run_for(10_500)
        page.wait_for_function(_LIST_IS, arg=_UNAVAILABLE, timeout=10_000)
        failed = page.evaluate(_READ)
        assert failed["count"] == "?" and failed["rows"] == 0, failed
        gets = seen["gets"]
        # Picking the champion again asks again; its rows land.
        page.focus("#ub-champion-input")
        page.keyboard.press("Control+a")
        page.keyboard.type("Tristana")
        page.keyboard.press("Enter")
        page.wait_for_function(_ROWS_ARE, arg=1, timeout=10_000)
        assert seen["gets"] == gets + 1
        assert page.evaluate(_READ)["label"] == "TRISTANA"
    finally:
        _close(ctx, page, errors)
