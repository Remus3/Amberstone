"""S144-U-1106: the rune rail of My Pick ends in its card and shows every name.

Two faults of the rail beside the build list on Champ Select. At 360 and
320 px a rune page's name, which never wrapped, pushed the rail and its
"Save as default" button up to 133 px past the card, where the view cuts them.
From 721 px up the name had 140 px of the 297 it needs, so the trees of every
page were cut away, and two pages with one keystone read the same.

THE FIX (web/js/panels/champ_select.js, web/css/panels/champ_select_view.css):
a page's trees stand on a line of their own under its keystone, the rail is
224 px so the longest pair ("Domination / Inspiration") fits that line, and a
keystone too long for its line wraps between words.

The names are the longest ones in data/champion_loadouts.json, which a guard
below reads again.
"""
import json
import re
from pathlib import Path

import pytest

from tests.snapshot_panels.test_my_pick_keeps_its_place_s144u1105 import (
    _fixture,
    _Pick,
    _RUNES,
)

_LOADOUTS = Path(__file__).resolve().parents[2] / "data" / "champion_loadouts.json"
_SIZES = [(1920, 920), (1366, 768), (923, 1280), (721, 900), (720, 900),
          (480, 900), (360, 800), (320, 800)]
_NAMES = [
    ("Lethal Tempo", "Precision", "Domination"),
    ("Lethal Tempo", "Precision", "Resolve"),
    ("Hail of Blades", "Domination", "Inspiration"),     # the longest trees
    ("Grasp of the Undying", "Resolve", "Inspiration"),  # the longest keystone
]
_PAGES = {
    "ok": True,
    "builds": [{"buildId": f"{mode}-collapsed:crit", "label": "Builds for Jinx",
                "recommendedPageId": "p2"} for mode in ("sr", "aram", "arena")],
    "pages": [{"pageId": f"p{i}", "keystone": k, "primary": p, "secondary": s}
              for i, (k, p, s) in enumerate(_NAMES)],
}

# Every word of the rail: the box of each, and whether anything cuts it.
_READ = """() => {
  const view = document.getElementById("view-champ-select");
  const rail = view.querySelector(".csv-rune-side");
  const body = rail.closest(".csv-card-mypick").getBoundingClientRect();
  const r = rail.getBoundingClientRect();
  const button = rail.querySelector(".csv-rune-save-default").getBoundingClientRect();
  const cut = [], split = [];
  const walk = document.createTreeWalker(rail, NodeFilter.SHOW_TEXT);
  for (let n = walk.nextNode(); n; n = walk.nextNode()) {
    for (const m of n.data.matchAll(/[^ \\n]+/g)) {
      const range = document.createRange();
      range.setStart(n, m.index);
      range.setEnd(n, m.index + m[0].length);
      const rects = [...range.getClientRects()];
      if (rects.length > 1) split.push(m[0]);
      for (let el = n.parentElement; el !== rail.parentElement; el = el.parentElement) {
        const box = el.getBoundingClientRect();
        if (getComputedStyle(el).display === "inline") continue;
        if (rects.some((w) => w.left < box.left - 0.5 || w.right > box.right + 0.5
            || w.top < box.top - 4 || w.bottom > box.bottom + 4)) {
          cut.push(m[0]);
          break;
        }
      }
    }
  }
  return {
    cut, split,
    room: [r.left - body.left, body.right - r.right, body.right - button.right],
    opts: [...rail.querySelectorAll(".csv-rune-side-opt")].map((o) => {
      const top = (sel) => {
        const el = o.querySelector(sel);
        return el && Math.round(el.getBoundingClientRect().top);
      };
      // Where the first letter of a line starts, from the icon's left edge.
      const start = (sel) => {
        const range = document.createRange();
        range.selectNodeContents(o.querySelector(sel));
        const icon = o.querySelector(".csv-rune-side-icon").getBoundingClientRect();
        return Math.round(range.getClientRects()[0].left - icon.left);
      };
      return { starts: [start(".csv-rune-side-name"), start(".csv-rune-side-tree")],
               words: o.innerText.split(/\\s+/).join(" ").trim(),
               height: o.getBoundingClientRect().height,
               below: top(".csv-rune-side-tree") > top(".csv-rune-side-name"),
               star: !!o.querySelector(".csv-rune-side-star") };
    }),
    wide: document.documentElement.scrollWidth - innerWidth,
  };
}"""


@pytest.mark.parametrize("size", _SIZES, ids=lambda s: f"{s[0]}x{s[1]}")
@pytest.mark.parametrize("mode", ["sr", "aram", "arena"])
def test_the_rail_ends_in_the_card_with_every_name_whole(
        mock_server, pw_browser, mode, size):
    with _Pick(mock_server, pw_browser, mode, size, pages=_PAGES) as view:
        view.finish()
        got = view.page.evaluate(_READ)
    assert len(got["opts"]) == len(_NAMES)
    for opt, (keystone, primary, secondary) in zip(got["opts"], _NAMES, strict=True):
        assert opt["words"].replace(" *", "").replace("* ", "") == (
            f"{keystone} {primary} / {secondary}")
        assert opt["below"], opt
        # The keystone starts beside its 26 px icon, the trees under the icon.
        assert opt["starts"] == [32, 0], opt
        assert opt["height"] >= 42, opt
    assert [o["star"] for o in got["opts"]] == [False, False, True, False]
    assert got["cut"] == []
    assert got["split"] == []
    assert min(got["room"]) >= 0, got["room"]
    assert got["wide"] <= 0


@pytest.mark.parametrize("width", [360, 320])
def test_the_rail_keeps_its_width_as_the_pages_land(mock_server, pw_browser, width):
    with _Pick(mock_server, pw_browser, "sr", (width, 800)) as view:
        was = view.read()["boxes"][_RUNES]
        now = view.finish()["boxes"][_RUNES]
    assert now[0] == pytest.approx(was[0], abs=0.49)
    assert now[2:] == pytest.approx(was[2:], abs=0.49)


def test_the_build_list_is_still_the_taller_column(mock_server, pw_browser):
    """So the taller rows move no card where the two stand side by side."""
    with _Pick(mock_server, pw_browser, "sr", doc=_fixture("sr")) as view:
        view.finish()
        rail, builds = view.page.evaluate("""() => [".csv-rune-side", ".csv-builds"]
          .map((s) => document.querySelector(".csv-builds-row " + s)
            .getBoundingClientRect().height)""")
    assert rail < builds


def test_the_longest_names_are_the_ones_tested():
    pages = set()

    def walk(node):
        if isinstance(node, dict):
            if node.get("keystone") and node.get("primary"):
                pages.add((node["keystone"], node["primary"], node.get("secondary") or ""))
            node = list(node.values())
        if isinstance(node, list):
            for child in node:
                walk(child)

    walk(json.loads(_LOADOUTS.read_text(encoding="utf-8")))
    assert len(pages) >= 20
    assert max(len(k) for k, _, _ in pages) == max(len(k) for k, _, _ in _NAMES)
    assert max(len(p + s) for _, p, s in pages) == max(len(p + s) for _, p, s in _NAMES)
    assert all(re.fullmatch(r"[A-Za-z' ]+", k) for k, _, _ in pages)
