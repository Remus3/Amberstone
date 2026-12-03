"""
tests/snapshot_panels/test_pgr_team_comp_item_names.py.

Every item icon on the Post Game Review Team Comp roster names its item
(session 144, lane uiux, S144-U-539, closes S144-U-537).

The Team Comp rows (web/js/panels/last_match.js _renderTcRow, archive twin
web/js/panels/historical_pgr.js) drew each item through _itemImgTag, which
wrote alt="" and no title. The only name an icon could carry was the rich
data-tt-html tooltip from /api/dictionary/items, so with that dictionary
absent (a cold start, a failed fetch, the ui_mock harness) all seven icons
of every row were anonymous: nothing to hover, nothing for a screen reader.

Rule pinned here, for both views:
- an item icon names its item from the items index (ITEMS.byId,
  web/data/items_index.json) on its alt and title, escaped;
- an id the index does not know stays unnamed (alt "", no title): nothing
  is invented;
- the rich data-tt-html tooltip is unchanged when the dictionary is there
  (the app tooltip shows it first; main.js capture() moves title to data-tt);
- the roster re-draws once on rc:items-ready if it drew before the index
  landed.
5-phase audit pins: the icon boxes keep their size, no row overflows.

Drive path: test_pgr_team_comp_arena_subteam.py's _open (the live view by
/?ui_mock=1&mode=<m>#last-match, Build tab; the archive view by History,
first session, first match). The mock server answers /api/dictionary/items
with {}, so the dictionary is absent here. Synthetic names only (RM-906).
"""

import json
from pathlib import Path

import pytest

from tests.snapshot_panels.conftest import _WS_STUB
from tests.snapshot_panels.test_pgr_team_comp_arena_subteam import (
    ARENA, MOCK, SR, _open,
)

# s172 (tests/test_wait_for_function_sync_predicate_s172.py): wait_for_function
# never awaits a Promise the predicate returns, so the items index module is
# imported once and a SYNC predicate polls its live ITEMS.ready flag.
_ITEMS_IMPORT = """async () => {
  window.__rcItems = (await import('/js/lib/items_index.js')).ITEMS;
}"""
_ITEMS_READY = "() => !!(window.__rcItems && window.__rcItems.ready)"


def _wait_items_ready(page):
    page.evaluate(_ITEMS_IMPORT)
    page.wait_for_function(_ITEMS_READY, timeout=10_000)

_ROOT = Path(__file__).resolve().parent.parent.parent
_INDEX = _ROOT / "web" / "data" / "items_index.json"
BRAWL = MOCK / "last_match_brawl.json"
# ARAM joined in S144-U-541: its mock carried 3194, an id no DDragon or the
# index knows, until the build slots were re-rooted on recorded values.
ARAM = MOCK / "last_match_aram.json"
_FIXTURES = {"sr": SR, "arena": ARENA, "brawl": BRAWL, "aram": ARAM}
_VIEWPORTS = [(1920, 1080), (1920, 920)]


def _names():
    return json.loads(_INDEX.read_text(encoding="utf-8"))["byId"]


def _roster_ids(fixture):
    payload = json.loads(fixture.read_text(encoding="utf-8"))
    return [[i for i in (r.get("items") or []) if i]
            for r in payload["match"]["enriched"]["roster"]]


_READ = """(p) => {
  const rows = Array.from(document.querySelectorAll(
    '#' + p + '-tc-table .lm-tc-row'));
  const icons = rows.map((li) => Array.from(
    li.querySelectorAll('img.lm-tc-item')).map((img) => {
      const b = img.getBoundingClientRect();
      return {
        id: Number((img.getAttribute('src').match(/item\\/(\\d+)\\.png/)
                    || [0, 0])[1]),
        alt: img.getAttribute('alt'),
        title: img.getAttribute('title'),
        tt: img.getAttribute('data-tt-html') || '',
        w: Math.round(b.width), h: Math.round(b.height),
      };
    }));
  const empties = Array.from(document.querySelectorAll(
    '#' + p + '-tc-table .lm-tc-item-empty')).map((e) => {
      const b = e.getBoundingClientRect();
      return [Math.round(b.width), Math.round(b.height)];
    });
  const over = rows.filter((e) => e.scrollWidth > e.clientWidth + 1)
    .map((e) => e.className);
  return { icons, empties, over };
}"""


def _read(mock_server, pw_browser, view, mode, viewport=_VIEWPORTS[0]):
    fixture = _FIXTURES[mode]
    body = fixture.read_text(encoding="utf-8")
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(
        ignore_https_errors=True,
        viewport={"width": viewport[0], "height": viewport[1]},
    )
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    try:
        prefix = _open(page, mock_server.url, view, mode, fixture, body)
        _wait_items_ready(page)
        out = page.evaluate(_READ, prefix)
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    return out


def test_premise_every_roster_item_is_in_the_index():
    names = _names()
    for mode, fixture in _FIXTURES.items():
        ids = [i for row in _roster_ids(fixture) for i in row]
        assert ids, mode
        assert all(str(i) in names and names[str(i)] for i in ids), (
            mode, sorted({i for i in ids if str(i) not in names}))


@pytest.mark.parametrize("view", ["live", "archive"])
@pytest.mark.parametrize("mode", sorted(_FIXTURES))
@pytest.mark.parametrize("viewport", _VIEWPORTS,
                         ids=[f"{w}x{h}" for w, h in _VIEWPORTS])
def test_every_team_comp_item_icon_names_its_item(
        mock_server, pw_browser, view, mode, viewport):
    out = _read(mock_server, pw_browser, view, mode, viewport)
    names = _names()
    want = sorted(sorted(row) for row in _roster_ids(_FIXTURES[mode]))
    got = sorted(sorted(i["id"] for i in row) for row in out["icons"])
    assert got == want
    flat = [i for row in out["icons"] for i in row]
    assert flat
    for icon in flat:
        name = names[str(icon["id"])]
        assert icon["alt"] == name, icon
        assert icon["title"] == name, icon
        # the dictionary is absent here: no rich tooltip to stand in
        assert icon["tt"] == "", icon
    # 5-phase audit STRUCTURE: one icon box, the same as an empty cell
    # outside the trinket column, and no row overflows.
    boxes = {(i["w"], i["h"]) for i in flat}
    assert len(boxes) <= 2 and all(w > 0 and h > 0 for w, h in boxes), boxes
    assert out["over"] == []


_UNIT = """async () => {
  const ix = await import('/js/lib/items_index.js');
  const mods = [await import('/js/panels/last_match.js'),
                await import('/js/panels/historical_pgr.js')];
  const saved = ix.ITEMS.byId;
  ix.ITEMS.byId = Object.assign({}, saved, {'990001': 'Quote "and" <tag>'});
  const read = (html) => {
    const t = document.createElement('template');
    t.innerHTML = html;
    const img = t.content.querySelector('img');
    return { alt: img.getAttribute('alt'), title: img.getAttribute('title') };
  };
  try {
    return mods.map((m) => ({
      unknown: read(m.__test._itemImgTag(990002, 'x')),
      escaped: read(m.__test._itemImgTag(990001, 'x')),
      known: read(m.__test._itemImgTag(3031, 'x')),
    }));
  } finally {
    ix.ITEMS.byId = saved;
  }
}"""


def test_unknown_id_stays_unnamed_and_a_quoted_name_survives(
        mock_server, pw_browser):
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    try:
        page.goto(mock_server.url + "/?ui_mock=1&mode=sr#last-match",
                  wait_until="domcontentloaded", timeout=15_000)
        _wait_items_ready(page)
        out = page.evaluate(_UNIT)
    finally:
        page.close()
        ctx.close()
    name = _names()["3031"]
    for one in out:
        assert one["unknown"] == {"alt": "", "title": None}
        assert one["escaped"] == {"alt": 'Quote "and" <tag>',
                                  "title": 'Quote "and" <tag>'}
        assert one["known"] == {"alt": name, "title": name}


_LATE = """async (p) => {
  const ix = await import('/js/lib/items_index.js');
  const alts = () => Array.from(document.querySelectorAll(
    '#' + p + '-tc-table img.lm-tc-item')).map((i) => i.getAttribute('alt'));
  const saved = ix.ITEMS.byId;
  ix.ITEMS.byId = {};
  document.dispatchEvent(new CustomEvent('rc:lol-descriptions-ready'));
  await new Promise((r) => setTimeout(r, 50));
  const before = alts();
  ix.ITEMS.byId = saved;
  document.dispatchEvent(new CustomEvent('rc:items-ready'));
  await new Promise((r) => setTimeout(r, 50));
  return { before, after: alts() };
}"""


@pytest.mark.parametrize("view", ["live", "archive"])
def test_the_roster_redraws_when_the_items_index_lands(
        mock_server, pw_browser, view):
    fixture = ARENA
    body = fixture.read_text(encoding="utf-8")
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    try:
        prefix = _open(page, mock_server.url, view, "arena", fixture, body)
        _wait_items_ready(page)
        out = page.evaluate(_LATE, prefix)
    finally:
        page.close()
        ctx.close()
    names = _names()
    n = sum(len(row) for row in _roster_ids(fixture))
    assert out["before"] == [""] * n
    assert len(out["after"]) == n
    assert all(a and a in names.values() for a in out["after"]), out["after"]
