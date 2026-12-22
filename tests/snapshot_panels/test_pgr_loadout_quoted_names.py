"""
tests/snapshot_panels/test_pgr_loadout_quoted_names.py
S144-U-552 (s144 uiux, closes S144-U-536): the Post Game Review LOADOUT
card (#pgr-loadout-mount, web/js/panels/pgr_loadout.js) writes every
rune, augment and spell name into its title="" / alt="" attributes
verbatim, in real headless Chromium.

WHY. The module's _escHtml (innerHTML of a textContent node) escapes
& < > but not the double quote, and its output lands inside double-quoted
attributes: a rune or augment name holding a quote was cut short at it
and the rest of the name spilled into stray attributes (the S144-U-535
defect of pgr_build_wpa.js, filed here as S144-U-536). The rune icon src
and its onerror fallback took the dictionary icon path raw, so a quote
there broke the tag the same way. MEASURED red on the prior module.

Drive path: /?ui_mock=1&mode=sr#last-match and the committed SR / Arena
Post Game Review fixtures with /api/dictionary/runes and
/api/dictionary/augments routed to dictionaries that name the fixtures'
own rune / augment ids with quoted names. Rune, augment and spell ids are
public game constants; no game, match or player id is used. Icon requests
are answered 404 so the test never reaches a CDN. The same read covers
the 5-phase audit numbers at 1920x1080 and 1920x920.
"""
import json

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

_MOUNT = "pgr-loadout-mount"

_Q_KEY = 'Quote "and" <tag>'
_Q_MINOR = 'Minor "B" & co'
_Q_STYLE = 'Sor"cery'
_Q_AUG = 'Aug "A" <b>'
_Q_AUG_ICON = '/x/a".png'

# The SR fixture's rune page: keystone 8112, minors 8139 / 8138 / 8135,
# sub style 8200, secondary 8210 / 8237. 8139 has no icon (the no-image
# span). Plain names elsewhere are the positive controls.
_TREES = json.dumps([
    {"id": 8100, "name": "Domination", "icon": "perk-images/d.png",
     "slots": [
         {"runes": [{"id": 8112, "name": _Q_KEY,
                     "icon": "perk-images/e.png"}]},
         {"runes": [{"id": 8139, "name": _Q_MINOR, "icon": ""},
                    {"id": 8138, "name": "Eyeball", "icon": "perk-images/f.png"},
                    {"id": 8135, "name": "Hunter", "icon": "perk-images/g.png"}]},
     ]},
    {"id": 8200, "name": _Q_STYLE, "icon": "perk-images/s.png",
     "slots": [{"runes": [{"id": 8210, "name": "Transcendence",
                           "icon": "perk-images/t.png"},
                          {"id": 8237, "name": "Scorch",
                           "icon": "perk-images/h.png"}]}]},
])
_AUGS = json.dumps({"ok": True, "augments": {
    "51": {"name": _Q_AUG, "icon_url": _Q_AUG_ICON, "rarity": "kGold"},
    "150": {"name": "Aug B", "icon_url": "/x/b.png", "rarity": "kSilver"},
    "170": {"name": "Aug C", "icon_url": "/x/c.png", "rarity": "kGold"},
    "250": {"name": "Aug D", "icon_url": "/x/d.png", "rarity": "kPrism"},
}})

_READ = """(id) => {
  const host = document.getElementById(id);
  // data-cdn and style are set at run time by the 404 fallback; every
  // other attribute is authored, so a stray one is a broken tag.
  const attrs = (n) => Array.from(n.attributes).map((a) => a.name)
    .filter((a) => a !== 'data-cdn' && a !== 'style').sort();
  const node = (n) => ({
    tag: n.tagName.toLowerCase(),
    cls: n.className,
    attrs: attrs(n),
    title: n.getAttribute('title'),
    label: n.getAttribute('aria-label'),
    alt: n.getAttribute('alt'),
    src: n.getAttribute('src'),
    rarity: n.getAttribute('data-rarity'),
    onerror: n.getAttribute('onerror'),
    text: n.textContent,
  });
  const card = host.querySelector('.pld-card');
  const fs = (sel) => {
    const n = host.querySelector(sel);
    return n ? parseFloat(getComputedStyle(n).fontSize) : 0;
  };
  return {
    hidden: host.hidden,
    runes: Array.from(host.querySelectorAll('.pld-rune')).map(node),
    augs: Array.from(host.querySelectorAll('.pld-aug')).map(node),
    augImgs: Array.from(host.querySelectorAll('.pld-aug-icon')).map(node),
    augNames: Array.from(host.querySelectorAll('.pld-aug-name'))
      .map((n) => n.textContent),
    spells: Array.from(host.querySelectorAll('.pld-spell')).map(node),
    stray: host.querySelectorAll('.pld-card *').length
      - host.querySelectorAll(
        '.pld-head, .pld-title, .pld-sub, .pld-row, .pld-label, .pld-icons,'
        + ' .pld-group, .pld-sep, .pld-rune, .pld-augs, .pld-aug,'
        + ' .pld-aug-icon, .pld-aug-name, .pld-spell').length,
    page: document.documentElement.scrollWidth
      - document.documentElement.clientWidth,
    card: card ? card.scrollWidth - card.clientWidth : null,
    label: fs('.pld-label'),
    controls: host.querySelectorAll('button, a, input, select, [tabindex]')
      .length,
  };
}"""

_SWAP = """async ([id, fx]) => {
  const m = await import('/js/panels/pgr_loadout.js');
  const data = await (await fetch('/data/ui_mock/last_match_' + fx + '.json'))
    .json();
  m.renderPgrLoadout(data);
  await new Promise((r) => setTimeout(r, 200));
}"""

# In-page unit over the module's own tag builders: a dictionary icon path
# holding a double quote and an apostrophe still yields one well-formed
# img whose src is the path, and whose onerror falls back to the CDN with
# the same path.
_UNIT = """async () => {
  const m = await import('/js/panels/pgr_loadout.js');
  const t = m.__test;
  const icon = 'perk-images/q"u\\'ote.png';
  const html = t._runeIconTag(1, { '1': { name: 'N "q"', icon } }, {});
  const box = document.createElement('div');
  box.innerHTML = html;
  document.body.appendChild(box);
  const imgs = box.querySelectorAll('img');
  const img = imgs[0];
  const src0 = img ? img.getAttribute('src') : null;
  const t0 = Date.now();
  while (img && img.style.display !== 'none' && Date.now() - t0 < 4000) {
    await new Promise((r) => setTimeout(r, 50));
  }
  const res = {
    cdnTried: img ? (img.dataset.cdn || null) : null,
    finalSrc: img ? img.getAttribute('src') : null,
    display: img ? img.style.display : null,
  };
  box.remove();
  return {
    ...res,
    count: box.children.length,
    imgs: imgs.length,
    attrs: img ? Array.from(img.attributes).map((a) => a.name)
      .filter((a) => a !== 'data-cdn' && a !== 'style').sort() : [],
    src: src0,
    title: img ? img.getAttribute('title') : null,
    alt: img ? img.getAttribute('alt') : null,
    onerror: img ? img.getAttribute('onerror') : null,
    icon,
  };
}"""

_RUNE_CDN = "https://ddragon.leagueoflegends.com/cdn/img/"
_IMG_ATTRS = ["alt", "class", "loading", "onerror", "src", "title"]


def _route(page):
    page.route("**/api/dictionary/runes",
               lambda r: r.fulfill(status=200, content_type="application/json",
                                   body=_TREES))
    page.route("**/api/dictionary/augments",
               lambda r: r.fulfill(status=200, content_type="application/json",
                                   body=_AUGS))
    page.route("**/data/ddragon/**", lambda r: r.fulfill(status=404, body=""))
    page.route("**/x/*", lambda r: r.fulfill(status=404, body=""))
    page.route("https://ddragon.leagueoflegends.com/**",
               lambda r: r.fulfill(status=404, body=""))


def _render(mock_server, pw_browser, height):
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": height})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    _route(page)
    try:
        page.goto(mock_server.url + "/?ui_mock=1&mode=sr#last-match",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_function(
            "(id) => { const h = document.getElementById(id);"
            " return h && !h.hidden && !h.hasAttribute('aria-busy')"
            " && !!h.querySelector('.pld-card'); }",
            arg=_MOUNT, timeout=10_000)
        page.wait_for_timeout(300)
        page.evaluate(_SWAP, [_MOUNT, "sr"])
        sr = page.evaluate(_READ, _MOUNT)
        page.evaluate(_SWAP, [_MOUNT, "arena"])
        arena = page.evaluate(_READ, _MOUNT)
        unit = page.evaluate(_UNIT)
    finally:
        page.close()
        ctx.close()
    return sr, arena, unit, errors


@pytest.mark.parametrize("height", [1080, 920])
def test_pgr_loadout_names_reach_their_attributes_verbatim(
        mock_server, pw_browser, height):
    sr, arena, unit, errors = _render(mock_server, pw_browser, height)
    assert not errors, errors[:3]

    # --- SR: the rune page --------------------------------------------
    assert sr["hidden"] is False, sr
    assert sr["stray"] == 0, sr
    titles = [r["title"] for r in sr["runes"]]
    assert titles == [_Q_KEY, _Q_MINOR, "Eyeball", "Hunter", _Q_STYLE,
                      "Transcendence", "Scorch"], titles
    for r in sr["runes"]:
        if r["tag"] == "img":
            assert r["attrs"] == _IMG_ATTRS, r
            assert r["alt"] == r["title"], r
        else:
            # The no-image rune carries its name on the span title and,
            # as a role="img" box, on aria-label (S144-U-728).
            assert r["tag"] == "span", r
            assert r["attrs"] == ["aria-label", "class", "role", "title"], r
            assert r["label"] == r["title"], r
            assert "pld-rune-noimg" in r["cls"], r
    key = sr["runes"][0]
    assert key["tag"] == "img" and "pld-rune-key" in key["cls"], key
    assert key["src"].endswith("perk-images/e.png"), key
    assert len(sr["spells"]) == 2, sr
    for s in sr["spells"]:
        assert s["attrs"] == _IMG_ATTRS, s
        assert s["title"] and s["alt"] == s["title"], s

    # --- Arena: the augment row ---------------------------------------
    assert arena["hidden"] is False, arena
    assert arena["stray"] == 0, arena
    assert [a["title"] for a in arena["augs"]] == [
        _Q_AUG, "Aug B", "Aug C", "Aug D"], arena["augs"]
    assert arena["augNames"] == [_Q_AUG, "Aug B", "Aug C", "Aug D"], arena
    for a in arena["augs"]:
        assert a["attrs"] == ["class", "data-rarity", "title"], a
    assert [a["rarity"] for a in arena["augs"]] == [
        "gold", "silver", "gold", "prism"], arena["augs"]
    first = arena["augImgs"][0]
    assert first["src"] == _Q_AUG_ICON, first
    assert first["attrs"] == ["alt", "class", "loading", "onerror", "src"], first
    assert first["alt"] == "", first

    # --- unit: an icon path holding both quote kinds ------------------
    assert unit["count"] == 1 and unit["imgs"] == 1, unit
    assert unit["attrs"] == _IMG_ATTRS, unit
    assert unit["src"].endswith(unit["icon"]), unit
    assert unit["title"] == 'N "q"' and unit["alt"] == 'N "q"', unit
    # The local copy 404s; onerror swaps in the CDN copy of the same path
    # (which 404s too, so the icon hides) - the fallback ran, unbroken.
    assert unit["cdnTried"] == "1", unit
    assert unit["finalSrc"] == _RUNE_CDN + unit["icon"], unit
    assert unit["display"] == "none", unit

    # --- 5-phase audit numbers ----------------------------------------
    for view in (sr, arena):
        assert view["page"] <= 0, view
        assert view["card"] is not None and view["card"] <= 0, view
        assert view["label"] >= 16, view
        assert view["controls"] == 0, view
