"""
tests/snapshot_panels/test_user_builds_item_names.py.

Every item icon on a Builds page user-build row names its item (session
144, lane uiux, S144-U-549, closes S144-U-548).

The user-build rows (web/js/main.js `_userBuildsFetchAndRender`, icons
`.ub-build-item-icon`) wrote alt="" on every icon and a title only when the
stored item was a name string, so a build stored by numeric id drew
anonymous icons, every icon was absent from the accessibility tree, and a
casual stored name was shown as typed rather than as the item drawn. Rows
drawn before the items index landed skipped every NAME-stored item (no
icon) and were never re-drawn.

Rule pinned here:
- an item icon names its item from the items index (ITEMS.byId,
  web/data/items_index.json) on its alt and title, set as text;
- when the index does not know the id, an item stored by NAME keeps that
  stored name; an id the index does not know stays unnamed (alt "", no
  title): nothing is invented;
- rows drawn before the index landed get their icon strips re-drawn IN
  PLACE on rc:items-ready: the row and its buttons are the same nodes, so a
  focused Edit button keeps its keyboard focus.
5-phase audit pins: one icon box size, no row or strip overflows, zero page
errors.

Drive path: test_user_builds_view.py (/?ui_mock=1#user-builds, the
user_builds ui_mock fixture, routed when a case needs other builds).
Synthetic builds and ids only (RM-906).
"""
import json
import re
from pathlib import Path

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

ROOT = Path(__file__).resolve().parent.parent.parent
MOCK = ROOT / "web" / "data" / "ui_mock" / "user_builds.json"
INDEX = ROOT / "web" / "data" / "items_index.json"
_VIEWPORTS = [(1920, 1080), (1920, 920)]

_IMPORT = """async () => {
  window.__rcItems = (await import('/js/lib/items_index.js')).ITEMS;
}"""

# s181 (RM-2133): sync predicate; the import runs once through evaluate.
_READY = (
    "() => document.body.dataset.view === 'user-builds'"
    " && (document.querySelector('#ub-count') || {}).textContent"
    " && !['-', ''].includes("
    "document.querySelector('#ub-count').textContent.trim())"
    " && !!window.__rcItems && window.__rcItems.ready")

# Each row: the icons drawn, plus the ids the page's own resolver gives
# the row's stored items (the first 7, unresolved skipped), so the pin
# states the rule rather than any one name's resolution.
_READ = r"""async () => {
  const ix = await import('/js/lib/items_index.js');
  return Array.from(document.querySelectorAll(
    '#ub-build-list .ub-build-row')).map((li) => ({
      icons: Array.from(li.querySelectorAll(
        '.ub-build-items .ub-build-item-icon')).map((i) => {
          const b = i.getBoundingClientRect();
          return {
            src: i.getAttribute('src'),
            alt: i.getAttribute('alt'),
            title: i.getAttribute('title'),
            id: i.dataset.itemId,
            w: Math.round(b.width), h: Math.round(b.height),
          };
        }),
      over: li.scrollWidth > li.clientWidth + 1,
      stripOver: (() => {
        const s = li.querySelector('.ub-build-items');
        return s ? s.scrollWidth > s.clientWidth + 1 : false;
      })(),
      label: (li.querySelector('.ub-build-label') || {}).textContent,
    }));
}"""

_SRC = re.compile(r"^/data/ddragon/[^/]+/img/item/(\d+)\.png$")


def _id(src):
    m = _SRC.match(src or "")
    assert m, src
    return m.group(1)


def _index():
    return json.loads(INDEX.read_text(encoding="utf-8"))


def _norm(s):
    return re.sub(r"[^a-z0-9]", "", str(s).lower())


def _fulfil(text):
    def handler(route):
        route.fulfill(status=200, content_type="application/json", body=text)
    return handler


def _open(mock_server, pw_browser, viewport, builds=None, index=None):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(
        viewport={"width": viewport[0], "height": viewport[1]})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    if index is not None:
        page.route("**/data/items_index.json", _fulfil(json.dumps(index)))
    if builds is not None:
        page.route("**/data/ui_mock/user_builds.json",
                   _fulfil(json.dumps({"ok": True, "mock": True,
                                       "builds": builds})))
    page.goto(mock_server.url + "/?ui_mock=1#user-builds",
              wait_until="domcontentloaded", timeout=15_000)
    page.evaluate(_IMPORT)
    page.wait_for_function(_READY, timeout=12_000)
    return ctx, page, errors


def test_premise_most_shipped_build_names_are_exact_index_names():
    by_name = _index()["byName"]
    names = [it for b in json.loads(MOCK.read_text(encoding="utf-8"))
             ["builds"] for it in b["items"]]
    assert len(names) >= 20
    exact = [n for n in names if _norm(n) in by_name]
    assert len(exact) >= len(names) - 1, sorted(set(names) - set(exact))


@pytest.mark.parametrize("viewport", _VIEWPORTS,
                         ids=[f"{w}x{h}" for w, h in _VIEWPORTS])
def test_every_user_build_item_icon_names_its_item(
        mock_server, pw_browser, viewport):
    ctx, page, errors = _open(mock_server, pw_browser, viewport)
    try:
        rows = page.evaluate(_READ)
        want = page.evaluate(
            """async (builds) => {
              const ix = await import('/js/lib/items_index.js');
              return builds.map((b) => b.items.slice(0, 7)
                .map((n) => ix._resolveItemId(n)).filter(Boolean)
                .map(String));
            }""",
            json.loads(MOCK.read_text(encoding="utf-8"))["builds"])
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    by_id = _index()["byId"]
    assert [[_id(i["src"]) for i in r["icons"]] for r in rows] == want
    flat = [i for r in rows for i in r["icons"]]
    assert len(flat) >= 20
    for icon in flat:
        name = by_id[_id(icon["src"])]
        assert icon["id"] == _id(icon["src"]), icon
        assert icon["alt"] == name, icon
        assert icon["title"] == name, icon
    # 5-phase audit STRUCTURE: one icon box, no row or strip overflows.
    boxes = {(i["w"], i["h"]) for i in flat}
    assert len(boxes) == 1 and all(w > 0 and h > 0 for w, h in boxes), boxes
    assert not any(r["over"] or r["stripOver"] for r in rows), rows


def test_ids_names_unknowns_and_quoted_text(mock_server, pw_browser):
    index = _index()
    index["byId"] = dict(index["byId"], **{"3006": 'Quote "and" <tag>'})
    # a stored name the index resolves to an id it cannot name
    index["byName"] = dict(index["byName"], syntheticrelic="990003")
    builds = [
        {"id": "ub_t1", "label": "ids", "items": [
            3006, "3094", 990002, " Rabadon's Deathcap ",
            "Synthetic Relic", "zzqx no such thing"]},
        {"id": "ub_t2", "label": "none", "items": []},
    ]
    ctx, page, errors = _open(mock_server, pw_browser, _VIEWPORTS[1],
                              builds=builds, index=index)
    try:
        rows = page.evaluate(_READ)
        tags = page.evaluate(
            "() => document.querySelectorAll("
            "'#ub-build-list .ub-build-items tag').length")
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    got = [(_id(i["src"]), i["alt"], i["title"]) for i in rows[0]["icons"]]
    assert got == [
        ("3006", 'Quote "and" <tag>', 'Quote "and" <tag>'),
        ("3094", index["byId"]["3094"], index["byId"]["3094"]),
        ("990002", "", None),
        ("3089", index["byId"]["3089"], index["byId"]["3089"]),
        ("990003", "Synthetic Relic", "Synthetic Relic"),
    ]
    assert tags == 0
    assert rows[1]["icons"] == []


_LATE = """async (index) => {
  const ix = await import('/js/lib/items_index.js');
  const row = document.querySelector('#ub-build-list .ub-build-row');
  const btn = row.querySelector('button');
  row.__pinMark = 'kept';
  btn.focus();
  const read = () => Array.from(document.querySelectorAll(
    '#ub-build-list .ub-build-row')).map((li) => Array.from(
      li.querySelectorAll('.ub-build-item-icon')).map(
        (i) => [i.dataset.itemId, i.getAttribute('alt'),
                i.getAttribute('title')]));
  const before = read();
  ix.ITEMS.byName = index.byName;
  ix.ITEMS.byId = index.byId;
  ix._itemResolveCache.clear();
  document.dispatchEvent(new CustomEvent('rc:items-ready'));
  await new Promise((r) => setTimeout(r, 50));
  const now = document.querySelector('#ub-build-list .ub-build-row');
  return {
    before, after: read(),
    sameRow: now === row && now.__pinMark === 'kept',
    sameBtn: now.querySelector('button') === btn,
    focusKept: document.activeElement === btn,
  };
}"""


def test_rows_drawn_before_the_index_are_redrawn_in_place(
        mock_server, pw_browser):
    index = _index()
    # An index that names none of the items below. An empty one is a failed
    # load that items_index.js asks for again, so it never reads as ready.
    empty = dict(index, byId={"1": "Zz Other"}, byName={"zzother": "1"})
    builds = [
        {"id": "ub_l1", "label": "late", "items": [
            "Kraken Slayer", 3006, "zzqx no such thing"]},
        {"id": "ub_l2", "label": "late two", "items": ["Void Staff"]},
    ]
    ctx, page, errors = _open(mock_server, pw_browser, _VIEWPORTS[1],
                              builds=builds, index=empty)
    try:
        out = page.evaluate(_LATE, index)
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    by_id = index["byId"]
    # Before the index: the NAME-stored items cannot resolve (no icon) and
    # the id-stored one is drawn unnamed.
    assert out["before"] == [[["3006", "", None]], []]
    kraken = index["byName"]["krakenslayer"]
    void = index["byName"]["voidstaff"]
    assert out["after"] == [
        [[kraken, by_id[kraken], by_id[kraken]],
         ["3006", by_id["3006"], by_id["3006"]]],
        [[void, by_id[void], by_id[void]]],
    ]
    assert out["sameRow"] is True
    assert out["sameBtn"] is True
    assert out["focusKept"] is True
