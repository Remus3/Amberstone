"""
tests/snapshot_panels/test_pgr_loadout_rune_names_s144u728.py
S144-U-728 (s144 uiux): every rune box on the Post Game Review LOADOUT card
(#pgr-loadout-mount, web/js/panels/pgr_loadout.js `_runeIconTag`) has a
name, in real headless Chromium.

WHY. The card names each rune of the reviewed match from
/api/dictionary/runes, which answers 404 / 500 on a missing or unreadable
file (dashboard/routes_dictionary.py); a rune id the dictionary lacks is
the same case for one box. MEASURED on the prior module (headless,
?ui_mock=1&mode=brawl#last-match, the rune dictionary failed): the Runes
row drew 7 blank boxes, each a <span> with title="" and no role, so none
had an accessible name and hover showed nothing - the row said "Runes"
and then nothing about what it drew. The S144-U-444 FUTURE line filed it.

Now each blank box is role="img" with aria-label and title equal to the
rune's dictionary name, else to what the box is ("Keystone", "Rune",
"Secondary tree") followed by " - name unavailable".

Drive paths: /?ui_mock=1&mode=brawl#last-match with the rune dictionary
routed to a 500 (every box blank), and /?ui_mock=1&mode=sr#last-match with
a dictionary that names the keystone and one minor rune (with icons) and
one minor rune without an icon, and lacks the rest. Rune ids are public
game constants; no game, match or player id is used. Icon requests are
answered 404 so the test never reaches the DDragon CDN. The same read
covers the 5-phase audit numbers.
"""
import pytest

from tests.snapshot_panels.conftest import _WS_STUB

_MOUNT = "pgr-loadout-mount"

# Names the SR fixture's keystone (8112) and one minor (8139) with icons,
# one minor (8138) without an icon, and nothing else of its page.
_PARTIAL_TREES = (
    '[{"id": 8100, "name": "Domination", "icon": "",'
    ' "slots": [{"runes": [{"id": 8112, "name": "Electrocute",'
    ' "icon": "perk-images/el.png"}]},'
    ' {"runes": [{"id": 8139, "name": "Taste of Blood",'
    ' "icon": "perk-images/tob.png"}]},'
    ' {"runes": [{"id": 8138, "name": "Eyeball Collection",'
    ' "icon": ""}]}]}]'
)

_READ = """(id) => {
  const host = document.getElementById(id);
  const card = host.querySelector('.pld-card');
  const fs = (sel) => {
    const n = host.querySelector(sel);
    return n ? parseFloat(getComputedStyle(n).fontSize) : 0;
  };
  const box = (n) => ({
    tag: n.tagName.toLowerCase(),
    cls: n.className,
    role: n.getAttribute('role'),
    label: n.getAttribute('aria-label'),
    title: n.getAttribute('title'),
    alt: n.getAttribute('alt'),
    w: n.getBoundingClientRect().width,
    h: n.getBoundingClientRect().height,
  });
  return {
    hidden: host.hidden,
    runes: Array.from(host.querySelectorAll('.pld-rune')).map(box),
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


def _open(pw_browser, mock_server, mode, height, runes_route):
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": height})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.route("**/api/dictionary/runes", runes_route)
    page.route("**/api/dictionary/augments",
               lambda r: r.fulfill(status=200, content_type="application/json",
                                   body='{"ok": true, "augments": {}}'))
    page.route("**/data/ddragon/**", lambda r: r.fulfill(status=404, body=""))
    page.route("https://ddragon.leagueoflegends.com/**",
               lambda r: r.fulfill(status=404, body=""))
    page.goto(mock_server.url + f"/?ui_mock=1&mode={mode}#last-match",
              wait_until="domcontentloaded", timeout=15_000)
    page.wait_for_function(
        "(id) => { const h = document.getElementById(id);"
        " return h && !h.hidden && !h.hasAttribute('aria-busy')"
        " && !!h.querySelector('.pld-card'); }",
        arg=_MOUNT, timeout=10_000)
    page.wait_for_timeout(300)
    return ctx, page, errors


def _audit(r):
    # STRUCTURE: no sideways overflow on the page or the card.
    assert r["page"] <= 0, r
    assert r["card"] is not None and r["card"] <= 0, r
    # TYPOGRAPHY: the card's text at or above the 16px floor.
    assert r["label"] >= 16 and r["sub"] >= 16 and r["title"] >= 16, r
    # HIT-TARGETS: the card holds no control (names are hover / AT only).
    assert r["controls"] == 0, r


@pytest.mark.parametrize("height", [1080, 920])
def test_a_failed_rune_dictionary_still_names_every_box(
        mock_server, pw_browser, height):
    ctx, page, errors = _open(
        pw_browser, mock_server, "brawl", height,
        lambda r: r.fulfill(status=500, content_type="application/json",
                            body='{"error": "read failed"}'))
    try:
        r = page.evaluate(_READ, _MOUNT)
        mount = page.locator("#" + _MOUNT)
        named = {
            name: mount.get_by_role("img", name=name, exact=True).count()
            for name in ("Keystone - name unavailable",
                         "Rune - name unavailable",
                         "Secondary tree - name unavailable")
        }
    finally:
        ctx.close()
    assert not errors, errors[:3]
    assert r["hidden"] is False, r
    # The brawl fixture's page: keystone, 3 primary minors, the secondary
    # tree, 2 secondary runes - all blank.
    assert [b["tag"] for b in r["runes"]] == ["span"] * 7, r["runes"]
    assert [b["label"] for b in r["runes"]] == [
        "Keystone - name unavailable",
        "Rune - name unavailable",
        "Rune - name unavailable",
        "Rune - name unavailable",
        "Secondary tree - name unavailable",
        "Rune - name unavailable",
        "Rune - name unavailable",
    ], r["runes"]
    for b in r["runes"]:
        assert "pld-rune-noimg" in b["cls"], b
        assert b["role"] == "img", b
        assert b["title"] == b["label"], b
        assert b["w"] > 0 and b["h"] > 0, b
    # The accessibility tree reads them as named images.
    assert named == {"Keystone - name unavailable": 1,
                     "Rune - name unavailable": 5,
                     "Secondary tree - name unavailable": 1}, named
    _audit(r)


@pytest.mark.parametrize("height", [1080, 920])
def test_a_partial_rune_dictionary_names_what_it_knows(
        mock_server, pw_browser, height):
    ctx, page, errors = _open(
        pw_browser, mock_server, "sr", height,
        lambda r: r.fulfill(status=200, content_type="application/json",
                            body=_PARTIAL_TREES))
    try:
        r = page.evaluate(_READ, _MOUNT)
        mount = page.locator("#" + _MOUNT)
        eyeball = mount.get_by_role(
            "img", name="Eyeball Collection", exact=True).count()
    finally:
        ctx.close()
    assert not errors, errors[:3]
    assert r["hidden"] is False, r
    got = [(b["tag"], b["label"] if b["tag"] == "span" else b["alt"],
            b["title"]) for b in r["runes"]]
    # SR fixture page: 8112 key, 8139 / 8138 / 8135 minors, style 8200,
    # 8210 / 8237 secondary. Icons 404 but the tags are still images.
    assert got == [
        ("img", "Electrocute", "Electrocute"),
        ("img", "Taste of Blood", "Taste of Blood"),
        ("span", "Eyeball Collection", "Eyeball Collection"),
        ("span", "Rune - name unavailable", "Rune - name unavailable"),
        ("span", "Secondary tree - name unavailable",
         "Secondary tree - name unavailable"),
        ("span", "Rune - name unavailable", "Rune - name unavailable"),
        ("span", "Rune - name unavailable", "Rune - name unavailable"),
    ], got
    for b in r["runes"]:
        if b["tag"] == "span":
            assert b["role"] == "img", b
        else:
            assert b["role"] is None and b["label"] is None, b
    assert eyeball == 1, eyeball
    _audit(r)
