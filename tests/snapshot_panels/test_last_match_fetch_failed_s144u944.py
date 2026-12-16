"""
tests/snapshot_panels/test_last_match_fetch_failed_s144u944.py
S144-U-944 (s144 uiux): the live Post Game Review never sits on "loading..."
after its first /api/last-match fetch fails.

WHY. web/js/panels/last_match.js _liveFetch ran
fetch("/api/last-match?baseline=N").then(r => r.json()).then(renderLastMatch)
and its catch only logged ("leave any pre-existing rendered state in place").
On the FIRST visit there is no rendered state: #lm-meta still holds the
index.html placeholder "loading...", so a refused connection (RC restarting)
or a body that is not JSON (a proxy error page) left the review reading
"loading..." with no end, and nothing retries until the view is re-opened.
The archived-match sibling (web/js/panels/historical_pgr.js
renderHistoricalPgr) already paints its empty state "fetch failed" in the
same catch.

THE FIX. A failed live fetch with nothing painted yet paints the empty state
"no match data - fetch failed". A failed refetch AFTER a review has painted
keeps that review (the old intent of the catch, pinned below).

WHAT IS MEASURED, headless Chromium, no ui_mock (the live fetch path):
  - a refused /api/last-match (route.abort) paints the empty state;
  - a 502 with an HTML body (r.json() rejects) paints the same;
  - a painted review stays painted through a refused refetch.
"""
import json

from tests.snapshot_panels.conftest import _WS_STUB

_EMPTY = "no match data - fetch failed"

_BODY = {
    "found": True, "history_count": 5,
    "match": {
        "id": 412, "timestamp": "2026-11-14 09:00:00", "mode": "SR",
        "champion": "Orianna", "grade": "S", "kda_str": "12/2/14",
        "kda_ratio": 13.0, "duration_s": 1600, "kills": 12, "deaths": 2,
        "assists": 14, "cs": 230, "cs_per_min": 8.6, "gold": 15800,
        "gold_per_min": 593, "kp_pct": 72, "label": "", "ds_picks": [],
        "enriched": None,
    },
    "quick_review": {"right": [], "wrong_team": [], "my_chronic": []},
}

_READ = """
() => ({
  meta: document.getElementById('lm-meta').textContent,
  champ: document.getElementById('lm-champion-name').textContent,
})
"""


def _open(pw_browser, mock_server, handler):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.route("**/api/last-match*", handler)
    page.goto(mock_server.url + "/#last-match",
              wait_until="domcontentloaded", timeout=15_000)
    return ctx, page, errors


def _wait_meta(page, want):
    page.wait_for_function(
        "(w) => document.getElementById('lm-meta').textContent === w",
        arg=want, timeout=10_000)


def test_a_refused_first_fetch_paints_the_empty_state(mock_server, pw_browser):
    ctx, page, errors = _open(pw_browser, mock_server,
                              lambda route: route.abort())
    try:
        _wait_meta(page, _EMPTY)
        got = page.evaluate(_READ)
        assert got == {"meta": _EMPTY, "champ": "-"}, got
    finally:
        page.close()
        ctx.close()
    assert not errors, f"JS errors: {errors[:3]}"


def test_a_non_json_first_response_paints_the_empty_state(
        mock_server, pw_browser):
    ctx, page, errors = _open(
        pw_browser, mock_server,
        lambda route: route.fulfill(status=502, content_type="text/html",
                                    body="<html><body>Bad Gateway</body></html>"))
    try:
        _wait_meta(page, _EMPTY)
        got = page.evaluate(_READ)
        assert got == {"meta": _EMPTY, "champ": "-"}, got
    finally:
        page.close()
        ctx.close()
    assert not errors, f"JS errors: {errors[:3]}"


def test_a_refused_refetch_keeps_the_painted_review(mock_server, pw_browser):
    calls = {"n": 0}

    def handler(route):
        calls["n"] += 1
        if calls["n"] == 1:
            route.fulfill(status=200, content_type="application/json",
                          body=json.dumps(_BODY))
        else:
            route.abort()

    ctx, page, errors = _open(pw_browser, mock_server, handler)
    try:
        page.wait_for_function(
            "document.getElementById('lm-champion-name').textContent"
            " === 'Orianna'", timeout=10_000)
        painted = page.evaluate(_READ)
        assert painted["meta"] not in ("loading...", _EMPTY), painted
        page.evaluate(
            "async () => { const m = await import('/js/panels/last_match.js');"
            " m.fetchAndRenderLastMatch(); }")
        # Long enough for a refused request to reach the catch.
        page.wait_for_timeout(1_000)
        assert calls["n"] >= 2, f"the refetch never ran: {calls!r}"
        after = page.evaluate(_READ)
        assert after == painted, (
            f"a failed refetch must keep the painted review: {after!r}")
    finally:
        page.close()
        ctx.close()
    assert not errors, f"JS errors: {errors[:3]}"
