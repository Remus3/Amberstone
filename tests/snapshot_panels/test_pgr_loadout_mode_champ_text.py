"""
tests/snapshot_panels/test_pgr_loadout_mode_champ_text.py
S144-U-458 (s144 uiux): the Post Game Review LOADOUT card
(#pgr-loadout-mount, web/js/panels/pgr_loadout.js) reads the stored game
mode and champion name only when each is honest text, in real headless
Chromium.

WHY. _isAugmentMode tested `/CHERRY|ARENA/i` against String(match.mode),
so a list ["Arena"], a nested list or any object whose toString says
"ARENA" passed as an Arena match: the card swapped the rune row for the
augment row, and on a Summoner's Rift match (no picked augments) the rune
page vanished, leaving the spells under an "augments + spells" subtitle.
_cardHtml painted `match.champion || ''` through String(), so 5, true, a
list or an object painted "5 . ", "true . ", "Ahri . " or
"[object Object] . " ahead of the subtitle, and a blank name painted a
dangling " . ". MEASURED red on the prior module with this file.

Now one reader, _textOf (a trimmed string, else ""), feeds both: a mode
that is not text is not Arena (the picked augments still decide on their
own), and a champion that is not text, or is blank, leaves the
"<champion> . " prefix out.

Drive path: /?ui_mock=1&mode=sr#last-match and the committed SR / Arena
Post Game Review fixtures, with mode / champion swapped per case in the
page. Rune ids and augment ids are public game constants; no game, match
or player id is used. Icon requests are answered 404 so the test never
reaches the DDragon CDN. The same read covers the 5-phase audit numbers.
"""
from tests.snapshot_panels.conftest import _WS_STUB

_MOUNT = "pgr-loadout-mount"

_TREES = (
    '[{"id": 8100, "name": "Domination", "icon": "perk-images/d.png",'
    ' "slots": [{"runes": [{"id": 8112, "name": "Electrocute",'
    ' "icon": "perk-images/e.png"}]}]}]'
)
_AUGS = (
    '{"ok": true, "augments": {'
    '"51": {"name": "Aug A", "icon_url": "/x/a.png", "rarity": "kGold"},'
    '"150": {"name": "Aug B", "icon_url": "/x/b.png", "rarity": "kSilver"},'
    '"170": {"name": "Aug C", "icon_url": "/x/c.png", "rarity": "kGold"},'
    '"250": {"name": "Aug D", "icon_url": "/x/d.png", "rarity": "kPrism"}'
    '}}'
)

# Each case: [fixture, field, value-builder source]. The value is built in
# the page so a list / object / toString-carrying object reaches the module
# exactly as a parsed payload (or a mutated one) would.
_CASES = [
    ["sr", "mode", "'Ranked Solo'"],
    ["sr", "mode", "['Arena']"],
    ["sr", "mode", "[['CHERRY']]"],
    ["sr", "mode", "({ toString() { return 'ARENA'; } })"],
    ["sr", "mode", "5"],
    ["sr", "mode", "true"],
    ["sr", "mode", "null"],
    ["sr", "mode", "'ARENA'"],
    ["sr", "mode", "' cherry '"],
    ["arena", "mode", "'ARENA'"],
    ["arena", "mode", "['Arena']"],
    ["sr", "champion", "'Ahri'"],
    ["sr", "champion", "'  Ahri  '"],
    ["sr", "champion", "5"],
    ["sr", "champion", "true"],
    ["sr", "champion", "({})"],
    ["sr", "champion", "['Ahri']"],
    ["sr", "champion", "'   '"],
    ["sr", "champion", "null"],
]

_RUN = """async ([id, cases]) => {
  const m = await import('/js/panels/pgr_loadout.js');
  const base = {};
  for (const fx of ['sr', 'arena']) {
    base[fx] = await (await fetch('/data/ui_mock/last_match_' + fx + '.json'))
      .json();
  }
  const out = [];
  for (const [fx, field, src] of cases) {
    const data = JSON.parse(JSON.stringify(base[fx]));
    data.match[field] = (0, eval)('(' + src + ')');
    let err = null;
    try {
      m.renderPgrLoadout(data);
    } catch (e) {
      err = String(e);
    }
    await new Promise((r) => setTimeout(r, 120));
    const host = document.getElementById(id);
    const sub = host.querySelector('.pld-sub');
    out.push({
      fx, field, src, err,
      hidden: host.hidden,
      sub: sub ? sub.textContent : null,
      runes: !!host.querySelector('.pld-row-runes'),
      augs: host.querySelectorAll('.pld-aug').length,
      spells: host.querySelectorAll('.pld-spell').length,
    });
  }
  return out;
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

_RUNE_SUB = "runes + spells (descriptive)"
_AUG_SUB = "augments + spells (descriptive)"


def _render(mock_server, pw_browser):
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.route("**/api/dictionary/runes",
               lambda r: r.fulfill(status=200, content_type="application/json",
                                   body=_TREES))
    page.route("**/api/dictionary/augments",
               lambda r: r.fulfill(status=200, content_type="application/json",
                                   body=_AUGS))
    page.route("**/data/ddragon/**", lambda r: r.fulfill(status=404, body=""))
    page.route("**/x/*.png", lambda r: r.fulfill(status=404, body=""))
    page.route("https://ddragon.leagueoflegends.com/**",
               lambda r: r.fulfill(status=404, body=""))
    try:
        page.goto(mock_server.url + "/?ui_mock=1&mode=sr#last-match",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_function(
            "(id) => { const h = document.getElementById(id);"
            " return h && !h.hidden && !h.hasAttribute('aria-busy')"
            " && !!h.querySelector('.pld-card'); }",
            arg=_MOUNT, timeout=10_000)
        page.wait_for_timeout(300)
        rows = page.evaluate(_RUN, [_MOUNT, _CASES])
        # Leave the honest SR card painted for the audit read.
        page.evaluate(_RUN, [_MOUNT, [_CASES[0]]])
        audit = page.evaluate(_AUDIT, _MOUNT)
    finally:
        page.close()
        ctx.close()
    return rows, audit, errors


def _row(rows, fx, field, src):
    for r in rows:
        if (r["fx"], r["field"], r["src"]) == (fx, field, src):
            return r
    raise AssertionError((fx, field, src))


def test_pgr_loadout_mode_and_champion_read_only_honest_text(
        mock_server, pw_browser):
    rows, audit, errors = _render(mock_server, pw_browser)

    assert not errors, errors[:3]
    assert len(rows) == len(_CASES), rows
    for r in rows:
        assert r["err"] is None, r
        assert r["hidden"] is False, r
        assert r["spells"] == 2, r

    # Honest SR mode: the rune page.
    sr = _row(rows, "sr", "mode", "'Ranked Solo'")
    assert sr["runes"] is True and sr["augs"] == 0, sr
    assert sr["sub"] == "Ahri . " + _RUNE_SUB, sr

    # A mode that is not text is never Arena: the rune page stays.
    for src in ("['Arena']", "[['CHERRY']]",
                "({ toString() { return 'ARENA'; } })", "5", "true", "null"):
        r = _row(rows, "sr", "mode", src)
        assert r["runes"] is True, r
        assert r["augs"] == 0, r
        assert r["sub"] == "Ahri . " + _RUNE_SUB, r

    # Honest Arena text still reads as Arena (positive controls).
    for src in ("'ARENA'", "' cherry '"):
        r = _row(rows, "sr", "mode", src)
        assert r["runes"] is False, r
        assert r["sub"] == "Ahri . " + _AUG_SUB, r
    ar = _row(rows, "arena", "mode", "'ARENA'")
    assert ar["runes"] is False and ar["augs"] == 4, ar
    assert ar["sub"] == "Jinx . " + _AUG_SUB, ar
    # Picked augments decide on their own, whatever the mode holds.
    ar2 = _row(rows, "arena", "mode", "['Arena']")
    assert ar2["runes"] is False and ar2["augs"] == 4, ar2

    # Champion: honest text (trimmed) heads the subtitle; anything else,
    # or a blank, leaves the prefix out.
    for src in ("'Ahri'", "'  Ahri  '"):
        r = _row(rows, "sr", "champion", src)
        assert r["sub"] == "Ahri . " + _RUNE_SUB, r
    for src in ("5", "true", "({})", "['Ahri']", "'   '", "null"):
        r = _row(rows, "sr", "champion", src)
        assert r["sub"] == _RUNE_SUB, r
        assert r["runes"] is True, r

    # 5-phase audit numbers on the painted card (1920x920 viewport).
    assert audit["page"] <= 0, audit
    assert audit["card"] is not None and audit["card"] <= 0, audit
    assert audit["label"] >= 16 and audit["sub"] >= 16, audit
    assert audit["title"] >= audit["label"], audit
    assert audit["controls"] == 0, audit
