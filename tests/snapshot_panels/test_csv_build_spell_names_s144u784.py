"""Pin the Champ Select build-row summoner spells as named images.

tests/snapshot_panels/test_csv_build_spell_names_s144u784.py
S144-U-784 (s144 uiux), found by a headless ?ui_mock=1 sweep of 21 views
(img without alt, interactive element without a name, sub-floor text,
clipped text) at 1920x920.
Measured on the parent (headless Chromium, /?ui_mock=1&mode=aram
#champ-select, web/js/panels/champ_select.js the legacy build row):
  - each summoner spell icon was `<img class="csv-build-spell" title=...>`
    with NO alt attribute, the one img on the page without one; its
    siblings in the same file (the D / F current-spell icons and the
    picker cells) carry alt="<spell name>". An img with no alt is
    non-conforming HTML and leaves the name to the title fallback;
  - a spell id with no icon painted `<span class="csv-build-spell empty"
    title="spell <id>">?</span>`, so the row (role=button, named from its
    content) read "... ?" to a screen reader: the hover title never
    reached the name.

Ruling pinned here:
  - the icon carries alt equal to its hover title (the spell name, plus
    the swap reason when the adaptive swap fired), so the row's accessible
    name is unchanged ("<label> <keystone> Flash Mark") and the markup
    conforms;
  - the no-icon slot keeps its visible "?" (aria-hidden) and names the
    spell with a visually hidden word equal to its title, so the row reads
    "... Flash spell 99999", never "?";
  - 5-phase audit pins: the spell column keeps its 20 px icons, the "?"
    keeps its size, no page horizontal overflow, zero page errors.
Synthetic fixture values only (RM-906).
"""
from __future__ import annotations

import json
from pathlib import Path

from tests.snapshot_panels.conftest import _WS_STUB

_ROOT = Path(__file__).resolve().parents[2]
_FIXTURE = _ROOT / "web" / "data" / "ui_mock" / "champ_select_aram.json"
VIEWPORT = {"width": 1920, "height": 920}
_UNKNOWN_ID = 99999

_READ = """() => {
  const row = document.querySelector('.csv-build-row[role=button]');
  const spells = row ? [...row.querySelectorAll('.csv-build-spells > *')] : [];
  return {
    spells: spells.map((el) => {
      const r = el.getBoundingClientRect();
      const glyph = el.querySelector('[aria-hidden=true]');
      const word = el.querySelector('.csv-build-spell-name');
      const wr = word ? word.getBoundingClientRect() : null;
      return {
        tag: el.tagName.toLowerCase(),
        hasAlt: el.hasAttribute('alt'),
        alt: el.getAttribute('alt'),
        title: el.getAttribute('title'),
        w: r.width, h: r.height,
        glyph: glyph ? glyph.textContent : null,
        glyphFs: glyph ? getComputedStyle(glyph).fontSize : null,
        word: word ? word.textContent : null,
        wordW: wr ? wr.width : null,
        wordH: wr ? wr.height : null,
      };
    }),
    overflowX: document.documentElement.scrollWidth
      > document.documentElement.clientWidth,
  };
}"""


def _ax_row_names(ctx, page) -> list:
    cdp = ctx.new_cdp_session(page)
    nodes = cdp.send("Accessibility.getFullAXTree")["nodes"]
    return [
        (n.get("name") or {}).get("value", "")
        for n in nodes
        if (n.get("role") or {}).get("value") == "button"
        and "Lethal Tempo" in (n.get("name") or {}).get("value", "")
    ]


def _open(pw_browser, mock_server, summoners=None):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport=VIEWPORT)
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    if summoners is not None:
        body = json.loads(_FIXTURE.read_text(encoding="utf-8"))
        for v in body["build_variants"]["Jinx|aram"]:
            v["summoners"] = list(summoners)
        page.route(
            "**/data/ui_mock/champ_select_aram.json",
            lambda route: route.fulfill(
                status=200, content_type="application/json",
                body=json.dumps(body)),
        )
    page.goto(mock_server.url + "/?ui_mock=1&mode=aram#champ-select",
              wait_until="domcontentloaded", timeout=15_000)
    page.wait_for_selector(".csv-build-row[role=button] .csv-build-spells",
                           timeout=10_000)
    return ctx, page, errors


def test_fixture_premise_flash_and_mark():
    body = json.loads(_FIXTURE.read_text(encoding="utf-8"))
    assert body["build_variants"]["Jinx|aram"][0]["summoners"] == [4, 32]


def test_spell_icons_carry_alt_equal_to_title(pw_browser, mock_server):
    ctx, page, errors = _open(pw_browser, mock_server)
    try:
        got = page.evaluate(_READ)
        names = _ax_row_names(ctx, page)
    finally:
        ctx.close()
    assert [s["tag"] for s in got["spells"]] == ["img", "img"], got
    for s in got["spells"]:
        assert s["hasAlt"], s
        assert s["alt"] == s["title"], s
        assert (s["w"], s["h"]) == (20, 20), s
    assert [s["alt"] for s in got["spells"]] == ["Flash", "Mark"]
    assert names and names[0].endswith("Flash Mark"), names
    assert not got["overflowX"]
    assert errors == []


def test_unknown_spell_named_not_question_mark(pw_browser, mock_server):
    ctx, page, errors = _open(pw_browser, mock_server,
                              summoners=[4, _UNKNOWN_ID])
    try:
        got = page.evaluate(_READ)
        names = _ax_row_names(ctx, page)
    finally:
        ctx.close()
    img, slot = got["spells"]
    assert img["tag"] == "img" and img["alt"] == "Flash", img
    assert slot["tag"] == "span", slot
    assert slot["title"] == f"spell {_UNKNOWN_ID}", slot
    assert slot["glyph"] == "?", slot
    assert slot["glyphFs"] == "11px", slot
    assert slot["word"] == f"spell {_UNKNOWN_ID}", slot
    assert slot["wordW"] <= 1 and slot["wordH"] <= 1, slot
    assert (slot["w"], slot["h"]) == (20, 20), slot
    assert names, names
    assert names[0].endswith(f"Flash spell {_UNKNOWN_ID}"), names
    assert "?" not in names[0], names
    assert not got["overflowX"]
    assert errors == []
