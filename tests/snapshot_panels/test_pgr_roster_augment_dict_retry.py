"""
tests/snapshot_panels/test_pgr_roster_augment_dict_retry.py
S144-U-445 (b) (s144 uiux): the Post Game Review roster augment icons
(#lm-tc-table, web/js/panels/last_match.js _loadAugments) and their
dictionary, in real headless Chromium.

WHY. The Arena / ARAM Mayhem roster draws each player's augments from
/api/dictionary/augments, which answers 404 / 500 on a missing or
unreadable file (dashboard/routes_dictionary.py _serve_augments). A failed
answer (non-2xx, a network error, a non-JSON body) and a body of the wrong
shape were both kept as a loaded dictionary for the page's life, so the
route was never asked again, every later Post Game Review drew no augment
icons until a page reload, and the roster still widened to an augment
column that stayed empty. A request that never answered held the
dictionary unloaded with no re-ask, for good. MEASURED red on the prior
module (both tests).

Now a good dictionary is kept for the page's life; a failed one is not
kept and the roster keeps its plain layout; renders inside 30 s do not
re-request it and the first render after that asks again; a request with
no answer after 15 s is aborted and counts as failed.

Drive path: /?ui_mock=1&mode=arena#last-match (the committed Arena Post
Game Review fixture, four augments per player), Build tab. The augment
dictionary is synthetic, built from the fixture's own augment ids (public
game constants) with a 1x1 data-URL icon; no game, match or player id is
used. pgr_loadout.js asks the same route for its own card; only
last_match.js's requests are counted (see _ours). The same read covers the 5-phase audit numbers: page and table
sideways overflow, roster text size, augment icon box, controls inside the
augment cells.
S144-Q-523: the drive waits for the answer it asked for, so a slow answer is
tested and not missed. The held cases keep every answer back 1500 ms.
"""
import json
from pathlib import Path

import pytest

from tests.snapshot_panels._answer_watch import WATCH_ANSWERS
from tests.snapshot_panels.conftest import _WS_STUB

ROOT = Path(__file__).resolve().parent.parent.parent
_MOCK = ROOT / "web" / "data" / "ui_mock"

_FAIL_TTL_MS = 30_000
_TIMEOUT_MS = 15_000
# last_match.js's own requests (see _ours).
_MINE = ["/api/dictionary/augments", "last_match.js"]
# A 1x1 PNG, so a stubbed augment icon loads offline and keeps its box.
_PNG = ("data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAf"
        "FcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg==")


def _fixture_aug_ids():
    raw = json.loads((_MOCK / "last_match_arena.json").read_text(
        encoding="utf-8"))
    roster = (raw["match"].get("enriched") or {}).get("roster") or []
    return roster, sorted({a for r in roster for a in (r.get("augments") or [])
                           if a})


def _good_body():
    _, ids = _fixture_aug_ids()
    return json.dumps({"ok": True, "augments": {
        str(a): {"name": f"Augment {a}", "rarity": "kGold", "icon_url": _PNG}
        for a in ids}})


# Read the roster: augment mode flag, augment cells, drawn augment icons.
_READ = """() => {
  const t = document.getElementById('lm-tc-table');
  return {
    aug: t.dataset.aug || '',
    cells: t.querySelectorAll('.lm-tc-augs').length,
    icons: t.querySelectorAll('img.lm-tc-aug').length,
    rows: t.querySelectorAll('.lm-tc-row').length,
  };
}"""

# Re-render the Post Game Review n times (the fixture payload, as the view
# does on every visit), optionally with the page clock moved forward, then
# wait for the answer (the clock stays moved until it is in: a failure is
# stamped when it lands).
_RENDER = """async ([n, skewMs, mine]) => {
  const m = await import('/js/panels/last_match.js');
  const realNow = Date.now;
  if (skewMs) Date.now = () => realNow() + skewMs;
  try {
    for (let i = 0; i < n; i++) {
      m.fetchAndRenderLastMatch();
      await new Promise((r) => setTimeout(r, 60));
    }
    await window.__rcAllAnswered(...mine);
  } finally {
    Date.now = realNow;
  }
}"""

_AUDIT = """() => {
  const t = document.getElementById('lm-tc-table');
  const icon = t.querySelector('img.lm-tc-aug');
  const name = t.querySelector('.lm-tc-row');
  const box = icon ? icon.getBoundingClientRect() : null;
  return {
    page: document.documentElement.scrollWidth
      - document.documentElement.clientWidth,
    table: t.scrollWidth - t.clientWidth,
    text: name ? parseFloat(getComputedStyle(name).fontSize) : 0,
    iconW: box ? box.width : 0,
    iconH: box ? box.height : 0,
    alt: icon ? icon.getAttribute('alt') : null,
    title: icon ? icon.getAttribute('title') : null,
    controls: t.querySelectorAll(
      '.lm-tc-augs button, .lm-tc-augs a, .lm-tc-augs [tabindex]').length,
  };
}"""


def _open(page, mock_server):
    # The mock server is session-scoped and its /api/state store outlives a
    # test: test_overlay_tft_view._open leaves a live TFT state in it, and
    # that state stream holds the last-match tabs hidden (s180: the Build
    # tab click timed out after test_overlay_tft_dim_ink_contrast). Start
    # from the empty state this page is written against.
    mock_server._store["data"] = {}
    page.goto(mock_server.url + "/?ui_mock=1&mode=arena#last-match",
              wait_until="domcontentloaded", timeout=15_000)
    page.wait_for_function(
        "(() => { const t = document.getElementById('lm-mode-tag');"
        " return t && t.textContent.trim() !== '-'; })()", timeout=10_000)
    page.locator(".lm-tab[data-tab=build]").click()
    page.wait_for_function(
        "document.querySelectorAll('#lm-tc-table .lm-tc-row').length >= 4",
        timeout=10_000)
    page.evaluate("(mine) => window.__rcAllAnswered(...mine)", _MINE)


def _ours(route):
    """True for last_match.js's request. pgr_loadout.js asks the same route
    (its LOADOUT card, S144-U-444) without an Accept header; last_match.js
    sends Accept: application/json, so only its requests are counted."""
    return route.request.headers.get("accept") == "application/json"


def _context(pw_browser):
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    page.add_init_script(WATCH_ANSWERS)
    page.route("**/data/ddragon/**", lambda r: r.fulfill(status=404, body=""))
    page.route("https://ddragon.leagueoflegends.com/**",
               lambda r: r.fulfill(status=404, body=""))
    return ctx, page


@pytest.mark.parametrize("hold_ms", [0, 1500], ids=["at_once", "held"])
def test_roster_augments_retry_a_failed_dictionary(
        mock_server, pw_browser, hold_ms):
    roster, ids = _fixture_aug_ids()
    want_icons = sum(1 for r in roster for a in (r.get("augments") or []) if a)
    assert ids and want_icons >= 8, (ids, want_icons)
    good = _good_body()
    ctx, page = _context(pw_browser)
    errors: list[str] = []
    hits = {"n": 0}
    current = {"mode": "fail"}

    def augments(route):
        hits["n"] += 1 if _ours(route) else 0
        mode = current["mode"]
        if hold_ms:
            page.wait_for_timeout(hold_ms)
        if mode == "fail":
            route.fulfill(status=500, content_type="application/json",
                          body='{"error": "augments_read_failed"}')
        elif mode == "shape":
            route.fulfill(status=200, content_type="application/json",
                          body='{"ok": true, "augments": []}')
        else:
            route.fulfill(status=200, content_type="application/json",
                          body=good)

    page.on("pageerror", lambda err: errors.append(str(err)))
    page.route("**/api/dictionary/augments*", augments)
    try:
        _open(page, mock_server)
        failed = page.evaluate(_READ)
        hits_after_fail = hits["n"]

        # Inside the back-off: five renders, no new request.
        page.evaluate(_RENDER, [5, 0, _MINE])
        backoff = page.evaluate(_READ)
        hits_in_backoff = hits["n"]

        # After the back-off: a wrong-shape 200 is not kept either. Held, the
        # second render meets the first one's request still open.
        current["mode"] = "shape"
        page.evaluate(_RENDER, [2, _FAIL_TTL_MS + 1000, _MINE])
        shape = page.evaluate(_READ)
        hits_after_shape = hits["n"]

        # After the next back-off: the route answers, the icons are drawn.
        current["mode"] = "good"
        page.evaluate(_RENDER, [2, 3 * _FAIL_TTL_MS, _MINE])
        landed = page.evaluate(_READ)
        hits_after_retry = hits["n"]

        # Kept: later renders do not ask again.
        page.evaluate(_RENDER, [3, 20 * _FAIL_TTL_MS, _MINE])
        kept = page.evaluate(_READ)
        hits_kept = hits["n"]
        audit = page.evaluate(_AUDIT)
    finally:
        page.unroute_all(behavior="ignoreErrors")
        page.close()
        ctx.close()

    assert not errors, errors[:3]
    # The failed dictionary: the roster keeps its plain layout, no empty
    # augment column.
    assert failed["rows"] >= 4, failed
    assert failed["aug"] == "", failed
    assert failed["cells"] == 0 and failed["icons"] == 0, failed
    assert hits_after_fail == 1, hits_after_fail
    assert hits_in_backoff == hits_after_fail, (hits_in_backoff,
                                                hits_after_fail)
    assert backoff["aug"] == "" and backoff["cells"] == 0, backoff
    assert hits_after_shape == hits_after_fail + 1, (hits_after_shape,
                                                     hits_after_fail)
    assert shape["aug"] == "" and shape["cells"] == 0, shape
    # The retry draws every fixture augment.
    assert hits_after_retry == hits_after_shape + 1, (hits_after_retry,
                                                      hits_after_shape)
    assert landed["aug"] == "1", landed
    assert landed["cells"] == landed["rows"], landed
    assert landed["icons"] == want_icons, (landed, want_icons)
    assert hits_kept == hits_after_retry, (hits_kept, hits_after_retry)
    assert kept["icons"] == want_icons, kept
    # 5-phase audit numbers on the landed roster (1920x920 viewport).
    assert audit["page"] <= 0, audit
    assert audit["table"] <= 0, audit
    assert audit["text"] >= 16, audit
    assert audit["iconW"] > 0 and audit["iconH"] > 0, audit
    assert audit["alt"] == "", audit
    assert audit["title"] and audit["title"].startswith("Augment "), audit
    assert audit["controls"] == 0, audit


@pytest.mark.parametrize("hold_ms", [0, 1500], ids=["at_once", "held"])
def test_roster_augments_time_out_a_request_that_never_answers(
        mock_server, pw_browser, hold_ms):
    roster, _ = _fixture_aug_ids()
    want_icons = sum(1 for r in roster for a in (r.get("augments") or []) if a)
    good = _good_body()
    ctx, page = _context(pw_browser)
    # Shorten only the dictionary timeout so the test does not wait 15 s, and
    # only while the route hangs: the held good answer takes longer than that.
    page.add_init_script(
        "(() => { const real = window.setTimeout; window.__augTimeoutMs = 300;"
        " window.setTimeout = (fn, ms, ...a) =>"
        f" real(fn, ms === {_TIMEOUT_MS} ? window.__augTimeoutMs : ms,"
        " ...a); })();")
    errors: list[str] = []
    hits = {"n": 0}
    held: list = []
    current = {"mode": "hang"}

    def augments(route):
        hits["n"] += 1 if _ours(route) else 0
        if current["mode"] == "hang":
            held.append(route)
            return
        if hold_ms:
            page.wait_for_timeout(hold_ms)
        route.fulfill(status=200, content_type="application/json",
                      body=good)

    page.on("pageerror", lambda err: errors.append(str(err)))
    page.route("**/api/dictionary/augments*", augments)
    try:
        _open(page, mock_server)
        hung = page.evaluate(_READ)
        hits_after_hang = hits["n"]

        # Timed out = failed: inside the back-off no new request.
        page.evaluate(_RENDER, [3, 0, _MINE])
        hits_in_backoff = hits["n"]

        current["mode"] = "good"
        page.evaluate("(ms) => { window.__augTimeoutMs = ms; }", _TIMEOUT_MS)
        page.evaluate(_RENDER, [2, _FAIL_TTL_MS + 1000, _MINE])
        landed = page.evaluate(_READ)
        hits_after_retry = hits["n"]
    finally:
        # Close the hung routes: one left open is an asyncio task that dies
        # later, with an error logged in some other test.
        for route in held:
            route.abort()
        page.unroute_all(behavior="ignoreErrors")
        page.close()
        ctx.close()

    assert not errors, errors[:3]
    assert hits_after_hang == 1, hits_after_hang
    assert hung["aug"] == "" and hung["icons"] == 0, hung
    assert hits_in_backoff == hits_after_hang, (hits_in_backoff,
                                                hits_after_hang)
    assert hits_after_retry == hits_after_hang + 1, (hits_after_retry,
                                                     hits_after_hang)
    assert landed["aug"] == "1", landed
    assert landed["icons"] == want_icons, (landed, want_icons)
