"""
tests/snapshot_panels/test_lol_descriptions_dict_retry.py
S144-U-445 (a) (s144 uiux): the shared item / keystone tooltip dictionaries
of web/js/lib/lol_descriptions.js, in real headless Chromium, on the Post
Game Review (last_match.js), which imports itemTooltipHtml and repaints on
rc:lol-descriptions-ready.

WHY. /api/dictionary/items answers 404 / 500 on a missing or unreadable file
(dashboard/routes_dictionary.py). A failed load left its settled promise in
the module's .loading slot, and every lookup skipped the load while that
slot was set, so the route was never asked again until a page reload: every
item icon on champ select, the Post Game Review and the historical Post
Game Review kept a plain title tooltip for the page's life. MEASURED red on
the prior module with web/js/lib/lol_descriptions_dicts.test.mjs (8 of 13
cases failed). A failed dictionary is now not kept: lookups inside
_DICT_FAIL_TTL_MS do not re-request it, the first lookup after it asks
again, the ready event repaints the panel and the item icons carry their
rich tooltip.

Drive path: /?ui_mock=1&mode=aram#last-match (the committed ARAM Post Game
Review fixture). /api/dictionary/items is routed to a 500, then to a
synthetic item table holding the fixture's item ids (public game constants;
no game, match or player id is used). Icon requests are answered 404 so the
test never reaches the DDragon CDN. The same read covers the 5-phase audit
numbers of the repainted page: no sideways overflow, and the repaint keeps
every item icon (it adds the tooltip attribute and nothing else).
S144-Q-523: the drive waits for the answer it asked for, so a slow answer is
tested and not missed. The held case keeps every answer back 1500 ms.
"""
import json

import pytest

from tests.snapshot_panels._answer_watch import WATCH_ANSWERS
from tests.snapshot_panels.conftest import _WS_STUB

_FAIL_TTL_MS = 30_000
# Every item id of the fixture's ten item rows.
_IDS = ("2052", "2065", "2502", "3006", "3020", "3031", "3046", "3047", "3050",
        "3053", "3068", "3071", "3072", "3074", "3083", "3084", "3089", "3094",
        "3107", "3110", "3115", "3116", "3121", "3135", "3157", "3158", "3504",
        "3742", "6655", "6672", "6675", "6692")
_ITEMS = json.dumps({"type": "item", "data": {
    i: {"name": f"Item {i}", "plaintext": "Synthetic test item",
        "description": f"<mainText><stats><attention>{i}</attention>"
                       " Test Stat</stats></mainText>",
        "gold": {"total": 1000}}
    for i in _IDS}})

# web/js/lib/items_index.js asks for the same route, and since S144-U-446 it
# asks again (after its own back-off) from its readers, one of which, the
# active-match build module, the ui_mock page renders on every state tick even
# while the Post Game Review is the view. So requests are counted, and waited
# for, by the module that made them.
_MINE = ["/api/dictionary/items", "lol_descriptions.js"]


def _calls(page):
    return page.evaluate("([part, by]) => window.__rcAsked(part, by)", _MINE)


# Read the Post Game Review's team-composition item icons (last_match.js
# _itemImgTag, the 10-player rows; they sit in a tab panel, so they are read
# from the DOM, visible or not) and how many carry a rich tooltip.
_READ = """() => {
  const imgs = [...document.querySelectorAll('img.lm-tc-item')];
  const rich = imgs.filter((n) => n.hasAttribute('data-tt-html'));
  return {
    icons: imgs.length,
    rich: rich.length,
    sample: rich.length ? rich[0].getAttribute('data-tt-html') : '',
    page: document.documentElement.scrollWidth
      - document.documentElement.clientWidth,
  };
}"""

# Call the module's public lookup n times (what every panel render does),
# optionally with the page clock moved forward, then wait for the answer (the
# clock stays moved until it is in: a failure is stamped when it lands).
_LOOKUP = """async ([n, skewMs, mine]) => {
  const m = await import('/js/lib/lol_descriptions.js');
  const realNow = Date.now;
  if (skewMs) Date.now = () => realNow() + skewMs;
  try {
    for (let i = 0; i < n; i++) {
      m.itemTooltipHtml(3031);
      m.preloadLolDescriptions();
      await new Promise((r) => setTimeout(r, 30));
    }
    await window.__rcAllAnswered(...mine);
  } finally {
    Date.now = realNow;
  }
}"""


@pytest.mark.parametrize("hold_ms", [0, 1500], ids=["at_once", "held"])
def test_lol_descriptions_retries_a_failed_items_dictionary(
        mock_server, pw_browser, hold_ms):
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    page.add_init_script(WATCH_ANSWERS)
    errors: list[str] = []
    hits = {"items": 0}
    current = {"items": "fail"}

    def items(route):
        hits["items"] += 1
        kind = current["items"]
        if hold_ms:
            page.wait_for_timeout(hold_ms)
        if kind == "fail":
            route.fulfill(status=500, content_type="application/json",
                          body='{"error": "dictionary_read_failed"}')
        else:
            route.fulfill(status=200, content_type="application/json",
                          body=_ITEMS)

    page.on("pageerror", lambda err: errors.append(str(err)))
    page.route("**/api/dictionary/items", items)
    page.route("**/data/ddragon/**", lambda r: r.fulfill(status=404, body=""))
    page.route("https://ddragon.leagueoflegends.com/**",
               lambda r: r.fulfill(status=404, body=""))
    try:
        page.goto(mock_server.url + "/?ui_mock=1&mode=aram#last-match",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_function(
            "() => document.querySelectorAll('img.lm-tc-item').length >= 6",
            timeout=10_000)
        page.evaluate("(mine) => window.__rcAllAnswered(...mine)", _MINE)
        failed = page.evaluate(_READ)
        # Requests made by lol_descriptions.js only (_MINE).
        hits_after_fail = _calls(page)

        # Inside the back-off: five lookups, no new request.
        page.evaluate(_LOOKUP, [5, 0, _MINE])
        backoff = page.evaluate(_READ)
        hits_in_backoff = _calls(page)

        # After the back-off: the route answers, the panel repaints with the
        # rich tooltips.
        current["items"] = "good"
        page.evaluate(_LOOKUP, [1, _FAIL_TTL_MS + 1000, _MINE])
        page.wait_for_timeout(300)
        landed = page.evaluate(_READ)
        hits_after_retry = _calls(page)

        # Kept: later lookups do not ask again.
        page.evaluate(_LOOKUP, [3, 10 * _FAIL_TTL_MS, _MINE])
        hits_kept = _calls(page)
    finally:
        page.unroute_all(behavior="ignoreErrors")
        page.close()
        ctx.close()

    assert not errors, errors[:3]
    assert failed["icons"] >= 6, failed
    assert failed["rich"] == 0, failed
    assert hits_after_fail >= 1, hits_after_fail
    assert hits_in_backoff == hits_after_fail, (hits_in_backoff,
                                                hits_after_fail)
    assert backoff["rich"] == 0, backoff
    assert hits_after_retry == hits_after_fail + 1, (hits_after_retry,
                                                     hits_after_fail)
    assert landed["icons"] >= 6, landed
    assert landed["rich"] == landed["icons"], landed
    assert "lol-tt-title" in landed["sample"], landed
    assert "1000g" in landed["sample"], landed
    assert hits_kept == hits_after_retry, (hits_kept, hits_after_retry)
    # 5-phase audit numbers on the repainted page (1920x920 viewport).
    assert landed["page"] <= 0, landed
    assert landed["icons"] == failed["icons"], (landed, failed)
