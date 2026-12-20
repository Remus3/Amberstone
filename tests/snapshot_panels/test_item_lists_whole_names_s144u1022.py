"""S144-U-1022: an item list on the dashboard never splits an item name.

tests/snapshot_panels/test_item_lists_whole_names_s144u1022.py

Two lists were one run of text and broke at any space:
  - the TFT Active Match board tile (active_match.js _amTftBoardNode), where a
    crafted set read "Blue Buff / Giant" over "Slayer / Infinity Edge";
  - the "Usual" line of the Champ Select personal build card
    (personal_build.js), where "Rapid" / "Firecannon" broke at 1280.
Each name is now one part that carries its own comma, so a line breaks only
between names. A name wider than its whole column still wraps inside itself.
The tile's " / " became ", " because a slash can end up alone on a line.

The harness's stub font is registered as "Segoe UI", so the "host" face opens
the page without it to read the type a player sees (S144-U-1019); that face
ships with Windows only. The numbers are in
docs/qa/UI_UX_PROGRAM_QA_2026-07-22.md under S144-U-1022.
"""
from __future__ import annotations

import copy
import json
import sys

import pytest

from tests.snapshot_panels.conftest import _WS_STUB, WEB_DIR
from tests.snapshot_panels.test_champ_select_personal_build_whole_text import _LONG

_ROUND = json.loads(
    (WEB_DIR / "data" / "ui_mock" / "active_match_tft_round.json").read_text(encoding="utf-8"))
_SIZES = {"1920": (1920, 920), "1440": (1440, 900), "1280": (1280, 800), "923": (923, 1280),
          "360": (360, 800)}
_FACES = ("stub", "host") if sys.platform == "win32" else ("stub",)
# Crafted Set 18 sets (data/meta/tft_set18_cdragon.json) that broke a name which
# fits the 142 px tile, in one face or the other, plus a one-word and a
# wider-than-the-tile name.
_SETS = (
    ["Blue Buff", "Giant Slayer", "Infinity Edge"],
    ["Red Buff", "Last Whisper", "Void Staff"],
    ["Void Staff", "Edge of Night", "Blue Buff"],
    ["Crownguard", "Spear of Shojin", "Red Buff"],
    ["Bloodthirster", "Adaptive Helm", "Titan's Resolve"],
    ["Quicksilver", "Dragon's Claw", "Hand Of Justice"],
    ["Guinsoo's Rageblade", "Blue Buff", "Ionic Spark"],
)

# Per list: its text, the centre of each painted character's line, and how wide
# each name with its comma would be on one line in the same type.
_READ = r"""([sel, label]) => [...document.querySelectorAll(sel)].filter((e) => e.checkVisibility()).map((el) => {
  const it = document.createTreeWalker(el, NodeFilter.SHOW_TEXT), tops = [];
  let text = '';
  for (let n; (n = it.nextNode());) {
    if (label && n.parentElement.closest(label)) continue;
    for (let i = 0; i < n.data.length; i += 1) {
      const r = document.createRange();
      r.setStart(n, i); r.setEnd(n, i + 1);
      const b = r.getClientRects()[0];
      text += n.data[i];
      tops.push(b && n.data[i].trim() ? b.top + b.height / 2 : null);
    }
  }
  const probe = document.createElement('span');
  probe.style.cssText = 'position:absolute;white-space:nowrap;visibility:hidden';
  el.appendChild(probe);
  const px = (s) => { probe.textContent = s; return probe.getBoundingClientRect().width; };
  const wide = Object.fromEntries(text.trim().split(/,\s+| \/ /).map((p) => [p, px(p + ',')]));
  const face = [px('iiiiiiii'), px('MMMMMMMM')];
  probe.remove();
  return { text, tops, wide, face, room: el.clientWidth, over: el.scrollWidth - el.clientWidth,
           pageOver: document.documentElement.scrollWidth - innerWidth };
})"""


def _open(browser, url, viewport, query, ready, body=None):
    ctx = browser.new_context(viewport={"width": viewport[0], "height": viewport[1]})
    ctx.set_default_timeout(15_000)
    page = ctx.new_page()
    errors: list[str] = []
    page.add_init_script(_WS_STUB)
    page.on("pageerror", lambda err: errors.append(str(err)))
    if body is not None:
        page.route("**/active_match_tft_round.json*", lambda route: route.fulfill(
            status=200, content_type="application/json", body=json.dumps(body)))
    page.goto(f"{url}/?{query}", wait_until="domcontentloaded")
    page.wait_for_selector(ready, state="visible")
    page.evaluate("() => document.fonts.ready.then(() => true)")
    return ctx, page, errors


def _crafted() -> dict:
    data = copy.deepcopy(_ROUND)
    board = data["coach"]["tft_board"]
    assert len(board) == len(_SETS)
    for unit, items in zip(board, _SETS, strict=True):
        unit["items"] = list(items)
    return data


@pytest.fixture(scope="module")
def painted(mock_server, pw_browser):
    out = {}
    mock_server._store["data"] = {}
    for face in _FACES:
        browser = pw_browser._browser if face == "host" else pw_browser
        for size, viewport in _SIZES.items():
            for name, body in (("recorded", None), ("crafted", _crafted())):
                ctx, page, errors = _open(
                    browser, mock_server.url, viewport, "ui_mock=1&mode=tft_round#active-match",
                    "#am-build-body .am-tft-unit", body)
                out[face, f"board-{name}", size] = page.evaluate(
                    _READ, ["#am-build-body .am-tft-unit-items:not(.is-empty)", ""])
                ctx.close()
                assert not errors, errors[:3]
            ctx, page, errors = _open(
                browser, mock_server.url, viewport, "ui_mock=1&mode=sr#champ-select",
                "#csv-personal-build .pbw-usual-build")
            read = [".pbw-usual-build", ".pbw-usual-label"]
            out[face, "usual-served", size] = page.evaluate(_READ, read)
            # One evaluate: a page tick between the render and the read could
            # paint the served payload back.
            out[face, "usual-long", size] = page.evaluate(
                """async ([p, read]) => {
                  const m = await import('/js/panels/personal_build.js');
                  m._resetPersonalBuild();
                  m.renderPersonalBuild(document.getElementById('csv-personal-build'), p);
                  return (""" + _READ + """)(read);
                }""", [_LONG, read])
            ctx.close()
            assert not errors, errors[:3]
    return out


_LISTS = {"board-recorded": 3, "board-crafted": 7, "usual-served": 1, "usual-long": 1}
_CASES = [pytest.param(f, n, s, id=f"{f}-{n}-{s}") for f in _FACES for n in _LISTS for s in _SIZES]


@pytest.mark.parametrize("face", _FACES)
def test_each_face_is_the_one_it_says(painted, face):
    """The stub draws every letter one width; a real face does not."""
    thin, wide = painted[face, "board-recorded", "1920"][0]["face"]
    assert (wide > 2 * thin > 0) if face == "host" else (abs(wide - thin) < 0.5 < thin), (thin, wide)


@pytest.mark.parametrize(("face", "name", "size"), _CASES)
def test_a_list_breaks_only_between_names(painted, face, name, size):
    lines = painted[face, name, size]
    assert len(lines) == _LISTS[name], lines
    bad = []
    for line in lines:
        assert line["over"] <= 0 and line["pageOver"] <= 0, (line["text"], line["over"], line["pageOver"])
        for part, width in line["wide"].items():
            at = line["text"].index(part)
            tops = [t for t in line["tops"][at:at + len(part) + 1] if t is not None]
            if width <= line["room"] and max(tops) - min(tops) > 8:
                bad.append(f"{line['text'].strip()!r}: {part!r} splits")
    assert not bad, "\n".join(bad)


def test_the_words_are_the_names_joined_by_commas(painted):
    """Keep every name, in order, and the plain text a copy or a search reads."""
    for face in _FACES:
        assert [x["text"] for x in painted[face, "board-crafted", "1920"]] == [", ".join(s) for s in _SETS]
        assert painted[face, "board-recorded", "1920"][0]["text"] == "B.F. Sword, Guinsoo's Rageblade"
        assert painted[face, "usual-served", "1920"][0]["text"].strip() == (
            "Infinity Edge, Kraken Slayer, Rapid Firecannon, Berserker's Greaves")
        assert painted[face, "usual-long", "1920"][0]["text"].strip() == (
            "Berserker's Greaves, Infinity Edge, Lord Dominik's Regards, Phantom Dancer, "
            "Mercurial Scimitar, Bloodthirster")


def test_some_name_is_wider_than_its_tile_and_still_whole(painted):
    """Control: the part that cannot fit wraps inside itself and is never cut."""
    for face in _FACES:
        line = painted[face, "board-crafted", "1920"][6]
        assert line["wide"]["Guinsoo's Rageblade"] > line["room"], line
        assert line["over"] <= 0, line
