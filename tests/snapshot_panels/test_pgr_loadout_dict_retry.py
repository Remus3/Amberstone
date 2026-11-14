"""
tests/snapshot_panels/test_pgr_loadout_dict_retry.py
S144-U-444 (s144 uiux): the Post Game Review LOADOUT card
(#pgr-loadout-mount, web/js/panels/pgr_loadout.js) and its rune dictionary,
in real headless Chromium.

WHY. The card names each rune of the reviewed match from
/api/dictionary/runes, which answers 404 / 500 on a missing or unreadable
file (dashboard/routes_dictionary.py). A failed answer was cached as an
empty dictionary for the page's life, so every later Post Game Review
painted the rune row as unnamed blank boxes until a page reload, and the
route was never asked again. MEASURED red on the prior module with
web/js/panels/pgr_loadout_dicts.test.mjs (7 of 11 cases failed). A failed
dictionary is now not kept: renders inside _DICT_FAIL_TTL_MS do not
re-request it, and the first render after it asks again and names the
runes.

Drive path: /?ui_mock=1&mode=aram#last-match (the committed ARAM Post Game
Review fixture, whose loadout carries a full rune page and two summoner
spells). /api/dictionary/runes is routed to a 500, then to a synthetic tree
list of the fixture's rune ids. Rune ids are public game constants; no
game, match or player id is used. Icon requests are answered 404 so the
test never reaches the DDragon CDN. The same read covers the 5-phase audit
numbers: page and card sideways overflow, label / title font sizes,
controls in the card.
"""
from tests.snapshot_panels.conftest import _WS_STUB

_MOUNT = "pgr-loadout-mount"
_FAIL_TTL_MS = 30_000

_TREES = (
    '[{"id": 8000, "name": "Precision", "icon": "perk-images/p.png",'
    ' "slots": [{"runes": [{"id": 8021, "name": "Fleet Footwork",'
    ' "icon": "perk-images/ff.png"}]},'
    ' {"runes": [{"id": 8009, "name": "Presence of Mind",'
    ' "icon": "perk-images/pom.png"}]},'
    ' {"runes": [{"id": 9103, "name": "Legend: Bloodline",'
    ' "icon": "perk-images/lb.png"}]},'
    ' {"runes": [{"id": 8014, "name": "Coup de Grace",'
    ' "icon": "perk-images/cdg.png"}]}]},'
    ' {"id": 8200, "name": "Sorcery", "icon": "perk-images/s.png",'
    ' "slots": [{"runes": [{"id": 8226, "name": "Manaflow Band",'
    ' "icon": "perk-images/mb.png"}]},'
    ' {"runes": [{"id": 8237, "name": "Scorch",'
    ' "icon": "perk-images/sc.png"}]}]}]'
)

# Read the painted card: named rune icons, blank rune boxes, spell icons.
_READ = """(id) => {
  const host = document.getElementById(id);
  const names = [...host.querySelectorAll('img.pld-rune')]
    .map((n) => n.getAttribute('alt'));
  return {
    hidden: host.hidden,
    names,
    blank: host.querySelectorAll('.pld-rune-noimg').length,
    spells: host.querySelectorAll('.pld-spell').length,
  };
}"""

# Render the card as last_match.js does (the loaded fixture payload) n times,
# optionally with the page clock moved forward, then read it.
_RENDER = """async ([id, n, skewMs]) => {
  const m = await import('/js/panels/pgr_loadout.js');
  const data = await (await fetch('/data/ui_mock/last_match_aram.json')).json();
  const realNow = Date.now;
  if (skewMs) Date.now = () => realNow() + skewMs;
  try {
    for (let i = 0; i < n; i++) {
      m.renderPgrLoadout(data);
      await new Promise((r) => setTimeout(r, 30));
    }
    await new Promise((r) => setTimeout(r, 300));
  } finally {
    Date.now = realNow;
  }
}"""

_AUDIT = """(id) => {
  const host = document.getElementById(id);
  const card = host.querySelector('.pld-card');
  const fs = (sel) => {
    const n = host.querySelector(sel);
    return n ? parseFloat(getComputedStyle(n).fontSize) : 0;
  };
  return {
    page: document.documentElement.scrollWidth
      - document.documentElement.clientWidth,
    card: card ? card.scrollWidth - card.clientWidth : null,
    label: fs('.pld-label'),
    title: fs('.pld-title'),
    sub: fs('.pld-sub'),
    controls: host.querySelectorAll('button, a, input, select, [tabindex]')
      .length,
  };
}"""


def test_pgr_loadout_retries_a_failed_rune_dictionary(mock_server, pw_browser):
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    hits = {"runes": 0}
    current = {"runes": "fail"}

    def runes(route):
        hits["runes"] += 1
        if current["runes"] == "fail":
            route.fulfill(status=500, content_type="application/json",
                          body='{"error": "read failed"}')
        else:
            route.fulfill(status=200, content_type="application/json",
                          body=_TREES)

    page.on("pageerror", lambda err: errors.append(str(err)))
    page.route("**/api/dictionary/runes", runes)
    page.route("**/api/dictionary/augments",
               lambda r: r.fulfill(status=200, content_type="application/json",
                                   body='{"ok": true, "augments": {}}'))
    page.route("**/data/ddragon/**", lambda r: r.fulfill(status=404, body=""))
    page.route("https://ddragon.leagueoflegends.com/**",
               lambda r: r.fulfill(status=404, body=""))
    try:
        page.goto(mock_server.url + "/?ui_mock=1&mode=aram#last-match",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_function(
            "(id) => { const h = document.getElementById(id);"
            " return h && !h.hidden && !!h.querySelector('.pld-card'); }",
            arg=_MOUNT, timeout=10_000)
        page.wait_for_timeout(300)
        failed = page.evaluate(_READ, _MOUNT)
        hits_after_fail = hits["runes"]

        # Inside the back-off: five renders, no new request.
        page.evaluate(_RENDER, [_MOUNT, 5, 0])
        backoff = page.evaluate(_READ, _MOUNT)
        hits_in_backoff = hits["runes"]

        # After the back-off: the route answers, the runes are named.
        current["runes"] = "good"
        page.evaluate(_RENDER, [_MOUNT, 1, _FAIL_TTL_MS + 1000])
        landed = page.evaluate(_READ, _MOUNT)
        hits_after_retry = hits["runes"]

        # Kept: later renders do not ask again.
        page.evaluate(_RENDER, [_MOUNT, 3, 10 * _FAIL_TTL_MS])
        hits_kept = hits["runes"]
        audit = page.evaluate(_AUDIT, _MOUNT)
    finally:
        page.close()
        ctx.close()

    assert not errors, errors[:3]
    # The failed dictionary: the card still paints, runes are blank boxes.
    assert failed["hidden"] is False, failed
    assert failed["names"] == [], failed
    assert failed["blank"] >= 6, failed
    assert failed["spells"] == 2, failed
    assert hits_after_fail >= 1, hits_after_fail
    assert hits_in_backoff == hits_after_fail, (hits_in_backoff,
                                                hits_after_fail)
    assert backoff["names"] == [], backoff
    # The retry names every rune of the fixture's page.
    assert hits_after_retry == hits_after_fail + 1, (hits_after_retry,
                                                     hits_after_fail)
    assert landed["hidden"] is False, landed
    for name in ("Fleet Footwork", "Presence of Mind", "Legend: Bloodline",
                 "Coup de Grace", "Manaflow Band", "Scorch"):
        assert name in landed["names"], landed
    assert landed["spells"] == 2, landed
    assert hits_kept == hits_after_retry, (hits_kept, hits_after_retry)
    # 5-phase audit numbers on the painted card (1920x920 viewport).
    assert audit["page"] <= 0, audit
    assert audit["card"] is not None and audit["card"] <= 0, audit
    assert audit["label"] >= 16 and audit["sub"] >= 16, audit
    assert audit["title"] >= audit["label"], audit
    assert audit["controls"] == 0, audit
