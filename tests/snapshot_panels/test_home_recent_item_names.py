"""
tests/snapshot_panels/test_home_recent_item_names.py.

Every item icon on a Home RECENT card names its item (session 144, lane
uiux, S144-U-547, closes S144-U-546).

The Home RECENT card (web/js/main.js `_homeRenderRecent`) drew its build
strip as `.home-recent-item-icon` images with alt="" and no title, so each
card's build was six anonymous icons: nothing to hover and nothing in the
accessibility tree (the S144-U-539 Team Comp defect on another surface).

Rule pinned here:
- an item icon names its item from the items index (ITEMS.byId,
  web/data/items_index.json) on its alt and title;
- an id the index does not know stays unnamed (alt "", no title): nothing
  is invented, and a quoted name with markup is set as text, never parsed;
- if the cards drew before the index landed, the icons are named IN PLACE
  on rc:items-ready: the cards are not rebuilt, so a focused card keeps its
  keyboard focus (an innerHTML repaint would drop it).
5-phase audit pins: one icon box size, no card overflows, zero page errors.

Drive path: test_home_recent_card_items_honest.py (/?ui_mock=1&mode=sr#home,
the Home ui_mock fixture, routed when a case needs other rows). Synthetic
rows and ids only (RM-906).
"""
import json
import re
from pathlib import Path

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

ROOT = Path(__file__).resolve().parent.parent.parent
MOCK = ROOT / "web" / "data" / "ui_mock"
INDEX = ROOT / "web" / "data" / "items_index.json"
TS = "2025-01-16 18:05:00"
_VIEWPORTS = [(1920, 1080), (1920, 920)]

_IMPORT = """async () => {
  window.__rcItems = (await import('/js/lib/items_index.js')).ITEMS;
}"""

# s181 (RM-2133): wait_for_function does not await a Promise, so the import
# runs once through evaluate and the predicate stays SYNC.
_READY = (
    "() => document.body.dataset.view === 'home'"
    " && document.querySelectorAll('#home-recent-list .home-recent-card')"
    ".length === 3"
    " && !!window.__rcItems && window.__rcItems.ready")

_READ = r"""() => ({
  cards: Array.from(document.querySelectorAll(
    '#home-recent-list .home-recent-card')).map((c) => ({
      icons: Array.from(c.querySelectorAll(
        '.home-recent-items .home-recent-item-icon')).map((i) => {
          const b = i.getBoundingClientRect();
          return {
            src: i.getAttribute('src'),
            alt: i.getAttribute('alt'),
            title: i.getAttribute('title'),
            w: Math.round(b.width), h: Math.round(b.height),
          };
        }),
      over: c.scrollWidth > c.clientWidth + 1,
      stripOver: (() => {
        const s = c.querySelector('.home-recent-items');
        return s ? s.scrollWidth > s.clientWidth + 1 : false;
      })(),
  })),
})"""

_SRC = re.compile(r"^/data/ddragon/[^/]+/img/item/(\d+)\.png$")


def _id(src):
    m = _SRC.match(src or "")
    assert m, src
    return int(m.group(1))


def _names():
    return json.loads(INDEX.read_text(encoding="utf-8"))["byId"]


def _home():
    return json.loads((MOCK / "home.json").read_text(encoding="utf-8"))


def _fulfil(text):
    def handler(route):
        route.fulfill(status=200, content_type="application/json", body=text)
    return handler


def _open(mock_server, pw_browser, viewport, home=None, index=None):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(
        viewport={"width": viewport[0], "height": viewport[1]})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    if home is not None:
        page.route("**/data/ui_mock/home.json", _fulfil(json.dumps(home)))
    if index is not None:
        page.route("**/data/items_index.json", _fulfil(json.dumps(index)))
    page.goto(mock_server.url + "/?ui_mock=1&mode=sr#home",
              wait_until="domcontentloaded", timeout=15_000)
    page.evaluate(_IMPORT)
    page.wait_for_function(_READY, timeout=12_000)
    return ctx, page, errors


def test_premise_every_shipped_recent_item_is_in_the_index():
    names = _names()
    ids = [i for r in _home()["recent"] for i in (r.get("items") or []) if i]
    assert ids
    missing = sorted({i for i in ids if not names.get(str(i))})
    assert missing == []


@pytest.mark.parametrize("viewport", _VIEWPORTS,
                         ids=[f"{w}x{h}" for w, h in _VIEWPORTS])
def test_every_home_recent_item_icon_names_its_item(
        mock_server, pw_browser, viewport):
    ctx, page, errors = _open(mock_server, pw_browser, viewport)
    try:
        got = page.evaluate(_READ)
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    names = _names()
    want = [[i for i in (r.get("items") or []) if i]
            for r in _home()["recent"][:3]]
    assert [[_id(i["src"]) for i in c["icons"]] for c in got["cards"]] == want
    flat = [i for c in got["cards"] for i in c["icons"]]
    assert flat
    for icon in flat:
        name = names[str(_id(icon["src"]))]
        assert icon["alt"] == name, icon
        assert icon["title"] == name, icon
    # 5-phase audit STRUCTURE: one icon box, no card or strip overflows.
    boxes = {(i["w"], i["h"]) for i in flat}
    assert len(boxes) == 1 and all(w > 0 and h > 0 for w, h in boxes), boxes
    assert not any(c["over"] or c["stripOver"] for c in got["cards"]), got


def test_unknown_id_stays_unnamed_and_a_quoted_name_is_text(
        mock_server, pw_browser):
    index = json.loads(INDEX.read_text(encoding="utf-8"))
    index["byId"] = dict(index["byId"], **{"3006": 'Quote "and" <tag>'})
    home = _home()
    rows = []
    for items in ([3006, 990002], [3094], []):
        row = dict(home["recent"][0])
        row.update({"mode": "SR", "timestamp": TS, "items": items})
        rows.append(row)
    home["recent"] = rows
    ctx, page, errors = _open(mock_server, pw_browser, _VIEWPORTS[1],
                              home=home, index=index)
    try:
        got = page.evaluate(_READ)
        tags = page.evaluate(
            "() => document.querySelectorAll("
            "'#home-recent-list .home-recent-items tag').length")
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    first = got["cards"][0]["icons"]
    assert [_id(i["src"]) for i in first] == [3006, 990002]
    assert first[0]["alt"] == 'Quote "and" <tag>'
    assert first[0]["title"] == 'Quote "and" <tag>'
    assert first[1]["alt"] == ""
    assert first[1]["title"] is None
    assert tags == 0
    second = got["cards"][1]["icons"]
    assert [(i["alt"], i["title"]) for i in second] == [
        (index["byId"]["3094"], index["byId"]["3094"])]


_LATE = """async (names) => {
  const ix = await import('/js/lib/items_index.js');
  const card = document.querySelector('#home-recent-list .home-recent-card');
  card.__pinMark = 'kept';
  card.focus();
  const read = () => Array.from(document.querySelectorAll(
    '#home-recent-list .home-recent-item-icon')).map(
      (i) => [i.getAttribute('alt'), i.getAttribute('title')]);
  const before = read();
  ix.ITEMS.byId = names;
  document.dispatchEvent(new CustomEvent('rc:items-ready'));
  await new Promise((r) => setTimeout(r, 50));
  const now = document.querySelector('#home-recent-list .home-recent-card');
  return {
    before, after: read(),
    sameCard: now === card && now.__pinMark === 'kept',
    focusKept: document.activeElement === card,
  };
}"""


def test_icons_drawn_before_the_index_are_named_in_place(
        mock_server, pw_browser):
    index = json.loads(INDEX.read_text(encoding="utf-8"))
    names = index["byId"]
    empty = dict(index, byId={})
    ctx, page, errors = _open(mock_server, pw_browser, _VIEWPORTS[1],
                              index=empty)
    try:
        out = page.evaluate(_LATE, names)
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    want = [names[str(i)] for r in _home()["recent"][:3]
            for i in (r.get("items") or []) if i]
    assert out["before"] == [["", None]] * len(want)
    assert out["after"] == [[n, n] for n in want]
    assert out["sameCard"] is True
    assert out["focusKept"] is True
