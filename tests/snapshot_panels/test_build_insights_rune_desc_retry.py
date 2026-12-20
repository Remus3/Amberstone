"""
tests/snapshot_panels/test_build_insights_rune_desc_retry.py
S144-U-445 (c) (s144 uiux): the Build Insights Runes tab hover titles
(#bi-rune-table-mount .bi-rune[title], web/js/panels/build_insights.js
_loadRuneDescs) and their rune dictionary, in real headless Chromium.

WHY. The Runes WPA rows carry no effect text, so the tab folds each rune's
shortDesc from /api/dictionary/runes into a "Name - effect" hover title. A
failed answer (non-2xx - the route answers 404 / 500 on a missing or
unreadable file -, a network error, a non-JSON body) and a body of the wrong
shape were both marked READY with an empty map for the page's life, so the
route was never asked again and every rune title stayed name-only until a
page reload. One bad row (a null tree, slot or rune) threw inside the fold
and dropped the whole dictionary the same way. A request that never
answered held the loader open with no re-ask, for good. MEASURED red on the
prior module (both tests).

Now a good dictionary is kept for the page's life; a failed one is not kept
(titles stay name-only, never a false one); visits to the tab inside 30 s do
not re-request it and the first visit after that asks again; a request with
no answer after 15 s is aborted and counts as failed; a bad row is skipped,
not fatal.

Drive path: /?ui_mock=1#build-insights, Runes tab (the committed rune_wpa
fixture). The rune dictionary is synthetic, built from the fixture's own
rune ids (public game constants); no game, match or player id is used.
Other modules may ask the same route without an Accept header;
build_insights.js sends Accept: application/json, so only its requests are
counted (see _ours). The same read covers the 5-phase audit numbers: page
and table sideways overflow, rune name text size, controls inside the rune
cells.
S144-Q-524: a visit waits for the answer it asked for, not a fixed time, and
each test also runs with every answer kept back 1500 ms ("held").
"""
import json
from pathlib import Path

import pytest

from tests.snapshot_panels._answer_watch import (
    WATCH_ANSWERS,
    close_watched,
    settle_answers,
)
from tests.snapshot_panels.conftest import _WS_STUB

ROOT = Path(__file__).resolve().parent.parent.parent
_MOCK = ROOT / "web" / "data" / "ui_mock"

_FAIL_TTL_MS = 30_000
_TIMEOUT_MS = 15_000
_MOUNT = "#bi-rune-table-mount"
_RUNES = "/api/dictionary/runes"
_HOLD_MS = 1500


def _fixture_runes():
    raw = json.loads((_MOCK / "rune_wpa.json").read_text(encoding="utf-8"))
    return [(int(r["rune_id"]), r["name"]) for r in raw["items"]]


def _good_body():
    runes = _fixture_runes()
    good = [{"id": rid, "name": name,
             "shortDesc": f"<b>Effect</b> {rid}."} for rid, name in runes]
    # Bad rows the fold must skip without losing the good ones.
    return json.dumps([
        None,
        {"id": 8000, "slots": None},
        {"id": 8100, "slots": [None, {"runes": None}, {"runes": [
            None, 7, {"id": None, "shortDesc": "orphan"},
            {"id": {"x": 1}, "shortDesc": "object id"},
        ] + good}]},
    ])


# Every painted rune cell: name and title.
_READ = f"""() => Array.from(document.querySelectorAll(
  '{_MOUNT} .bi-rune')).map((s) => ({{
    name: s.querySelector('.bi-rune-name').textContent,
    title: s.getAttribute('title'),
  }}))"""

# Move the page clock (Date.now only) by ms from the real clock.
_SKEW = """(ms) => {
  if (!window.__realNow) window.__realNow = Date.now;
  Date.now = () => window.__realNow() + ms;
}"""

_AUDIT = f"""() => {{
  const m = document.querySelector('{_MOUNT}');
  const t = m.querySelector('table');
  const name = m.querySelector('.bi-rune-name');
  return {{
    page: document.documentElement.scrollWidth
      - document.documentElement.clientWidth,
    table: t ? t.scrollWidth - t.clientWidth : -1,
    text: name ? parseFloat(getComputedStyle(name).fontSize) : 0,
    controls: m.querySelectorAll(
      '.bi-rune button, .bi-rune a, .bi-rune [tabindex]').length,
  }};
}}"""


def _ours(route):
    return route.request.headers.get("accept") == "application/json"


def _open(pw_browser, mock_server, handler, init=None):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(
        ignore_https_errors=True, viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    page.add_init_script(WATCH_ANSWERS)
    if init:
        page.add_init_script(init)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.route("**/data/ddragon/**", lambda r: r.fulfill(status=404, body=""))
    page.route("https://ddragon.leagueoflegends.com/**",
               lambda r: r.fulfill(status=404, body=""))
    page.route("**/api/dictionary/runes*", handler)
    page.goto(mock_server.url + "/?ui_mock=1#build-insights",
              wait_until="domcontentloaded", timeout=15_000)
    page.wait_for_function(
        "document.body.dataset.view === 'build-insights'", timeout=10_000)
    return ctx, page, errors


def _visit_runes(page, away=True, parked=()):
    """Leave the Runes tab (if asked) and come back; wait for its rows and
    for every dictionary request but the parked ones (the click asks)."""
    if away:
        page.click("#bi-tabs .bi-tab[data-bi-tab='items']")
        page.wait_for_selector(
            "#bi-tabs .bi-tab[data-bi-tab='items'][aria-selected='true']")
    page.click("#bi-tabs .bi-tab[data-bi-tab='runes']")
    page.wait_for_function(
        f"document.querySelectorAll('{_MOUNT} .bi-rune').length >= 4",
        timeout=10_000)
    settle_answers(page, _RUNES, parked)


def _name_only(cells):
    return all(c["title"] == c["name"] for c in cells)


def _described(cells, runes):
    want = {name: f"{name} - Effect {rid}." for rid, name in runes}
    return [c for c in cells if c["title"] != want.get(c["name"])]


@pytest.mark.parametrize("hold_ms", [0, _HOLD_MS], ids=["at_once", "held"])
def test_rune_titles_retry_a_failed_dictionary(hold_ms, mock_server,
                                               pw_browser):
    runes = _fixture_runes()
    assert len(runes) >= 4, runes
    good = _good_body()
    hits = {"n": 0}
    current = {"mode": "fail"}

    def handler(route):
        hits["n"] += 1 if _ours(route) else 0
        if hold_ms:
            page.wait_for_timeout(hold_ms)
        if current["mode"] == "fail":
            route.fulfill(status=500, content_type="application/json",
                          body='{"error": "runes_read_failed"}')
        elif current["mode"] == "shape":
            route.fulfill(status=200, content_type="application/json",
                          body='{"ok": true, "trees": []}')
        else:
            route.fulfill(status=200, content_type="application/json",
                          body=good)

    ctx, page, errors = _open(pw_browser, mock_server, handler)
    try:
        _visit_runes(page, away=False)
        failed = page.evaluate(_READ)
        hits_after_fail = hits["n"]

        # Inside the back-off: three visits, no new request.
        for _ in range(3):
            _visit_runes(page)
        backoff = page.evaluate(_READ)
        hits_in_backoff = hits["n"]

        # After the back-off: a wrong-shape 200 is not kept either.
        current["mode"] = "shape"
        page.evaluate(_SKEW, _FAIL_TTL_MS + 1000)
        _visit_runes(page)
        shape = page.evaluate(_READ)
        hits_after_shape = hits["n"]

        # After the next back-off: the route answers (with bad rows the
        # fold skips), the titles carry the effects.
        current["mode"] = "good"
        page.evaluate(_SKEW, 3 * _FAIL_TTL_MS)
        _visit_runes(page)
        landed = page.evaluate(_READ)
        hits_after_retry = hits["n"]

        # Kept: later visits do not ask again.
        page.evaluate(_SKEW, 20 * _FAIL_TTL_MS)
        for _ in range(2):
            _visit_runes(page)
        kept = page.evaluate(_READ)
        hits_kept = hits["n"]
        audit = page.evaluate(_AUDIT)
    finally:
        close_watched(ctx, page, ())

    assert not errors, errors[:3]
    assert len(failed) == len(runes), failed
    # The retry lands the effects (red on the prior module: stuck name-only).
    assert not _described(landed, runes), _described(landed, runes)
    assert not _described(kept, runes), _described(kept, runes)
    # A failed or wrong-shape dictionary paints name-only, never a false one.
    assert _name_only(failed), failed
    assert _name_only(backoff), backoff
    assert _name_only(shape), shape
    assert hits_after_fail == 1, hits_after_fail
    assert hits_in_backoff == hits_after_fail, (hits_in_backoff,
                                                hits_after_fail)
    assert hits_after_shape == hits_after_fail + 1, (hits_after_shape,
                                                     hits_after_fail)
    assert hits_after_retry == hits_after_shape + 1, (hits_after_retry,
                                                      hits_after_shape)
    assert hits_kept == hits_after_retry, (hits_kept, hits_after_retry)
    # 5-phase audit numbers on the landed table (1920x920 viewport).
    assert audit["page"] <= 0, audit
    assert audit["table"] <= 0, audit
    assert audit["text"] >= 16, audit
    assert audit["controls"] == 0, audit


@pytest.mark.parametrize("hold_ms", [0, _HOLD_MS], ids=["at_once", "held"])
def test_rune_titles_time_out_a_request_that_never_answers(
        hold_ms, mock_server, pw_browser):
    runes = _fixture_runes()
    good = _good_body()
    hits = {"n": 0}
    sent = [0]
    held: list = []
    # Ordinals other modules' hung requests hold. Ours is not parked: the
    # module's own timeout must close it.
    parked: set = set()
    current = {"mode": "hang"}

    def handler(route):
        ordinal = sent[0]
        sent[0] += 1
        hits["n"] += 1 if _ours(route) else 0
        if current["mode"] == "hang":
            held.append(route)
            if not _ours(route):
                parked.add(ordinal)
            return
        if hold_ms:
            page.wait_for_timeout(hold_ms)
        route.fulfill(status=200, content_type="application/json", body=good)

    # Shorten only the dictionary timeout so the test does not wait 15 s, and
    # only while the route hangs: a held good answer is slower than 300 ms.
    init = ("(() => { const real = window.setTimeout; window.__rcShort = true;"
            " window.setTimeout = (fn, ms, ...a) =>"
            f" real(fn, window.__rcShort && ms === {_TIMEOUT_MS} ? 300 : ms,"
            " ...a); })();")
    ctx, page, errors = _open(pw_browser, mock_server, handler, init)
    try:
        _visit_runes(page, away=False, parked=parked)
        hung = page.evaluate(_READ)
        hits_after_hang = hits["n"]

        # Timed out = failed: inside the back-off no new request.
        for _ in range(2):
            _visit_runes(page, parked=parked)
        hits_in_backoff = hits["n"]

        page.evaluate("window.__rcShort = false")
        current["mode"] = "good"
        page.evaluate(_SKEW, _FAIL_TTL_MS + 1000)
        _visit_runes(page, parked=parked)
        landed = page.evaluate(_READ)
        hits_after_retry = hits["n"]
    finally:
        close_watched(ctx, page, held)

    assert not errors, errors[:3]
    # Red on the prior module: the hung request never settles, no re-ask.
    assert not _described(landed, runes), _described(landed, runes)
    assert _name_only(hung), hung
    assert hits_after_hang == 1, hits_after_hang
    assert hits_in_backoff == hits_after_hang, (hits_in_backoff,
                                                hits_after_hang)
    assert hits_after_retry == hits_after_hang + 1, (hits_after_retry,
                                                     hits_after_hang)
